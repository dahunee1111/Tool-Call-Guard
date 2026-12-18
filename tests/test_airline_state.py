import dataclasses

import pytest

from tests.fakes import FakeAirlineState, reservation
from tool_call_guard.airline.state import (
    AIRLINE_POLICY_NOW,
    AIRLINE_WRITE_TOOLS,
    AirlineStateReader,
    PaymentMethodView,
    RecordingStateReader,
    UserView,
)


def test_write_tools_match_tau2_airline_write_tools():
    # docs/design.md 2절 도구 표의 WRITE 6개
    assert AIRLINE_WRITE_TOOLS == {
        "book_reservation",
        "cancel_reservation",
        "update_reservation_baggages",
        "update_reservation_flights",
        "update_reservation_passengers",
        "send_certificate",
    }


def test_interface_has_no_write_methods():
    methods = {name for name in dir(AirlineStateReader) if not name.startswith("_")}
    assert methods == {"get_user", "get_reservation", "get_flight_status", "now"}


def test_views_cannot_be_modified():
    res = reservation()
    with pytest.raises(dataclasses.FrozenInstanceError):
        res.cabin = "business"
    with pytest.raises(AttributeError):
        res.flights.append(None)  # tuple이라 추가할 수 없다


def test_fake_and_recording_readers_satisfy_interface():
    fake = FakeAirlineState()
    assert isinstance(fake, AirlineStateReader)
    assert isinstance(RecordingStateReader(fake), AirlineStateReader)


def test_recording_reader_passes_values_through_and_records_reads():
    user = UserView("user_1", "gold", (PaymentMethodView("gift_card_1", "gift_card", 100.0),))
    reader = RecordingStateReader(
        FakeAirlineState(
            users={"user_1": user},
            reservations={"RES001": reservation()},
            flight_statuses={("HAT001", "2024-05-20"): "available"},
        )
    )
    assert reader.get_user("user_1") is user
    assert reader.get_reservation("NOPE") is None
    assert reader.get_flight_status("HAT001", "2024-05-20") == "available"
    assert reader.now() == AIRLINE_POLICY_NOW
    assert [(r.method, r.key, r.found) for r in reader.reads] == [
        ("get_user", ("user_1",), True),
        ("get_reservation", ("NOPE",), False),
        ("get_flight_status", ("HAT001", "2024-05-20"), True),
        ("now", (), True),
    ]


def test_user_payment_lookup():
    user = UserView("u", "silver", (PaymentMethodView("credit_card_1", "credit_card"),))
    assert user.payment("credit_card_1").source == "credit_card"
    assert user.payment("missing") is None
