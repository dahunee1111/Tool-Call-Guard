import { expect, it } from "vitest";
import type { Step, StepDecision, TrialSummary } from "../api/types.ts";
import { At } from "./at.ts";
import { show } from "./rules.ts";
import { itemsOf, outcomeName, stampOf, stateOf, trialOption, verdictOf, type WriteCall } from "./steps.ts";

const gate = (outcome: string) => ({ gate_id: outcome, outcome, reason: null, hint: null, reason_ko: null, hint_ko: null, rule_refs: [], policy_lines: [], undecidable_reason: null, undecidable_reason_ko: null });
const decided = (change: Partial<StepDecision>, ...outcomes: string[]): StepDecision => ({ would_block: false, enforced: false, withheld: false, gates: outcomes.map(gate), ...change });
const step = (kind: Step["kind"], id: string | null = null, more: Partial<Step> = {}): Step => ({ index: 0, message_index: 0, kind, call_id: id, ...more });
const items = (...steps: Step[]) => itemsOf(new At(steps));

it("도장은 막음, 막았을 호출, 판정 불가, 통과의 차례로 본다", () => {
  expect(stampOf(decided({ would_block: true, enforced: true }, "undecidable", "block"))).toEqual({ text: "차단", alarm: true, dashed: false });
  expect(stampOf(decided({ would_block: true }, "undecidable", "block"))).toEqual({ text: "막았을 호출", alarm: true, dashed: true });
  expect(stampOf(decided({}, "allow", "undecidable"))).toEqual({ text: "판정 불가", alarm: false, dashed: true });
  expect(stampOf(decided({}, "allow"))).toEqual({ text: "통과", alarm: false, dashed: false });
  expect(stampOf(decided({})).text).toBe("통과");
});

it("상태 줄", () => {
  const state = (decision: StepDecision, result?: boolean) => {
    const write: WriteCall = { number: 1, decision: new At(step("gate_decision", "a", { decision })) };
    if (result !== undefined) write.result = new At(step("tool_result", "a", { is_error: result }));
    const { before, outcome, failed } = stateOf(write);
    return [`${before} ${outcome}`.trim(), failed];
  };
  expect(state(decided({ would_block: true, enforced: true }, "block"))).toEqual(["도구에 전달하지 않았습니다.", false]);
  expect(state(decided({ withheld: true }, "allow"))).toEqual(["같은 메시지의 다른 호출이 막혀 함께 전달하지 않았습니다.", false]);
  expect(state(decided({}, "allow"), false)).toEqual(["도구가 실행했습니다.", false]);
  expect(state(decided({}, "allow"), true)).toEqual(["도구가 오류를 돌려줬습니다.", true]);
  expect(state(decided({ would_block: true }, "block"), false)).toEqual(["기록만 하는 조건이라 막지 않았습니다. 도구가 실행했습니다.", false]);
  expect(state(decided({}, "undecidable"), true)).toEqual(["게이트가 정하지 못해 막지 않았습니다. 도구가 오류를 돌려줬습니다.", true]);
  expect(state(decided({}, "undecidable"))).toEqual(["게이트가 정하지 못해 막지 않았습니다.", false]);
});

it("한 호출의 단계를 묶고, 모르는 묶음은 있는 것만 그린다", () => {
  const found = items(
    step("user"),
    step("tool_call", "a"), step("tool_call", "b"), step("gate_decision", "b"),
    step("tool_result", "a"), step("tool_result", "b"),
    step("blocked_call", "c"), step("gate_decision", "c"), step("block_message", "c"), step("replan"),
    step("agent"),
    step("gate_decision", "d"), // 호출이 없다
    step("tool_result", "e"), // 호출이 없다
    step("tool_call"), // 이름이 없다
  );
  expect(found.map(({ kind, at }) => `${kind} ${at.path}`)).toEqual([
    "message /0", "call /1", "write /2", "result /4", "write /6", "message /10", "write /11", "result /12", "call /13",
  ]);
  const writes = found.flatMap((item) => (item.kind === "write" ? [item.write] : []));
  expect(writes.map(({ number, call, decision, sent, result }) => [number, call?.path, decision?.path, sent?.path, result?.path])).toEqual([
    [1, "/2", "/3", undefined, "/5"],
    [2, "/6", "/7", "/8", undefined],
    [3, undefined, "/11", undefined, undefined],
  ]);
});

it("결과 줄의 다섯 경우", () => {
  const verdict = (passed: boolean, db: number | null, communicate: number | null) => verdictOf({ passed, db, communicate });
  expect(verdict(true, 1, 1)).toBe("과제 통과. 끝난 뒤의 예약 DB가 정답과 같습니다.");
  expect(verdict(false, 0, 1)).toBe("과제 실패. 끝난 뒤의 예약 DB가 정답과 다릅니다.");
  expect(verdict(false, 0, 0)).toBe("과제 실패. 끝난 뒤의 예약 DB가 정답과 다르고, 사용자에게 알려야 할 값도 말하지 않았습니다.");
  expect(verdict(false, 1, 0)).toBe("과제 실패. 예약 DB는 정답과 같지만 사용자에게 알려야 할 값을 말하지 않았습니다.");
  expect(verdict(false, null, null)).toBe("채점되지 않았습니다. 대화가 중간에 멈췄습니다.");
});

it("시행 고르기의 글", () => {
  const option = (passed: boolean, enforced: number, would_block: number) =>
    trialOption({ task: "1", trial: 4, passed, failure_type: null, counts: { messages: 1, write_calls: 1, would_block, enforced, undecidable: 0, replans: 0, duration_s: 1 } } satisfies TrialSummary);
  expect(option(true, 1, 1)).toBe("시행 4 (통과, 차단 1번)");
  expect(option(false, 0, 1)).toBe("시행 4 (실패, 막았을 호출 1번)");
  expect(option(true, 0, 0)).toBe("시행 4 (통과)");
});

it("그 밖의 표시", () => {
  expect(["allow", "block", "undecidable", "새 판정", "constructor"].map(outcomeName)).toEqual(["통과", "차단", "판정 불가", "새 판정", "constructor"]);
  expect(["allow", "block"].map((o) => show("outcomeRecorded", o))).toEqual(["통과", "차단 (기록만)"]);
  expect([35.66746910000802, 17.04, 0].map((s) => show("seconds", s))).toEqual(["35.7초", "17.0초", "0.0초"]);
  expect(show("messageNumber", 0)).toBe("[0]");
  expect((["dev", "focus", "test"] as const).map((s) => show("split", s))).toEqual(["개발 집합", "집중 실험", "시험 집합"]);
});
