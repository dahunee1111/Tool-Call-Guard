import json

import pytest

from eval.splits import (
    SplitError,
    TestSetLeakError,
    UnknownTaskError,
    assert_dev_only,
    dev_task_ids,
    load_split,
)


def test_official_split_has_30_train_and_20_test_without_overlap():
    split = load_split()
    assert len(split.train) == 30
    assert len(split.test) == 20
    assert not set(split.train) & set(split.test)


def test_dev_task_ids_defaults_to_all_train_ids():
    split = load_split()
    assert dev_task_ids() == list(split.train)


def test_dev_task_ids_accepts_train_ids_in_given_order():
    split = load_split()
    picked = [split.train[3], split.train[0]]
    assert dev_task_ids(picked) == picked


def test_dev_task_ids_rejects_any_test_id():
    split = load_split()
    with pytest.raises(TestSetLeakError):
        dev_task_ids([split.train[0], split.test[0]])


def test_dev_task_ids_rejects_unknown_id():
    with pytest.raises(UnknownTaskError):
        dev_task_ids(["no_such_task"])


def test_dev_task_ids_rejects_empty_and_duplicate_requests():
    split = load_split()
    with pytest.raises(SplitError):
        dev_task_ids([])
    with pytest.raises(SplitError):
        dev_task_ids([split.train[0], split.train[0]])


def test_assert_dev_only_checks_leak_before_unknown():
    split = load_split()
    with pytest.raises(TestSetLeakError):
        assert_dev_only([split.test[0], "no_such_task"])


def _write_split(tmp_path, train, test):
    path = tmp_path / "split.json"
    path.write_text(json.dumps({"train": train, "test": test}), encoding="utf-8")
    return path


def test_load_split_rejects_overlap(tmp_path):
    train = [str(i) for i in range(30)]
    test = [str(i) for i in range(29, 49)]
    with pytest.raises(SplitError, match="겹친다"):
        load_split(_write_split(tmp_path, train, test))


def test_load_split_rejects_unexpected_counts(tmp_path):
    train = [str(i) for i in range(25)]
    test = [str(i) for i in range(25, 50)]
    with pytest.raises(SplitError, match="개수"):
        load_split(_write_split(tmp_path, train, test))
