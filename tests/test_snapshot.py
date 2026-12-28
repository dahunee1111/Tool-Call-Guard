"""스냅숏 명령(server.snapshot), 목록 비교, 누출 검사. 커밋된 결과 파일만 읽고 모델을 부르지 않는다."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eval.splits import REPO_ROOT
from server.airline import airline_gate_infos
from server.app import create_app
from server.leaks import HIDDEN, Machine, find_leaks
from server.report import build_report
from server.snapshot import main
from server.snapshot_files import LIST_NAME, SnapshotError, build_info, collect, differences, listing, read_listing, trial_paths, write_snapshot
from server.store import Store
from tests.service_helpers import TEST_GATES, snapshot_caller
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.service import ServiceConfig

RESULTS = REPO_ROOT / "results"
SCREENS = ("meta", "overview", "results", "gates", "limits", "runs")
COMMIT = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture(scope="module")
def report():
    return build_report(RESULTS, airline_gate_infos())


@pytest.fixture(scope="module")
def files(report):
    return collect(report)


@pytest.fixture(scope="module")
def results_copy(tmp_path_factory):
    copy = tmp_path_factory.mktemp("copy") / "results"
    shutil.copytree(RESULTS, copy)
    return copy


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def command(*args, cwd=REPO_ROOT, **env):
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src"), "PYTHONUTF8": "1", **env}
    return subprocess.run([sys.executable, "-m", "server.snapshot", *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                          env=env, cwd=cwd, stdin=subprocess.DEVNULL, timeout=120)


def failed(capsys, *args):
    """이 프로세스에서 명령을 하고, 실패의 이유를 줄마다 준다."""
    with pytest.raises(SystemExit) as e:
        main([str(a) for a in args])
    assert isinstance(e.value.code, str)  # 글을 주면 파이썬이 표준 오류에 쓰고 코드 1로 끝낸다
    assert capsys.readouterr().out == ""
    return e.value.code.splitlines()


# ------------------------------------------------ 파일


def test_files_are_the_bytes_of_the_whole_app(report, tmp_path):
    """포트 없이 받은 것이 실제 서버의 앱이 주는 것과 같다. 디스크에 쓴 것을 비교한다."""
    out = tmp_path / "new" / "snap"
    main(["--out", str(out), "--commit", COMMIT])
    client = TestClient(create_app(build_airline_service(snapshot_caller(), ServiceConfig(), gates=TEST_GATES), Store(), report))
    paths = [f"/v1/report/{name}" for name in SCREENS]
    paths += [f"/v1/report/runs/{r['run']}/trials/{t['task']}/{t['trial']}" for r in client.get("/v1/report/runs").json()["runs"]
              for t in r["trials"]]
    on_disk = tree(out)
    info = json.loads(on_disk.pop("build-info.json"))
    assert on_disk.keys() == {f"{p[1:]}.json" for p in paths} and len(on_disk) == len(paths) > 300
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200 and on_disk[f"{path[1:]}.json"] == response.content, path
    assert list(info) == ["built_at", "commit"] and info["commit"] == COMMIT
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", info["built_at"])
    assert "v1/report/runs/d26_A_test/trials/37/4.json" in on_disk


def test_the_committed_list_matches(files):
    """다르면: 일부러 바꾼 것인지 보고 `python -m server.snapshot --write-list`로 다시 쓴다."""
    assert differences(files, read_listing(RESULTS / LIST_NAME)) == []
    assert (RESULTS / LIST_NAME).read_bytes() == listing(files)


def test_list_format(files):
    raw = listing(files)
    assert raw.endswith(b"\n") and not raw.endswith(b"\n\n") and b"\r" not in raw
    lines = raw.decode().removesuffix("\n").split("\n")
    assert all(re.fullmatch(r"[0-9a-f]{64}  v1/report/[A-Za-z0-9_/\-]+\.json", line) for line in lines)
    paths = [line[66:] for line in lines]
    assert paths == sorted(files) and [line[:64] for line in lines] == [hashlib.sha256(files[p]).hexdigest() for p in paths]
    assert "results/snapshot.sha256 -text" in (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()


def test_another_process_and_folder_give_the_same_bytes(files, tmp_path):
    out = tmp_path / "snap"
    done = command("--out", "snap", "--results", RESULTS, cwd=tmp_path)
    assert (done.returncode, done.stderr) == (0, "") and len(done.stdout.splitlines()) == 1
    on_disk = tree(out)
    commit = json.loads(on_disk.pop("build-info.json"))["commit"]
    assert on_disk == files and (commit is None or re.fullmatch(r"[0-9a-f]{40}", commit))


def test_a_response_that_is_not_200_fails(report, monkeypatch):
    broken = type(report)(**{**vars(report), "meta": None, "limits": None})  # 응답 모델과 맞지 않아 500이 된다
    with pytest.raises(SnapshotError) as e:
        collect(broken)
    assert str(e.value).splitlines() == [f"/v1/report/{n}: 응답이 200이 아니라 500다" for n in ("meta", "limits")]
    missing = dict(list(report.trials.items())[1:])
    [gone] = report.trials.keys() - missing.keys()
    with pytest.raises(SnapshotError, match="404") as e:
        collect(type(report)(**{**vars(report), "trials": missing}))
    assert str(e.value).splitlines() == ["/v1/report/runs/{}/trials/{}/{}: 응답이 200이 아니라 404다".format(*gone)]


@pytest.mark.parametrize("run", ["..", "a/b", "a\\b", "", "C:"])
def test_names_that_are_not_file_names_are_refused(run):
    with pytest.raises(SnapshotError):
        trial_paths(json.dumps({"runs": [{"run": run, "trials": [{"task": "1", "trial": 0}]}]}).encode())


# ------------------------------------------------ 목록과 비교


def test_check(capsys, results_copy):
    listed = results_copy / LIST_NAME
    original = listed.read_bytes()
    before = tree(results_copy).keys()
    check = ("--check", "--results", results_copy)
    main([str(a) for a in check])
    assert "목록과 같다" in capsys.readouterr().out

    lines = original.decode().splitlines(keepends=True)
    listed.write_bytes("".join(lines[1:]).encode())  # 한 줄을 지운다
    assert failed(capsys, *check)[1:] == [f"남는 파일 (목록에 없다): {lines[0][66:].strip()}"]
    listed.write_bytes(original + f"{'0' * 64}  v1/report/zzz.json\n".encode())  # 한 줄을 더한다
    assert failed(capsys, *check)[1:] == ["빠진 파일 (목록에만 있다): v1/report/zzz.json"]
    listed.write_bytes(original.replace(b"\n", b"\r\n", 1))
    assert "1번째 줄" in failed(capsys, *check)[0]
    listed.unlink()
    assert "목록을 읽지 못했다" in failed(capsys, *check)[0]
    listed.write_bytes(original)

    curated = results_copy / "curated" / "costs.json"  # 숫자 하나를 바꾼다
    text = curated.read_bytes()
    number = re.search(rb'": (\d+\.\d+)', text)
    curated.write_bytes(text[:number.start(1)] + b"1234.5" + text[number.end(1):])
    done = command(*check)
    assert done.returncode == 1 and done.stdout == "" and "Traceback" not in done.stderr
    changed = done.stderr.splitlines()[1:]
    assert changed and all(line.startswith("내용이 다른 파일: v1/report/") for line in changed)
    main(["--write-list", "--results", str(results_copy)])
    main([str(a) for a in check])
    assert tree(results_copy).keys() == before  # 파일을 남기지 않았다
    curated.write_bytes(text)
    listed.write_bytes(original)


# ------------------------------------------------ --out


SMALL = {"v1/report/meta.json": b"{}", "v1/report/runs/a/trials/1/0.json": b"[]"}
INFO = build_info("2026-12-29T00:00:00Z", None)


def test_out_new_empty_and_previous(tmp_path):
    assert INFO == b'{\n  "built_at": "2026-12-29T00:00:00Z",\n  "commit": null\n}\n'
    expected = {**SMALL, "build-info.json": INFO}
    empty = tmp_path / "empty"
    empty.mkdir()
    for out in (tmp_path / "a" / "b", empty):
        write_snapshot(out, SMALL, INFO)
        assert tree(out) == expected
    # 전에 만든 스냅숏: v1/의 옛 파일은 지워진다
    (empty / "v1" / "report" / "old.json").write_bytes(b"old")
    (empty / "v1" / "gone").mkdir()
    write_snapshot(empty, SMALL, INFO)
    assert tree(empty) == expected and not (empty / "v1" / "gone").exists()
    assert {p.name for p in empty.iterdir()} == {"v1", "build-info.json"}


@pytest.mark.parametrize("info, extra", [
    (INFO, {"notes.txt": b"mine"}),
    (b'{"version": "1.2.3"}', {"notes.txt": b"mine"}),
    (b'{"version": "1.2.3"}', {}),
    (b'{"built_at": "x", "commit": null, "branch": "main"}', {}),
    (b'["built_at", "commit"]', {}),
    (b"build 7", {}),
    (b"\xff\xfe", {}),
])
def test_folders_that_only_look_like_a_snapshot_are_refused(tmp_path, info, extra):
    """build-info.json이라는 이름만으로는 이 명령이 만든 것이 아니다."""
    before = {"v1/mine.json": b"mine", "build-info.json": info, **extra}
    for name, body in before.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(body)
    with pytest.raises(SnapshotError, match="아무것도 지우지 않았다"):
        write_snapshot(tmp_path, SMALL, INFO)
    assert tree(tmp_path) == before


def test_out_with_other_files_is_refused(tmp_path, capsys):
    out = tmp_path / "work"
    (out / "v1").mkdir(parents=True)
    (out / "v1" / "mine.json").write_bytes(b"mine")
    [line] = failed(capsys, "--out", out)
    assert "아무것도 지우지 않았다" in line and tree(out) == {"v1/mine.json": b"mine"}
    file = tmp_path / "file"
    file.write_bytes(b"x")
    assert len(failed(capsys, "--out", file)) == 1 and file.read_bytes() == b"x"


def test_failure_leaves_the_folder_as_it_was(tmp_path, capsys, monkeypatch, files):
    old = tmp_path / "old"
    write_snapshot(old, SMALL, INFO)
    monkeypatch.setenv("TCG_TEST_VALUE", "d26_A_test")  # 응답에 있는 값이라 누출 검사에 걸린다
    for out in (old, tmp_path / "new"):
        assert "공개하면 안 되는 것" in failed(capsys, "--out", out)[0]
    assert tree(old) == {**SMALL, "build-info.json": INFO} and not (tmp_path / "new").exists()

    # 쓰는 도중에 실패한다
    real = Path.write_bytes
    def full(self, data):
        if self.name == "0.json":
            raise OSError("디스크가 가득 찼다")
        return real(self, data)
    monkeypatch.setattr(Path, "write_bytes", full)
    for out in (old, tmp_path / "new"):
        with pytest.raises(SnapshotError, match="가득"):
            write_snapshot(out, SMALL, INFO)
    assert tree(old) == {**SMALL, "build-info.json": INFO} and {p.name for p in old.iterdir()} == {"v1", "build-info.json"}
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("prepare, reason", [
    (lambda folder: None, "runs.json"),
    (lambda folder: (folder / "curated" / "runs.json").write_text("{", encoding="utf-8"), "JSONDecodeError"),
    (lambda folder: (folder / "curated" / "runs.json").write_text("{}", encoding="utf-8"), "KeyError"),
])
def test_bad_results_are_one_line(tmp_path, prepare, reason):
    folder = tmp_path / "results"
    (folder / "curated").mkdir(parents=True)
    prepare(folder)
    done = command("--out", tmp_path / "snap", "--results", folder)
    [line] = done.stderr.splitlines()
    assert done.returncode == 1 and done.stdout == "" and reason in line and not (tmp_path / "snap").exists()


def test_wrong_commit_is_refused(tmp_path, capsys):
    [line] = failed(capsys, "--out", tmp_path / "snap", "--commit", "main")
    assert "--commit" in line and not (tmp_path / "snap").exists()


# ------------------------------------------------ 누출 검사 (이름, 키, 값은 모두 가짜다)

USER = "station"  # 대화에 나오는 흔한 낱말과 같은 계정 이름
SECRET = "correct horse battery"
MACHINE = Machine(home=r"D:\people\station", users=frozenset({USER}), environ={
    "MY_API_KEY": SECRET, "my_password": "pass-word-1", "TCG_ANYTHING": "tcg-value-1", "DB_CREDENTIALS": "cred-value-1",
    "GH_TOKEN": "short", "APP_SECRET": "secret-value-1", "PATH": "plain-value-1"})
FAKE_KEYS = {
    "Anthropic 키": "sk-ant-" + "api03-abcdef", "sk- 키": "sk-" + "a1B2" * 6, "Google 키": "AIza" + "Sy01" * 8,
    "JWT": "eyJ" + "hbGci.eyJ" + "zdWIi.c2ln", "GitHub 토큰": "ghp_" + "a1B2" * 9,
}


def leaks(value):
    return find_leaks({"v1/report/x.json": json.dumps({"a": [value]}).encode()}, MACHINE)


def rules(value):
    return {line.removeprefix("v1/report/x.json: /a/0: ") for line in leaks(value)}


@pytest.mark.parametrize("text, rule", [
    (r"see D:\people\station\x", "홈 폴더의 경로"),
    ("see D:/people/station", "홈 폴더의 경로"),
    (r'{"cwd": "D:\\people\\station"}', "홈 폴더의 경로"),  # 글 안의 JSON이라 역슬래시가 겹으로 있다
    ("work/station/x.py", "경로 안의 사용자 이름"),
    (r"work\station", "경로 안의 사용자 이름"),
    ("work/Station", "경로 안의 사용자 이름"),
    (r"C:\dev", "드라이브 경로"),
    ("(c:/dev)", "드라이브 경로"),
    ("폴더는D:/dev", "드라이브 경로"),
    (r"x\Users\y", "Users 폴더"),
    ("/Users/y", "Users 폴더"),
    ("/home/alice/x", "시스템 폴더의 절대 경로"),
    ("wrote /home/alice/x", "시스템 폴더의 절대 경로"),
    *((f"in '/{top}/x'", "시스템 폴더의 절대 경로") for top in ("home", "root", "tmp", "mnt", "var", "etc", "opt", "usr", "private")),
    ("cwd:/tmp/x", "시스템 폴더의 절대 경로"),
    ("AppData", "AppData"),
    ("lib/site-packages/x", "site-packages"),
    (".venv/x", ".venv"),
    ("file:///x", "file://"),
    *((f"key={key}", f"{rule} ({key[:6]}…)") for rule, key in FAKE_KEYS.items()),
    ("github_pat_" + "a1B2" * 6, "GitHub 토큰 (github…)"),
    (f"x{SECRET}x", "환경 변수 MY_API_KEY의 값"),
    ("pass-word-1", "환경 변수 my_password의 값"),
    ("tcg-value-1", "환경 변수 TCG_ANYTHING의 값"),
    ("cred-value-1", "환경 변수 DB_CREDENTIALS의 값"),
    ("secret-value-1", "환경 변수 APP_SECRET의 값"),
])
def test_planted_values_are_caught(text, rule):
    assert rule in rules(text)


@pytest.mark.parametrize("text", [
    "that's:\n- one", "https://example.com/a/b", "http://tmp/", "the station is near", "Station", "gas station/airport", "station/x",
    "a/stations/b", "short", "plain-value-1", "results/final/d26_A_test/results.json", "results/tmp/x", "./var/x", "../etc/x",
    "docs/home/index", "https://example.com/home/a",
    "/people-station", "risk-assessment-of-something-long", "sk-short", "/v1/report/runs", "a:b", "12:/5",
])
def test_ordinary_text_is_not_caught(text):
    assert leaks(text) == []


def test_findings_do_not_show_the_value():
    values = [*FAKE_KEYS.values(), SECRET, "pass-word-1", r"D:\people\station\deep", "work/station/deep"]
    body = json.dumps({"rows": [{"text": f"<{v}>"} for v in values], **{f"key {v}": {"in": f"<{v}>"} for v in values}}).encode()
    lines = find_leaks({"v1/report/x.json": body, "v1/report/runs/tcg-value-1.json": b"{}"}, MACHINE)
    text = "\n".join(lines)
    for value in (*values, "tcg-value-1", "station", "people", "deep"):
        assert value not in text
    assert f"{HIDDEN}: 파일 이름: 환경 변수 TCG_ANYTHING의 값" in lines
    assert "v1/report/x.json: /rows/5/text: 환경 변수 MY_API_KEY의 값" in lines
    assert f"v1/report/x.json: /{HIDDEN} (키): 환경 변수 MY_API_KEY의 값" in lines and f"v1/report/x.json: /{HIDDEN}/in: JWT (eyJhbG…)" in lines


def test_command_does_not_show_the_value(tmp_path):
    done = command("--out", tmp_path / "snap", TCG_TEST_VALUE="cancel_reservation")
    assert done.returncode == 1 and done.stdout == "" and "Traceback" not in done.stderr
    first, *lines = done.stderr.splitlines()
    assert lines and all(re.fullmatch(r"v1/report/\S+\.json: /\S*: 환경 변수 TCG_TEST_VALUE의 값", line) for line in lines)
    assert f"{len(lines)}곳" in first and "cancel_reservation" not in done.stderr and not (tmp_path / "snap").exists()


def test_real_responses_are_clean(files):
    machine = Machine.read()
    assert machine.home == str(Path.home()) and machine.users
    assert find_leaks(files, machine) == []


def test_real_responses_use_a_common_word_as_a_name(files):
    """흔한 낱말이 계정 이름이어도 대화 때문에 막히지 않는다."""
    assert any(re.search(rb"\bflight\b", body) for body in files.values())
    assert find_leaks(files, Machine(home="/people/flight", users=frozenset({"flight"}), environ={})) == []
