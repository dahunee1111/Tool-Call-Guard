"""보고용 API(server.report)의 테스트. 커밋된 결과 파일을 읽고 모델을 부르지 않는다.

응답의 값은 서버 코드가 아니라 출처 파일에서 다시 읽어 비교한다 (docs/design-site.md 결정 16 (가)).
"""

import ast
import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eval import curated
from eval.splits import REPO_ROOT
from server import report_models
from server.airline import airline_gate_infos
from server.app import create_app
from server.config import ServerConfigError, load_settings
from server.report import build_report
from server.report_files import ReportDataError, ResultFiles
from server.report_trials import GateNotes, build_folds, build_steps, check_mode, fold_name
from server.store import Store
from tests.service_helpers import TEST_GATES, snapshot_caller
from tests.test_curated import expected_folds, on_screen
from tests.test_layering import imported_names
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.service import ServiceConfig

RESULTS = REPO_ROOT / "results"
SCREENS = ("meta", "overview", "results", "gates", "limits", "runs")
MODELS = dict(zip(SCREENS, ("MetaOut", "OverviewOut", "ResultsOut", "GatesOut", "LimitsOut", "RunsOut"), strict=True))
TRIAL_PATH = "/v1/report/runs/{run}/trials/{task}/{trial}"
EXCERPTS = {("d25_focus_C", "14", 1), ("d25_focus_E", "20", 12)}
SERVER_FILES = sorted((REPO_ROOT / "src" / "server").glob("*.py"))


def read(file):
    return json.loads((REPO_ROOT / file).read_text(encoding="utf-8"))


NOTES = GateNotes(policy_lines={"g": (110, 117)}, reasons_ko={"why": "이유"}, malformed_prefix="malformed arguments", malformed_ko="형식")


def new_client(report, **options):
    service = build_airline_service(snapshot_caller(), ServiceConfig(), gates=TEST_GATES, our_commit="abc")
    return TestClient(create_app(service, Store(), report, **options))


@pytest.fixture(scope="module")
def client():
    return new_client(build_report(RESULTS, airline_gate_infos()))


@pytest.fixture(scope="module")
def screens(client):
    out = {}
    for name in SCREENS:
        r = client.get(f"/v1/report/{name}")
        assert r.status_code == 200, name
        out[name] = r.json()
    return out


@pytest.fixture(scope="module")
def originals():
    """(실행, 과제, 시행) → (원본 시행, 그 시행의 판정 기록, 원본 파일의 sha256). 서버 코드를 쓰지 않고 읽는다."""
    out = {}
    for run in curated.FINAL:
        raw = (RESULTS / "final" / run / "results.json").read_bytes()
        lines = (RESULTS / "final" / run / "tool_call_guard" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
        for s in json.loads(raw)["simulations"]:
            sim_id = next(m["raw_data"]["tool_call_guard"]["sim_id"] for m in s["messages"] if (m.get("raw_data") or {}).get("tool_call_guard"))
            out[run, s["task_id"], s["trial"]] = (s, [r for r in records if r["sim_id"] == sim_id], hashlib.sha256(raw).hexdigest())
    for run, task, n in EXCERPTS:
        x = read(f"results/excerpts/{run}_{task}_{n}.json")
        out[run, task, n] = (x["simulation"], x["decisions"], read(f"results/dev/{run}.json")["source_sha256"])
    return out


@pytest.fixture(scope="module")
def trials(client, originals):
    out = {}
    for run, task, n in originals:
        r = client.get(f"/v1/report/runs/{run}/trials/{task}/{n}")
        assert r.status_code == 200, (run, task, n)
        out[run, task, n] = r.json()
    return out


def dicts(node):
    if isinstance(node, dict):
        yield node
    for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from dicts(child)


def strings(node):
    if isinstance(node, str):
        yield node
    for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from strings(child)


def is_num(node):
    return {"value", "unit", "source"} <= node.keys()


# ------------------------------------------------ 숫자와 출처


@pytest.mark.parametrize("name", SCREENS)
def test_every_value_equals_its_source(screens, name):
    """값과 출처가 함께 있는 것(숫자, 모델 이름, 해시)을 모두 출처 파일에서 다시 읽는다."""
    seen = 0
    for d in dicts(screens[name]):
        if {"value", "source"} <= d.keys():
            wanted = curated.at_pointer(read_once(d["source"]["file"]), d["source"]["pointer"])
            assert d["value"] == wanted and type(d["value"]) is type(wanted), d
            seen += 1
    assert seen > 0 or name in ("meta", "runs")


_files = {}


def read_once(file):
    assert file.startswith("results/") and "\\" not in file and ".." not in file
    return _files.setdefault(file, read(file) if file not in _files else None)


def test_numbers_without_a_source_are_only_identifiers_and_per_trial_counts(screens):
    """출처 없는 숫자가 새로 끼어들면 실패한다. 여기 적은 이름은 아래 테스트들이 원본과 비교한다."""
    per_trial = set(report_models.TrialCounts.model_fields)
    allowed = {"gate_count", "policy_line", "version", "line", "trial", "message_index"}
    for name, body in screens.items():
        for d in dicts(body):
            if not is_num(d):
                bare = {k for k, v in d.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
                assert bare <= (allowed | per_trial if name == "runs" else allowed), (name, bare)


def test_server_code_has_no_result_numbers():
    """보고용 코드의 숫자 상수는 자리 번호, 접기 규칙의 3, 상태 코드뿐이다."""
    for path in SERVER_FILES:
        if path.name.startswith("report") or path.name == "airline.py":
            numbers = {n.value for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                       if isinstance(n, ast.Constant) and type(n.value) in (int, float)}
            assert numbers <= {0, 1, 3, 404}, (path.name, numbers)


def test_server_does_not_import_eval():
    for path in SERVER_FILES:
        assert not [n for n in imported_names(path) if n.split(".")[0] == "eval"], path.name


def test_text_placeholders_are_all_filled(screens):
    texts = [d for body in screens.values() for d in dicts(body) if {"text", "numbers"} <= d.keys()]
    assert len(texts) > 20
    for t in texts:
        assert set(re.findall(r"\{(\w+)\}", t["text"])) == set(t["numbers"])
        assert "{" not in t["text"].format(**dict.fromkeys(t["numbers"], "0"))


# 필드 이름 → 출처 포인터의 끝. 값과 출처가 같아도 엉뚱한 자리를 가리킬 수 있어 따로 본다.
POINTER_ENDS = {
    "violation_trials": "/violation_trials", "blocked_trials": "/enforced_trials", "n_trials": "/n_trials",
    "passed": "/total/final/passed", "n": ("/total/n", "/bootstrap/n"), "rate": "/total/final/rate", "low": "/ci_low", "high": "/ci_high",
    "confidence": ("/bootstrap/confidence", "/interval/confidence"), "n_tasks": "/n_tasks", "trials_per_task": "/num_trials",
    "num_trials": "/num_trials", "not_scored": "/n_not_scored", "final": "/final_pass_rate", "db": "/db_pass_rate",
    "pass_hat_5": "/pass_hat_k/5", "diff": "/diff", "checked_calls": "/checked_calls", "calls": "/calls", "trials": "/trials",
    "uncovered_trials": "/total/trials", "ambiguous_trials": "/ambiguous_trials", "covered_by_gates": "/test/covered_by_gates",
    "blocked": "/total/blocked", "dev_total": "/splits/dev/write_calls", "test_total": "/splits/test/write_calls",
    "total": ("/total", "/total/write_calls"), "count": "/guarded_dev/not_judged_by_gates", "correct": "/correct",
    "checked": "/checked", "would_block": "/would_block", "enforced": "/enforced", "undecidable": "/undecidable",
    "runs": ("/total/runs", "/total/n_runs"), "n_runs": "/n_runs", "cost": "/total/cost_usd", "write_calls": "/total/write_calls",
    "blocking_gates": "/total/blocking_gates", "blocked_tasks": "/total/blocked_tasks",
    "dev": "/rows/0/n_tasks", "test": "/rows/0/n_tasks", "A": "/A", "B": "/B", "E": "/E",
}


def test_every_number_points_at_the_field_it_is_named_after(screens):
    for name, body in screens.items():
        for d in dicts(body):
            for key, child in d.items():
                if isinstance(child, dict) and is_num(child) and "format" not in child:  # 글 속의 숫자는 이름을 자유롭게 붙인다
                    assert child["source"]["pointer"].endswith(POINTER_ENDS[key]), (name, key, child)
    for g in screens["gates"]["gates"]:
        assert all(f"/gates/{g['gate_id']}/" in n["source"]["pointer"] for n in g["counts"].values())
    for r in screens["results"]["recovery"]:
        assert f"/recovery/{r['condition']}/" in r["n"]["source"]["pointer"] and r["run"] in r["not_scored"]["source"]["file"]


# ------------------------------------------------ 화면마다의 내용


def test_result_tables_have_the_screen_order_and_every_run(screens):
    dev, test = screens["results"]["splits"]
    assert [r["label"] for r in dev["rows"]] == ["A 기준", "A 한 번 더", "B 프롬프트", "E 가드"]
    assert [r["label"] for r in test["rows"]] == ["A 기준", "B 프롬프트", "E 가드"]
    for s in (dev, test):
        assert [r["run"] for r in s["covered_violations"]] == [r["run"] for r in s["rows"]]
        for r, v in zip(s["rows"], s["covered_violations"], strict=True):
            for row, number in ((r, r["final"]), (v, v["violation_trials"])):
                file, index = number["source"]["file"], number["source"]["pointer"].split("/")[2]
                items = read_once(file)["rows" if "/rows/" in number["source"]["pointer"] else "runs"]
                assert items[int(index)]["run_name"] == row["run"]
    compared = [[(c["compare_label"], c["baseline_label"], c["role"]) for c in s["comparisons"]] for s in (dev, test)]
    main = [("E 가드", "A 기준", "대표"), ("B 프롬프트", "A 기준", "보조"), ("E 가드", "B 프롬프트", "보조")]
    assert compared == [[*main, ("A 한 번 더", "A 기준", "잡음 바닥")], main]
    for s in (dev, test):
        for c in s["comparisons"]:
            index = int(c["diff"]["source"]["pointer"].split("/")[2])
            found = read_once(c["diff"]["source"]["file"])["comparisons"][index]
            assert (found["compare"], found["baseline"], found["metric"]) == (c["compare"], c["baseline"], "final")
            assert c["interval"]["low"]["source"]["pointer"].startswith(f"/comparisons/{index}/")
    assert [(r["condition"], r["label"]) for r in screens["results"]["recovery"]] == [("C", "막기만"), ("D", "이유까지"), ("E", "고치는 법까지")]


def test_known_screen_numbers(screens):
    """시안에 적힌 핵심 숫자 몇 개. 출처를 잘못 가리킨 경우를 잡는다."""
    o, g, r = screens["overview"], screens["gates"], screens["results"]
    assert [(v["condition"], v["violation_trials"]["value"], v["n_trials"]["value"]) for v in o["covered_violations"]] == [("A", 6, 150), ("E", 0, 150)]
    assert {v["condition"]: (v["passed"]["value"], v["n"]["value"]) for v in o["recovery"]} == {"C": (11, 17), "E": (18, 19)}
    assert [round(c["diff"]["value"], 4) for c in o["main_comparisons"]] == [0.0133, 0.02]
    assert (o["gold_replay"]["blocked"]["value"], o["gold_replay"]["total"]["value"]) == (0, 49)
    assert (o["uncovered_trials"]["value"], g["uncovered_trials"]["value"], r["uncovered_violations"][0]["trials"]["value"]) == (5, 5, 5)
    assert (o["tasks"]["dev"]["value"], o["tasks"]["test"]["value"]) == (30, 20)
    assert (o["spend"]["runs"]["value"], o["spend"]["calls"]["value"], round(o["spend"]["cost"]["value"], 2)) == (22, 20335, 60.71)
    assert (g["totals"]["would_block"]["value"], g["totals"]["undecidable"]["value"], g["scope"]["write_calls"]["value"]) == (96, 42, 1165)
    assert (g["unjudged_failures"]["count"]["value"], g["unjudged_failures"]["total"]["value"]) == (52, 55)
    assert {f["name"]: f["total"]["value"] for f in r["failures"]["groups"]} == {
        "잘못된 거절": 18, "누락": 15, "맞는 유형 없음": 11, "정책 위반": 7, "인자 오류": 6, "애매한 위반": 4}
    before = [u["before_test"] for u in r["uncovered_violations"]]
    assert [(b["calls"]["value"], b["checked_calls"]["value"], b["recomputed_in_ci"]) for b in before] == [(0, 103, False), (3, 441, False)]


def test_curated_sentences_pass_through_unchanged(screens):
    limits, featured, expected = (read(f"results/curated/{n}.json") for n in ("limits", "featured", "expectations"))
    assert [[(i["id"], i["title"], i["body"], i["doc_ref"]) for i in g["items"]] for g in screens["limits"]["groups"]] == \
        [[(i["id"], i["title"], i["body"], i["source"]) for i in g["items"]] for g in limits["groups"]]
    assert screens["overview"]["example"] == featured["example"]
    assert screens["runs"]["featured"] == [{k: r[k] for k in ("ref", "name", "caption")} for r in featured["records"]]
    assert [(e["original"], e["result"], e["held"]) for e in screens["results"]["expectations"]] == \
        [(e["original"], e["result"], e["held"]) for e in expected["items"]]


def test_gates_come_from_the_code_and_the_pinned_policy(screens):
    code = {g.gate_id: g for g in ALL_GATES}
    policy = (REPO_ROOT / "external/tau2-bench/data/tau2/domains/airline/policy.md").read_text(encoding="utf-8").splitlines()
    gates = screens["gates"]["gates"]
    assert [g["number"] for g in gates] == [f"G{n}" for n in range(1, len(code) + 1)] and {g["gate_id"] for g in gates} == set(code)
    for g in gates:
        gate = code[g["gate_id"]]
        assert (g["version"], g["tools"]) == (gate.version, sorted(gate.tool_names))
        assert [f"policy.md:{p['line']}" for p in g["policy"]] == list(gate.rule_refs)
        assert all(p["text"] and p["text"] == policy[p["line"] - 1].strip() for p in g["policy"])
    assert screens["overview"]["gate_count"] == screens["results"]["measurement"]["gate_count"] == len(code)


def test_all_measured_runs_share_the_measurement_settings(screens):
    """화면의 측정 정보는 한 파일에서 읽는다. 측정 실행 10개가 모두 같아야 그렇게 쓸 수 있다."""
    runs = read("results/curated/runs.json")["runs"]
    assert [r["run"] for r in screens["meta"]["runs"]] == [r["run"] for r in runs] and len(runs) == 10
    m = screens["results"]["measurement"]
    for r in runs:
        s = read(r["summary"])
        assert (s["agent_llm"], s["agent_llm_args"]["thinking"]["type"], s["user_llm"], s["tau2_commit"], s["communicate_scorer"],
                s["measured_code_sha256"], s["gate_set_fingerprint"]) == tuple(m[k]["value"] for k in (
                    "agent_llm", "agent_thinking", "user_llm", "tau2_commit", "communicate_scorer", "measured_code_sha256", "gate_set_fingerprint"))
        assert s["num_trials"] == (20 if r["split"] == "focus" else m["num_trials"]["value"])
    meta = screens["meta"]
    assert [curated.at_pointer(read_once(s["file"]), s["pointer"]) for s in meta["sources"]] == [
        meta[k] for k in ("measured_code_sha256", "gate_set_fingerprint", "tau2_commit", "agent_llm", "user_llm")]


# ------------------------------------------------ 실행 목록


def test_run_list_matches_the_summaries(screens, trials):
    listed = {(r["run"], t["task"], t["trial"]): t for r in screens["runs"]["runs"] for t in r["trials"]}
    assert set(listed) == set(trials) and len(listed) == 302
    assert [(r["run"], r["origin"], len(r["trials"])) for r in screens["runs"]["runs"]] == [
        ("d25_focus_C", "excerpt", 1), ("d25_focus_E", "excerpt", 1),
        ("d26_A_test", "final", 100), ("d26_B_test", "final", 100), ("d26_E_test", "final", 100)]
    for r in screens["runs"]["runs"]:
        keys = [(int(t["task"]), t["trial"]) for t in r["trials"]]
        assert keys == sorted(keys)
        summary = read(r["source"]["file"])
        rows = {(t["task_id"], t["trial"]): t for t in summary["trials"]}
        guards = {(t["task_id"], t["trial"]): t for t in summary["guard"]["per_trial"]}
        for t in r["trials"]:
            row, guard = rows[t["task"], t["trial"]], guards[t["task"], t["trial"]]
            assert t["passed"] is (row["reward"] == 1.0)
            assert t["counts"] == trials[r["run"], t["task"], t["trial"]]["counts"] == {
                "messages": row["n_messages"], "write_calls": guard["checked_calls"], "would_block": guard["would_block"],
                "enforced": guard["enforced"], "undecidable": guard["undecidable_gate"], "replans": guard["replans"],
                "duration_s": row["duration_s"]}


def test_failure_type_is_only_on_failed_trials(screens, trials):
    data = read("results/curated/failure_types.json")
    wanted = {(t["run"], t["task"], t["trial"]): {k: t[k] for k in ("type", "written", "label", "ambiguous")}
              for part in ("test", "excerpts") for t in data[part]["trials"]}
    listed_trials = [(r["run"], t) for r in screens["runs"]["runs"] for t in r["trials"]]
    assert {(run, t["task"], t["trial"]): t["failure_type"] for run, t in listed_trials if t["failure_type"]} == wanted and len(wanted) == 62
    assert all((t["failure_type"] is None) is t["passed"] for _, t in listed_trials)
    assert all(trials[run, t["task"], t["trial"]]["failure_type"] == t["failure_type"] for run, t in listed_trials)
    assert Counter(t["failure_type"]["label"] for _, t in listed_trials if t["failure_type"]) == {
        "정책 위반": 7, "애매한 위반": 4, "누락 (애매)": 15, "잘못된 거절: 정책 오독": 15, "잘못된 거절: 정책에 없는 제한 (애매)": 3,
        "맞는 유형 없음": 11, "인자 오류": 6, "차단 뒤 미회복": 1}
    names = {t["type"] for g in screens["results"]["failures"]["groups"] for t in g["types"]}
    assert {t["failure_type"]["type"] for run, t in listed_trials if t["failure_type"] and run in curated.FINAL} == names


def test_labels_and_fold_words_are_on_the_screens():
    data = read("results/curated/runs.json")
    for r in data["runs"]:
        assert on_screen(r["condition_label"], "results"), r["condition_label"]
        assert r["split"] == "dev" or on_screen(r["label"], "runs") or r["condition"] in "BD", r["label"]
    words = data["fold_names"]
    tools = ["get_user_details", "search_direct_flight", "get_flight_status", "calculate", "transfer_to_human_agents", "list_all_airports"]
    assert fold_name(tools, words) == "조회, 항공편 검색, 계산, 상담원 연결, 그 밖의 도구"
    assert fold_name([], words) == "대화" and fold_name(["calculate_more"], words) == "그 밖의 도구"


# ------------------------------------------------ 시행


@pytest.mark.parametrize("path", [
    "nope/trials/37/4", "d26_A_test/trials/999/0", "d26_A_test/trials/37/5", "d26_A_test/trials/37/x", "d26_A_test/trials/37/04",
    "d26_A_test/trials/1/0", "d25_focus_E/trials/20/0", "d25_B_dev/trials/1/0", "..%2F..%2Fdev/trials/37/4", "d26_A_test.json/trials/37/4"])
def test_unknown_trial_is_404(client, path):
    assert client.get(f"/v1/report/runs/{path}").status_code == 404


def test_steps_keep_every_message_call_and_decision(trials, originals):
    """단계 목록을 원본과 비교한다: 글, 호출, 결과, 판정이 빠짐없이 원문 그대로 한 번씩 나온다."""
    linked = Counter()
    for key, body in trials.items():
        sim, decisions, sha256 = originals[key]
        messages, steps = sim["messages"], body["steps"]
        assert [s["index"] for s in steps] == list(range(len(steps)))
        assert [s["message_index"] for s in steps] == sorted(s["message_index"] for s in steps)
        of = {kind: [s for s in steps if s["kind"] == kind] for kind in {s["kind"] for s in steps}}

        def got(kind):
            return [(s["message_index"], s["text"]) for s in of.get(kind, [])]

        assert got("user") == [(i, m["content"]) for i, m in enumerate(messages) if m["role"] == "user"]
        assert got("agent") == [(i, m["content"]) for i, m in enumerate(messages) if m["role"] == "assistant" and m["content"]]
        assert [(s["message_index"], s["text"], s["call_id"], s["is_error"]) for s in of.get("tool_result", [])] == [
            (i, m["content"], m["id"], m["error"]) for i, m in enumerate(messages) if m["role"] == "tool"]
        calls = [(i, {k: c[k] for k in ("id", "name", "arguments")}) for i, m in enumerate(messages) for c in m.get("tool_calls") or []]
        assert [(s["message_index"], s["call"]) for s in of.get("tool_call", [])] == calls

        # 판정은 늘 자기 호출 바로 뒤에 있고, 쓰기 호출에만 있다
        records = {d["call_id"]: d for d in decisions}
        for s in of.get("gate_decision", []):
            before, d = steps[s["index"] - 1], records.pop(s["call_id"])
            assert before["kind"] in ("tool_call", "blocked_call") and before["call"]["id"] == s["call_id"]
            assert before["call"]["name"] == d["tool_name"] and before["call"]["arguments"] == d["arguments"]
            assert (s["decision"]["would_block"], s["decision"]["enforced"], s["decision"]["withheld"]) == (d["would_block"], d["enforced"], d["withheld"])
            kept = ("gate_id", "outcome", "reason", "hint", "rule_refs", "undecidable_reason")
            assert [{k: g[k] for k in kept} for g in s["decision"]["gates"]] == [{k: g[k] for k in kept} for g in d["gate_results"]]
            assert all([f"policy.md:{n}" for n in g["policy_lines"]] == g["rule_refs"] for g in s["decision"]["gates"])
            linked[key[0]] += 1
        assert not records
        judged = {s["call_id"] for s in of.get("gate_decision", [])}
        for s in of.get("tool_call", []) + of.get("blocked_call", []):
            assert (s["call_id"] in judged) is (s["call"]["name"] in AIRLINE_WRITE_TOOLS)
        counts = body["counts"]
        assert (counts["messages"], counts["write_calls"], counts["enforced"], counts["replans"]) == (
            len(messages), len(judged), len(of.get("blocked_call", [])), len(of.get("replan", [])))
        assert (body["source"]["simulation_id"], body["source"]["sha256"]) == (sim["id"], sha256)
        assert (body["db"], body["communicate"], body["termination_reason"]) == (
            sim["reward_info"]["reward_breakdown"]["DB"], sim["reward_info"]["reward_breakdown"]["COMMUNICATE"], sim["termination_reason"])
    assert sum(linked[r] for r in curated.FINAL) == 262
    assert [linked[r] for r in ("d26_A_test", "d26_E_test", "d26_B_test")] == [93, 79, 90]


@pytest.mark.parametrize(("key", "blocked_at"), [(("d25_focus_E", "20", 12), [20]), (("d25_focus_C", "14", 1), [18, 20])])
def test_blocked_calls_come_back_before_the_next_agent_message(trials, originals, key, blocked_at):
    steps = trials[key]["steps"]
    sent = [d["message_sent"] for d in originals[key][1] if d["enforced"]]
    starts = [s["index"] for s in steps if s["kind"] == "blocked_call"]
    assert [steps[i]["message_index"] for i in starts] == blocked_at
    for i, message in zip(starts, sent, strict=True):
        assert [s["kind"] for s in steps[i:i + 5]] == ["blocked_call", "gate_decision", "block_message", "replan", "agent"]
        assert steps[i + 2]["text"] == message and steps[i + 1]["decision"]["enforced"]
        assert len({s["message_index"] for s in steps[i:i + 5]}) == 1
    assert trials[key]["origin"] == "excerpt" and trials[key]["excerpt_reason"]


def test_folds_follow_the_rule_in_every_trial(trials, originals):
    for key, body in trials.items():
        messages = originals[key][0]["messages"]
        assert [(f["from_message"], f["to_message"]) for f in body["folds"]] == expected_folds(messages), key
        for f in body["folds"]:
            inside = messages[f["from_message"]:f["to_message"] + 1]
            assert (f["messages"], f["tool_calls"]) == (len(inside), sum(len(m.get("tool_calls") or []) for m in inside)) and f["name"]
    known = {("d25_focus_E", "20", 12): [(2, 16, 15, 5)], ("d25_focus_C", "14", 1): [(2, 13, 12, 5), (21, 25, 5, 1)],
             ("d26_A_test", "37", 4): [(2, 10, 9, 4)]}
    for key, folds in known.items():
        assert [(f["from_message"], f["to_message"], f["messages"], f["tool_calls"]) for f in trials[key]["folds"]] == folds


def test_folds_never_separate_a_call_from_its_result(trials, originals):
    """접힌 구간의 안팎으로 호출과 결과가 갈리는 경계가 하나도 없다. 구간의 수도 고정해 규칙이 조용히 바뀌지 않게 한다."""
    folds = [(key, f) for key, body in trials.items() for f in body["folds"]]
    for key, f in folds:
        messages = originals[key][0]["messages"]
        after = messages[f["to_message"] + 1:][:1]
        assert messages[f["from_message"]]["role"] != "tool" and not (after and after[0]["role"] == "tool"), (key, f)
    assert (len(folds), len({key for key, _ in folds}), sum(f["messages"] for _, f in folds)) == (190, 167, 3071)


def test_featured_records_keep_their_hand_written_names(trials, screens):
    records = read("results/curated/featured.json")["records"]
    assert len(records) == 6
    for r in records:
        body = trials[r["ref"]["run"], r["ref"]["task"], r["ref"]["trial"]]
        assert (body["name"], body["caption"]) == (r["name"], r["caption"])
        assert [{k: f[k] for k in ("from_message", "to_message", "name")} for f in body["folds"]] == r["folds"]
    assert sum(b["name"] is not None for b in trials.values()) == sum(b["caption"] is not None for b in trials.values()) == 6


def test_mode_comes_from_the_condition_table(screens, trials, originals):
    wanted = {"A": ("record", None), "B": ("record", None), "C": ("enforce", "block_only"), "D": ("enforce", "with_reason"),
              "E": ("enforce", "with_hint")}
    for r in [*screens["meta"]["runs"], *screens["runs"]["runs"]]:
        assert (r["mode"], r["feedback_level"]) == wanted[r["condition"]], r["run"]
    modes = {r["run"]: (r["mode"], r["feedback_level"]) for r in screens["meta"]["runs"]}
    marks = Counter()
    for key, body in trials.items():
        assert (body["mode"], body["feedback_level"]) == modes[key[0]]
        assert {d["mode"] for d in originals[key][1]} <= {body["mode"]}
        marks[key[0], "enforced"] += body["counts"]["enforced"]
        marks[key[0], "would_block"] += body["counts"]["would_block"] - body["counts"]["enforced"]
    assert +marks == {("d26_A_test", "would_block"): 1, ("d26_B_test", "would_block"): 1, ("d25_focus_C", "enforced"): 2,
                      ("d25_focus_E", "enforced"): 1}


def test_every_undecidable_result_has_its_korean_reason(trials):
    korean = {r["original"]: r["text"] for r in read("results/curated/gates_ko.json")["undecidable_reasons"]}
    by_run, by_gate = Counter(), Counter()
    for key, body in trials.items():
        calls = 0
        for s in body["steps"]:
            gates = s["decision"]["gates"] if s["decision"] else []
            undecided = [g for g in gates if g["outcome"] == "undecidable"]
            calls += bool(undecided)
            assert all((g["undecidable_reason_ko"] is None) is (g not in undecided) for g in gates)
            for g in undecided:
                assert g["undecidable_reason_ko"] == korean[g["undecidable_reason"]]
                by_run[key[0]] += 1
                by_gate[g["gate_id"]] += 1
        assert body["counts"]["undecidable"] == calls  # 판정 불가인 게이트가 하나라도 있는 쓰기 호출의 수
    assert by_run == {"d26_A_test": 10, "d26_B_test": 6, "d26_E_test": 6}
    assert by_gate == {"cancel_eligibility": 18, "basic_economy_no_flight_change": 4}


def gate_result(gate_id="g", refs=("policy.md:110", "policy.md:117"), why=None):
    return {"gate_id": gate_id, "outcome": "undecidable", "reason": None, "hint": None, "rule_refs": list(refs), "undecidable_reason": why}


def test_gate_notes():
    assert NOTES.outcome(gate_result(why="why")).undecidable_reason_ko == "이유"
    assert NOTES.outcome(gate_result(why="malformed arguments: x")).undecidable_reason_ko == "형식"
    assert NOTES.outcome(gate_result(why="new reason")).undecidable_reason_ko is None
    assert NOTES.outcome(gate_result()).undecidable_reason_ko is None and NOTES.outcome(gate_result()).policy_lines == [110, 117]
    for bad in (gate_result(refs=["policy.md:110"]), gate_result(gate_id="unknown")):
        with pytest.raises(ReportDataError, match="정책 줄"):
            NOTES.outcome(bad)


def test_decisions_from_another_mode_are_errors():
    blocked = {"call_id": "a", "mode": "enforce", "enforced": True, "feedback_level": "block_only"}
    allowed = {**blocked, "enforced": False, "feedback_level": None}
    check_mode([blocked, allowed], "enforce", "block_only")
    for mode, level in (("record", None), ("enforce", "with_hint")):
        with pytest.raises(ReportDataError, match="모드"):
            check_mode([blocked], mode, level)


# ------------------------------------------------ 화면의 문장이 기대는 사실 (docs/design-site.md 5절 "결과에 기댄 문장")


def test_facts_behind_the_result_sentences(screens):
    route, baggage = screens["results"]["uncovered_violations"]
    assert (route["policy_line"], baggage["policy_line"]) == (111, 85)
    assert {c["condition"]: c["trials"]["value"] for c in baggage["by_condition"]} == {"A": 1, "B": 1, "E": 0}
    seen = [{(c["run"], c["task"], c["trial"]) for by in v["by_condition"] for c in by["found"]} for v in (route, baggage)]
    assert seen[1] and seen[1] <= seen[0]
    assert route["held_candidate"] and baggage["held_candidate"] and route["before_test"]["calls"]["value"] == 0
    (omission,) = [t for g in screens["results"]["failures"]["groups"] for t in g["types"] if t["type"] == "누락"]
    assert omission["ambiguous_trials"]["value"] == omission["total"]["value"] == 15


def test_facts_behind_the_trial_result_line(trials):
    assert Counter((t["passed"], t["db"], t["communicate"]) for t in trials.values()) == {
        (True, 1.0, 1.0): 240, (False, 0.0, 1.0): 61, (False, 0.0, 0.0): 1}


# ------------------------------------------------ 내보내면 안 되는 것, 바이트


def test_nothing_private_or_raw_leaks(client, screens, trials):
    for body in trials.values():
        for step in body["steps"]:
            step = {**step, "call": None}  # 호출 인자는 원문 그대로 둔다
            assert not {k for d in dicts(step) for k in d} & {"raw_data", "policy", "language_context"}
        assert not body.keys() & {"raw_data", "policy", "language_context", "simulation", "messages"}
    text = "\n".join(strings([screens, list(trials.values())]))
    assert "# Airline Agent Policy" not in text and "chatcmpl-" not in text and "system_fingerprint" not in text
    for private in (str(REPO_ROOT), REPO_ROOT.as_posix(), str(Path.home()), Path.home().as_posix()):
        assert private not in text
    assert not re.search(r"\b[A-Za-z]:\\|/home/|/Users/|\\Users\\", text)


def test_same_files_give_the_same_bytes(client):
    other = new_client(build_report(RESULTS, airline_gate_infos()))
    paths = [*(f"/v1/report/{n}" for n in SCREENS), "/v1/report/runs/d25_focus_E/trials/20/12", "/v1/report/runs/d26_A_test/trials/37/4"]
    for path in paths:
        first = client.get(path).content
        assert first == client.get(path).content == other.get(path).content
        keys = {k for d in dicts(json.loads(first)) for k in d}  # 도구 결과의 원문(예약의 created_at)은 글이라 여기 들지 않는다
        assert not {k for k in keys if k.endswith("_at") or k == "timestamp"}


@pytest.mark.parametrize("with_site", [False, True])
def test_response_sizes_are_unchanged(client, trials, tmp_path, with_site):
    """보고용 응답의 바이트 수. 빌드한 웹을 함께 내줘도 같다. 응답의 모양이나 결과 파일을 일부러 바꾼 PR만 이 값을 고친다."""
    if with_site:
        (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
        client = new_client(build_report(RESULTS, airline_gate_infos()), site_dir=tmp_path)
        assert client.get("/").status_code == 200
    sizes = {n: len(client.get(f"/v1/report/{n}").content) for n in SCREENS}
    assert sizes == {"meta": 1965, "overview": 8787, "results": 34860, "gates": 9043, "limits": 8620, "runs": 66610}
    assert sum(len(client.get(TRIAL_PATH.format(run=r, task=t, trial=n)).content) for r, t, n in trials) == 5660569


def test_key_order_is_the_model_order(screens, trials):
    for name, body in screens.items():
        assert list(body) == list(getattr(report_models, MODELS[name]).model_fields)
    body = trials["d25_focus_E", "20", 12]
    assert list(body) == list(report_models.TrialOut.model_fields)
    assert all(list(s) == list(report_models.Step.model_fields) for s in body["steps"])


def test_openapi_describes_the_seven_responses(client):
    api = client.get("/openapi.json").json()
    paths = {**{f"/v1/report/{n}": model for n, model in MODELS.items()}, TRIAL_PATH: "TrialOut"}
    assert {p for p in api["paths"] if p.startswith("/v1/report")} == set(paths)
    for path, model in paths.items():
        assert list(api["paths"][path]) == ["get"]
        ref = api["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        assert ref == f"#/components/schemas/{model}"
        assert list(api["components"]["schemas"][model]["properties"]) == list(getattr(report_models, model).model_fields)


def test_requests_do_not_read_files(client, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise AssertionError(f"요청 중에 파일을 읽었다: {self}")

    monkeypatch.setattr(ResultFiles, "read_bytes", refuse)
    for path in ("results", "runs", "runs/d26_B_test/trials/18/1"):
        assert client.get(f"/v1/report/{path}").status_code == 200


# ------------------------------------------------ 맞지 않는 자료는 시작할 때 실패한다


def test_server_without_a_report_has_no_report_routes():
    c = new_client(None)
    assert c.get("/v1/report/meta").status_code == 404 and c.get("/health").status_code == 200


def test_missing_results_and_wrong_gates_are_errors(tmp_path):
    with pytest.raises(ReportDataError, match="results/curated/runs.json") as e:
        build_report(tmp_path, airline_gate_infos())
    assert str(tmp_path) not in str(e.value)
    with pytest.raises(ReportDataError, match="gates_ko"):
        build_report(RESULTS, airline_gate_infos()[1:])
    with pytest.raises(ReportDataError):
        ResultFiles(RESULTS).read_bytes("docs/plan-summary.md")


def test_changed_record_is_an_error(tmp_path):
    """요약을 만든 뒤 실행 기록이 바뀌면 sha256이 달라 시작하지 않는다. 다른 폴더의 결과도 같은 출처 경로로 읽는다."""
    copy = tmp_path / "elsewhere"
    shutil.copytree(RESULTS, copy)
    assert build_report(copy, airline_gate_infos()).overview == build_report(RESULTS, airline_gate_infos()).overview
    path = copy / "final" / "d26_E_test" / "results.json"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ReportDataError, match="d26_E_test.*sha256"):
        build_report(copy, airline_gate_infos())


def call(id_, name="cancel_reservation"):
    return {"id": id_, "name": name, "arguments": {"reservation_id": id_}}


def record(id_, message=None, blocked=False, withheld=False, name="cancel_reservation"):
    return {"call_id": id_, "tool_name": name, "arguments": {"reservation_id": id_}, "would_block": blocked, "enforced": blocked,
            "withheld": withheld, "message_sent": message, "gate_results": []}


def blocked_message(attempts, content="sorry", tool_calls=None):
    return {"role": "assistant", "content": content, "tool_calls": tool_calls,
            "raw_data": {"tool_call_guard": {"sim_id": "s", "replans": len(attempts), "blocked_attempts": attempts}}}


def test_calls_held_back_with_a_blocked_one_are_shown():
    """한 응답의 여러 호출 가운데 하나가 막히면 나머지도 실행되지 않는다. 결과 기록에는 없는 모양이라 만든 자료로 본다."""
    attempt = {"attempt": 0, "tool_calls": [call("a"), call("b"), call("c", "get_user_details")],
               "tool_results": [{"id": "a", "content": "blocked"}, {"id": "b", "content": "not run"}, {"id": "c", "content": "not run"}]}
    again = {"attempt": 1, "tool_calls": [call("d")], "tool_results": [{"id": "d", "content": "blocked"}]}
    messages = [{"role": "user", "content": "hi"}, blocked_message([attempt, again], None, [call("e")]),
                {"role": "tool", "id": "e", "content": "done", "error": False}]
    steps = build_steps(messages, [record("a", "blocked", blocked=True), record("b", withheld=True), record("d", "blocked", blocked=True), record("e")], NOTES)
    assert [s.kind for s in steps] == [
        "user", "blocked_call", "gate_decision", "block_message", "blocked_call", "gate_decision", "block_message", "blocked_call",
        "block_message", "replan", "blocked_call", "gate_decision", "block_message", "replan", "tool_call", "gate_decision", "tool_result"]
    assert build_folds(messages, steps, read("results/curated/runs.json")["fold_names"]) == []


def say(role, content="x", *calls):
    return {"role": role, "content": content, "tool_calls": list(calls) or None, "id": "t", "error": False}


def test_fold_edges_move_off_tool_results():
    """쓰기 뒤에 글 없이 조회가 이어지면 글로 답한 메시지까지 편다. 쓰기 3개 앞이 도구 결과이면 그것도 접는다."""
    words = read("results/curated/runs.json")["fold_names"]
    look = [say("assistant", None, call("r", "get_user_details")), say("tool"), say("tool")]
    messages = [say("assistant"), say("user"), *look, say("assistant"), say("user"), say("assistant", None, call("w")), say("tool"),
                say("assistant", None, call("s", "search_direct_flight")), say("tool"), say("assistant"), say("user"), say("assistant"), say("user")]
    folds = build_folds(messages, build_steps(messages, [record("w")], NOTES), words)
    assert [(f.from_message, f.to_message, f.name) for f in folds] == [(2, 4, "조회"), (12, 14, "대화")]


def test_mismatched_decisions_are_errors():
    attempt = {"attempt": 0, "tool_calls": [call("a")], "tool_results": [{"id": "a", "content": "blocked"}]}
    with pytest.raises(ReportDataError, match="차단 문장"):
        build_steps([blocked_message([attempt])], [record("a", "other", blocked=True)], NOTES)
    with pytest.raises(ReportDataError, match="이어지지 않는"):
        build_steps([{"role": "user", "content": "hi"}], [record("z")], NOTES)
    with pytest.raises(ReportDataError, match="다르다"):
        build_steps([blocked_message([], None, [call("a")])], [record("a", name="book_reservation")], NOTES)


def test_results_dir_is_a_setting(tmp_path):
    base = {"state_snapshot": "db.json"}
    (tmp_path / "a.json").write_text(json.dumps(base), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({**base, "results_dir": "other"}), encoding="utf-8")
    (tmp_path / "c.json").write_text(json.dumps({**base, "result_dir": "other"}), encoding="utf-8")
    assert load_settings(tmp_path / "a.json").results_dir == RESULTS
    assert load_settings(tmp_path / "b.json").results_dir == Path("other")
    with pytest.raises(ServerConfigError):
        load_settings(tmp_path / "c.json")


def test_translated_texts_are_the_curated_ones(trials):
    """옮긴 글은 results/curated/translations.json에서만 온다. 돌려준 글의 한국어는 보낸 만큼만 옮긴다."""
    data = read("results/curated/translations.json")
    texts = {t["en"]: t["ko"] for t in data["gate_texts"]}
    messages = {(m["run"], m["task"], m["trial"], m["message_index"]): m["ko"] for m in data["messages"]}
    shown, notices = {}, {}
    for key, body in trials.items():
        for s in body["steps"]:
            if s["kind"] in ("user", "agent"):
                if s["text_ko"] is not None:
                    shown[*key, s["message_index"]] = s["text_ko"]
            elif s["kind"] == "block_message":
                notices.setdefault(key, []).append(s["text_ko"])
            else:
                assert s["text_ko"] is None
            for g in s["decision"]["gates"] if s["decision"] else []:
                assert (g["reason_ko"], g["hint_ko"]) == tuple(texts[g[k]] if g[k] else None for k in ("reason", "hint"))
    assert shown == messages
    header, = (t["ko"] for t in data["gate_texts"] if t["kind"] == "header")
    reason, hint = (next(t["ko"] for t in data["gate_texts"] if t["kind"] == k and "certificate_4856383" in t["en"] or t["kind"] == k == "hint")
                    for k in ("reason", "hint"))
    assert notices == {("d25_focus_C", "14", 1): [header, header],
                       ("d25_focus_E", "20", 12): [f"{header}\n\n**이유** {reason}\n\n**고치는 법** {hint}"]}


def test_translated_says_what_has_korean(trials, screens):
    featured = {tuple(f["ref"].values()) for f in screens["runs"]["featured"]}
    for key, body in trials.items():
        gates = [g for s in body["steps"] if s["decision"] for g in s["decision"]["gates"]]
        told = any(s["kind"] == "block_message" for s in body["steps"]) or any(g[k] for g in gates for k in ("reason", "hint", "undecidable_reason"))
        assert body["translated"] == ("conversation" if key in featured else "gate_texts" if told else "none")
    assert Counter(b["translated"] for b in trials.values()) == {"conversation": 6, "gate_texts": 22, "none": 274}


def test_sent_text_in_korean_has_only_what_was_sent():
    notes = GateNotes(policy_lines={"g": (110, 117)}, reasons_ko={}, malformed_prefix="m", malformed_ko="형식",
                      texts_ko={"Blocked.": "막음", "Why.": "이유 글", "Fix.": "고침 글"}, labels={"reason": "R", "hint": "H"})

    def gate(outcome="block", reason="Why.", hint="Fix."):
        return notes.outcome({**gate_result(), "outcome": outcome, "reason": reason, "hint": hint})

    assert notes.message_ko("Blocked.", [gate()]) == "막음"
    assert notes.message_ko("Blocked.\n- Reason: Why.", [gate()]) == "막음\n\n**R** 이유 글"
    assert notes.message_ko("Blocked.\n- Reason: Why.\n  How to fix: Fix.", [gate("allow"), gate()]) == "막음\n\n**R** 이유 글\n\n**H** 고침 글"
    assert notes.message_ko("Blocked.\n- Reason: New.", [gate(reason="New.")]) is None  # 옮긴 글이 없으면 섞어 쓰지 않는다
    assert notes.message_ko("Other.", []) is None


def test_translation_of_another_text_is_an_error(tmp_path):
    shutil.copytree(RESULTS, tmp_path / "results")
    path = tmp_path / "results" / "curated" / "translations.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["messages"][0]["source_sha256"] = "0" * 64
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ReportDataError, match="다른 원문"):
        build_report(tmp_path / "results", airline_gate_infos())
