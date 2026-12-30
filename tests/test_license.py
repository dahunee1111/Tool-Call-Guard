"""라이선스와 출처 표시: LICENSE, licenses/tau2-bench.txt, THIRD_PARTY_NOTICES.md. 사이트에 내는 파일은 web/tests/dist가 본다."""

import hashlib
import re
import subprocess

import pytest

from eval.splits import REPO_ROOT

LICENSE = REPO_ROOT / "LICENSE"
TAU2 = REPO_ROOT / "licenses" / "tau2-bench.txt"
TAU2_SHA256 = "e67c5aa0074dfcaefd3c3a1aedb94cb539234aecd15d5a972574e3200e6252fe"
NOTICES = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
OURS, THEIRS = "Copyright (c) 2026 전다훈".encode(), b"Copyright (c) 2025 Sierra Research"
POLICY_TITLE = b"# Airline Agent Policy"


def tracked(*paths: str) -> list[str]:
    """PC에만 있는 실행 원본은 보지 않는다."""
    out = subprocess.run(["git", "ls-files", "-z", "--", *paths], cwd=REPO_ROOT, capture_output=True, check=True).stdout
    return [name for name in out.decode("utf-8").split("\0") if name]


def test_license_is_the_standard_mit_text_with_our_name():
    raw = LICENSE.read_bytes()
    assert b"\r" not in raw and raw.startswith(b"MIT License\n")
    assert [line for line in raw.split(b"\n") if line.startswith(b"Copyright")] == [OURS]
    assert raw.count(OURS) == 1
    # 저작권 줄만 다른 같은 표준 글이다
    assert raw.replace(OURS, THEIRS) == TAU2.read_bytes()


def test_tau2_license_is_the_copy_we_took():
    assert hashlib.sha256(TAU2.read_bytes()).hexdigest() == TAU2_SHA256


def test_tau2_license_is_the_one_in_the_pinned_commit():
    source = REPO_ROOT / "external" / "tau2-bench" / "LICENSE"
    if not source.exists():
        pytest.skip("external/tau2-bench가 없다")
    assert source.read_bytes().replace(b"\r\n", b"\n") == TAU2.read_bytes()


def test_every_file_with_the_whole_policy_is_in_the_notices():
    names = [name for name in tracked("results", "tests") if not name.endswith(".py")]
    found = [name for name in names if POLICY_TITLE in (REPO_ROOT / name).read_bytes()]
    assert found  # 찾는 방법이 맞다
    assert [name for name in found if f"`{name}`" not in NOTICES] == []


def test_paths_in_the_notices_exist():
    names = tracked()
    ours = r"(?:results|tests|src|web|deploy|docs)/.*|uv\.lock|licenses/tau2-bench\.txt"  # 사이트에 내는 licenses/의 다른 이름은 뺀다
    paths = {path for path in re.findall(r"`([^`\n]+)`", NOTICES) if re.fullmatch(ours, path)}
    assert {"uv.lock", "docs/", "licenses/tau2-bench.txt"} < paths
    assert [p for p in sorted(paths) if p not in names and not (p.endswith("/") and any(n.startswith(p) for n in names))] == []


def test_readme_links_to_both_files():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "](LICENSE)" in readme and "](THIRD_PARTY_NOTICES.md)" in readme
