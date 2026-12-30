"""Docker 파일들의 규칙 (docs/design-site.md 결정 13). Docker 없이 글만 읽는다. 실제로 띄우는 것은 web/tests/docker에 있다."""

import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from eval.splits import REPO_ROOT
from server.config import load_settings
from tool_call_guard.service import OnUndecidable

DEPLOY = REPO_ROOT / "deploy"
FILES = [DEPLOY / "Dockerfile", DEPLOY / "compose.yaml", DEPLOY / "server.json", REPO_ROOT / ".dockerignore"]
KEYS = {"TCG_AGENT_KEY", "TCG_OPERATOR_KEY"}


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load(text(DEPLOY / "compose.yaml"))


@pytest.fixture(scope="module")
def server(compose):
    assert list(compose["services"]) == ["server"]
    return compose["services"]["server"]


def instructions() -> list[tuple[str, str]]:
    """주석을 빼고, 역슬래시로 이은 줄을 붙여 (명령, 나머지)로 나눈다."""
    lines = [line for line in text(DEPLOY / "Dockerfile").splitlines() if not line.lstrip().startswith("#")]
    joined = "\n".join(lines).replace("\\\n", " ")
    return [(name.upper(), rest.strip()) for name, _, rest in (line.strip().partition(" ") for line in joined.splitlines()) if name]


def test_files_are_lf_and_stay_lf():
    for path in FILES:
        assert b"\r" not in path.read_bytes(), path
    names = [p.relative_to(REPO_ROOT).as_posix() for p in FILES]
    out = subprocess.run(["git", "check-attr", "eol", "--", *names], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout
    assert [line.rsplit(": ", 1)[1] for line in out.splitlines()] == ["lf"] * len(FILES)


# ---------------------------------------------------------------- compose


def test_compose_is_closed_to_other_computers_and_locked_down(server):
    assert server["ports"] and all(re.fullmatch(r"127\.0\.0\.1:\$\{TCG_PORT:-8765\}:8765", p) for p in server["ports"])
    assert server["read_only"] is True and server["cap_drop"] == ["ALL"] and server["security_opt"] == ["no-new-privileges:true"]
    assert "/health" in str(server["healthcheck"]["test"])
    assert [t.split(":")[0] for t in server["tmpfs"]] == ["/data", "/tmp"]
    assert not {"user", "privileged", "volumes", "network_mode", "cap_add", "command", "entrypoint"} & set(server)


def test_compose_passes_the_keys_by_name_only(server):
    assert server["environment"] == dict.fromkeys(KEYS)
    raw = text(DEPLOY / "compose.yaml")
    assert "env_file" not in raw.replace("env_file을", "") and "secrets" not in server
    assert set(re.findall(r"\$\{?([A-Za-z_]+)", raw)) == {"TCG_COMMIT", "TCG_PORT"}


# ---------------------------------------------------------------- .env


def test_dockerignore_is_an_allow_list_that_ends_by_removing_env_files():
    rules = [line for line in text(REPO_ROOT / ".dockerignore").splitlines() if line and not line.startswith("#")]
    assert rules[0] == "*" and rules[-1] == "**/.env*"
    allowed = [r[1:] for r in rules if r.startswith("!")]
    assert allowed and all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", a) for a in allowed)  # 무늬와 점으로 시작하는 이름이 없다
    # 빌드 문맥에서 가져오는 것과 정확히 같다. 남는 허용이 없다
    assert set(allowed) == {source.rstrip("/") for source in context_sources()}


def test_no_env_file_is_tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout
    names = [n for n in out.split("\0") if n.rsplit("/", 1)[-1].startswith(".env")]
    assert names == [".env.example"]


def context_sources() -> list[str]:
    """--from이 없는 COPY와 ADD의 원본."""
    found = []
    for name, rest in instructions():
        if name in ("COPY", "ADD") and "--from=" not in rest:
            assert not rest.startswith(("[", "-")), rest
            found += rest.split()[:-1]
    return found


# ---------------------------------------------------------------- Dockerfile


def test_dockerfile_copies_named_paths_only():
    sources = context_sources()
    assert len(sources) > 5 and all(re.fullmatch(r"[a-z0-9_][A-Za-z0-9_./-]*", s) and ".env" not in s for s in sources)  # ".", "*"가 없다
    assert all((REPO_ROOT / s).exists() for s in sources)
    assert not any(name == "ADD" for name, _ in instructions())


def test_base_images_are_pinned_and_match_the_repository():
    images = [rest.split()[0] for name, rest in instructions() if name == "FROM"]
    assert len(images) == 5 and all(re.fullmatch(r"[a-z0-9./-]+:[A-Za-z0-9.-]+@sha256:[0-9a-f]{64}", i) for i in images), images
    node = text(REPO_ROOT / "web" / ".node-version").strip()
    [uv] = set(re.findall(r'version: "([0-9.]+)"', text(REPO_ROOT / ".github" / "workflows" / "web.yml")))
    assert {i.split("@")[0].rsplit("/", 1)[-1].removesuffix("-bookworm") for i in images} == {f"node:{node}", f"uv:{uv}", "python:3.12-slim"}
    assert len(set(images)) == 3  # 같은 이미지는 같은 digest다


def test_tau2_commit_is_read_from_one_place():
    from eval.tau2_version import TAU2_COMMIT

    raw = text(DEPLOY / "Dockerfile")
    assert TAU2_COMMIT not in raw and "eval/tau2_version.py" in raw
    [pattern] = re.findall(r"sed -n '([^']+)'", raw)
    assert pattern in text(REPO_ROOT / ".github" / "workflows" / "web.yml")  # CI가 읽는 방법과 같다
    assert 'test "$(git rev-parse HEAD)" = "$commit"' in raw


def test_image_runs_as_another_user_and_holds_no_key():
    steps = instructions()
    last = max(i for i, (name, _) in enumerate(steps) if name == "FROM")
    assert [rest for name, rest in steps[last:] if name == "USER"] == ["10001:10001"]
    assert steps[-1] == ("CMD", '["python", "-m", "server", "--config", "deploy/server.json"]')
    variables = " ".join(rest for name, rest in steps if name in ("ARG", "ENV", "LABEL"))
    assert not re.search(r"KEY|TOKEN|SECRET|PASSWORD", variables, re.IGNORECASE)
    assert [rest for name, rest in steps if name == "ARG"] == ['TCG_COMMIT=""']


def test_server_json_is_a_valid_setting():
    settings = load_settings(DEPLOY / "server.json")
    assert (settings.host, settings.port, settings.db_path, settings.cors_origins) == ("0.0.0.0", 8765, "/data/guard.sqlite3", ())
    assert (settings.results_dir, settings.site_dir) == (Path("results"), Path("site"))
    assert settings.service.on_undecidable is OnUndecidable.NEEDS_APPROVAL
    assert "KEY" not in json.dumps(json.loads(text(DEPLOY / "server.json")))
