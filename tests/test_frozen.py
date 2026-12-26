"""동결 값 (eval/frozen.py)이 docs/pre-test-freeze.md, 지금 코드와 같은가."""

import json
import subprocess

import pytest

from eval import frozen
from eval.code_hash import measured_code_sha256
from eval.run_tau2 import build_registry, parse_tau2_args, prompt_addendum_sha256, run_settings
from eval.splits import REPO_ROOT, test_task_ids

DOC = (REPO_ROOT / "docs" / "pre-test-freeze.md").read_text(encoding="utf-8")
ROWS = {cells[0]: cells[1:] for line in DOC.splitlines() if line.startswith("| ") for cells in [[c.strip() for c in line.strip("| ").split(" | ")]]}

# 설정 항목 -> 문서 표의 행 이름
DOC_ROWS = {
    "measured_code_sha256": "측정 코드 해시 (`src/tool_call_guard`, `src/agents`)",
    "gates": "게이트 7개와 버전",
    "gate_set_fingerprint": "게이트 묶음 지문",
    "tau2_commit": "τ²-bench 커밋",
    "langgraph_version": "langgraph 버전",
    "agent": "에이전트",
    "agent_llm": "에이전트 모델",
    "agent_llm_args": "에이전트 모델 인자",
    "user": "사용자 시뮬레이터",
    "user_llm": "사용자 시뮬레이터 모델",
    "user_llm_args": "사용자 시뮬레이터 모델 인자",
    "num_trials": "반복 수",
    "seed": "시드",
    "max_steps": "`max_steps`",
    "max_retries": "`max_retries` (시행 단위 재시도)",
    "max_concurrency": "동시 실행 수",
    "max_replans": "재계획 한도",
    "communicate_scorer": "채점",
    "state_failure_policy": "`state_failure_policy`",
}


def cell(value) -> str:
    """문서의 표에 적힌 모양."""
    if isinstance(value, list):
        return ", ".join(f"`{v}`" for v in value)
    if isinstance(value, dict):
        return f"`{json.dumps(value)}`"
    return str(value)


def test_every_frozen_value_is_written_in_the_freeze_document():
    assert set(DOC_ROWS) == set(frozen.SETTINGS)
    for key, row in DOC_ROWS.items():
        assert ROWS[row][0].replace("`", "") == cell(frozen.SETTINGS[key]).replace("`", ""), key
    assert ROWS["조건 B 추가 문구의 sha256"][0] == f"`{frozen.CONDITIONS['B']['prompt_addendum_sha256']}`"
    for condition, spec in frozen.CONDITIONS.items():
        mode, feedback, addendum, on_test = ROWS[condition]
        assert f"`{spec['mode']}`" in mode and on_test == "돌린다"
        assert (f"`{spec['feedback_level']}`" in feedback) if spec["feedback_level"] else feedback == "없음"
        assert addendum.startswith("있음") if spec["prompt_addendum_sha256"] else addendum == "없음"
    assert f"`{frozen.FREEZE_TAG}`" in DOC


def test_current_code_matches_the_frozen_values():
    assert measured_code_sha256() == frozen.SETTINGS["measured_code_sha256"]
    assert build_registry().fingerprint() == frozen.SETTINGS["gate_set_fingerprint"]
    assert prompt_addendum_sha256() == frozen.CONDITIONS["B"]["prompt_addendum_sha256"]


def final_settings(condition):
    argv = frozen.tau2_argv(f"d27_{condition}_test", test_task_ids())
    return run_settings(condition=condition, max_replans=3, tau2_argv=argv, args=parse_tau2_args(argv), registry=build_registry())


@pytest.mark.parametrize("condition", ["A", "B", "E"])
def test_the_frozen_command_gives_the_frozen_settings_and_any_change_is_reported(condition):
    settings = final_settings(condition)
    assert frozen.problems(settings, condition) == []
    for key in [*frozen.SETTINGS, *frozen.CONDITIONS[condition], "condition"]:
        assert [p.split(":")[0] for p in frozen.problems({**settings, key: "다른 값"}, condition)] == [key]
        without = {k: v for k, v in settings.items() if k != key}
        assert [p.split(":")[0] for p in frozen.problems(without, condition)] == [key]  # 없는 값도 거부한다


def test_conditions_c_and_d_are_not_final():
    for condition in ("C", "D", "tau2_llm_agent"):
        assert frozen.problems({}, condition)


@pytest.mark.parametrize("name, ok", [
    ("d27_A_test", True), ("d28_A_test_r2", True), ("d27_A_test_r3", True),
    ("d27_A_test_r1", False), ("d27_A_test_r4", False), ("d7_A_test", False), ("d27_E_test", False),
    ("d27_A_test2", False), ("d27_A_test\n", False), ("wiring_d27_A_test", False), ("d27_A_dev", False), ("", False), (None, False),
])
def test_run_names(name, ok):
    assert frozen.is_run_name(name, "A") is ok


def test_tag_must_be_an_ancestor(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "before")
    git("branch", "before")
    assert not frozen.tag_is_ancestor(tmp_path)  # 태그가 없다
    git("commit", "-q", "--allow-empty", "-m", "frozen")
    git("tag", "-a", frozen.FREEZE_TAG, "-m", "x")
    assert frozen.tag_is_ancestor(tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "after")
    assert frozen.tag_is_ancestor(tmp_path)
    git("checkout", "-q", "before")
    assert not frozen.tag_is_ancestor(tmp_path)  # 태그보다 앞의 커밋
