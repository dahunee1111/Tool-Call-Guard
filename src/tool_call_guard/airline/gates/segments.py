"""예약 구간의 항공편 상태 (X3, M5가 같이 쓴다).

"비행한 구간"은 그 날짜의 상태가 flying 또는 landed인 구간이다 (docs/limitations.md 4절).
- policy.md 43줄: flying은 "has taken off but not landed".
- policy.md 42줄: delayed와 on time은 "has not taken off". cancelled도 비행하지 않았다.
날짜로 추정하지 않고 상태만 본다 (날짜가 지났는데 delayed인 HAT018 2024-05-11도 비행하지 않은 것으로 본다).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tool_call_guard.airline.state import AirlineStateReader, ReservationView

FLOWN_STATUSES = frozenset({"flying", "landed"})


@dataclass(frozen=True)
class SegmentStatus:
    flight_number: str
    date: str
    status: str | None  # None: 그 항공편이나 날짜를 찾지 못했다

    @property
    def flown(self) -> bool:
        return self.status in FLOWN_STATUSES

    @property
    def unknown(self) -> bool:
        return self.status is None

    def as_fact(self) -> dict[str, Any]:
        return {"flight_number": self.flight_number, "date": self.date, "status": self.status}


def segment_statuses(reservation: ReservationView, state: AirlineStateReader) -> tuple[SegmentStatus, ...]:
    """예약의 구간마다 상태를 읽는다 (예약에 적힌 순서대로)."""
    return tuple(
        SegmentStatus(seg.flight_number, seg.date, state.get_flight_status(seg.flight_number, seg.date))
        for seg in reservation.flights
    )
