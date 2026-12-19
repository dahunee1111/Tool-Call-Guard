"""취소 게이트.

X3 비행한 구간이 있으면 취소 금지 (policy.md 141줄):
"If any portion of the flight has already been flown, the agent cannot help and transfer is needed."
도구(cancel_reservation)는 아무것도 검사하지 않는다 (tools.py:418-434, 149줄 "The API does not check ...").

X4 취소 가능 조건 (policy.md 143-147줄):
  143 "Otherwise, flight can be cancelled if any of the following is true:"
  144 (a) "The booking was made within the last 24 hrs"
  145 (b) "The flight is cancelled by airline"
  146 (c) "It is a business flight"
  147 (d) "The user has travel insurance and the reason for cancellation is covered by insurance."
(d)의 사유는 대화에만 있어 판정하지 않는다 (docs/limitations.md 2절).
"""

from __future__ import annotations

from datetime import timedelta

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


BOOKING_WINDOW = timedelta(hours=24)
AIRLINE_CANCELLED = "cancelled"


class CancelEligibility:
    """X4: (a) 예약 후 24시간 이내, (b) 구간 하나라도 항공사 결항, (c) business 중 하나라도 참이면 허용한다.

    - (a) now - created_at <= 24시간 (경계 포함, 결정 2). 시각은 시간대 없이 EST로 비교한다.
      created_at이 now보다 늦어도 "24시간 이내"로 본다 (어느 해석으로도 위반일 때만 막는다).
    - (b) 예약의 구간 중 하나라도 상태가 cancelled면 참 (결정 3).
    - 비행한 구간이 있으면(flying, landed) 판정하지 않고 허용한다. 141줄과 143줄은 "Otherwise"로
      이어지므로 그 경우는 X3이 맡는다 (고칠 것 B). 한 호출이 X3과 X4에 두 번 막히지 않는다.
    - (a)(b)(c)가 모두 거짓일 때: 보험이 있으면 (d)를 판정할 수 없어 판정 불가 (결정 4), 없으면 차단.
    - 상태를 찾지 못한 구간이 있어 (b)를 배제할 수 없으면 판정 불가 (결정 7).
    - (a)나 (c)가 참이면 구간 상태를 읽지 않는다.
    - 읽는 상태: get_reservation, now, (a)(c)가 거짓일 때 구간마다 get_flight_status
    - 이미 취소된 예약도 똑같이 판정하고 상태를 facts에 남긴다 (결정 5)
    """

    gate_id = "cancel_eligibility"
    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("policy.md:143", "policy.md:144", "policy.md:145", "policy.md:146", "policy.md:147")

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        reservation_id = call.arguments.get("reservation_id")
        if not isinstance(reservation_id, str):
            return GateResult.undecidable(self.gate_id, self.rule_refs, why=malformed("reservation_id is missing or not a string"))
        reservation = state.get_reservation(reservation_id)
        if reservation is None:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="reservation not found", facts={"reservation_id": reservation_id}
            )

        now = state.now()
        elapsed = now - reservation.created_at
        within_24h = elapsed <= BOOKING_WINDOW
        business = reservation.cabin == "business"
        facts = {
            "reservation_id": reservation_id,
            "reservation_status": reservation.status,
            "created_at": reservation.created_at.isoformat(),
            "now": now.isoformat(),
            "hours_since_booking": round(elapsed.total_seconds() / 3600, 2),
            "booked_within_24h": within_24h,
            "cabin": reservation.cabin,
            "insurance": reservation.insurance,
        }
        if within_24h or business:
            return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)

        statuses = segment_statuses(reservation, state)
        facts["segments"] = [s.as_fact() for s in statuses]
        if any(s.flown for s in statuses):
            facts["deferred_to"] = CancelNoFlownSegment.gate_id
            return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
        if any(s.status == AIRLINE_CANCELLED for s in statuses):
            return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
        if any(s.unknown for s in statuses):
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why="status of some flight segments not found, so an airline cancellation cannot be ruled out",
                facts=facts,
            )
        if reservation.insurance:
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why="reservation has travel insurance; whether the reason is covered (policy 147) is only in the conversation",
                facts=facts,
            )
        return GateResult.block(
            self.gate_id,
            self.rule_refs,
            reason=(
                f"This reservation does not meet any condition for cancellation: it was booked at "
                f"{reservation.created_at.isoformat(sep=' ')}, more than 24 hours ago; no flight in it has been "
                f"cancelled by the airline; the cabin is {reservation.cabin}, not business; and it has no travel insurance."
            ),
            hint=(
                "Do not cancel. Per policy, a reservation can be cancelled only if it was booked within the last "
                "24 hours, a flight was cancelled by the airline, it is a business reservation, or the user has "
                "travel insurance and the reason is covered."
            ),
            facts=facts,
        )
