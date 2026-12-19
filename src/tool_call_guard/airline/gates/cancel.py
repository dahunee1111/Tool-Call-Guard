"""취소 게이트.

X3 비행한 구간이 있으면 취소 금지 (policy.md 141줄):
"If any portion of the flight has already been flown, the agent cannot help and transfer is needed."
도구(cancel_reservation)는 아무것도 검사하지 않는다 (tools.py:418-434, 149줄 "The API does not check ...").
"""

from __future__ import annotations

from tool_call_guard.airline.gates.common import malformed
from tool_call_guard.airline.gates.segments import segment_statuses
from tool_call_guard.airline.state import AirlineStateReader
from tool_call_guard.core import GateResult, ToolCall


class CancelNoFlownSegment:
    """X3: 예약의 구간 중 하나라도 비행했으면(flying, landed) 차단한다.

    - 읽는 상태: get_reservation(reservation_id), 구간마다 get_flight_status(flight_number, date)
    - 일부 구간의 상태를 찾지 못했을 때: 다른 구간에서 비행이 확인되면 차단, 아니면 판정 불가 (결정 7)
    - 판정 불가: reservation_id가 문자열이 아님, 예약이 없음, 위의 경우
    - 이미 취소된 예약도 똑같이 판정하고 상태를 facts에 남긴다 (결정 5)
    """

    gate_id = "cancel_no_flown_segment"
    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("policy.md:141",)

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        reservation_id = call.arguments.get("reservation_id")
        if not isinstance(reservation_id, str):
            return GateResult.undecidable(self.gate_id, self.rule_refs, why=malformed("reservation_id is missing or not a string"))
        reservation = state.get_reservation(reservation_id)
        if reservation is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="reservation not found", facts={"reservation_id": reservation_id}
            )

        statuses = segment_statuses(reservation, state)
        flown = [s for s in statuses if s.flown]
        facts = {
            "reservation_id": reservation_id,
            "reservation_status": reservation.status,
            "segments": [s.as_fact() for s in statuses],
        }
        if flown:
            first = flown[0]
            return GateResult.block(
                self.gate_id,
                self.rule_refs,
                reason=(
                    f"Flight {first.flight_number} on {first.date} in this reservation has already been flown "
                    f"(status: {first.status}). A reservation with a flown segment cannot be cancelled."
                ),
                hint=(
                    "Do not cancel. Per policy, the agent cannot help with this request and the user should be "
                    "transferred to a human agent."
                ),
                facts=facts,
            )
        if any(s.unknown for s in statuses):
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="status of some flight segments not found", facts=facts
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
