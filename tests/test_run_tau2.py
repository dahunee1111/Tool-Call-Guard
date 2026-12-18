"""실행 스크립트(eval.run_tau2)의 인자 확인과 실행 설정 테스트. τ²-bench 실행은 dry-run만 한다."""

import json

import pytest

from eval.run_tau2 import RunConfigError, build_registry, main, parse_tau2_args, run_settings, validate
from eval.splits import TestSetLeakError
from tool_call_guard.core import StateFailurePolicy

BASE = [
    "--domain", "airline", "--task-split-name", "train", "--communicate-scorer", "substring",
    "--agent-llm", "fake/model", "--user-llm", "fake/model", "--num-trials", "1", "--save-to", "tcg_test_run",
]


def check(argv):
    validate(argv, parse_tau2_args(argv))


def test_valid_arguments_pass():
    check(BASE + ["--task-ids", "0", "1"])


@pytest.mark.parametrize(
    "argv, match",
    [
        (["--agent", "llm_agent"], "--agent"),
        (["--workers", "2"], "--workers"),
    ],
)
def test_forbidden_options(argv, match):
    with pytest.raises(RunConfigError, match=match):
        check(BASE + argv)


def test_rule_6_and_7_and_save_to_required():
    without = lambda flag, n=2: [a for i, a in enumerate(BASE) if not (BASE.index(flag) <= i < BASE.index(flag) + n)]
    with pytest.raises(RunConfigError, match="substring"):
        check(without("--communicate-scorer"))
    with pytest.raises(RunConfigError, match="train"):
        check(without("--task-split-name"))
    with pytest.raises(RunConfigError, match="save-to"):
        check(without("--save-to"))


def test_test_set_task_is_refused():
    with pytest.raises(TestSetLeakError):
        check(BASE + ["--task-ids", "0", "2"])  # 2는 시험 집합


def test_registry_is_measurement_mode():
    assert build_registry().on_state_unavailable is StateFailurePolicy.RAISE


def test_run_settings_have_everything_needed_to_identify_the_condition():
    argv = BASE + ["--task-ids", "0"]
    reg = build_registry()
    s = run_settings(condition="E", max_replans=3, tau2_argv=argv, args=parse_tau2_args(argv), registry=reg)
    for key in ("condition", "mode", "feedback_level", "agent_llm", "user_llm", "max_replans", "max_steps",
                "gate_set_fingerprint", "our_commit", "our_commit_dirty", "tau2_commit", "state_failure_policy", "tau2_argv"):
        assert key in s
    assert (s["condition"], s["mode"], s["feedback_level"], s["max_replans"], s["max_steps"]) == ("E", "enforce", "with_hint", 3, 200)
    assert s["gate_set_fingerprint"] == reg.fingerprint()
    json.dumps(s)  # 파일로 저장할 수 있다


def test_dry_run_creates_no_files(tmp_path, monkeypatch, capsys):
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    assert main(["--condition", "A", "--", *BASE, "--task-ids", "0", "--dry-run"]) == 0
    assert not (tmp_path / "simulations" / "tcg_test_run").exists()
    out = capsys.readouterr().out
    assert '"agent": "tcg_langgraph"' in out


def test_existing_run_folder_is_refused(tmp_path, monkeypatch):
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    (tmp_path / "simulations" / "tcg_test_run").mkdir(parents=True)
    with pytest.raises(SystemExit):
        main(["--condition", "A", "--", *BASE, "--task-ids", "0"])


@pytest.mark.parametrize("dirty", [True, None])  # None: git 상태를 확인하지 못함
def test_dirty_or_unknown_tree_is_refused(tmp_path, monkeypatch, capsys, dirty):
    import eval.run_tau2 as run_module
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", dirty))
    with pytest.raises(SystemExit):
        main(["--condition", "A", "--", *BASE, "--task-ids", "0"])
    assert "실행 거부" in capsys.readouterr().err
    assert not (tmp_path / "simulations" / "tcg_test_run").exists()


def test_dirty_tree_allowed_for_dry_run(tmp_path, monkeypatch):
    import eval.run_tau2 as run_module
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", True))
    assert main(["--condition", "A", "--", *BASE, "--task-ids", "0", "--dry-run"]) == 0


def test_non_utf8_mode_on_windows_is_refused(tmp_path, monkeypatch, capsys):
    import eval.run_tau2 as run_module
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", False))
    monkeypatch.setattr(run_module, "utf8_ready", lambda: False)
    with pytest.raises(SystemExit):
        main(["--condition", "A", "--", *BASE, "--task-ids", "0"])
    assert "PYTHONUTF8" in capsys.readouterr().err
    assert not (tmp_path / "simulations" / "tcg_test_run").exists()
