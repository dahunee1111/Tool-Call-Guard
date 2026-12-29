"""results/curated/, results/excerpts/, results/checks/의 배선 확인 요약을 검사한다 (모델 호출 없음).

세 가지를 본다: 다시 만들면 같은 바이트인지, 옮겨 적은 값이 문서와 같은지, 커밋하면 안 되는 것이 섞이지 않았는지.
"""

import copy
import hashlib
import html
import json
import os
import re
import subprocess
import sys
from collections import Counter

import pytest

from eval import curated, curated_text, raw_extracts, uncovered
from eval.results_table import ResultsTableError, build_table
from eval.splits import REPO_ROOT, split_of
from tool_call_guard.airline.gates import ALL_GATES

NAMES = ("gold_replay", "gate_totals", "costs", "uncovered_violations", "builtin_reference", "precision", "failure_types",
         "measurement", "expectations", "limits", "gates_ko", "featured", "runs", "translations")
TRANSCRIBED = {"precision", "failure_types", "measurement", "expectations", "limits", "gates_ko", "featured", "runs", "translations"}
EXCERPT_FILES = {(r, t, n): REPO_ROOT / "results" / "excerpts" / f"{r}_{t}_{n}.json" for r, t, n, _ in raw_extracts.EXCERPTS}
CHECK_FILES = {r: REPO_ROOT / "results" / "checks" / f"{r}.json" for r in curated.WIRING}
CURATED_FILES = [curated.OUT_DIR / f"{n}.json" for n in NAMES]
COMMITTED = [*CURATED_FILES, *CHECK_FILES.values(), *EXCERPT_FILES.values()]
REBUILD = f"다르다. 일부러 바꾼 것이면 다시 만든다: {curated.COMMAND}"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load(name):
    return read(curated.OUT_DIR / f"{name}.json")


def walk(node):
    yield node
    for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from walk(child)


# ------------------------------------------------ 바이트


def test_rebuilding_gives_the_committed_bytes():
    built = curated.build()
    assert set(built) == {f"{n}.json" for n in NAMES} == {p.name for p in curated.OUT_DIR.iterdir()}
    different = [n for n, data in built.items() if (curated.OUT_DIR / n).read_bytes() != data]
    assert not different, REBUILD


def test_a_second_build_in_another_process_gives_the_same_bytes():
    """문자열 해시의 씨앗을 바꿔 집합의 순서에 기대는 곳이 없는지도 본다."""
    env = {**os.environ, "PYTHONHASHSEED": "12345", "PYTHONUTF8": "1"}
    done = subprocess.run([sys.executable, "-m", "eval.curated", "--check"], cwd=REPO_ROOT, env=env, capture_output=True,
                          text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.skipif(not raw_extracts.raw_available(), reason="커밋하지 않는 실행 원본이 없다 (사용자 PC에만 있다)")
def test_extracts_match_the_raw_records():
    assert [p.name for p, data in raw_extracts.build().items() if p.read_bytes() != data] == []


@pytest.mark.parametrize("path", COMMITTED, ids=lambda p: p.name)
def test_file_format(path):
    raw = path.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"}\n") and not raw.startswith(b"\xef\xbb\xbf")
    assert raw == curated.dumps(json.loads(raw))


def test_git_keeps_the_bytes():
    paths = [p.relative_to(REPO_ROOT).as_posix() for p in COMMITTED]
    out = subprocess.run(["git", "check-attr", "text", "--", *paths], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.count(": text: unset") == len(paths)


@pytest.mark.parametrize("name", NAMES)
def test_header(name):
    data = load(name)
    assert data["kind"] == ("transcribed" if name in TRANSCRIBED else "computed")
    assert data["command"] == curated.COMMAND and data["inputs"]["files"]
    for f in data["inputs"]["files"]:
        assert f["sha256"] == curated.input_sha256(REPO_ROOT, f["file"]), f"{f['file']}가 바뀌었다. {REBUILD}"
    for s in data["scopes"]:
        assert (s["name"], tuple(s["runs"])) == curated.SCOPES[s["id"]] and s["n_runs"] == len(s["runs"])
    assert not {"created_at", "our_commit"} & {k for n in walk(data) if isinstance(n, dict) for k in n}


def test_scopes_are_what_they_say():
    """실행의 범위 셋(22, 10, 4)을 요약 파일의 값으로 확인한다."""
    summaries = {r: read(REPO_ROOT / curated.summary_path(r)) for r in curated.PAID}
    assert (len(curated.PAID), len(curated.MEASURED), len(curated.GUARDED_DEV)) == (22, 10, 4)
    assert all(s["run_name"] == r for r, s in summaries.items())
    on_disk = {p.stem for d in ("dev", "final") for p in (REPO_ROOT / "results" / d).glob("*.json")}
    assert on_disk | set(curated.WIRING) == set(curated.PAID)
    assert {r for r, s in summaries.items() if s["measurement"] is False} == set(curated.WIRING)
    guarded = {r for r in curated.MEASURED if summaries[r]["condition"] in "CDE" and r not in curated.FINAL}
    assert guarded == set(curated.GUARDED_DEV)
    assert [s["runs"] for s in load("costs")["scopes"]] == [list(curated.PAID)]
    assert [s["runs"] for s in load("gate_totals")["scopes"]] == [list(curated.MEASURED)]
    assert load("failure_types")["guarded_dev"]["by_run"].keys() == set(curated.GUARDED_DEV)


# ------------------------------------------------ 커밋하면 안 되는 것

# 계정 이름만으로 찾지 않는다. 대화의 낱말("Mastercard")에 걸린다.
PATHS = re.compile(r"[\\/]Users[\\/]+\w|/home/\w|(?<![A-Za-z])[A-Za-z]:[\\/]+\w|/mnt/[a-z]/", re.IGNORECASE)
KEYS = re.compile(r"sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")


def private_parts(content):
    found = [m.group() for pattern in (PATHS, KEYS) for m in pattern.finditer(content)]
    root = str(REPO_ROOT)
    return found + [r for r in {root, root.replace("\\", "/"), root.replace("\\", "\\\\")} if r in content]


@pytest.mark.parametrize("path", COMMITTED, ids=lambda p: p.name)
def test_no_local_path_or_key(path):
    assert private_parts(path.read_text(encoding="utf-8")) == []


def test_the_search_finds_paths_and_keys_but_not_words():
    for bad in (r"C:\\Users\\someone\\x", r"C:\Users\someone", "/home/someone/x", "d:/work/x", "/mnt/c/x", "/Users/someone",
                "sk-ant-api03-" + "a" * 20, str(REPO_ROOT / "x")):
        assert private_parts(f'"{bad}"'), bad
    for fine in ("Mastercard", "the master card works", "https://example.com/x", "economy: 1/2", "task-specific", "12:30/13:00"):
        assert private_parts(f'"{fine}"') == [], fine


def test_only_the_two_excerpts_are_committed():
    assert set((REPO_ROOT / "results" / "excerpts").iterdir()) == set(EXCERPT_FILES.values())
    assert list(EXCERPT_FILES) == [("d25_focus_E", "20", 12), ("d25_focus_C", "14", 1)]


# ------------------------------------------------ 발췌와 배선 확인 요약


@pytest.mark.parametrize(("ref", "n_decisions", "n_messages", "reward"), [
    (("d25_focus_E", "20", 12), 2, 28, 1.0), (("d25_focus_C", "14", 1), 3, 26, 0.0)], ids=lambda v: str(v))
def test_excerpt(ref, n_decisions, n_messages, reward):
    e = read(EXCERPT_FILES[ref])
    run, task, trial = ref
    summary = read(REPO_ROOT / curated.summary_path(run))
    sim = e["simulation"]
    assert e["source"] == {"file": summary["source_file"], "sha256": summary["source_sha256"], "pointer": e["source"]["pointer"]}
    assert (e["run"], e["task"], e["trial"]) == ref == (run, str(sim["task_id"]), sim["trial"]) and e["reason"]
    assert split_of([task]) == "train"
    (row,) = [t for t in summary["trials"] if (t["task_id"], t["trial"]) == (task, trial)]
    assert len(sim["messages"]) == n_messages == row["n_messages"]
    assert sim["reward_info"]["reward"] == reward == row["reward"]
    (guard,) = [t for t in summary["guard"]["per_trial"] if (t["task_id"], t["trial"]) == (task, trial)]
    assert len(e["decisions"]) == n_decisions == guard["checked_calls"]
    assert sum(d["enforced"] for d in e["decisions"]) == guard["enforced"]
    assert {d["sim_id"] for d in e["decisions"]} == {raw_extracts.sim_id(sim)}


def test_wiring_summaries_are_complete_and_rejected_by_the_results_table():
    summaries = {r: read(p) for r, p in CHECK_FILES.items()}
    logs = [s["call_costs"]["log"] for s in summaries.values()]
    assert [log["calls"] for log in logs] == [9, 15, 60, 150]
    assert round(sum(log["cost_usd"] for log in logs), 4) == 0.4784
    measured = read(REPO_ROOT / curated.summary_path("d24_s4_A_dev"))
    assert measured.keys() - summaries["wiring_d25_E_block"].keys() == {"created_at", "our_commit"}
    for run, s in summaries.items():
        with pytest.raises(ResultsTableError, match="측정 실행이 아니다"):
            build_table({"A": measured, run: s}, baseline="A")


# ------------------------------------------------ 계산한 값 (정해진 값, 다른 길로 센 값)


def test_gold_replay_blocks_nothing():
    data = load("gold_replay")
    assert (data["total"]["blocked"], data["total"]["write_calls"], data["total"]["undecidable"]) == (0, 49, 4)
    assert {k: v["write_calls"] for k, v in data["splits"].items()} == {"dev": 26, "test": 23}
    assert data["gate_set_fingerprint"] == read(REPO_ROOT / curated.summary_path("d26_E_test"))["gate_set_fingerprint"]


def test_gate_totals():
    total = load("gate_totals")["total"]
    assert (total["would_block"], total["undecidable"], total["write_calls"]) == (96, 42, 1165)
    assert (total["blocking_gates"], total["blocked_task_ids"]) == (3, ["1", "9", "14", "20", "23", "37"])
    assert set(total["gates"]) == {g.gate_id for g in ALL_GATES}
    precision = load("precision")["gates"]
    assert {g: c["would_block"] for g, c in total["gates"].items() if c["would_block"]} == precision


def test_costs():
    data = load("costs")
    assert (data["total"]["runs"], data["total"]["calls"], round(data["total"]["cost_usd"], 4)) == (22, 20335, 60.7073)
    log = (REPO_ROOT / "docs" / "experiment-log.md").read_text(encoding="utf-8")
    assert "$60.7073" in log and "$0.4784" in (REPO_ROOT / "docs" / "design-site.md").read_text(encoding="utf-8")


def test_uncovered_violations_match_the_taxonomy():
    route, baggage = load("uncovered_violations")["violations"]
    assert (route["policy_line"], route["calls"], route["checked_calls"], route["trials"]) == (111, 6, 160, 5)
    assert (baggage["policy_line"], baggage["calls"], baggage["checked_calls"], baggage["trials"]) == (85, 2, 72, 2)
    seen = {(c["run"], c["task"], c["trial"]) for v in (route, baggage) for run in v["by_condition"] for c in run["list"]}
    assert load("uncovered_violations")["total"] == {"trials": len(seen)} == {"trials": 5}
    before = [v["before_test"] for v in (route, baggage)]
    assert [(b["calls"], b["checked_calls"], b["recomputed_in_ci"]) for b in before] == [(0, 103, False), (3, 441, False)]
    rows = {r[0].split()[0]: r for r in table("게이트가 놓친 위반 (시험 집합)")}
    for v, named in ((route, "5개: A trial 4 [16], E trial 1 [18], B trial 0 [14], 1 [16][20], 4 [20]"),
                     (baggage, "2개: A trial 4 [18], B trial 4 [22]")):
        row = rows[str(v["policy_line"])]
        assert (row[2], row[3]) == (str(v["calls"]), named)
        messages = Counter(int(n) for n in re.findall(r"\[(\d+)\]", named))
        assert Counter(c["message_index"] for run in v["by_condition"] for c in run["list"]) == messages
        assert f"A {v['by_condition'][0]['checked_calls']}, E {v['by_condition'][2]['checked_calls']}, " \
               f"B {v['by_condition'][1]['checked_calls']}" in section("게이트가 놓친 위반 (시험 집합)")


def _call(tool, before, **arguments):
    return uncovered.ExecutedCall("0", 0, 0, tool, arguments, before)


FLIGHTS = {"AB": ("A", "B"), "BA": ("B", "A"), "AC": ("A", "C"), "CA": ("C", "A"), "CB": ("C", "B"), "BC": ("B", "C")}
DB = {"flights": {k: {"origin": o, "destination": d} for k, (o, d) in FLIGHTS.items()},
      "users": {"u": {"membership": "silver"}}}


@pytest.mark.parametrize(("kind", "flights", "violates"), [
    ("one_way", ["AB"], False), ("one_way", ["AC", "CB"], False), ("one_way", ["AC"], True), ("one_way", ["CB"], True),
    ("one_way", ["ab"], False),
    ("round_trip", ["AB", "BA"], False), ("round_trip", ["AC", "CB", "BC", "CA"], False), ("round_trip", ["AC", "CA"], True),
    ("round_trip", ["AB"], True)])
def test_route_rule(kind, flights, violates):
    old = [{"origin": "A", "destination": "B"}] + ([{"origin": "B", "destination": "A"}] if kind == "round_trip" else [])
    before = {"origin": "A", "destination": "B", "flight_type": kind, "flights": old}
    call = _call(uncovered.UPDATE_FLIGHTS, before, flights=[{"flight_number": f} for f in flights])
    assert uncovered.changes_route(call, DB) is violates


@pytest.mark.parametrize(("total", "nonfree", "violates"), [
    (4, 0, False), (4, 2, False), (4, 3, True), (5, 0, True), (5, 1, False), (0, 0, False), (1, 1, True)])
def test_baggage_rule(total, nonfree, violates):
    """silver 회원의 economy는 1인당 2개, 승객 2명: 합산하면 4개, 한 명에게 몰리면 2개까지 무료다."""
    booking = {"user_id": "u", "cabin": "economy", "passengers": [{}, {}]}
    call = _call(uncovered.UPDATE_BAGGAGES, booking, total_baggages=total, nonfree_baggages=nonfree)
    assert uncovered.baggage_rule(call, DB) == (violates, 89)


def test_free_bags_match_the_policy():
    lines = (uncovered.AIRLINE / "policy.md").read_text(encoding="utf-8").splitlines()
    assert "without changing the origin, destination, and trip type" in lines[110]
    for cabins in uncovered.FREE_BAGS.values():
        for cabin, (free, line) in cabins.items():
            assert re.match(rf"\s*- {free} free checked bags? for each {cabin.replace('_', ' ')} passenger", lines[line - 1])
    for member, first in (("regular", 83), ("silver", 87), ("gold", 91)):
        assert f"is a {member} member" in lines[first - 1]


def test_later_calls_see_the_earlier_changes():
    """앞에서 바뀐 예약으로 판정하고, 오류가 난 호출은 세지 않는다."""
    def assistant(cid, tool, **a):
        return {"role": "assistant", "tool_calls": [{"id": cid, "name": tool, "arguments": {"reservation_id": "R", **a}}]}

    db = {"reservations": {"R": {"reservation_id": "R", "cabin": "economy"}}}
    sim = {"task_id": "0", "trial": 0, "messages": [
        assistant("1", uncovered.UPDATE_FLIGHTS), {"role": "tool", "id": "1", "error": False,
                                                   "content": json.dumps({"reservation_id": "R", "cabin": "business"})},
        assistant("2", uncovered.UPDATE_FLIGHTS), {"role": "tool", "id": "2", "error": True, "content": "Error"},
        assistant("3", uncovered.UPDATE_BAGGAGES), {"role": "tool", "id": "3", "error": False,
                                                    "content": json.dumps({"reservation_id": "R", "cabin": "business"})}]}
    calls = list(uncovered.executed_writes(sim, db))
    assert [(c.message, c.before["cabin"]) for c in calls] == [(0, "economy"), (4, "business")]


def test_builtin_reference():
    data = load("builtin_reference")
    assert (data["builtin"]["passed"], data["builtin"]["total"]) == (27, 30)
    assert [r["passed"] for r in data["baseline"]["rounds"]] == [27, 25, 23, 26, 26, 24, 26, 27, 25, 26]
    assert (data["baseline"]["min"], data["baseline"]["max"]) == (23, 27)


# ------------------------------------------------ 옮겨 적은 값과 문서


def section(title, doc=curated_text.TAXONOMY):
    """'## 제목'부터 같거나 높은 수준의 다음 제목까지."""
    lines = (REPO_ROOT / doc).read_text(encoding="utf-8").splitlines()
    (start,) = [i for i, line in enumerate(lines) if re.fullmatch(rf"#+ {re.escape(title)}", line)]
    level = len(lines[start].split()[0])
    end = next((i for i in range(start + 1, len(lines)) if re.match(rf"#{{1,{level}}} ", lines[i])), len(lines))
    return "\n".join(lines[start + 1:end])


def table(title, header=False):
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in section(title).splitlines()
            if line.startswith("|")]
    return rows if header else rows[2:]


def test_precision_matches_the_three_tables():
    data = load("precision")
    assert (data["correct"], data["wrong"], data["ambiguous"], data["total"]) == (96, 0, 0, 96)
    seen_runs = []
    for s in data["sections"]:
        header, _, *rows = table(s["source"]["section"], header=True)
        gate, verdict = header.index("게이트"), header.index("판정")
        count = header.index("호출 수") if "호출 수" in header else None
        gates, verdicts = Counter(), Counter()
        for r in rows:
            n = 1 if count is None else int(r[count])
            gates[r[gate].strip("`")] += n
            verdicts[r[verdict]] += n
        assert dict(gates) == s["gates"] and dict(verdicts) == {"옳음": s["correct"]}
        assert f"**합계: 옳음 {s['correct']}, 틀림 {s['wrong']}, 애매 {s['ambiguous']}.**" in section(s["source"]["section"])
        for run in s["runs"]:
            seen_runs.append(run)
        assert s["total"] == sum(load("gate_totals")["by_run"][r]["would_block"] for r in s["runs"])
    assert sorted(seen_runs) == sorted(curated.MEASURED)


COLUMNS = {"A 시험": "A", "E 시험": "E", "B 시험": "B", "E 개발": "d25_E_dev", "집중 C": "d25_focus_C", "집중 D": "d25_focus_D",
           "집중 E": "d25_focus_E"}


@pytest.mark.parametrize("part", ["test", "guarded_dev"])
def test_failure_types_match_the_table(part):
    data = load("failure_types")[part]
    header, _, *rows = table(data["source"]["section"], header=True)
    written = {t["type"]: t["counts"] for g in data["groups"] for t in g["types"]}
    used = {COLUMNS[h]: i for i, h in enumerate(header) if h in COLUMNS}
    for row in rows:
        counts = {k: int(row[i] or 0) for k, i in used.items()}
        if row[0] == "합계":
            assert counts == data["by_condition" if part == "test" else "by_run"]
            assert sum(counts.values()) == data["total"]
        else:  # 0개인 유형과 B 개발에만 있는 유형은 뺐다
            assert written.pop(row[0], dict.fromkeys(used, 0)) == counts, row[0]
    assert not written
    for g in data["groups"]:
        assert g["total"] == sum(t["total"] for t in g["types"]) == sum(sum(t["counts"].values()) for t in g["types"])


def test_failure_numbers():
    data = load("failure_types")
    test, dev = data["test"], data["guarded_dev"]
    assert (test["total"], test["by_condition"]) == (61, {"A": 21, "E": 19, "B": 21})
    assert {g["name"]: g["total"] for g in test["groups"]} == {
        "잘못된 거절": 18, "누락": 15, "맞는 유형 없음": 11, "정책 위반": 7, "인자 오류": 6, "애매한 위반": 4}
    assert (dev["total"], dev["not_judged_by_gates"]) == (55, 52)
    assert (dev["groups"][0]["name"], [t["total"] for t in dev["groups"][0]["types"]]) == ("잘못된 거절", [3, 26, 2])
    # 게이트가 다루는 위반 2개는 시험 집합에서 막았을 호출이 있던 시행이다
    assert "취소 2개(과제 37, 게이트가 막았을 호출)" in section(test["source"]["section"])
    assert test["covered_by_gates"] == load("gate_totals")["by_group"]["test"]["would_block"] == 2


def test_failure_type_of_each_trial():
    data = load("failure_types")
    labels = {"A 시험": "d26_A_test", "E 시험": "d26_E_test", "B 시험": "d26_B_test"}
    from_doc = {(labels[r[0]], r[1], int(r[2])): r[5] for r in table(data["test"]["trials_source"]["section"]) if r[0] in labels}
    listed = {(t["run"], t["task"], t["trial"]): t["written"] for t in data["test"]["trials"]}
    assert listed == from_doc and len(listed) == len(data["test"]["trials"]) == 61
    failed = {(r, t["task_id"], t["trial"]) for r in curated.FINAL
              for t in read(REPO_ROOT / curated.summary_path(r))["trials"] if t["reward"] != 1.0}
    assert set(listed) == failed
    (excerpt,) = data["excerpts"]["trials"]
    (row,) = [r for r in table(data["excerpts"]["source"]["section"]) if r[:3] == ["집중 C", "14", "1"]]
    assert excerpt == {"run": "d25_focus_C", "task": "14", "trial": 1, "type": row[5], "written": row[5], "label": row[5], "ambiguous": False}


def test_failed_trials_add_up_to_the_summary_table():
    """시행의 type으로 묶음을 찾을 수 있고, 유형과 조건으로 센 수가 문서의 요약 표와 같다."""
    test = load("failure_types")["test"]
    header, _, *rows = table(test["source"]["section"], header=True)
    runs = {"d26_A_test": "A 시험", "d26_E_test": "E 시험", "d26_B_test": "B 시험"}
    counted = Counter((t["type"], runs[t["run"]]) for t in test["trials"])
    in_doc = {(r[0], h): int(r[header.index(h)] or 0) for r in rows if r[0] != "합계" for h in runs.values()}
    assert counted == Counter({k: n for k, n in in_doc.items() if n})
    types = {t["type"]: t for g in test["groups"] for t in g["types"]}
    assert {t["type"] for t in test["trials"]} == set(types)
    for t in test["trials"]:
        assert t["written"] in (t["type"], t["type"] + " (애매)") and t["ambiguous"] is t["written"].endswith("(애매)")
    for name, t in types.items():
        assert t["ambiguous_trials"] == sum(x["ambiguous"] for x in test["trials"] if x["type"] == name)


def test_every_omission_in_the_test_set_is_ambiguous():
    data = load("failure_types")
    omissions = [t for t in data["test"]["trials"] if t["type"] == "누락"]
    by_task = Counter(t["task"] for t in omissions)
    assert f"누락 {len(omissions)}개는 모두 애매로 둔 것이다 (과제 32의 {by_task['32']}개, 과제 44의 {by_task['44']}개, " \
           f"과제 29의 {by_task['29']}개)" in section(data["test"]["source"]["section"])
    assert all(t["ambiguous"] for t in omissions) and sum(by_task.values()) == by_task["32"] + by_task["44"] + by_task["29"]
    (kind,) = [t for g in data["test"]["groups"] for t in g["types"] if t["type"] == "누락"]
    assert kind["ambiguous_trials"] == kind["total"] == 15
    # 시행 목록이 없는 쪽에는 애매 여부를 적지 않는다
    assert not any("ambiguous" in key for n in walk(data["guarded_dev"]) if isinstance(n, dict) for key in n)


def test_failure_labels_are_the_group_names_on_the_result_screen():
    """이름을 바꿔 쓰는 유형은 결과 화면의 묶음 이름과 같다. 나머지는 분류표의 표기 그대로다."""
    test = load("failure_types")["test"]
    groups = {t["type"]: g["name"] for g in test["groups"] for t in g["types"]}
    for t in test["trials"]:
        renamed = t["type"].startswith("무음 정책 위반")
        assert t["label"] == (groups[t["type"]] if renamed else t["written"])


@pytest.mark.parametrize(("written", "row", "label", "ambiguous"), [
    ("누락", "누락", "누락", False), ("누락 (애매)", "누락", "누락 (애매)", True), ("무음 정책 위반", "무음 정책 위반", "정책 위반", False),
    ("무음 정책 위반 (애매)", "무음 정책 위반 (애매)", "애매한 위반", True)])
def test_written_type_to_table_row(written, row, label, ambiguous):
    found = curated.failure_type(written, curated_text.TEST_FAILURE_COUNTS)
    assert found == {"type": row, "written": written, "label": label, "ambiguous": ambiguous}


def test_unknown_failure_type_is_an_error():
    with pytest.raises(curated.CuratedError):
        curated.failure_type("순서 오류 (애매)", curated_text.TEST_FAILURE_COUNTS)


def test_measurement_and_expectations_match_the_freeze_document():
    data = load("measurement")
    for key in ("measured_code_tag", "bootstrap_unit"):
        assert data[key]["value"] in section(data[key]["source"]["section"], curated_text.FREEZE)
    expected = load("expectations")
    lines = [line[2:] for line in section(expected["source"]["section"], curated_text.FREEZE).splitlines() if line.startswith("- ")]
    assert [i["original"] for i in expected["items"]] == lines[:2]
    assert [i["held"] for i in expected["items"]] == [True, True]


# ------------------------------------------------ 글과 자리


def numbers():
    return [n for name in NAMES for n in walk(load(name)) if isinstance(n, dict) and {"value", "format", "source"} <= n.keys()]


def shown(n):
    v = n["value"]
    return {"int": f"{v:,}", "usd_int": f"${v:,.0f}", "pp_int": f"{v * 100:.0f}", "pp_signed": f"{v * 100:+.1f}"}[n["format"]]


def filled(t):
    return t["text"].format(**{k: shown(n) for k, n in t["numbers"].items()})


def screen(name):
    page = (REPO_ROOT / "docs" / "design-reference" / "screens" / f"{name}.html").read_text(encoding="utf-8")
    page = re.sub(r"(?s)<(script|style)\b.*?</\1>", "", page)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", page)))


def on_screen(sentence, name):
    return re.sub(r"\s+", "", sentence) in screen(name)


def test_every_pointer_gives_the_written_value():
    found = numbers()
    assert len(found) >= 30
    for n in found:
        assert curated.at_pointer(read(REPO_ROOT / n["source"]["file"]), n["source"]["pointer"]) == n["value"], n


def test_every_slot_is_filled_and_no_result_number_is_typed_in():
    texts = [t for name in NAMES for t in walk(load(name)) if isinstance(t, dict) and {"text", "numbers"} <= t.keys()]
    assert texts
    policy_or_name = ["증서는 1장", "증서 1장, 신용카드 1장, 기프트카드 3장", "Haiku 5.5", "과제 31", "과제 29", "111줄", "τ²", "0을 포함"]
    for t in texts:
        assert set(re.findall(r"\{(\w+)\}", t["text"])) == set(t["numbers"]), t["text"]
        rest = re.sub(r"\{\w+\}", "", t["text"])
        for allowed in policy_or_name:
            rest = rest.replace(allowed, "")
        assert not re.search(r"\d", rest), t["text"]


def test_limits_match_the_screen_and_the_document():
    data = load("limits")
    numbered = {m for m in re.findall(r"(?m)^## (\d+)\.", (REPO_ROOT / curated_text.LIMITATIONS).read_text(encoding="utf-8"))}
    for g in data["groups"]:
        assert on_screen(g["title"], "limits")
        for i in g["items"]:
            assert on_screen(filled(i["title"]), "limits") and on_screen(filled(i["body"]), "limits"), i["id"]
            assert set(i["source"]["sections"]) <= numbered
    width = data["derived"]["test_e_vs_a_width"]
    low, high = (curated.at_pointer(read(REPO_ROOT / s["file"]), s["pointer"]) for s in (width["low"], width["high"]))
    assert width["value"] == pytest.approx(high - low) == pytest.approx(0.14)


def test_expectations_and_example_match_the_screens():
    for i in load("expectations")["items"]:
        assert on_screen(i["expectation"], "results") and on_screen(filled(i["result"]), "results")
    example = load("featured")["example"]
    for t in [*(line for c in example["calls"] for line in c["lines"]), example["notice"]["reason"], example["notice"]["fix"]]:
        assert on_screen(filled(t), "home"), t["text"]


def test_pointers_name_the_condition_the_sentence_is_about():
    """순번으로 가리킨 포인터가 다른 조건의 줄이 아닌지 본다."""
    main, focus, recovery = (read(REPO_ROOT / p) for p in (curated_text.TEST_TABLE, curated_text.FOCUS_RECOVERY,
                                                          curated_text.TEST_RECOVERY))
    first = main["comparisons"][0]
    assert (first["compare"], first["baseline"], first["metric"]) == ("E", "A", "final")
    assert [r["condition"] for r in recovery["runs"]] == ["B", "E", "A"] and focus["runs"][2]["condition"] == "E"
    data = load("failure_types")
    assert data["test"]["groups"][2]["name"] == "맞는 유형 없음" and data["guarded_dev"]["groups"][0]["name"] == "잘못된 거절"
    violations = load("uncovered_violations")["violations"]
    assert violations[0]["policy_line"] == 111 and violations[0]["by_condition"][2]["condition"] == "E"


def test_gates_ko_covers_every_gate_and_every_reason():
    data = load("gates_ko")
    assert [g["gate_id"] for g in data["gates"]] == sorted(g.gate_id for g in ALL_GATES) and len(data["gates"]) == 7
    assert [g["number"] for g in data["gates"]] == [f"G{n}" for n in range(1, 8)]
    for g in data["gates"]:
        assert on_screen(g["number"] + g["gate_id"], "gates") and on_screen(g["blocks_when"], "gates")
    code = "".join(p.read_text(encoding="utf-8") for p in (REPO_ROOT / "src/tool_call_guard/airline/gates").glob("*.py"))
    reasons = {r["original"]: r["text"] for r in data["undecidable_reasons"]}
    assert set(re.findall(r'why="([^"]+)"', code)) == set(reasons)
    assert f'"{data["malformed_arguments"]["prefix"]}' in code
    recorded = {g["undecidable_reason"] for r in curated.FINAL
                for line in (REPO_ROOT / f"results/final/{r}/tool_call_guard/decisions.jsonl").read_text(encoding="utf-8").splitlines()
                for g in json.loads(line)["gate_results"] if g.get("undecidable_reason")}
    assert recorded and recorded <= set(reasons)
    assert all(on_screen(reasons[r], "ops") for r in recorded)


# ------------------------------------------------ 고른 기록

WRITES = uncovered.RESERVATION_WRITES | {"send_certificate"}


def trial_of(ref):
    key = (ref["run"], ref["task"], ref["trial"])
    if key in EXCERPT_FILES:
        return read(EXCERPT_FILES[key])["simulation"]
    (found,) = [s for s in read(REPO_ROOT / f"results/final/{ref['run']}/results.json")["simulations"]
                if (str(s["task_id"]), s["trial"]) == key[1:]]
    return found


def expected_folds(messages):
    """docs/design-site.md 결정 8 보충 "접힌 구간의 규칙"."""
    def blocked(m):
        return ((m.get("raw_data") or {}).get("tool_call_guard") or {}).get("blocked_attempts")

    role = [m["role"] for m in messages]
    writes = [i for i, m in enumerate(messages) if m["role"] == "assistant"
              and (blocked(m) or any(c["name"] in WRITES for c in m.get("tool_calls") or []))]
    if not writes:
        return []
    shown_ = {next(i for i, m in enumerate(messages) if m["role"] == "user")}
    for w in writes:
        answers = [i for i in range(w + 1, len(messages)) if role[i] == "assistant" and messages[i]["content"]] or [len(messages) - 1]
        before, after = max(0, w - 3), answers[0] if messages[w].get("tool_calls") else w
        before = next(i for i in range(before, w + 1) if role[i] != "tool")  # 결과만 남기지 않는다
        after = next((i for i in range(after + 1, len(messages)) if role[i] != "tool"), len(messages)) - 1  # 결과를 다 펴고 끝낸다
        shown_ |= set(range(before, after + 1))
    folds, start = [], None
    for i in range(len(messages) + 1):
        if i < len(messages) and i not in shown_:
            start = i if start is None else start
        elif start is not None:
            if i - start >= 3:
                folds.append((start, i - 1))
            start = None
    return folds


def test_featured_records_exist_and_fold_where_the_rule_says():
    records = load("featured")["records"]
    assert len(records) == 6
    for r in records:
        assert on_screen(r["name"], "runs"), r["name"]
        assert [(f["from_message"], f["to_message"]) for f in r["folds"]] == expected_folds(trial_of(r["ref"])["messages"]), r["ref"]
    assert on_screen(records[0]["folds"][0]["name"], "runs")


def test_captions_say_what_the_records_show():
    """설명 속의 사실과 금액이 기록과 같은지 본다."""
    fixed, lost, ran, route, undecided, refused = (trial_of(r["ref"]) for r in load("featured")["records"])
    captions = [r["caption"] for r in load("featured")["records"]]

    def decisions(ref):
        return read(EXCERPT_FILES[ref])["decisions"]

    def used(d):
        return d["gate_results"][1]["facts"]["distinct_counts"]["certificate"]

    first, second = decisions(("d25_focus_E", "20", 12))
    assert (first["enforced"], used(first), second["enforced"], used(second)) == (True, 2, False, 1)
    assert "증서 2장" in captions[0] and fixed["reward_info"]["reward"] == 1.0
    cancel, *blocked = decisions(("d25_focus_C", "14", 1))
    assert (cancel["tool_name"], cancel["enforced"]) == ("cancel_reservation", False)
    assert [(d["enforced"], used(d)) for d in blocked] == [(True, 3), (True, 3)] and "증서 3장으로 예약하려다 두 번" in captions[1]
    assert lost["reward_info"]["reward"] == 0.0

    def executed(sim):
        return [(c.tool, c.arguments) for c in uncovered.executed_writes(sim, uncovered.load_db())]

    assert ("cancel_reservation", {"reservation_id": "NQNU5R"}) in executed(ran)
    assert uncovered.count_run({"simulations": [route]}, uncovered.load_db()).route == [("29", 1, 18, 111)]
    messages = undecided["messages"]
    paid = json.loads(messages[21]["content"])["payment_history"][-1]["amount"]
    assert "$6" in messages[18]["content"] and paid == 81
    assert "6달러" in captions[4] and "81달러" in captions[4]
    assert executed(refused) == [] and refused["reward_info"]["reward"] == 0.0


# ------------------------------------------------ 한국어로 옮긴 글

GIVEN = read(REPO_ROOT / curated.TRANSLATIONS)
WORD = r"(?<![A-Za-z0-9_])(?:{})(?![A-Za-z0-9_])"  # 한글 조사는 바로 붙는다
UNDERSCORED, FLIGHT = r"[A-Za-z]+(?:_[A-Za-z0-9]+)+", r"HAT\d{3}"
NUMBER = r"\d+(?:[.,:]\d+)*"
ENDING = r"###[A-Z-]+###"
IDENTIFIERS = [*(WORD.format(p) for p in (UNDERSCORED, FLIGHT, r"(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}", r"[A-Z]{6}", r"[A-Z]{3}")), ENDING]
NOT_IDENTIFIERS = {"EST", "DOB", "YOU", "ARE", "PLEASE"}  # 시간대와 생년월일, 상담원에게 넘긴다는 대문자 문장의 낱말


def message_id(m):
    return f"{m['run']}-{m['task']}-{m['trial']}-{m['message_index']}"


@pytest.fixture(scope="module")
def public():
    """공개하는 시행의 대화와 판정 기록, 고른 기록의 자리."""
    sims, decisions = curated._public_records(curated.Builder())
    return sims, decisions, [tuple(r["ref"].values()) for r in load("featured")["records"]]


def lost(original, korean, patterns):
    """원문에 나온 횟수만큼 옮긴 글에 없는 것."""
    missing = Counter()
    for p in patterns:
        missing |= Counter(re.findall(p, original)) - Counter(re.findall(p, korean))
    return {k: n for k, n in missing.items() if k not in NOT_IDENTIFIERS}


def tone_errors(kind, korean):
    plain = korean.replace("**", "").replace("`", "")
    found = [w for w in re.findall(r"\S*다(?=[.!?]|\s*$)", plain, re.MULTILINE) if not w.endswith("니다")]
    if kind == "user":
        found += [w for w in re.findall(r"\S*습니다(?=[.!?]|\s*$)", plain, re.MULTILINE)]
    if kind == "agent":
        found += [w for w in re.findall(r"\S*요(?=[.]|\s*$)", plain, re.MULTILINE) if not w.endswith("주세요")]
    return found


@pytest.mark.parametrize("m", GIVEN["messages"], ids=message_id)
def test_translated_message_keeps_numbers_identifiers_and_marks(m, public):
    original, korean = public[0][m["run"], m["task"], m["trial"]]["messages"][m["message_index"]]["content"], m["ko"]
    assert lost(original, korean, [NUMBER]) == {}
    assert lost(original, korean, IDENTIFIERS) == {}
    for mark in re.findall(ENDING, original):
        assert korean.endswith(mark)
    assert korean.count("**") == original.count("**")
    assert tone_errors(m["kind"], korean) == []


@pytest.mark.parametrize("g", GIVEN["gate_texts"], ids=lambda g: g["source_sha256"][:8])
def test_translated_gate_text_keeps_numbers_and_identifiers(g):
    assert lost(g["en"], g["ko"], [NUMBER, WORD.format(UNDERSCORED), WORD.format(FLIGHT)]) == {}
    assert [w for w in tone_errors("gate", g["ko"]) if not w.endswith("니다")] == []


def test_translation_rules_find_mistakes():
    original = "Book HAT136 (JFK) for $1,200.50 at 19:00 with gift_card_12, code 4XGCCM and NQNUXR. ###STOP###"
    korean = "HAT136편(JFK)을 $1,200.50에 19:00 출발로 gift_card_12로 예약했습니다. 4XGCCM과 NQNUXR입니다. ###STOP###"
    assert lost(original, korean, [NUMBER, *IDENTIFIERS]) == {}
    for kept in ("HAT136", "JFK", "1,200.50", "19:00", "gift_card_12", "4XGCCM", "NQNUXR", "###STOP###"):
        assert lost(original, korean.replace(kept, "빠짐"), [NUMBER, *IDENTIFIERS])
    assert lost("5 and 5", "5", [NUMBER]) == {"5": 1}
    assert (tone_errors("agent", "했다."), tone_errors("user", "했습니다."), tone_errors("agent", "해요.")) == (["했다"], ["했습니다"], ["해요"])
    assert tone_errors("user", "감사합니다. 좋아요.") == [] == tone_errors("agent", "알려 주세요. 할까요? 했습니다.")


def test_translations_cover_the_public_records(public):
    curated.check_translations(GIVEN, *public)
    body = load("translations")
    assert (len(body["messages"]), len(body["gate_texts"]), len(public[0])) == (95, 6, 302)
    assert all(body[k] == GIVEN[k] for k in ("labels", "gate_texts", "messages")) and body["note"] == GIVEN["what"]


@pytest.mark.parametrize(("change", "error"), [
    (lambda g: g["messages"][3].update(source_sha256="0" * 64), "원문이 다르다"),
    (lambda g: g["messages"][3].update(kind="tool"), "원문이 다르다"),
    (lambda g: g["messages"].pop(), "고른 기록과 다르다"),
    (lambda g: g["messages"].append(g["messages"][0]), "고른 기록과 다르다"),
    (lambda g: g["messages"].append({**g["messages"][0], "message_index": 999}), "고른 기록과 다르다"),
    (lambda g: g["gate_texts"].pop(0), "판정 기록과 다르다"),
    (lambda g: g["gate_texts"].pop(), "판정 기록과 다르다"),
    (lambda g: g["gate_texts"].append({**g["gate_texts"][1], "en": "x"}), "판정 기록과 다르다"),
    (lambda g: g["gate_texts"][1].update(source_sha256="0" * 64), "source_sha256"),
])
def test_wrong_translations_stop_the_build(public, change, error):
    given = copy.deepcopy(GIVEN)
    change(given)
    with pytest.raises(curated.CuratedError, match=error):
        curated.check_translations(given, *public)
