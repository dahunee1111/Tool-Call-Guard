"""가드 서버의 키 확인, 바인드 규칙, CORS (docs/design-site.md 결정 10). 키는 모두 가짜 값이고 모델을 부르지 않는다."""

import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from eval.splits import REPO_ROOT
from server import __main__ as entry
from server.airline import airline_gate_infos
from server.app import create_app
from server.auth import KEY_VARIABLES, KeyConfigError, Keys
from server.config import RESULTS_DEFAULT, ServerConfigError, check_bind, load_settings
from server.report import build_report
from server.report_files import ReportDataError
from server.site import SiteFiles
from server.store import Store
from tests.service_helpers import AGENT_KEY, DB_PATH, ECONOMY_RES, OPERATOR_KEY, TEST_GATES, bearer, fake_keys, snapshot_caller
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.service import ServiceConfig

WRONG_KEY = "wrong-" + "z" * 40
CHECK = {"context": {"run_name": "demo", "session_id": "s1"},
         "call": {"name": "cancel_reservation", "arguments": {"reservation_id": ECONOMY_RES}, "call_id": "c1"}}
BY = {"by": "tester"}

OPEN, AGENT, OPERATOR, EITHER = frozenset(), frozenset({"agent"}), frozenset({"operator"}), frozenset({"agent", "operator"})
TRIAL = "/v1/report/runs/{run}/trials/{task}/{trial}"
# 엔드포인트마다 허용하는 키 (docs/design-site.md 결정 10 보충의 표). 비어 있으면 키가 필요 없다
ACCESS = {
    ("GET", "/health"): OPEN,
    **{("GET", f"/v1/report/{name}"): OPEN for name in ("meta", "overview", "results", "gates", "limits", "runs")},
    ("GET", TRIAL): OPEN,
    **{(method, path): OPEN for method in ("GET", "HEAD") for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json")},
    ("POST", "/v1/check"): AGENT,
    ("GET", "/v1/approvals/{approval_id}"): EITHER,
    ("GET", "/v1/decisions"): OPERATOR,
    ("GET", "/v1/decisions/{decision_id}"): OPERATOR,
    ("GET", "/v1/approvals"): OPERATOR,
    ("POST", "/v1/approvals/{approval_id}/approve"): OPERATOR,
    ("POST", "/v1/approvals/{approval_id}/reject"): OPERATOR,
    ("GET", "/v1/config"): OPERATOR,
    ("GET", "/v1/activity"): OPERATOR,
}
# 빌드한 웹의 파일. 앱의 경로가 아니라 라우터의 default가 내준다 (server.site)
SITE = {(method, "/{site_file}"): OPEN for method in SiteFiles.methods}
ACCESS |= SITE
KEYED = [k for k, allowed in ACCESS.items() if allowed]
BODIES = {"/v1/check": CHECK, "/v1/approvals/{approval_id}/approve": BY, "/v1/approvals/{approval_id}/reject": BY}
SENT = {  # 보낸 헤더 → 알아본 키의 종류
    "none": ({}, None),
    "basic": ({"Authorization": "Basic " + "x" * 40}, None),
    "bearer only": ({"Authorization": "Bearer"}, None),
    "wrong": (bearer(WRONG_KEY), None),
    "agent": (bearer(AGENT_KEY), "agent"),
    "operator": (bearer(OPERATOR_KEY), "operator"),
}


def new_app(keys=None, store=None, report=None, cors_origins=(), site_dir=None, **cfg):
    cfg.setdefault("approval_tools", ["cancel_reservation"])
    service = build_airline_service(snapshot_caller(), ServiceConfig(**cfg), gates=TEST_GATES, our_commit="abc")
    return create_app(service, store or Store(), report, keys=keys, cors_origins=cors_origins, site_dir=site_dir)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    site = tmp_path_factory.mktemp("site")
    (site / "index.html").write_text("<!doctype html>", encoding="utf-8")
    return new_app(fake_keys(), report=build_report(RESULTS_DEFAULT, airline_gate_infos()), site_dir=site)


def send(client, method, path, headers=None, **values):
    url = path.format(**{"run": "d26_A_test", "task": "37", "trial": "4", "approval_id": "none", "decision_id": 1, "site_file": "index.html", **values})
    return client.request(method, url, headers=headers, json=BODIES.get(path))


def expected(allowed, role, configured=("agent", "operator")):
    """막힐 때의 상태. 막히지 않으면 None."""
    if not allowed:
        return None
    if role not in configured:
        return 401
    return None if role in allowed else 403


# ---------------------------------------------------------------- 엔드포인트마다의 키


@pytest.mark.parametrize(("method", "path"), ACCESS)
def test_every_endpoint_with_every_kind_of_key(app, method, path):
    client = TestClient(app)
    for name, (headers, role) in SENT.items():
        r = send(client, method, path, headers)
        want = expected(ACCESS[method, path], role)
        if want is None:
            assert r.status_code not in (401, 403) and (ACCESS[method, path] or r.status_code == 200), name
        else:
            assert r.status_code == want, name
            assert ("www-authenticate" in r.headers) is (want == 401)
            assert r.json() == {"detail": {401: "a valid API key is required", 403: "this API key is not allowed here"}[want]}
            if want == 401:
                assert r.headers["www-authenticate"] == "Bearer"


def test_the_table_covers_every_route(app):
    """엔드포인트를 더하면서 표에 적지 않으면 실패한다. 메서드가 없는 경로(mount)도 잡는다."""
    routes = {(method, route.path) for route in app.routes for method in (getattr(route, "methods", None) or {"mount"})}
    assert isinstance(app.router.default, SiteFiles)
    assert routes | set(SITE) == set(ACCESS)


def test_openapi_security_matches_the_table(app):
    api = app.openapi()
    assert api["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    seen = set()
    for path, operations in api["paths"].items():
        for method, op in operations.items():
            seen.add(key := (method.upper(), path))
            keyed = bool(ACCESS[key])
            assert op.get("security") == ([{"HTTPBearer": []}] if keyed else None), key
            assert ({"401", "403"} <= op["responses"].keys()) is keyed, key
    assert set(KEYED) <= seen
    assert set(api["components"]["schemas"]["ConfigOut"]["properties"]) >= {"report", "cors_origins", "keys"}


@pytest.mark.parametrize("configured", [("agent",), ("operator",), ()])
def test_missing_keys_keep_endpoints_closed(configured):
    values = {"agent": AGENT_KEY, "operator": OPERATOR_KEY}
    client = TestClient(new_app(Keys(**{role: values[role] for role in configured})))
    for method, path in KEYED:
        for headers, role in SENT.values():
            want = expected(ACCESS[method, path], role, configured)
            status = send(client, method, path, headers).status_code
            assert status == want if want else status not in (401, 403), (method, path, role)
    assert client.get("/health").status_code == 200


def test_app_without_keys_is_closed():
    client = TestClient(new_app())
    assert {send(client, m, p, bearer(AGENT_KEY)).status_code for m, p in KEYED} == {401}


def test_agent_sees_its_approval_but_not_the_list(app):
    client = TestClient(app)
    aid = client.post("/v1/check", json=CHECK, headers=bearer(AGENT_KEY)).json()["approval_id"]
    for key in (AGENT_KEY, OPERATOR_KEY):
        assert client.get(f"/v1/approvals/{aid}", headers=bearer(key)).json()["status"] == "pending"
    assert client.get("/v1/approvals", headers=bearer(AGENT_KEY)).status_code == 403
    assert client.post(f"/v1/approvals/{aid}/approve", json=BY, headers=bearer(AGENT_KEY)).status_code == 403


# ---------------------------------------------------------------- 헤더를 읽는 법, 확인하는 순서


@pytest.mark.parametrize("headers", [
    {"Authorization": f"bearer {AGENT_KEY}"},  # 방식의 이름은 대소문자를 가리지 않는다
    {"Authorization": f"Bearer  {AGENT_KEY}"},
])
def test_accepted_header_forms(app, headers):
    assert TestClient(app).post("/v1/check", json=CHECK, headers=headers).status_code == 200


@pytest.mark.parametrize("headers", [
    {"Authorization": AGENT_KEY},
    {"Authorization": f"Bearer {AGENT_KEY}x"},
    {"Authorization": f"Bearer {AGENT_KEY} {AGENT_KEY}"},
    {"Authorization": f"Bearer {AGENT_KEY[:-1]}"},
    {"Authorization": f"Token {AGENT_KEY}"},
    {"Authorization": "Bearer " + hashlib.sha256(AGENT_KEY.encode()).hexdigest()},
    {"Authorization": "Bearer 한글키".encode()},
    {"Authorization": b"Bearer \xff\xfe"},
    [("Authorization", f"Bearer {AGENT_KEY}"), ("Authorization", f"Bearer {WRONG_KEY}")],
    {"X-Api-Key": AGENT_KEY},
    {"Cookie": f"Authorization=Bearer {AGENT_KEY}"},
])
def test_refused_header_forms(app, headers):
    assert TestClient(app).post("/v1/check", json=CHECK, headers=headers).status_code == 401


def test_key_in_query_or_body_is_not_read(app):
    client = TestClient(app)
    assert client.post("/v1/check", params={"key": AGENT_KEY, "Authorization": f"Bearer {AGENT_KEY}"}, json=CHECK).status_code == 401
    assert client.post("/v1/check", json={**CHECK, "key": AGENT_KEY}).status_code == 401


def test_key_is_checked_before_the_request_is_read(app):
    client = TestClient(app)
    broken = {"content": b"{not json", "headers": {"Content-Type": "application/json"}}
    requests = [("POST", "/v1/check", broken), ("POST", "/v1/check", {"json": {"call": 1}}), ("POST", "/v1/check", {}),
                ("POST", "/v1/approvals/none/approve", broken), ("POST", "/v1/approvals/none/reject", {"json": BY}),
                ("GET", "/v1/decisions/not-a-number", {}), ("GET", "/v1/decisions/999", {}), ("GET", "/v1/approvals/none", {}),
                ("GET", "/v1/decisions?limit=x", {})]
    for method, url, kw in requests:
        for key in ({}, bearer(WRONG_KEY)):
            assert client.request(method, url, **{**kw, "headers": {**kw.get("headers", {}), **key}}).status_code == 401, (url, kw)
        # 종류가 다른 키도 본문보다 먼저 막힌다. 맞는 키이면 요청의 잘못이 그대로 드러난다
        right, other = (AGENT_KEY, OPERATOR_KEY) if url == "/v1/check" else (OPERATOR_KEY, AGENT_KEY)
        if url != "/v1/approvals/none":
            assert client.request(method, url, **{**kw, "headers": {**kw.get("headers", {}), **bearer(other)}}).status_code == 403
        assert client.request(method, url, **{**kw, "headers": {**kw.get("headers", {}), **bearer(right)}}).status_code in (404, 422)


def test_refused_requests_change_nothing():
    store = Store()
    client = TestClient(new_app(fake_keys(), store))
    aid = client.post("/v1/check", json=CHECK, headers=bearer(AGENT_KEY)).json()["approval_id"]

    def everything():
        return (store.list_decisions(), store.list_approvals(None), store.list_guard_errors(), store.list_unknown_tool_calls())

    before = everything()
    assert len(before[0]) == len(before[1]) == 1
    unknown, exploding = ({**CHECK, "call": {"name": n}} for n in ("delete_user_account", "update_reservation_baggages"))
    for headers in ({}, bearer(WRONG_KEY), bearer(OPERATOR_KEY)):
        assert all(client.post("/v1/check", json=b, headers=headers).status_code in (401, 403) for b in (CHECK, unknown, exploding))
    for headers in ({}, bearer(WRONG_KEY), bearer(AGENT_KEY)):
        for action in ("approve", "reject"):
            assert client.post(f"/v1/approvals/{aid}/{action}", json=BY, headers=headers).status_code in (401, 403)
    assert everything() == before


# ---------------------------------------------------------------- 키가 새지 않는다


def secrets_of(*keys):
    return [form for key in keys for form in (key, hashlib.sha256(key.encode()).hexdigest())]


def assert_no_secret(text, *more):
    for secret in secrets_of(AGENT_KEY, OPERATOR_KEY, *more):
        assert secret not in text


def test_keys_do_not_leak(tmp_path, caplog, capfd):
    caplog.set_level("DEBUG")
    store, keys = Store(tmp_path / "g.sqlite3"), fake_keys()
    client = TestClient(new_app(keys, store, cors_origins=("http://localhost:5173",)))
    agent, operator = bearer(AGENT_KEY), bearer(OPERATOR_KEY)
    first, second = (client.post("/v1/check", json=CHECK, headers=agent) for _ in range(2))
    a, b = first.json()["approval_id"], second.json()["approval_id"]
    responses = [
        first, second,
        client.get("/v1/approvals", headers=operator), client.get("/v1/decisions", headers=operator),
        client.post(f"/v1/approvals/{a}/approve", json=BY, headers=operator), client.post(f"/v1/approvals/{b}/reject", json=BY, headers=operator),
        client.get("/v1/config", headers=operator), client.get("/health", headers=operator), client.get("/openapi.json"),
        client.post("/v1/check", json=CHECK, headers=bearer(WRONG_KEY)), client.get("/v1/config", headers=agent),
        client.post("/v1/check", json={"call": 1}, headers=agent),
        client.get("/v1/config", headers={**agent, "Origin": "http://localhost:5173"}),
    ]
    assert {200, 401, 403, 422} == {r.status_code for r in responses}
    store.close()
    for r in responses:
        assert_no_secret(r.text + str(r.headers.raw), WRONG_KEY)
    out = capfd.readouterr()
    # 테스트 클라이언트(httpx)의 로그도 함께 잡힌다. 거기에도 헤더는 없다
    assert_no_secret(caplog.text + out.out + out.err, WRONG_KEY)
    files = list(tmp_path.iterdir())
    assert files
    for path in files:
        data = path.read_bytes()
        assert all(s.encode() not in data for s in secrets_of(AGENT_KEY, OPERATOR_KEY, WRONG_KEY))
        assert all(hashlib.sha256(k.encode()).digest() not in data for k in (AGENT_KEY, OPERATOR_KEY))
    assert repr(keys) == str(keys) == f"{keys}" == "Keys(agent=True, operator=True)"


# ---------------------------------------------------------------- 키의 규칙, 바인드


BAD_KEYS = {"empty": "", "short": "k" * 31, "space": "k" * 20 + " " + "k" * 20, "newline": "k" * 40 + "\n", "korean": "k" * 40 + "키"}


@pytest.mark.parametrize("variable", KEY_VARIABLES.values())
@pytest.mark.parametrize("bad", BAD_KEYS)
def test_bad_keys_are_refused_without_showing_them(variable, bad):
    with pytest.raises(KeyConfigError, match=variable) as e:
        Keys.from_env({variable: BAD_KEYS[bad]})
    assert "kkk" not in str(e.value) and not re.search(r"31|40|41", str(e.value))
    assert e.value.__cause__ is None and e.value.__context__ is None


def test_equal_keys_are_refused_and_good_keys_are_read():
    with pytest.raises(KeyConfigError, match="두 키가 같다") as e:
        Keys.from_env({"TCG_AGENT_KEY": AGENT_KEY, "TCG_OPERATOR_KEY": AGENT_KEY})
    assert_no_secret(str(e.value))
    assert repr(Keys.from_env({"OTHER": "x"})) == "Keys(agent=False, operator=False)"
    assert Keys.from_env({"TCG_AGENT_KEY": "k" * 32}).missing() == ["TCG_OPERATOR_KEY"]


BOTH = {"TCG_AGENT_KEY": AGENT_KEY, "TCG_OPERATOR_KEY": OPERATOR_KEY}


@pytest.fixture
def start(tmp_path, monkeypatch):
    """서버를 시작한다. uvicorn은 가짜다. 돌려주는 것은 uvicorn이 받은 것들이다 (불리지 않았으면 빈 목록)."""
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append((app, kw)))

    def run(environ=(), **settings):
        for name in KEY_VARIABLES.values():
            monkeypatch.delenv(name, raising=False)
        for name, value in dict(environ).items():
            monkeypatch.setenv(name, value)
        path = tmp_path / "server.json"
        path.write_text(json.dumps({"state_snapshot": str(DB_PATH), "db_path": str(tmp_path / "g.sqlite3"), "results_dir": None, **settings}),
                        encoding="utf-8")
        entry.start(["--config", str(path)])
        return calls

    run.calls = calls
    return run


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.0.10", "guard.example.com", ""])
def test_other_addresses_need_both_keys(start, host):
    for environ in ({}, {"TCG_AGENT_KEY": AGENT_KEY}, {"TCG_OPERATOR_KEY": OPERATOR_KEY}):
        with pytest.raises(ServerConfigError, match="두 키가 모두") as e:
            start(environ, host=host)
        named = {v for v in KEY_VARIABLES.values() if v in str(e.value)}
        assert named == set(KEY_VARIABLES.values()) - set(environ)
        assert_no_secret(str(e.value))
    assert start.calls == []
    [(_, kw)] = start(BOTH, host=host)
    assert kw["host"] == host


@pytest.mark.parametrize("host", ["127.0.0.1", "127.9.9.9", "::1", "localhost"])
def test_loopback_needs_no_key(start, host, capsys):
    [(app, kw)] = start(host=host, port=9000)
    assert (kw["host"], kw["port"]) == (host, 9000)
    client = TestClient(app)
    assert client.get("/health").status_code == 200 and client.get("/v1/config").status_code == 401
    [line] = capsys.readouterr().out.splitlines()
    assert f"{host}:9000" in line and "agent=False, operator=False" in line and "보고용 API 없음" in line and "CORS 출처 []" in line


def test_bad_key_stops_the_start(start):
    with pytest.raises(KeyConfigError):
        start({"TCG_AGENT_KEY": "short"})
    assert start.calls == []


def test_start_failures_are_one_line_without_the_key(start, tmp_path, monkeypatch):
    """키 규칙, 바인드, 설정, 저장소 파일. main은 이유 한 줄과 함께 끝나고 uvicorn은 불리지 않는다."""
    config = tmp_path / "server.json"
    other = tmp_path / "other.sqlite3"
    other.write_text("not a database" * 100, encoding="utf-8")
    good = {"state_snapshot": str(DB_PATH), "db_path": str(tmp_path / "g.sqlite3"), "results_dir": None}
    cases = [(good, {"TCG_AGENT_KEY": AGENT_KEY[:20]}, "TCG_AGENT_KEY"), ({**good, "host": "0.0.0.0"}, {"TCG_AGENT_KEY": AGENT_KEY}, "TCG_OPERATOR_KEY"),
             ({**good, "mode": "maybe"}, {}, "maybe"), ({**good, "port": "x"}, {}, "설정"), ({**good, "approval_tools": ["nope"]}, {}, "nope"),
             ({**good, "db_path": str(other)}, {}, "other.sqlite3"), ({**good, "state_snapshot": "missing.json"}, {}, "state_snapshot"),
             ({**good, "results_dir": str(tmp_path / "none")}, {}, "results/"), (None, {}, "server.json")]
    for settings, environ, reason in cases:
        for name in KEY_VARIABLES.values():
            monkeypatch.delenv(name, raising=False)
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        config.unlink(missing_ok=True)
        if settings is not None:
            config.write_text(json.dumps(settings), encoding="utf-8")
        with pytest.raises(SystemExit) as e:
            entry.main(["--config", str(config)])
        line = e.value.code
        assert isinstance(line, str) and "\n" not in line and reason in line, line
        assert AGENT_KEY[:20] not in line
    assert start.calls == []


def test_failed_process_prints_one_line_and_exits_nonzero(tmp_path):
    environ = {**os.environ, "TCG_AGENT_KEY": "k" * 31, "PYTHONPATH": str(REPO_ROOT / "src"), "PYTHONUTF8": "1"}
    done = subprocess.run([sys.executable, "-m", "server", "--config", "none.json"], capture_output=True, text=True, encoding="utf-8",
                          env=environ, cwd=tmp_path)
    [line] = done.stderr.splitlines()
    assert done.returncode == 1 and "TCG_AGENT_KEY" in line and "kkk" not in line and done.stdout == ""


def test_check_bind_reads_only_the_keys_it_is_given():
    check_bind("0.0.0.0", fake_keys())
    with pytest.raises(ServerConfigError):
        check_bind("0.0.0.0", Keys())


def test_real_process_prints_the_settings_but_no_key(tmp_path):
    """uvicorn까지 실제로 띄워 본다: 시작할 때의 한 줄, 접속 로그, 오류 출력에 키가 없다."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config, log = tmp_path / "server.json", tmp_path / "log.txt"
    config.write_text(json.dumps({"state_snapshot": str(DB_PATH), "db_path": str(tmp_path / "g.sqlite3"), "results_dir": None, "port": port,
                                  "cors_origins": ["http://localhost:5173"]}), encoding="utf-8")
    environ = {**os.environ, **BOTH, "PYTHONPATH": str(REPO_ROOT / "src"), "PYTHONUTF8": "1"}
    with log.open("wb") as out:
        process = subprocess.Popen([sys.executable, "-m", "server", "--config", str(config)], stdout=out, stderr=out, env=environ, cwd=tmp_path,
                                   creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                deadline = time.monotonic() + 60
                while True:
                    try:
                        assert client.get("/health").json() == {"status": "ok"}
                        break
                    except httpx.TransportError:
                        assert process.poll() is None and time.monotonic() < deadline, log.read_text(encoding="utf-8")
                        time.sleep(0.1)
                assert client.get("/v1/config", headers=bearer(OPERATOR_KEY)).json()["keys"] == {"agent": True, "operator": True}
                refused = client.get("/v1/config", headers=bearer(AGENT_KEY))
                assert refused.status_code == 403 and "server" not in refused.headers
                assert client.post("/v1/check", content=b"{", headers=bearer(WRONG_KEY)).status_code == 401
                assert client.get("/v1/approvals", headers=bearer(OPERATOR_KEY)).json()["items"] == []
            assert (tmp_path / "g.sqlite3-wal").exists()  # 저장소를 쓰는 동안에는 있다
            # 운영자가 멈추는 방법: SIGTERM, Windows에서는 Ctrl+Break. 저장소를 닫고 끝나 -wal이 남지 않는다
            process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
            process.wait(timeout=30)
            assert sorted(p.name for p in tmp_path.glob("g.sqlite3*")) == ["g.sqlite3"]
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=30)
    text = log.read_text(encoding="utf-8")
    assert f"127.0.0.1:{port}, Keys(agent=True, operator=True), 보고용 API 없음, CORS 출처 ['http://localhost:5173']" in text
    assert "GET /v1/config" in text  # 접속 로그가 실제로 남았다
    assert_no_secret(text, WRONG_KEY)


# ---------------------------------------------------------------- CORS


WEB = "http://localhost:5173"


def cors_headers(response):
    return {k: v for k, v in response.headers.items() if k.startswith("access-control-")}


def preflight(client, origin, method="GET", headers="authorization"):
    return client.options("/v1/config", headers={"Origin": origin, "Access-Control-Request-Method": method, "Access-Control-Request-Headers": headers})


def test_no_cors_headers_by_default(app):
    client = TestClient(app)
    for r in (client.get("/health", headers={"Origin": WEB}), client.get("/v1/config", headers={"Origin": WEB}), preflight(client, WEB)):
        assert cors_headers(r) == {}


def test_cors_for_the_allowed_origin_only():
    client = TestClient(new_app(fake_keys(), cors_origins=(WEB, "https://demo.example.com")))
    ok = preflight(client, WEB, "POST", "authorization,content-type")
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == WEB  # 키 없이 통과한다
    assert set(ok.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST"}
    assert "access-control-allow-credentials" not in ok.headers
    assert preflight(client, WEB, "DELETE").status_code == 400 and preflight(client, WEB, headers="x-other").status_code == 400
    # 401과 403도 브라우저가 읽을 수 있다
    for headers, status in (({}, 401), (bearer(AGENT_KEY), 403), (bearer(OPERATOR_KEY), 200)):
        r = client.get("/v1/config", headers={"Origin": WEB, **headers})
        assert (r.status_code, cors_headers(r)) == (status, {"access-control-allow-origin": WEB})
        for other in ("http://localhost:5174", "https://localhost:5173", "http://evil.example", "null"):
            r = client.get("/v1/config", headers={"Origin": other, **headers})
            assert (r.status_code, cors_headers(r)) == (status, {})
    refused = preflight(client, "http://evil.example")
    assert refused.status_code == 400 and "access-control-allow-origin" not in refused.headers


def settings_with(tmp_path, **settings):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"state_snapshot": "db.json", **settings}), encoding="utf-8")
    return load_settings(path)


def test_cors_origins_are_exact(tmp_path):
    good = [WEB, "https://demo.example.com", "http://127.0.0.1:8000", "http://[::1]:8000"]
    assert settings_with(tmp_path, cors_origins=good).cors_origins == tuple(good)
    assert settings_with(tmp_path).cors_origins == ()
    for bad in ("*", "http://*", "https://*.example.com", "http://localhost:*", WEB + "/", WEB + "/app", WEB + "?a=1", WEB + "#a", WEB + "\n",
                "localhost:5173", "ftp://localhost", "null", "", "http://", "http://user@localhost", "HTTP://LOCALHOST", 1, None):
        with pytest.raises(ServerConfigError, match="cors_origins"):
            settings_with(tmp_path, cors_origins=[bad])
        with pytest.raises(ServerConfigError, match="cors_origins"):  # 설정 파일을 거치지 않아도 같은 검사를 받는다
            new_app(cors_origins=[bad])
    for not_a_list in (WEB, {"a": 1}, None):
        with pytest.raises(ServerConfigError, match="cors_origins"):
            settings_with(tmp_path, cors_origins=not_a_list)


# ---------------------------------------------------------------- results_dir


def test_results_dir(start, tmp_path):
    assert settings_with(tmp_path).results_dir == RESULTS_DEFAULT and settings_with(tmp_path, results_dir=None).results_dir is None
    [(app, _)] = start(BOTH, results_dir=None)
    client = TestClient(app)
    assert {client.get(p).status_code for p in ("/v1/report/meta", "/v1/report/runs/d26_A_test/trials/37/4")} == {404}
    assert client.get("/v1/config", headers=bearer(OPERATOR_KEY)).json()["report"] is False
    start.calls.clear()
    with pytest.raises(ReportDataError):
        start(BOTH, results_dir=str(tmp_path / "missing"))
    assert start.calls == []
    [(app, _)] = start(BOTH, results_dir=str(RESULTS_DEFAULT))
    client = TestClient(app)
    assert client.get("/v1/report/meta").status_code == 200
    assert client.get("/v1/config", headers=bearer(OPERATOR_KEY)).json()["report"] is True
