"""항공 도메인 게이트. 정책 원문에서만 만든다 (후보와 순서: docs/failure-taxonomy.md).

ALL_GATES: 측정 실행에 등록하는 게이트 목록. 바꾸면 게이트 묶음 지문이 바뀐다.
"""

from tool_call_guard.airline.gates.baggage import BaggageNoRemoval
from tool_call_guard.airline.gates.booking import PassengerLimit, PaymentMethodLimits
from tool_call_guard.airline.gates.cancel import CancelEligibility, CancelNoFlownSegment
from tool_call_guard.airline.gates.flights import BasicEconomyNoFlightChange, NoCabinChangeAfterFlown

ALL_GATES: tuple = (
    BaggageNoRemoval(),
    CancelNoFlownSegment(),
    BasicEconomyNoFlightChange(),
    NoCabinChangeAfterFlown(),
    CancelEligibility(),
    PaymentMethodLimits(),
    PassengerLimit(),
)
