"""한 표로 비교해도 되는 실행인지 검사 (eval/compare_runs.py)."""

import pytest

from eval.compare_runs import (
    COMPARABLE_KEYS,
    REFERENCE_KEYS,
    IncomparableRunsError,
    check_comparable,
    check_reference_comparable,
)

BASE = {
    "measured_code_sha256": "c" * 64,
    "gate_set_fingerprint": "f" * 64,
    "tau2_commit": "t" * 40,
    "agent_llm": "claude-haiku-5-5",
    "agent_llm_args": {"temperature": 0.0},
    "user_llm": "claude-haiku-5-5",
    "user_llm_args": {"temperature": 0.0},
    "max_steps": 200,
    "max_replans": 3,
    "max_retries": 0,
    "seed": 300,
    "num_trials": 4,
    "task_ids": ["0", "1", "3"],
}


def runs(**changes_for_c):
    return {"run_A": dict(BASE, condition="A"), "run_D": dict(BASE, condition="D"), "run_E": {**BASE, "condition": "E", **changes_for_c}}


def test_runs_with_the_same_code_gates_tau2_and_models_are_accepted():
    check_comparable(runs())


@pytest.mark.parametrize("key,value", [
    ("measured_code_sha256", "d" * 64),
    ("gate_set_fingerprint", "e" * 64),
    ("tau2_commit", "u" * 40),
    ("agent_llm", "claude-sonnet-5-5"),
    ("agent_llm_args", {"temperature": 0.5}),
    ("user_llm", "claude-sonnet-5-5"),
    ("user_llm_args", {"temperature": 0.0, "max_tokens": 10}),
    ("max_steps", 100),
    ("max_replans", 2),
    ("max_retries", 3),
    ("seed", 301),
    ("num_trials", 3),
    ("task_ids", ["0", "1"]),
])
def test_a_difference_in_any_key_is_refused_naming_the_run_and_the_key(key, value):
    with pytest.raises(IncomparableRunsError) as e:
        check_comparable(runs(**{key: value}))
    msg = str(e.value)
    expected = (sorted(BASE[key]), sorted(value)) if key == "task_ids" else (BASE[key], value)
    assert f"{key}가 다르다: run_A, run_D = {expected[0]!r}; run_E = {expected[1]!r}" in msg
    assert msg.count("\n- ") == 1  # 다른 항목은 하나뿐


def test_all_differences_are_reported_together():
    with pytest.raises(IncomparableRunsError) as e:
        check_comparable(runs(measured_code_sha256="d" * 64, agent_llm="other"))
    assert "measured_code_sha256가 다르다" in str(e.value) and "agent_llm가 다르다" in str(e.value)


@pytest.mark.parametrize("key", COMPARABLE_KEYS)
def test_missing_values_are_refused_even_if_all_runs_lack_them(key):
    rs = {name: {k: v for k, v in r.items() if k != key} for name, r in runs().items()}
    with pytest.raises(IncomparableRunsError, match=f"{key}: 값이 없는 실행: run_A, run_D, run_E"):
        check_comparable(rs)


def test_builtin_agent_reference_run_cannot_join_the_condition_table():
    rs = {**runs(), "builtin": dict(BASE, gate_set_fingerprint=None)}
    with pytest.raises(IncomparableRunsError, match="gate_set_fingerprint: 값이 없는 실행: builtin"):
        check_comparable(rs)


def test_no_runs_is_refused():
    with pytest.raises(IncomparableRunsError):
        check_comparable({})


def test_summary_carries_the_code_hash_from_run_settings():
    from eval.records import load_results, summarize_results
    from tests.run_settings_helpers import builtin_settings
    from tests.test_guard_stats import FIXTURE

    def summary(settings):
        return summarize_results(load_results(FIXTURE), run_name="s", condition="tau2_llm_agent",
                                 source_path=FIXTURE, run_settings=settings).to_dict()

    s = summary(builtin_settings(measured_code_sha256="c" * 64, max_replans=None))
    assert s["measured_code_sha256"] == "c" * 64
    assert s["seed"] == load_results(FIXTURE).info.seed is not None  # 결과 파일의 값
    assert s["max_replans"] is None  # 내장 에이전트
    assert summary(builtin_settings())["measured_code_sha256"] is None  # 이 값이 없던 때의 실행


def test_task_order_is_ignored_but_not_the_set():
    check_comparable(runs(task_ids=["3", "0", "1"]))
    with pytest.raises(IncomparableRunsError, match="task_ids가 다르다"):
        check_comparable(runs(task_ids=["0", "1", "4"]))


# ---------------------------------------------------------------- 참고값(내장 에이전트)과 조건 A: 느슨한 검사

BUILTIN = {**{k: v for k, v in BASE.items() if k in REFERENCE_KEYS}, "condition": "tau2_llm_agent",
           "measured_code_sha256": "x" * 64, "gate_set_fingerprint": None, "max_replans": None}


def ref_runs(**changes_for_builtin):
    return {"cond_A": dict(BASE, condition="A"), "builtin": {**BUILTIN, **changes_for_builtin}}


def test_reference_check_ignores_our_code_hash_gates_and_replans():
    check_reference_comparable(ref_runs())
    with pytest.raises(IncomparableRunsError):
        check_comparable(ref_runs())  # 조건 간 비교로는 받지 않는다


def test_reference_check_keys_are_strict_keys_without_ours():
    assert set(REFERENCE_KEYS) == set(COMPARABLE_KEYS) - {"measured_code_sha256", "gate_set_fingerprint", "max_replans"}


@pytest.mark.parametrize("key,value", [
    ("tau2_commit", "u" * 40), ("agent_llm", "other"), ("agent_llm_args", {"temperature": 1.0}),
    ("user_llm", "other"), ("user_llm_args", {}), ("max_steps", 100), ("max_retries", 3), ("seed", 1), ("num_trials", 1),
    ("task_ids", ["0"]),
])
def test_reference_check_refuses_differences(key, value):
    with pytest.raises(IncomparableRunsError, match=f"{key}가 다르다: cond_A = .*; builtin = {value!r}".replace("[", r"\[").replace("{", r"\{")):
        check_reference_comparable(ref_runs(**{key: value}))


@pytest.mark.parametrize("key", REFERENCE_KEYS)
def test_reference_check_refuses_missing_values(key):
    with pytest.raises(IncomparableRunsError, match=f"{key}: 값이 없는 실행: builtin"):
        check_reference_comparable(ref_runs(**{key: None}))


@pytest.mark.parametrize("condition", ["C", "D", "E"])
def test_reference_check_only_takes_builtin_and_condition_a(condition):
    rs = {**ref_runs(), "cond_x": dict(BASE, condition=condition)}
    with pytest.raises(IncomparableRunsError, match=f"cond_x\\({condition}\\)"):
        check_reference_comparable(rs)
