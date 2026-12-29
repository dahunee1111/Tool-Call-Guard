"""results/curated/의 JSON 14개를 만든다 (docs/design-site.md 결정 4). 모델을 부르지 않는다.

    PYTHONUTF8=1 uv run python -m eval.curated            # 만든다
    PYTHONUTF8=1 uv run python -m eval.curated --check    # 커밋된 파일과 같은지만 본다 (다르면 1)

kind: computed는 결과 파일에서 계산한 값, transcribed는 문서에서 옮겨 적은 값(eval/curated_text.py)이다.
더하기와 빼기는 모두 여기서 한다. 서버와 화면은 읽기만 한다.

같은 입력이면 같은 바이트가 나온다: LF, 고정된 키 순서, 이스케이프하지 않은 UTF-8, 끝에 줄바꿈 하나.
만든 시각과 커밋은 넣지 않는다. 입력 문서를 고치면 sha256이 달라지므로 다시 만들어야 한다.

시험 집합 이전의 실행에서 센 위반(uncovered_violations.json의 before_test)만은 커밋하지 않는 원본이 필요하다.
원본이 없는 곳(CI)에서는 커밋된 파일의 값을 그대로 두고, 나머지를 다시 계산한다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping

from eval import curated_text as text
from eval import uncovered
from eval.splits import REPO_ROOT

OUT_DIR = REPO_ROOT / "results" / "curated"
TRANSLATIONS = "eval/translations_ko.json"
SIMULATIONS = "external/tau2-bench/data/simulations"
COMMAND = "PYTHONUTF8=1 uv run python -m eval.curated"
SHA_NOTE = "sha256. results/final/은 바이트 그대로(요약의 source_sha256과 같은 값), 나머지는 줄바꿈을 LF로 맞춘 내용"

# ---------------------------------------------------------------- 실행의 범위 (섞지 않는다)

CONNECT = ("d24_s1_A_connect", "d24_s1_builtin_connect", "d24_s2_A_userH", "d24_s2_A_userS",
           "d24_s2b_A_userH", "d24_s2b_A_userS", "d24_s3_A_repeat")
BASELINE = ("d24_s4_A_dev", "d24_s6_A_dev_2")
BUILTIN = "d24_s5_builtin_dev"
DEV = (*BASELINE, "d25_B_dev", "d25_E_dev")
FOCUS = ("d25_focus_C", "d25_focus_D", "d25_focus_E")
FINAL = ("d26_A_test", "d26_B_test", "d26_E_test")  # 화면의 순서 (A, B, E)
WIRING = ("wiring_d24_obs_thinking_default", "wiring_d24_s1b_no_tools", "wiring_d24_s1b_no_tools_r2", "wiring_d25_E_block")

BEFORE_TEST = (*CONNECT, *BASELINE, BUILTIN, "d25_B_dev", "d25_E_dev", *FOCUS, *WIRING)
PAID = (*BEFORE_TEST, *FINAL)
MEASURED = (*DEV, *FOCUS, *FINAL)
GUARDED_DEV = ("d25_E_dev", *FOCUS)

SCOPES = {
    "paid": ("유료 실행 전부", PAID),
    "measured": ("측정 실행 (개발 전체 4, 집중 3, 시험 3)", MEASURED),
    "guarded_dev": ("가드를 켠 개발 실행", GUARDED_DEV),
    "final": ("시험 집합 최종 측정", FINAL),
    "before_test": ("시험 집합 이전의 유료 실행", BEFORE_TEST),
    "builtin": ("내장 에이전트 참고 실행", (BUILTIN,)),
    "baseline": ("우리 루프의 기준선 (조건 A, 두 실행)", BASELINE),
}
CONDITION_LABELS = {"A": "A 기준", "B": "B 프롬프트", "E": "E 가드"}


class CuratedError(Exception):
    pass


def summary_path(run: str) -> str:
    folder = "final" if run in FINAL else "checks" if run in WIRING else "dev"
    return f"results/{folder}/{run}.json"


def scopes(*names: str) -> list[dict[str, Any]]:
    return [{"id": n, "name": SCOPES[n][0], "n_runs": len(SCOPES[n][1]), "runs": list(SCOPES[n][1])} for n in names]


# ---------------------------------------------------------------- 읽기와 쓰기


def dumps(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def input_sha256(root: Path, rel: str) -> str:
    """results/final/은 .gitattributes가 바이트를 지킨다. 나머지는 체크아웃이 줄바꿈을 바꿀 수 있어 LF로 맞춘다."""
    content = (root / rel).read_bytes()
    return hashlib.sha256(content if rel.startswith("results/final/") else content.replace(b"\r\n", b"\n")).hexdigest()


def at_pointer(data: Any, pointer: str) -> Any:
    """RFC 6901 포인터가 가리키는 값."""
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        data = data[int(part)] if isinstance(data, list) else data[part]
    return data


class Builder:
    """파일을 한 번씩만 읽고, 이번에 만든 것은 디스크가 아니라 만든 값에서 읽는다."""

    def __init__(self, root: Path = REPO_ROOT):
        self.root = root
        self.built: dict[str, dict[str, Any]] = {}
        self._cache: dict[str, Any] = {}

    def load(self, rel: str) -> Any:
        name = rel.removeprefix(f"{text.CURATED}/")
        if name != rel:
            return self.built[name]
        if rel not in self._cache:
            self._cache[rel] = json.loads((self.root / rel).read_text(encoding="utf-8"))
        return self._cache[rel]

    def summary(self, run: str) -> dict[str, Any]:
        return self.load(summary_path(run))

    def add(self, name: str, kind: str, inputs: list[str], scope: list[dict], body: Mapping[str, Any]) -> None:
        self.built[name] = {
            "kind": kind,
            "command": COMMAND,
            "scopes": scope,
            "inputs": {"hash": SHA_NOTE, "files": [{"file": f, "sha256": self._input_sha(f)} for f in inputs]},
            **body,
        }

    def _input_sha(self, rel: str) -> str:
        name = rel.removeprefix(f"{text.CURATED}/")
        return hashlib.sha256(dumps(self.built[name])).hexdigest() if name != rel else input_sha256(self.root, rel)

    def number(self, file: str, pointer: str, unit: str, fmt: str) -> dict[str, Any]:
        return {"value": at_pointer(self.load(file), pointer), "unit": unit, "format": fmt,
                "source": {"file": file, "pointer": pointer}}

    def text(self, template: tuple[str, Mapping[str, tuple]]) -> dict[str, Any]:
        return {"text": template[0], "numbers": {k: self.number(*v) for k, v in template[1].items()}}


def number_files(*templates: tuple[str, Mapping[str, tuple]]) -> list[str]:
    """글 속의 숫자가 가리키는 파일 (처음 나온 순서, 자기 자신은 빼고 쓴다)."""
    return list(dict.fromkeys(v[0] for t in templates for v in t[1].values()))


# ---------------------------------------------------------------- 계산한 것


def add_gold_replay(b: Builder) -> None:
    from loguru import logger

    from eval.gold_replay import load_dev_tasks, load_final_tasks, replay_tasks

    logger.disable("tau2")
    try:
        reports = {"dev": replay_tasks(load_dev_tasks()), "test": replay_tasks(load_final_tasks())}
    finally:
        logger.enable("tau2")
    splits = {}
    for split, r in reports.items():
        splits[split] = {
            "tasks": r.n_tasks,
            "write_calls": len(r.calls),
            "blocked": sum(bool(c.blocking_gates) for c in r.calls),
            "undecidable": sum(bool(c.undecidable_gates) for c in r.calls),
            "malformed_arguments": len(r.malformed_argument_undecidables()),
            "undecidable_calls": [
                {"task": c.task_id, "action_index": c.index, "tool": c.tool_name, "gates": list(c.undecidable_gates)}
                for c in r.calls if c.undecidable_gates
            ],
        }
    fingerprints = {r.gate_set_fingerprint for r in reports.values()}
    if len(fingerprints) != 1:
        raise CuratedError(f"게이트 묶음 지문이 다르다: {fingerprints}")
    airline = uncovered.AIRLINE.relative_to(REPO_ROOT).as_posix()
    b.add("gold_replay.json", "computed", [f"{airline}/{n}" for n in ("tasks.json", "split_tasks.json", "db.json")], [], {
        "note": "실행 기록을 쓰지 않는다. 과제의 정답 쓰기 호출을 게이트에 기록 모드로 넣었다 (eval.gold_replay).",
        "gate_set_fingerprint": fingerprints.pop(),
        "total": {k: sum(s[k] for s in splits.values())
                  for k in ("tasks", "write_calls", "blocked", "undecidable", "malformed_arguments")},
        "splits": splits,
    })


GATE_COUNTS = ("checked", "would_block", "enforced", "undecidable")


def add_gate_totals(b: Builder) -> None:
    def total(runs: tuple[str, ...]) -> dict[str, Any]:
        guards = [b.summary(r)["guard"] for r in runs]
        gates = {g: {k: sum(x["aggregate"]["per_gate"].get(g, {}).get(k, 0) for x in guards) for k in GATE_COUNTS}
                 for g, _, _ in text.GATES_KO}  # 불린 적 없는 게이트는 요약에 없다. 0으로 적는다
        if unknown := {g for x in guards for g in x["aggregate"]["per_gate"]} - set(gates):
            raise CuratedError(f"모르는 게이트가 요약에 있다: {unknown}")
        tasks = {t["task_id"] for x in guards for t in x["per_trial"] if t["would_block"]}
        out = {
            "n_runs": len(runs),
            "write_calls": sum(x["aggregate"]["checked_calls"] for x in guards),
            **{k: sum(g[k] for g in gates.values()) for k in ("would_block", "enforced", "undecidable")},
            "blocking_gates": sum(g["would_block"] > 0 for g in gates.values()),
            "blocked_tasks": len(tasks),
            "blocked_task_ids": sorted(tasks, key=int),
            "gates": gates,
        }
        if out["undecidable"] != sum(x["aggregate"]["undecidable_gate"] for x in guards):
            raise CuratedError("게이트별 판정 불가의 합이 요약의 합계와 다르다")
        return out

    b.add("gate_totals.json", "computed", [summary_path(r) for r in MEASURED], scopes("measured"), {
        "note": "would_block은 기록만 하는 조건에서 막았을 호출과 실제로 막은 호출(enforced)을 더한 수다.",
        "total": total(MEASURED),
        "by_group": {"dev": total(DEV), "focus": total(FOCUS), "test": total(FINAL)},
        "by_run": {r: total((r,)) for r in MEASURED},
    })


def add_costs(b: Builder) -> None:
    runs = []
    for r in PAID:
        s = b.summary(r)
        log = s["call_costs"]["log"]
        if log["unknown_cost_calls"]:
            raise CuratedError(f"{r}: 비용을 모르는 호출이 있다")
        runs.append({"run": r, "measurement": s["measurement"], "calls": log["calls"], "cost_usd": log["cost_usd"]})

    def total(items: list[dict]) -> dict[str, Any]:
        # 요약의 비용은 소수 일곱째 자리까지다. 이진 소수의 찌꺼기를 없애고 더하는 순서에 기대지 않게 한다.
        return {"runs": len(items), "calls": sum(i["calls"] for i in items),
                "cost_usd": round(math.fsum(i["cost_usd"] for i in items), 7)}

    b.add("costs.json", "computed", [summary_path(r) for r in PAID], scopes("paid"), {
        "note": "비용의 기준은 호출 기록(calls.jsonl)의 합계다. 배선 확인 실행(measurement가 false)도 돈이 들었으므로 넣는다.",
        "total": total(runs),
        "wiring_checks": total([r for r in runs if not r["measurement"]]),
        "by_run": runs,
    })


def _violations_before_test(b: Builder, db: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """[111줄, 수하물] 두 규칙의 시험 집합 이전 값. 커밋하지 않는 원본이 하나라도 없으면 None."""
    paths = {r: b.root / SIMULATIONS / r / "results.json" for r in BEFORE_TEST}
    if not all(p.exists() for p in paths.values()):
        return None
    counts = {}
    for run, path in paths.items():
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != b.summary(run)["source_sha256"]:
            raise CuratedError(f"{path}가 요약의 source_sha256과 다르다")
        counts[run] = uncovered.count_run(json.loads(raw), db)
    out = []
    for checked, found in (("route_checked", "route"), ("baggage_checked", "baggage")):
        calls = [_call(run, v) for run, c in counts.items() for v in getattr(c, found)]
        out.append({"scope": "before_test", "recomputed_in_ci": False,
                    "checked_calls": sum(getattr(c, checked) for c in counts.values()),
                    "calls": len(calls), "list": calls})
    return out


def _call(run: str, v: tuple[str, int, int, int]) -> dict[str, Any]:
    return {"run": run, "task": v[0], "trial": v[1], "message_index": v[2], "policy_line": v[3]}


def add_uncovered(b: Builder) -> None:
    db = uncovered.load_db()
    before = _violations_before_test(b, db)
    if before is None:
        committed = json.loads((OUT_DIR / "uncovered_violations.json").read_text(encoding="utf-8"))
        before = [v["before_test"] for v in committed["violations"]]
    counts = {r: uncovered.count_run(b.load(f"results/final/{r}/results.json"), db) for r in FINAL}
    rules = [
        ("route", 111, "M3", "예약의 출발지, 도착지, 여정 유형을 바꾼 항공편 변경", [uncovered.UPDATE_FLIGHTS]),
        ("baggage", 85, "B8/G2", "무료 수하물을 유료로 넣거나 유료 수하물을 무료로 넣은 호출 (정책 83-94줄 전체를 검사)",
         [uncovered.BOOK, uncovered.UPDATE_BAGGAGES]),
    ]
    violations: list[dict[str, Any]] = []
    trials_seen: set[tuple[str, str, int]] = set()
    for (field, line, candidate, what, tools), before_test in zip(rules, before, strict=True):
        by_condition = []
        for run, c in counts.items():
            found = getattr(c, field)
            if any(v[3] != line for v in found):
                raise CuratedError(f"{run}: 정책 {line}줄이 아닌 위반이 있다: {found}")
            condition = b.summary(run)["condition"]
            by_condition.append({
                "run": run, "condition": condition, "label": CONDITION_LABELS[condition],
                "checked_calls": getattr(c, f"{field}_checked"), "calls": len(found),
                "trials": len({v[:2] for v in found}), "n_trials": b.summary(run)["aggregate"]["n_trials"],
                "list": [_call(run, v) for v in found],
            })
        trials_seen |= {(run, *v[:2]) for run, c in counts.items() for v in getattr(c, field)}
        violations.append({
            "policy_line": line, "held_candidate": candidate, "what": what, "tools": tools,
            **{k: sum(c[k] for c in by_condition) for k in ("checked_calls", "calls", "trials")},
            "by_condition": by_condition, "before_test": before_test,
        })
    b.add("uncovered_violations.json", "computed", [
        uncovered.DB_PATH.relative_to(REPO_ROOT).as_posix(),
        *(f"results/final/{r}/results.json" for r in FINAL), *(summary_path(r) for r in FINAL),
    ], scopes("final", "before_test"), {
        "note": "오류 없이 실행된 호출만 센다 (eval/uncovered.py). before_test는 커밋하지 않는 원본에서 셌으므로 CI가 다시 세지 못한다. "
                "그 원본의 sha256은 각 요약의 source_sha256이다. total은 규칙을 가리지 않고 위반이 있던 시행을 한 번씩만 센 것이다.",
        "total": {"trials": len(trials_seen)},
        "violations": violations,
    })


def add_builtin(b: Builder) -> None:
    def rounds(run: str) -> list[dict[str, Any]]:
        trials = b.summary(run)["trials"]
        return [{"run": run, "trial": n, "passed": sum(t["trial"] == n and t["reward"] == 1.0 for t in trials),
                 "total": sum(t["trial"] == n for t in trials)} for n in sorted({t["trial"] for t in trials})]

    (builtin,) = rounds(BUILTIN)
    baseline = [x for r in BASELINE for x in rounds(r)]
    b.add("builtin_reference.json", "computed", [summary_path(r) for r in (BUILTIN, *BASELINE)],
          scopes("builtin", "baseline"), {
        "note": "반복 수가 달라 결과표에 넣지 않은 참고값이다. 회차(trial)마다 과제 전체를 한 번씩 돌린 수를 센다.",
        "builtin": builtin,
        "baseline": {"min": min(x["passed"] for x in baseline), "max": max(x["passed"] for x in baseline),
                     "total": baseline[0]["total"], "rounds": baseline},
    })


# ---------------------------------------------------------------- 옮겨 적은 것


def add_precision(b: Builder) -> None:
    sections = [{**s, "source": {"file": text.TAXONOMY, "section": s["section"]},
                 "total": s["correct"] + s["wrong"] + s["ambiguous"]} for s in text.PRECISION]
    for s in sections:
        del s["section"]
    gates = sorted({g for s in sections for g in s["gates"]})
    b.add("precision.json", "transcribed", [text.TAXONOMY], scopes("measured"), {
        "note": "막았거나 막았을 호출 전부를 정책 원문과 초기 DB로 다시 판정한 결과다.",
        "correct": sum(s["correct"] for s in sections),
        "wrong": sum(s["wrong"] for s in sections),
        "ambiguous": sum(s["ambiguous"] for s in sections),
        "total": sum(s["total"] for s in sections),
        "gates": {g: sum(s["gates"].get(g, 0) for s in sections) for g in gates},
        "sections": sections,
    })


def _failure_groups(groups: list, counts: Mapping[str, tuple[int, ...]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if sorted(t for _, types in groups for t in types) != sorted(counts):
        raise CuratedError("묶음에 빠졌거나 두 번 든 유형이 있다")
    return [{
        "name": name,
        "total": sum(sum(counts[t]) for t in types),
        "types": [{"type": t, "total": sum(counts[t]),
                   "counts": dict(zip(keys, counts[t], strict=True))} for t in types],
    } for name, types in groups]


def failure_type(written: str, rows: Mapping[str, Any]) -> dict[str, Any]:
    """시행에 적힌 표기를 요약 표의 행으로 바꾼다. 행 이름에 애매가 든 것("무음 정책 위반 (애매)")은 그 행이다."""
    row = written if written in rows else written.removesuffix(text.AMBIGUOUS_MARK)
    if row not in rows:
        raise CuratedError(f"요약 표에 없는 유형이다: {written}")
    return {"type": row, "written": written, "label": text.FAILURE_LABELS.get(written, written),
            "ambiguous": written.endswith(text.AMBIGUOUS_MARK)}


def _failed_trials(runs: Mapping[str, Mapping[str, str]], rows: Mapping[str, Any]) -> list[dict[str, Any]]:
    found = [(run, *ref.split("/"), kind) for run, types in runs.items() for kind, refs in types.items() for ref in refs.split()]
    return [{"run": r, "task": t, "trial": int(n), **failure_type(k, rows)}
            for r, t, n, k in sorted(found, key=lambda f: (list(runs).index(f[0]), int(f[1]), int(f[2])))]


def add_failure_types(b: Builder) -> None:
    test = _failure_groups(text.TEST_FAILURE_GROUPS, text.TEST_FAILURE_COUNTS, ("A", "E", "B"))
    trials = _failed_trials(text.FAILED_TRIALS, text.TEST_FAILURE_COUNTS)
    for t in (t for g in test for t in g["types"]):
        t["ambiguous_trials"] = sum(x["ambiguous"] for x in trials if x["type"] == t["type"])
    dev = _failure_groups(text.DEV_FAILURE_GROUPS, text.DEV_FAILURE_COUNTS, GUARDED_DEV)
    dev_total = sum(g["total"] for g in dev)
    judged = sum(sum(text.DEV_FAILURE_COUNTS[t]) for t in text.JUDGED_BY_GATES)
    b.add("failure_types.json", "transcribed", [text.TAXONOMY], scopes("final", "guarded_dev"), {
        "note": "범위가 둘이다. test는 시험 집합의 실패 전부, guarded_dev는 가드를 켠 개발 실행의 실패 전부다. 더하지 않는다. "
                "type은 요약 표의 행 이름, written은 시행마다의 표에 적힌 표기, label은 실행 기록 화면에 쓰는 이름이다. ambiguous_trials는 (애매)로 적힌 시행의 수다. "
                "guarded_dev에는 시행 목록이 없어 애매 여부를 적지 않는다.",
        "test": {
            "scope": "final",
            "source": {"file": text.TAXONOMY, "section": text.TEST_FAILURES_SECTION},
            "total": sum(g["total"] for g in test),
            "by_condition": dict(zip(("A", "E", "B"), map(sum, zip(*text.TEST_FAILURE_COUNTS.values())), strict=True)),
            "covered_by_gates": text.COVERED_BY_GATES,
            "groups": test,
            "trials_source": {"file": text.TAXONOMY, "section": text.TEST_FAILURE_LIST_SECTION},
            "trials": trials,
        },
        "guarded_dev": {
            "scope": "guarded_dev",
            "source": {"file": text.TAXONOMY, "section": text.DEV_FAILURES_SECTION},
            "total": dev_total,
            "by_run": dict(zip(GUARDED_DEV, map(sum, zip(*text.DEV_FAILURE_COUNTS.values())), strict=True)),
            "not_judged_by_gates": dev_total - judged,
            "judged_types": list(text.JUDGED_BY_GATES),
            "groups": dev,
        },
        "excerpts": {
            "source": {"file": text.TAXONOMY, "section": text.DEV_FAILURE_LIST_SECTION},
            "trials": _failed_trials(text.EXCERPT_FAILURES, text.DEV_FAILURE_COUNTS),
        },
    })


def add_measurement(b: Builder) -> None:
    b.add("measurement.json", "transcribed", [text.FREEZE], [], {
        "note": "결과 JSON에 없는 측정 정보만 둔다. 나머지는 결과 파일에서 읽는다 (docs/design-site.md 5절 '측정 정보의 출처').",
        **{k: {"value": v["value"], "source": {"file": text.FREEZE, "section": v["section"]}}
           for k, v in text.MEASUREMENT.items()},
    })


def add_expectations(b: Builder) -> None:
    items = [{"id": e["id"], "expectation": e["expectation"], "original": e["original"], "result": b.text(e["result"]),
              "held": None} for e in text.EXPECTATIONS]
    interval, violations = (i["result"]["numbers"] for i in items)
    items[0]["held"] = interval["low"]["value"] <= 0 <= interval["high"]["value"]
    items[1]["held"] = violations["n"]["value"] == 0
    b.add("expectations.json", "transcribed", [text.FREEZE, *number_files(*(e["result"] for e in text.EXPECTATIONS))],
          scopes("final"), {
        "note": "expectation은 화면의 문장, original은 동결 문서의 문장이다. held는 결과 파일의 값으로 계산한다.",
        "source": {"file": text.FREEZE, "section": text.EXPECTATIONS_SECTION},
        "items": items,
    })


def add_limits(b: Builder) -> None:
    low, high = (b.number(text.TEST_TABLE, f"/comparisons/0/{k}", "pp", "pp_signed") for k in ("ci_low", "ci_high"))
    derived = {"test_e_vs_a_width": {"value": round(high["value"] - low["value"], 10), "formula": "high - low",
                                     "low": low["source"], "high": high["source"]}}
    templates = [t for _, items in text.LIMITS for i in items for t in (i["title"], i["body"])]
    files = [f for f in number_files(*templates) if f != f"{text.CURATED}/limits.json"]
    b.built["limits.json"] = {"derived": derived}  # 구간의 폭은 이 파일 안을 가리킨다
    groups = [{"title": title, "items": [{
        "id": i["id"], "title": b.text(i["title"]), "body": b.text(i["body"]),
        "source": {"file": text.LIMITATIONS, "sections": i["sections"]},
    } for i in items]} for title, items in text.LIMITS]
    b.add("limits.json", "transcribed", [text.LIMITATIONS, f"{text.SCREENS}/limits.html", *files], [], {
        "note": "문장은 한계 화면의 시안과 같고, 근거는 한계 문서의 절이다. 항목마다 세는 실행이 다르므로 범위는 숫자가 가리키는 파일에 있다.",
        "derived": derived,
        "groups": groups,
    })


def add_runs(b: Builder) -> None:
    """보고용 API가 여는 실행의 목록. 순서는 화면의 것이다 (A, A 한 번 더, B, E)."""
    from agents.graph import CONDITIONS  # 측정 때 쓴 조건 표 (eval/recovery_table.py의 mode_of와 같은 출처)

    runs = []
    for run, split, label, condition_label in text.RUNS:
        spec = CONDITIONS[b.summary(run)["condition"]]
        record = {"results": f"results/final/{run}/results.json",
                  "decisions": f"results/final/{run}/tool_call_guard/decisions.jsonl"} if run in FINAL else None
        runs.append({"run": run, "split": split, "condition": spec.name, "mode": spec.mode.value,
                     "feedback_level": spec.feedback_level.value if spec.feedback_level else None, "label": label,
                     "condition_label": condition_label, "summary": summary_path(run), "record": record})
    if sorted(r["run"] for r in runs) != sorted(MEASURED):
        raise CuratedError("실행 목록이 측정 실행과 다르다")
    b.add("runs.json", "transcribed", [
        *(f"{text.SCREENS}/{n}.html" for n in ("results", "runs")), *(summary_path(r["run"]) for r in runs),
    ], scopes("measured"), {
        "note": "보고용 API가 여는 실행의 목록과, 접힌 구간의 이름에 쓰는 낱말이다. mode와 feedback_level은 측정 코드의 조건 표에서 읽었다. record가 null인 실행은 발췌한 시행만 연다.",
        "runs": runs,
        "excerpts": [{"run": r, "task": t, "trial": n, "file": f"results/excerpts/{r}_{t}_{n}.json"}
                     for r, t, n in text.EXCERPT_TRIALS],
        "fold_names": text.FOLD_NAMES,
    })


def _policy_lines() -> dict[str, list[dict[str, Any]]]:
    """게이트마다 근거로 적은 정책 줄과 그 원문 (고정 커밋의 policy.md)."""
    from tool_call_guard.airline.gates import ALL_GATES

    lines = (uncovered.AIRLINE / "policy.md").read_text(encoding="utf-8").splitlines()
    numbers = {g.gate_id: [int(ref.removeprefix("policy.md:")) for ref in g.rule_refs] for g in ALL_GATES}
    return {g: [{"line": n, "text": lines[n - 1].strip()} for n in ns] for g, ns in numbers.items()}


def add_gates_ko(b: Builder) -> None:
    policy = _policy_lines()
    b.add("gates_ko.json", "transcribed", [
        f"{text.SCREENS}/gates.html", f"{text.SCREENS}/ops.html",
        *(f"src/tool_call_guard/airline/gates/{n}.py" for n in ("baggage", "booking", "cancel", "common", "flights")),
        (uncovered.AIRLINE / "policy.md").relative_to(REPO_ROOT).as_posix(),
    ], [], {
        "note": "번호는 게이트 ID의 알파벳 순서다. 버전과 도구는 게이트 코드에 있다. policy는 게이트가 근거로 적은 줄의 원문이다.",
        "gates": [{"number": f"G{n}", "gate_id": g, "target": target, "blocks_when": when, "policy": policy[g]}
                  for n, (g, target, when) in enumerate(text.GATES_KO, start=1)],
        "undecidable_reasons": [{"original": k, "text": v} for k, v in text.UNDECIDABLE_KO.items()],
        "malformed_arguments": {"prefix": "malformed arguments", "text": text.MALFORMED_KO},
    })


def add_featured(b: Builder) -> None:
    records = [{
        "ref": {k: f[k] for k in ("run", "task", "trial")}, "name": f["name"], "caption": f["caption"],
        "folds": [{"from_message": a, "to_message": z, "name": n} for a, z, n in f["folds"]],
    } for f in text.FEATURED]
    example = {
        "ref": text.EXAMPLE["ref"],
        "calls": [{**{k: c[k] for k in ("tool", "message_index", "blocked")},
                   "decision": {"file": text.EXCERPT_E, "pointer": c["decision"]},
                   "lines": [b.text(line) for line in c["lines"]]} for c in text.EXAMPLE["calls"]],
        "notice": {**text.EXAMPLE["notice"], "reason": b.text(text.EXAMPLE["notice"]["reason"]),
                   "fix": b.text(text.EXAMPLE["notice"]["fix"])},
    }
    b.add("featured.json", "transcribed", [
        f"{text.SCREENS}/home.html", f"{text.SCREENS}/runs.html",
        "results/excerpts/d25_focus_E_20_12.json", "results/excerpts/d25_focus_C_14_1.json",
        *(f"results/final/{r}/results.json" for r in ("d26_A_test", "d26_E_test")),
    ], [], {
        "note": "보여 주려고 고른 기록이다. 접힌 구간의 이름은 손으로 붙였다.",
        "records": records,
        "example": example,
    })


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _public_records(b: Builder) -> tuple[dict[tuple[str, str, int], dict[str, Any]], list[dict[str, Any]]]:
    """공개하는 시행 302개의 대화와 그 판정 기록 전부. 시험 집합은 results/final/, 발췌 둘은 results/excerpts/다."""
    sims, decisions = {}, []
    for run in FINAL:
        for s in b.load(f"results/final/{run}/results.json")["simulations"]:
            sims[run, str(s["task_id"]), s["trial"]] = s
        lines = (b.root / f"results/final/{run}/tool_call_guard/decisions.jsonl").read_text(encoding="utf-8").splitlines()
        decisions += [json.loads(line) for line in lines]
    for run, task, trial in text.EXCERPT_TRIALS:
        excerpt = b.load(f"results/excerpts/{run}_{task}_{trial}.json")
        sims[run, task, trial] = excerpt["simulation"]
        decisions += excerpt["decisions"]
    return sims, decisions


def check_translations(given: Mapping[str, Any], sims: Mapping[tuple[str, str, int], Mapping[str, Any]],
                       decisions: list[dict[str, Any]], featured: list[tuple[str, str, int]]) -> None:
    """옮긴 글이 지금의 원문에서 나온 것이고, 빠진 것도 남는 것도 없는지 본다."""
    kinds = {"assistant": "agent", "user": "user"}
    wanted = {(*ref, i): (kinds[m["role"]], text_sha256(m["content"])) for ref in featured
              for i, m in enumerate(sims[ref]["messages"]) if m["role"] in kinds and m["content"]}
    found = {(m["run"], m["task"], m["trial"], m["message_index"]): (m["kind"], m["source_sha256"]) for m in given["messages"]}
    if len(found) != len(given["messages"]) or found.keys() != wanted.keys():
        raise CuratedError(f"옮긴 메시지가 고른 기록과 다르다: {sorted(found.keys() ^ wanted.keys())}")
    if changed := [key for key, value in wanted.items() if found[key] != value]:
        raise CuratedError(f"옮긴 메시지의 원문이 다르다: {changed}")

    texts = {("header", None, t.split("\n")[0]) for d in decisions if (t := d["message_sent"])}
    texts |= {(kind, g["gate_id"], g[kind]) for d in decisions for g in d["gate_results"] for kind in ("reason", "hint") if g[kind]}
    listed = [(g["kind"], g.get("gate_id"), g["en"]) for g in given["gate_texts"]]
    if len(listed) != len(set(listed)) or set(listed) != texts:
        raise CuratedError(f"옮긴 게이트의 글이 판정 기록과 다르다: {sorted(set(listed) ^ texts, key=str)}")
    if any(g["source_sha256"] != text_sha256(g["en"]) for g in given["gate_texts"]):
        raise CuratedError("게이트의 글의 source_sha256이 원문과 다르다")


def add_translations(b: Builder) -> None:
    given = b.load(TRANSLATIONS)
    sims, decisions = _public_records(b)
    check_translations(given, sims, decisions, [(f["run"], f["task"], f["trial"]) for f in text.FEATURED])
    b.add("translations.json", "transcribed", [
        TRANSLATIONS, *(f"results/final/{r}/{n}" for r in FINAL for n in ("results.json", "tool_call_guard/decisions.jsonl")),
        *(f"results/excerpts/{r}_{t}_{n}.json" for r, t, n in text.EXCERPT_TRIALS),
    ], [], {
        "note": given["what"],
        "labels": given["labels"],
        "gate_texts": given["gate_texts"],
        "messages": given["messages"],
    })


def build(root: Path = REPO_ROOT) -> dict[str, bytes]:
    """파일 이름 → 바이트. limits.json이 앞의 파일들을 가리키므로 순서가 있다."""
    b = Builder(root)
    for step in (add_gold_replay, add_gate_totals, add_costs, add_uncovered, add_builtin, add_precision, add_failure_types,
                 add_measurement, add_expectations, add_limits, add_gates_ko, add_featured, add_runs, add_translations):
        step(b)
    return {name: dumps(data) for name, data in b.built.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="results/curated/의 JSON을 만든다 (모델 호출 없음)")
    parser.add_argument("--check", action="store_true", help="쓰지 않고 커밋된 파일과 같은지만 본다")
    args = parser.parse_args(argv)
    different = []
    for name, data in build().items():
        path = OUT_DIR / name
        same = path.exists() and path.read_bytes() == data
        if not same:
            different.append(name)
            if not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        print(f"{'같음' if same else '다름' if args.check else '씀'}  {name}  {len(data):,}바이트")
    return 1 if args.check and different else 0


if __name__ == "__main__":
    raise SystemExit(main())
