"""요약 코드가 배선 확인 실행을 측정 결과로 집계하지 못하게 막는 검사 (9번 4단계).

모든 실행은 실행 설정 파일이 필요하다 (내장 에이전트도 eval.run_tau2 --builtin-agent로 실행한다).
에이전트는 결과 파일의 에이전트 이름으로 구분하고, 실행 설정 파일과 맞아야 한다.
우리 에이전트의 배선 확인 실행은 두 겹(실행 설정 파일, 판정 기록)으로 막는다.
"""

import dataclasses
import json

import pytest

from eval.records import RecordError, load_results, summarize_results
from eval.summarize import main as summarize_main
from eval.wiring_gates import WIRING_GATES, BlockAllWrites
from tests.run_settings_helpers import builtin_settings
from tests.test_guard_stats import FIXTURE, retried_run, settings_for, test_gate_is_measurement_gate  # noqa: F401
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, StateFailurePolicy, ToolCall


def summarize(results, records, settings, **kw):
    return summarize_results(
        results, run_name="s", condition="A", source_path=FIXTURE, decisions=records, run_settings=settings, **kw
    )


# ---------------------------------------------------------------- 에이전트 이름으로 구분


def builtin(results=None, **kw):
    results = results if results is not None else load_results(FIXTURE)  # 내장 에이전트(llm_agent) 실행
    kw.setdefault("run_settings", builtin_settings())
    return summarize_results(results, run_name="s", condition="tau2_llm_agent", source_path=FIXTURE, **kw)


def test_builtin_agent_run_with_settings_file_is_summarized():
    summary = builtin()
    assert summary.measurement is True and summary.guard is None


def test_builtin_agent_run_requires_settings_file():
    with pytest.raises(RecordError, match="run_settings.json"):
        builtin(run_settings=None)


@pytest.mark.parametrize("overrides", [{"agent": "tcg_langgraph"}, {"condition": "A"}], ids=["agent", "condition"])
def test_builtin_agent_settings_file_must_match(overrides):
    with pytest.raises(RecordError, match="맞지 않는다"):
        builtin(run_settings=builtin_settings(**overrides))


def test_builtin_agent_wiring_check_is_not_measurement():
    with pytest.raises(RecordError, match="배선 확인"):
        builtin(run_settings=builtin_settings(wiring_check=True))
    assert builtin(run_settings=builtin_settings(wiring_check=True), allow_wiring=True).measurement is False


def test_builtin_agent_run_has_no_decision_log():
    with pytest.raises(RecordError, match="없어야"):
        builtin(decisions=[])


def test_builtin_agent_run_cannot_be_summarized_as_our_condition():
    with pytest.raises(RecordError, match="내장 에이전트"):
        summarize_results(load_results(FIXTURE), run_name="s", condition="A", source_path=FIXTURE, decisions=[])


def test_our_agent_run_requires_settings_file(retried_run):
    results, records, _, _ = retried_run
    with pytest.raises(RecordError, match="run_settings.json"):
        summarize(results, records, None)


def test_our_agent_run_cannot_be_summarized_as_builtin(retried_run):
    results, _, _, _ = retried_run
    with pytest.raises(RecordError, match="우리 에이전트"):
        summarize_results(
            results, run_name="s", condition="tau2_llm_agent", source_path=FIXTURE, run_settings=builtin_settings()
        )


def test_settings_file_must_match_condition(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    with pytest.raises(RecordError, match="condition"):
        summarize(results, records, settings_for(records, condition="E"))


def test_settings_file_must_match_run_name(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    with pytest.raises(RecordError, match="실행 이름"):
        summarize(results, records, settings_for(records, run_name="other"))


# ---------------------------------------------------------------- 1겹: 실행 설정 파일


@pytest.mark.parametrize(
    "overrides",
    [{"wiring_check": True}, {"gates": ["test_block_cancel@1", "wiring_block_writes@1"]}],
    ids=["wiring_check", "wiring_gate_listed"],
)
def test_wiring_run_is_refused_by_settings_file(retried_run, test_gate_is_measurement_gate, overrides):
    results, records, _, _ = retried_run
    with pytest.raises(RecordError, match="배선 확인"):
        summarize(results, records, settings_for(records, **overrides))


def test_wiring_run_can_be_read_as_non_measurement(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    summary = summarize(results, records, settings_for(records, wiring_check=True), allow_wiring=True)
    assert summary.measurement is False
    assert summary.to_dict()["measurement"] is False


# ---------------------------------------------------------------- 2겹: 판정 기록


def test_gate_outside_measurement_list_is_refused_even_if_settings_look_clean(retried_run):
    # 실행 설정 파일은 깨끗하지만 판정 기록의 게이트(test_block_cancel)가 ALL_GATES에 없다
    results, records, _, _ = retried_run
    with pytest.raises(RecordError, match="ALL_GATES"):
        summarize(results, records, settings_for(records))
    assert summarize(results, records, settings_for(records), allow_wiring=True).measurement is False


def test_fingerprint_must_match_settings_file(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    with pytest.raises(RecordError, match="지문"):
        summarize(results, records, settings_for(records, gate_set_fingerprint="0" * 64))
    with pytest.raises(RecordError, match="지문"):  # 배선 확인으로 읽을 때도 확인한다
        summarize(results, records, settings_for(records, gate_set_fingerprint="0" * 64), allow_wiring=True)


def test_mixed_fingerprints_in_decision_log_are_refused(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    mixed = records[:-1] + [dataclasses.replace(records[-1], gate_set_fingerprint="1" * 64)]
    with pytest.raises(RecordError, match="여러 개"):
        summarize(results, mixed, settings_for(records))


# ---------------------------------------------------------------- 명령줄: 배선 확인은 저장하지 않는다


def _write_run(tmp_path, results, records, settings):
    run_dir = tmp_path / "run"
    (run_dir / "tool_call_guard").mkdir(parents=True)
    (run_dir / "results.json").write_text(json.dumps(results.model_dump(mode="json")), encoding="utf-8")  # ASCII로 이스케이프
    (run_dir / "tool_call_guard" / "run_settings.json").write_text(json.dumps(settings), encoding="utf-8")
    from tool_call_guard.log import DecisionLog

    log = DecisionLog(run_dir / "tool_call_guard" / "decisions.jsonl")
    for r in records:
        log.append(r)
    return run_dir


def test_cli_refuses_wiring_run_and_never_saves_it(tmp_path, retried_run, test_gate_is_measurement_gate, capsys):
    results, records, _, _ = retried_run
    run_dir = _write_run(tmp_path, results, records, settings_for(records, wiring_check=True))
    out_dir = tmp_path / "out"
    args = [str(run_dir / "results.json"), "--condition", "A", "--run-name", "w", "--out-dir", str(out_dir)]
    with pytest.raises(SystemExit):
        summarize_main(args)
    assert "배선 확인" in capsys.readouterr().err
    assert summarize_main(args + ["--wiring-check"]) == 0
    out = capsys.readouterr().out
    assert "배선 확인용 실행" in out and "저장하지 않음" in out and "최대 입력 토큰" in out
    assert not out_dir.exists()


def test_cli_requires_settings_file_for_our_agent(tmp_path, retried_run, capsys):
    results, records, _, _ = retried_run
    run_dir = _write_run(tmp_path, results, records, settings_for(records))
    (run_dir / "tool_call_guard" / "run_settings.json").unlink()
    with pytest.raises(SystemExit):
        summarize_main([str(run_dir / "results.json"), "--condition", "A", "--run-name", "w", "--out-dir", str(tmp_path / "o")])
    assert "실행 설정 파일이 없다" in capsys.readouterr().err


# ---------------------------------------------------------------- 배선 확인 게이트


def test_wiring_gate_blocks_every_write_and_is_not_asked_about_reads():
    registry = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    registry.register(BlockAllWrites())
    for tool in sorted(AIRLINE_WRITE_TOOLS):
        decision = registry.evaluate(ToolCall(tool, {}, call_id="c"), state=None)
        assert decision.blocked and decision.results[0].reason.startswith("[Wiring check]")
    # 읽기 호출: 등록기가 게이트에 넘기지 않는다 (허용)
    read = registry.evaluate(ToolCall("get_user_details", {"user_id": "x"}, call_id="r"), state=None)
    assert not read.checked and not read.blocked and read.results == ()


def test_wiring_gate_is_not_a_measurement_gate():
    from tool_call_guard.airline.gates import ALL_GATES

    assert all(not g.gate_id.startswith("wiring_") for g in ALL_GATES)
    assert all(cls.gate_id.startswith("wiring_") for cls in WIRING_GATES.values())


# ---------------------------------------------------------------- τ²-bench 커밋


PINNED = "c93a1616fa14a7a9fb1a4ff61bb426ba116b4199"


def _with_git_commit(results, commit):
    return results.model_copy(update={"info": results.info.model_copy(update={"git_commit": commit})})


def test_our_agent_tau2_commit_comes_from_settings_not_results_info(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    results = _with_git_commit(results, "b5f08c0" + "0" * 33)  # 저장소 루트에서 실행하면 우리 커밋이 들어간다
    assert summarize(results, records, settings_for(records)).tau2_commit == PINNED


def test_our_agent_unpinned_tau2_commit_is_refused(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    for commit in ("f" * 40, None):
        with pytest.raises(RecordError, match="고정 커밋"):
            summarize(results, records, settings_for(records, tau2_commit=commit))


def test_builtin_agent_tau2_commit_comes_from_settings_not_results_info():
    results = _with_git_commit(load_results(FIXTURE), "b5f08c0" + "0" * 33)
    assert builtin(results).tau2_commit == PINNED
    for commit in ("f" * 40, None):
        with pytest.raises(RecordError, match="고정 커밋"):
            builtin(results, run_settings=builtin_settings(tau2_commit=commit))


def test_pinned_commit_lives_in_one_place():
    from eval.tau2_version import TAU2_COMMIT

    assert TAU2_COMMIT == PINNED
