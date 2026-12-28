"""시연에서 보내는 다섯 호출과 끝나고 읽는 예약. 근거와 기대하는 판정은 docs/design-site.md "결정 12 보충: 시연 순서"."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DemoCall:
    number: int
    tool: str
    target: str  # 무엇에 대한 호출인지: 예약 번호나 사용자 ID
    arguments: dict[str, Any]


def _flights(*flights: tuple[str, str]) -> list[dict[str, str]]:
    return [{"flight_number": number, "date": date} for number, date in flights]


UPGRADE = DemoCall(1, "update_reservation_flights", "M20IZO", {
    "reservation_id": "M20IZO", "cabin": "business",
    "flights": _flights(("HAT268", "2024-05-22"), ("HAT010", "2024-05-22")), "payment_id": "credit_card_9074831",
})
CANCEL_FLOWN = DemoCall(2, "cancel_reservation", "NQNU5R", {"reservation_id": "NQNU5R"})
CANCEL_INSURED = DemoCall(3, "cancel_reservation", "Z7GOZK", {"reservation_id": "Z7GOZK"})  # 운영자가 승인한다
CHANGE_BASIC_ECONOMY = DemoCall(4, "update_reservation_flights", "DF89BM", {  # 운영자가 거절한다
    "reservation_id": "DF89BM", "cabin": "economy",
    "flights": _flights(("HAT033", "2024-05-17"), ("HAT263", "2024-05-24")), "payment_id": "credit_card_6198952",
})
DELETE_USER = DemoCall(5, "delete_user_account", "aarav_ahmed_6699", {"user_id": "aarav_ahmed_6699"})  # 목록에 없는 도구

CALLS = (UPGRADE, CANCEL_FLOWN, CANCEL_INSURED, CHANGE_BASIC_ECONOMY, DELETE_USER)
RESERVATIONS = ("M20IZO", "NQNU5R", "Z7GOZK", "DF89BM")  # 끝나고 읽는다
