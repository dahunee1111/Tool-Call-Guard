"""보고용 읽기 API (docs/design-site.md 결정 7). 결과 파일을 화면마다 하나의 응답으로 바꾼다.

서버가 시작할 때 build_report()가 결과 파일을 모두 읽어 응답 모델을 만들어 두고, 요청은 만들어 둔 것을 돌려주기만 한다.
그래서 요청 때 파일을 읽지 않고, 요청 값이 파일 경로가 되는 일이 없다. 파일이 없거나 서로 맞지 않으면 시작하지 않는다.

결과 숫자를 계산하지 않는다. 필요한 합계는 eval/curated.py가 results/curated/에 만들어 둔다. 여기서 세는 것은 접힌 구간의
메시지와 도구 호출뿐이다. 게이트 목록은 도메인마다 다르므로 실행 진입점이 넣어 준다 (server/airline.py).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from fastapi import APIRouter, HTTPException

from server import report_models as m
from server.report_files import ReportDataError, ResultFiles, index_of
from server.report_trials import GateNotes, build_folds, build_steps, check_mode, sim_id_of, translated

CURATED = "results/curated"
RUNS = f"{CURATED}/runs.json"
COSTS = f"{CURATED}/costs.json"
EXPECTATIONS = f"{CURATED}/expectations.json"
FAILURES = f"{CURATED}/failure_types.json"
FEATURED = f"{CURATED}/featured.json"
GATES_KO = f"{CURATED}/gates_ko.json"
GATE_TOTALS = f"{CURATED}/gate_totals.json"
GOLD = f"{CURATED}/gold_replay.json"
LIMITS = f"{CURATED}/limits.json"
MEASUREMENT = f"{CURATED}/measurement.json"
PRECISION = f"{CURATED}/precision.json"
TRANSLATIONS = f"{CURATED}/translations.json"
UNCOVERED = f"{CURATED}/uncovered_violations.json"

TABLES = {"dev": "results/tables/d25_dev_A_A2_E_B.json", "test": "results/tables/d26_test_A_E_B.json"}
VIOLATIONS = {"dev": "results/tables/d25_dev_B_E_recovery.json", "test": "results/tables/d26_test_A_E_B_recovery.json"}
FOCUS_RECOVERY = "results/tables/d25_focus_C_D_E_recovery.json"

# 화면의 순서: 대표, 보조 둘, 잡음 바닥. 표에 없는 짝은 건너뛴다 (시험 집합은 A를 한 번만 돌렸다).
COMPARISON_ORDER = (("E", "A"), ("B", "A"), ("E", "B"), ("A2", "A"))
CONDITION_ORDER = ("A", "B", "E")


@dataclass(frozen=True)
class GateInfo:
    """게이트 코드에서 오는 것. 이름과 설명, 정책 원문은 results/curated/gates_ko.json에 있다."""

    gate_id: str
    version: int
    tools: tuple[str, ...]
    policy_lines: tuple[int, ...]


@dataclass(frozen=True)
class Report:
    meta: m.MetaOut
    overview: m.OverviewOut
    results: m.ResultsOut
    gates: m.GatesOut
    limits: m.LimitsOut
    runs: m.RunsOut
    trials: Mapping[tuple[str, str, str], m.TrialOut]  # (실행, 과제, 시행). 주소의 글자 그대로 찾는다
    reason_ko: Callable[[str | None], str | None]  # 판정 불가 이유의 한국어 (gates_ko.json). 승인 대기 응답도 쓴다


def build_report(results_dir: Path, gates: Sequence[GateInfo]) -> Report:
    try:
        return _Builder(ResultFiles(results_dir), gates).build()
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise ReportDataError(f"결과 파일의 모양이 예상과 다르다: {type(e).__name__}: {e}") from e


class _Builder:
    def __init__(self, files: ResultFiles, gates: Sequence[GateInfo]):
        self.f = files
        self.gate_infos = {g.gate_id: g for g in gates}
        self.catalog: list[dict[str, Any]] = files.json(RUNS)["runs"]
        self.by_run = {r["run"]: r for r in self.catalog}
        korean = files.json(GATES_KO)
        if {g["gate_id"] for g in korean["gates"]} != set(self.gate_infos):
            raise ReportDataError("넣어 준 게이트 목록이 results/curated/gates_ko.json과 다르다")
        texts = files.json(TRANSLATIONS)
        self.messages_ko: dict[tuple[str, str, int], dict[int, dict[str, Any]]] = {}
        for t in texts["messages"]:
            self.messages_ko.setdefault((t["run"], t["task"], t["trial"]), {})[t["message_index"]] = t
        self.notes = GateNotes(
            policy_lines={g.gate_id: g.policy_lines for g in gates},
            reasons_ko={r["original"]: r["text"] for r in korean["undecidable_reasons"]},
            malformed_prefix=korean["malformed_arguments"]["prefix"], malformed_ko=korean["malformed_arguments"]["text"],
            texts_ko={t["en"]: t["ko"] for t in texts["gate_texts"]}, labels=texts["labels"])
        failures = files.json(FAILURES)
        self.failure_types = {(t["run"], t["task"], t["trial"]): m.FailureType(**{k: t[k] for k in m.FailureType.model_fields})
                              for part in ("test", "excerpts") for t in failures[part]["trials"]}

    def build(self) -> Report:
        trials = self.trials()
        return Report(meta=self.meta(), overview=self.overview(), results=self.results(), gates=self.gates(),
                      limits=self.limits(), runs=self.runs(trials), trials=trials,
                      reason_ko=self.notes.korean)

    # ------------------------------------------------------------ 여러 화면이 같이 쓰는 것

    def _runs_in(self, split: str) -> list[dict[str, Any]]:
        return [r for r in self.catalog if r["split"] == split]

    def _names(self, run: str) -> dict[str, str]:
        r = self.by_run[run]
        return {"run": run, "condition": r["condition"], "label": r["condition_label"]}

    def violation_rows(self, split: str) -> list[m.ViolationRow]:
        file, table = VIOLATIONS[split], TABLES[split]
        rows = []
        for r in self._runs_in(split):
            i = index_of(self.f.json(file)["runs"], run_name=r["run"])
            j = index_of(self.f.json(table)["rows"], run_name=r["run"])
            rows.append(m.ViolationRow(**self._names(r["run"]),
                                       violation_trials=self.f.num(file, f"/runs/{i}/violation_trials"),
                                       blocked_trials=self.f.num(file, f"/runs/{i}/enforced_trials"),
                                       n_trials=self.f.num(table, f"/rows/{j}/n_trials")))
        return rows

    def recovery_rows(self) -> list[m.RecoveryRow]:
        rows = []
        for r in self._runs_in("focus"):
            i = index_of(self.f.json(FOCUS_RECOVERY)["runs"], run_name=r["run"])
            total = f"/recovery/{r['condition']}/total"
            rows.append(m.RecoveryRow(
                **self._names(r["run"]),
                passed=self.f.num(FOCUS_RECOVERY, f"{total}/final/passed"),
                n=self.f.num(FOCUS_RECOVERY, f"{total}/n"),
                rate=self.f.num(FOCUS_RECOVERY, f"{total}/final/rate", "ratio"),
                interval=self.f.interval(FOCUS_RECOVERY, f"{total}/final", "/provenance/interval/confidence", "ratio"),
                n_tasks=self.f.num(FOCUS_RECOVERY, f"/runs/{i}/n_tasks"),
                trials_per_task=self.f.num(FOCUS_RECOVERY, f"/runs/{i}/num_trials"),
                not_scored=self.f.num(r["summary"], "/aggregate/n_not_scored"),
            ))
        return rows

    def comparisons(self, split: str) -> list[m.Comparison]:
        file = TABLES[split]
        table = self.f.json(file)
        labels = {k: self.by_run[run]["condition_label"] for k, run in table["provenance"]["runs"].items()}
        out = []
        for compare, baseline in COMPARISON_ORDER:
            if compare not in labels or baseline not in labels:
                continue
            i = index_of(table["comparisons"], compare=compare, baseline=baseline, metric="final")
            out.append(m.Comparison(
                split=split, compare=compare, compare_label=labels[compare], baseline=baseline, baseline_label=labels[baseline],
                role=table["comparisons"][i]["role"], metric="final", diff=self.f.num(file, f"/comparisons/{i}/diff", "pp"),
                interval=self.f.interval(file, f"/comparisons/{i}", "/provenance/bootstrap/confidence", "pp"),
            ))
        return out

    def gold_replay(self) -> m.GoldReplay:
        return m.GoldReplay(blocked=self.f.num(GOLD, "/total/blocked"), total=self.f.num(GOLD, "/total/write_calls"),
                            dev_total=self.f.num(GOLD, "/splits/dev/write_calls"),
                            test_total=self.f.num(GOLD, "/splits/test/write_calls"))

    # ------------------------------------------------------------ 메타, 개요

    def meta(self) -> m.MetaOut:
        file = TABLES["test"]
        keys = ("measured_code_sha256", "gate_set_fingerprint", "tau2_commit", "agent_llm", "user_llm")
        facts = {k: self.f.fact(file, f"/provenance/{k}") for k in keys}
        return m.MetaOut(**{k: v.value for k, v in facts.items()},
                         runs=[m.RunInfo(**{k: r[k] for k in m.RunInfo.model_fields}) for r in self.catalog],
                         sources=[v.source for v in facts.values()])

    def overview(self) -> m.OverviewOut:
        return m.OverviewOut(
            gate_count=len(self.gate_infos),
            example=m.Example.model_validate(self.f.json(FEATURED)["example"]),
            covered_violations=[r for r in self.violation_rows("dev") if r.run in self._main_pair("dev")],
            recovery=[r for r in self.recovery_rows() if r.condition in ("C", "E")],
            gold_replay=self.gold_replay(),
            main_comparisons=[self.comparisons(s)[0] for s in TABLES],
            uncovered_trials=self.f.num(UNCOVERED, "/total/trials"),
            tasks=m.Tasks(**{s: self.f.num(file, "/rows/0/n_tasks") for s, file in TABLES.items()}),
            spend=m.Spend(scope=self.f.scope(COSTS, "paid"), runs=self.f.num(COSTS, "/total/runs"),
                          calls=self.f.num(COSTS, "/total/calls"), cost=self.f.num(COSTS, "/total/cost_usd", "usd")),
        )

    def _main_pair(self, split: str) -> tuple[str, ...]:
        """대표 비교(E 대 A)의 두 실행."""
        runs = self.f.json(TABLES[split])["provenance"]["runs"]
        return tuple(runs[k] for k in COMPARISON_ORDER[0])

    # ------------------------------------------------------------ 결과

    def results(self) -> m.ResultsOut:
        return m.ResultsOut(splits=[self.split(s) for s in TABLES], recovery=self.recovery_rows(), uncovered_violations=self.uncovered(),
                            failures=self.failures(), expectations=self.expectations(), measurement=self.measurement())

    def split(self, split: str) -> m.Split:
        file = TABLES[split]
        rows = []
        for r in self._runs_in(split):
            at = f"/rows/{index_of(self.f.json(file)['rows'], run_name=r['run'])}"
            rows.append(m.ResultRow(
                **self._names(r["run"]), n_trials=self.f.num(file, f"{at}/n_trials"),
                final=self.f.num(file, f"{at}/final_pass_rate", "ratio"), db=self.f.num(file, f"{at}/db_pass_rate", "ratio"),
                not_scored=self.f.num(file, f"{at}/n_not_scored"), pass_hat_5=self.f.num(file, f"{at}/pass_hat_k/5", "ratio"),
            ))
        return m.Split(split=split, n_tasks=self.f.num(file, "/rows/0/n_tasks"), rows=rows, comparisons=self.comparisons(split),
                       covered_violations=self.violation_rows(split))

    def uncovered(self) -> list[m.Uncovered]:
        out = []
        for i, v in enumerate(self.f.json(UNCOVERED)["violations"]):
            def nums(at: str, *keys: str) -> dict[str, m.Num]:
                return {k: self.f.num(UNCOVERED, f"/violations/{i}{at}/{k}") for k in keys}

            before = v["before_test"]
            out.append(m.Uncovered(
                **{k: v[k] for k in ("policy_line", "held_candidate", "what", "tools")},
                **nums("", "checked_calls", "calls", "trials"),
                by_condition=[m.UncoveredByCondition(
                    **{k: c[k] for k in ("run", "condition", "label")},
                    **nums(f"/by_condition/{j}", "checked_calls", "calls", "trials", "n_trials"), found=c["list"],
                ) for j, c in enumerate(v["by_condition"])],
                before_test=m.UncoveredBeforeTest(
                    scope=self.f.scope(UNCOVERED, before["scope"]), recomputed_in_ci=before["recomputed_in_ci"],
                    **nums("/before_test", "checked_calls", "calls"), found=before["list"]),
            ))
        return out

    def failures(self) -> m.Failures:
        def by_condition(at: str) -> dict[str, m.Num]:
            return {c: self.f.num(FAILURES, f"{at}/{c}") for c in CONDITION_ORDER}

        groups = []
        for i, g in enumerate(self.f.json(FAILURES)["test"]["groups"]):
            at = f"/test/groups/{i}"
            groups.append(m.FailureGroup(name=g["name"], total=self.f.num(FAILURES, f"{at}/total"), types=[m.FailureTypeCount(
                type=t["type"], total=self.f.num(FAILURES, f"{at}/types/{j}/total"),
                ambiguous_trials=self.f.num(FAILURES, f"{at}/types/{j}/ambiguous_trials"),
                counts=by_condition(f"{at}/types/{j}/counts"),
            ) for j, t in enumerate(g["types"])]))
        return m.Failures(total=self.f.num(FAILURES, "/test/total"), by_condition=by_condition("/test/by_condition"),
                          covered_by_gates=self.f.num(FAILURES, "/test/covered_by_gates"), groups=groups)

    def expectations(self) -> list[m.Expectation]:
        data = self.f.json(EXPECTATIONS)
        ref = m.DocRef(file=data["source"]["file"], sections=[data["source"]["section"]])
        return [m.Expectation(**{k: e[k] for k in ("expectation", "original", "result", "held")}, doc_ref=ref) for e in data["items"]]

    def measurement(self) -> m.Measurement:
        table = TABLES["test"]
        summary = self._runs_in("test")[0]["summary"]

        def provenance(key: str) -> m.Fact:
            return self.f.fact(table, f"/provenance/{key}")

        return m.Measurement(
            agent_llm=provenance("agent_llm"), agent_thinking=self.f.fact(summary, "/agent_llm_args/thinking/type"),
            user_llm=provenance("user_llm"), tau2_commit=provenance("tau2_commit"),
            num_trials=self.f.num(table, "/rows/0/num_trials"), communicate_scorer=self.f.fact(summary, "/communicate_scorer"),
            bootstrap=m.Bootstrap(n=self.f.num(table, "/provenance/bootstrap/n"),
                                  confidence=self.f.num(table, "/provenance/bootstrap/confidence", "ratio"),
                                  method=provenance("bootstrap/method"), unit=self.f.fact(MEASUREMENT, "/bootstrap_unit/value")),
            measured_code_sha256=provenance("measured_code_sha256"),
            measured_code_tag=self.f.fact(MEASUREMENT, "/measured_code_tag/value"),
            gate_set_fingerprint=provenance("gate_set_fingerprint"), gate_count=len(self.gate_infos),
        )

    # ------------------------------------------------------------ 게이트, 한계

    def gates(self) -> m.GatesOut:
        described = self.f.json(GATES_KO)["gates"]
        gates = []
        for g in described:
            info = self.gate_infos[g["gate_id"]]
            if tuple(p["line"] for p in g["policy"]) != info.policy_lines:
                raise ReportDataError(f"{info.gate_id}: 정책 줄이 게이트 코드와 다르다")
            gates.append(m.Gate(
                number=g["number"], gate_id=info.gate_id, version=info.version, tools=list(info.tools), target=g["target"],
                blocks_when=g["blocks_when"], policy=g["policy"],
                counts=m.GateCounts(**{k: self.f.num(GATE_TOTALS, f"/total/gates/{info.gate_id}/{k}") for k in m.GateCounts.model_fields}),
            ))
        totals = {k: self.f.num(GATE_TOTALS, f"/total/{k}")
                  for k in ("would_block", "undecidable", "n_runs", "write_calls", "blocking_gates", "blocked_tasks")}
        return m.GatesOut(
            gates=gates, totals=m.GateTotals(would_block=totals["would_block"], undecidable=totals["undecidable"]),
            scope=m.GateScope(name=self.f.scope(GATE_TOTALS, "measured").name, runs=totals["n_runs"], write_calls=totals["write_calls"],
                              blocking_gates=totals["blocking_gates"], blocked_tasks=totals["blocked_tasks"]),
            precision=m.Precision(correct=self.f.num(PRECISION, "/correct"), total=self.f.num(PRECISION, "/total")),
            gold_replay=self.gold_replay(),
            unjudged_failures=m.UnjudgedFailures(scope=self.f.scope(FAILURES, "guarded_dev"),
                                                 count=self.f.num(FAILURES, "/guarded_dev/not_judged_by_gates"),
                                                 total=self.f.num(FAILURES, "/guarded_dev/total")),
            uncovered_trials=self.f.num(UNCOVERED, "/total/trials"),
        )

    def limits(self) -> m.LimitsOut:
        return m.LimitsOut(groups=[m.LimitGroup(title=g["title"], items=[
            m.LimitItem(id=i["id"], title=i["title"], body=i["body"], doc_ref=i["source"]) for i in g["items"]
        ]) for g in self.f.json(LIMITS)["groups"]])

    # ------------------------------------------------------------ 실행 기록

    def _counts(self, run: str, task: str, trial: int) -> tuple[dict[str, Any], dict[str, Any], m.TrialCounts]:
        """요약 파일의 시행 한 줄, 가드 집계 한 줄, 화면에 쓰는 수."""
        summary = self.f.json(self.by_run[run]["summary"])
        t = summary["trials"][index_of(summary["trials"], task_id=task, trial=trial)]
        g = summary["guard"]["per_trial"][index_of(summary["guard"]["per_trial"], task_id=task, trial=trial)]
        return t, g, m.TrialCounts(messages=t["n_messages"], write_calls=g["checked_calls"], would_block=g["would_block"],
                                   enforced=g["enforced"], undecidable=g["undecidable_gate"], replans=g["replans"],
                                   duration_s=t["duration_s"])

    def trials(self) -> dict[tuple[str, str, str], m.TrialOut]:
        data = self.f.json(RUNS)
        out: dict[tuple[str, str, str], m.TrialOut] = {}
        for r in self.catalog:
            if r["record"] is None:
                continue
            raw = self.f.read_bytes(r["record"]["results"])  # 약 10MB. 필요한 것만 옮기고 버린다
            sha256 = hashlib.sha256(raw).hexdigest()
            if sha256 != self.f.json(r["summary"])["source_sha256"]:
                raise ReportDataError(f"{r['run']}: 실행 기록이 요약을 만든 원본과 다르다 (sha256)")
            decisions: dict[str, list[dict[str, Any]]] = {}
            for line in self.f.read_bytes(r["record"]["decisions"]).decode("utf-8").splitlines():
                record = json.loads(line)
                decisions.setdefault(record["sim_id"], []).append(record)
            simulations = json.loads(raw)["simulations"]
            for sim in simulations:
                source = m.TrialSource(file=r["record"]["results"], sha256=sha256, simulation_id=sim["id"], excerpt_file=None)
                self._add_trial(out, r["run"], sim, decisions.pop(sim_id_of(sim["messages"]), []), source, None)
            if decisions or len(simulations) != len(self.f.json(r["summary"])["trials"]):
                raise ReportDataError(f"{r['run']}: 실행 기록, 판정 기록, 요약의 시행이 서로 맞지 않는다")
        for e in data["excerpts"]:
            x = self.f.json(e["file"])
            source = m.TrialSource(file=x["source"]["file"], sha256=x["source"]["sha256"], simulation_id=x["simulation"]["id"],
                                   excerpt_file=e["file"])
            self._add_trial(out, e["run"], x["simulation"], x["decisions"], source, x["reason"])
        return out

    def _add_trial(self, out: dict, run: str, sim: dict[str, Any], decisions: list[dict[str, Any]], source: m.TrialSource,
                   excerpt_reason: str | None) -> None:
        task, trial, messages = str(sim["task_id"]), sim["trial"], sim["messages"]
        summary, guard, counts = self._counts(run, task, trial)
        if guard["sim_id"] != sim_id_of(messages):
            raise ReportDataError(f"{run} {task}/{trial}: 요약과 기록의 sim_id가 다르다")
        r = self.by_run[run]
        check_mode(decisions, r["mode"], r["feedback_level"])
        korean = self.messages_ko.get((run, task, trial), {})
        for i, t in korean.items():
            if hashlib.sha256((messages[i]["content"] or "").encode("utf-8")).hexdigest() != t["source_sha256"]:
                raise ReportDataError(f"{run} {task}/{trial}: 메시지 {i}의 옮긴 글이 다른 원문에서 나왔다")
        steps = build_steps(messages, decisions, self.notes, {i: t["ko"] for i, t in korean.items()})
        folds = build_folds(messages, steps, self.f.json(RUNS)["fold_names"])
        featured = [r for r in self.f.json(FEATURED)["records"] if r["ref"] == {"run": run, "task": task, "trial": trial}]
        if featured:  # 고른 기록은 손으로 붙인 이름을 쓴다. 구간이 규칙과 다르면 실패한다
            names = {(f["from_message"], f["to_message"]): f["name"] for f in featured[0]["folds"]}
            if list(names) != [(f.from_message, f.to_message) for f in folds]:
                raise ReportDataError(f"{run} {task}/{trial}: 고른 기록의 접힌 구간이 규칙과 다르다")
            folds = [f.model_copy(update={"name": names[f.from_message, f.to_message]}) for f in folds]
        out[run, task, str(trial)] = m.TrialOut(
            ref=m.TrialRef(run=run, task=task, trial=trial), run_label=r["label"], mode=r["mode"],
            feedback_level=r["feedback_level"], name=featured[0]["name"] if featured else None,
            caption=featured[0]["caption"] if featured else None, origin="final" if source.excerpt_file is None else "excerpt",
            excerpt_reason=excerpt_reason, passed=summary["reward"] == 1.0, db=summary["db"], communicate=summary["communicate"],
            termination_reason=sim["termination_reason"], counts=counts,
            failure_type=self.failure_types.get((run, task, trial)), translated=translated(steps, bool(korean)), source=source, steps=steps, folds=folds,
        )

    def runs(self, trials: Mapping[tuple[str, str, str], m.TrialOut]) -> m.RunsOut:
        runs = []
        for r in self.catalog:
            opened = sorted((t for t in trials.values() if t.ref.run == r["run"]),
                            key=lambda t: (len(t.ref.task), t.ref.task, t.ref.trial))  # 과제 번호는 글자다. 2, 13 순서가 되게 길이부터 본다
            if opened:
                runs.append(m.RunTrials(
                    **{k: r[k] for k in ("run", "label", "split", "condition", "mode", "feedback_level")}, origin=opened[0].origin,
                    source=m.Source(file=r["summary"], pointer="/trials"),
                    trials=[m.TrialSummary(task=t.ref.task, trial=t.ref.trial, passed=t.passed, counts=t.counts,
                                           failure_type=t.failure_type) for t in opened],
                ))
        return m.RunsOut(featured=[m.Featured(**{k: f[k] for k in m.Featured.model_fields}) for f in self.f.json(FEATURED)["records"]],
                         runs=runs)


# ---------------------------------------------------------------- HTTP


def report_router(report: Report) -> APIRouter:
    """GET만 있고 키가 필요 없다."""
    router = APIRouter(prefix="/v1/report", tags=["report"])

    @router.get("/meta")
    def meta() -> m.MetaOut:
        return report.meta

    @router.get("/overview")
    def overview() -> m.OverviewOut:
        return report.overview

    @router.get("/results")
    def results() -> m.ResultsOut:
        return report.results

    @router.get("/gates")
    def gates() -> m.GatesOut:
        return report.gates

    @router.get("/limits")
    def limits() -> m.LimitsOut:
        return report.limits

    @router.get("/runs")
    def runs() -> m.RunsOut:
        return report.runs

    # trial을 숫자로 받지 않는다. 숫자가 아닌 값도 422가 아니라 "없는 시행" 404가 되고, 시행마다 주소가 하나다.
    @router.get("/runs/{run}/trials/{task}/{trial}", responses={404: {"description": "없는 실행, 과제, 시행"}})
    def trial(run: str, task: str, trial: str) -> m.TrialOut:
        found = report.trials.get((run, task, trial))
        if found is None:
            raise HTTPException(404, "trial not found")
        return found

    return router
