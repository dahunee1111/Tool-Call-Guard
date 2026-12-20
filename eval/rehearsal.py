"""총연습(로컬 모델로 실행부터 결과표까지 통과시키기)용 공통 규칙 (사용자 결정 2026-12-21).

총연습은 배선 확인 실행(--wiring-check)으로 돌린다. 그 요약과 결과표는
- 출력에 "측정 아님 (총연습)"을 찍고,
- results/ 아래(results/dev, results/final 등)에 저장하지 않으며,
- 저장소에 커밋되지 않도록 git이 무시하는 폴더나 저장소 밖에만 쓴다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = REPO_ROOT / "results"
BANNER = "측정 아님 (총연습)"
DEFAULT_DIR = REPO_ROOT / "external" / "tau2-bench" / "data" / "simulations" / "rehearsal"


class RehearsalPathError(Exception):
    """총연습 출력을 쓸 수 없는 경로다."""


def _is_git_ignored(path: Path) -> bool:
    out = subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=REPO_ROOT, capture_output=True)
    if out.returncode not in (0, 1):
        raise RehearsalPathError(f"git check-ignore 실패: {out.stderr.decode(errors='replace').strip()}")
    return out.returncode == 0


def check_rehearsal_path(path: Path) -> Path:
    """총연습 출력 경로를 검사하고 절대 경로를 돌려준다. results/ 아래이거나, 저장소 안의 추적될 수 있는 곳이면 거부한다."""
    resolved = path.resolve()
    if resolved == RESULTS_DIR or RESULTS_DIR in resolved.parents:
        raise RehearsalPathError(f"총연습 출력은 results/ 아래에 쓰지 않는다: {resolved}")
    if (resolved == REPO_ROOT or REPO_ROOT in resolved.parents) and not _is_git_ignored(resolved):
        raise RehearsalPathError(f"총연습 출력은 git이 무시하는 폴더나 저장소 밖에만 쓴다 (커밋하지 않는다): {resolved}")
    return resolved
