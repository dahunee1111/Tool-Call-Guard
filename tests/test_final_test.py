"""시험 집합 최종 측정을 여는 길 (--final-test): 실행, 요약, 표, 정답 재생.

시험 집합의 실제 과제 정의와 실행 기록은 쓰지 않는다. 과제 ID 목록(split_tasks.json), 개발 과제의 로컬 기록,
합성 요약, 가짜 과제 목록만 쓴다. 모델은 부르지 않는다.
"""

import json
from types import SimpleNamespace

import pytest

import eval.run_tau2 as run_module
from eval import frozen, gold_replay, records, splits, summarize
from eval import recovery_table as rec
from eval import results_table as rt
from eval.compare_runs import IncomparableRunsError
from eval.records import RecordError, load_results, summarize_results
from eval.splits import Split, SplitError, TestSetLeakError, UnknownTaskError, load_split, split_of, test_task_ids
from tests.result_file_helpers import write_results
from tests.test_records import FIXTURE
from tests.test_recovery_table import NONE, run
from tests.test_results_table import summary
from tests.test_run_tau2 import _fake_tau2

IDS = test_task_ids()


# ------------------------------------------------ 분할


def test_split_of_names_the_split_and_refuses_mixtures():
    s = load_split()
    assert IDS == list(s.test) and len(IDS) == 20
    assert (split_of(s.train), split_of(s.test), split_of([s.test[0]])) == ("train", "test", "test")
    with pytest.raises(TestSetLeakError):
        split_of([s.train[0], s.test[0]])
    with pytest.raises(UnknownTaskError):
        split_of([s.test[0], "no_such_task"])
    with pytest.raises(SplitError):
        split_of([])


# ------------------------------------------------ 실행 스크립트


@pytest.fixture
def start(monkeypatch, tmp_path):
    """run_tau2.main을 부르고 (종료 코드, tau2에 넘긴 인자)를 돌려준다. τ²-bench와 태그 확인은 가짜다."""
    seen = _fake_tau2(monkeypatch, tmp_path)
    monkeypatch.setattr(frozen, "tag_is_ancestor", lambda: True)

    def go(condition="A", ours=("--final-test",), argv=None, name=None, extra=()):
        argv = frozen.tau2_argv(name or f"d27_{condition}_test", IDS) if argv is None else argv
        try:
            code = run_module.main(["--condition", condition, *ours, "--", *argv, *extra])
        except SystemExit as e:
            code = e.code
        return code, seen.get("argv")

    return go


def changed(flag, *values, name="d27_A_test"):
    argv = frozen.tau2_argv(name, IDS)
    i = argv.index(flag)
    j = next((k for k in range(i + 1, len(argv)) if argv[k].startswith("--")), len(argv))
    return [*argv[:i], *([flag, *values] if values else []), *argv[j:]]


@pytest.mark.parametrize("condition", ["A", "B", "E"])
def test_final_run_starts_with_both_flags(start, tmp_path, condition):
    code, argv = start(condition)
    assert code == 0 and argv == ["tau2", "run", "--agent", "tcg_langgraph", *frozen.tau2_argv(f"d27_{condition}_test", IDS)]
    s = json.loads((tmp_path / "simulations" / f"d27_{condition}_test" / "tool_call_guard" / "run_settings.json").read_text(encoding="utf-8"))
    assert frozen.problems(s, condition) == [] and s["task_split_name"] == "test" and s["task_ids"] == IDS


REFUSED = {
    "test 분할만": dict(ours=()),
    "--final-test만": dict(argv=changed("--task-split-name", "train")),
    "분할 생략": dict(argv=changed("--task-split-name")),
    "조건 C": dict(condition="C"),
    "조건 D": dict(condition="D"),
    "과제 하나 빠짐": dict(argv=changed("--task-ids", *IDS[:-1])),
    "과제 생략": dict(argv=changed("--task-ids")),
    "과제 중복": dict(argv=changed("--task-ids", *IDS, IDS[0])),
    "개발 과제 섞임": dict(argv=changed("--task-ids", *IDS[:-1], "0")),
    "이름": dict(name="final_A"),
    "이름의 조건": dict(name="d27_E_test"),
    "이름 r1": dict(name="d27_A_test_r1"),
    "반복 수": dict(argv=changed("--num-trials", "3")),
    "동시 실행": dict(argv=changed("--max-concurrency", "8")),
    "에이전트 모델": dict(argv=changed("--agent-llm", "claude-sonnet-5-5")),
    "사용자 모델": dict(argv=changed("--user-llm", "claude-haiku-5-5")),
    "에이전트 인자": dict(argv=changed("--agent-llm-args", json.dumps(run_module.REQUIRED_LLM_ARGS))),
    "시드": dict(extra=("--seed", "1")),
    "단계 한도": dict(extra=("--max-steps", "100")),
    "우리가 기록하지 않는 인자": dict(extra=("--max-errors", "3")),
    "재계획 한도": dict(ours=("--final-test", "--max-replans", "2")),
    "배선 확인": dict(ours=("--final-test", "--wiring-check")),
    "배선 게이트": dict(ours=("--final-test", "--wiring-gate", "block_writes")),
    "--allow-dirty": dict(ours=("--final-test", "--allow-dirty")),
}


@pytest.mark.parametrize("dry", [(), ("--dry-run",)], ids=["run", "dry-run"])
@pytest.mark.parametrize("case", REFUSED.values(), ids=REFUSED.keys())
def test_final_run_is_refused_before_tau2_starts(start, tmp_path, case, dry):
    code, argv = start(**{**case, "extra": (*case.get("extra", ()), *dry)})
    assert code == 1 and argv is None and not (tmp_path / "simulations").exists()


def test_builtin_agent_cannot_open_the_test_set(start, tmp_path):
    for ours in (["--builtin-agent", "--final-test"], ["--builtin-agent"]):
        with pytest.raises(SystemExit):
            run_module.main([*ours, "--", *frozen.tau2_argv("d27_A_test", IDS)])
    assert not (tmp_path / "simulations").exists()


def test_final_run_needs_the_tag_the_frozen_code_and_a_clean_tree(start, monkeypatch, capsys):
    monkeypatch.setattr(frozen, "tag_is_ancestor", lambda: False)
    assert start() == (1, None) and "pre-test-freeze" in capsys.readouterr().err
    monkeypatch.setattr(frozen, "tag_is_ancestor", lambda: True)
    with monkeypatch.context() as m:
        m.setattr(run_module, "measured_code_sha256", lambda: "0" * 64)
        assert start() == (1, None) and "measured_code_sha256" in capsys.readouterr().err
    with monkeypatch.context() as m:
        m.setattr(run_module, "ALL_GATES", run_module.ALL_GATES[:-1])
        assert start() == (1, None) and "gate_set_fingerprint" in capsys.readouterr().err
    monkeypatch.setattr(run_module, "our_commit", lambda: ("abc", True))
    assert start() == (1, None) and "커밋하지 않은" in capsys.readouterr().err


# ------------------------------------------------ 요약 (로컬 기록의 과제 0과 1을 시험 집합으로 친 가짜 분할)


FAKE = Split(train=("3", "4"), test=("0", "1"))


def as_final(results):
    """로컬 연결 점검 기록을 우리 에이전트의 실행인 것처럼 바꾼다."""
    results = results.model_copy(deep=True)
    results.info.agent_info.implementation = "tcg_langgraph"
    return results


def settings(split_name="test", **overrides):
    return {
        "run_name": "d27_A_test", "condition": "A", **frozen.SETTINGS, **frozen.CONDITIONS["A"], "wiring_check": False,
        "task_split_name": split_name, "task_ids": ["0", "1"], "our_commit_dirty": False, **overrides,
    }


@pytest.fixture(scope="module")
def smoke():
    return as_final(load_results(FIXTURE))


def summarize_as(results, *, final_test, split, run_settings, **kwargs):
    kwargs = {"run_name": "d27_A_test", "condition": "A", "decisions": [], **kwargs}
    return summarize_results(results, source_path=FIXTURE, final_test=final_test, split=split, run_settings=run_settings, **kwargs)


def test_final_summary_has_the_same_numbers_as_a_dev_summary(smoke):
    final = summarize_as(smoke, final_test=True, split=FAKE, run_settings=settings()).to_dict()
    dev = summarize_as(smoke, final_test=False, split=Split(train=("0", "1"), test=("2",)), run_settings=settings("train")).to_dict()
    assert {**final, "created_at": 0} == {**dev, "created_at": 0}


@pytest.mark.parametrize("change, match", [
    (dict(run_settings=settings("train")), "분할"),
    (dict(run_settings=settings(task_ids=["0"])), "실행 설정의 과제"),
    (dict(run_settings=settings(seed=1)), "seed"),
    (dict(run_settings=settings(measured_code_sha256="0" * 64)), "measured_code_sha256"),
    (dict(run_settings=settings(our_commit_dirty=True)), "커밋하지 않은"),
    (dict(run_settings=settings(run_name="d27_A_test_r2")), "실행 이름"),
    (dict(run_name="x", run_settings=settings(run_name="x")), "실행 이름"),
    (dict(split=Split(train=("0",), test=("1",))), "시뮬레이션의 과제"),
    (dict(split=Split(train=(), test=("0", "1", "2"))), "시뮬레이션의 과제"),  # 과제가 빠진 실행
])
def test_final_summary_refuses_anything_else(smoke, change, match):
    with pytest.raises(RecordError, match=match):
        summarize_as(smoke, **{"final_test": True, "split": FAKE, "run_settings": settings(), **change})


def test_without_the_flag_test_records_are_still_refused(smoke):
    with pytest.raises(TestSetLeakError):
        summarize_as(smoke, final_test=False, split=FAKE, run_settings=settings())


@pytest.fixture
def run_dir(tmp_path, monkeypatch, smoke):
    monkeypatch.setattr(splits, "load_split", lambda *a: FAKE)
    monkeypatch.setattr(summarize, "FINAL_OUT_DIR", tmp_path / "final")
    monkeypatch.setattr(summarize, "DEFAULT_OUT_DIR", tmp_path / "dev")
    d = tmp_path / "d27_A_test"
    (d / "tool_call_guard").mkdir(parents=True)
    write_results(d / "results.json", smoke)
    (d / "tool_call_guard" / "run_settings.json").write_text(json.dumps(settings()), encoding="utf-8")
    for name in ("decisions.jsonl", "calls.jsonl"):
        (d / "tool_call_guard" / name).write_text("", encoding="utf-8")
    (tmp_path / "d27_A_test.console.log").write_bytes("콘솔\r\n".encode())
    return d


def cli(run_dir, *extra, log=True):
    logs = ["--retry-log", str(run_dir.parent / "d27_A_test.console.log")] if log else []
    try:
        return summarize.main([str(run_dir / "results.json"), "--condition", "A", "--run-name", "d27_A_test", *logs, *extra])
    except SystemExit as e:
        return e.code


def test_cli_saves_the_summary_and_the_whole_record_under_final(run_dir, tmp_path):
    assert cli(run_dir, "--final-test") == 0
    final = tmp_path / "final"
    copied = {p.relative_to(final / "d27_A_test").as_posix(): p.read_bytes() for p in (final / "d27_A_test").rglob("*") if p.is_file()}
    assert set(copied) == {"results.json", "console.txt", *(f"tool_call_guard/{n}" for n in ("run_settings.json", "decisions.jsonl", "calls.jsonl"))}
    assert copied["results.json"] == (run_dir / "results.json").read_bytes() and copied["console.txt"] == "콘솔\r\n".encode()
    assert (final / "d27_A_test.json").exists() and not (tmp_path / "dev").exists()
    # 다시 부르면 덮어쓰지 않는다. --force여도 원본 기록이 다르면 거부한다
    assert cli(run_dir, "--final-test") == 1
    assert cli(run_dir, "--final-test", "--force") == 0
    (final / "d27_A_test" / "console.txt").write_bytes(b"x")
    assert cli(run_dir, "--final-test", "--force") == 1 and (final / "d27_A_test" / "console.txt").read_bytes() == b"x"


def test_cli_refuses_and_writes_nothing(run_dir, tmp_path, capsys):
    def refused(reason, *extra, **kwargs):
        """거부했고, 그 이유가 이 경우의 것이다. 이유를 보지 않으면 다른 까닭으로 거부돼도 통과한다."""
        capsys.readouterr()
        assert cli(run_dir, *extra, **kwargs) == 1
        err = capsys.readouterr().err
        assert reason in err and "ASCII 밖의 문자" not in err, err

    refused("시험 집합 과제가 섞였다")  # --final-test 없음
    refused("--retry-log(콘솔 로그)가 필요하다", "--final-test", log=False)
    refused("--wiring-check는 함께 쓸 수 없다", "--final-test", "--wiring-check")
    refused("--decisions와 --run-settings를 줄 수 없다", "--final-test", "--decisions", str(run_dir / "tool_call_guard" / "decisions.jsonl"))
    (run_dir / "tool_call_guard" / "run_settings.json").write_text(json.dumps(settings(seed=1)), encoding="utf-8")
    refused("seed: 1 (동결 값: 300)", "--final-test")
    assert not (tmp_path / "final").exists() and not (tmp_path / "dev").exists()


# ------------------------------------------------ 표 (합성 요약의 과제 ID만 바꾼다)


DEV_TO_TEST = {"1": "2", "3": "6", "5": "8"}  # 순서가 같게


def renamed(tasks):
    return {DEV_TO_TEST[t]: v for t, v in tasks.items()}


def without_split_and_ids(table):
    text = json.dumps(table)
    for dev, test in DEV_TO_TEST.items():
        text = text.replace(f'"{test}":', f'"{dev}":')
    data = json.loads(text)
    return data["provenance"].pop("split"), data


def test_results_table_is_the_same_calculation_and_names_the_split():
    a, e = {"1": "PPF", "3": "FFF", "5": "PFU"}, {"1": "PPP", "3": "PFF", "5": "DFP"}
    dev = rt.build_table({"A": summary("A", a), "E": summary("E", e)}, baseline="A")
    final = rt.build_table({"A": summary("A", renamed(a)), "E": summary("E", renamed(e))}, baseline="A")
    (s1, t1), (s2, t2) = without_split_and_ids(dev), without_split_and_ids(final)
    assert (s1, s2) == ("train", "test") and t1 == t2
    assert "- 과제 분할: 개발 집합 (train)\n" in rt.format_markdown(dev)
    assert "- 과제 분할: 시험 집합 (test)\n" in rt.format_markdown(final)


def test_recovery_table_is_the_same_calculation_and_names_the_split():
    a, e = {"1": [("F", 1, 0), NONE], "3": [NONE, NONE], "5": [NONE, ("F", 0, 0)]}, {"1": [("P", 1, 1), NONE], "3": [("F", 1, 1), NONE], "5": [NONE, NONE]}
    dev = rec.build_table({"E": run("E", e)}, {"A": run("A", a)})
    final = rec.build_table({"E": run("E", renamed(e))}, {"A": run("A", renamed(a))})
    (s1, t1), (s2, t2) = without_split_and_ids(dev), without_split_and_ids(final)
    assert (s1, s2) == ("train", "test") and t1 == t2
    assert "- 과제 분할: 시험 집합 (test)\n" in rec.format_markdown(final)


def test_results_table_refuses_mixed_splits():
    mixed = {"1": "P", "2": "P"}
    with pytest.raises(IncomparableRunsError, match="섞였다"):
        rt.build_table({"A": summary("A", mixed), "E": summary("E", mixed)}, baseline="A")
    with pytest.raises(IncomparableRunsError):
        rt.build_table({"A": summary("A", {"1": "P"}), "E": summary("E", {"2": "P"})}, baseline="A")


# ------------------------------------------------ 정답 행동 재생 (시험 과제 대신 이름만 바꾼 개발 과제)


def write_final(folder, *conditions, **overrides):
    folder.mkdir(exist_ok=True)
    for c in conditions:
        s = {"run_name": f"d27_{c}_test", "condition": c, "measurement": True, "task_ids": IDS, **overrides}
        (folder / f"d27_{c}_test.json").write_text(json.dumps(s), encoding="utf-8")


@pytest.fixture
def fake_get_tasks(monkeypatch):
    import tau2.domains.airline.environment as environment

    dev = gold_replay.load_dev_tasks()[: len(IDS)]
    asked = []

    def get_tasks(split_name):
        asked.append(split_name)
        return [t.model_copy(update={"id": i}) for t, i in zip(dev, IDS)]

    monkeypatch.setattr(environment, "get_tasks", get_tasks)
    return SimpleNamespace(dev=dev, asked=asked)


def test_gold_replay_does_not_read_test_tasks_before_all_three_summaries_exist(tmp_path, fake_get_tasks):
    folder = tmp_path / "final"
    for prepare in (
        lambda: None, lambda: write_final(folder, "A", "E"), lambda: write_final(folder, "B", measurement=False),
        lambda: write_final(folder, "B", task_ids=IDS[:-1]), lambda: write_final(folder, "B", run_name="other"),
    ):
        prepare()
        with pytest.raises(gold_replay.GoldReplayError, match="B"):
            gold_replay.load_final_tasks(folder)
    assert fake_get_tasks.asked == []
    write_final(folder, "B")
    assert [t.id for t in gold_replay.load_final_tasks(folder)] == IDS and fake_get_tasks.asked == ["test"]


def test_gold_replay_final_is_the_same_check_and_only_reports(monkeypatch, fake_get_tasks, tmp_path, capsys):
    write_final(tmp_path, "A", "B", "E")
    tasks = gold_replay.load_final_tasks(tmp_path)
    final, dev = gold_replay.replay_tasks(tasks), gold_replay.replay_tasks(fake_get_tasks.dev)
    key = lambda c: (c.index, c.tool_name, c.blocking_gates, c.undecidable_gates, c.tool_error)
    assert [key(c) for c in final.calls] == [key(c) for c in dev.calls] and final.n_tasks == 20
    # 막힌 정답이 있어도 수만 보고하고 0으로 끝난다
    monkeypatch.setattr(gold_replay, "load_final_tasks", lambda: tasks)
    monkeypatch.setattr(gold_replay, "build_registry", lambda: run_module.build_registry("block_writes"))
    assert gold_replay.main(["--final-test"]) == 0
    assert f"막았을 호출 {len(final.calls)}개, 인자 형식 이상 0건" in capsys.readouterr().out
