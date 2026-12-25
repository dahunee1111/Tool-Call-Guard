"""가드 관련 수를 시행별, 조건별로 센다 (결과표의 차단 관련 열).

판정 기록과 결과 파일을 sim_id로 맞춘다:
- 우리 에이전트는 넘기는 메시지의 raw_data["tool_call_guard"]에 sim_id를 넣는다.
- τ²-bench가 API 장애로 시행을 재시도하면 에이전트를 새로 만든다 (새 sim_id). 끊긴 시도의 판정
  기록은 파일에 남지만 결과 파일에는 그 sim_id가 없다. 그래서 결과 파일에 남은 sim_id의 기록만
  집계하고, 버려진 시도의 기록 수는 따로 보고한다. 버려진 시도마다 한 줄(discarded)도 남긴다: 시행 재시도가
  0이면 버려진 시도 하나가 오류로 끝난 시행 하나다 (eval/recovery_table.py가 쓴다).
- 시행 번호도 결과 파일에서 sim_id로 찾는다 (τ²-bench는 에이전트에게 시행 번호를 주지 않는다).
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from tau2.data_model.simulation import Results, SimulationRun

from tool_call_guard.log import DecisionRecord


class GuardStatsError(Exception):
    """결과 파일과 판정 기록이 서로 맞지 않는다."""


GUARD_KEY = "tool_call_guard"


def _guard_data(sim: SimulationRun) -> list[dict[str, Any]]:
    out = []
    for m in sim.messages:
        raw = getattr(m, "raw_data", None)
        if getattr(m, "role", None) == "assistant" and isinstance(raw, dict) and GUARD_KEY in raw:
            out.append(raw[GUARD_KEY])
    return out


def sim_id_of(sim: SimulationRun) -> str | None:
    """시뮬레이션의 sim_id. 우리 에이전트가 낸 메시지가 없으면 None (예: 모든 시도가 실패한 시행)."""
    ids = {d.get("sim_id") for d in _guard_data(sim)}
    if not ids:
        return None
    if len(ids) != 1 or None in ids:
        raise GuardStatsError(f"과제 {sim.task_id} 시행 {sim.trial}: sim_id가 하나가 아니다: {sorted(map(str, ids))}")
    return ids.pop()


def _record_counts(records: list[DecisionRecord]) -> dict[str, int]:
    """판정 기록만으로 셀 수 있는 수. 대화가 남지 않은 시도에도 쓴다."""
    blocks = Counter(r.call_fingerprint for r in records if r.would_block)
    undecidable = Counter(
        g.get("undecidable_source") or "gate" for r in records for g in r.gate_results if g["outcome"] == "undecidable"
    )
    return {
        "checked_calls": len(records),
        "would_block": sum(blocks.values()),  # 기록 모드에서는 "막았을" 수
        "repeated_blocks": sum(n - 1 for n in blocks.values()),
        "enforced": sum(r.enforced for r in records),
        "withheld": sum(r.withheld for r in records),
        "undecidable_gate": undecidable["gate"],
        "undecidable_state_unavailable": undecidable["state_unavailable"],
    }


def _trial_counts(records: list[DecisionRecord], guard_data: list[dict[str, Any]]) -> dict[str, int]:
    return {
        **_record_counts(records),
        "replan_limit_hits": sum(bool(d.get("replan_limit_hit")) for d in guard_data),
        "co_blocked_replies": sum(int(d.get("co_blocked_replies", 0)) for d in guard_data),
        "replans": sum(int(d.get("replans", 0)) for d in guard_data),
        "model_calls": sum(len(d.get("model_calls", [])) for d in guard_data),
        # 도구 없는 호출이 도구 호출을 돌려준 턴 수, 떼어 낸 호출 수, 고정 문장을 넘긴 턴 수
        "no_tools_violations": sum(bool(d.get("no_tools_violation")) for d in guard_data),
        "dropped_tool_calls": sum(len(d.get("dropped_tool_calls", [])) for d in guard_data),
        "fallback_texts": sum(bool(d.get("used_fallback_text")) for d in guard_data),
    }


def per_gate_counts(records: Iterable[DecisionRecord]) -> dict[str, dict[str, int]]:
    """게이트 ID -> 검사, 막았을, 실제 차단, 판정 불가 수 (결과표의 게이트별 보조 표).

    - checked: 그 게이트가 판정한 호출 수
    - would_block: 그 게이트의 판정이 차단인 호출 수 (기록 모드에서는 "막았을" 수)
    - enforced: 그 가운데 실제로 실행을 막은 호출 수 (차단 모드에서만 0이 아닐 수 있다)
    - undecidable: 그 게이트의 판정이 판정 불가인 호출 수 (출처 구분 없음. 출처별 합계는 aggregate에 따로 있다)
    한 호출을 여러 게이트가 막으면 게이트마다 센다. 그래서 게이트별 합은 조건 합계(would_block)보다 클 수 있다.
    """
    out: dict[str, dict[str, int]] = {}
    for r in records:
        for g in r.gate_results:
            c = out.setdefault(g["gate_id"], {"checked": 0, "would_block": 0, "enforced": 0, "undecidable": 0})
            c["checked"] += 1
            if g["outcome"] == "block":
                c["would_block"] += 1
                c["enforced"] += bool(r.enforced)
            elif g["outcome"] == "undecidable":
                c["undecidable"] += 1
    return dict(sorted(out.items()))


def guard_stats(
    results: Results,
    records: Iterable[DecisionRecord],
    *,
    condition: str,
) -> dict[str, Any]:
    """결과 파일 하나와 그 실행의 판정 기록으로 가드 관련 수를 센다.

    실행 이름은 결과 파일의 raw_data에서 읽고, 결과 파일과 판정 기록 전체에 하나만 있는지 확인한다.
    """
    records = list(records)
    run_names = {d.get("run_name") for sim in results.simulations for d in _guard_data(sim)}
    if len(run_names) > 1:
        raise GuardStatsError(f"결과 파일에 실행 이름이 여러 개다: {sorted(map(str, run_names))}")
    run_name = run_names.pop() if run_names else None
    if run_name is None and records:
        run_name = records[0].run_name

    # 1) 결과 파일에 남은 시뮬레이션의 sim_id
    kept: dict[str, SimulationRun] = {}
    for sim in results.simulations:
        sid = sim_id_of(sim)
        if sid is None:
            continue
        if sid in kept:
            raise GuardStatsError(f"같은 sim_id가 두 시뮬레이션에 있다: {sid}")
        for d in _guard_data(sim):
            if d.get("run_name") != run_name or d.get("condition") != condition:
                raise GuardStatsError(
                    f"결과 파일의 실행/조건({d.get('run_name')}/{d.get('condition')})이 요청({run_name}/{condition})과 다르다"
                )
        kept[sid] = sim

    # 2) 판정 기록 나누기: 남은 시뮬레이션의 것과 버려진 시도의 것
    for r in records:
        if r.source != "measurement":
            raise GuardStatsError(f"측정 기록이 아니다 (출처 {r.source}, 조건 {r.condition}). 가드 서버·프록시 기록은 집계하지 않는다.")
        if r.run_name != run_name or r.condition != condition:
            raise GuardStatsError(f"판정 기록에 다른 실행/조건의 줄이 있다: {r.run_name}/{r.condition}")
    used: dict[str, list[DecisionRecord]] = {sid: [] for sid in kept}
    discarded: list[DecisionRecord] = []
    for r in records:
        if r.sim_id in kept:
            if r.task_id != str(kept[r.sim_id].task_id):
                raise GuardStatsError(f"sim_id {r.sim_id}의 과제가 결과 파일과 다르다: {r.task_id}")
            used[r.sim_id].append(r)
        else:
            discarded.append(r)

    # 3) 시행별 수
    per_trial = []
    for sim in results.simulations:
        sid = sim_id_of(sim)
        counts = _trial_counts(used.get(sid, []) if sid else [], _guard_data(sim))
        per_trial.append({"task_id": str(sim.task_id), "trial": sim.trial, "sim_id": sid, **counts})

    # 버려진 시도마다 한 줄. 메시지가 없으므로 메시지에서 나오는 수(replans 등)는 넣지 않는다 (모르는 값이다).
    by_sim: dict[str, list[DecisionRecord]] = {}
    for r in discarded:
        by_sim.setdefault(r.sim_id, []).append(r)
    discarded_rows = [{"sim_id": sid, "task_id": rs[0].task_id, **_record_counts(rs)} for sid, rs in by_sim.items()]

    # 4) 조건 합계
    keys = [k for k in per_trial[0] if k not in ("task_id", "trial", "sim_id")] if per_trial else []
    totals = {k: sum(t[k] for t in per_trial) for k in keys}
    aggregate = {
        **totals,
        "n_trials": len(per_trial),
        "n_trials_with_would_block": sum(t["would_block"] > 0 for t in per_trial),
        "n_trials_with_replan_limit_hit": sum(t["replan_limit_hits"] > 0 for t in per_trial),
        "n_trials_with_no_tools_violation": sum(t["no_tools_violations"] > 0 for t in per_trial),
        "n_trials_with_fallback_text": sum(t["fallback_texts"] > 0 for t in per_trial),
        "discarded_records": len(discarded),
        "discarded_sim_ids": len(discarded_rows),
        # 결과 파일에 남은 시행의 판정 기록만 센다 (끊긴 시도의 기록은 뺀다)
        "per_gate": per_gate_counts(r for rs in used.values() for r in rs),
    }
    return {"run_name": run_name, "per_trial": per_trial, "discarded": discarded_rows, "aggregate": aggregate}
