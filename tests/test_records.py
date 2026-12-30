"""실행 기록 요약 테스트.

자료: tests/fixtures/smoke_qwen3-4b_train_0_1.json
2026-12-17 로컬 연결 점검 실행(qwen3:4b, train 과제 0과 1)의 τ²-bench 결과 파일 원본이다.
기대값은 그날 이 파일에서 직접 센 값이다 (docs/experiment-log.md 0일차).
"""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from tau2.data_model.semantic_communication import CommunicateScoring
from tau2.data_model.simulation import Results
from tau2.data_model.tasks import RewardType

from eval import records
from eval.records import RecordError, aggregate, load_results, parse_retry_log, summarize_results
from eval.splits import REPO_ROOT, TestSetLeakError, load_split
from eval.summarize import main
from tests.result_file_helpers import write_results
from tests.run_settings_helpers import builtin_settings

FIXTURE = Path(__file__).parent / "fixtures" / "smoke_qwen3-4b_train_0_1.json"


@pytest.fixture(scope="module")
def smoke() -> Results:
    return load_results(FIXTURE)


def _summary(results: Results, **kwargs):
    kwargs.setdefault("run_name", "test")
    kwargs.setdefault("condition", "tau2_llm_agent")
    kwargs.setdefault("run_settings", builtin_settings())
    return summarize_results(results, source_path=FIXTURE, **kwargs)


# ------------------------------------------------ Results.load()로 원본을 제대로 읽는가


def test_results_load_reads_the_smoke_run(smoke):
    assert [s.task_id for s in smoke.simulations] == ["0", "1"]
    assert [t.id for t in smoke.tasks] == ["0", "1"]
    assert smoke.info.git_commit == "c93a1616fa14a7a9fb1a4ff61bb426ba116b4199"
    assert smoke.info.communicate_scoring.scorer.value == "substring"
    assert smoke.info.agent_info.llm == "ollama_chat/qwen3:4b-instruct-2507-q4_K_M"
    assert smoke.info.agent_info.llm_args == {"temperature": 0.0, "num_ctx": 24576}
    assert smoke.info.user_info.llm == "ollama_chat/qwen3:4b-instruct-2507-q4_K_M"
    assert [len(s.messages) for s in smoke.simulations] == [10, 201]


# ------------------------------------------------ 시행별 기록


def test_scored_trial_keeps_three_scores_and_summed_usage(smoke):
    t0 = _summary(smoke).trials[0]
    assert t0.task_id == "0"
    assert t0.termination_reason == "user_stop"
    assert t0.scored is True
    assert (t0.reward, t0.db, t0.communicate) == (1.0, 1.0, 1.0)
    assert (t0.agent.calls, t0.agent.prompt_tokens, t0.agent.completion_tokens) == (4, 20647, 292)
    assert (t0.user.calls, t0.user.prompt_tokens, t0.user.completion_tokens) == (4, 3676, 246)
    assert t0.agent.cost == 0.0 and t0.user.cost == 0.0
    # τ²-bench가 시행 단위로 남긴 값은 대조용으로 그대로 둔다 (이 실행에서는 agent_cost가 비어 있었다).
    assert t0.tau2_agent_cost is None
    assert t0.tau2_user_cost == 0.0


def test_unscored_trial_has_none_scores_not_zero(smoke):
    t1 = _summary(smoke).trials[1]
    assert t1.termination_reason == "max_steps"
    assert t1.scored is False
    assert t1.reward is None and t1.db is None and t1.communicate is None
    assert (t1.agent.calls, t1.agent.prompt_tokens, t1.agent.completion_tokens) == (100, 1345150, 5915)
    assert (t1.user.calls, t1.user.prompt_tokens, t1.user.completion_tokens) == (97, 842298, 9400)
    assert max(t1.agent.max_prompt_tokens, t1.user.max_prompt_tokens) == 21645
    assert t1.near_context_limit is False  # 21,645 < 0.95 × 24,576


def test_db_pass_with_communicate_fail_is_recorded_separately(smoke):
    results = smoke.model_copy(deep=True)
    info = results.simulations[0].reward_info
    info.reward = 0.0
    info.reward_breakdown = {RewardType.DB: 1.0, RewardType.COMMUNICATE: 0.0}
    t0 = _summary(results).trials[0]
    assert (t0.reward, t0.db, t0.communicate) == (0.0, 1.0, 0.0)
    assert not t0.passed and t0.db_passed


def test_near_context_limit_flag(smoke):
    results = smoke.model_copy(deep=True)
    results.info.agent_info.llm_args = {"temperature": 0.0, "num_ctx": 22000}
    assert _summary(results).trials[1].near_context_limit is True


# ------------------------------------------------ 집계


def test_aggregate_counts_unscored_as_failure(smoke):
    agg = aggregate(_summary(smoke).trials)
    assert agg["n_trials"] == 2
    assert agg["n_not_scored"] == 1
    assert agg["n_passed"] == 1 and agg["pass_rate"] == 0.5
    assert agg["n_db_passed"] == 1 and agg["db_pass_rate"] == 0.5
    assert agg["termination_counts"] == {"max_steps": 1, "user_stop": 1}
    assert agg["agent_usage"]["prompt_tokens"] == 20647 + 1345150
    assert agg["n_retries"] is None  # 로그를 받지 않았다 (0회와 구별)
    assert agg["infra_failure_classes"] == {}


def test_slow_calls_count_messages_over_30_seconds_per_role(smoke):
    sim = smoke.simulations[0]
    msgs = list(sim.messages)
    roles = [getattr(m, "role", None) for m in msgs]
    a, u = roles.index("assistant"), roles.index("user")
    msgs[a] = msgs[a].model_copy(update={"generation_time_seconds": 30.5})
    msgs[u] = msgs[u].model_copy(update={"generation_time_seconds": 30.0})  # 30초 정각은 넘지 않았다
    t = records.trial_record(sim.model_copy(update={"messages": msgs}))
    assert (t.agent.slow_calls, t.user.slow_calls) == (1, 0)
    assert records.SLOW_CALL_SECONDS == 30.0


def test_capped_calls_count_every_model_call_including_blocked_ones(smoke):
    """우리 에이전트는 재계획 전에 막힌 호출의 usage도 raw_data에 남긴다. 합산값이 아니라 호출별로 센다."""
    sim = smoke.simulations[0]
    msgs = list(sim.messages)
    a = [i for i, m in enumerate(msgs) if getattr(m, "role", None) == "assistant" and m.usage]
    u = next(i for i, m in enumerate(msgs) if getattr(m, "role", None) == "user" and m.usage)
    use = lambda n: {"prompt_tokens": 10, "completion_tokens": n}
    calls = lambda *ns: {"tool_call_guard": {"model_calls": [{"usage": use(n)} for n in ns]}}
    # 막힌 호출이 상한에 닿고 마지막 호출은 아닌 턴: 1번
    msgs[a[0]] = msgs[a[0]].model_copy(update={"usage": use(8292), "raw_data": calls(8192, 100)})
    # 합산은 상한을 넘지만 어느 호출도 닿지 않은 턴: 0번
    msgs[a[1]] = msgs[a[1]].model_copy(update={"usage": use(9000), "raw_data": calls(4500, 4500)})
    msgs[u] = msgs[u].model_copy(update={"usage": use(8192)})
    sim = sim.model_copy(update={"messages": msgs})
    t = records.trial_record(sim, agent_max_tokens=8192, user_max_tokens=8192)
    assert (t.agent.capped_calls, t.user.capped_calls) == (1, 1)
    no_cap = records.trial_record(sim)
    assert (no_cap.agent.capped_calls, no_cap.user.capped_calls) == (None, None)


def test_capped_calls_use_the_runs_own_max_tokens_and_none_survives_aggregation(smoke):
    assert aggregate(_summary(smoke).trials)["agent_usage"]["capped_calls"] is None  # 상한 없이 돈 실행
    results = smoke.model_copy(deep=True)
    results.info.agent_info.llm_args = {"max_tokens": 1}
    results.info.user_info.llm_args = {"max_tokens": 8192}
    s = _summary(results)
    agg = aggregate(s.trials)
    assert agg["agent_usage"]["capped_calls"] == agg["agent_usage"]["calls"] > 0
    assert agg["user_usage"]["capped_calls"] == 0


def _infra_sim(smoke, error_type, error):
    """τ²-bench runner/progress.py가 재시도를 다 쓴 뒤 만드는 모양의 시뮬레이션."""
    return smoke.simulations[0].model_copy(update={
        "termination_reason": "infrastructure_error", "messages": [], "reward_info": None, "duration": 0.0,
        "info": {"error": error, "error_type": error_type, "error_traceback": "...", "failed_after_attempts": 1},
    })


def test_infrastructure_error_trial_gets_a_failure_class(smoke):
    empty = _infra_sim(smoke, "ValueError", "AssistantMessage must have either content or tool_calls. Got AssistantMessage")
    rate = _infra_sim(smoke, "RateLimitError", "litellm.RateLimitError: ...")
    trials = [records.trial_record(s) for s in (empty, rate, smoke.simulations[0])]
    assert [t.failure_class for t in trials] == ["agent_empty", "transport", None]
    assert not trials[0].scored and not trials[0].passed  # 실패로 센다
    assert aggregate(trials)["infra_failure_classes"] == {"transport": 1, "agent_empty": 1}


# ------------------------------------------------ 거부해야 하는 경우


def test_test_set_task_is_rejected(smoke):
    results = smoke.model_copy(deep=True)
    results.simulations[0].task_id = load_split().test[0]
    with pytest.raises(TestSetLeakError):
        _summary(results)


def test_semantic_scorer_is_rejected(smoke):
    results = smoke.model_copy(deep=True)
    results.info.communicate_scoring = CommunicateScoring(scorer="semantic")
    with pytest.raises(RecordError, match="substring"):
        _summary(results)


def test_unknown_condition_is_rejected(smoke):
    with pytest.raises(RecordError, match="조건"):
        _summary(smoke, condition="F")


def test_non_ascii_file_needs_utf8_mode(tmp_path, monkeypatch):
    path = tmp_path / "results.json"
    path.write_text('{"note": "—"}', encoding="utf-8")
    monkeypatch.setattr(records, "sys", SimpleNamespace(flags=SimpleNamespace(utf8_mode=0)))
    with pytest.raises(RecordError, match="PYTHONUTF8"):
        load_results(path)


# 결과를 ASCII로만 낸다. UTF-8 모드가 꺼진 자식이 한글을 내면 로캘에 따라 깨진다.
LOAD_IN_CHILD = """
import json, sys
from eval.records import RecordError, load_results
out = {"utf8_mode": sys.flags.utf8_mode}
for path in sys.argv[1:]:
    try:
        out[path] = {"read": json.loads(load_results(path).model_dump_json())}
    except RecordError as e:
        out[path] = {"refused": str(e)}
print(json.dumps(out))
"""


@pytest.mark.parametrize("mode", [0, 1])
def test_guard_in_both_utf8_modes(tmp_path, smoke, mode):
    """모드는 파이썬이 시작할 때 정해지므로 자식에서 본다. -X utf8은 환경 변수 PYTHONUTF8보다 앞선다."""
    raw, ascii_only = tmp_path / "raw.json", tmp_path / "ascii.json"
    raw.write_text(smoke.model_dump_json(), encoding="utf-8")
    write_results(ascii_only, smoke)
    assert not raw.read_bytes().isascii()
    done = subprocess.run([sys.executable, "-X", f"utf8={mode}", "-c", LOAD_IN_CHILD, str(raw), str(ascii_only)],
                          capture_output=True, cwd=REPO_ROOT, stdin=subprocess.DEVNULL, timeout=120)
    assert done.returncode == 0, ascii(done.stderr)
    out = json.loads(done.stdout.decode("ascii"))
    content = {"read": json.loads(smoke.model_dump_json())}
    assert out["utf8_mode"] == mode and out[str(ascii_only)] == content
    if mode:
        assert out[str(raw)] == content
    else:
        assert "ASCII 밖의 문자가 있다" in out[str(raw)]["refused"]


# ------------------------------------------------ 재시도 로그


def test_parse_retry_log_reads_the_console_retry_lines():
    """콘솔에 실제로 남는 줄(2026-12-21 총연습의 로그 모양). WARNING 줄 "failed (attempt n/m)"은 콘솔에 없다."""
    log = "\n".join(
        [
            "  Retry 1/3 for task 12: litellm.APIConnectionError: Ollama_chatException - ",
            "litellm.Timeout: Connection timed out after 600.0 seconds.",
            "  Task 12 succeeded on retry 1",
            "  Retry 1/3 for task 7: AssistantMessage must have either content or ",
            "tool_calls. Got AssistantMessage",
            "  Retry 2/3 for task 7: AssistantMessage must have either content or ",
            "2026-12-21 01:32:32.217 | ERROR    | tau2.runner.progress:run_with_retry:105 - Task 7 failed after 4 attempts: x",
            "  Task 7 failed permanently after 4 attempts: AssistantMessage must have either",
            "2026-12-18 10:00:00.000 | WARNING  | tau2.runner.progress:run_with_retry:102 - Task 5 failed (attempt 1/4): x",
            "Status: 4/6 complete. Avg reward: 0.00 (N=3). 1 running: 12.1(7s)",
        ]
    )
    events = parse_retry_log(log)
    assert [(e.task_id, e.attempt, e.max_attempts) for e in events] == [("12", 1, 4), ("7", 1, 4), ("7", 2, 4)]
    assert events[0].error == "litellm.APIConnectionError: Ollama_chatException -"
    assert events[1].error.startswith("AssistantMessage must have")


# ------------------------------------------------ 명령줄: 저장과 거부


def _settings_file(tmp_path, **overrides):
    path = tmp_path / "run_settings.json"
    path.write_text(json.dumps(builtin_settings(**overrides)), encoding="utf-8")
    return path


def test_cli_writes_summary_and_refuses_overwrite(tmp_path):
    args = [str(FIXTURE), "--condition", "tau2_llm_agent", "--run-name", "smoke", "--out-dir", str(tmp_path),
            "--run-settings", str(_settings_file(tmp_path))]
    assert main(args) == 0
    assert (tmp_path / "smoke.json").exists()
    with pytest.raises(SystemExit):
        main(args)


def test_cli_saves_nothing_when_test_task_present(tmp_path, smoke, capsys):
    results = smoke.model_copy(deep=True)
    results.simulations[0].task_id = load_split().test[0]
    leaked = tmp_path / "leaked.json"
    write_results(leaked, results)
    out = tmp_path / "out"
    with pytest.raises(SystemExit):
        main([str(leaked), "--condition", "tau2_llm_agent", "--run-name", "leak", "--out-dir", str(out),
              "--run-settings", str(_settings_file(tmp_path))])
    err = capsys.readouterr().err
    assert "시험 집합 과제가 섞였다" in err and "ASCII 밖의 문자" not in err, err
    assert not out.exists()


def test_cli_refuses_results_without_settings_file(tmp_path, capsys):
    """모든 실행에 실행 설정 파일이 필요하다 (내장 에이전트 포함)."""
    with pytest.raises(SystemExit):
        main([str(FIXTURE), "--condition", "tau2_llm_agent", "--run-name", "x", "--out-dir", str(tmp_path / "o")])
    assert "실행 설정 파일이 없다" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_context_exceeded_trial_counts_as_near_the_context_limit(smoke):
    """메시지가 남지 않아 토큰으로는 알 수 없는 시행도 "컨텍스트 한도 근접"에 센다."""
    over = _infra_sim(smoke, "ContextWindowExceededError", "litellm.ContextWindowExceededError: prompt is too long")
    over.info["error_traceback"] = 'File ".../src/agents/tau2_agent.py", line 160'
    trial = records.trial_record(over)
    assert (trial.failure_class, trial.near_context_limit) == ("agent_context_exceeded", True)
    assert aggregate([trial])["n_near_context_limit"] == 1
