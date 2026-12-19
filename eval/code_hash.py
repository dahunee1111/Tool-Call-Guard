"""측정에 쓰이는 코드의 해시 (measured_code_sha256).

대상: src/tool_call_guard와 src/agents 아래의 .py 파일 전체 (src/server, src/proxy는 측정에 쓰이지 않아 뺀다).
계산:
1. 저장소 루트 기준 상대 경로를 "/"로 적고 문자열로 정렬한다.
   Path 비교는 Windows에서 대소문자를 무시하므로 쓰지 않는다.
2. 파일마다 경로(UTF-8), 0 바이트, 줄바꿈을 LF로 맞춘 내용, 0 바이트를 차례로 넣는다.
   경로를 넣으므로 파일 이름을 바꾸거나 옮겨도 해시가 바뀐다.
3. 줄바꿈을 맞추는 이유: Windows 체크아웃은 CRLF, Linux는 LF라서 같은 커밋도 바이트가 다르다.
   두 OS에서 같은 값이 나오는지는 CI가 확인한다 (.github/workflows/tests.yml의 code-hash 작업).

게이트 버전은 사람이 읽는 표시다. 같은 코드로 돌린 실행인지는 이 해시가 강제한다 (eval/compare_runs.py).

    python -m eval.code_hash    # 해시만 출력
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from eval.splits import REPO_ROOT

MEASURED_CODE_DIRS = ("src/tool_call_guard", "src/agents")


def measured_code_files(root: Path = REPO_ROOT) -> list[str]:
    """해시에 들어가는 파일의 상대 경로("/" 구분), 정렬된 순서."""
    files = []
    for d in MEASURED_CODE_DIRS:
        base = root / d
        if not base.is_dir():
            raise FileNotFoundError(f"측정 코드 폴더가 없다: {base}")
        files += [p.relative_to(root).as_posix() for p in base.rglob("*.py") if p.is_file()]
    return sorted(files)


def measured_code_sha256(root: Path = REPO_ROOT) -> str:
    h = hashlib.sha256()
    for rel in measured_code_files(root):
        content = (root / rel).read_bytes().replace(b"\r\n", b"\n")
        h.update(rel.encode("utf-8") + b"\0" + content + b"\0")
    return h.hexdigest()


if __name__ == "__main__":
    print(measured_code_sha256())
