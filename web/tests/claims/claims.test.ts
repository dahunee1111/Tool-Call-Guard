/** 결과에 기댄 문장이 지금의 응답에서 참이고, 값이 달라지면 거짓이 되는지 본다. npm run snapshot 뒤에 돌린다. */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { Num } from "../../src/api/types.ts";
import { CLAIMS, type ClaimId, type Responses } from "../../src/claims.ts";
import { AXIS } from "../../src/parts/axis.ts";

const read = (name: string): unknown => JSON.parse(readFileSync(new URL(`../../public/data/v1/report/${name}.json`, import.meta.url), "utf8"));
const snapshot = { meta: read("meta"), overview: read("overview"), results: read("results"), runs: read("runs"), gates: read("gates"), limits: read("limits") } as Responses;

/** 있어야 하는 항목. 없으면 던진다. */
function the<T>(value: T | undefined): T {
  if (value === undefined) throw new Error("응답에 없는 자리다");
  return value;
}
const add = (num: Num, by = 1) => (num.value = the(num.value ?? undefined) + by);
const dev = (r: Responses) => the(r.results.splits[0]);
const test = (r: Responses) => the(r.results.splits[1]);
const uncovered = (r: Responses, i: number) => the(r.results.uncovered_violations[i]);
const group = (r: Responses, name: string) => the(r.results.failures.groups.find((g) => g.name === name));

/** 문장마다, 거짓으로 만드는 변경. 문장이 여러 가지를 말하면 그만큼 둔다. */
const featured = (r: Responses, index: number) => {
  const { run, task, trial } = the(r.runs.featured[index]).ref;
  return the(r.runs.runs.find((x) => x.run === run)?.trials.find((t) => t.task === task && t.trial === trial));
};

const runOf = (r: Responses, name: string) => the(r.meta.runs.find((run) => run.run === name));

const limitNumbers = (r: Responses) => the(r.limits.groups.flatMap((g) => g.items).find((item) => item.id === "failures_not_judged")).body.numbers;

const BREAKS: Record<ClaimId, Record<string, (r: Responses) => unknown>> = {
  "dev-violations": {
    "A와 E의 순서가 바뀜": (r) => r.overview.covered_violations.reverse(),
    "A가 막았음": (r) => add(the(r.overview.covered_violations[0]).blocked_trials),
    "E가 막은 것이 0": (r) => (the(r.overview.covered_violations[1]).blocked_trials.value = 0),
    "시행 수가 다름": (r) => add(the(r.overview.covered_violations[1]).n_trials),
    "시험 집합 실행임": (r) => (the(r.overview.covered_violations[0]).run = "d26_A_test"),
    "A의 실행이 막음": (r) => (runOf(r, "d24_s4_A_dev").mode = "enforce"),
    "E의 실행이 기록만 함": (r) => (runOf(r, "d25_E_dev").mode = "record"),
    "막을 때가 더 많음": (r) => (the(r.overview.covered_violations[1]).violation_trials.value = 7),
  },
  "recovery-c-e": { "D와 E": (r) => (the(r.overview.recovery[0]).condition = "D") },
  "gold-split": { "합이 다름": (r) => add(r.overview.gold_replay.total) },
  "not-raised": {
    "시험 집합의 하한이 0": (r) => (the(r.overview.main_comparisons[1]).interval.low.value = 0),
    "개발 집합의 상한이 음수": (r) => (the(r.overview.main_comparisons[0]).interval.high.value = -0.001),
    "대표 비교가 아님": (r) => (the(r.overview.main_comparisons[0]).role = "보조"),
    "하나뿐임": (r) => r.overview.main_comparisons.pop(),
  },
  "uncovered-total": {
    "수가 다름": (r) => add(r.overview.uncovered_trials),
    "E가 0": (r) => (the(uncovered(r, 0).by_condition[2]).trials.value = 0),
    "조건이 둘": (r) => r.results.uncovered_violations.map((v) => v.by_condition.shift()),
  },
  "test-once": { "시험 집합 A를 두 번": (r) => r.meta.runs.push({ ...the(r.meta.runs.find((run) => run.run === "d26_A_test")), run: "again" }) },
  example: {
    "첫 호출이 통과함": (r) => (the(r.overview.example.calls[0]).blocked = false),
    "호출이 하나": (r) => r.overview.example.calls.pop(),
    "다른 실행": (r) => (r.overview.example.ref.run = "d25_focus_C"),
  },
  "key-violations": {
    "A의 실행이 막음": (r) => (runOf(r, "d24_s4_A_dev").mode = "enforce"),
    "E의 실행이 기록만 함": (r) => (runOf(r, "d25_E_dev").mode = "record"),
    "시행 수가 다름": (r) => add(the(dev(r).covered_violations[3]).n_trials),
    "A가 없음": (r) => dev(r).covered_violations.splice(0, 2),
  },
  "key-recovery": {
    "이유만 돌려줌": (r) => (runOf(r, "d25_focus_E").feedback_level = "with_reason"),
    "막지 않음": (r) => (runOf(r, "d25_focus_E").mode = "record"),
    "집중 실험이 아님": (r) => (the(r.results.recovery[2]).run = "d25_E_dev"),
  },
  "key-difference": {
    "대표 비교가 아님": (r) => (the(test(r).comparisons[0]).role = "보조"),
    "비교가 없음": (r) => test(r).comparisons.shift(),
  },
  "key-failures": {
    "묶음의 합이 다름": (r) => add(group(r, "인자 오류").total),
    "실패한 시행 수가 다름": (r) => (the(test(r).rows[0]).final.value = 0.8),
    "실행이 둘": (r) => test(r).rows.pop(),
  },
  "recovery-chart": {
    "한 구간만 90%": (r) => (the(r.results.recovery[1]).interval.confidence.value = 0.9),
    "측정 정보가 90%": (r) => (r.results.measurement.bootstrap.confidence.value = 0.9),
    "마지막이 E가 아님": (r) => r.results.recovery.reverse(),
  },
  "five-times": {
    "반복이 4": (r) => (r.results.measurement.num_trials.value = 4),
    "한 행의 시행 수가 다름": (r) => add(the(test(r).rows[2]).n_trials),
  },
  "same-trial-count": {
    "표의 한 행": (r) => add(the(dev(r).rows[3]).n_trials),
    "다루는 위반의 한 행": (r) => add(the(test(r).covered_violations[1]).n_trials),
    "다루지 않는 위반의 한 행": (r) => add(the(uncovered(r, 0).by_condition[1]).n_trials),
  },
  "guard-zero": {
    "개발 E에서 1": (r) => add(the(dev(r).covered_violations[3]).violation_trials),
    "개발 E가 막은 것이 0": (r) => (the(dev(r).covered_violations[3]).blocked_trials.value = 0),
    "시험 E가 막음": (r) => add(the(test(r).covered_violations[2]).blocked_trials),
  },
  "guard-uncovered": { "E가 0": (r) => (the(uncovered(r, 0).by_condition[2]).trials.value = 0) },
  "test-violations-rare": {
    "B가 2": (r) => add(the(test(r).covered_violations[1]).violation_trials),
    "A가 0": (r) => (the(test(r).covered_violations[0]).violation_trials.value = 0),
  },
  "changed-destination": {
    "다른 줄": (r) => (uncovered(r, 0).policy_line = 112),
    "85줄에만 있는 시행": (r) => (the(the(uncovered(r, 1).by_condition[0]).found[0]).trial = 0),
  },
  "baggage-fee": {
    "E에도 있음": (r) => add(the(uncovered(r, 1).by_condition[2]).trials),
    "다른 시행": (r) => (the(the(uncovered(r, 1).by_condition[1]).found[0]).trial = 3),
  },
  "held-back": { "후보가 아니었음": (r) => (uncovered(r, 1).held_candidate = "") },
  "not-before-test": { "전에 나옴": (r) => add(uncovered(r, 0).before_test.calls) },
  "recovery-better": {
    "C가 모두 통과": (r) => (the(r.results.recovery[0]).passed.value = the(r.results.recovery[0]).n.value),
    "E가 C보다 낮음": (r) => (the(r.results.recovery[2]).rate.value = 0.6),
    "절반이 안 됨": (r) => ((the(r.results.recovery[0]).rate.value = 0.1), (the(r.results.recovery[2]).rate.value = 0.5)),
  },
  "focus-size": {
    "과제 수가 다름": (r) => add(the(r.results.recovery[1]).n_tasks),
    "시행 수가 다름": (r) => add(the(r.results.recovery[2]).trials_per_task),
  },
  "within-noise": {
    "차이가 잡음보다 큼": (r) => (the(dev(r).comparisons[0]).diff.value = 0.05),
    "시험 집합의 구간이 0 위": (r) => (the(test(r).comparisons[0]).interval.low.value = 0.01),
    "위반이 10분의 1": (r) => (the(dev(r).covered_violations[1]).violation_trials.value = 15),
  },
  conditions: {
    "순서가 바뀜": (r) => dev(r).rows.reverse(),
    "E가 이유만 줌": (r) => (the(r.meta.runs.find((run) => run.run === "d25_E_dev")).feedback_level = "with_reason"),
    "A가 막음": (r) => (the(r.meta.runs[0]).mode = "enforce"),
  },
  "none-stopped": {
    "표의 한 행": (r) => add(the(test(r).rows[1]).not_scored),
    "집중 실험": (r) => add(the(r.results.recovery[1]).not_scored),
  },
  "test-a-once": { "두 번": (r) => test(r).rows.push(the(test(r).rows[0])) },
  "one-confidence": {
    "한 비교만 90%": (r) => (the(test(r).comparisons[2]).interval.confidence.value = 0.9),
    "측정 정보가 90%": (r) => (r.results.measurement.bootstrap.confidence.value = 0.9),
  },
  "all-cross-zero": {
    "하한이 0": (r) => (the(dev(r).comparisons[3]).interval.low.value = 0),
    "여섯 개": (r) => dev(r).comparisons.pop(),
  },
  "comparison-roles": {
    "대표가 보조로": (r) => (the(test(r).comparisons[0]).role = "보조"),
    "보조가 빠짐": (r) => test(r).comparisons.pop(),
    "잡음 바닥의 두 쪽이 다른 조건": (r) => (the(dev(r).rows[1]).condition = "B"),
    "두 쪽이 같은 조건인데 보조": (r) => (the(dev(r).rows[2]).condition = "A"),
  },
  "other-failures": { "모두 게이트가 다룸": (r) => (r.results.failures.covered_by_gates.value = r.results.failures.total.value) },
  "failure-groups": {
    "묶음의 합이 다름": (r) => add(group(r, "인자 오류").total),
    "조건별 합이 다름": (r) => add(the(r.results.failures.by_condition.B)),
    "정책 위반보다 많이 다룸": (r) => (r.results.failures.covered_by_gates.value = 8),
    "이름이 바뀜": (r) => (group(r, "맞는 유형 없음").name = "기타"),
  },
  "omissions-ambiguous": { "하나는 분명함": (r) => add(the(group(r, "누락").types[0]).ambiguous_trials, -1) },
  "two-expectations": { "하나뿐": (r) => r.results.expectations.pop() },
  "featured-translated": { "다섯": (r) => r.runs.featured.pop() },
  "only-featured-translated": { "다섯": (r) => r.runs.featured.pop() },
  "six-featured": { "다섯": (r) => r.runs.featured.pop() },
  "featured-names": {
    "고쳐서 통과한 시행이 실패": (r) => (featured(r, 0).passed = false),
    "이유도 준 실행": (r) => (the(r.runs.runs.find((run) => run.run === "d25_focus_C")).feedback_level = "with_reason"),
    "위반이 없음": (r) => (featured(r, 2).counts.would_block = 0),
    "게이트가 막았을 호출": (r) => (featured(r, 3).counts.would_block = 1),
    "다루지 않는 위반에 없음": (r) => r.results.uncovered_violations.map((v) => (v.by_condition = [])),
    "판정 불가가 0": (r) => (featured(r, 4).counts.undecidable = 0),
    "쓰기 호출이 있음": (r) => (featured(r, 5).counts.write_calls = 1),
    "모르는 이름": (r) => (the(r.runs.featured[1]).name = "새 이름"),
  },
  "all-test-trials": {
    "시험 실행이 둘": (r) => r.runs.runs.pop(),
    "시험 실행이 발췌": (r) => (the(r.runs.runs.at(-1)).origin = "excerpt"),
    "시행 하나가 빠짐": (r) => the(r.runs.runs.at(-1)).trials.pop(),
    "고르지 않은 개발 기록": (r) => the(r.runs.runs[0]).trials.push({ ...featured(r, 1), trial: 2 }),
  },
  "seven-gates": { "여섯": (r) => r.gates.gates.pop() },
  "recorded-counted": {
    "합계가 다름": (r) => add(r.gates.totals.would_block),
    "모두 실제로 막음": (r) => r.gates.gates.map(({ counts }) => (counts.enforced.value = counts.would_block.value)),
  },
  "blocks-right": {
    "하나가 틀림": (r) => add(r.gates.precision.correct, -1),
    "차단이 더 많음": (r) => add(r.gates.totals.would_block),
  },
  "few-gates-blocked": {
    "차단이 나온 게이트가 하나 더 있음": (r) => add(the(r.gates.gates[0]).counts.would_block),
    "적힌 수가 다름": (r) => add(r.gates.scope.blocking_gates),
    "모든 게이트에서 나옴": (r) => {
      r.gates.gates = r.gates.gates.filter(({ counts }) => counts.would_block.value !== 0);
    },
  },
  "failures-unjudged": {
    "0개": (r) => {
      r.gates.unjudged_failures.count.value = 0;
      the(limitNumbers(r).n).value = 0;
    },
    "전체보다 많음": (r) => {
      r.gates.unjudged_failures.count.value = 56;
      the(limitNumbers(r).n).value = 56;
    },
    "한계 화면의 수와 다름": (r) => add(the(limitNumbers(r).n), -1),
    "한계 화면의 전체와 다름": (r) => add(the(limitNumbers(r).total)),
    "한계 화면에 항목이 없음": (r) => r.limits.groups.splice(1, 1),
  },
  "destination-ran": {
    "0개": (r) => {
      r.gates.uncovered_trials.value = 0;
      uncovered(r, 0).by_condition.forEach(({ trials }) => (trials.value = 0));
    },
    "결과 화면의 수와 다름": (r) => add(the(uncovered(r, 0).by_condition[1]).trials),
  },
};

describe.each(Object.entries(CLAIMS))("%s", (id, { holds }) => {
  it("지금의 응답에서 참이다", () => {
    expect(holds(snapshot)).toBe(true);
  });

  it.each(Object.entries(BREAKS[id as ClaimId]))("거짓이 된다: %s", (_, change) => {
    const changed = structuredClone(snapshot);
    change(changed);
    expect(holds(changed)).toBe(false);
  });
});

it("모든 구간이 그림의 축 안에 있다", () => {
  const ends = snapshot.results.splits.flatMap((s) => s.comparisons).flatMap(({ interval }) => [the(interval.low.value ?? undefined), the(interval.high.value ?? undefined)]);
  expect(ends.length).toBe(14);
  expect(Math.min(...ends) * 100).toBeGreaterThanOrEqual(AXIS.from);
  expect(Math.max(...ends) * 100).toBeLessThanOrEqual(AXIS.to);
});
