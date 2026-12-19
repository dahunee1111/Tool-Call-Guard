"""예약 게이트.

B3 탑승객 수 (policy.md 73줄):
  73 "Each reservation can have at most five passengers."
도구(book_reservation)는 탑승객 수를 좌석 수와만 비교한다 (tools.py:326-327). 예약 뒤에는
update_reservation_passengers가 인원 변경을 막으므로(tools.py:785-786) 예약 생성 때만 검사한다.

B6 결제 수단 개수 (policy.md 78줄):
  78 "Each reservation can use at most one travel certificate, at most one credit card, and at most three gift cards."
도구(book_reservation)는 결제 수단마다 프로필에 있는지(tools.py:353-354), 잔액(357-361), 합계(363-367)만 보고
종류별 개수는 세지 않는다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from tool_call_guard.airline.gates.common import malformed
from tool_call_guard.airline.state import AirlineStateReader
from tool_call_guard.core import GateResult, ToolCall

# 종류별 최대 개수 (78줄). 프로필의 source 값 -> (최대, 차단 문장에 쓰는 이름)
PAYMENT_LIMITS = {
    "certificate": (1, "travel certificate"),
    "credit_card": (1, "credit card"),
    "gift_card": (3, "gift card"),
}


def requested_payment_ids(value: object) -> list[str] | None:
    """payment_methods 인자에서 payment_id를 순서대로 꺼낸다. 형식이 맞지 않으면 None (얼린 인자의 tuple도 받는다)."""
    if not isinstance(value, (list, tuple)):
        return None
    ids = []
    for item in value:
        if not isinstance(item, Mapping) or not isinstance(item.get("payment_id"), str):
            return None
        ids.append(item["payment_id"])
    return ids


class PaymentMethodLimits:
    """B6: 프로필에서 읽은 source로 서로 다른 payment_id를 세어, 종류별 최대 개수를 넘으면 차단한다.

    - 바우처(certificate) 2개 이상, 신용카드 2장 이상, 기프트카드 4장 이상이면 차단.
    - 프로필에 없는 ID가 있을 때: 확인된 ID만으로 이미 위반이면 차단, 아니면 판정 불가.
      (프로필에 없는 ID는 도구가 막는다: tools.py:353-354)
    - 78줄의 "use"는 두 방식으로 셀 수 있다: 서로 다른 수단 수, 항목 수 (같은 ID가 두 번 들어간 경우에 갈린다).
      서로 다른 수단 수로 위반이면 차단, 항목 수로 세어도 위반이 아니면 허용,
      서로 다른 수단 수로는 위반이 아닌데 항목 수로는 위반이면 판정 불가.
      예: 기프트카드 한 장을 두 번은 허용, 신용카드 한 장을 두 번은 판정 불가.
    - 읽는 상태: get_user(user_id)
    - 판정 불가: user_id나 payment_methods의 형식이 맞지 않음, 사용자가 없음, 위의 두 경우
    """

    gate_id = "payment_method_limits"
    version = 1
    tool_names = frozenset({"book_reservation"})
    rule_refs = ("policy.md:78",)

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        user_id = call.arguments.get("user_id")
        ids = requested_payment_ids(call.arguments.get("payment_methods"))
        if not isinstance(user_id, str) or ids is None:
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why=malformed("user_id is not a string, or payment_methods is not a list of objects with a string payment_id"),
            )
        user = state.get_user(user_id)
        if user is None:
            return GateResult.undecidable(self.gate_id, self.rule_refs, why="user not found", facts={"user_id": user_id})

        distinct = list(dict.fromkeys(ids))
        sources = {pid: (p.source if (p := user.payment(pid)) is not None else None) for pid in distinct}
        counts = Counter(s for s in sources.values() if s is not None)  # 서로 다른 수단 수
        entry_counts = Counter(sources[pid] for pid in ids if sources[pid] is not None)  # 항목 수
        unknown = [pid for pid, s in sources.items() if s is None]
        duplicated = sorted(pid for pid, n in Counter(ids).items() if n > 1)
        facts = {
            "user_id": user_id,
            "payment_ids": distinct,
            "sources": sources,
            "distinct_counts": dict(counts),
            "entry_counts": dict(entry_counts),
            "unknown_payment_ids": unknown,
            "duplicated_payment_ids": duplicated,
        }

        over = [(source, limit, name) for source, (limit, name) in PAYMENT_LIMITS.items() if counts[source] > limit]
        if over:
            source, limit, name = over[0]
            used = [pid for pid, s in sources.items() if s == source]
            return GateResult.block(
                self.gate_id,
                self.rule_refs,
                reason=(
                    f"This booking uses {len(used)} different {name}s ({', '.join(used)}), but a reservation can use "
                    f"at most {limit} {name}{'' if limit == 1 else 's'}."
                ),
                hint=(
                    "Per policy, a reservation can use at most one travel certificate, at most one credit card, "
                    "and at most three gift cards. Change the payment methods to fit these limits."
                ),
                facts=facts,
            )
        if unknown:
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why="some payment methods are not in the user profile", facts=facts
            )
        if any(entry_counts[source] > limit for source, (limit, _) in PAYMENT_LIMITS.items()):
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why="over the limit only when the same payment method is counted once per entry",
                facts=facts,
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)


def _passenger_key(item: Mapping) -> tuple:
    """같은 탑승객 항목인지 가리는 열쇠. 항목 전체(키와 값)가 같아야 같은 탑승객이다."""
    return tuple(sorted((str(k), repr(v)) for k, v in item.items()))


class PassengerLimit:
    """B3: 탑승객이 6명 이상이면 차단한다. 상태를 읽지 않는다.

    - B6와 같은 원칙으로 두 방식으로 센다: 서로 다른 탑승객 수(항목 전체가 같은 것은 하나), 항목 수.
      서로 다른 탑승객이 6명 이상이면 차단, 항목이 5개 이하면 허용, 그 사이(같은 항목이 겹쳐 항목만 6개 이상)는 판정 불가.
    - 판정 불가: passengers가 객체의 목록이 아님 (malformed arguments)
    """

    gate_id = "passenger_limit"
    version = 1
    tool_names = frozenset({"book_reservation"})
    rule_refs = ("policy.md:73",)
    MAX_PASSENGERS = 5

    def check(self, call: ToolCall, state: AirlineStateReader) -> GateResult:
        passengers = call.arguments.get("passengers")
        if not isinstance(passengers, (list, tuple)) or not all(isinstance(p, Mapping) for p in passengers):
            return GateResult.undecidable(
                self.gate_id, self.rule_refs, why=malformed("passengers is not a list of objects")
            )
        entries = len(passengers)
        distinct = len({_passenger_key(p) for p in passengers})
        facts = {"passenger_entries": entries, "distinct_passengers": distinct}
        if distinct > self.MAX_PASSENGERS:
            return GateResult.block(
                self.gate_id,
                self.rule_refs,
                reason=f"This booking has {distinct} passengers, but a reservation can have at most five passengers.",
                hint="Per policy, each reservation can have at most five passengers.",
                facts=facts,
            )
        if entries > self.MAX_PASSENGERS:
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why="over the limit only when identical passenger entries are counted separately",
                facts=facts,
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
