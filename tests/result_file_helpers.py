"""테스트가 τ²-bench의 결과 파일(results.json)을 실제 실행과 같은 모양으로 쓴다."""

import json
from pathlib import Path

from tau2.data_model.simulation import Results


def write_results(path: Path, results: Results) -> None:
    """τ²-bench는 json.dump의 기본값으로 써서 ASCII 밖의 글자가 \\uXXXX로 들어간다. model_dump_json()은 그대로 쓴다."""
    path.write_text(json.dumps(json.loads(results.model_dump_json()), indent=2), encoding="utf-8")
    assert path.read_bytes().isascii()
