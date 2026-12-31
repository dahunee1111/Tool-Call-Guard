"""가드 서버가 빌드한 웹을 내주는 것 (server.site). 모델을 부르지 않는다."""

import json
import os
import re
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from eval.splits import REPO_ROOT
from server import __main__ as entry
from server.airline import airline_gate_infos
from server.app import create_app
from server.config import RESULTS_DEFAULT, ServerConfigError, load_settings
from server.report import build_report
from server.store import Store
from tests.service_helpers import AGENT_KEY, DB_PATH, OPERATOR_KEY, TEST_GATES, bearer, fake_keys, snapshot_caller
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.service import ServiceConfig

INDEX = "<!doctype html><title>사이트</title>"
OUTSIDE = "OUTSIDE-THE-SITE"
SAFE = {"x-content-type-options": "nosniff", "x-frame-options": "DENY"}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """폴더 밖에도 실제 파일을 둔다."""
    root = tmp_path_factory.mktemp("site")
    folder = root / "site"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX, encoding="utf-8")
    (folder / "assets" / "app-1.js").write_text("export {}", encoding="utf-8")
    (folder / "assets" / "app-1.css").write_text("a{}", encoding="utf-8")
    (folder / "assets" / "font.woff2").write_bytes(b"font")
    (root / "secret.txt").write_text(OUTSIDE, encoding="utf-8")
    (root / "site-2").mkdir()  # 이름의 앞이 같은 옆 폴더
    (root / "site-2" / "secret.txt").write_text(OUTSIDE, encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def report():
    return build_report(RESULTS_DEFAULT, airline_gate_infos())


def client(site_dir=None, report=None):
    service = build_airline_service(snapshot_caller(), ServiceConfig(), gates=TEST_GATES, our_commit="abc")
    return TestClient(create_app(service, Store(), report, keys=fake_keys(), site_dir=site_dir), follow_redirects=False,
                      raise_server_exceptions=False)


def seen(response):
    """승인 목록의 now는 부를 때마다 다르다."""
    return response.status_code, sorted(response.headers.items()), re.sub(rb'"now":"[^"]+"', b"", response.content)


def test_index_and_files_open_without_a_key(site):
    c = client(site)
    for path in ("/", "/index.html"):
        r = c.get(path)
        assert (r.status_code, r.text, r.headers["content-type"]) == (200, INDEX, "text/html; charset=utf-8")
        assert r.headers["cache-control"] == "no-cache" and SAFE.items() <= r.headers.items()
        again = c.get(path, headers={"If-None-Match": r.headers["etag"]})
        assert (again.status_code, again.headers["cache-control"]) == (304, "no-cache") and SAFE.items() <= again.headers.items()
    for name, kind in (("app-1.js", "text/javascript; charset=utf-8"), ("app-1.css", "text/css; charset=utf-8"), ("font.woff2", "font/woff2")):
        r = c.get(f"/assets/{name}")
        assert (r.status_code, r.headers["content-type"]) == (200, kind), name
        assert SAFE.items() <= r.headers.items() and "cache-control" not in r.headers
    head = c.head("/")
    assert (head.status_code, head.content, head.headers["content-length"]) == (200, b"", str(len(INDEX.encode())))


def test_video_and_picture_have_their_types_and_parts_can_be_asked_for(tmp_path):
    body = bytes(range(256)) * 4
    (tmp_path / "index.html").write_text(INDEX, encoding="utf-8")
    c = client(tmp_path)
    for name, kind in (("demo.mp4", "video/mp4"), ("demo.png", "image/png")):
        (tmp_path / name).write_bytes(body)
        whole = c.get(f"/{name}")
        assert (whole.status_code, whole.headers["content-type"], whole.content) == (200, kind, body)
        part = c.get(f"/{name}", headers={"Range": "bytes=100-299"})
        assert (part.status_code, part.headers["content-type"], part.content) == (206, kind, body[100:300])
        assert part.headers["content-range"] == f"bytes 100-299/{len(body)}"
        assert SAFE.items() <= whole.headers.items() and SAFE.items() <= part.headers.items()
        assert c.get(f"/{name}", headers={"Range": f"bytes={len(body)}-"}).status_code == 416


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_only_get_and_head(site, method):
    assert {client(site).request(method, path).status_code for path in ("/", "/index.html", "/none")} == {405}


@pytest.mark.parametrize("path", ["/none", "/assets", "/assets/", "/assets/none.js", "/runs", "/v1/none", "/v1/report/none", "/ops"])
def test_missing_files_are_404_and_never_the_index(site, path):
    r = client(site).get(path)
    assert (r.status_code, r.json()) == (404, {"detail": "Not Found"})


OUT = ["/../secret.txt", "/%2e%2e/secret.txt", "/%2E%2E%2Fsecret.txt", "/..%2fsecret.txt", "/assets/../../secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt",
       "/..%5csecret.txt", "/%2e%2e%5csecret.txt", "/assets%5c..%5c..%5csecret.txt", "/..\\secret.txt", "/../site-2/secret.txt", "/%2e%2e/site-2/secret.txt",
       "/....//secret.txt", "/%252e%252e/secret.txt", "/index.html%00", "/%00", "/index.html::$DATA", "/nul", "/con", "/%3f", "/%2a", "/" + "a" * 5000]


def raw_get(app, path):
    """클라이언트가 주소를 다듬지 않게, 서버가 받는 모양(퍼센트를 푼 path) 그대로 앱에 넘긴다."""
    import anyio
    from urllib.parse import unquote

    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": unquote(path),
             "raw_path": path.encode(), "root_path": "", "query_string": b"", "headers": [], "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
    anyio.run(app, scope, receive, send)
    return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:])


@pytest.mark.parametrize("path", OUT)
def test_nothing_outside_the_folder(site, path):
    status, body = raw_get(client(site).app, path)
    assert OUTSIDE.encode() not in body and (status, body) == (404, b'{"detail":"Not Found"}')


def test_absolute_paths_stay_outside(site):
    outside = site.parent / "secret.txt"
    app = client(site).app
    for path in (f"/{outside}", f"//{outside}", f"/{outside.as_posix()}", f"/{outside.as_posix().replace(':', '%3A')}", f"//localhost/{outside.as_posix()}"):
        status, body = raw_get(app, path)
        assert status == 404 and OUTSIDE.encode() not in body, path
    assert raw_get(app, "/assets/app-1.js")[0] == 200  # 넘기는 방법이 맞다


def test_symbolic_links_out_of_the_folder(site):
    link, folder_link = site / "link.txt", site / "linked"
    try:
        link.symlink_to(site.parent / "secret.txt")
        folder_link.symlink_to(site.parent / "site-2", target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        # Windows에서 심볼릭 링크는 권한이 필요하다. 권한이 없어도 되는 폴더 연결(junction)로 본다
        subprocess.run(["cmd", "/c", "mklink", "/J", str(folder_link), str(site.parent / "site-2")], check=True, capture_output=True)
    paths = ["/linked/secret.txt"] + (["/link.txt"] if link.is_symlink() else [])
    assert (folder_link / "secret.txt").read_text(encoding="utf-8") == OUTSIDE  # 연결은 실제로 이어진다
    for path in paths:
        r = client(site).get(path)
        assert r.status_code == 404 and OUTSIDE not in r.text


def test_the_api_answers_exactly_as_without_a_site(site, report):
    """있는 경로는 메서드가 틀린 요청과 끝에 /를 붙인 요청까지 그대로다."""
    without, with_site = client(None, report), client(site, report)
    requests = [("GET", "/health"), ("HEAD", "/health"), ("POST", "/health"), ("GET", "/health/"), ("GET", "/openapi.json"), ("GET", "/docs"),
                ("GET", "/v1/report/meta"), ("POST", "/v1/report/meta"), ("GET", "/v1/report/overview"), ("GET", "/v1/report/runs/d26_A_test/trials/37/4"),
                ("GET", "/v1/report/runs/none/trials/1/1"), ("GET", "/v1/approvals"), ("DELETE", "/v1/approvals"), ("GET", "/v1/check"),
                ("POST", "/v1/check"), ("GET", "/v1/config"), ("GET", "/v1/activity?limit=0")]
    for headers in ({}, bearer(AGENT_KEY), bearer(OPERATOR_KEY)):
        for method, path in requests:
            assert seen(with_site.request(method, path, headers=headers)) == seen(without.request(method, path, headers=headers)), (method, path)
    assert without.get("/").status_code == 404 and with_site.get("/").status_code == 200
    assert with_site.app.openapi() == without.app.openapi()


def test_websocket_requests_are_closed_not_an_error(site):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client(site).websocket_connect("/"):
            pass


# ---------------------------------------------------------------- 설정과 시작


@pytest.fixture
def start(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append(app))
    for name in ("TCG_AGENT_KEY", "TCG_OPERATOR_KEY", "TCG_COMMIT"):
        monkeypatch.delenv(name, raising=False)

    def run(**settings):
        path = tmp_path / "server.json"
        path.write_text(json.dumps({"state_snapshot": str(DB_PATH), "db_path": str(tmp_path / "g.sqlite3"), "results_dir": None, **settings}),
                        encoding="utf-8")
        entry.start(["--config", str(path)])
        return calls[-1]

    return run


def test_site_dir_is_optional_and_said_at_the_start(start, site, capsys):
    app = start()
    assert TestClient(app).get("/").status_code == 404 and "사이트" not in capsys.readouterr().out
    app = start(site_dir=str(site))
    assert TestClient(app).get("/").text == INDEX
    [line] = capsys.readouterr().out.splitlines()
    assert line.endswith(f", 사이트 {site}")


def test_site_dir_without_an_index_stops_the_start(tmp_path, site):
    config = tmp_path / "server.json"
    environ = {k: v for k, v in os.environ.items() if not k.startswith("TCG_")} | {"PYTHONPATH": str(REPO_ROOT / "src"), "PYTHONUTF8": "1"}
    for bad in (str(tmp_path / "none"), str(site / "assets"), str(site / "index.html")):
        config.write_text(json.dumps({"state_snapshot": str(DB_PATH), "db_path": str(tmp_path / "g.sqlite3"), "results_dir": None, "site_dir": bad}),
                          encoding="utf-8")
        done = subprocess.run([sys.executable, "-m", "server", "--config", str(config)], capture_output=True, text=True, encoding="utf-8",
                              env=environ, cwd=tmp_path)
        [line] = done.stderr.splitlines()
        assert done.returncode == 1 and "site_dir에 index.html이 없다" in line and done.stdout == ""
        assert not (tmp_path / "g.sqlite3").exists()
    config.write_text(json.dumps({"state_snapshot": str(DB_PATH), "site_dir": 3}), encoding="utf-8")
    with pytest.raises(ServerConfigError):
        load_settings(config)


def test_commit_comes_from_the_environment(start, monkeypatch):
    monkeypatch.setattr("tool_call_guard.provenance.repo_commit", lambda *a, **kw: None)  # 이미지에는 .git이 없다
    monkeypatch.setenv("TCG_AGENT_KEY", AGENT_KEY)
    monkeypatch.setenv("TCG_OPERATOR_KEY", OPERATOR_KEY)
    for value, commit in ((None, None), ("", None), ("0123456789abcdef" * 2 + "01234567", "0123456789abcdef" * 2 + "01234567")):
        if value is not None:
            monkeypatch.setenv("TCG_COMMIT", value)
        assert TestClient(start()).get("/v1/config", headers=bearer(OPERATOR_KEY)).json()["our_commit"] == commit
    for bad in ("abc", "A" * 40, "g" * 40, "a" * 41, "a" * 40 + "\n"):
        monkeypatch.setenv("TCG_COMMIT", bad)
        with pytest.raises(ServerConfigError, match="TCG_COMMIT"):
            start()
