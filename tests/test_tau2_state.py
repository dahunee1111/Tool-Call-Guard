"""τ²-bench 항공 환경에서 상태 읽기가 9번 설계의 조건을 지키는지 확인한다 (모델 호출 없음).

설계 조건 (docs/design.md 4절 "결정 사항"):
- 에이전트가 받은 도구로 읽은 값이 실행기가 바꾼 현재 DB를 본다.
- 읽기는 DB를 바꾸지 않는다 (DB 해시 그대로).
- 읽기 도구만 쓴다.
"""

import pytest

from agents.tau2_state import tau2_airline_state, tau2_tool_caller
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.environment.toolkit import ToolType
from tau2.registry import registry
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.airline.tool_backed import READ_TOOLS_USED


@pytest.fixture
def env():
    return registry.get_env_constructor("airline")()


def any_active_reservation(env):
    return next(r for r in env.tools.db.reservations.values() if r.status is None)


def write(env, name, **arguments):
    msg = env.get_response(Tau2ToolCall(id="w1", name=name, arguments=arguments, requestor="assistant"))
    assert not msg.error, msg.content


def test_used_tools_are_read_tools_and_write_list_matches_tau2(env):
    toolkit = env.tools
    assert all(toolkit.tool_type(name) == ToolType.READ for name in READ_TOOLS_USED)
    tau2_writes = {name for name in toolkit.get_tools() if toolkit.tool_type(name) == ToolType.WRITE}
    assert tau2_writes == AIRLINE_WRITE_TOOLS


def test_reads_match_db_and_do_not_change_it(env):
    db = env.tools.db
    res = any_active_reservation(env)
    user = db.users[res.user_id]
    seg = res.flights[0]
    state = tau2_airline_state(env.get_tools())
    before = env.get_db_hash()

    view = state.get_reservation(res.reservation_id)
    assert view.reservation_id == res.reservation_id
    assert view.cabin == res.cabin
    assert view.passenger_count == len(res.passengers)
    assert view.total_baggages == res.total_baggages
    assert state.get_user(user.user_id).membership == user.membership
    status = state.get_flight_status(seg.flight_number, seg.date)
    assert status == db.flights[seg.flight_number].dates[seg.date].status

    assert env.get_db_hash() == before


def test_read_after_write_sees_new_state(env):
    res = any_active_reservation(env)
    state = tau2_airline_state(env.get_tools())
    old_view = state.get_reservation(res.reservation_id)
    assert old_view.status is None

    write(env, "cancel_reservation", reservation_id=res.reservation_id)  # 실행기 경로로 쓰기

    assert state.get_reservation(res.reservation_id).status == "cancelled"
    assert old_view.status is None  # 이미 읽은 값은 DB와 연결이 끊겨 있다


def test_view_mutation_cannot_reach_db(env):
    res = any_active_reservation(env)
    state = tau2_airline_state(env.get_tools())
    view = state.get_reservation(res.reservation_id)
    with pytest.raises(AttributeError):
        view.flights.append(None)
    assert env.tools.db.reservations[res.reservation_id].cabin == view.cabin


def test_not_found_is_none(env):
    state = tau2_airline_state(env.get_tools())
    assert state.get_reservation("ZZZZZZ") is None
    assert state.get_user("no_such_user_000") is None
    assert state.get_flight_status("HAT999", "2024-05-20") is None
    assert state.get_flight_status("HAT001", "1999-01-01") is None


def test_missing_read_tool_is_rejected(env):
    tools = [t for t in env.get_tools() if t.name != "get_flight_status"]
    with pytest.raises(ValueError, match="get_flight_status"):
        tau2_tool_caller(tools)
