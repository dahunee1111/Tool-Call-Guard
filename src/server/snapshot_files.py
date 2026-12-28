"""보고용 응답을 정적 파일로 내보낸다: 응답 모으기, 폴더에 쓰기, sha256 목록과 비교하기.

파일의 내용은 응답의 바이트 그대로다. 풀었다가 다시 쓰지 않는다. 그래야 서버에서 받은 것과 파일에서 읽은 것이 같다.
게이트 정보가 든 Report를 만드는 일은 실행 진입점(server.snapshot)이 한다.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

import anyio
import httpx
from fastapi import FastAPI

from server.report import Report, report_router

PREFIX = "v1/report"
SCREENS = ("meta", "overview", "results", "gates", "limits", "runs")
TOP = "v1"
BUILD_INFO = "build-info.json"
LIST_NAME = "snapshot.sha256"

_SEGMENT = re.compile(r"[A-Za-z0-9_\-]+")  # 주소가 파일 경로가 되므로 점과 구분자가 든 이름은 받지 않는다
_LINE = re.compile(r"([0-9a-f]{64})  ([^\s\\]+)")


class SnapshotError(Exception):
    """스냅숏을 만들지 못했거나 목록과 다르다. 이유는 한 줄씩이다."""

    def __init__(self, *lines: str):
        super().__init__("\n".join(" ".join(line.split()) for line in lines))


# ---------------------------------------------------------------- 모으기


def collect(report: Report) -> dict[str, bytes]:
    """파일 경로 → 응답의 바이트. 경로 순이다. 포트를 열지 않고, 저장소와 판정 서비스 없이 보고용 API만 붙인 앱을 부른다."""
    app = FastAPI()
    app.include_router(report_router(report))
    return dict(sorted(anyio.run(_collect, app).items()))


async def _collect(app: FastAPI) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    failed: list[str] = []

    async def fetch(path: str) -> None:
        response = await client.get(f"/{path}")
        if response.status_code == 200:
            files[f"{path}.json"] = response.content
        else:
            failed.append(f"/{path}: 응답이 200이 아니라 {response.status_code}다")

    # 앱 안의 예외도 500 응답으로 받아 다른 실패와 함께 적는다
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://snapshot", trust_env=False) as client:
        for screen in SCREENS:
            await fetch(f"{PREFIX}/{screen}")
        if not failed:
            for path in trial_paths(files[f"{PREFIX}/runs.json"]):
                await fetch(path)
    if failed:
        raise SnapshotError(*failed)
    return files


def trial_paths(runs: bytes) -> list[str]:
    """runs 응답에 있는 시행 전부의 경로."""
    refs = [(r["run"], t["task"], str(t["trial"])) for r in json.loads(runs)["runs"] for t in r["trials"]]
    if any(not _SEGMENT.fullmatch(part) for ref in refs for part in ref):
        raise SnapshotError("runs 응답에 파일 이름으로 쓸 수 없는 실행, 과제, 시행이 있다")
    return [f"{PREFIX}/runs/{run}/trials/{task}/{trial}" for run, task, trial in refs]


# ---------------------------------------------------------------- 쓰기


def build_info(built_at: str, commit: str | None) -> bytes:
    """만든 시각과 커밋. 스냅숏 파일에 넣지 않고 따로 둔다. 그래야 같은 입력에서 늘 같은 스냅숏이 나온다."""
    return (json.dumps({"built_at": built_at, "commit": commit}, indent=2) + "\n").encode("utf-8")


def _is_snapshot(out: Path) -> bool:
    """이 명령이 전에 만든 것인가. 이름만 보면 남의 build-info.json이 든 폴더를 바꾸게 된다."""
    if {p.name for p in out.iterdir()} != {TOP, BUILD_INFO} or not (out / TOP).is_dir():
        return False
    try:
        info = json.loads((out / BUILD_INFO).read_bytes())
    except ValueError:  # JSON이나 UTF-8이 아니다
        return False
    return isinstance(info, dict) and info.keys() == {"built_at", "commit"}


def write_snapshot(out: Path, files: Mapping[str, bytes], info: bytes) -> None:
    """없거나 비어 있는 폴더, 또는 전에 만든 스냅숏에만 쓴다. 전에 만든 것이면 v1/과 build-info.json만 바꾼다."""
    try:
        existed = out.exists()
        if existed and (not out.is_dir() or (any(out.iterdir()) and not _is_snapshot(out))):
            raise SnapshotError(f"비어 있지 않고 이 명령이 만든 스냅숏도 아니다. 아무것도 지우지 않았다: {out}")
        out.mkdir(parents=True, exist_ok=True)
        # 다 쓴 뒤에 옮긴다. 쓰는 도중에 실패하면(디스크가 가득 참 등) 있던 스냅숏이 그대로 남는다
        staging = Path(tempfile.mkdtemp(prefix=".snapshot-", dir=out))
        try:
            for path, body in {**files, BUILD_INFO: info}.items():
                target = staging / "new" / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
            if (out / TOP).exists():
                (out / TOP).replace(staging / "old")
            (staging / "new" / TOP).replace(out / TOP)
            (staging / "new" / BUILD_INFO).replace(out / BUILD_INFO)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            if not existed and not any(out.iterdir()):
                out.rmdir()
    except OSError as e:
        raise SnapshotError(f"스냅숏을 쓰지 못했다: {e}") from e


# ---------------------------------------------------------------- 목록


def listing(files: Mapping[str, bytes]) -> bytes:
    """sha256sum의 형식. 경로 순이고 줄바꿈은 LF다."""
    return "".join(f"{hashlib.sha256(files[path]).hexdigest()}  {path}\n" for path in sorted(files)).encode("utf-8")


def read_listing(path: Path) -> dict[str, str]:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise SnapshotError(f"목록을 읽지 못했다: {path} ({type(e).__name__})") from e
    out: dict[str, str] = {}
    for number, line in enumerate(text.removesuffix("\n").split("\n"), 1):
        found = _LINE.fullmatch(line)
        if found is None or found[2] in out:
            raise SnapshotError(f"목록의 {number}번째 줄이 '<sha256>  <경로>'가 아니거나 경로가 겹친다: {path}")
        out[found[2]] = found[1]
    return out


def differences(files: Mapping[str, bytes], listed: Mapping[str, str]) -> list[str]:
    """새로 만든 것과 목록의 다른 점. 같으면 비어 있다."""
    out = []
    for path in sorted(files.keys() | listed.keys()):
        if path not in files:
            out.append(f"빠진 파일 (목록에만 있다): {path}")
        elif path not in listed:
            out.append(f"남는 파일 (목록에 없다): {path}")
        elif hashlib.sha256(files[path]).hexdigest() != listed[path]:
            out.append(f"내용이 다른 파일: {path}")
    return out
