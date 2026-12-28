"""프록시의 승인 대기와 재판정 (docs/design-site.md 결정 11 보충). 가짜 upstream과 실제 저장소를 쓴다. 모델을 부르지 않는다."""

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import anyio
import anyio.to_thread
import pytest
from mcp import Client, StdioServerParameters

import proxy.__main__ as entry
from proxy.proxy import CHANGED_TEXT, EXPIRED_TEXT, REJECTED_TEXT, UNREADABLE_TEXT, StoreRecorder, same_situation
from server.app import create_app
from server.store import ApprovalStateError, Store
from tests.proxy_helpers import BrokenPipe, FakeAirlineUpstream, run_proxy, text
from tests.service_helpers import (
    BASIC_ECONOMY_RES,
    BUSINESS_RES,
    ECONOMY_RES,
    Clock,
    KeyedClient,
    NoBasicEconomyCancel,
    assert_consistent,
    checked,
    fake_keys,
    load_db,
    snapshot_caller,
)
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.core import GateResult
from tool_call_guard.service import GUARD_ERROR_TEXT, ServiceConfig

ROOT = Path(__file__).resolve().parents[1]
CANCEL, PASSENGERS, READ = "cancel_reservation", "update_reservation_passengers", "get_reservation_details"
ASK = {"approval_tools": {CANCEL}}


class Scripted:
    """테스트 전용 게이트: 정해 둔 판정을 낸다. 문자열이면 그 이유의 판정 불가, None이면 허용, 함수면 부른다."""

    version = 1
    tool_names = frozenset({CANCEL})
    rule_refs = ("test",)

    def __init__(self, gate_id, says=None):
        self.gate_id, self.says = gate_id, says

    def check(self, call, state):
        if callable(self.says):
            return self.says()
        if self.says is None:
            return GateResult.allow(self.gate_id, self.rule_refs)
        return GateResult.undecidable(self.gate_id, self.rule_refs, why=self.says)


async def in_thread(function, *args):
    return await anyio.to_thread.run_sync(function, *args)


async def pending(store, count=1):
    """승인 대기 항목이 count개가 될 때까지 기다린다."""
    while len(items := await in_thread(store.list_approvals, "pending")) < count:
        await anyio.sleep(0.01)
    return items


def ask(act, *, store=None, recorder=None, rid=ECONOMY_RES, **kwargs):
    """승인이 필요한 취소를 보내고, 기다리는 동안 act(store, upstream, 승인 ID)를 한다. (답, upstream, 저장소, 승인 항목, events 줄)."""
    store = store or Store()
    up = kwargs.pop("upstream", None) or FakeAirlineUpstream(load_db())
    answers = []

    async def scenario(client):
        async def send():
            answers.append(await client.call_tool(CANCEL, {"reservation_id": rid}))

        async with anyio.create_task_group() as tg:
            tg.start_soon(send)
            [item] = await pending(store)
            assert up.writes() == [] and answers == []  # 정해지기 전에는 닿지 않는다
            await in_thread(act, store, up, item["approval_id"])

    run_proxy(scenario, upstream=up, recorder=recorder or StoreRecorder(store), **{**ASK, **kwargs})
    [item] = store.list_approvals()
    event = store.list_activity(10)[0]
    assert event["approval_id"] == item["approval_id"] and event["executor"] == "proxy"
    assert_consistent(store)
    return answers[0], up, store, item, event


def approve(store, up, approval_id):
    store.decide_approval(approval_id, approve=True, by="kim", note="secret note")


def then(change):
    """그 사이에 상황이 바뀐 뒤 승인한다."""
    def act(store, up, approval_id):
        change(up)
        approve(store, up, approval_id)
    return act


# ---------------------------------------------------------------- 승인되어 실행한다


def assert_executed_once(answer, up, store, item, event):
    assert not answer.is_error and json.loads(text(answer)) == {"ok": CANCEL}
    assert up.writes() == [CANCEL] and event["outcome"] == "executed"
    assert item["recheck_decision_id"] is not None and len(store.list_activity(10)) == 1  # 재판정 기록에는 events 줄이 없다
    assert len(store.list_decisions()) == 2


def test_recheck_allows_then_runs_once():
    """처음에는 판정 불가라 승인을 받았는데, 다시 보니 판정할 수 있고 허용이다."""
    gate = Scripted("a", "unknown")
    result = ask(then(lambda up: setattr(gate, "says", None)), gates=(gate,), approval_tools=(), on_undecidable="needs_approval")
    assert_executed_once(*result)
    assert result[2].get_decision(result[3]["recheck_decision_id"])["verdict"] == "allow"


@pytest.mark.parametrize("cfg", [{}, {"on_undecidable": "needs_approval"}])
def test_recheck_needs_approval_for_the_same_reasons_then_runs(cfg):
    gates = (Scripted("a", "why a"), Scripted("b", "why b"))
    result = ask(approve, gates=gates, **cfg)
    assert_executed_once(*result)
    assert result[2].get_decision(result[3]["recheck_decision_id"])["verdict"] == "needs_approval"


def test_recheck_with_fewer_reasons_runs():
    gates = (Scripted("a", "why a"), Scripted("b", "why b"))
    assert_executed_once(*ask(then(lambda up: setattr(gates[0], "says", None)), gates=gates, on_undecidable="needs_approval"))


# ---------------------------------------------------------------- 승인됐지만 상황이 달라 실행하지 않는다


def assert_blocked_by_recheck(result, message):
    answer, up, store, item, event = result
    assert answer.is_error and text(answer) == message and up.writes() == []
    assert (item["status"], event["outcome"]) == ("approved", "recheck_blocked")


@pytest.mark.parametrize("change", ["new gate", "other reason", "new approval reason"])
@pytest.mark.parametrize("on_undecidable", ["needs_approval", "allow"])
def test_new_situation_is_not_covered_by_the_approval(change, on_undecidable):
    a, b = Scripted("a", "why a"), Scripted("b")
    proxies = []

    def happen(up):
        if change == "new gate":
            b.says = "why b"
        elif change == "other reason":
            a.says = "another why"
        else:  # 이유가 하나 더 생긴 것만 따로 본다: 판정 불가는 그대로이고 승인 이유가 늘었다
            proxies[0].service.config = ServiceConfig(approval_tools={CANCEL}, on_undecidable="needs_approval")

    cfg = {"on_undecidable": on_undecidable}
    if change == "new approval reason":
        cfg = {"approval_tools": (), "on_undecidable": "needs_approval"} if on_undecidable == "needs_approval" else {}
    result = ask(then(happen), gates=(a, b), on_proxy=proxies.append, **cfg)
    assert_blocked_by_recheck(result, CHANGED_TEXT)
    assert result[3]["recheck_decision_id"] is not None


def test_same_situation_compares_gate_and_reason_together():
    """두 게이트의 이유가 서로 바뀐 것도 새 상황이다. 게이트나 이유만 따로 보면 놓친다."""
    def outcome(a, b):
        cfg = ServiceConfig(on_undecidable="needs_approval")
        service = build_airline_service(snapshot_caller(), cfg, gates=(Scripted("a", a), Scripted("b", b)))
        return service.check(*checked("approval")[:2])

    first = outcome("x", "y")
    assert same_situation(first, first) and same_situation(first, outcome("x", None)) and same_situation(first, outcome(None, None))
    assert not same_situation(first, outcome("y", "x")) and not same_situation(outcome("x", None), first)
    assert not same_situation(replace(first, approval_reasons=()), first)


def test_state_changed_so_the_recheck_blocks():
    """기다리는 동안 예약이 basic economy가 됐다. 보통의 차단과 같은 글을 준다."""
    result = ask(then(lambda up: up.db["reservations"][ECONOMY_RES].update(cabin="basic_economy")))
    usual, _, _ = run_proxy(lambda c: c.call_tool(CANCEL, {"reservation_id": BASIC_ECONOMY_RES}))
    assert_blocked_by_recheck(result, text(usual))
    assert result[2].get_decision(result[3]["recheck_decision_id"])["verdict"] == "block"


@pytest.mark.parametrize("on_gate_error", ["fail_closed", "fail_open"])
@pytest.mark.parametrize("failure", ["error", "timeout"])
def test_recheck_that_cannot_finish_never_runs(on_gate_error, failure):
    """다시 확인하지 못했으면 fail_open이어도 실행하지 않는다. 최근 판정에는 막힌 게이트 오류로 따로 보인다."""
    gate, release = Scripted("a"), threading.Event()

    def broken():
        if failure == "error":
            raise RuntimeError("boom")
        release.wait(5)
        return GateResult.allow("a", ("test",))

    try:
        result = ask(then(lambda up: setattr(gate, "says", broken)), gates=(gate,), on_gate_error=on_gate_error,
                     read_timeout=0.1, check_timeout=0.4)
    finally:
        release.set()
    assert_blocked_by_recheck(result, GUARD_ERROR_TEXT)
    store = result[2]
    assert result[3]["recheck_decision_id"] is None
    [_, extra] = store.list_activity(10)
    assert (extra["kind"], extra["verdict"], extra["outcome"]) == ("guard_error", "block", "not_executed")
    [row] = store.list_guard_errors()
    assert ("boom" if failure == "error" else "CheckTimeout") in row["error"] and row["on_gate_error"] == on_gate_error


# ---------------------------------------------------------------- upstream의 답


def test_upstream_error_after_approval():
    answer, up, _, _, event = ask(approve, upstream=FakeAirlineUpstream(load_db(), write_error="Error: no"))
    assert answer.is_error and text(answer) == "Error: no" and up.writes() == [CANCEL] and event["outcome"] == "upstream_error"


def test_upstream_exception_after_approval_leaves_the_outcome_open():
    store = Store(clock=(clock := Clock()))

    async def scenario(client):
        async def send():
            try:
                assert (await client.call_tool(CANCEL, {"reservation_id": ECONOMY_RES})).is_error
            except Exception:
                pass  # 어느 쪽이든 오류로 알린다

        async with anyio.create_task_group() as tg:
            tg.start_soon(send)
            [item] = await pending(store)
            await in_thread(approve, store, None, item["approval_id"])

    run_proxy(scenario, recorder=StoreRecorder(store), wrap=BrokenPipe, **ASK)
    assert store.list_activity(10)[0]["outcome"] == "waiting"  # 실행됐는지 모르므로 적지 않았다
    clock.advance(50)
    assert store.list_activity(10)[0]["outcome"] is None
    assert_consistent(store)


# ---------------------------------------------------------------- 거절과 만료


def test_rejected():
    answer, up, _, item, event = ask(lambda s, up, aid: s.decide_approval(aid, approve=False, by="kim", note="secret note"))
    assert answer.is_error and text(answer) == REJECTED_TEXT and up.writes() == []
    assert (item["status"], event["outcome"]) == ("rejected", "rejected")


def test_expired_by_the_clock_of_the_store():
    """만료는 저장소가 정한다. 프록시의 시계로는 시간이 지났어도 저장소의 시계가 멈춰 있으면 계속 기다린다."""
    store = Store(clock=(clock := Clock()))

    def act(store_, up, approval_id):
        time.sleep(1.4)
        assert store.get_approval(approval_id)["status"] == "pending"
        clock.advance(1)

    answer, up, _, item, event = ask(act, store=store, approval_timeout=1)
    assert answer.is_error and text(answer) == EXPIRED_TEXT and up.writes() == []
    assert (item["status"], event["outcome"]) == ("expired", "expired")


def test_operator_decides_over_http(tmp_path):
    """가드 서버가 같은 DB 파일을 열고, 운영자가 HTTP로 승인하거나 거절한다."""
    for action, outcome in (("approve", "executed"), ("reject", "rejected")):
        path = tmp_path / f"{action}.sqlite3"
        server_store = Store(path)
        service = build_airline_service(snapshot_caller(), ServiceConfig(), gates=(NoBasicEconomyCancel(),))
        http = KeyedClient(create_app(service, server_store, keys=fake_keys()))

        def act(store, up, approval_id):
            [item] = http.get("/v1/approvals", params={"status": "pending"}).json()["items"]
            assert item["approval_id"] == approval_id and item["call"]["name"] == CANCEL
            assert http.post(f"/v1/approvals/{approval_id}/{action}", json={"by": "kim"}).status_code == 200

        _, up, store, _, _ = ask(act, store=Store(path))
        [event] = http.get("/v1/activity").json()["items"]
        assert event["outcome"] == outcome and up.writes() == ([CANCEL] if action == "approve" else [])
        store.close()
        server_store.close()


def test_texts_are_fixed_and_say_it_was_not_executed():
    assert [REJECTED_TEXT, EXPIRED_TEXT, CHANGED_TEXT, UNREADABLE_TEXT] == [
        "This tool call required human approval, and the request was rejected. It was not executed.",
        "This tool call required human approval, and no decision was made in time. It was not executed.",
        "This tool call was approved, but the situation changed before it could run, so the approval no longer applies. It was not executed.",
        "This tool call required human approval, but the decision could not be read. It was not executed.",
    ]


# ---------------------------------------------------------------- 저장소를 읽거나 쓰지 못한다


class Faulty(StoreRecorder):
    """fail에 적은 함수가 정한 횟수만큼 실패하고, slow에 적은 함수가 느리다."""

    def __init__(self, store, fail=None, slow=None):
        super().__init__(store)
        self.fail, self.slow = dict(fail or {}), dict(slow or {})

    def _step(self, name):
        time.sleep(self.slow.get(name, 0))
        if self.fail.get(name, 0) > 0:
            self.fail[name] -= 1
            raise OSError(f"{name} failed")

    def record(self, *args):
        self._step("record")
        return super().record(*args)

    def result(self, *args):
        self._step("result")
        return super().result(*args)

    def approval_status(self, *args):
        self._step("approval_status")
        return super().approval_status(*args)

    def recheck(self, *args):
        self._step("recheck")
        return super().recheck(*args)


def test_unreadable_store_is_retried():
    store = Store()
    recorder = Faulty(store, fail={"approval_status": 5})
    assert_executed_once(*ask(approve, store=store, recorder=recorder))
    assert recorder.fail["approval_status"] == 0


def test_store_unreadable_until_the_expiry_never_runs():
    store = Store()
    began = time.monotonic()
    answer, up, _, item, _ = ask(approve, store=store, recorder=Faulty(store, fail={"approval_status": 10**6}), approval_timeout=1)
    assert answer.is_error and text(answer) == UNREADABLE_TEXT and up.writes() == []
    assert 1 <= time.monotonic() - began < 5 and item["status"] == "approved"


@pytest.mark.parametrize("cfg", [{}, ASK])
def test_call_that_cannot_be_recorded_is_not_sent(cfg):
    async def scenario(client):
        try:
            assert (await client.call_tool(CANCEL, {"reservation_id": ECONOMY_RES})).is_error
        except Exception:
            pass

    store = Store()
    _, up, _ = run_proxy(scenario, recorder=Faulty(store, fail={"record": 1}), **cfg)
    assert up.writes() == [] and store.list_activity(10) == []


def test_recheck_that_cannot_be_recorded_is_not_sent():
    store = Store()

    async def scenario(client):
        async def send():
            try:
                assert (await client.call_tool(CANCEL, {"reservation_id": ECONOMY_RES})).is_error
            except Exception:
                pass

        async with anyio.create_task_group() as tg:
            tg.start_soon(send)
            [item] = await pending(store)
            await in_thread(approve, store, None, item["approval_id"])

    _, up, _ = run_proxy(scenario, recorder=Faulty(store, fail={"recheck": 1}), **ASK)
    assert up.writes() == [] and store.list_activity(10)[0]["outcome"] == "waiting"
    assert_consistent(store)


# ---------------------------------------------------------------- 기다리던 쪽이 끊긴다


def give_up(store, when, **kwargs):
    """호출을 보내고, when()이 끝나면 클라이언트가 그만둔다. 몇 초로 정하지 않는다. 바쁜 컴퓨터에서는 프록시가 받기도 전에 끝난다."""
    async def scenario(client):
        async with anyio.create_task_group() as tg:
            tg.start_soon(client.call_tool, CANCEL, {"reservation_id": ECONOMY_RES})
            await when()
            tg.cancel_scope.cancel()
        await anyio.sleep(0.5)  # 그만둔 뒤에도 upstream에 닿지 않는지 본다

    _, up, _ = run_proxy(scenario, **kwargs)
    assert up.writes() == []
    assert_consistent(store)


class Held:
    """작업 스레드에서 부르는 함수를 들어온 자리에 붙들어 둔다. 클라이언트가 떠난 뒤에 놓아 준다."""

    def __init__(self):
        self.entered, self.release = threading.Event(), threading.Event()

    def __call__(self):
        self.entered.set()
        assert self.release.wait(10)

    async def leave_now(self):
        """붙들린 것을 확인하고 돌아간다. 놓는 것은 0.2초 뒤, 곧 클라이언트가 그만둔 뒤다."""
        assert await in_thread(self.entered.wait, 10)
        threading.Timer(0.2, self.release.set).start()


def test_client_timeout_expires_the_item(tmp_path):
    store = Store(tmp_path / "g.sqlite3")
    give_up(store, lambda: pending(store), recorder=StoreRecorder(store), **ASK)
    [item] = store._read("SELECT * FROM approvals")  # 읽기 함수가 만료시킨 것이 아니다 (수명은 50초다)
    assert item["status"] == "expired" and store.list_activity(1)[0]["outcome"] == "expired"
    with pytest.raises(ApprovalStateError):
        approve(store, None, item["id"])
    service = build_airline_service(snapshot_caller(), ServiceConfig(), gates=(NoBasicEconomyCancel(),))
    http = KeyedClient(create_app(service, store, keys=fake_keys()))
    assert http.post(f"/v1/approvals/{item['id']}/approve", json={"by": "kim"}).status_code == 409
    store.close()


def test_client_leaves_while_the_call_is_being_recorded():
    """승인 항목을 쓰는 도중에 끊겨도 쓰기를 마친 뒤 만료시킨다. 허용된 호출은 남지만 보내지 않는다."""
    class HeldRecorder(StoreRecorder):
        def record(self, *args):
            held()
            return super().record(*args)

    for cfg, outcome in ((ASK, "expired"), ({}, None)):
        store, held = Store(), Held()
        give_up(store, held.leave_now, recorder=HeldRecorder(store), **cfg)
        assert [e["outcome"] for e in store.list_activity(10)] == [outcome]


def test_approval_and_disconnect_at_the_same_time():
    """프록시가 승인을 보기 전에 끊겼다. 승인됐지만 실행하지 않은 항목이 남고, 만료 시각 뒤에 처리 결과가 비워진다."""
    store = Store(clock=(clock := Clock()))

    async def approved():
        [item] = await pending(store)
        await in_thread(approve, store, None, item["approval_id"])

    give_up(store, approved, recorder=StoreRecorder(store), approval_poll_interval=40, **ASK)
    assert (store.list_approvals()[0]["status"], store.list_activity(1)[0]["outcome"]) == ("approved", "waiting")
    clock.advance(50)
    assert store.list_activity(1)[0]["outcome"] is None


def test_client_leaves_before_the_call_is_recorded():
    """판정하는 동안 끊긴 호출은 남기지도 보내지도 않는다."""
    store, held = Store(), Held()
    give_up(store, held.leave_now, recorder=StoreRecorder(store), gates=(Scripted("a", held),), **ASK)
    assert store.list_activity(10) == [] and store._read("SELECT * FROM approvals") == []


@pytest.mark.parametrize("seconds", [0, 0.0005, 0.05])
def test_client_timeout_too_short_to_know_how_far_the_call_got(seconds):
    """제한 시간이 아주 짧으면 어디까지 갔는지 모른다. 남은 것이 없거나 만료된 항목 하나뿐이고, 어느 쪽이든 보내지 않는다."""
    store = Store()

    async def scenario(client):
        with pytest.raises(Exception, match="(?i)timed? ?out"):
            await client.call_tool(CANCEL, {"reservation_id": ECONOMY_RES}, read_timeout_seconds=seconds)
        await anyio.sleep(0.5)

    _, up, _ = run_proxy(scenario, recorder=StoreRecorder(store), **ASK)
    items = store._read("SELECT * FROM approvals")
    assert up.writes() == [] and [item["status"] for item in items] in ([], ["expired"])
    assert [e["outcome"] for e in store.list_activity(10)] == ["expired"] * len(items)
    assert_consistent(store)


# ---------------------------------------------------------------- 기다리는 동안 다른 호출


@pytest.mark.parametrize("waiting", [2, 10])
def test_other_calls_are_served_while_calls_wait(waiting):
    """읽는 간격을 길게, 작업 스레드를 적게 둔다. 기다림이 스레드를 붙들면 다른 호출이 그만큼 늦어진다."""
    store, answers, took = Store(), {}, {}
    gate = NoBasicEconomyCancel()

    async def scenario(client):
        anyio.to_thread.current_default_thread_limiter().total_tokens = 2

        async def send(i):
            answers[i] = await client.call_tool(CANCEL, {"reservation_id": ECONOMY_RES, "n": i})

        async with anyio.create_task_group() as tg:
            for i in range(waiting):
                tg.start_soon(send, i)
            items = await pending(store, waiting)
            await anyio.sleep(0.2)
            for name, rid in ((READ, ECONOMY_RES), (PASSENGERS, ECONOMY_RES)):
                began = time.perf_counter()
                assert not (await client.call_tool(name, {"reservation_id": rid})).is_error
                took[name] = time.perf_counter() - began
            assert answers == {} and up.writes() == [PASSENGERS]
            by_call = {i["record"].arguments["n"]: i["approval_id"] for i in items}
            for i in range(waiting):
                await in_thread(lambda i=i: store.decide_approval(by_call[i], approve=i == 0, by="kim"))

    up = FakeAirlineUpstream(load_db())
    run_proxy(scenario, upstream=up, gates=(gate,), recorder=StoreRecorder(store), approval_poll_interval=2, **ASK)
    print(f"기다리는 호출 {waiting}개: " + ", ".join(f"{k} {v * 1000:.0f}ms" for k, v in took.items()))
    assert max(took.values()) < 1
    assert not answers[0].is_error and all(text(answers[i]) == REJECTED_TEXT for i in range(1, waiting))
    assert up.writes() == [PASSENGERS, CANCEL]
    assert_consistent(store)


def test_slow_store_does_not_stop_the_event_loop():
    store = Store()
    gaps = []

    async def scenario(client):
        async def tick():
            while True:
                began = time.perf_counter()
                await anyio.sleep(0.01)
                gaps.append(time.perf_counter() - began)

        async with anyio.create_task_group() as tg:
            tg.start_soon(client.call_tool, CANCEL, {"reservation_id": ECONOMY_RES})
            await pending(store)
            tg.start_soon(tick)
            for _ in range(10):
                began = time.perf_counter()
                await client.call_tool(READ, {"reservation_id": ECONOMY_RES})
                gaps.append(time.perf_counter() - began)
                await anyio.sleep(0.05)
            tg.cancel_scope.cancel()

    run_proxy(scenario, recorder=Faulty(store, slow={"approval_status": 0.3, "record": 0.3}), **ASK)
    assert max(gaps) < 0.25, max(gaps)


# ---------------------------------------------------------------- 실제 프로세스 (stdio)


@pytest.fixture
def process_config(tmp_path):
    """실제 게이트 묶음으로 프록시를 띄우는 설정. (설정 파일, DB 파일, upstream이 받은 호출의 파일, 환경)."""
    log = tmp_path / "upstream.log"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]), "PYTHONUTF8": "1"}
    config, db = tmp_path / "proxy.json", tmp_path / "g.sqlite3"
    config.write_text(json.dumps({
        "run_name": "stdio", "db_path": str(db), "approval_tools": [CANCEL], "approval_poll_interval": 0.1,
        "upstream": {"command": sys.executable, "args": ["-m", "tests.fake_upstream_stdio"], "cwd": str(ROOT),
                     "env": {**env, "FAKE_UPSTREAM_LOG": str(log)}},
    }), encoding="utf-8")
    Store(db).close()
    return config, db, log, env


def wait_for_status(store, status, seconds=20):
    began = time.perf_counter()
    while [r["status"] for r in store._read("SELECT status FROM approvals")] != [status]:
        assert time.perf_counter() - began < seconds, f"{status}가 되지 않는다"
        time.sleep(0.01)
    return time.perf_counter() - began


def test_stdio_client_closes_the_pipe_while_waiting(process_config):
    """취소 알림 없이 표준 입력만 닫힌다 (클라이언트가 끝났다). 항목이 만료되고 프록시가 스스로 끝난다."""
    config, db, log, env = process_config
    store = Store(db)
    process = subprocess.Popen([sys.executable, "-m", "proxy", "--config", str(config)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env, cwd=ROOT)
    timer = threading.Timer(60, process.kill)
    timer.start()
    try:
        def send(**message):
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            process.stdin.flush()

        send(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}})
        assert json.loads(process.stdout.readline())["id"] == 1
        send(method="notifications/initialized")
        send(id=2, method="tools/call", params={"name": CANCEL, "arguments": {"reservation_id": BUSINESS_RES}})
        wait_for_status(store, "pending")
        began = time.perf_counter()
        process.stdin.close()
        expired = wait_for_status(store, "expired")
        code = process.wait(30)
        print(f"stdin 닫힘: 만료까지 {expired:.2f}초, 프로세스 끝까지 {time.perf_counter() - began:.2f}초, 코드 {code}")
        assert code == 0, process.stderr.read()
        assert expired < 2  # MCP 파이썬 SDK의 클라이언트는 표준 입력을 닫고 2초 뒤에 프로세스를 강제로 끝낸다
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill()
        process.wait(30)
        process.stdout.close()
        process.stderr.close()
    assert [e["outcome"] for e in store.list_activity(10)] == ["expired"]
    assert CANCEL not in log.read_text(encoding="utf-8").split()
    assert_consistent(store)
    store.close()


def test_stdio_client_timeout_and_close(process_config):
    """SDK 클라이언트의 제한 시간: 취소 알림이 온다. 프록시는 살아 있고 다음 호출을 처리한다. 그다음 연결째 끊는다."""
    config, db, log, env = process_config
    store = Store(db)
    took = {}

    async def main():
        with anyio.fail_after(60):
            async with Client(StdioServerParameters(command=sys.executable, args=["-m", "proxy", "--config", str(config)], cwd=str(ROOT), env=env)) as client:
                with pytest.raises(Exception, match="(?i)timed? ?out"):
                    await client.call_tool(CANCEL, {"reservation_id": BUSINESS_RES}, read_timeout_seconds=3)
                took["취소 알림"] = await in_thread(wait_for_status, store, "expired")
                assert not (await client.call_tool(READ, {"reservation_id": BUSINESS_RES})).is_error
                async with anyio.create_task_group() as tg:
                    tg.start_soon(client.call_tool, CANCEL, {"reservation_id": BUSINESS_RES})
                    await pending(store)
                    tg.cancel_scope.cancel()

    anyio.run(main)
    print("SDK 클라이언트: " + ", ".join(f"{k} 뒤 만료까지 {v:.2f}초" for k, v in took.items()))
    assert [r["status"] for r in store._read("SELECT status FROM approvals")] == ["expired", "expired"]
    assert CANCEL not in log.read_text(encoding="utf-8").split()
    assert_consistent(store)
    store.close()


# ---------------------------------------------------------------- 시작하지 못할 때


def test_start_failures_are_one_line(tmp_path, capfd):
    config, other = tmp_path / "proxy.json", tmp_path / "other.sqlite3"
    other.write_text("not a database" * 100, encoding="utf-8")
    good = {"run_name": "d", "db_path": str(tmp_path / "g.sqlite3"), "upstream": {"command": sys.executable, "args": ["-c", "raise SystemExit(3)"]}}
    cases = [(None, "proxy.json"), ([], "객체"), ({**good, "feedbak": 1}, "feedbak"), ({**good, "approval_timeout": 0}, "approval_timeout"),
             ({**good, "approval_tools": ["nope"]}, "nope"), ({**good, "db_path": str(other)}, "other.sqlite3"),
             ({**good, "upstream": {"command": "no-such-command-tcg"}}, "no-such-command-tcg"), (good, "upstream")]
    for settings, reason in cases:
        config.unlink(missing_ok=True)
        if settings is not None:
            config.write_text(json.dumps(settings), encoding="utf-8")
        with pytest.raises(SystemExit) as e:
            entry.main(["--config", str(config)])
        assert isinstance(e.value.code, str) and "\n" not in e.value.code and reason in e.value.code, e.value.code
    out, err = capfd.readouterr()
    assert out == "" and "Traceback" not in err


def test_failed_process_prints_one_line_and_exits_nonzero(tmp_path, process_config):
    config, _, _, env = process_config
    settings = {**json.loads(config.read_text(encoding="utf-8")), "upstream": {"command": "no-such-command-tcg"}}
    config.write_text(json.dumps(settings), encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "proxy", "--config", str(config)], capture_output=True, text=True, encoding="utf-8", env=env,
                          cwd=ROOT, stdin=subprocess.DEVNULL, timeout=60)
    [line] = done.stderr.splitlines()
    assert done.returncode == 1 and "no-such-command-tcg" in line and done.stdout == ""
