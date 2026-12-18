"""기록에 남기는 우리 코드의 커밋.

현재 작업 폴더가 아니라 이 패키지가 들어 있는 저장소를 기준으로 git을 부른다. 다른 폴더에서 서버나
프록시를 띄워도 커밋이 틀리지 않게 하기 위해서다. 저장소의 최상위가 아니면(예: 다른 저장소 안에 복사된
경우) 그 바깥 저장소의 커밋을 남기지 않고 None을 돌려준다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def repo_commit(root: Path = REPO_ROOT) -> str | None:
    top = _git(root, "rev-parse", "--show-toplevel")
    if top is None or Path(top).resolve() != Path(root).resolve():
        return None
    return _git(root, "rev-parse", "HEAD")
