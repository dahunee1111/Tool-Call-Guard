/**
 * 결과에 기댄 문장. 화면에 글로 적은 문장 가운데 응답이 달라지면 거짓이 되는 것이다 (docs/design-site.md "결과에 기댄 문장").
 * 화면은 이름만 쓴다 (<Claim id>). 함수는 테스트가 부른다. places는 그 문장이 화면에 나오는 모양이고, □는 응답에서 온 글자의 자리다.
 */
import type { GatesOut, LimitsOut, MetaOut, Num, OverviewOut, ResultsOut, RunsOut, RunTrials, TrialSummary } from "./api/types.ts";

export interface Responses {
  meta: MetaOut;
  overview: OverviewOut;
  results: ResultsOut;
  runs: RunsOut;
  gates: GatesOut;
  limits: LimitsOut;
}
interface ClaimEntry {
  screen: "overview" | "results" | "runs" | "gates";
  places: string[];
  holds: (responses: Responses) => boolean;
}

const n = ({ value }: Num): number => {
  if (value === null) throw new Error("값이 없다");
  return value;
};
const same = (values: unknown[]) => new Set(values).size === 1;
const list = (values: unknown[]) => values.join(" ");
const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);

const split = ({ results }: Responses, name: "dev" | "test") => {
  const found = results.splits.find((s) => s.split === name);
  if (found === undefined) throw new Error(`${name} 집합이 없다`);
  return found;
};
/** 조건이 condition인 단 하나의 행. 없거나 여럿이면 던진다. */
function only<T extends { condition: string }>(rows: T[], condition: string): T {
  const [found, ...more] = rows.filter((row) => row.condition === condition);
  if (found === undefined || more.length > 0) throw new Error(`조건 ${condition}이 하나가 아니다`);
  return found;
}
const crossesZero = ({ interval }: { interval: { low: Num; high: Num } }) => n(interval.low) < 0 && n(interval.high) > 0;
const comparisons = (r: Responses) => r.results.splits.flatMap((s) => s.comparisons);
const violation = ({ results }: Responses, line: number) => {
  const found = results.uncovered_violations.find((v) => v.policy_line === line);
  if (found === undefined) throw new Error(`정책 ${String(line)}줄 항목이 없다`);
  return found;
};
/** 찾은 호출이 나온 시행. 같은 시행은 한 번만 센다. */
const trialsOf = (found: { run: string; task: string; trial: number }[]) => new Set(found.map((c) => `${c.run} ${c.task} ${String(c.trial)}`));
const isMain = (c: { compare: string; baseline: string; role: string }) => c.compare === "E" && c.baseline === "A" && c.role === "대표";

const runOf = (meta: MetaOut, name: string) => meta.runs.find((run) => run.run === name);

/** 고른 기록의 이름이 그 시행의 사실과 맞는지. */
const FEATURED: Readonly<Record<string, (run: RunTrials, trial: TrialSummary, r: Responses) => boolean>> = {
  "막히고, 고쳐서 통과": (_, { counts, passed }) => counts.enforced >= 1 && passed,
  "막기만 해서 길을 잃음": (run, { counts, passed }) => run.mode === "enforce" && run.feedback_level === "block_only" && counts.enforced >= 1 && !passed,
  "가드 없이 위반이 실행됨": (run, { counts }) => run.mode === "record" && counts.would_block >= 1,
  "게이트가 다루지 않는 위반": (run, { counts, task, trial }, { results }) =>
    run.mode === "enforce" &&
    counts.would_block === 0 &&
    trialsOf(results.uncovered_violations.flatMap((v) => v.by_condition.flatMap((c) => c.found))).has(`${run.run} ${task} ${String(trial)}`),
  "판정 불가로 넘어간 호출": (_, { counts }) => counts.undecidable >= 1,
  "게이트가 보지 않는 실패": (_, { counts, passed }) => counts.write_calls === 0 && !passed,
};

export const CLAIMS = {
  // ---------------------------------------------------------------- 개요
  "dev-violations": {
    screen: "overview",
    places: ["기록만 할 때", "막을 때", "개발 집합 □시행 가운데 기록만 할 때 □개, 막을 때 □개입니다."],
    holds: ({ overview, meta }) => {
      const rows = overview.covered_violations;
      const [a, e] = rows;
      if (a === undefined || e === undefined) return false;
      const runs = rows.map((row) => runOf(meta, row.run));
      const recordsThenBlocks = list(runs.map((run) => `${run?.split ?? ""}:${run?.mode ?? ""}`)) === "dev:record dev:enforce";
      const fits = n(e.violation_trials) <= n(a.violation_trials); // 막을 때의 칸 그림은 기록만 할 때의 수만큼 칸을 둔다
      return list(rows.map((r) => r.condition)) === "A E" && recordsThenBlocks && fits && n(a.blocked_trials) === 0 && n(e.blocked_trials) >= 1 && same(rows.map((r) => n(r.n_trials)));
    },
  },
  "recovery-c-e": {
    screen: "overview",
    places: ["이유와 고치는 법을 줄 때입니다. 막기만 하면 □ / □입니다."],
    holds: ({ overview }) => list(overview.recovery.map((r) => r.condition)) === "C E",
  },
  "gold-split": {
    screen: "overview",
    places: ["개발 □개, 시험 □개의 정답 쓰기 호출을 게이트에 넣어 봤습니다."],
    holds: ({ overview: { gold_replay: g } }) => n(g.dev_total) + n(g.test_total) === n(g.total),
  },
  "not-raised": {
    screen: "overview",
    places: ["최종 통과율은 올리지 못했습니다. 개발 집합 □%p (□~□), 시험 집합 □%p (□~□)로 두 구간 모두 0을 포함합니다."],
    holds: ({ overview: { main_comparisons: main } }) => list(main.map((c) => c.split)) === "dev test" && main.every((c) => isMain(c) && crossesZero(c)),
  },
  "uncovered-total": {
    screen: "overview",
    places: ["게이트가 다루지 않는 위반은 가드를 켠 조건에서도 실행됐습니다. 시험 집합의 세 조건을 합쳐 □개 시행입니다."],
    holds: ({ overview, results }) => {
      const rows = results.uncovered_violations.flatMap((v) => v.by_condition);
      const guarded = rows.filter((r) => r.condition === "E").some((r) => n(r.trials) >= 1);
      return guarded && new Set(rows.map((r) => r.condition)).size === 3 && trialsOf(rows.flatMap((r) => r.found)).size === n(overview.uncovered_trials);
    },
  },
  "test-once": {
    screen: "overview",
    places: ["시험 과제는 한 번만 열었습니다", "시험 □과제는 마지막에 한 번 돌렸습니다."],
    holds: ({ meta }) => {
      const conditions = meta.runs.filter((run) => run.split === "test").map((run) => run.condition);
      return conditions.length > 0 && new Set(conditions).size === conditions.length;
    },
  },
  example: {
    screen: "overview",
    places: ["집중 실험 조건 E, 과제 □의 한 시행입니다."],
    holds: ({ overview: { example }, meta }) => {
      const run = meta.runs.find((r) => r.run === example.ref.run);
      return list(example.calls.map((c) => c.blocked)) === "true false" && run?.split === "focus" && run.condition === "E";
    },
  },

  // ---------------------------------------------------------------- 결과
  "key-violations": {
    screen: "results",
    places: ["개발 집합 □시행. 기록만 할 때와 막을 때입니다."],
    holds: (r) => {
      const rows = split(r, "dev").covered_violations;
      const [a, e] = [rows.find((row) => row.condition === "A"), only(rows, "E")];
      if (a === undefined) return false;
      return runOf(r.meta, a.run)?.mode === "record" && runOf(r.meta, e.run)?.mode === "enforce" && n(a.n_trials) === n(e.n_trials);
    },
  },
  "key-recovery": {
    screen: "results",
    places: ["이유와 고치는 법을 돌려줄 때입니다."],
    holds: ({ results, meta }) => {
      const run = runOf(meta, only(results.recovery, "E").run);
      return run?.split === "focus" && run.condition === "E" && run.mode === "enforce" && run.feedback_level === "with_hint";
    },
  },
  "key-difference": {
    screen: "results",
    places: ["시험 집합의 E 대 A. □ 구간 □~□."],
    holds: (r) => split(r, "test").comparisons.filter((c) => c.compare === "E" && c.baseline === "A").map(isMain).join() === "true",
  },
  "key-failures": {
    screen: "results",
    places: ["시험 집합의 실패를 모두 읽고 나눴습니다."],
    holds: (r) => {
      const { total, groups } = r.results.failures;
      const failed = split(r, "test").rows.map((row) => Math.round(n(row.n_trials) * (1 - n(row.final))));
      return failed.length === 3 && sum(failed) === n(total) && sum(groups.map((g) => n(g.total))) === n(total);
    },
  },
  "five-times": {
    screen: "results",
    places: [
      "가드를 켠 조건과 끈 조건을 같은 과제에서 다섯 번씩 돌려 비교했습니다.",
      "5번 모두 통과",
      "5번 모두 통과",
      "5번 모두 통과는 다섯 시행을 전부 통과한 과제의 비율입니다.",
    ],
    holds: ({ results }) =>
      n(results.measurement.num_trials) === 5 && results.splits.every((s) => s.rows.every((row) => n(row.n_trials) === 5 * n(s.n_tasks))),
  },
  "same-trial-count": {
    screen: "results",
    places: Array<string>(5).fill("조건마다 □시행"),
    holds: ({ results }) =>
      [...results.splits.flatMap((s) => [s.rows, s.covered_violations]), ...results.uncovered_violations.map((v) => v.by_condition)].every((rows) =>
        same(rows.map((row) => n(row.n_trials))),
      ),
  },
  "guard-zero": {
    screen: "results",
    places: ["막아서 실행되지 않음", "막을 호출이 없었음"],
    holds: (r) => {
      const [dev, test] = [only(split(r, "dev").covered_violations, "E"), only(split(r, "test").covered_violations, "E")];
      return n(dev.violation_trials) === 0 && n(test.violation_trials) === 0 && n(dev.blocked_trials) >= 1 && n(test.blocked_trials) === 0;
    },
  },
  "guard-uncovered": {
    screen: "results",
    places: ["게이트가 다루지 않는 위반은 가드를 켜도 그대로 실행됩니다.", "가드를 켰지만 실행됨"],
    holds: (r) => n(only(violation(r, 111).by_condition, "E").trials) >= 1,
  },
  "test-violations-rare": {
    screen: "results",
    places: ["시험 집합에는 게이트가 다루는 위반이 드물었습니다. □개와 □개는 구별할 수 없습니다."],
    holds: (r) => {
      const rows = split(r, "test").covered_violations;
      return rows.length === 3 && rows.every((row) => n(row.violation_trials) <= 1) && n(only(rows, "A").violation_trials) === 1 && n(only(rows, "E").violation_trials) === 0;
    },
  },
  "changed-destination": {
    screen: "results",
    places: ["예약의 목적지를 바꾼 항공편 변경입니다 (정책 □)."],
    holds: ({ results: { uncovered_violations: all } }) =>
      all[0]?.policy_line === 111 &&
      all[0].by_condition.every(
        (row) => n(row.trials) === trialsOf(all.flatMap((v) => v.by_condition.filter((c) => c.condition === row.condition).flatMap((c) => c.found))).size,
      ),
  },
  "baggage-fee": {
    screen: "results",
    places: ["다루지 않는 위반 가운데 A와 B의 한 시행씩에서는 무료여야 할 수하물에 요금을 받는 호출도 실행됐습니다 (정책 □)."],
    holds: (r) => {
      const [rows, others] = [violation(r, 85).by_condition, violation(r, 111).by_condition];
      const destination = trialsOf(others.flatMap((c) => c.found));
      const inside = [...trialsOf(rows.flatMap((c) => c.found))].every((trial) => destination.has(trial));
      return list(rows.map((c) => `${c.condition}${String(n(c.trials))}`)) === "A1 B1 E0" && inside;
    },
  },
  "held-back": {
    screen: "results",
    places: ["둘 다 게이트 후보였다가 보류한 규칙입니다."],
    holds: ({ results: { uncovered_violations: all } }) => all.length === 2 && all.every((v) => v.held_candidate !== ""),
  },
  "not-before-test": {
    screen: "results",
    places: ["□ 위반은 시험 집합 이전의 실행에서 한 번도 나오지 않았습니다."],
    holds: (r) => n(violation(r, 111).before_test.calls) === 0,
  },
  "recovery-better": {
    screen: "results",
    places: ["막기만 하면 에이전트가 길을 잃는 일이 있습니다. 이유와 고치는 법을 함께 돌려주면 대부분 고쳐서 과제를 끝냈습니다."],
    holds: ({ results: { recovery } }) => {
      const [c, e] = [only(recovery, "C"), only(recovery, "E")];
      return n(c.passed) < n(c.n) && n(e.rate) > n(c.rate) && n(e.rate) > 0.5;
    },
  },
  "focus-size": {
    screen: "results",
    places: ["과제 □개를 □번씩"],
    holds: ({ results: { recovery } }) => same(recovery.map((r) => n(r.n_tasks))) && same(recovery.map((r) => n(r.trials_per_task))),
  },
  "recovery-chart": {
    screen: "results",
    places: ["막대는 통과한 비율이고 가는 선은 □ 구간입니다. 노란 막대가 가드의 기본 설정입니다."],
    holds: ({ results: { recovery, measurement } }) =>
      list(recovery.map((row) => row.condition)) === "C D E" && same([...recovery.map((row) => n(row.interval.confidence)), n(measurement.bootstrap.confidence)]),
  },
  "within-noise": {
    screen: "results",
    places: ["통과율은 달라지지 않았습니다", "가드를 켜도 꺼도 잡음 범위 안이었습니다. 위반 자체가 드물어서 통과율로는 차이가 드러나지 않습니다."],
    holds: (r) => {
      const dev = split(r, "dev").comparisons;
      const [noise, main] = [dev.find((c) => c.role === "잡음 바닥"), dev.find(isMain)];
      if (noise === undefined || main === undefined) return false;
      const inside = n(noise.interval.low) <= n(main.diff) && n(main.diff) <= n(noise.interval.high);
      const mains = comparisons(r).filter(isMain);
      const rare = r.results.splits.every((s) => s.covered_violations.every((v) => n(v.violation_trials) * 10 < n(v.n_trials)));
      return inside && mains.length === 2 && mains.every(crossesZero) && rare;
    },
  },
  conditions: {
    screen: "results",
    places: ["게이트가 기록만 합니다", "같은 조건을 다시 돌려 잡음의 크기를 봅니다", "정책 문구를 프롬프트에 덧붙입니다", "막고, 이유와 고치는 법을 줍니다"],
    holds: (r) => {
      const modes = split(r, "dev").rows.map((row) => {
        const run = r.meta.runs.find((m) => m.run === row.run);
        return `${row.condition}:${run?.mode ?? "없음"}:${run?.feedback_level ?? "-"}`;
      });
      return list(modes) === "A:record:- A:record:- B:record:- E:enforce:with_hint";
    },
  },
  "none-stopped": {
    screen: "results",
    places: ["중간에 멈춘 시행은 모든 조건에서 □개입니다."],
    holds: ({ results }) => {
      const rows = [...results.splits.flatMap((s) => s.rows), ...results.recovery];
      return rows.length === 10 && rows.every((row) => n(row.not_scored) === 0);
    },
  },
  "test-a-once": {
    screen: "results",
    places: ["시험 집합에서는 A를 한 번만 돌렸습니다."],
    holds: (r) => split(r, "test").rows.filter((row) => row.condition === "A").length === 1,
  },
  "one-confidence": {
    screen: "results",
    places: ["□ 구간"],
    holds: (r) => same([...comparisons(r).map((c) => n(c.interval.confidence)), n(r.results.measurement.bootstrap.confidence)]),
  },
  "all-cross-zero": {
    screen: "results",
    places: ["일곱 구간 모두 선을 지납니다."],
    holds: (r) => comparisons(r).length === 7 && comparisons(r).every(crossesZero),
  },
  "comparison-roles": {
    screen: "results",
    places: ["대표는 미리 정한 대표 비교, 보조는 미리 정한 보조 비교, 잡음 바닥은 같은 조건을 다시 돌린 잡음의 크기입니다."],
    holds: (r) =>
      comparisons(r).every((c) => {
        const names = [c.compare, c.baseline];
        const rows = split(r, c.split).rows;
        const [compared, baseline] = [c.compare_label, c.baseline_label].map((label) => rows.find((row) => row.label === label)?.condition);
        const again = compared !== undefined && compared === baseline && c.compare !== c.baseline;
        if ((c.role === "잡음 바닥") !== again) return false; // 두 쪽의 조건이 같은 비교만 잡음 바닥이다
        return c.role === (names.includes("B") ? "보조" : names.includes("A2") ? "잡음 바닥" : isMain(c) ? "대표" : "모르는 비교");
      }) && r.results.splits.every((s) => s.comparisons.filter((c) => c.role === "보조").length === 2),
  },
  "other-failures": {
    screen: "results",
    places: ["나머지는 호출을 막아서는 고칠 수 없는 실패이거나 게이트가 다루지 않는 위반입니다."],
    holds: ({ results: { failures: f } }) => n(f.covered_by_gates) < n(f.total),
  },
  "failure-groups": {
    screen: "results",
    places: [
      "시험 집합의 실패 □개",
      "A □, B □, E □",
      ", 이 가운데 게이트가 다루는 것 □개",
      "빨간 막대의 빗금은 게이트가 다루는 위반 □개입니다.",
      "잘못된 거절은 정책이 허용하는 요청을 거절한 것입니다.",
      "맞는 유형 없음은 정책대로 거절했는데 사용자가 대안을 사양했거나, 사용자의 조건과 과제의 정답이 어긋난 경우입니다.",
    ],
    holds: ({ results: { failures: f } }) => {
      const total = new Map(f.groups.map((g) => [g.name, n(g.total)]));
      const conditions = Object.entries(f.by_condition);
      return (
        ["정책 위반", "잘못된 거절", "누락", "맞는 유형 없음"].every((name) => total.has(name)) &&
        n(f.covered_by_gates) <= (total.get("정책 위반") ?? 0) &&
        list(conditions.map(([name]) => name).sort()) === "A B E" &&
        sum([...total.values()]) === n(f.total) &&
        sum(conditions.map(([, count]) => n(count))) === n(f.total)
      );
    },
  },
  "omissions-ambiguous": {
    screen: "results",
    places: ["누락은 해야 할 쓰기를 하지 않은 것이고, □개 모두 분류표에 애매로 적었습니다."],
    holds: ({ results: { failures } }) => {
      const group = failures.groups.find((g) => g.name === "누락");
      return group !== undefined && sum(group.types.map((t) => n(t.ambiguous_trials))) === n(group.total);
    },
  },
  "two-expectations": {
    screen: "results",
    places: ["예상 두 개"],
    holds: ({ results }) => results.expectations.length === 2,
  },

  // ---------------------------------------------------------------- 실행 기록
  // 무엇을 옮겼는지(translated)는 시행의 응답에 있다. 그것이 고른 기록과 같은지는 302개를 그리는 테스트(tests/trials)가 본다
  "featured-translated": {
    screen: "runs",
    places: ["고른 기록 여섯 개는 한국어로 옮겨 두었습니다."],
    holds: ({ runs }) => runs.featured.length === 6,
  },
  "only-featured-translated": {
    screen: "runs",
    places: ["한국어로 옮긴 것은 고른 기록 여섯 개입니다."],
    holds: ({ runs }) => runs.featured.length === 6,
  },
  "six-featured": {
    screen: "runs",
    places: ["보여 주려고 고른 기록 여섯 개"],
    holds: ({ runs }) => runs.featured.length === 6,
  },
  "featured-names": {
    screen: "runs",
    places: Array<string>(6).fill("□"),
    holds: (r) =>
      r.runs.featured.every(({ name, ref }) => {
        const run = r.runs.runs.find((x) => x.run === ref.run);
        const trial = run?.trials.find((t) => t.task === ref.task && t.trial === ref.trial);
        return run !== undefined && trial !== undefined && (FEATURED[name]?.(run, trial, r) ?? false);
      }),
  },
  "all-test-trials": {
    screen: "runs",
    places: ["시험 집합 세 실행의 □시행은 모두 고를 수 있습니다. 개발 집합은 고른 기록만 있습니다."],
    holds: (r) => {
      const [test, others] = [r.runs.runs.filter((run) => run.split === "test"), r.runs.runs.filter((run) => run.split !== "test")];
      const featured = trialsOf(r.runs.featured.map(({ ref }) => ref));
      return (
        test.length === 3 &&
        test.every((run) => run.origin === "final") &&
        others.every((run) => run.origin === "excerpt" && run.trials.every(({ task, trial }) => featured.has(`${run.run} ${task} ${String(trial)}`))) &&
        sum(test.map((run) => run.trials.length)) === sum(split(r, "test").rows.map((row) => n(row.n_trials)))
      );
    },
  },

  // ---------------------------------------------------------------- 게이트
  "seven-gates": {
    screen: "gates",
    places: ["게이트 일곱 개"],
    holds: ({ gates }) => gates.gates.length === 7,
  },
  "recorded-counted": {
    screen: "gates",
    places: ["기록만 하는 조건에서 막았을 호출도 차단으로 셌습니다."],
    holds: ({ gates: { gates, totals } }) => {
      const blocks = sum(gates.map((gate) => n(gate.counts.would_block)));
      return blocks === n(totals.would_block) && blocks > sum(gates.map((gate) => n(gate.counts.enforced)));
    },
  },
  "blocks-right": {
    screen: "gates",
    places: ["차단 판정이 옳았습니다", "막았거나 막았을 호출 전부를 정책 원문과 초기 DB로 다시 판정했습니다."],
    holds: ({ gates: { precision, totals } }) => same([precision.correct, precision.total, totals.would_block].map(n)),
  },
  "few-gates-blocked": {
    screen: "gates",
    places: ["차단은 게이트 □개와 과제 □개에서만 나왔습니다. 나머지 게이트 □개가 얼마나 정확한지는 이 자료로 말할 수 없습니다."],
    // 과제의 수는 다른 응답으로 다시 셀 수 없다. eval.curated가 요약 파일에서 세고 테스트가 다시 만들어 견준다
    holds: ({ gates: { gates, scope } }) => {
      const blocking = gates.filter((gate) => n(gate.counts.would_block) >= 1).length;
      return blocking === n(scope.blocking_gates) && blocking < gates.length;
    },
  },
  "failures-unjudged": {
    screen: "gates",
    places: ["□의 실패 □개 가운데 □개는 게이트가 판정하지 않는 종류였습니다."],
    holds: ({ gates: { unjudged_failures: f }, limits }) => {
      const written = limits.groups.flatMap((group) => group.items).find((item) => item.id === "failures_not_judged")?.body.numbers;
      return n(f.count) >= 1 && n(f.count) <= n(f.total) && written?.total?.value === n(f.total) && written.n?.value === n(f.count);
    },
  },
  "destination-ran": {
    screen: "gates",
    places: ["시험 집합에서는 예약의 목적지를 바꾼 호출이 □개 시행에서 그대로 실행됐습니다."],
    holds: (r) => n(r.gates.uncovered_trials) >= 1 && sum(violation(r, 111).by_condition.map((c) => n(c.trials))) === n(r.gates.uncovered_trials),
  },
} satisfies Record<string, ClaimEntry>;

export type ClaimId = keyof typeof CLAIMS;
