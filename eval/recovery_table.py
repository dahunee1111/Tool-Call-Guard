"""위반 시행 수, 차단 뒤 회복률, 시도율 (docs/design.md 8절 "기준선 뒤에 정한 실행 구성과 추가 분석"의 (1)-(3)).

입력은 eval.summarize가 만든 요약 JSON뿐이다. 원본 실행 기록은 읽지 않고 모델도 부르지 않는다.

사용법 (저장소 루트에서):
    PYTHONUTF8=1 uv run python -m eval.recovery_table \\
        --run C=results/dev/<C 요약>.json --run D=<D 요약>.json --run E=<E 요약>.json \\
        [--baseline A=results/dev/<A 요약>.json --baseline A2=<A 독립 반복>.json] --out results/tables/<이름>

시행 단위 정의 (guard.per_trial의 값)
- 차단 판정 시행: would_block >= 1
- 실제 차단 시행: enforced >= 1
- 위반 시행: would_block - enforced >= 1. 차단 판정인 호출이 도구에 전달됐다. 기록 모드에서는 차단 판정 시행과
  같고, 차단 모드에서는 0이어야 한다. 아니면 파일은 쓰되 맨 위에 경고를 적고 종료 코드 1로 끝낸다.
- 통과: eval.results_table.trial_passed. 채점 안 된 시행은 실패다.
- 오류로 끝난 시행(대화가 저장되지 않아 sim_id가 None인 infrastructure_error)은 실패로 센다. 차단이 있었는지는
  판정 기록에서 온 guard.discarded로 정한다. 시행 재시도가 0이라 버려진 시도 하나가 오류로 끝난 시행 하나다.
  회차는 알 수 없으므로 과제 단위로만 맞춘다 (docs/design.md 8절 "오류로 끝난 시행의 처리").

검사는 결과표와 같다 (results_table.validate). --run끼리, --baseline끼리는 check_comparable을 통과해야 하고,
두 묶음 사이에는 반복 수와 과제 목록만 달라도 된다 (집중 실험은 과제 5개 x 20회, 기준선은 30개 x 5회).
모든 실행의 과제는 한 분할(개발 집합 또는 시험 집합)에 속해야 하고, 표에 분할 이름을 적는다.
구간은 시행 단위 Clopper-Pearson 95% 구간이고 참고용이다. 유의성 검정은 하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import sys
from math import comb
from pathlib import Path
from typing import Any, Iterable, Mapping

from agents.graph import CONDITIONS
from eval import results_table as rt
from eval.compare_runs import IncomparableRunsError, check_comparable
from eval.splits import SPLIT_NAMES, SplitError, split_of
from tool_call_guard.core import Mode

CONFIDENCE = 0.95
NOT_APPLICABLE = "해당 없음"
MODE_NAMES = {Mode.RECORD: "기록", Mode.ENFORCE: "차단"}

Runs = Mapping[str, Mapping[str, Any]]


class RecoveryTableError(Exception):
    """표를 만들 수 없다 (자료가 어긋나거나 입력이 잘못됐다)."""


# ---------------------------------------------------------------- 구간


def _binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k), X ~ 이항(n, p)."""
    return sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def _bisect_decreasing(f, target: float) -> float:
    """[0, 1]에서 줄어드는 함수 f가 target이 되는 p."""
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if f(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson(k: int, n: int, confidence: float = CONFIDENCE) -> tuple[float, float] | None:
    """정확 이항 구간. 하한은 P(X >= k) = alpha/2, 상한은 P(X <= k) = alpha/2가 되는 p다. n이 0이면 None."""
    if not 0 <= k <= n:
        raise ValueError(f"0 <= k <= n이어야 한다: k={k}, n={n}")
    if n == 0:
        return None
    tail = (1 - confidence) / 2
    # P(X >= k) = tail 은 P(X <= k-1) = 1 - tail 과 같다. 두 누적확률 모두 p가 커지면 줄어든다.
    low = 0.0 if k == 0 else _bisect_decreasing(lambda p: _binom_cdf(k - 1, n, p), 1 - tail)
    high = 1.0 if k == n else _bisect_decreasing(lambda p: _binom_cdf(k, n, p), tail)
    return low, high


# ---------------------------------------------------------------- 검사


def mode_of(summary: Mapping[str, Any]) -> Mode:
    return CONDITIONS[summary["condition"]].mode


def check_split(runs: Iterable[Mapping[str, Any]]) -> str:
    """모든 실행의 과제 목록, 시행, 가드 자료의 과제 ID가 한 분할에 속하는지 보고 그 이름을 돌려준다. 섞이면 예외."""
    ids: set[str] = set()
    for s in runs:
        guard = s.get("guard") or {}
        rows = [*s["trials"], *(guard.get("per_trial") or []), *(guard.get("discarded") or [])]
        ids.update(str(i) for i in [*(s.get("task_ids") or []), *(r["task_id"] for r in rows)])
    return split_of(ids)


def validate(runs: Runs, baselines: Runs) -> None:
    if not runs:
        raise RecoveryTableError("--run 실행이 없다")
    both = sorted(set(runs) & set(baselines))
    if both:
        raise RecoveryTableError(f"--run과 --baseline에 같은 라벨이 있다: {both}")
    everything = {**runs, **baselines}
    seen: dict[str, str] = {}
    for label, s in everything.items():  # 같은 실행을 두 번 넣으면 합계가 두 배가 된다
        source = s.get("source_sha256")
        if source is not None and source in seen:
            raise RecoveryTableError(f"{seen[source]}와 {label}이 같은 실행이다 (source_sha256이 같다)")
        seen[source] = label

    # 결과표와 같은 검사: 측정 실행, 과제 x 반복, 시행 재시도 0, 전송 장애, 비용 대조, 묶음 안의 비교 가능성
    rt.validate(runs, baseline=next(iter(runs)))
    if baselines:
        rt.validate(baselines, baseline=next(iter(baselines)))
        enforcing = [label for label, s in baselines.items() if mode_of(s) is not Mode.RECORD]
        if enforcing:
            raise RecoveryTableError(f"--baseline에는 기록 모드 실행만 넣는다: {enforcing}")
        # 두 묶음 사이: 반복 수와 과제 목록을 뺀 나머지가 같아야 한다 (두 값을 같은 값으로 덮어 비교에서 뺀다).
        # 과제 목록은 모든 실행의 합집합으로 덮는다: 두 묶음의 분할이 다르면 여기서도 거부된다.
        all_ids = sort_tasks(_task_ids(everything))
        check_comparable({label: {**s, "num_trials": 0, "task_ids": all_ids} for label, s in everything.items()})
        extra = _task_ids(runs) - _task_ids(baselines)
        if extra:
            raise RecoveryTableError(f"--run의 과제가 --baseline에 없다: {sort_tasks(extra)}")


def _task_ids(runs: Runs) -> set[str]:
    return {str(i) for s in runs.values() for i in s["task_ids"]}


def sort_tasks(ids: Iterable[str]) -> list[str]:
    return sorted(ids, key=lambda i: (0, int(i), i) if i.isdigit() else (1, 0, i))


# ---------------------------------------------------------------- 시행 단위


def discarded_by_task(label: str, summary: Mapping[str, Any]) -> dict[str, list[Mapping[str, Any]]]:
    """과제 ID -> 버려진 시도의 줄 (guard.discarded)."""
    guard = summary["guard"]
    discarded = guard.get("discarded")
    if discarded is None:
        if guard["aggregate"]["discarded_records"]:
            raise RecoveryTableError(
                f"{label}: 버려진 시도의 판정 기록이 {guard['aggregate']['discarded_records']}줄 있는데 목록(guard.discarded)이 없다. "
                "지금의 eval.summarize로 다시 요약한다."
            )
        discarded = []  # 목록을 넣기 전의 요약(12-24)이고 버려진 기록이 없다
    out: dict[str, list[Mapping[str, Any]]] = {}
    for d in discarded:
        out.setdefault(str(d["task_id"]), []).append(d)
    return out


def _row(label: str, where: str, task_id: str, counts: Mapping[str, Any], enforcing: bool, *, final: bool, db: bool) -> dict[str, Any]:
    would_block, enforced = counts["would_block"], counts["enforced"]
    if enforced > would_block or (enforced and not enforcing):
        raise RecoveryTableError(f"{label}: {where}의 실제 차단 수({enforced})가 차단 판정 수({would_block})나 모드와 맞지 않는다")
    return {
        "task_id": task_id,
        "would_block": would_block >= 1,
        "enforced": enforced >= 1,
        "violation": would_block - enforced >= 1,
        "final": final,
        "db": db,
        "error": False,  # 오류로 끝난 시행인가
        "error_with_records": False,  # 그중 판정 기록이 있던 시행인가
    }


NO_DECISIONS = {"would_block": 0, "enforced": 0}


def trial_rows(label: str, summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    """시행마다 한 줄 (과제, 차단 판정, 실제 차단, 위반, 최종 통과, DB 통과).

    trials와 guard.per_trial을 (과제, 회차)로 맞춘다. 오류로 끝난 시행은 guard.discarded와 과제 단위로 맞춘다.
    """
    per_trial = summary["guard"].get("per_trial")
    if per_trial is None:
        raise RecoveryTableError(f"{label}: 시행별 가드 자료(guard.per_trial)가 없다")
    guard = {(str(g["task_id"]), g["trial"]): g for g in per_trial}
    if len(guard) != len(per_trial):
        raise RecoveryTableError(f"{label}: guard.per_trial에 같은 시행이 두 번 있다")
    trials = {(str(t["task_id"]), t["trial"]): t for t in summary["trials"]}  # 중복은 check_complete가 막았다
    if set(trials) != set(guard):
        raise RecoveryTableError(
            f"{label}: trials와 guard.per_trial의 시행이 다르다 (trials에만 {sorted(set(trials) - set(guard))[:5]}, "
            f"guard에만 {sorted(set(guard) - set(trials))[:5]})"
        )
    enforcing = mode_of(summary) is Mode.ENFORCE
    rows, n_errors = [], {}
    for key, t in trials.items():
        no_sim_id = guard[key]["sim_id"] is None
        if no_sim_id and t["termination_reason"] == rt.INFRA_ERROR:
            n_errors[key[0]] = n_errors.get(key[0], 0) + 1
            continue
        # 오류가 아닌데 sim_id가 없으면 에이전트가 답하기 전에 끝난 대화다: 판정이 없었다
        counts = NO_DECISIONS if no_sim_id else guard[key]
        rows.append(_row(label, f"시행 {key}", key[0], counts, enforcing, final=rt.trial_passed(t, "final"), db=rt.trial_passed(t, "db")))

    discarded = discarded_by_task(label, summary)
    for task in sort_tasks({*n_errors, *discarded}):
        attempts, n = discarded.get(task, []), n_errors.get(task, 0)
        if len(attempts) > n:
            raise RecoveryTableError(f"{label}: 과제 {task}의 버려진 시도({len(attempts)})가 오류로 끝난 시행({n})보다 많다")
        # 남은 오류 시행은 판정 기록이 없다: 쓰기 호출 판정이 0번이었다
        for i, counts in enumerate([*attempts, *[NO_DECISIONS] * (n - len(attempts))]):
            row = _row(label, f"과제 {task}의 버려진 시도", task, counts, enforcing, final=False, db=False)
            rows.append({**row, "error": True, "error_with_records": i < len(attempts)})

    for task, rs in by_task(rows).items():
        if len(rs) != summary["num_trials"]:
            raise RecoveryTableError(f"{label}: 과제 {task}의 시행 줄이 {len(rs)}개다 ({summary['num_trials']}개여야 한다)")
    return rows


def pass_cell(rows: Iterable[Mapping[str, Any]], which: str) -> dict[str, Any]:
    """which("enforced" 또는 "would_block")가 참인 시행 가운데 통과 수, 비율, 구간."""
    picked = [r for r in rows if r[which]]
    n = len(picked)
    cell: dict[str, Any] = {"n": n}
    for metric in rt.METRICS:
        k = sum(r[metric] for r in picked)
        low, high = clopper_pearson(k, n) or (None, None)
        cell[metric] = {"passed": k, "rate": k / n if n else None, "ci_low": low, "ci_high": high}
    return cell


def by_task(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    return {t: [r for r in rows if r["task_id"] == t] for t in sort_tasks({r["task_id"] for r in rows})}


def rate_block(rows: list[dict[str, Any]], which: str) -> dict[str, Any]:
    return {"total": pass_cell(rows, which), "by_task": {t: pass_cell(rs, which) for t, rs in by_task(rows).items()}}


# ---------------------------------------------------------------- 표


def build_table(runs: Runs, baselines: Runs | None = None) -> dict[str, Any]:
    baselines = baselines or {}
    split = check_split([*runs.values(), *baselines.values()])
    validate(runs, baselines)
    everything = {**runs, **baselines}
    rows = {label: trial_rows(label, s) for label, s in everything.items()}
    recording = [label for label, s in everything.items() if mode_of(s) is Mode.RECORD]

    run_rows, warnings = [], []
    for label, s in everything.items():
        counts = {f"{k}_trials": sum(r[k] for r in rows[label]) for k in ("violation", "would_block", "enforced")}
        run_rows.append({
            "label": label,
            "group": "run" if label in runs else "baseline",
            "condition": s["condition"],
            "mode": MODE_NAMES[mode_of(s)],
            "run_name": s.get("run_name"),
            "source_sha256": s.get("source_sha256"),
            "our_commit": s.get("our_commit"),
            "n_tasks": len(s["task_ids"]),
            "num_trials": s["num_trials"],
            **counts,
            "error_trials": sum(r["error"] for r in rows[label]),
            "error_trials_with_records": sum(r["error_with_records"] for r in rows[label]),
        })
        if label not in recording and counts["violation_trials"]:
            warnings.append(
                f"{label}: 차단 모드인데 위반 시행이 {counts['violation_trials']}개 있다 (0이어야 한다). "
                "차단 판정인 호출이 도구에 전달됐다. 이 실행의 결과를 쓰기 전에 원인을 찾는다."
            )

    totals = []
    for group, members in (("run", runs), ("baseline", baselines)):
        labels = [label for label in members if label in recording]
        if labels:
            totals.append({"group": group, "labels": labels, **pass_cell([r for l in labels for r in rows[l]], "would_block")})

    def attempts(labels: Iterable[str], task: str) -> dict[str, int]:
        rs = [r for l in labels for r in rows[l] if r["task_id"] == task]
        return {"would_block_trials": sum(r["would_block"] for r in rs), "n_trials": len(rs)}

    first = next(iter(runs.values()))
    return {
        "warnings": warnings,
        "provenance": {
            "split": split,
            **{k: first.get(k) for k in ("measured_code_sha256", "gate_set_fingerprint", "tau2_commit", "agent_llm", "user_llm")},
            "interval": {"method": "clopper-pearson", "confidence": CONFIDENCE, "unit": "trial"},
        },
        "runs": run_rows,
        "recovery": {l: rate_block(rows[l], "enforced") for l in everything if l not in recording},
        "reference": {"runs": {l: rate_block(rows[l], "would_block") for l in recording}, "totals": totals},
        "attempts": {
            t: {"runs": {l: attempts([l], t) for l in runs}, "baseline": attempts(baselines, t) if baselines else None}
            for t in sort_tasks(_task_ids(runs))
        },
    }


def _cell(cell: Mapping[str, Any]) -> str:
    """n | 최종 통과 수, 비율, 구간 | DB 통과 수, 비율, 구간."""
    out = [str(cell["n"])]
    for metric in rt.METRICS:
        m = cell[metric]
        if cell["n"] == 0:
            out += [str(m["passed"]), NOT_APPLICABLE, NOT_APPLICABLE]
        else:
            out += [str(m["passed"]), rt._pct(m["rate"]), f"[{rt._pct(m['ci_low'])}, {rt._pct(m['ci_high'])}]"]
    return " | ".join(out)


def _rate_header(n_name: str) -> list[str]:
    return [
        f"| 실행 | 과제 | {n_name} | 통과 (최종) | 비율 (최종) | 95% 구간 (최종) | 통과 (DB) | 비율 (DB) | 95% 구간 (DB) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]


INTERVAL_NOTE = (
    "구간은 시행 단위 정확 이항(Clopper-Pearson) 95% 구간이고 참고용이다. 같은 과제의 시행은 독립이 아니다. "
    "조건 간 유의성 검정은 하지 않는다 (docs/design.md 8절)."
)


def format_markdown(table: Mapping[str, Any]) -> str:
    p = table["provenance"]
    lines = [f"**경고: {w}**\n" for w in table["warnings"]]
    lines += [
        "# 위반 시행, 차단 뒤 회복률, 시도율",
        "",
        f"- 측정 코드 `{p['measured_code_sha256']}`, 게이트 묶음 `{p['gate_set_fingerprint']}`, τ²-bench `{p['tau2_commit']}`",
        f"- 과제 분할: {SPLIT_NAMES[p['split']]}",
        f"- 에이전트 `{p['agent_llm']}`, 사용자 시뮬레이터 `{p['user_llm']}`",
        "- 정의: docs/design.md 8절 \"기준선 뒤에 정한 실행 구성과 추가 분석\"의 추가 분석 (1)-(3). 채점 안 된 시행은 실패다.",
        "",
        "## 실행별 시행 수",
        "",
        "위반 시행: 차단 판정인 쓰기 호출이 하나라도 도구에 전달된 시행. 기록 모드에서는 차단 판정 시행과 같고, 차단 모드에서는 0이어야 한다.",
        "",
        "| 실행 | 묶음 | 조건 | 모드 | 과제 x 반복 | 위반 시행 | 차단 판정 시행 | 실제 차단 시행 | 오류로 끝난 시행 | 그중 판정 기록이 있던 시행 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {r['label']} | --{r['group']} | {r['condition']} | {r['mode']} | {r['n_tasks']} x {r['num_trials']} "
        f"| {r['violation_trials']} | {r['would_block_trials']} | {r['enforced_trials']} "
        f"| {r['error_trials']} | {r['error_trials_with_records']} |"
        for r in table["runs"]
    ]
    lines += ["", "오류로 끝난 시행은 실패로 세고, 차단 여부는 판정 기록으로 과제 단위로 센다."]

    lines += ["", "## 차단 뒤 회복률 (차단 모드)", ""]
    if table["recovery"]:
        lines += ["실제 차단이 한 번 이상 있었던 시행 가운데 통과한 시행. 합계는 시행을 합쳐 센 값이다.", "", *_rate_header("실제 차단 시행 n")]
        for label, block in table["recovery"].items():
            lines.append(f"| {label} | 합계 | {_cell(block['total'])} |")
            lines += [f"| {label} | {t} | {_cell(c)} |" for t, c in block["by_task"].items()]
        lines += ["", INTERVAL_NOTE]
    else:
        lines.append("차단 모드 실행이 없다.")

    ref = table["reference"]
    lines += ["", "## 기준값 (기록 모드)", ""]
    if ref["runs"]:
        lines += ["차단 판정(막았을 호출)이 한 번 이상 있었던 시행 가운데 통과한 시행. 막지 않았을 때의 값이다.", "", *_rate_header("차단 판정 시행 n")]
        zero = []
        for label, block in ref["runs"].items():
            lines.append(f"| {label} | 합계 | {_cell(block['total'])} |")
            lines += [f"| {label} | {t} | {_cell(c)} |" for t, c in block["by_task"].items() if c["n"]]
            zero.append(f"{label}: {', '.join(t for t, c in block['by_task'].items() if not c['n']) or '없음'}")
        lines += [f"| --{t['group']} 묶음 합계 ({' + '.join(t['labels'])}) | 합계 | {_cell(t)} |" for t in ref["totals"]]
        lines += ["", f"차단 판정 시행이 0인 과제 (비율 {NOT_APPLICABLE}). " + ". ".join(zero) + ".", "", INTERVAL_NOTE]
    else:
        lines.append("기록 모드 실행이 없다.")

    labels = [r["label"] for r in table["runs"] if r["group"] == "run"]
    base = [r["label"] for r in table["runs"] if r["group"] == "baseline"]
    heads = [*labels, *([f"기준선 ({' + '.join(base)})"] if base else [])]
    lines += [
        "",
        "## 시도율",
        "",
        "칸: 차단 판정 시행 수 / 시행 수. 첫 차단 전까지는 조건 A와 C, D, E의 입력이 같으므로 비슷해야 한다.",
        "",
        "| 과제 | " + " | ".join(heads) + " |",
        "| --- | " + " | ".join("---" for _ in heads) + " |",
    ]
    all_zero = []
    for task, a in table["attempts"].items():
        cells = [*(a["runs"][l] for l in labels), *([a["baseline"]] if base else [])]
        if any(c["would_block_trials"] for c in cells):
            lines.append(f"| {task} | " + " | ".join(f"{c['would_block_trials']}/{c['n_trials']}" for c in cells) + " |")
        else:
            all_zero.append(task)
    lines += ["", f"모든 열이 0인 과제: {', '.join(all_zero) or '없음'}."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 명령


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="위반 시행 수, 차단 뒤 회복률, 시도율")
    parser.add_argument("--run", type=rt._label_path, action="append", required=True, help="라벨=요약 JSON (여러 번, 조건 A-E)")
    parser.add_argument("--baseline", type=rt._label_path, action="append", default=[], help="라벨=요약 JSON (여러 번, 기록 모드만)")
    parser.add_argument("--out", type=Path, required=True, help="출력 경로 (확장자 없이. .md와 .json을 만든다)")
    args = parser.parse_args(argv)

    for given in (args.run, args.baseline):
        if len({label for label, _ in given}) != len(given):
            parser.exit(1, "라벨이 겹친다\n")
    md_path, json_path = args.out.with_suffix(".md"), args.out.with_suffix(".json")
    for p in (md_path, json_path):
        if p.exists():
            parser.exit(1, f"이미 있다 (덮어쓰지 않는다): {p}\n")
    try:
        table = build_table(
            {label: rt.load_summary(path) for label, path in args.run},
            {label: rt.load_summary(path) for label, path in args.baseline},
        )
    except (RecoveryTableError, rt.ResultsTableError, IncomparableRunsError, SplitError) as e:
        parser.exit(1, f"표를 만들지 않았다: {type(e).__name__}: {e}\n")
    text = format_markdown(table)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(table, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(text, encoding="utf-8")
    print(text)
    return 1 if table["warnings"] else 0


if __name__ == "__main__":
    sys.exit(main())
