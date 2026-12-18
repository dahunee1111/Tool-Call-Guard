"""과제 분할, 실행 기록 요약과 집계, τ²-bench 실행.

`src/`(게이트 라이브러리 tool_call_guard, 에이전트 루프 agents)를 import 경로에 넣는다.
이 프로젝트는 패키지로 설치하지 않으므로(pyproject.toml의 [tool.uv] package = false),
`python -m eval.<모듈>`로 실행할 때 필요하다. pytest는 pyproject의 pythonpath로 같은 경로를 쓴다.
"""

import sys as _sys
from pathlib import Path as _Path

_SRC = str(_Path(__file__).resolve().parent.parent / "src")
if _SRC not in _sys.path:
    _sys.path.insert(0, _SRC)
