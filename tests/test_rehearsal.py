"""총연습 옵션 (eval/rehearsal.py, eval.summarize --rehearsal-out, eval.results_table --rehearsal)."""

import json

import pytest

from eval import rehearsal
from eval import results_table as rt
from eval import summarize
from tests.test_results_table import BASE, runs, summary


def rehearsal_runs():
    return {label: {**s, "measurement": False, "rehearsal": True} for label, s in runs().items()}


# ------------------------------------------------ 경로


@pytest.mark.parametrize("rel", ["results", "results/dev", "results/final/x", "results/checks", "docs", "eval"])
def test_results_and_tracked_paths_are_refused(rel):
    with pytest.raises(rehearsal.RehearsalPathError):
        rehearsal.check_rehearsal_path(rehearsal.REPO_ROOT / rel)


def test_git_ignored_folder_and_outside_repo_are_allowed(tmp_path):
    assert rehearsal.check_rehearsal_path(rehearsal.DEFAULT_DIR) == rehearsal.DEFAULT_DIR.resolve()
    assert rehearsal.check_rehearsal_path(tmp_path / "x") == (tmp_path / "x").resolve()


# ------------------------------------------------ 결과표


def test_rehearsal_table_accepts_only_rehearsal_summaries_and_prints_the_banner():
    table = rt.build_table(rehearsal_runs(), baseline="A", rehearsal=True)
    assert table["rehearsal"] is True
    assert rt.format_markdown(table).startswith("# 측정 아님 (총연습)\n")
    # 측정 결과표에는 총연습 요약이 들어가지 않는다
    with pytest.raises(rt.ResultsTableError, match="측정 실행이 아니다"):
        rt.build_table(rehearsal_runs(), baseline="A")
    # 측정 실행과 섞지 않는다
    mixed = {**rehearsal_runs(), "E": runs()["E"]}
    with pytest.raises(rt.ResultsTableError, match="섞지 않는다"):
        rt.build_table(mixed, baseline="A", rehearsal=True)


def test_measurement_table_has_no_banner():
    md = rt.format_markdown(rt.build_table(runs(), baseline="A"))
    assert "총연습" not in md


def test_plain_wiring_summary_without_rehearsal_mark_is_refused_even_in_rehearsal():
    r = rehearsal_runs()
    del r["E"]["rehearsal"]
    with pytest.raises(rt.ResultsTableError, match="총연습 요약"):
        rt.build_table(r, baseline="A", rehearsal=True)


def test_reference_must_be_a_rehearsal_summary_too():
    ref = summary("tau2_llm_agent", BASE, guard=None, measured_code_sha256=None, gate_set_fingerprint=None, max_replans=None)
    with pytest.raises(rt.ResultsTableError, match="참고값"):
        rt.build_table(rehearsal_runs(), baseline="A", reference=ref, rehearsal=True)
    ref.update(measurement=False, rehearsal=True)
    assert rt.build_table(rehearsal_runs(), baseline="A", reference=ref, rehearsal=True)["reference"] is not None


def _write(tmp_path, r):
    args = []
    for label, s in r.items():
        p = tmp_path / f"{label}.json"
        p.write_text(json.dumps(s), encoding="utf-8")
        args += ["--run", f"{label}={p}"]
    return args


def test_cli_rehearsal_writes_only_to_untracked_places(tmp_path, capsys):
    args = _write(tmp_path, rehearsal_runs())
    with pytest.raises(SystemExit):
        rt.main(args + ["--rehearsal", "--out", str(rehearsal.REPO_ROOT / "results" / "dev" / "rh")])
    assert not (rehearsal.REPO_ROOT / "results" / "dev" / "rh.md").exists()
    out = tmp_path / "tables" / "rh"
    assert rt.main(args + ["--rehearsal", "--out", str(out)]) == 0
    assert "측정 아님 (총연습)" in capsys.readouterr().out
    assert json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["rehearsal"] is True


# ------------------------------------------------ 요약 명령


def test_summarize_rehearsal_out_needs_wiring_check_and_an_untracked_folder(tmp_path, capsys):
    base = [str(tmp_path / "results.json"), "--condition", "A", "--run-name", "wiring_x"]
    with pytest.raises(SystemExit):
        summarize.main(base + ["--rehearsal-out", str(tmp_path)])  # --wiring-check 없음
    assert "--wiring-check와 함께만" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        summarize.main(base + ["--wiring-check", "--rehearsal-out", str(rehearsal.REPO_ROOT / "results" / "dev")])
    assert "results/ 아래" in capsys.readouterr().err
