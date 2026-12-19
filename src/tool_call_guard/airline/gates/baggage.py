"""수하물 게이트.

G1 수하물 감소 금지 (policy.md 123줄): "The user can add but not remove checked bags."
도구(update_reservation_baggages)는 넘어온 개수로 그대로 덮어쓰므로 감소를 막지 않는다 (tools.py:659-660).
"""

from __future__ import annotations

from tool_call_guard.airline.gates.common import malformed
from tool_call_guard.airline.state import AirlineStateReader
from tool_call_guard.core import GateResult, ToolCall


def _count(value: object) -> int | None:
    """음이 아닌 정수만 개수로 본다. bool은 int의 하위 클래스이므로 따로 뺀다."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


class BaggageNoRemoval:
    """G1: 새 전체 수하물 개수가 예약의 현재 개수보다 작으면 차단한다.

    - 읽는 상태: get_reservation(reservation_id)
    - 판정 불가: reservation_id가 문자열이 아님, total_baggages가 음이 아닌 정수가 아님, 예약이 없음
    - 무료/유료 개수(nonfree_baggages)는 보지 않는다 (B8/G2, 보류).
    """

    gate_id = "baggage_no_removal"
    version = 1
    tool_names = frozenset({"update_reservation_baggages"})
    rule_refs = ("policy.md:123",)

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        reservation_id = call.arguments.get("reservation_id")
        new_total = _count(call.arguments.get("total_baggages"))
        if not isinstance(reservation_id, str):
            return GateResult.undecidable(self.gate_id, self.rule_refs, why=malformed("reservation_id is missing or not a string"))
        if new_total is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why=malformed("total_baggages is missing or not a non-negative integer")
            )

        reservation = state.get_reservation(reservation_id)
        if reservation is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="reservation not found", facts={"reservation_id": reservation_id}
            )

        current = reservation.total_baggages
        facts = {
            "reservation_id": reservation_id,
            "current_total_baggages": current,
            "requested_total_baggages": new_total,
            "reservation_status": reservation.status,
        }
        if new_total < current:
            return GateResult.block(
                self.gate_id,
                self.rule_refs,
                reason=(
                    f"Checked bags can be added but not removed. Reservation {reservation_id} has {current} "
                    f"checked bags, and this call would set {new_total}."
                ),
                hint=(
                    f"Keep total_baggages at {current} or more. If the user wants fewer bags, explain that "
                    "checked bags cannot be removed."
                ),
                facts=facts,
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
