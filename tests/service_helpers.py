"""가드 서버·프록시 테스트의 공용 도구: 상태를 실제로 읽는 테스트 게이트와 가짜 상태 소스.

상태 소스는 τ²-bench 항공 db.json을 읽기 전용 스냅숏으로 쓴다 (SnapshotToolCaller).
"""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from server.auth import Keys
from tool_call_guard.airline.service import SnapshotToolCaller
from tool_call_guard.core import GateResult

DB_PATH = Path(__file__).resolve().parents[1] / "external" / "tau2-bench" / "data" / "tau2" / "domains" / "airline" / "db.json"
BASIC_ECONOMY_RES = "1OWO6T"  # cabin basic_economy
ECONOMY_RES = "VAAOXJ"  # cabin economy
BUSINESS_RES = "4WQ150"  # cabin business, 구간 모두 available: 실제 게이트 묶음이 취소를 허용한다


# 테스트에만 쓰는 가짜 키
AGENT_KEY = "agent-" + "x" * 40
OPERATOR_KEY = "operator-" + "y" * 40


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def fake_keys() -> Keys:
    return Keys(agent=AGENT_KEY, operator=OPERATOR_KEY)


class KeyedClient(TestClient):
    """키를 붙여 보내는 클라이언트: 판정 요청에는 agent 키, 나머지에는 operator 키. 키 확인은 test_auth.py가 본다."""

    def request(self, method, url, **kwargs):
        kwargs["headers"] = {**bearer(AGENT_KEY if url == "/v1/check" else OPERATOR_KEY), **(kwargs.get("headers") or {})}
        return super().request(method, url, **kwargs)


def load_db() -> dict:
    return json.loads(DB_PATH.read_text(encoding="utf-8"))


class NoBasicEconomyCancel:
    """테스트 전용 게이트: 예약을 읽어 basic_economy면 취소를 막는다. 예약이 없으면 판정 불가(게이트 출처)."""

    gate_id = "test_no_basic_economy_cancel"
    version = 1
    tool_names = frozenset({"cancel_reservation"})
    rule_refs = ("test",)

    def check(self, call, state):
        res = state.get_reservation(call.arguments["reservation_id"])
        if res is None:
            return GateResult.undecidable(self.gate_id, self.rule_refs, why="reservation not found")
        if res.cabin == "basic_economy":
            return GateResult.block(self.gate_id, self.rule_refs, reason="Basic economy cannot be cancelled (test).",
                                    hint="Offer another option (test).")
        return GateResult.allow(self.gate_id, self.rule_refs)


class Exploding:
    """테스트 전용 게이트: 항상 예외 (게이트 버그 흉내)."""

    gate_id = "test_exploding"
    version = 1
    tool_names = frozenset({"update_reservation_baggages"})
    rule_refs = ("test",)

    def check(self, call, state):
        raise RuntimeError("boom")


class FailingCaller:
    """원격 데이터 소스 장애 흉내: 모든 읽기가 실패한다."""

    def __call__(self, name, arguments):
        raise ConnectionError("upstream down")


def snapshot_caller() -> SnapshotToolCaller:
    return SnapshotToolCaller(load_db())


TEST_GATES = (NoBasicEconomyCancel(), Exploding())
