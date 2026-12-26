"""조건별 결과표와 통계 (docs/design.md 8절 "결과표와 통계 방법", "비교의 사전 지정").

입력은 eval.summarize가 만든 실행 요약 JSON이다 (RunSummary.to_dict()). 실행마다 표에서 쓸 이름(라벨)을 붙인다.

사용법 (저장소 루트에서):
    PYTHONUTF8=1 uv run python -m eval.results_table \\
        --run A=results/dev/<A 요약>.json --run E=results/dev/<E 요약>.json [--run A2=<A 독립 반복>.json] \\
        [--reference results/dev/<내장 에이전트 요약>.json] [--baseline A] [--compare E:B] \\
        [--allow-infra-failure <라벨>] --out results/tables/<이름>

하는 일
1. 검사: 모든 실행이 측정 실행이고(배선 확인 아님), check_comparable을 통과하고, 과제 x 반복의 시행이 빠짐없이
   한 번씩 있어야 한다. 모든 실행의 과제가 한 분할(개발 또는 시험 집합)에 속해야 하고, 표에 분할 이름을 적는다. 참고값(내장 에이전트)은 기준 실행과 check_reference_comparable만 통과하면 되고,
   차이와 구간을 내지 않는다.
2. infrastructure_error 시행은 원인으로 나눈다 (eval/failure_classes.py, 사용자 결정 2026-12-21).
   원칙: 시작한 시행은 모두 분모에 들어가고, 성공이 아니면 실패다. 예외는 전송 장애뿐이다.
   - 모델 출력(에이전트 빈 응답, 시뮬레이터 빈 응답, 형식 깨짐, 컨텍스트 초과): 실패로 세고 표에 원인별로 적는다.
   - 전송 장애: 그 실행을 받지 않는다. 실행 전체를 새 이름으로 다시 돌린다. 두 번 다시 돌려도 남은 경우에만
     --allow-infra-failure로 허용한다. 그 시행은 실패로 세고 표에 따로 적는다.
   - 구분 불가: 받지 않는다. 사람이 traceback을 읽고 분류표에 한 줄을 더한 뒤 다시 요약한다.
   시행 재시도를 끈 실행(max_retries 0)만 받는다.
3. 통과율: 과제 안에서 반복 시행을 먼저 평균하고, 과제들을 같은 비중으로 평균한다. 채점 안 된 시행은 실패다.
4. 비교: 과제 단위 쌍체 부트스트랩 (복원 추출 10,000번, 백분위 95% 구간, 시드 고정). 과제별 승/무/패.
5. 비교의 역할은 사전 지정(PREREGISTERED)에서 정해진다. 그 밖의 비교는 "탐색적, 보정하지 않은 95% 구간"이다.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from math import comb
from pathlib import Path
from typing import Any, Mapping

from eval import failure_classes as fc
from eval.compare_runs import IncomparableRunsError, check_comparable, check_reference_comparable, one_split
from eval.rehearsal import BANNER as REHEARSAL_BANNER
from eval.rehearsal import RehearsalPathError, check_rehearsal_path
from eval.splits import SPLIT_NAMES

CONDITIONS = ("A", "B", "C", "D", "E")
REFERENCE_CONDITION = "tau2_llm_agent"
INFRA_ERROR = "infrastructure_error"
# 대화가 스스로 끝난 종료 사유 (사용자나 에이전트가 끝냄). 그 밖은 모두 중간에 멈춘 것이다.
NORMAL_TERMINATIONS = ("user_stop", "agent_stop")
STEP_LIMIT = "max_steps"

N_BOOTSTRAP = 10_000
BOOTSTRAP_SEED = 20261220
CONFIDENCE = 0.95

# 비교의 사전 지정 (docs/design.md, 결과를 보기 전에 커밋). (비교 조건, 기준 조건) -> 역할
PRIMARY = "대표"
SECONDARY = "보조"
NOISE_FLOOR = "잡음 바닥"
EXPLORATORY = "탐색적"
PREREGISTERED: dict[tuple[str, str], str] = {
    ("E", "A"): PRIMARY,
    ("B", "A"): SECONDARY,
    ("E", "B"): SECONDARY,
}
EXPLORATORY_NOTE = "탐색적, 보정하지 않은 95% 구간"

METRICS = {"final": "최종 통과율", "db": "DB 통과율"}


class ResultsTableError(Exception):
    """결과표를 만들 수 없다 (규칙 위반 또는 자료 문제)."""


# ---------------------------------------------------------------- 시행 단위


def trial_passed(trial: Mapping[str, Any], metric: str) -> bool:
    """채점 안 된 시행(scored False)은 실패다. 기준은 eval.records와 같다 (점수 1.0)."""
    if not trial.get("scored"):
        return False
    value = trial.get("reward") if metric == "final" else trial.get("db")
    return value is not None and value >= 1.0


def task_outcomes(summary: Mapping[str, Any], metric: str) -> dict[str, tuple[int, int]]:
    """과제 ID -> (성공 수, 시행 수)."""
    out: dict[str, list[int]] = {}
    for t in summary["trials"]:
        s = out.setdefault(str(t["task_id"]), [0, 0])
        s[0] += trial_passed(t, metric)
        s[1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


def task_rates(summary: Mapping[str, Any], metric: str) -> dict[str, float]:
    """과제 ID -> 그 과제의 통과율 (반복 시행의 평균)."""
    return {k: c / n for k, (c, n) in task_outcomes(summary, metric).items()}


def pass_rate(summary: Mapping[str, Any], metric: str) -> float:
    """과제 안에서 먼저 평균하고, 과제들을 같은 비중으로 평균한다."""
    rates = task_rates(summary, metric)
    return sum(rates.values()) / len(rates)


def pass_hat_k(summary: Mapping[str, Any], k: int, metric: str = "final") -> float:
    """pass^k: 과제마다 C(성공 수, k) / C(시행 수, k)를 평균한다 (τ²-bench와 같은 정의)."""
    vals = []
    for c, n in task_outcomes(summary, metric).values():
        if k > n:
            raise ResultsTableError(f"pass^{k}: 시행이 {n}번뿐인 과제가 있다")
        vals.append(comb(c, k) / comb(n, k))
    return sum(vals) / len(vals)


# ---------------------------------------------------------------- 부트스트랩


def percentile(sorted_values: list[float], q: float) -> float:
    """선형 보간 백분위 (numpy의 기본 방식과 같다). sorted_values는 정렬돼 있어야 한다."""
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def paired_bootstrap(
    diffs: list[float], *, n_boot: int = N_BOOTSTRAP, seed: int = BOOTSTRAP_SEED, confidence: float = CONFIDENCE
) -> tuple[float, float, float]:
    """과제별 차이 목록 -> (평균 차이, 구간 하한, 구간 상한). 과제를 복원 추출해 평균을 n_boot번 다시 계산한다."""
    if not diffs:
        raise ResultsTableError("비교할 과제가 없다")
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    alpha = 1 - confidence
    return sum(diffs) / n, percentile(means, alpha / 2), percentile(means, 1 - alpha / 2)


# ---------------------------------------------------------------- 검사


def check_complete(label: str, summary: Mapping[str, Any]) -> None:
    """과제 x 반복의 시행이 빠짐없이 한 번씩 있는지."""
    task_ids, num_trials = summary.get("task_ids"), summary.get("num_trials")
    if not task_ids or not num_trials:
        raise ResultsTableError(f"{label}: 요약에 task_ids나 num_trials가 없다")
    seen: dict[tuple[str, Any], int] = {}
    for t in summary["trials"]:
        key = (str(t["task_id"]), t.get("trial"))
        seen[key] = seen.get(key, 0) + 1
    dup = sorted(k for k, n in seen.items() if n > 1)
    if dup:
        raise ResultsTableError(f"{label}: 같은 시행이 두 번 있다: {dup[:5]}")
    counts: dict[str, int] = {}
    for task_id, _ in seen:
        counts[task_id] = counts.get(task_id, 0) + 1
    expected = {str(i) for i in task_ids}
    if set(counts) != expected:
        raise ResultsTableError(f"{label}: 시행의 과제가 task_ids와 다르다 (빠짐 {sorted(expected - set(counts))[:5]}, 더 있음 {sorted(set(counts) - expected)[:5]})")
    short = sorted(k for k, n in counts.items() if n != num_trials)
    if short:
        raise ResultsTableError(f"{label}: 시행 수가 {num_trials}이 아닌 과제가 있다: {short[:5]}")


def infra_classes(label: str, summary: Mapping[str, Any]) -> dict[str, int]:
    """infrastructure_error 시행의 원인별 수 (eval/failure_classes.py). 분류가 없는 요약은 거부한다."""
    counts = {c: 0 for c in fc.ALL_CLASSES}
    for t in summary["trials"]:
        if t.get("termination_reason") != INFRA_ERROR:
            continue
        cls = t.get("failure_class")
        if cls not in counts:
            raise ResultsTableError(
                f"{label}: infrastructure_error 시행에 원인 분류(failure_class)가 없다: {cls!r}. 지금의 eval.summarize로 다시 요약한다."
            )
        counts[cls] += 1
    return counts


def terminations(summary: Mapping[str, Any]) -> dict[str, Any]:
    """종료 사유별 시행 수: 정상 종료, 단계 한도, 그 밖(사유 이름별). 합은 전체 시행 수다."""
    out: dict[str, Any] = {"normal": 0, "step_limit": 0, "other": {}}
    for t in summary["trials"]:
        reason = t["termination_reason"]
        if reason in NORMAL_TERMINATIONS:
            out["normal"] += 1
        elif reason == STEP_LIMIT:
            out["step_limit"] += 1
        else:
            out["other"][reason] = out["other"].get(reason, 0) + 1
    out["other"] = dict(sorted(out["other"].items()))
    return out


def model_output_failures(label: str, summary: Mapping[str, Any]) -> dict[str, int]:
    return {c: n for c, n in infra_classes(label, summary).items() if c in fc.MODEL_OUTPUT}


def check_infra(label: str, summary: Mapping[str, Any], *, allow_transport: bool) -> dict[str, int]:
    counts = infra_classes(label, summary)
    if counts[fc.UNKNOWN]:
        raise ResultsTableError(
            f"{label}: 원인을 구분할 수 없는 infrastructure_error 시행이 {counts[fc.UNKNOWN]}개 있다. "
            "traceback을 읽고 eval/failure_classes.py의 분류표에 한 줄을 PR로 더한 뒤 다시 요약한다."
        )
    if counts[fc.TRANSPORT] and not allow_transport:
        raise ResultsTableError(
            f"{label}: 전송 장애 infrastructure_error 시행이 {counts[fc.TRANSPORT]}개 있다. 실행 전체를 새 이름으로 다시 돌린다. "
            "두 번 다시 돌려도 남았을 때만 --allow-infra-failure로 허용한다."
        )
    return counts


def slow_calls(label: str, summary: Mapping[str, Any]) -> int:
    """생성 시간이 30초를 넘은 호출 수 (에이전트 + 사용자). 호출 단위 재시도의 신호 (eval/records.py SLOW_CALL_SECONDS)."""
    try:
        return sum(t[role]["slow_calls"] for t in summary["trials"] for role in ("agent", "user"))
    except KeyError:
        raise ResultsTableError(f"{label}: 느린 호출 수(slow_calls)가 없다. 지금의 eval.summarize로 다시 요약한다.") from None


def capped_calls(label: str, summary: Mapping[str, Any]) -> dict[str, int]:
    """출력 상한(max_tokens)에 걸린 호출 수, 역할별. 상한 없이 돈 실행은 받지 않는다 (docs/design.md 8절 "출력 상한")."""
    counts = {}
    for role in ("agent", "user"):
        values = [t[role].get("capped_calls") for t in summary["trials"]]
        if any(v is None for v in values):
            raise ResultsTableError(
                f"{label}: 출력 상한에 걸린 호출 수(capped_calls)가 없다. max_tokens 없이 돈 실행이거나 옛 요약이다."
            )
        counts[role] = sum(values)
    return counts


def costs(summary: Mapping[str, Any]) -> dict[str, Any]:
    """호출 기록의 비용 (끊긴 시행의 호출도 들어간다). 호출 기록이 없던 때의 총연습은 None."""
    c = summary.get("call_costs")
    if c is None:
        return {"agent_cost": None, "total_cost": None, "unpriced_calls": None}
    log = c["log"]
    return {
        "agent_cost": log["cost_by_role"]["agent"],
        "total_cost": log["cost_usd"],
        "unpriced_calls": log["unknown_cost_calls"] + log["failed_calls"],
    }


def check_costs(label: str, summary: Mapping[str, Any], *, rehearsal: bool) -> None:
    """측정 실행은 호출 기록이 있어야 하고, 메시지에 있는 호출이 기록에서 빠지지 않아야 한다."""
    c = summary.get("call_costs")
    if c is None:
        if rehearsal:
            return
        raise ResultsTableError(f"{label}: 호출 기록의 비용(call_costs)이 없다. 호출 기록이 있는 실행을 지금의 eval.summarize로 요약한다.")
    if c["missing_calls"]:
        raise ResultsTableError(f"{label}: 메시지에 있는 호출 {c['missing_calls']}개가 호출 기록에 없다. 비용이 실제보다 적다.")


def check_no_trial_retries(label: str, summary: Mapping[str, Any]) -> None:
    if summary.get("max_retries") != 0:
        raise ResultsTableError(
            f"{label}: 시행 재시도를 끈 실행(max_retries 0)이 아니다: {summary.get('max_retries')!r}. "
            "시행 재시도는 모델 출력 실패를 지운다 (docs/design.md 8절)."
        )


def validate(
    runs: Mapping[str, Mapping[str, Any]],
    *,
    baseline: str,
    reference: Mapping[str, Any] | None = None,
    allow_infra_failure: frozenset[str] = frozenset(),
    rehearsal: bool = False,
) -> None:
    """rehearsal: 총연습. 모든 실행(참고값 포함)이 총연습 요약(배선 확인 실행, rehearsal True)이어야 한다.
    측정 실행과 섞지 않는다. 그 밖의 검사는 측정과 똑같이 한다."""
    if baseline not in runs:
        raise ResultsTableError(f"기준 실행 {baseline!r}이 없다 (있는 것: {sorted(runs)})")
    unknown = sorted(allow_infra_failure - set(runs))
    if unknown:
        raise ResultsTableError(f"--allow-infra-failure의 라벨이 실행에 없다: {unknown}")
    for label, s in runs.items():
        _check_kind(label, s, rehearsal)
        if s.get("condition") not in CONDITIONS:
            raise ResultsTableError(f"{label}: 조건 {s.get('condition')!r}은 결과표의 조건(A-E)이 아니다. 내장 에이전트는 --reference로 준다.")
        if s.get("guard") is None:
            raise ResultsTableError(f"{label}: 가드 집계(guard)가 없다")
        if "per_gate" not in (s["guard"].get("aggregate") or {}):
            raise ResultsTableError(f"{label}: 게이트별 수(guard.aggregate.per_gate)가 없다. 지금의 eval.summarize로 다시 요약한다.")
        check_complete(label, s)
        check_no_trial_retries(label, s)
        check_infra(label, s, allow_transport=label in allow_infra_failure)
        slow_calls(label, s)
        capped_calls(label, s)
        check_costs(label, s, rehearsal=rehearsal)
    check_comparable(runs)
    if reference is not None:
        if reference.get("condition") != REFERENCE_CONDITION:
            raise ResultsTableError(f"참고값은 내장 에이전트({REFERENCE_CONDITION}) 실행이어야 한다: {reference.get('condition')!r}")
        _check_kind("참고값", reference, rehearsal)
        check_complete("참고값", reference)
        check_no_trial_retries("참고값", reference)
        capped_calls("참고값", reference)
        check_infra("참고값", reference, allow_transport=False)
        check_costs("참고값", reference, rehearsal=rehearsal)
        check_reference_comparable({"참고값": reference, baseline: runs[baseline]})


def _check_kind(label: str, s: Mapping[str, Any], rehearsal: bool) -> None:
    if rehearsal:
        if s.get("measurement") is not False or s.get("rehearsal") is not True:
            raise ResultsTableError(f"{label}: --rehearsal에는 총연습 요약(eval.summarize --wiring-check --rehearsal-out)만 넣는다. 측정 실행과 섞지 않는다.")
    elif s.get("measurement") is not True:
        raise ResultsTableError(f"{label}: 측정 실행이 아니다 (배선 확인 실행이거나 measurement 값이 없다). 총연습이면 --rehearsal을 준다.")


# ---------------------------------------------------------------- 비교


def role_of(condition: str, base_condition: str) -> str:
    if condition == base_condition:
        return NOISE_FLOOR
    return PREREGISTERED.get((condition, base_condition), EXPLORATORY)


def compare(x: Mapping[str, Any], base: Mapping[str, Any], metric: str) -> dict[str, Any]:
    """x 대 base. 과제별 (x 통과율 - base 통과율)로 쌍체 부트스트랩, 과제별 승/무/패."""
    rx, rb = task_rates(x, metric), task_rates(base, metric)
    if set(rx) != set(rb):
        raise ResultsTableError("두 실행의 과제가 다르다")  # check_comparable이 먼저 막는다
    tasks = sorted(rx)
    diffs = [rx[t] - rb[t] for t in tasks]
    mean, lo, hi = paired_bootstrap(diffs)
    return {
        "metric": metric,
        "diff": mean,
        "ci_low": lo,
        "ci_high": hi,
        "wins": sum(d > 0 for d in diffs),
        "ties": sum(d == 0 for d in diffs),
        "losses": sum(d < 0 for d in diffs),
        "n_tasks": len(tasks),
    }


def default_comparisons(runs: Mapping[str, Mapping[str, Any]], baseline: str) -> list[tuple[str, str]]:
    """기준 실행 대 나머지 모두 + 사전 지정 비교 중 기준이 A가 아닌 것 (예: E 대 B)."""
    pairs = [(label, baseline) for label in runs if label != baseline]
    by_condition: dict[str, str] = {}
    for label, s in runs.items():
        by_condition.setdefault(s["condition"], label)  # 같은 조건이 여러 실행이면 먼저 준 것
    for (cx, cb) in PREREGISTERED:
        if cx in by_condition and cb in by_condition:
            pair = (by_condition[cx], by_condition[cb])
            if pair not in pairs and pair[0] != pair[1]:
                pairs.append(pair)
    return pairs


# ---------------------------------------------------------------- 표


GATE_COUNT_KEYS = ("checked", "would_block", "enforced", "undecidable")


def per_gate_table(runs: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, dict[str, int]]]:
    """게이트 ID -> 실행 라벨 -> 검사, 막았을, 실제 차단, 판정 불가 수.

    측정 게이트는 호출을 한 번도 보지 않았어도 0으로 넣는다 (어느 게이트가 안 걸렸는지도 보이게).
    """
    from eval.records import measurement_gate_ids

    seen = {g for s in runs.values() for g in s["guard"]["aggregate"]["per_gate"]}
    zero = dict.fromkeys(GATE_COUNT_KEYS, 0)
    return {
        gate: {label: {**zero, **s["guard"]["aggregate"]["per_gate"].get(gate, {})} for label, s in runs.items()}
        for gate in sorted(measurement_gate_ids() | seen)
    }


def run_row(label: str, s: Mapping[str, Any]) -> dict[str, Any]:
    agg = s.get("aggregate") or {}
    guard = (s.get("guard") or {}).get("aggregate") or {}
    trials = s["trials"]
    return {
        "label": label,
        "condition": s["condition"],
        "run_name": s.get("run_name"),
        "n_tasks": len(s["task_ids"]),
        "n_trials": len(trials),
        "num_trials": s["num_trials"],
        "final_pass_rate": pass_rate(s, "final"),
        "db_pass_rate": pass_rate(s, "db"),
        "pass_hat_k": {k: pass_hat_k(s, k) for k in range(1, s["num_trials"] + 1)},
        "n_not_scored": sum(not t.get("scored") for t in trials),
        "terminations": terminations(s),
        "model_output_failures": model_output_failures(label, s),
        "n_transport_failures_counted": infra_classes(label, s)[fc.TRANSPORT],
        "would_block": guard.get("would_block"),
        "enforced": guard.get("enforced"),
        "undecidable_gate": guard.get("undecidable_gate"),
        "undecidable_state_unavailable": guard.get("undecidable_state_unavailable"),
        "replan_limit_hits": guard.get("replan_limit_hits"),
        **costs(s),
        "n_retries": agg.get("n_retries"),
        "slow_calls": slow_calls(label, s),
        "capped_calls": capped_calls(label, s),
    }


def build_table(
    runs: Mapping[str, Mapping[str, Any]],
    *,
    baseline: str,
    comparisons: list[tuple[str, str]] | None = None,
    reference: Mapping[str, Any] | None = None,
    allow_infra_failure: frozenset[str] = frozenset(),
    rehearsal: bool = False,
) -> dict[str, Any]:
    validate(runs, baseline=baseline, reference=reference, allow_infra_failure=allow_infra_failure, rehearsal=rehearsal)
    pairs = comparisons if comparisons is not None else default_comparisons(runs, baseline)
    for x, b in pairs:
        if x not in runs or b not in runs or x == b:
            raise ResultsTableError(f"비교 {x}:{b}의 실행이 없거나 같은 실행이다")
    rows = [run_row(label, s) for label, s in runs.items()]
    comps = []
    for x, b in pairs:
        role = role_of(runs[x]["condition"], runs[b]["condition"])
        for metric in METRICS:
            comps.append({
                "compare": x,
                "baseline": b,
                "role": role,
                "note": EXPLORATORY_NOTE if role == EXPLORATORY else "",
                **compare(runs[x], runs[b], metric),
            })
    first = runs[baseline]
    return {
        "rehearsal": rehearsal,
        "provenance": {
            "runs": {label: s.get("run_name") for label, s in runs.items()},
            "split": one_split(runs),
            "measured_code_sha256": first.get("measured_code_sha256"),
            "gate_set_fingerprint": first.get("gate_set_fingerprint"),
            "tau2_commit": first.get("tau2_commit"),
            "our_commits": sorted({str(s.get("our_commit")) for s in runs.values()}),
            "agent_llm": first.get("agent_llm"),
            "user_llm": first.get("user_llm"),
            "bootstrap": {"n": N_BOOTSTRAP, "seed": BOOTSTRAP_SEED, "confidence": CONFIDENCE, "method": "percentile"},
            "allow_infra_failure": sorted(allow_infra_failure),
        },
        "baseline": baseline,
        "rows": rows,
        "reference": reference_row(reference) if reference is not None else None,
        "comparisons": comps,
        "per_gate": per_gate_table(runs),
    }


def reference_row(s: Mapping[str, Any]) -> dict[str, Any]:
    """내장 에이전트: 게이트가 없으므로 가드 열은 비운다."""
    trials = s["trials"]
    return {
        "label": "참고값 (내장 에이전트, 비교 조건 아님)",
        "condition": s["condition"],
        "run_name": s.get("run_name"),
        "n_tasks": len(s["task_ids"]),
        "n_trials": len(trials),
        "final_pass_rate": pass_rate(s, "final"),
        "db_pass_rate": pass_rate(s, "db"),
        "n_not_scored": sum(not t.get("scored") for t in trials),
        "terminations": terminations(s),
        "model_output_failures": model_output_failures("참고값", s),
        **costs(s),
        "capped_calls": capped_calls("참고값", s),
    }


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def _pp(v: float) -> str:
    return f"{v * 100:+.1f}%p"


MODEL_OUTPUT_HEADER = (
    "모델 출력 실패 (에이전트 빈 응답 / 시뮬레이터 빈 응답 / 형식 깨짐 / 에이전트 컨텍스트 초과 / 시뮬레이터 컨텍스트 초과)"
)


def _terminations(t: Mapping[str, Any]) -> str:
    """정상 종료 / 단계 한도 / 그 밖. 그 밖이 있으면 사유 이름과 수를 괄호에 적는다."""
    other = t["other"]
    names = f" ({', '.join(f'{k} {n}' for k, n in other.items())})" if other else ""
    return f"{t['normal']} / {t['step_limit']} / {sum(other.values())}{names}"


def _model_output(m: Mapping[str, int]) -> str:
    """에이전트 빈 응답 / 시뮬레이터 빈 응답 / 형식 깨짐 (에이전트 + 시뮬레이터) / 에이전트 컨텍스트 초과 / 시뮬레이터 컨텍스트 초과."""
    malformed = m.get(fc.AGENT_MALFORMED, 0) + m.get(fc.USER_MALFORMED, 0)
    return f"{m.get(fc.AGENT_EMPTY, 0)} / {m.get(fc.USER_EMPTY, 0)} / {malformed} / {m.get(fc.AGENT_CONTEXT, 0)} / {m.get(fc.USER_CONTEXT, 0)}"


def _cost(row: Mapping[str, Any], key: str) -> str:
    """달러. 비용을 모르는 호출(단가표에 없는 모델, 실패한 호출)이 있으면 전체 비용에 그 수를 함께 적는다."""
    if row[key] is None:
        return "기록 없음"
    unpriced = f" (+ 비용 모르는 호출 {row['unpriced_calls']})" if key == "total_cost" and row["unpriced_calls"] else ""
    return f"${row[key]:.2f}{unpriced}"


def _capped(c: Mapping[str, int]) -> str:
    return f"{c['agent']} / {c['user']}"


def format_markdown(table: Mapping[str, Any]) -> str:
    p = table["provenance"]
    lines = [f"# {REHEARSAL_BANNER}", ""] if table.get("rehearsal") else []
    lines += [
        "# 결과표",
        "",
        f"- 측정 코드 `{p['measured_code_sha256']}`, 게이트 묶음 `{p['gate_set_fingerprint']}`, τ²-bench `{p['tau2_commit']}`",
        f"- 과제 분할: {SPLIT_NAMES[p['split']]}",
        f"- 에이전트 `{p['agent_llm']}`, 사용자 시뮬레이터 `{p['user_llm']}`",
        f"- 기준 실행: {table['baseline']}. 부트스트랩: 과제 단위 쌍체, {p['bootstrap']['n']:,}번, 백분위 95% 구간, 시드 {p['bootstrap']['seed']}",
        "- 비용: 모델 호출 기록의 합계 (끊긴 시행의 호출 포함, 단가는 eval/prices.py).",
        "- 통과율: 과제 안에서 반복 시행을 먼저 평균하고 과제들을 같은 비중으로 평균한다. 채점 안 된 시행은 실패다.",
        "",
        "## 조건별: 결과",
        "",
        f"종료 사유의 정상 종료는 {', '.join(NORMAL_TERMINATIONS)}다. 그 밖의 `{INFRA_ERROR}`는 원인에 따라 모델 출력 실패나 전송 장애 열에 나뉘어 있다.",
        "",
        "| 실행 | 조건 | 과제 x 반복 | 최종 통과율 | DB 통과율 | pass^k (최종) | 종료 사유 (정상 종료 / 단계 한도 / 그 밖) | 채점 안 됨 "
        f"| {MODEL_OUTPUT_HEADER} | 전송 장애 (허용, 실패로 셈) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in table["rows"]:
        phk = ", ".join(f"{k}: {_pct(v)}" for k, v in r["pass_hat_k"].items())
        lines.append(
            f"| {r['label']} | {r['condition']} | {r['n_tasks']} x {r['num_trials']} | {_pct(r['final_pass_rate'])} | {_pct(r['db_pass_rate'])} "
            f"| {phk} | {_terminations(r['terminations'])} | {r['n_not_scored']} | {_model_output(r['model_output_failures'])} "
            f"| {r['n_transport_failures_counted']} |"
        )
    lines += [
        "",
        "## 조건별: 가드와 운영",
        "",
        "| 실행 | 조건 | 막았을/막은 호출 | 실제 차단 | 판정 불가 (게이트 / 상태 읽기) | 재계획 한도 도달 | 에이전트 비용 | 전체 비용 "
        "| 시행 재시도 | 느린 호출 (30초 초과) | 출력 상한에 걸린 호출 (에이전트 / 시뮬레이터) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in table["rows"]:
        lines.append(
            f"| {r['label']} | {r['condition']} | {r['would_block']} | {r['enforced']} "
            f"| {r['undecidable_gate']} / {r['undecidable_state_unavailable']} | {r['replan_limit_hits']} "
            f"| {_cost(r, 'agent_cost')} | {_cost(r, 'total_cost')} | {'기록 없음' if r['n_retries'] is None else r['n_retries']} "
            f"| {r['slow_calls']} | {_capped(r['capped_calls'])} |"
        )
    ref = table.get("reference")
    if ref is not None:
        lines += [
            "",
            "## 참고값",
            "",
            "내장 에이전트. 비교 조건이 아니므로 차이와 구간을 내지 않는다. 게이트가 없어 가드 열도 없다.",
            "",
            "| 실행 | 과제 수 / 시행 수 | 최종 통과율 | DB 통과율 | 종료 사유 (정상 종료 / 단계 한도 / 그 밖) | 채점 안 됨 "
            f"| {MODEL_OUTPUT_HEADER} | 에이전트 비용 | 전체 비용 | 출력 상한에 걸린 호출 (에이전트 / 시뮬레이터) |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            f"| {ref['run_name']} | {ref['n_tasks']} / {ref['n_trials']} | {_pct(ref['final_pass_rate'])} | {_pct(ref['db_pass_rate'])} "
            f"| {_terminations(ref['terminations'])} | {ref['n_not_scored']} | {_model_output(ref['model_output_failures'])} "
            f"| {_cost(ref, 'agent_cost')} | {_cost(ref, 'total_cost')} | {_capped(ref['capped_calls'])} |",
        ]
    lines += [
        "",
        "## 비교",
        "",
        "| 비교 | 역할 | 지표 | 차이 | 95% 구간 | 과제별 승/무/패 | 비고 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for c in table["comparisons"]:
        lines.append(
            f"| {c['compare']} 대 {c['baseline']} | {c['role']} | {METRICS[c['metric']]} | {_pp(c['diff'])} "
            f"| [{_pp(c['ci_low'])}, {_pp(c['ci_high'])}] | {c['wins']}/{c['ties']}/{c['losses']} | {c['note']} |"
        )
    labels = [r["label"] for r in table["rows"]]
    lines += [
        "",
        "## 게이트별 (보조 표)",
        "",
        "칸: 검사 / 막았을 / 실제 차단 / 판정 불가. 한 호출을 여러 게이트가 막으면 게이트마다 센다 (게이트별 합이 조건 합계보다 클 수 있다).",
        "기록 모드(A, B)에서는 실제 차단이 0이다.",
        "",
        "| 게이트 | " + " | ".join(f"{l} ({r['condition']})" for l, r in zip(labels, table["rows"])) + " |",
        "| --- | " + " | ".join("---" for _ in labels) + " |",
    ]
    for gate, by_label in table["per_gate"].items():
        cells = [" / ".join(str(by_label[l][k]) for k in GATE_COUNT_KEYS) for l in labels]
        lines.append(f"| `{gate}` | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 명령


def _label_path(text: str) -> tuple[str, Path]:
    label, sep, path = text.partition("=")
    if not sep or not label or not path:
        raise argparse.ArgumentTypeError(f"라벨=경로 형식이어야 한다: {text!r}")
    return label, Path(path)


def _pair(text: str) -> tuple[str, str]:
    x, sep, b = text.partition(":")
    if not sep or not x or not b:
        raise argparse.ArgumentTypeError(f"비교 라벨:기준 라벨 형식이어야 한다: {text!r}")
    return x, b


def load_summary(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="조건별 결과표와 쌍체 부트스트랩 비교")
    parser.add_argument("--run", type=_label_path, action="append", required=True, help="라벨=요약 JSON (여러 번)")
    parser.add_argument("--reference", type=Path, help="내장 에이전트 요약 JSON (참고값)")
    parser.add_argument("--baseline", help="기준 실행의 라벨 (기본: 조건 A인 첫 실행)")
    parser.add_argument("--compare", type=_pair, action="append", help="비교 라벨:기준 라벨. 주면 기본 비교 대신 이것만 낸다")
    parser.add_argument("--allow-infra-failure", action="append", default=[], help="두 번 다시 돌려도 infrastructure_error가 남은 실행의 라벨")
    parser.add_argument("--out", type=Path, required=True, help="출력 경로 (확장자 없이. .md와 .json을 만든다)")
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="총연습: 총연습 요약만 받고 '측정 아님 (총연습)'을 찍는다. 출력은 git이 무시하는 폴더나 저장소 밖에만 쓴다.",
    )
    args = parser.parse_args(argv)
    if args.rehearsal:
        try:
            check_rehearsal_path(args.out.parent)
        except RehearsalPathError as e:
            parser.exit(1, f"결과표를 만들지 않았다: {e}\n")

    labels = [label for label, _ in args.run]
    if len(set(labels)) != len(labels):
        parser.exit(1, "라벨이 겹친다\n")
    runs = {label: load_summary(path) for label, path in args.run}
    baseline = args.baseline or next((l for l, s in runs.items() if s.get("condition") == "A"), None)
    if baseline is None:
        parser.exit(1, "조건 A 실행이 없다. --baseline을 준다\n")
    md_path, json_path = args.out.with_suffix(".md"), args.out.with_suffix(".json")
    for p in (md_path, json_path):
        if p.exists():
            parser.exit(1, f"이미 있다 (덮어쓰지 않는다): {p}\n")
    try:
        table = build_table(
            runs,
            baseline=baseline,
            comparisons=args.compare,
            reference=load_summary(args.reference) if args.reference else None,
            allow_infra_failure=frozenset(args.allow_infra_failure),
            rehearsal=args.rehearsal,
        )
    except (ResultsTableError, IncomparableRunsError) as e:  # 검사 실패는 표를 만들지 않고 이유를 보인다
        parser.exit(1, f"결과표를 만들지 않았다: {type(e).__name__}: {e}\n")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(table, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(format_markdown(table), encoding="utf-8")
    print(format_markdown(table))
    return 0


if __name__ == "__main__":
    sys.exit(main())
