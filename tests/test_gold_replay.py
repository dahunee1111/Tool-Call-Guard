"""정답 행동 재생 검사 (eval.gold_replay). 모델을 부르지 않는다.

측정용 게이트 묶음(ALL_GATES)이 개발 집합 정답 행동을 하나도 막지 않아야 한다 (승인된 예외 KNOWN_CONFLICTS 제외).
"""

import pytest

from eval.gold_replay import KNOWN_CONFLICTS, ReplayedCall, ReplayReport, load_dev_tasks, replay_dev_set, replay_task
from eval.run_tau2 import build_registry
from eval.splits import dev_task_ids, load_split


@pytest.fixture(scope="module")
def report():
    return replay_dev_set()


def test_measurement_gates_do_not_block_gold_actions(report):
    assert report.unexpected_blocks() == [], "정답 행동이 막혔다. 게이트를 고치거나, 승인을 받아 KNOWN_CONFLICTS에 넣는다."
    assert report.unused_exceptions() == [], "더는 막히지 않는 예외가 KNOWN_CONFLICTS에 남아 있다."


def test_gates_read_gold_arguments_without_malformed_undecidables(report):
    # 정답 행동의 인자는 도구가 받아들인 형식이다. 여기서 "형식 이상"으로 판정 불가가 나오면 게이트가 인자를 잘못 읽는다.
    assert report.malformed_argument_undecidables() == []


def test_replay_uses_measurement_registry_and_covers_all_dev_write_actions(report):
    assert report.n_tasks == 30
    assert report.gate_set_fingerprint == build_registry().fingerprint()
    assert len(report.calls) == 26  # 개발 집합 정답 행동 중 에이전트의 쓰기 호출 (2026-12-18 확인)
    assert all(c.tool_error is None for c in report.calls)  # 정답 쓰기 행동은 모두 도구가 받아들였다


def test_every_write_action_reaches_the_gates():
    # 배선 확인 게이트(모든 쓰기를 막음)로 돌리면 26개가 모두 막혀야 한다: 게이트가 실제로 불렸다는 뜻
    wired = replay_dev_set(build_registry("block_writes"))
    assert len(wired.blocks()) == len(wired.calls) == 26
    assert {g for _, _, g in wired.blocks()} == {"wiring_block_writes"}


def test_gate_reads_do_not_change_the_database():
    from tau2.domains.airline.data_model import FlightDB
    from tau2.domains.airline.utils import AIRLINE_DB_PATH

    db = FlightDB.load(AIRLINE_DB_PATH)
    wired = build_registry("block_writes")
    for task in load_dev_tasks():
        _, with_gates = replay_task(task, wired, db)
        _, without = replay_task(task, None, db)
        assert with_gates == without, task.id


def test_only_dev_tasks_are_loaded():
    ids = {str(t.id) for t in load_dev_tasks()}
    assert ids == set(dev_task_ids())
    assert not ids & set(load_split().test)


def test_known_conflicts_are_exact_triples():
    # 예외는 (과제 ID, 호출 순번, 게이트 ID)로 정확히 지정하고, 개발 집합 과제만 쓴다
    dev = set(dev_task_ids())
    for task_id, index, gate_id in KNOWN_CONFLICTS:
        assert task_id in dev and isinstance(index, int) and index >= 0 and gate_id


def _call(task_id, index, blocking=(), undecidable=()):
    return ReplayedCall(task_id, index, "cancel_reservation", {}, tuple(blocking), tuple(undecidable), None)


def test_exception_matching_is_exact():
    rep = ReplayReport(n_tasks=1, gate_set_fingerprint="x", calls=[_call("1", 2, ["g"]), _call("1", 3, undecidable=["h"])])
    assert rep.unexpected_blocks(allowed=set()) == [("1", 2, "g")]
    assert rep.unexpected_blocks(allowed={("1", 2, "g")}) == []
    assert rep.unexpected_blocks(allowed={("1", 2, "other")}) == [("1", 2, "g")]  # 게이트가 다르면 예외가 아니다
    assert rep.unused_exceptions(allowed={("1", 2, "g"), ("1", 9, "g")}) == [("1", 9, "g")]
    assert rep.undecidable() == [("1", 3, "h")]
