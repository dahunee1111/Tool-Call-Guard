"""예약 게이트.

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
    - 같은 ID가 두 번 이상 들어갔고 서로 다른 ID 기준으로는 위반이 아니면 판정 불가.
      항목 수로 세는 해석과 서로 다른 수단 수로 세는 해석이 갈릴 수 있기 때문이다.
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
        counts = Counter(s for s in sources.values() if s is not None)
        unknown = [pid for pid, s in sources.items() if s is None]
        duplicated = sorted(pid for pid, n in Counter(ids).items() if n > 1)
        facts = {
            "user_id": user_id,
            "payment_ids": distinct,
            "sources": sources,
            "counts": dict(counts),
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
        if duplicated:
            return GateResult.undecidable(
                self.gate_id,
                self.rule_refs,
                why="the same payment method appears more than once (count by entries or by distinct methods)",
                facts=facts,
            )
        return GateResult.allow(self.gate_id, self.rule_refs, facts=facts)
