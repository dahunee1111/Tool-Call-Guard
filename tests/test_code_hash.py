"""측정 코드 해시(measured_code_sha256) 테스트. 두 OS에서 같은 값인지는 CI의 code-hash 작업이 확인한다."""

import re

import pytest

from eval.code_hash import MEASURED_CODE_DIRS, measured_code_files, measured_code_sha256


@pytest.fixture
def repo(tmp_path):
    for d in MEASURED_CODE_DIRS:
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "src/tool_call_guard/core.py").write_bytes(b"A = 1\nB = 2\n")
    (tmp_path / "src/tool_call_guard/airline").mkdir()
    (tmp_path / "src/tool_call_guard/airline/gate.py").write_bytes(b"def f():\n    return 1\n")
    (tmp_path / "src/agents/graph.py").write_bytes(b"G = 'graph'\n")
    return tmp_path


def test_files_are_sorted_posix_paths_under_measured_dirs_only(repo):
    (repo / "src/server").mkdir()
    (repo / "src/server/app.py").write_bytes(b"x = 1\n")
    (repo / "src/proxy").mkdir()
    (repo / "src/proxy/proxy.py").write_bytes(b"x = 1\n")
    (repo / "src/tool_call_guard/notes.md").write_bytes(b"not code\n")
    assert measured_code_files(repo) == [
        "src/agents/graph.py",
        "src/tool_call_guard/airline/gate.py",
        "src/tool_call_guard/core.py",
    ]


def test_crlf_and_lf_checkouts_give_the_same_hash(repo):
    lf = measured_code_sha256(repo)
    for rel in measured_code_files(repo):
        p = repo / rel
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert measured_code_sha256(repo) == lf


@pytest.mark.parametrize("change", [
    lambda r: (r / "src/agents/graph.py").write_bytes(b"G = 'graph2'\n"),  # 에이전트 루프만 바뀌어도
    lambda r: (r / "src/tool_call_guard/core.py").write_bytes(b"A = 1\nB = 2\n# comment\n"),  # 주석만 바뀌어도
    lambda r: (r / "src/tool_call_guard/core.py").rename(r / "src/tool_call_guard/core2.py"),  # 이름만 바뀌어도
    lambda r: (r / "src/agents/new.py").write_bytes(b""),  # 빈 파일이 늘어도
    lambda r: (r / "src/tool_call_guard/airline/gate.py").unlink(),
])
def test_any_change_to_measured_code_changes_the_hash(repo, change):
    before = measured_code_sha256(repo)
    change(repo)
    assert measured_code_sha256(repo) != before


def test_server_proxy_and_non_py_files_do_not_change_the_hash(repo):
    before = measured_code_sha256(repo)
    (repo / "src/server").mkdir()
    (repo / "src/server/app.py").write_bytes(b"x = 1\n")
    (repo / "src/tool_call_guard/README.md").write_bytes(b"doc\n")
    (repo / "src/agents/__pycache__").mkdir()
    (repo / "src/agents/__pycache__/graph.cpython-312.pyc").write_bytes(b"\x00\x01")
    assert measured_code_sha256(repo) == before


def test_missing_measured_dir_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        measured_code_sha256(tmp_path)


def test_real_repo_hash_is_stable_and_covers_gates_and_agent_loop():
    h = measured_code_sha256()
    assert re.fullmatch(r"[0-9a-f]{64}", h) and measured_code_sha256() == h
    files = measured_code_files()
    assert "src/tool_call_guard/airline/gates/cancel.py" in files and "src/agents/graph.py" in files
    assert not any(f.startswith(("src/server/", "src/proxy/")) for f in files)
