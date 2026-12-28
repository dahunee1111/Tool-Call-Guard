"""결과 파일 읽기. 값을 꺼낼 때마다 어느 파일의 어느 자리인지 함께 만든다.

출처의 경로는 늘 "results/..."로 시작하는 저장소 기준 경로다. 실제 폴더는 설정(results_dir)이고 응답에 나가지 않는다.
여는 파일의 이름은 코드와 커밋된 목록(results/curated/runs.json)에서만 온다. 요청 값으로 만들지 않는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from server.report_models import Fact, Interval, Num, Scope, Source

ROOT_NAME = "results/"


class ReportDataError(Exception):
    """결과 파일이 없거나, 서로 맞지 않는다. 서버를 시작하지 않는다."""


def at_pointer(data: Any, pointer: str) -> Any:
    """RFC 6901 포인터가 가리키는 값."""
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


def index_of(items: list[dict[str, Any]], **wanted: Any) -> int:
    """조건에 맞는 항목이 정확히 하나일 때 그 번호. 표의 순서에 기대지 않기 위해 쓴다."""
    found = [i for i, item in enumerate(items) if all(item[k] == v for k, v in wanted.items())]
    if len(found) != 1:
        raise ReportDataError(f"{wanted}인 항목이 {len(found)}개다")
    return found[0]


class ResultFiles:
    def __init__(self, results_dir: Path):
        self._dir = Path(results_dir)
        self._cache: dict[str, Any] = {}

    def read_bytes(self, file: str) -> bytes:
        if not file.startswith(ROOT_NAME):
            raise ReportDataError(f"결과 폴더 밖의 파일이다: {file}")
        try:
            return (self._dir / file.removeprefix(ROOT_NAME)).read_bytes()
        except OSError as e:
            raise ReportDataError(f"결과 파일을 읽지 못했다: {file} ({type(e).__name__})") from e

    def json(self, file: str) -> Any:
        if file not in self._cache:
            self._cache[file] = json.loads(self.read_bytes(file))
        return self._cache[file]

    def num(self, file: str, pointer: str, unit: str = "count") -> Num:
        return Num(value=at_pointer(self.json(file), pointer), unit=unit, source=Source(file=file, pointer=pointer))

    def fact(self, file: str, pointer: str) -> Fact:
        return Fact(value=at_pointer(self.json(file), pointer), source=Source(file=file, pointer=pointer))

    def interval(self, file: str, pointer: str, confidence: str, unit: str) -> Interval:
        return Interval(low=self.num(file, f"{pointer}/ci_low", unit), high=self.num(file, f"{pointer}/ci_high", unit),
                        confidence=self.num(file, confidence, "ratio"))

    def scope(self, file: str, scope_id: str) -> Scope:
        scopes = self.json(file)["scopes"]
        i = index_of(scopes, id=scope_id)
        return Scope(id=scope_id, name=scopes[i]["name"], n_runs=self.num(file, f"/scopes/{i}/n_runs"))
