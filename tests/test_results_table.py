"""결과표와 통계 (eval/results_table.py). 가짜 요약 자료로 시험한다."""

import json
from math import isclose

import pytest

from eval import results_table as rt
from eval.compare_runs import IncomparableRunsError

SETTINGS = dict(
    measured_code_sha256="h" * 64, gate_set_fingerprint="f" * 64, tau2_commit="c93a161",
    agent_llm="claude-haiku-5-5", agent_llm_args={"thinking": {"type": "disabled"}},
    user_llm="claude-haiku-5-5", user_llm_args={"thinking": {"type": "disabled"}},
    max_steps=200, max_replans=3, max_retries=0, seed=300,
)

# 결과 기호: "P" 통과(보상 1, DB 1), "D" DB만 통과(보상 0), "F" 실패, "U" 채점 안 됨,
# infrastructure_error: "I" 전송 장애, "X" 에이전트 빈 응답, "Y" 시뮬레이터 빈 응답, "M" 에이전트 형식 깨짐,
# "C" 에이전트 컨텍스트 초과, "Q" 구분 불가
INFRA_CODES = {"I": "transport", "X": "agent_empty", "Y": "user_empty", "M": "agent_malformed", "C": "agent_context_exceeded", "Q": "unknown"}


def trial(task, i, code, cost=0.01):
    scored = code in "PDF"
    reward = {"P": 1.0, "D": 0.0, "F": 0.0}.get(code)
    db = {"P": 1.0, "D": 1.0, "F": 0.0}.get(code)
    return {
        "task_id": task, "trial": i, "scored": scored, "reward": reward, "db": db, "communicate": reward if scored else None,
        "termination_reason": "infrastructure_error" if code in INFRA_CODES else {"U": "max_steps"}.get(code, "user_stop"),
        "failure_class": INFRA_CODES.get(code),
        "agent": {"cost": cost, "slow_calls": 0, "capped_calls": 0}, "user": {"cost": cost / 2, "slow_calls": 0, "capped_calls": 0},
    }


def summary(condition, outcomes, *, name=None, **overrides):
    """outcomes: 과제 ID -> 기호 문자열 (반복마다 한 글자)."""
    n = len(next(iter(outcomes.values())))
    s = {
        "run_name": name or f"run_{condition}", "condition": condition, "measurement": True, "our_commit": "abc",
        "task_ids": list(outcomes), "num_trials": n,
        "trials": [trial(t, i, c) for t, codes in outcomes.items() for i, c in enumerate(codes)],
        "aggregate": {"n_retries": 0},
        "guard": {"aggregate": {"would_block": 2, "enforced": 0, "undecidable_gate": 1,
                                "undecidable_state_unavailable": 0, "replan_limit_hits": 0,
                                "per_gate": {"cancel_eligibility": {"checked": 3, "would_block": 2, "enforced": 0, "undecidable": 1}}}},
        "call_costs": {"log": {"cost_usd": 0.18, "cost_by_role": {"agent": 0.12, "user": 0.06, "unknown": 0.0},
                               "unknown_cost_calls": 0, "failed_calls": 0}, "missing_calls": 0},
        **SETTINGS,
    }
    s.update(overrides)
    return s


BASE = {"1": "PPF", "5": "FFF", "3": "PPP", "4": "DFU"}


# ------------------------------------------------ 통과율과 pass^k


def test_pass_rate_averages_within_task_first_and_unscored_is_failure():
    s = summary("A", {"1": "PPF", "5": "FFF", "3": "PPP", "4": "DFU"})
    # 과제 통과율 2/3, 0, 1, 0 -> 평균 5/12. DB: 2/3, 0, 1, 1/3 -> 2/4
    assert isclose(rt.pass_rate(s, "final"), (2 / 3 + 0 + 1 + 0) / 4)
    assert isclose(rt.pass_rate(s, "db"), (2 / 3 + 0 + 1 + 1 / 3) / 4)


def test_task_mean_first_differs_from_pooled_trials_when_trial_counts_differ():
    # 과제 안에서 먼저 평균한다는 정의를 고정한다 (반복 수가 같으면 전체 시행 평균과 같다)
    s = summary("A", {"1": "PPP", "5": "FFF"})
    assert rt.pass_rate(s, "final") == 0.5
    s["trials"] = s["trials"][:3] + s["trials"][3:4]  # 과제 2를 1번만 (완결성 검사는 따로)
    assert rt.pass_rate(s, "final") == 0.5  # 과제 평균 (1 + 0) / 2. 시행 평균이면 3/4


def test_pass_hat_k_matches_the_tau2_definition():
    s = summary("A", {"1": "PPF", "5": "PPP"})
    assert isclose(rt.pass_hat_k(s, 1), (2 / 3 + 1) / 2)
    assert isclose(rt.pass_hat_k(s, 2), (1 / 3 + 1) / 2)
    assert isclose(rt.pass_hat_k(s, 3), (0 + 1) / 2)


# ------------------------------------------------ 부트스트랩


def test_identical_runs_give_zero_difference_and_zero_interval_and_all_ties():
    c = rt.compare(summary("E", BASE), summary("A", BASE), "final")
    assert (c["diff"], c["ci_low"], c["ci_high"]) == (0, 0, 0)
    assert (c["wins"], c["ties"], c["losses"]) == (0, 4, 0)


def test_constant_difference_gives_a_point_interval():
    assert rt.paired_bootstrap([0.5] * 7) == (0.5, 0.5, 0.5)


def test_bootstrap_is_reproducible_and_contains_the_mean():
    diffs = [1, 0, 0, -1 / 3, 2 / 3, 0, 1, 0, 0, 1 / 3]
    a, b = rt.paired_bootstrap(diffs), rt.paired_bootstrap(diffs)
    assert a == b
    mean, lo, hi = a
    assert lo < mean < hi and -1 <= lo and hi <= 1
    assert rt.paired_bootstrap(diffs, seed=1) != a  # 시드가 실제로 쓰인다


def test_percentile_is_linear_interpolation():
    assert rt.percentile([0.0, 1.0, 2.0, 3.0, 4.0], 0.5) == 2.0
    assert rt.percentile([0.0, 10.0], 0.25) == 2.5
    assert rt.percentile([0.0, 10.0], 1.0) == 10.0


def test_compare_counts_wins_ties_losses_per_task():
    x = summary("E", {"1": "PPP", "5": "FFF", "3": "PFF", "4": "DFU"})
    c = rt.compare(x, summary("A", BASE), "final")
    # 과제별 차이: 1/3, 0, -2/3, 0
    assert (c["wins"], c["ties"], c["losses"]) == (1, 2, 1)
    assert isclose(c["diff"], (1 / 3 - 2 / 3) / 4)


# ------------------------------------------------ 검사


def runs(**extra):
    return {"A": summary("A", BASE), "E": summary("E", {"1": "PPP", "5": "PFF", "3": "PPP", "4": "PFF"}), **extra}


def test_incomparable_runs_are_refused():
    r = runs()
    r["E"]["user_llm"] = "claude-sonnet-5-5"
    with pytest.raises(IncomparableRunsError, match="user_llm"):
        rt.build_table(r, baseline="A")


def test_missing_or_duplicated_trials_are_refused():
    r = runs()
    r["E"]["trials"].pop()
    with pytest.raises(rt.ResultsTableError, match="시행 수"):
        rt.build_table(r, baseline="A")
    r = runs()
    r["E"]["trials"].append(dict(r["E"]["trials"][0]))
    with pytest.raises(rt.ResultsTableError, match="두 번"):
        rt.build_table(r, baseline="A")


def test_infrastructure_error_refuses_the_run_unless_explicitly_allowed():
    r = runs(C=summary("C", {"1": "PPI", "5": "FFF", "3": "PPP", "4": "FFF"}))
    with pytest.raises(rt.ResultsTableError, match="새 이름으로 다시"):
        rt.build_table(r, baseline="A")
    table = rt.build_table(r, baseline="A", allow_infra_failure=frozenset({"C"}))
    row = next(x for x in table["rows"] if x["label"] == "C")
    assert row["n_transport_failures_counted"] == 1
    assert isclose(row["final_pass_rate"], (2 / 3 + 0 + 1 + 0) / 4)  # 실패로 셌다
    assert table["provenance"]["allow_infra_failure"] == ["C"]


def test_model_output_failures_count_as_failures_and_keep_the_run():
    """원칙: 시작한 시행은 모두 분모에 들어가고, 성공이 아니면 실패다. 모델 출력 실패로 실행을 버리지 않는다."""
    r = runs(C=summary("C", {"1": "PPX", "5": "YFF", "3": "PPP", "4": "MCF"}))
    table = rt.build_table(r, baseline="A")  # --allow-infra-failure 없이 받는다
    row = next(x for x in table["rows"] if x["label"] == "C")
    assert row["model_output_failures"] == {"agent_empty": 1, "user_empty": 1, "agent_malformed": 1, "user_malformed": 0,
                                            "agent_context_exceeded": 1, "user_context_exceeded": 0}
    assert row["n_transport_failures_counted"] == 0
    assert isclose(row["final_pass_rate"], (2 / 3 + 0 + 1 + 0) / 4)
    assert "| 1 / 1 / 1 / 1 / 0 | 0 |" in rt.format_markdown(table)


def test_terminations_are_shown_per_run_and_reference():
    """"채점 안 됨"이 단계 한도인지 다른 사유인지 표로 알 수 있어야 한다 (docs/design.md 8절)."""
    r = runs(C=summary("C", {"1": "PPX", "5": "UUF", "3": "PPP", "4": "DFU"}))
    r["C"]["trials"][0]["termination_reason"] = "agent_stop"  # 에이전트가 끝낸 것도 정상 종료다
    r["C"]["trials"][-1]["termination_reason"] = "too_many_errors"
    ref = summary("tau2_llm_agent", {"1": "PPX", "5": "UFF", "3": "PPP", "4": "DFU"}, guard=None)
    table = rt.build_table(r, baseline="A", reference=ref)
    row = next(x for x in table["rows"] if x["label"] == "C")
    assert row["terminations"] == {"normal": 8, "step_limit": 2, "other": {"infrastructure_error": 1, "too_many_errors": 1}}
    assert table["reference"]["terminations"] == {"normal": 9, "step_limit": 2, "other": {"infrastructure_error": 1}}
    for x in (*table["rows"], table["reference"]):  # 빠지는 시행이 없다
        assert x["terminations"]["normal"] + x["terminations"]["step_limit"] + sum(x["terminations"]["other"].values()) == x["n_trials"]
    md = rt.format_markdown(table)
    assert "| 8 / 2 / 2 (infrastructure_error 1, too_many_errors 1) | 4 |" in md
    assert "| 9 / 2 / 1 (infrastructure_error 1) | 3 | 1 / 0 / 0 / 0 / 0 |" in md
    assert "| 11 / 1 / 0 |" in md  # 그 밖이 없으면 괄호도 없다


def test_condition_table_is_split_into_results_and_guard_operations():
    md = rt.format_markdown(rt.build_table(runs(), baseline="A", reference=summary("tau2_llm_agent", BASE, guard=None)))
    sections = {part.splitlines()[0]: part for part in md.split("\n## ")[1:]}
    assert list(sections)[:3] == ["조건별: 결과", "조건별: 가드와 운영", "참고값"]
    result, ops = sections["조건별: 결과"], sections["조건별: 가드와 운영"]
    for name in ("최종 통과율", "DB 통과율", "pass^k", "종료 사유", "채점 안 됨", "모델 출력 실패", "전송 장애"):
        assert name in result and name not in ops
    for name in ("막았을/막은 호출", "실제 차단", "판정 불가", "재계획 한도 도달", "전체 비용", "느린 호출", "출력 상한에 걸린 호출"):
        assert name in ops and name not in result
    # 모든 표에서 줄마다 칸 수가 머리글과 같다
    for part in sections.values():
        table_lines = [l for l in part.splitlines() if l.startswith("|")]
        assert len({l.count("|") for l in table_lines}) == 1, part


def test_allowing_transport_failures_does_not_allow_unknown_ones():
    r = runs(C=summary("C", {"1": "PPQ", "5": "FFF", "3": "PPP", "4": "FFF"}))
    for allow in (frozenset(), frozenset({"C"})):
        with pytest.raises(rt.ResultsTableError, match="구분할 수 없는"):
            rt.build_table(r, baseline="A", allow_infra_failure=allow)


def test_slow_calls_are_summed_over_both_roles_and_required():
    r = runs()
    r["E"]["trials"][0]["agent"]["slow_calls"] = 2
    r["E"]["trials"][1]["user"]["slow_calls"] = 1
    table = rt.build_table(r, baseline="A")
    assert next(x for x in table["rows"] if x["label"] == "E")["slow_calls"] == 3
    del r["E"]["trials"][0]["user"]["slow_calls"]
    with pytest.raises(rt.ResultsTableError, match="slow_calls"):
        rt.build_table(r, baseline="A")


def test_capped_calls_are_shown_per_role_for_runs_and_reference_and_required():
    r = runs()
    r["E"]["trials"][0]["agent"]["capped_calls"] = 2
    r["E"]["trials"][1]["user"]["capped_calls"] = 1
    ref = summary("tau2_llm_agent", BASE, guard=None)
    ref["trials"][0]["user"]["capped_calls"] = 4
    table = rt.build_table(r, baseline="A", reference=ref)
    assert next(x for x in table["rows"] if x["label"] == "E")["capped_calls"] == {"agent": 2, "user": 1}
    text = rt.format_markdown(table)
    assert [l for l in text.splitlines() if l.startswith("| E | E |")][1].endswith("| 2 / 1 |")  # 둘째 표: 가드와 운영
    assert next(l for l in text.splitlines() if l.startswith("| run_tau2_llm_agent |")).endswith("| 0 / 4 |")
    ref["trials"][0]["user"]["capped_calls"] = None  # 상한 없이 돈 실행
    with pytest.raises(rt.ResultsTableError, match="참고값.*capped_calls"):
        rt.build_table(r, baseline="A", reference=ref)
    del r["E"]["trials"][0]["agent"]["capped_calls"]
    with pytest.raises(rt.ResultsTableError, match="E.*capped_calls"):
        rt.build_table(r, baseline="A")


def test_costs_come_from_the_call_log_not_from_the_messages():
    r = runs()
    r["E"]["call_costs"]["log"].update(cost_usd=1.5, cost_by_role={"agent": 1.25, "user": 0.25, "unknown": 0.0}, failed_calls=2)
    table = rt.build_table(r, baseline="A")
    row = next(x for x in table["rows"] if x["label"] == "E")
    assert (row["agent_cost"], row["total_cost"]) == (1.25, 1.5)
    assert "| $1.25 | $1.50 (+ 비용 모르는 호출 2) |" in rt.format_markdown(table)
    r["E"]["call_costs"]["missing_calls"] = 1
    with pytest.raises(rt.ResultsTableError, match="E.*호출 기록에 없다"):
        rt.build_table(r, baseline="A")


def test_measurement_runs_need_a_call_log_but_old_rehearsals_do_not():
    r = runs()
    r["E"]["call_costs"] = None
    with pytest.raises(rt.ResultsTableError, match="call_costs"):
        rt.build_table(r, baseline="A")
    ref = summary("tau2_llm_agent", BASE, guard=None, call_costs=None)
    with pytest.raises(rt.ResultsTableError, match="참고값.*call_costs"):
        rt.build_table(runs(), baseline="A", reference=ref)
    old = {k: {**s, "measurement": False, "rehearsal": True} for k, s in r.items()}
    assert "| 기록 없음 | 기록 없음 |" in rt.format_markdown(rt.build_table(old, baseline="A", rehearsal=True))


def test_infra_trial_without_a_class_is_refused():
    r = runs(C=summary("C", {"1": "PPX", "5": "FFF", "3": "PPP", "4": "FFF"}))
    del r["C"]["trials"][2]["failure_class"]
    with pytest.raises(rt.ResultsTableError, match="다시 요약"):
        rt.build_table(r, baseline="A")


@pytest.mark.parametrize("value", [3, None])
def test_runs_with_trial_retries_are_refused(value):
    r = {label: {**s, "max_retries": value} for label, s in runs().items()}
    with pytest.raises(rt.ResultsTableError, match="max_retries 0"):
        rt.build_table(r, baseline="A")


def test_reference_with_model_output_failure_is_accepted_but_transport_is_not():
    ref = summary("tau2_llm_agent", {"1": "PPX", "5": "FFF", "3": "PPP", "4": "DFU"},
                  guard=None, measured_code_sha256=None, gate_set_fingerprint=None, max_replans=None)
    assert rt.build_table(runs(), baseline="A", reference=ref)["reference"] is not None
    ref["trials"][2].update(failure_class="transport")
    with pytest.raises(rt.ResultsTableError, match="전송 장애"):
        rt.build_table(runs(), baseline="A", reference=ref)


def test_wiring_runs_and_non_condition_runs_are_refused():
    r = runs()
    r["E"]["measurement"] = False
    with pytest.raises(rt.ResultsTableError, match="측정 실행"):
        rt.build_table(r, baseline="A")
    r = runs()
    r["E"]["condition"] = "tau2_llm_agent"
    with pytest.raises(rt.ResultsTableError, match="--reference"):
        rt.build_table(r, baseline="A")


def test_reference_uses_the_loose_check_and_gets_no_comparison():
    ref = summary("tau2_llm_agent", BASE, guard=None, measured_code_sha256=None, gate_set_fingerprint=None, max_replans=None)
    table = rt.build_table(runs(), baseline="A", reference=ref)
    assert table["reference"]["final_pass_rate"] == rt.pass_rate(ref, "final")
    assert all(c["compare"] != "참고값" for c in table["comparisons"])
    ref["user_llm"] = "other"
    with pytest.raises(IncomparableRunsError):
        rt.build_table(runs(), baseline="A", reference=ref)


# ------------------------------------------------ 사전 지정과 기준 바꾸기


def test_roles_follow_the_preregistration():
    r = {"A": summary("A", BASE), "A2": summary("A", BASE, name="run_A2"), "B": summary("B", BASE),
         "C": summary("C", BASE), "E": summary("E", BASE)}
    table = rt.build_table(r, baseline="A")
    roles = {(c["compare"], c["baseline"]): (c["role"], c["note"]) for c in table["comparisons"] if c["metric"] == "final"}
    assert roles == {
        ("A2", "A"): ("잡음 바닥", ""),
        ("B", "A"): ("보조", ""),
        ("C", "A"): ("탐색적", "탐색적, 보정하지 않은 95% 구간"),
        ("E", "A"): ("대표", ""),
        ("E", "B"): ("보조", ""),  # 기준이 A가 아닌 사전 지정 비교도 기본으로 낸다
    }
    assert {c["metric"] for c in table["comparisons"]} == {"final", "db"}


def test_preregistration_is_fixed():
    # docs/design.md "비교의 사전 지정". 결과를 본 뒤 바꾸면 이 테스트가 실패한다.
    assert rt.PREREGISTERED == {("E", "A"): "대표", ("B", "A"): "보조", ("E", "B"): "보조"}
    assert (rt.N_BOOTSTRAP, rt.CONFIDENCE) == (10_000, 0.95)


def test_baseline_can_be_changed():
    r = {"A": summary("A", BASE), "B": summary("B", {"1": "FFF", "5": "FFF", "3": "FFF", "4": "FFF"}),
         "E": summary("E", BASE)}
    table = rt.build_table(r, baseline="A", comparisons=[("E", "B")])
    (c,) = [c for c in table["comparisons"] if c["metric"] == "final"]
    assert (c["compare"], c["baseline"], c["role"]) == ("E", "B", "보조")
    assert isclose(c["diff"], rt.pass_rate(r["E"], "final") - 0)


# ------------------------------------------------ 표와 명령


def test_markdown_states_the_exploratory_note_and_the_rules():
    r = runs(C=summary("C", BASE))
    md = rt.format_markdown(rt.build_table(r, baseline="A"))
    assert "탐색적, 보정하지 않은 95% 구간" in md
    assert "채점 안 된 시행은 실패다" in md and "시드 20261220" in md
    assert "| E 대 A | 대표 | 최종 통과율 |" in md


def test_cli_writes_md_and_json_and_refuses_to_overwrite(tmp_path, capsys):
    paths = {}
    for label, s in runs().items():
        paths[label] = tmp_path / f"{label}.json"
        paths[label].write_text(json.dumps(s), encoding="utf-8")
    out = tmp_path / "tables" / "t1"
    argv = ["--run", f"A={paths['A']}", "--run", f"E={paths['E']}", "--out", str(out)]
    assert rt.main(argv) == 0
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert data["baseline"] == "A" and out.with_suffix(".md").exists()
    with pytest.raises(SystemExit):
        rt.main(argv)


def test_cli_refuses_without_writing_when_a_check_fails(tmp_path):
    bad = runs()
    bad["E"]["agent_llm"] = "other"
    for label, s in bad.items():
        (tmp_path / f"{label}.json").write_text(json.dumps(s), encoding="utf-8")
    out = tmp_path / "t"
    with pytest.raises(SystemExit):
        rt.main(["--run", f"A={tmp_path / 'A.json'}", "--run", f"E={tmp_path / 'E.json'}", "--out", str(out)])
    assert not out.with_suffix(".md").exists() and not out.with_suffix(".json").exists()


# ------------------------------------------------ 게이트별 보조 표


def test_per_gate_table_lists_every_measurement_gate_per_run():
    from eval.records import measurement_gate_ids

    r = runs()
    r["E"]["guard"]["aggregate"]["per_gate"] = {
        "cancel_eligibility": {"checked": 3, "would_block": 2, "enforced": 2, "undecidable": 1},
        "passenger_limit": {"checked": 1, "would_block": 1, "enforced": 1, "undecidable": 0},
    }
    table = rt.build_table(r, baseline="A")
    pg = table["per_gate"]
    assert set(pg) == measurement_gate_ids()  # 한 번도 안 걸린 게이트도 0으로 보인다
    assert pg["cancel_eligibility"]["A"] == {"checked": 3, "would_block": 2, "enforced": 0, "undecidable": 1}
    assert pg["cancel_eligibility"]["E"]["enforced"] == 2
    assert pg["passenger_limit"]["A"] == {"checked": 0, "would_block": 0, "enforced": 0, "undecidable": 0}
    assert pg["passenger_limit"]["E"]["would_block"] == 1
    md = rt.format_markdown(table)
    assert "## 게이트별 (보조 표)" in md
    assert "| `cancel_eligibility` | 3 / 2 / 0 / 1 | 3 / 2 / 2 / 1 |" in md
    assert "| `passenger_limit` | 0 / 0 / 0 / 0 | 1 / 1 / 1 / 0 |" in md


def test_summary_without_per_gate_counts_is_refused():
    r = runs()
    del r["E"]["guard"]["aggregate"]["per_gate"]
    with pytest.raises(rt.ResultsTableError, match="다시 요약"):
        rt.build_table(r, baseline="A")
