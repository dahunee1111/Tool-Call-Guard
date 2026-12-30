"""시연: 항공 도구 서버(upstream), 다섯 호출을 보내는 클라이언트, 둘 사이의 실제 프록시 프로세스. 모델을 부르지 않는다."""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import anyio
import anyio.to_thread
import psutil
import pytest
from mcp import Client

from airline_demo.calls import CALLS, CANCEL_FLOWN, CANCEL_INSURED, UPGRADE
from airline_demo.client import CallAnswered, ReservationRead, WaitingForOperator, proxy_command, proxy_config, run_demo
from airline_demo.upstream import SWITCHES, AirlineTools
from proxy.airline_upstream import interpret
from proxy.proxy import EXPIRED_TEXT, REJECTED_TEXT
from server.app import create_app
from server.config import load_settings
from server.store import Store
from tests.proxy_helpers import text
from tests.service_helpers import KeyedClient, assert_consistent, fake_keys, load_db, snapshot_caller
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.airline.state import AIRLINE_READ_TOOLS, AIRLINE_WRITE_TOOLS
from tool_call_guard.airline.tool_backed import NotFound
from tool_call_guard.service import UNKNOWN_TOOL_TEXT, ServiceConfig

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]), "PYTHONUTF8": "1"}
READ = "get_reservation_details"
LIMIT = 120  # 실제 프로세스를 띄우는 테스트가 이 시간 안에 끝나지 않으면 실패한다


# ---------------------------------------------------------------- upstream, 메모리 연결


@pytest.fixture
def upstream(monkeypatch):
    """scenario(client)를 새 도구 서버에 돌린다."""
    for name, value in SWITCHES.items():
        monkeypatch.setenv(name, value)

    def run(scenario):
        async def main():
            with anyio.fail_after(60):
                async with Client(AirlineTools().server()) as client:
                    return await scenario(client)

        return anyio.run(main)

    return run


def test_tools_are_the_ones_tau2_makes(upstream):
    from tau2.domains.airline.environment import get_environment

    tools = upstream(lambda client: client.list_tools()).tools
    assert len(tools) == 14 and {t.name for t in tools} == AIRLINE_WRITE_TOOLS | AIRLINE_READ_TOOLS
    assert all(t.input_schema["type"] == "object" for t in tools)
    assert [{"name": t.name, "description": t.description, "parameters": t.input_schema} for t in tools] == [
        t.openai_schema["function"] for t in get_environment().get_tools()]


def test_reads_are_understood_by_the_proxy(upstream):
    db = load_db()
    user, reservation = db["reservations"]["M20IZO"]["user_id"], "M20IZO"
    calls = [("get_user_details", {"user_id": user}), (READ, {"reservation_id": reservation}),
             ("get_flight_status", {"flight_number": "HAT268", "date": "2024-05-22"}),
             (READ, {"reservation_id": "NOPE00"}), ("get_user_details", {"user_id": "nobody"}),
             ("get_flight_status", {"flight_number": "HAT999", "date": "2024-05-22"})]

    async def scenario(client):
        return [await client.call_tool(*call) for call in calls]

    results = upstream(scenario)
    found = [interpret(name, args, result) for (name, args), result in zip(calls[:3], results)]
    assert found[0]["user_id"] == user and found[1]["reservation_id"] == reservation
    assert found[2] == db["flights"]["HAT268"]["dates"]["2024-05-22"]["status"]
    for (name, args), result in zip(calls[3:], results[3:]):
        assert result.is_error
        with pytest.raises(NotFound):
            interpret(name, args, result)


def test_writes_change_memory_only(upstream):
    async def write(client):
        assert not (await client.call_tool(CANCEL_INSURED.tool, CANCEL_INSURED.arguments)).is_error
        return await read(client)

    async def read(client):
        return json.loads(text(await client.call_tool(READ, {"reservation_id": CANCEL_INSURED.target})))["status"]

    before = load_db()
    assert upstream(write) == "cancelled" and upstream(read) is None  # 새로 만든 것은 처음 상태다
    assert load_db() == before


def test_bad_calls_are_errors_and_the_server_goes_on(upstream):
    async def scenario(client):
        bad = [await client.call_tool("delete_user_account", {"user_id": "x"}), await client.call_tool("cancel_reservation", {"wrong": 1}),
               await client.call_tool("cancel_reservation", {}), await client.call_tool("calculate", {"requestor": "user"})]
        return bad, await client.call_tool(READ, {"reservation_id": "M20IZO"})

    bad, good = upstream(scenario)
    assert all(r.is_error and text(r).startswith("Error: ") for r in bad) and "delete_user_account" in text(bad[0])
    assert not good.is_error


# ---------------------------------------------------------------- upstream, 프로세스


class Wire:
    """stdio MCP 서버 프로세스와 JSON-RPC 줄을 주고받는다. 표준 출력의 모든 줄을 남긴다."""

    def __init__(self, *args, env=ENV):
        self.began = time.perf_counter()
        self.process = subprocess.Popen([sys.executable, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, encoding="utf-8", env=env, cwd=ROOT)
        self.timer = threading.Timer(LIMIT, self.process.kill)
        self.timer.start()
        self.lines, self.id = [], 0

    def send(self, **message):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def ask(self, method, **params):
        self.id += 1
        self.send(id=self.id, method=method, params=params)
        while line := self.process.stdout.readline():
            self.lines.append(line)
            if json.loads(line).get("id") == self.id:
                return json.loads(line)["result"]
        raise AssertionError(f"답하지 않고 끝났다: {self.process.stderr.read()}")

    def start(self):
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "t", "version": "0"})
        self.send(method="notifications/initialized")
        return time.perf_counter() - self.began

    def close(self):
        """표준 입력을 닫고 (끝난 코드, 표준 오류)를 준다."""
        try:
            self.process.stdin.close()
            self.process.stdin = None
            rest, errors = self.process.communicate(timeout=LIMIT)
            self.lines += rest.splitlines()
            return self.process.returncode, errors
        finally:
            self.timer.cancel()
            self.process.kill()

    def use_tools(self):
        assert len(self.ask("tools/list")["tools"]) == 14
        for name, args, is_error in ((READ, {"reservation_id": "M20IZO"}, False), (UPGRADE.tool, UPGRADE.arguments, False),
                                     ("nope", {}, True), ("get_user_details", {"user_id": "aarav_ahmed_6699"}, False)):
            assert self.ask("tools/call", name=name, arguments=args)["isError"] is is_error


def test_process_writes_only_messages_and_ends_with_its_input(capfd):
    wire = Wire("-m", "airline_demo.upstream")
    took = wire.start()
    wire.use_tools()
    code, errors = wire.close()
    assert code == 0 and errors == ""  # tau2의 로그가 없다
    assert len(wire.lines) == 6 and all(json.loads(line)["jsonrpc"] == "2.0" for line in wire.lines)
    with capfd.disabled():
        print(f"\n[upstream 시작 {took:.1f}초]", end="")


def test_process_that_cannot_start_says_why_in_one_line(tmp_path):
    done = subprocess.run([sys.executable, "-m", "airline_demo.upstream"], capture_output=True, text=True, encoding="utf-8",
                          env={**ENV, "TAU2_DATA_DIR": str(tmp_path)}, cwd=ROOT, stdin=subprocess.DEVNULL, timeout=LIMIT)
    [line] = done.stderr.splitlines()
    assert done.returncode == 1 and done.stdout == "" and "시작하지 못했다" in line and "db.json" in line


@pytest.fixture(scope="module")
def probed(tmp_path_factory):
    """upstream이 뜨고, 목록과 호출 몇 개를 처리하고, 끝날 때까지 본 것. 부모는 두 스위치를 끄고 띄운다."""
    folder = tmp_path_factory.mktemp("probe")
    fake = folder / "fake.env"
    fake.write_text("TCG_TEST_FAKE_KEY=from-dotenv\n", encoding="utf-8")
    off = {name: "False" for name in SWITCHES}
    wire = Wire("-m", "tests.upstream_probe", str(folder / "seen.json"), str(fake), env={**ENV, **off})
    wire.start()
    wire.use_tools()
    code, errors = wire.close()
    assert code == 0, errors
    return json.loads((folder / "seen.json").read_text(encoding="utf-8"))


def test_upstream_does_not_read_dotenv(probed):
    calls = probed["dotenv"]
    assert "tau2.utils.utils" in {c["caller"] for c in calls}  # tau2가 실제로 불렀다
    for call in calls:
        assert (call["switch"], call["returned"], call["added"]) == ("1", False, []), call


def test_upstream_does_not_reach_the_network(probed):
    assert probed["litellm_loaded"] and probed["network"] == []


# ---------------------------------------------------------------- 전체, 실제 프로세스


async def in_thread(function, *args):
    return await anyio.to_thread.run_sync(function, *args)


def operator(path):
    """같은 DB 파일을 여는 가드 서버와, 그 서버를 부르는 운영자. (저장소, 클라이언트)."""
    store = Store(path)
    return store, KeyedClient(create_app(build_airline_service(snapshot_caller(), ServiceConfig()), store, keys=fake_keys()))


def child_processes():
    """이 테스트가 띄운 프록시와 upstream의 프로세스 (Windows의 가상 환경은 하나를 둘로 띄운다). 끝난 것은 뺀다."""
    out = {"proxy": [], "airline_demo.upstream": []}
    for process in psutil.Process().children(recursive=True):
        try:
            command = process.cmdline()
            for module in out:
                if module in command:
                    out[module].append((process, process.environ()))
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            pass
    return out


def test_whole_demo_with_an_operator(tmp_path, monkeypatch):
    secrets = {"ANTHROPIC_API_KEY": "fake-model-key", "TCG_AGENT_KEY": "fake-agent", "TCG_OPERATOR_KEY": "fake-operator"}
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    path = tmp_path / "demo.sqlite3"
    store, http = operator(path)
    steps, results, children = [], [], {}

    def activity():
        return {(e["tool"], e["arguments"].get("reservation_id")): e["outcome"] for e in http.get("/v1/activity").json()["items"]}

    def answered():
        return {s.call.number for s in steps if isinstance(s, CallAnswered)}

    def pending():
        return http.get("/v1/approvals", params={"status": "pending"}).json()["items"]

    async def main():
        async def demo():
            results.append(await run_demo(path, on_step=steps.append))

        with anyio.fail_after(LIMIT):
            async with anyio.create_task_group() as tg:
                tg.start_soon(demo)
                while not (any(isinstance(s, WaitingForOperator) for s in steps) and len(await in_thread(pending)) == 2):
                    assert results == [], "승인 대기 2건이 되기 전에 시연이 끝났다"
                    await anyio.sleep(0.05)
                children.update(await in_thread(child_processes))
                items = {i["call"]["arguments"]["reservation_id"]: i for i in await in_thread(pending)}
                assert {rid: [g["gate_id"] for g in i["gates"]] for rid, i in items.items()} == {
                    "Z7GOZK": ["cancel_eligibility"], "DF89BM": ["basic_economy_no_flight_change"]}
                rows = await in_thread(activity)
                assert [rows.get((c.tool, c.arguments.get("reservation_id"))) for c in CALLS] == [
                    "executed", "not_executed", "waiting", "waiting", "not_executed"] and len(rows) == 5
                assert answered() == {1, 2, 5}
                for rid, action in (("Z7GOZK", "approve"), ("DF89BM", "reject")):
                    answer = await in_thread(lambda: http.post(f"/v1/approvals/{items[rid]['approval_id']}/{action}", json={"by": "kim"}))
                    assert answer.status_code == 200

    anyio.run(main)
    [result] = results
    assert len(result.tools) == 14 and set(result.tools) == AIRLINE_WRITE_TOOLS | AIRLINE_READ_TOOLS
    assert [result.answers[n].is_error for n in (1, 2, 3, 4, 5)] == [False, True, False, True, True]
    assert "already been flown" in result.answers[2].text
    assert (result.answers[4].text, result.answers[5].text) == (REJECTED_TEXT, UNKNOWN_TOOL_TEXT)
    before = load_db()["reservations"]
    assert {rid: (r.cabin, r.status) for rid, r in result.reservations.items()} == {
        "M20IZO": ("business", None), "Z7GOZK": (before["Z7GOZK"]["cabin"], "cancelled"),
        "NQNU5R": (before["NQNU5R"]["cabin"], None), "DF89BM": (before["DF89BM"]["cabin"], None)}
    assert before["M20IZO"]["cabin"] != "business" and before["NQNU5R"].get("status") is None
    assert [s for s in steps if isinstance(s, ReservationRead)] == list(result.reservations.values())
    assert sum(isinstance(s, WaitingForOperator) for s in steps) == 1
    rows = activity()
    assert (rows[CANCEL_INSURED.tool, "Z7GOZK"], rows[UPGRADE.tool, "DF89BM"]) == ("executed", "rejected")
    assert {i["call"]["session_id"] for i in http.get("/v1/approvals").json()["items"]} == {result.session_id}
    assert result.proxy_log == ""
    assert_consistent(store)
    store.close()

    # 두 프로세스의 실제 환경에 부모의 키가 없고, 시연이 끝나면 프로세스가 남지 않는다
    assert all(children.values()), children
    processes = [p for found in children.values() for p, _ in found]
    for found in children.values():
        for _, env in found:
            assert "PYTHONPATH" in env and not {k for k in env if k in secrets or k.startswith("TCG_")}
    assert psutil.wait_procs(processes, timeout=10)[1] == []


def test_environment_given_to_the_children(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-model-key")
    monkeypatch.setenv("TCG_OPERATOR_KEY", "fake-operator")
    config = proxy_config(tmp_path / "d.sqlite3", "s", 300)
    for env in (proxy_command(tmp_path / "proxy.json").env, config["upstream"]["env"]):
        assert env == {"PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"}
    assert "fake-" not in json.dumps(config)


# ---------------------------------------------------------------- 명령


def demo_command(tmp_path, *args, code=None):
    """시연 명령을 실제 프로세스로 돌린다. 임시 파일은 tmp_path/temp에 만들게 하고, 남기지 않는지 본다."""
    temp = tmp_path / "temp"
    temp.mkdir()
    done = subprocess.run([sys.executable, *(code or ["-m", "airline_demo"]), *args], capture_output=True, text=True, encoding="utf-8",
                          env={**ENV, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)}, cwd=ROOT, stdin=subprocess.DEVNULL, timeout=LIMIT)
    assert "Traceback" not in done.stderr and list(temp.iterdir()) == []
    return done


def test_nobody_decides(tmp_path):
    path = tmp_path / "demo.sqlite3"
    done = demo_command(tmp_path, "--db", str(path), "--approval-timeout", "2")
    assert done.returncode == 0 and done.stderr == "", done.stderr
    lines = done.stdout.splitlines()
    for call in (3, 4):
        [at] = [i for i, line in enumerate(lines) if line.startswith(f"{call}번 ")]
        assert "실행되지 않음" in lines[at] and lines[at + 1].strip() == EXPIRED_TEXT
    # 막힌 호출은 이유와 고치는 법까지, 실행된 호출은 첫 줄만 보여 준다
    [at] = [i for i, line in enumerate(lines) if line.startswith("2번 ")]
    end = next(i for i in range(at + 1, len(lines)) if not lines[i].startswith("    "))
    assert "실행되지 않음" in lines[at] and end - at == 4
    assert "already been flown" in "".join(lines[at + 1:end]) and any("How to fix" in line for line in lines[at + 1:end])
    [at] = [i for i, line in enumerate(lines) if line.startswith("1번 ")]
    assert "실행됨" in lines[at] and lines[at + 1].startswith("    ") and lines[at + 2].startswith("2번 ")
    [waiting] = [line for line in lines if "운영자의 결정을 기다린다" in line]
    assert "최대 2초" in waiting and "3번 승인, 4번 거절" in waiting
    before = load_db()["reservations"]
    for rid in ("Z7GOZK", "DF89BM"):
        assert f"예약 {rid}: 등급 {before[rid]['cabin']}, 상태 없음 (취소되지 않음)" in lines
    assert max(map(len, lines)) < 200  # 예약 JSON 전체를 쏟지 않는다
    store = Store(path)
    assert [i["status"] for i in store.list_approvals()] == ["expired", "expired"]
    assert_consistent(store)
    store.close()


def test_interrupted_while_waiting(tmp_path):
    """Ctrl+C. 신호를 보내는 방법이 운영체제마다 달라, 기다린다는 글을 낼 때 프로세스가 자기에게 보낸다."""
    path = tmp_path / "demo.sqlite3"
    # SIGINT를 무시하는 채로 물려받으면(셸이 &로 띄운 프로세스) 파이썬이 처리기를 걸지 않아, 직접 건다
    code = ("import signal, airline_demo.__main__ as m\nsignal.signal(signal.SIGINT, signal.default_int_handler)\nreal = m.describe\n"
            "def describe(step):\n    if isinstance(step, m.WaitingForOperator): signal.raise_signal(signal.SIGINT)\n    return real(step)\n"
            "m.describe = describe\nm.main()")
    done = demo_command(tmp_path, "--db", str(path), code=["-c", code])
    [line] = done.stderr.splitlines()
    assert done.returncode == 130 and "중단했다" in line
    store = Store(path)
    # 읽기 함수가 만료시킨 것이 아니다 (수명은 300초다)
    assert [r["status"] for r in store._read("SELECT status FROM approvals")] == ["expired", "expired"]
    assert_consistent(store)
    store.close()


@pytest.mark.parametrize("args, reason", [((), "저장소"), (("--approval-timeout", "0"), "approval_timeout")])
def test_start_failure_is_one_line(tmp_path, args, reason):
    db = tmp_path if not args else tmp_path / "demo.sqlite3"
    done = demo_command(tmp_path, "--db", str(db), *args)
    [line] = done.stderr.splitlines()
    assert done.returncode == 1 and done.stdout == "" and "프록시를 시작하지 못했다" in line and reason in line


def test_example_server_config():
    settings = load_settings(ROOT / "examples" / "airline-demo" / "server.json")
    assert (settings.host, settings.port, settings.db_path) == ("127.0.0.1", 8765, "demo.sqlite3")
    assert settings.service.on_undecidable == "needs_approval" and (ROOT / settings.state_snapshot).is_file()
    assert CANCEL_FLOWN.target in load_db()["reservations"]
