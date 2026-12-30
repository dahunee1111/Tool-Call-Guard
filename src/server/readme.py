"""README의 결과 절을 보고용 응답에서 만든다. 화면의 숫자와 같은 규칙이다 (docs/design-site.md 결정 3).

    PYTHONUTF8=1 PYTHONPATH=src uv run python -m server.readme --check    새로 만든 절이 README의 것과 같은지 본다
    PYTHONUTF8=1 PYTHONPATH=src uv run python -m server.readme --write    README의 절을 새로 만든 것으로 바꾼다

숫자, 모델 이름, 조건의 이름표는 모두 응답에서 온다. 문장은 고정이고, 문장이 기대는 사실이 응답에서 성립하지 않으면
절을 만들지 않는다. results/의 파일만 읽는다. τ²-bench의 데이터와 키가 없어도 돌고, 모델을 부르지 않는다.
실패하면 이유를 표준 오류에 쓰고 코드 1로 끝낸다.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from difflib import unified_diff
from pathlib import Path
from typing import TypeVar

from server.report_models import Comparison, GatesOut, Interval, Num, OverviewOut, ResultRow, ResultsOut, ViolationRow

ROOT = Path(__file__).resolve().parents[2]
START = "<!-- 결과 절 시작: python -m server.readme --write 로 만듦. 손으로 고치지 않음 -->"
END = "<!-- 결과 절 끝 -->"

Row = TypeVar("Row", ResultRow, ViolationRow, Comparison)


class ReadmeError(Exception):
    pass


# ---------------------------------------------------------------- 표기


def count(n: Num) -> str:
    return f"{n.value:,}"


def percent(n: Num) -> str:
    return f"{n.value * 100:.1f}%"


def signed(n: Num) -> str:
    text = f"{n.value * 100:+.1f}"
    return "+0.0" if text == "-0.0" else text


def interval(i: Interval) -> str:
    return f"{i.confidence.value * 100:.0f}% 구간 [{signed(i.low)}, {signed(i.high)}]"


# ---------------------------------------------------------------- 결과 절


def _condition(rows: Iterable[Row], condition: str) -> Row:
    """그 조건의 첫 줄. 개발의 A는 둘이고 첫째가 기준이다."""
    for row in rows:
        if row.condition == condition:
            return row
    raise ReadmeError(f"응답에 조건 {condition}의 줄이 없다")


def _need(holds: bool, sentence: str) -> None:
    if not holds:
        raise ReadmeError(f"응답이 달라져 이 문장이 맞지 않는다. server/readme.py의 문장을 다시 써야 한다: {sentence}")


def section(overview: OverviewOut, results: ResultsOut, gates: GatesOut) -> str:
    """표시 줄 둘 사이에 들어갈 글. LF이고 줄바꿈으로 끝난다."""
    how = results.measurement
    off, on = (_condition(overview.covered_violations, c) for c in "AE")
    pairs = [c for c in overview.main_comparisons if (c.compare, c.baseline) == ("E", "A")]
    main = {c.split: c for c in pairs}
    splits = {s.split: s for s in results.splits}
    if not main.keys() == splits.keys() == {"dev", "test"}:
        raise ReadmeError("응답에 개발과 시험의 E 대 A 비교나 결과가 없다")
    if len(pairs) != len(main):
        raise ReadmeError("응답에 같은 집합의 E 대 A 비교가 둘 이상이다")
    if other := [c.metric for c in pairs if c.metric != "final"]:
        raise ReadmeError(f"E 대 A 비교의 지표가 최종 통과율(final)이 아니다: {other}")
    test_a = _condition(splits["test"].covered_violations, "A")

    _need(how.agent_thinking.value == "disabled", "에이전트는 …(추론 끔)")
    _need(how.num_trials.value == 5, "5번 모두 통과는 다섯 시행을 전부 통과한 과제의 비율")
    _need(off.n_trials.value == on.n_trials.value and off.violation_trials.value >= 1 and on.violation_trials.value == 0,
          "위반이 실행된 시행은 개발 집합 … 가운데 가드를 끄면 …, 켜면 0개")
    _need([r.condition for r in results.recovery] == ["C", "D", "E"], "막기만 하면 …, 이유를 알려 주면 …, 고치는 법까지 알려 주면 …")
    _need(len({(r.n_tasks.value, r.trials_per_task.value) for r in results.recovery}) == 1, "개발 과제 …개를 …번씩 돌린 집중 실험")
    _need(gates.gold_replay.blocked.value == 0, "잘못 막은 것은 0개")
    _need(gates.precision.correct.value == gates.precision.total.value == gates.totals.would_block.value,
          "막았거나 막았을 호출 …개는 … 모두 위반이 맞았습니다")
    for c in main.values():
        _need(c.interval.low.value < 0 < c.interval.high.value, "최종 통과율은 올리지 못했습니다 … 두 구간 모두 0을 포함합니다")

    table = []
    for split, name in (("dev", "개발"), ("test", "시험")):
        for condition in "ABE":
            row, violations = _condition(splits[split].rows, condition), _condition(splits[split].covered_violations, condition)
            _need(row.run == violations.run, "표의 통과율과 위반 수는 같은 실행의 것")
            cells = (name, row.label, count(row.n_trials), percent(row.final), percent(row.pass_hat_5), count(violations.violation_trials))
            table.append(f"| {' | '.join(cells)} |")

    dev, test, trials = overview.tasks.dev, overview.tasks.test, count(how.num_trials)
    block_only, reason, fix = (f"{count(r.n)}개 가운데 {count(r.passed)}개" for r in results.recovery)
    focus, spend = results.recovery[0], overview.spend
    lines = [
        f"τ²-bench 항공 도메인의 과제 {dev.value + test.value}개를 공식 분할대로 개발 {count(dev)}개와 시험 {count(test)}개로 나눴습니다. "
        "게이트는 개발 집합만 보고 만들었고, 시험 집합은 설정을 고정한 뒤 한 번만 돌렸습니다. "
        f"두 집합 전체를 돌린 실행은 조건마다 과제당 {trials}번씩 돌렸습니다. "
        f"에이전트는 `{how.agent_llm.value}`(추론 끔), 사용자 역은 `{how.user_llm.value}`입니다.",
        "",
        "**보인 것**",
        "",
        f"- 게이트가 다루는 위반이 실행된 시행은 개발 집합 {count(off.n_trials)}시행 가운데 "
        f"가드를 끄면 {count(off.violation_trials)}개, 켜면 {count(on.violation_trials)}개였습니다.",
        f"- 막힌 뒤에 과제를 끝낸 시행은 막기만 하면 {block_only}, 이유를 알려 주면 {reason}, 고치는 법까지 알려 주면 {fix}였습니다. "
        f"위반이 나오는 개발 과제 {count(focus.n_tasks)}개를 {count(focus.trials_per_task)}번씩 돌린 집중 실험입니다.",
        f"- 과제의 정답 쓰기 호출 {count(gates.gold_replay.total)}개를 게이트에 넣었을 때 잘못 막은 것은 {count(gates.gold_replay.blocked)}개입니다. "
        f"측정 실행에서 게이트가 막았거나 막았을 호출 {count(gates.precision.total)}개는 정책 원문과 초기 데이터로 다시 판정했을 때 모두 위반이 맞았습니다. "
        f"다만 차단은 게이트 {count(gates.scope.blocking_gates)}개에서만 나왔습니다.",
        "",
        "**보이지 못한 것**",
        "",
        "- 최종 통과율은 올리지 못했습니다. 가드를 켠 조건(E)과 끈 조건(A)의 차이는 "
        f"개발 집합 {signed(main['dev'].diff)}%p ({interval(main['dev'].interval)}), "
        f"시험 집합 {signed(main['test'].diff)}%p ({interval(main['test'].interval)})로 두 구간 모두 0을 포함합니다. "
        f"게이트가 다루는 위반이 드물었습니다. 시험 집합의 조건 A {count(test_a.n_trials)}시행 가운데 {count(test_a.violation_trials)}개였습니다.",
        f"- 게이트가 다루지 않는 위반은 가드를 켜도 실행됩니다. 시험 집합의 세 조건을 합쳐 {count(overview.uncovered_trials)}개 시행에서 나왔습니다.",
        "",
        "| 집합 | 조건 | 시행 | 최종 통과율 | 5번 모두 통과 | 위반이 실행된 시행 |",
        "| --- | --- | --- | --- | --- | --- |",
        *table,
        "",
        "A는 가드를 끈 기준, B는 게이트의 규칙을 시스템 프롬프트에 적은 조건, E는 가드를 켜고 이유와 고치는 법을 돌려주는 조건입니다. "
        "A와 B에서도 게이트는 돌지만 기록만 하고 막지 않습니다. "
        "5번 모두 통과는 다섯 시행을 전부 통과한 과제의 비율이고, 보조 지표라서 구간은 계산하지 않았습니다.",
        "",
        f"유료 실행 {count(spend.runs)}번, 모델 호출 {count(spend.calls)}번, 비용 {spend.cost.value:.2f}달러입니다.",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- README


def split_readme(text: str) -> tuple[str, str, str]:
    """(시작 표시 줄까지, 결과 절, 끝 표시 줄부터). 줄바꿈은 받은 그대로 둔다."""
    lines = text.splitlines(keepends=True)
    at = {mark: [i for i, line in enumerate(lines) if line.rstrip("\r\n") == mark] for mark in (START, END)}
    for mark, found in at.items():
        if len(found) != 1:
            raise ReadmeError(f"README에 표시 줄이 {len(found)}개다 (하나여야 한다): {mark}")
    [start], [end] = at[START], at[END]
    if end < start:
        raise ReadmeError("README의 표시 줄 둘의 순서가 바뀌었다")
    return "".join(lines[: start + 1]), "".join(lines[start + 1 : end]), "".join(lines[end:])


def run(argv: list[str] | None = None) -> str:
    """명령을 하고 끝에 보여 줄 한 줄을 준다."""
    from server.airline import airline_gate_infos
    from server.report import build_report
    from server.report_files import ReportDataError

    parser = argparse.ArgumentParser(prog="python -m server.readme", description="README의 결과 절")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--check", action="store_true", help="새로 만든 절이 README의 것과 같은지 본다. 다르면 코드 1")
    what.add_argument("--write", action="store_true", help="README의 절을 새로 만든 것으로 바꾼다")
    parser.add_argument("--readme", type=Path, default=ROOT / "README.md", help="README 파일 (기본: 이 저장소의 것)")
    parser.add_argument("--results", type=Path, default=ROOT / "results", help="결과 폴더 (기본: 이 저장소의 results/)")
    args = parser.parse_args(argv)

    try:
        before, old, after = split_readme(args.readme.read_bytes().decode("utf-8"))
        report = build_report(args.results, airline_gate_infos())
    except (OSError, UnicodeDecodeError, ReportDataError) as e:
        raise ReadmeError(str(e)) from e
    new = section(report.overview, report.results, report.gates)
    if args.check:
        now = old.replace("\r\n", "\n")
        if now != new:
            changed = [line for line in unified_diff(now.splitlines(), new.splitlines(), "README", "새로 만든 것", n=0, lineterm="")]
            raise ReadmeError("\n".join(["README의 결과 절이 응답에서 만든 것과 다르다. --write로 다시 쓴다", *changed]))
        return f"README의 결과 절이 응답에서 만든 것과 같다: {len(new.splitlines())}줄"
    newline = "\r\n" if before.endswith("\r\n") else "\n"
    try:
        args.readme.write_bytes((before + new.replace("\n", newline) + after).encode("utf-8"))
    except OSError as e:
        raise ReadmeError(f"README를 쓰지 못했다: {e}") from e
    return f"README의 결과 절을 썼다: {len(new.splitlines())}줄, {args.readme}"


def main(argv: list[str] | None = None) -> None:
    sys.stdout.reconfigure(errors="replace")  # 콘솔의 인코딩에 없는 글자가 있어도 멈추지 않는다
    sys.stderr.reconfigure(errors="replace")
    try:
        print(run(argv))
    except ReadmeError as e:
        raise SystemExit(f"README 실패: {e}") from None


if __name__ == "__main__":
    main()
