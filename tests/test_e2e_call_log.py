"""호출 기록은 실행을 바꾸지 않는다: 실제 τ²-bench 실행기와 실제 LiteLLM, 가짜 모델 서버 (tests/e2e_call_log_cases.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eval import call_log
from eval.records import load_results, summarize_results
from tests.e2e_call_log_cases import SECRET_KEY, TASKS
from tool_call_guard.log import DecisionLog

REPO = Path(__file__).resolve().parents[1]

# 실행마다 다른 값: 시각, 걸린 시간, ID (실행 이름은 폴더 이름이라 설정에만 있다)
VOLATILE = {"timestamp", "start_time", "end_time", "duration", "generation_time_seconds", "id", "sim_id", "simulation_id",
            "created", "run_name", "error_traceback"}


def stable(value):
    if isinstance(value, dict):
        return {k: stable(v) for k, v in value.items() if k not in VOLATILE}
    return [stable(v) for v in value] if isinstance(value, list) else value


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("call_log")
    # 가격표를 인터넷에서 받지 않는다. 그러면 τ²-bench의 비용은 0이 되고, 우리 기록은 우리 단가표로 계산한다.
    env = {**os.environ, "PYTHONUTF8": "1", "ANTHROPIC_API_KEY": SECRET_KEY, "LITELLM_LOCAL_MODEL_COST_MAP": "True"}
    proc = subprocess.run(
        [sys.executable, "-m", "tests.e2e_call_log_cases", str(data_dir)],
        cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    report = json.loads((data_dir / "report.json").read_text(encoding="utf-8"))
    dirs = {mode: data_dir / "simulations" / mode for mode in report}
    return report, dirs, proc.stderr


def raw(run_dir: Path):
    return json.loads((run_dir / "results.json").read_text(encoding="utf-8"))


def test_requests_and_results_are_the_same_with_without_and_with_a_broken_log(runs):
    report, dirs, stderr = runs
    assert len(report["off"]["requests"]) == 6  # 첫 과제: 사용자, 조회, 글, 사용자. 둘째: 사용자, 빈 응답
    for mode in ("on", "broken"):
        assert report[mode]["exit_code"] == report["off"]["exit_code"] == 0
        assert report[mode]["requests"] == report["off"]["requests"]  # 모델에 보낸 본문이 같다
        assert stable(raw(dirs[mode])["simulations"]) == stable(raw(dirs["off"])["simulations"])
        assert stable(raw(dirs[mode])["tasks"]) == stable(raw(dirs["off"])["tasks"])
    assert stderr.count("[호출 기록 실패] RuntimeError") == 6  # 고장 난 기록이 실제로 매번 불렸다


def test_the_log_has_every_call_and_no_content_or_key(runs):
    _, dirs, _ = runs
    path = dirs["on"] / "tool_call_guard" / "calls.jsonl"
    records = call_log.read(path)  # 항목이 FIELDS와 다르면 여기서 실패한다
    assert sorted(r["role"] for r in records) == ["agent"] * 3 + ["user"] * 3
    assert all(r["error_type"] is None and r["cost_usd"] > 0 for r in records)
    text = path.read_text(encoding="utf-8")
    assert SECRET_KEY not in text and "Hello" not in text and "I can help" not in text
    assert (dirs["broken"] / "tool_call_guard" / "calls.jsonl").read_text(encoding="utf-8") == ""


def summarize(run_dir: Path, calls):
    settings = json.loads((run_dir / "tool_call_guard" / "run_settings.json").read_text(encoding="utf-8"))
    return summarize_results(
        load_results(run_dir / "results.json"), run_name="x", condition="A", source_path=run_dir / "results.json", run_settings=settings,
        decisions=DecisionLog(run_dir / "tool_call_guard" / "decisions.jsonl").read(), calls=calls,
    )


def test_cost_of_the_cut_off_trial_is_found(runs):
    """둘째 시행은 빈 응답으로 끊겨 메시지가 없다. 그 호출 2개의 비용은 호출 기록에만 있다."""
    _, dirs, _ = runs
    records = call_log.read(dirs["on"] / "tool_call_guard" / "calls.jsonl")
    summary = summarize(dirs["on"], records)
    assert [t.termination_reason for t in summary.trials] == ["user_stop", "infrastructure_error"]
    assert [t.task_id for t in summary.trials] == list(TASKS)
    c = summary.call_costs
    assert (c["lost_calls"], c["n_infra_trials"], c["missing_calls"], c["warnings"]) == (2, 1, 0, [])
    assert c["lost_cost"] == pytest.approx(((1001 + 1002) * 0.10 + 2 * 50 * 0.50) / 1e6)
    assert c["message_cost"] == 0  # 가격표를 못 받으면 τ²-bench는 비용을 0으로 적는다
    assert c["price_difference"] == pytest.approx(c["log"]["cost_usd"] - c["lost_cost"])


def test_a_log_that_missed_calls_is_reported(runs):
    _, dirs, _ = runs
    c = summarize(dirs["broken"], []).call_costs
    assert c["missing_calls"] == 4 and any("호출 기록에 없다" in w for w in c["warnings"])
    from eval.records import RecordError

    with pytest.raises(RecordError, match="호출 기록"):
        summarize(dirs["on"], None)
