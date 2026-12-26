"""시험 집합 최종 측정의 동결 값 (docs/pre-test-freeze.md (가)(나)).

동결 값은 이 파일 한 곳에만 둔다 (τ²-bench 커밋만 eval/tau2_version.py에 있다).
tests/test_frozen.py가 이 값이 docs/pre-test-freeze.md에 글자 그대로 있는지 확인한다.

실행 스크립트(eval.run_tau2 --final-test)는 모델을 부르기 전에, 요약 코드(eval.summarize --final-test)는 저장하기 전에
실행 설정이 이 값과 같은지 본다. 하나라도 다르면 거부한다.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Mapping, Sequence

from eval.splits import REPO_ROOT
from eval.tau2_version import TAU2_COMMIT

FREEZE_TAG = "pre-test-freeze"

# run_settings.json의 항목 이름 -> 동결 값
SETTINGS: dict[str, Any] = {
    "measured_code_sha256": "726bdde5193922b0bdec18028ac3a139c0d2cf510482c0e5182f670915f11c76",
    "gates": [
        "baggage_no_removal@1", "basic_economy_no_flight_change@1", "cancel_eligibility@1", "cancel_no_flown_segment@1",
        "no_cabin_change_after_flown@1", "passenger_limit@1", "payment_method_limits@1",
    ],
    "gate_set_fingerprint": "5e72972113f69bddf8af870139fa70a9433ba7dc1c97fb327cd82a26491e0bec",
    "tau2_commit": TAU2_COMMIT,
    "langgraph_version": "1.3.4",
    "agent": "tcg_langgraph",
    "agent_llm": "claude-haiku-5-5",
    "agent_llm_args": {
        "thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192,
    },
    "user": "user_simulator",
    "user_llm": "claude-sonnet-5-5",
    "user_llm_args": {"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192},
    "num_trials": 5,
    "seed": 300,
    "max_steps": 200,
    "max_retries": 0,
    "max_concurrency": 4,
    "max_replans": 3,
    "communicate_scorer": "substring",
    "state_failure_policy": "raise",
}

# 시험 집합에 돌리는 조건과 그 정의. C와 D는 돌리지 않는다.
CONDITIONS: dict[str, dict[str, Any]] = {
    "A": {"mode": "record", "feedback_level": None, "prompt_addendum_sha256": None},
    "B": {
        "mode": "record", "feedback_level": None,
        "prompt_addendum_sha256": "465fd70c7a66044274afa3cccec50898145ae2380312e257c9c45557292d2d3c",
    },
    "E": {"mode": "enforce", "feedback_level": "with_hint", "prompt_addendum_sha256": None},
}


def problems(settings: Mapping[str, Any], condition: str) -> list[str]:
    """실행 설정에서 동결 값과 다른 항목. 비어 있으면 같다."""
    if condition not in CONDITIONS:
        return [f"조건 {condition}은 시험 집합에 돌리지 않는다 (가능: {', '.join(CONDITIONS)})"]
    expected = {"condition": condition, **SETTINGS, **CONDITIONS[condition]}
    return [
        f"{key}: {settings.get(key, '(없음)')!r} (동결 값: {value!r})"
        for key, value in expected.items()
        if key not in settings or settings[key] != value
    ]


def is_run_name(name: str | None, condition: str) -> bool:
    """d<두 자리 일>_<조건>_test. 다시 돌린 실행만 끝에 _r2나 _r3을 붙인다."""
    return re.fullmatch(rf"d[0-9]{{2}}_{re.escape(condition)}_test(_r[23])?", name or "") is not None


def tau2_argv(save_to: str, task_ids: Sequence[str]) -> list[str]:
    """최종 측정에서 `--` 뒤에 줄 tau2 인자. 개발 실행과 분할, 과제 목록, 실행 이름만 다르다."""
    s = SETTINGS
    return [
        "--domain", "airline", "--task-split-name", "test", "--communicate-scorer", s["communicate_scorer"],
        "--agent-llm", s["agent_llm"], "--agent-llm-args", json.dumps(s["agent_llm_args"]),
        "--user-llm", s["user_llm"], "--user-llm-args", json.dumps(s["user_llm_args"]),
        "--task-ids", *task_ids, "--num-trials", str(s["num_trials"]), "--max-concurrency", str(s["max_concurrency"]),
        "--max-retries", str(s["max_retries"]), "--save-to", save_to,
    ]


def tag_is_ancestor(root: Path = REPO_ROOT) -> bool:
    """동결 태그가 있고, 지금 커밋이 그 태그의 커밋이거나 그 뒤인가."""
    try:
        out = subprocess.run(
            ["git", "merge-base", "--is-ancestor", f"refs/tags/{FREEZE_TAG}", "HEAD"], cwd=root, capture_output=True
        )
    except OSError:
        return False
    return out.returncode == 0
