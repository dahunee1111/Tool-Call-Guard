"""우리 항공 도구 목록을 고정 커밋의 τ²-bench 항공 도구와 대조한다.

측정(게이트는 쓰기 목록만 검사)과 서버·프록시(목록 밖 도구는 on_unknown_tool) 모두 이 두 목록에 기대므로,
τ²-bench 쪽이 바뀌면 여기서 먼저 실패해야 한다.
"""

from tau2.domains.airline.data_model import FlightDB
from tau2.domains.airline.tools import AirlineTools
from tau2.domains.airline.utils import AIRLINE_DB_PATH
from tau2.environment.toolkit import MUTATES_STATE_ATTR, ToolType

from eval.run_tau2 import tau2_commit
from eval.tau2_version import TAU2_COMMIT
from tool_call_guard.airline.state import AIRLINE_READ_TOOLS, AIRLINE_WRITE_TOOLS
from tool_call_guard.airline.tool_backed import READ_TOOLS_USED


def _tau2_tools():
    toolkit = AirlineTools(FlightDB.load(AIRLINE_DB_PATH))
    names = set(toolkit.get_tools())
    types = {n: toolkit.tool_type(n) for n in names}
    mutates = {n: getattr(getattr(AirlineTools, n), MUTATES_STATE_ATTR) for n in names}
    return names, types, mutates


def test_installed_tau2_is_the_pinned_commit():
    assert tau2_commit() == TAU2_COMMIT


def test_read_and_write_lists_cover_all_tau2_airline_tools():
    names, _, _ = _tau2_tools()
    assert AIRLINE_READ_TOOLS | AIRLINE_WRITE_TOOLS == names
    assert not AIRLINE_READ_TOOLS & AIRLINE_WRITE_TOOLS


def test_write_list_is_exactly_tau2_write_tools_and_state_mutating_tools():
    names, types, mutates = _tau2_tools()
    assert AIRLINE_WRITE_TOOLS == {n for n in names if types[n] is ToolType.WRITE}
    assert AIRLINE_WRITE_TOOLS == {n for n in names if mutates[n]}  # 읽기 목록의 도구는 하나도 상태를 바꾸지 않는다


def test_state_reader_uses_only_listed_read_tools():
    assert READ_TOOLS_USED <= AIRLINE_READ_TOOLS
