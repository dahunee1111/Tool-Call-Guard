"""실행 스크립트(eval.run_tau2)의 인자 확인과 실행 설정 테스트. τ²-bench 실행은 dry-run만 한다."""

import json

import pytest

from eval.run_tau2 import RunConfigError, build_registry, main, parse_tau2_args, run_settings, validate
from eval.splits import TestSetLeakError
from tool_call_guard.core import StateFailurePolicy

RETRY_ARGS = json.dumps({"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192})

BASE = [
    "--domain", "airline", "--task-split-name", "train", "--communicate-scorer", "substring",
    "--agent-llm", "fake/model", "--user-llm", "fake/model", "--num-trials", "1", "--save-to", "tcg_test_run",
    "--agent-llm-args", RETRY_ARGS, "--user-llm-args", RETRY_ARGS, "--max-retries", "0",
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


def _replace(argv, flag, value):
    out = list(argv)
    out[out.index(flag) + 1] = value
    return out


@pytest.mark.parametrize("value", ["3", "1"])
def test_trial_retries_must_be_off(value):
    """시행 재시도는 빈 응답 같은 모델 출력 실패를 지운다 (docs/design.md 8절 3번)."""
    with pytest.raises(RunConfigError, match="--max-retries 0"):
        check(_replace(BASE, "--max-retries", value))


def test_trial_retries_default_is_refused():
    i = BASE.index("--max-retries")
    with pytest.raises(RunConfigError, match="--max-retries 0"):
        check(BASE[:i] + BASE[i + 2 :])  # τ²-bench 기본값 3


@pytest.mark.parametrize("flag", ["--agent-llm-args", "--user-llm-args"])
@pytest.mark.parametrize("args", [
    {},
    {"num_retries": 3, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192},
    {"num_retries": 16, "max_tokens": 8192},
    {"num_retries": 16, "retry_strategy": "constant_retry", "max_tokens": 8192},
])
def test_call_retry_args_are_required_for_both_models(flag, args):
    with pytest.raises(RunConfigError, match=flag):
        check(_replace(BASE, flag, json.dumps(args)))


@pytest.mark.parametrize("flag", ["--agent-llm-args", "--user-llm-args"])
@pytest.mark.parametrize("cap", [{}, {"max_tokens": 4096}, {"max_tokens": 128000}, {"max_tokens": None}])
def test_output_cap_is_required_for_both_models(flag, cap):
    """상한이 없으면 LiteLLM이 128,000을 넣는다 (docs/design.md 8절 "출력 상한")."""
    args = {"num_retries": 16, "retry_strategy": "exponential_backoff_retry", **cap}
    with pytest.raises(RunConfigError, match=f"{flag}.*max_tokens"):
        check(_replace(BASE, flag, json.dumps(args)))


@pytest.mark.parametrize("flag", ["--agent-llm-args", "--user-llm-args"])
@pytest.mark.parametrize("alias", ["max_completion_tokens", "num_predict"])
def test_output_cap_cannot_be_overridden_by_another_name(flag, alias):
    with pytest.raises(RunConfigError, match=alias):
        check(_replace(BASE, flag, json.dumps({**json.loads(RETRY_ARGS), alias: 100})))


def test_call_retry_args_can_sit_next_to_other_model_args():
    other = json.dumps({"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192})
    check(_replace(_replace(BASE, "--agent-llm-args", other), "--user-llm-args", other))


def test_missing_user_llm_args_is_refused():
    i = BASE.index("--user-llm-args")
    with pytest.raises(RunConfigError, match="--user-llm-args"):
        check(BASE[:i] + BASE[i + 2 :])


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
    from eval.code_hash import measured_code_sha256

    assert s["measured_code_sha256"] == measured_code_sha256()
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


# ---------------------------------------------------------------- 커밋하지 않은 변경: 추적되지 않는 새 코드 파일


@pytest.fixture
def git_repo(tmp_path):
    import subprocess

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    for d in ("src", "eval", "docs"):
        (tmp_path / d).mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "init")
    return tmp_path


def test_clean_repo_is_not_dirty(git_repo):
    from eval.run_tau2 import our_commit

    commit, dirty = our_commit(git_repo)
    assert commit and dirty is False


@pytest.mark.parametrize("path", ["src/new_gate.py", "eval/sub/new_tool.py"])
def test_untracked_py_under_src_or_eval_is_dirty(git_repo, path):
    from eval.run_tau2 import our_commit

    (git_repo / path).parent.mkdir(parents=True, exist_ok=True)
    (git_repo / path).write_text("y = 2\n", encoding="utf-8")
    assert our_commit(git_repo)[1] is True


@pytest.mark.parametrize("path", ["docs/notes.py", "src/notes.txt", "scratch.py"])
def test_other_untracked_files_are_not_dirty(git_repo, path):
    from eval.run_tau2 import our_commit

    (git_repo / path).write_text("z\n", encoding="utf-8")
    assert our_commit(git_repo)[1] is False


def test_modified_tracked_file_is_dirty(git_repo):
    from eval.run_tau2 import our_commit

    (git_repo / "src" / "a.py").write_text("x = 3\n", encoding="utf-8")
    assert our_commit(git_repo)[1] is True


# ---------------------------------------------------------------- 배선 확인 게이트


def test_wiring_gate_requires_wiring_run_name():
    argv = BASE + ["--task-ids", "0"]
    with pytest.raises(RunConfigError, match="wiring_"):
        validate(argv, parse_tau2_args(argv), wiring_gate="block_writes")
    ok = [a if a != "tcg_test_run" else "wiring_test_run" for a in argv]
    validate(ok, parse_tau2_args(ok), wiring_gate="block_writes")


def test_wiring_gate_is_marked_in_run_settings():
    argv = [a if a != "tcg_test_run" else "wiring_test_run" for a in BASE + ["--task-ids", "0"]]
    reg = build_registry("block_writes")
    s = run_settings(condition="E", max_replans=3, tau2_argv=argv, args=parse_tau2_args(argv), registry=reg, wiring_gate="block_writes")
    assert s["wiring_check"] is True
    assert s["wiring_gates"] == ["wiring_block_writes@1"]
    assert "wiring_block_writes@1" in s["gates"]
    assert s["gate_set_fingerprint"] == reg.fingerprint() != build_registry().fingerprint()

    plain = run_settings(condition="E", max_replans=3, tau2_argv=BASE, args=parse_tau2_args(BASE), registry=build_registry())
    assert plain["wiring_check"] is False and plain["wiring_gates"] == []


def test_real_run_creates_empty_decision_log_up_front(tmp_path, monkeypatch):
    """쓰기 호출이 없는 실행도 판정 기록 파일(빈 파일)이 있어야 요약할 수 있다."""
    import eval.run_tau2 as run_module
    import tau2.cli
    import tau2.utils.utils as tau2_utils

    from tool_call_guard.log import DecisionLog

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", False))
    monkeypatch.setattr(run_module, "utf8_ready", lambda: True)
    monkeypatch.setattr(tau2.cli, "main", lambda: None)  # τ²-bench 실행은 하지 않는다
    monkeypatch.setattr("sys.argv", ["x"])
    main(["--condition", "A", "--", *BASE, "--task-ids", "0"])
    log = tmp_path / "simulations" / "tcg_test_run" / "tool_call_guard" / "decisions.jsonl"
    assert log.exists() and DecisionLog(log).read() == []


# ---------------------------------------------------------------- τ²-bench 고정 커밋, --wiring-check


def test_unpinned_tau2_is_refused(tmp_path, monkeypatch, capsys):
    import eval.run_tau2 as run_module
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", False))
    monkeypatch.setattr(run_module, "tau2_commit", lambda: "f" * 40)
    with pytest.raises(SystemExit):
        main(["--condition", "A", "--", *BASE, "--task-ids", "0"])
    assert "고정 커밋" in capsys.readouterr().err
    assert not (tmp_path / "simulations" / "tcg_test_run").exists()


def test_installed_tau2_is_the_pinned_commit():
    from eval.run_tau2 import tau2_commit
    from eval.tau2_version import TAU2_COMMIT

    assert tau2_commit() == TAU2_COMMIT


def test_wiring_check_without_gate_requires_wiring_run_name_and_is_marked():
    argv = BASE + ["--task-ids", "0"]
    with pytest.raises(RunConfigError, match="wiring_"):
        validate(argv, parse_tau2_args(argv), wiring_check=True)
    ok = [a if a != "tcg_test_run" else "wiring_test_run" for a in argv]
    validate(ok, parse_tau2_args(ok), wiring_check=True)
    reg = build_registry()
    s = run_settings(condition="A", max_replans=3, tau2_argv=ok, args=parse_tau2_args(ok), registry=reg, wiring_check=True)
    assert s["wiring_check"] is True and s["wiring_gates"] == []
    assert s["gate_set_fingerprint"] == build_registry().fingerprint()  # 게이트는 측정용 그대로


def test_wiring_check_flag_reaches_run_settings_file(tmp_path, monkeypatch):
    import eval.run_tau2 as run_module
    import tau2.cli
    import tau2.utils.utils as tau2_utils

    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", False))
    monkeypatch.setattr(run_module, "utf8_ready", lambda: True)
    monkeypatch.setattr(tau2.cli, "main", lambda: None)
    monkeypatch.setattr("sys.argv", ["x"])
    argv = [a if a != "tcg_test_run" else "wiring_test_run" for a in BASE]
    main(["--condition", "A", "--wiring-check", "--", *argv, "--task-ids", "0"])
    s = json.loads((tmp_path / "simulations" / "wiring_test_run" / "tool_call_guard" / "run_settings.json").read_text(encoding="utf-8"))
    assert s["wiring_check"] is True


# ---------------------------------------------------------------- --builtin-agent, τ²-bench 원본 변경


def _fake_tau2(monkeypatch, tmp_path):
    """τ²-bench를 실제로 돌리지 않고 main이 넘기는 sys.argv를 잡는다."""
    import sys

    import eval.run_tau2 as run_module
    import tau2.cli
    import tau2.utils.utils as tau2_utils

    seen = {}
    monkeypatch.setattr(tau2_utils, "DATA_DIR", tmp_path)
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", False))
    monkeypatch.setattr(run_module, "utf8_ready", lambda: True)
    monkeypatch.setattr(tau2.cli, "main", lambda: seen.setdefault("argv", list(sys.argv)))
    monkeypatch.setattr("sys.argv", ["x"])
    return seen


def test_builtin_agent_runs_llm_agent_with_settings_and_no_gates(tmp_path, monkeypatch):
    seen = _fake_tau2(monkeypatch, tmp_path)
    assert main(["--builtin-agent", "--", *BASE, "--task-ids", "0"]) == 0
    assert seen["argv"][:4] == ["tau2", "run", "--agent", "llm_agent"]
    guard_dir = tmp_path / "simulations" / "tcg_test_run" / "tool_call_guard"
    s = json.loads((guard_dir / "run_settings.json").read_text(encoding="utf-8"))
    assert (s["agent"], s["condition"], s["mode"], s["max_replans"], s["gates"], s["gate_set_fingerprint"]) == (
        "llm_agent", "tau2_llm_agent", None, None, [], None
    )
    assert s["tau2_commit"] and s["tau2_dirty"] is False
    assert not (guard_dir / "decisions.jsonl").exists()  # 판정 기록이 없다


def test_builtin_agent_gets_the_same_argument_checks(tmp_path, monkeypatch):
    _fake_tau2(monkeypatch, tmp_path)
    with pytest.raises(SystemExit):  # 시험 과제
        main(["--builtin-agent", "--", *BASE, "--task-ids", "2"])
    with pytest.raises(SystemExit):  # 규칙 6
        main(["--builtin-agent", "--", *[a for a in BASE if a not in ("--communicate-scorer", "substring")], "--task-ids", "0"])
    assert not (tmp_path / "simulations").exists()


@pytest.mark.parametrize("extra", [["--max-replans", "2"], ["--wiring-gate", "block_writes"], ["--condition", "A"]])
def test_builtin_agent_rejects_gate_options(tmp_path, monkeypatch, extra):
    _fake_tau2(monkeypatch, tmp_path)
    with pytest.raises(SystemExit):
        main(["--builtin-agent", *extra, "--", *BASE, "--task-ids", "0"])


def test_builtin_agent_wiring_check_is_marked(tmp_path, monkeypatch):
    _fake_tau2(monkeypatch, tmp_path)
    argv = [a if a != "tcg_test_run" else "wiring_test_run" for a in BASE]
    main(["--builtin-agent", "--wiring-check", "--", *argv, "--task-ids", "0"])
    s = json.loads((tmp_path / "simulations" / "wiring_test_run" / "tool_call_guard" / "run_settings.json").read_text(encoding="utf-8"))
    assert s["wiring_check"] is True and s["agent"] == "llm_agent"


@pytest.mark.parametrize("dirty", [True, None])
@pytest.mark.parametrize("which", [["--condition", "A"], ["--builtin-agent"]])
def test_modified_tau2_source_is_refused(tmp_path, monkeypatch, capsys, dirty, which):
    import eval.run_tau2 as run_module

    _fake_tau2(monkeypatch, tmp_path)
    monkeypatch.setattr(run_module, "tau2_dirty", lambda: dirty)
    with pytest.raises(SystemExit):
        main([*which, "--", *BASE, "--task-ids", "0"])
    assert "external/tau2-bench" in capsys.readouterr().err
    assert not (tmp_path / "simulations").exists()


def test_modified_tau2_source_is_allowed_for_dry_run(tmp_path, monkeypatch):
    import eval.run_tau2 as run_module

    _fake_tau2(monkeypatch, tmp_path)
    monkeypatch.setattr(run_module, "tau2_dirty", lambda: True)
    assert main(["--condition", "A", "--", *BASE, "--task-ids", "0", "--dry-run"]) == 0


def test_tau2_dirty_sees_tracked_changes_only(git_repo):
    from eval.run_tau2 import tau2_dirty

    assert tau2_dirty(git_repo) is False
    (git_repo / "data.json").write_text("{}", encoding="utf-8")  # 추적되지 않는 파일 (결과 등)
    assert tau2_dirty(git_repo) is False
    (git_repo / "src" / "a.py").write_text("x = 9\n", encoding="utf-8")  # 추적되는 파일 변경
    assert tau2_dirty(git_repo) is True


def test_installed_tau2_source_is_unmodified():
    from eval.run_tau2 import tau2_dirty

    assert tau2_dirty() is False
