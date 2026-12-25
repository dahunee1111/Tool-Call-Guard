"""가드 집계 테스트 (9번 3단계, 사용자 결정 1).

τ²-bench의 재시도를 흉내 낸다: 같은 과제의 첫 시도가 API 장애로 끊기고(그 시도의 판정 기록은
파일에 남는다), 새 에이전트 객체로 다시 시도해 끝난다. 결과 파일에는 두 번째 시도만 남는다.
"""

from pathlib import Path

import pytest
from tau2.data_model.message import AssistantMessage, UserMessage
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.registry import registry as tau2_registry

import agents.tau2_agent as agent_module
from eval.guard_stats import GuardStatsError, guard_stats, sim_id_of
from eval.records import RecordError, load_results, summarize_results
from tests.test_tau2_agent import BlockCancelOf, FakeGenerate, make_settings, reply
from tool_call_guard.log import DecisionLog

FIXTURE = Path(__file__).parent / "fixtures" / "smoke_qwen3-4b_train_0_1.json"


class FakeApiError(Exception):
    pass


def cancel(rid, cid):
    return Tau2ToolCall(id=cid, name="cancel_reservation", arguments={"reservation_id": rid})


@pytest.fixture
def retried_run(tmp_path, monkeypatch):
    """조건 A(기록 모드). 과제 0: 첫 시도 끊김, 두 번째 시도 완료. 결과 파일에는 두 번째 시도만 남는다."""
    env = tau2_registry.get_env_constructor("airline")()
    active = [r.reservation_id for r in env.tools.db.reservations.values() if r.status is None]
    bad = active[0]
    settings = make_settings(tmp_path, BlockCancelOf(bad), condition="A")

    # 첫 시도: 차단 판정 2건(같은 호출 반복)을 기록한 뒤 API 장애로 끊긴다
    monkeypatch.setattr(
        agent_module, "generate",
        FakeGenerate(reply(cancel(bad, "a1")), reply(cancel(bad, "a2")), FakeApiError("503")),
    )
    first = agent_module.GuardedLangGraphAgent(env.get_tools(), env.get_policy(), "fake", {}, task_id="0", settings=settings)
    state = first.get_init_state()
    first.generate_next_message(UserMessage(role="user", content="cancel"), state)
    first.generate_next_message(UserMessage(role="user", content="again"), state)
    with pytest.raises(FakeApiError):
        first.generate_next_message(UserMessage(role="user", content="and again"), state)

    # 재시도: 새 에이전트 객체. 차단 판정 1건
    env2 = tau2_registry.get_env_constructor("airline")()
    monkeypatch.setattr(agent_module, "generate", FakeGenerate(reply(cancel(bad, "b1")), reply(content="Done.")))
    second = agent_module.GuardedLangGraphAgent(env2.get_tools(), env2.get_policy(), "fake", {}, task_id="0", settings=settings)
    state2 = second.get_init_state()
    out1, state2 = second.generate_next_message(UserMessage(role="user", content="cancel"), state2)
    out2, state2 = second.generate_next_message(UserMessage(role="user", content="thanks"), state2)

    # 결과 파일: 과제 0의 시뮬레이션 메시지를 두 번째 시도의 대화로 바꾼다. 과제 1은 그대로(우리 에이전트 아님)
    results = load_results(FIXTURE)
    sims = list(results.simulations)
    task0 = next(i for i, s in enumerate(sims) if str(s.task_id) == "0")
    sims[task0] = sims[task0].model_copy(update={"messages": [UserMessage(role="user", content="cancel"), out1, UserMessage(role="user", content="thanks"), out2]})
    # 결과 파일의 에이전트 이름을 우리 에이전트로 (원래 파일은 내장 에이전트 실행이다)
    info = results.info.model_copy(update={"agent_info": results.info.agent_info.model_copy(update={"implementation": "tcg_langgraph"})})
    results = results.model_copy(update={"simulations": sims, "info": info})
    records = DecisionLog(settings.decision_log_path).read()
    return results, records, first.sim_id, second.sim_id


def test_only_records_of_surviving_attempt_are_counted(retried_run):
    results, records, dead_sim, live_sim = retried_run
    assert {r.sim_id for r in records} == {dead_sim, live_sim}  # 파일에는 둘 다 남아 있다

    stats = guard_stats(results, records, condition="A")
    by_task = {t["task_id"]: t for t in stats["per_trial"]}
    assert by_task["0"]["sim_id"] == live_sim
    assert by_task["0"]["would_block"] == 1  # 끊긴 시도의 2건은 섞이지 않는다
    assert by_task["0"]["repeated_blocks"] == 0
    assert by_task["1"]["sim_id"] is None and by_task["1"]["would_block"] == 0

    agg = stats["aggregate"]
    assert agg["would_block"] == 1
    assert agg["discarded_records"] == 2
    assert agg["discarded_sim_ids"] == 1
    # 버려진 시도마다 한 줄. 판정 기록에서 나오는 수만 있고, 메시지에서 나오는 수(replans 등)는 없다
    assert stats["discarded"] == [{
        "sim_id": dead_sim, "task_id": "0", "checked_calls": 2, "would_block": 2, "repeated_blocks": 1,
        "enforced": 0, "withheld": 0, "undecidable_gate": 0, "undecidable_state_unavailable": 0,
    }]
    assert stats["run_name"] == "run"
    # 게이트별 수도 결과 파일에 남은 시도의 기록만 센다. 기록 모드라 실제 차단은 0
    assert agg["per_gate"] == {"test_block_cancel": {"checked": 1, "would_block": 1, "enforced": 0, "undecidable": 0}}


def test_no_discarded_attempts_gives_an_empty_list(retried_run):
    results, records, dead_sim, _ = retried_run
    stats = guard_stats(results, [r for r in records if r.sim_id != dead_sim], condition="A")
    assert stats["discarded"] == [] and stats["aggregate"]["discarded_records"] == 0


def _record(gate_outcomes, enforced=False):
    from types import SimpleNamespace

    return SimpleNamespace(enforced=enforced, gate_results=[{"gate_id": g, "outcome": o} for g, o in gate_outcomes])


def test_per_gate_counts_count_each_gate_and_enforced_only_with_block():
    from eval.guard_stats import per_gate_counts

    counts = per_gate_counts([
        _record([("g1", "block"), ("g2", "block")], enforced=True),  # 두 게이트가 함께 막았다: 게이트마다 센다
        _record([("g1", "undecidable"), ("g2", "allow")], enforced=False),
        _record([("g1", "allow"), ("g2", "block")], enforced=False),  # 기록 모드
        _record([("g1", "allow"), ("g2", "block")], enforced=True),  # g2만 막았다: g1의 실제 차단이 아니다
    ])
    assert counts == {
        "g1": {"checked": 4, "would_block": 1, "enforced": 1, "undecidable": 1},
        "g2": {"checked": 4, "would_block": 3, "enforced": 2, "undecidable": 0},
    }


def test_trial_number_comes_from_results_via_sim_id(retried_run):
    results, records, _, live_sim = retried_run
    stats = guard_stats(results, records, condition="A")
    sim = next(s for s in results.simulations if str(s.task_id) == "0")
    row = next(t for t in stats["per_trial"] if t["sim_id"] == live_sim)
    assert row["trial"] == sim.trial
    assert sim_id_of(sim) == live_sim


def settings_for(records, **overrides):
    """retried_run에 맞는 실행 설정 파일 내용."""
    base = {
        "run_name": "run", "agent": "tcg_langgraph", "condition": "A", "wiring_check": False, "wiring_gates": [],
        "gates": ["test_block_cancel@1"], "gate_set_fingerprint": records[0].gate_set_fingerprint,
        "tau2_commit": "c93a1616fa14a7a9fb1a4ff61bb426ba116b4199",
    }
    return {**base, **overrides}


@pytest.fixture
def test_gate_is_measurement_gate(monkeypatch):
    """테스트 게이트를 측정용 목록에 있는 것으로 친다 (2겹 검사를 통과시키기 위해)."""
    import eval.records as records_module

    monkeypatch.setattr(records_module, "measurement_gate_ids", lambda: {"test_block_cancel"})


def test_summary_includes_guard_and_requires_decisions(retried_run, test_gate_is_measurement_gate):
    results, records, _, _ = retried_run
    settings = settings_for(records)
    summary = summarize_results(results, run_name="s", condition="A", source_path=FIXTURE, decisions=records, run_settings=settings)
    data = summary.to_dict()
    assert data["guard"]["aggregate"]["discarded_records"] == 2
    assert data["measurement"] is True
    with pytest.raises(RecordError, match="판정 기록이 필요"):
        summarize_results(results, run_name="s", condition="A", source_path=FIXTURE, run_settings=settings)
    with pytest.raises(RecordError, match="없어야"):
        summarize_results(results, run_name="s", condition="tau2_llm_agent", source_path=FIXTURE, decisions=records)


def test_mismatched_condition_is_rejected(retried_run):
    results, records, _, _ = retried_run
    with pytest.raises(GuardStatsError, match="조건"):
        guard_stats(results, records, condition="E")


def test_records_from_another_run_are_rejected(retried_run):
    import dataclasses

    results, records, _, _ = retried_run
    other = dataclasses.replace(records[0], run_name="other_run")
    with pytest.raises(GuardStatsError, match="다른 실행"):
        guard_stats(results, records + [other], condition="A")


def test_two_sim_ids_in_one_simulation_is_an_error(retried_run):
    results, records, dead_sim, live_sim = retried_run
    sim = next(s for s in results.simulations if str(s.task_id) == "0")
    msgs = list(sim.messages)
    tampered = msgs[1].model_copy(
        update={"raw_data": {**msgs[1].raw_data, "tool_call_guard": {**msgs[1].raw_data["tool_call_guard"], "sim_id": dead_sim}}}
    )
    bad_sim = sim.model_copy(update={"messages": [msgs[0], tampered, *msgs[2:]]})
    with pytest.raises(GuardStatsError, match="sim_id가 하나가 아니다"):
        sim_id_of(bad_sim)
