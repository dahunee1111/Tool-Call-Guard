"""τ²-bench 항공 도메인의 공식 분할에서 과제 ID를 읽는다.

규칙 (CLAUDE.md 절대 규칙 1, 7):
- 개발 집합 = train 30개, 시험 집합 = test 20개.
- 이 모듈은 `split_tasks.json`(ID 목록)만 연다. 과제 내용이 든 `tasks.json`은 열지 않는다.
- 개발 실행에서는 시험 집합 ID를 "섞이지 않았는지" 확인하는 데만 쓴다 (assert_dev_only, dev_task_ids).
- 시험 집합 ID를 돌려주는 test_task_ids는 동결 태그(pre-test-freeze) 뒤에 추가했다. 최종 측정(--final-test)에서만 쓴다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
SPLIT_PATH = (
    REPO_ROOT / "external" / "tau2-bench" / "data" / "tau2" / "domains" / "airline" / "split_tasks.json"
)
EXPECTED_TRAIN_COUNT = 30
EXPECTED_TEST_COUNT = 20
TRAIN = "train"
TEST = "test"
SPLIT_NAMES = {TRAIN: "개발 집합 (train)", TEST: "시험 집합 (test)"}


class SplitError(Exception):
    """분할 파일이 예상과 다르거나 과제 ID가 잘못됐다."""


class TestSetLeakError(SplitError):
    """개발 실행에 시험 집합 과제 ID가 섞였다. 또는 한 표에 두 집합이 섞였다."""

    __test__ = False  # pytest가 이름 때문에 테스트 클래스로 착각하지 않게 한다.


class UnknownTaskError(SplitError):
    """개발 집합에도 시험 집합에도 없는 과제 ID다."""


@dataclass(frozen=True)
class Split:
    train: tuple[str, ...]
    test: tuple[str, ...]


def load_split(path: Path = SPLIT_PATH) -> Split:
    """분할 파일을 읽고, 겹침과 개수를 확인해 돌려준다."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    for key in ("train", "test"):
        if key not in raw:
            raise SplitError(f"분할 파일에 '{key}' 목록이 없다: {path}")
    train = tuple(str(task_id) for task_id in raw["train"])
    test = tuple(str(task_id) for task_id in raw["test"])

    overlap = set(train) & set(test)
    if overlap:
        raise SplitError(f"train과 test가 겹친다: {sorted(overlap)}")
    if len(set(train)) != len(train) or len(set(test)) != len(test):
        raise SplitError("분할 목록 안에 중복된 ID가 있다")
    if len(train) != EXPECTED_TRAIN_COUNT or len(test) != EXPECTED_TEST_COUNT:
        raise SplitError(
            f"분할 개수가 예상과 다르다: train {len(train)} (예상 {EXPECTED_TRAIN_COUNT}), "
            f"test {len(test)} (예상 {EXPECTED_TEST_COUNT}). τ²-bench 버전이 바뀌었는지 확인한다."
        )
    return Split(train=train, test=test)


def assert_dev_only(task_ids: Iterable[str], split: Split | None = None) -> None:
    """모든 ID가 개발 집합(train)에 있는지 확인한다. 아니면 예외를 던진다."""
    split = split or load_split()
    ids = [str(task_id) for task_id in task_ids]
    leaked = sorted(set(ids) & set(split.test))
    if leaked:
        raise TestSetLeakError(f"시험 집합 과제가 섞였다: {leaked}")
    unknown = sorted(set(ids) - set(split.train))
    if unknown:
        raise UnknownTaskError(f"개발 집합에 없는 과제 ID: {unknown}")


def dev_task_ids(requested: Iterable[str] | None = None, split: Split | None = None) -> list[str]:
    """개발 실행에 쓸 과제 ID를 돌려준다.

    인자가 없으면 train 30개 전체를 분할 파일 순서대로 돌려준다.
    인자가 있으면 검사한 뒤 그 ID들을 순서 그대로 돌려준다.
    """
    split = split or load_split()
    if requested is None:
        return list(split.train)
    ids = [str(task_id) for task_id in requested]
    if not ids:
        raise SplitError("과제 ID 목록이 비어 있다")
    if len(set(ids)) != len(ids):
        raise SplitError(f"과제 ID가 중복됐다: {ids}")
    assert_dev_only(ids, split)
    return ids


def test_task_ids(split: Split | None = None) -> list[str]:
    """최종 측정에 쓸 시험 집합 과제 ID 20개 (분할 파일 순서). 개발 실행에는 쓰지 않는다."""
    return list((split or load_split()).test)


test_task_ids.__test__ = False  # pytest가 이름 때문에 테스트 함수로 착각하지 않게 한다.


def split_of(task_ids: Iterable[str], split: Split | None = None) -> str:
    """과제 ID들이 속한 분할 이름(TRAIN 또는 TEST). 두 집합이 섞였거나 모르는 ID가 있으면 예외를 던진다."""
    split = split or load_split()
    ids = {str(task_id) for task_id in task_ids}
    if not ids:
        raise SplitError("과제 ID 목록이 비어 있다")
    unknown = sorted(ids - set(split.train) - set(split.test))
    if unknown:
        raise UnknownTaskError(f"개발 집합에도 시험 집합에도 없는 과제 ID: {unknown}")
    in_test = sorted(ids & set(split.test))
    if not in_test:
        return TRAIN
    if len(in_test) < len(ids):
        raise TestSetLeakError(f"개발 집합과 시험 집합의 과제가 섞였다. 시험 집합 과제: {in_test}")
    return TEST
