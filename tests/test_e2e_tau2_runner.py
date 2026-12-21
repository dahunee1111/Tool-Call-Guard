"""실제 τ²-bench 실행기를 통과하는 테스트 (PR #5 검토 2).

eval.run_tau2.main을 개발 과제 1개로 하위 프로세스(PYTHONUTF8=1)에서 돌린다. 모델 API만 가짜다
(시나리오: tests/e2e_tau2_cases.py). 결과는 임시 폴더에 저장하고, 저장소의 실제 결과 폴더는 건드리지 않는다.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import tau2.utils.utils as tau2_utils

from agents.graph import NO_TOOLS_FALLBACK_TEXT
from eval.guard_stats import guard_stats, sim_id_of
from eval.records import load_results, summarize_results
from tests.e2e_tau2_cases import TASK_ID
from tool_call_guard.feedback import BLOCKED_TEXT
from tool_call_guard.log import DecisionLog

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def run(tmp_path):
    real_sims = Path(tau2_utils.DATA_DIR) / "simulations"
    before = sorted(p.name for p in real_sims.iterdir()) if real_sims.exists() else []

    def _run(case: str):
        save_to = f"e2e_{case}"
        env = {**os.environ, "PYTHONUTF8": "1"}
        proc = subprocess.run(
            [sys.executable, "-m", "tests.e2e_tau2_cases", case, str(tmp_path), save_to],
            cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )
        assert proc.returncode == 0, proc.stderr[-3000:]
        report = json.loads((tmp_path / f"{save_to}_report.json").read_text(encoding="utf-8"))
        assert report["exit_code"] == 0
        assert report["agent_replies_left"] == 0 and report["user_replies_left"] == 0  # 준비한 응답을 모두 썼다

        run_dir = tmp_path / "simulations" / save_to
        path = run_dir / "results.json"
        log_path = run_dir / "tool_call_guard" / "decisions.jsonl"
        decisions = DecisionLog(log_path).read() if log_path.exists() else None
        settings = json.loads((run_dir / "tool_call_guard" / "run_settings.json").read_text(encoding="utf-8"))

        after = sorted(p.name for p in real_sims.iterdir()) if real_sims.exists() else []
        assert after == before  # 저장소의 실제 결과 폴더는 그대로다
        return load_results(path), path, decisions, settings

    return _run


def guarded(sim):
    return [m for m in sim.messages if m.role == "assistant" and m.raw_data and "tool_call_guard" in m.raw_data]


def test_block_and_replan_through_real_runner(run, monkeypatch):
    import eval.records as records_module

    # 하위 프로세스에서 ALL_GATES 자리에 테스트 게이트를 넣었으므로, 요약도 그것을 측정용 목록으로 친다
    monkeypatch.setattr(records_module, "measurement_gate_ids", lambda: {"test_block_cancel"})
    results, path, decisions, settings = run("block_and_replan")

    [sim] = results.simulations
    assert str(sim.task_id) == TASK_ID
    assert sim.reward_info is not None  # τ²-bench가 채점까지 했다 (중간에 멈추지 않았다)

    # results.json에 raw_data의 sim_id가 남는다
    sid = sim_id_of(sim)
    assert sid and {r.sim_id for r in decisions} == {sid}

    # 차단된 시도는 τ²-bench 대화 기록에 없고, 넘긴 응답의 raw_data에만 있다
    msgs = guarded(sim)
    assert msgs[-1].content == "I cannot cancel this reservation."
    assert not any(tc.name == "cancel_reservation" for m in sim.messages if m.role == "assistant" for tc in (m.tool_calls or []))
    g = msgs[-1].raw_data["tool_call_guard"]
    assert g["replans"] == 1
    assert g["blocked_attempts"][0]["tool_results"][0]["content"].startswith(BLOCKED_TEXT)

    # 합산 비용: 모델 호출 3번(0.001 + 0.002 + 0.004)이 넘긴 메시지 2개에 나뉘어 들어간다
    assert sum(m.cost for m in msgs) == pytest.approx(0.007)
    assert msgs[-1].usage == {"prompt_tokens": 2000, "completion_tokens": 100}
    summary = summarize_results(
        results, run_name="e2e", condition="E", source_path=path, decisions=decisions, run_settings=settings,
        calls=[],  # generate를 가짜로 바꿔 LiteLLM을 거치지 않으므로 호출 기록이 비어 있다
    )
    assert summary.measurement is True
    # 저장소 루트에서 실행하므로 결과 파일의 info.git_commit은 우리 커밋이다. 요약은 실행 설정 파일의 값을 쓴다.
    from eval.tau2_version import TAU2_COMMIT

    assert results.info.git_commit != TAU2_COMMIT and summary.tau2_commit == TAU2_COMMIT
    assert summary.trials[0].agent.cost == pytest.approx(0.007)
    # 호출 수와 한 호출의 최대 입력은 호출별로 센다 (턴 합산값 2000이 아니라 1000)
    assert (summary.trials[0].agent.calls, summary.trials[0].agent.max_prompt_tokens) == (3, 1000)

    # guard_stats가 판정 기록과 맞는다
    [rec] = decisions
    assert rec.call_id == "c1" and rec.enforced and rec.task_id == TASK_ID
    stats = guard_stats(results, decisions, condition="E")
    agg = stats["aggregate"]
    assert (agg["checked_calls"], agg["would_block"], agg["enforced"], agg["replans"], agg["discarded_records"]) == (1, 1, 1, 1, 0)
    assert agg["no_tools_violations"] == 0
    assert stats["per_trial"][0]["sim_id"] == sid and stats["run_name"] == "e2e_block_and_replan"

    # 실행 설정 파일
    assert settings["condition"] == "E" and settings["agent"] == "tcg_langgraph"
    assert settings["gate_set_fingerprint"] == rec.gate_set_fingerprint
    assert settings["our_commit"] == "abc123" and settings["our_commit_dirty"] is False


def test_no_tools_violation_still_saves_simulation(run):
    """재계획 한도(R=0)를 넘은 뒤 도구 없는 호출이 도구 호출을 돌려줘도 실행이 멈추지 않는다."""
    results, _, decisions, _ = run("no_tools_violation")

    [sim] = results.simulations  # 시뮬레이션이 저장됐다
    assert sim.reward_info is not None
    last = guarded(sim)[-1]
    assert last.content == NO_TOOLS_FALLBACK_TEXT and not last.tool_calls
    g = last.raw_data["tool_call_guard"]
    assert g["no_tools_violation"] is True and g["dropped_tool_calls"][0]["id"] == "c2"
    assert sum(m.cost for m in guarded(sim)) == pytest.approx(0.002)

    agg = guard_stats(results, decisions, condition="E")["aggregate"]
    assert (agg["no_tools_violations"], agg["dropped_tool_calls"], agg["fallback_texts"]) == (1, 1, 1)
    assert agg["n_trials_with_no_tools_violation"] == 1
    assert [r.call_id for r in decisions] == ["c1"]  # 떼어 낸 호출은 판정 기록에 없다


def test_builtin_agent_through_run_script(run):
    """내장 에이전트도 eval.run_tau2(--builtin-agent)로 돌고, 실행 설정 파일로 요약된다."""
    results, path, decisions, settings = run("builtin")

    [sim] = results.simulations
    assert sim.reward_info is not None
    assert results.info.agent_info.implementation == "llm_agent"
    assert decisions is None  # 판정 기록 파일을 만들지 않는다
    assert (settings["agent"], settings["condition"], settings["gates"], settings["gate_set_fingerprint"]) == (
        "llm_agent", "tau2_llm_agent", [], None
    )
    assert settings["tau2_dirty"] is False

    from eval.tau2_version import TAU2_COMMIT

    summary = summarize_results(results, run_name="b", condition="tau2_llm_agent", source_path=path, run_settings=settings, calls=[])
    assert summary.measurement is True and summary.guard is None
    assert summary.tau2_commit == TAU2_COMMIT != results.info.git_commit
    assert summary.trials[0].agent.cost == pytest.approx(0.003)
