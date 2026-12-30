import { expect, it } from "vitest";
import type { ActivityItem } from "../api/types.ts";
import { handlingOf, isNamed, remainingOf, remainingText, targetOf, verdictOf, waitingLook } from "./rules.ts";

const item = (change: Partial<ActivityItem>) => ({ kind: "decision", verdict: "allow", outcome: "executed", gates: [], arguments: {}, ...change }) as ActivityItem;

it("대상: 예약 번호, 없으면 사용자 ID. 목록에 없는 도구의 인자는 보지 않는다", () => {
  const both = { reservation_id: "ABC123", user_id: "mia" };
  expect(targetOf(item({ arguments: both }))).toBe("ABC123");
  expect(targetOf(item({ kind: "guard_error", arguments: both }))).toBe("ABC123");
  expect(targetOf(item({ arguments: { user_id: "mia" } }))).toBe("mia");
  expect(targetOf(item({ kind: "unknown_tool", arguments: both }))).toBe("목록에 없는 도구");
  for (const args of [{}, { reservation_id: null }, { reservation_id: { a: 1 } }]) expect(targetOf(item({ arguments: args }))).toBe("");
});

it("판정과 게이트", () => {
  const unsure = [{ gate_id: "g", outcome: "undecidable" }];
  expect(verdictOf(item({ gates: unsure })).text).toBe("통과");
  expect(verdictOf(item({ verdict: "block" }))).toEqual({ text: "차단", alarm: true, dashed: false });
  expect(verdictOf(item({ verdict: "needs_approval", gates: unsure })).text).toBe("판정 불가");
  expect(verdictOf(item({ verdict: "needs_approval" })).text).toBe("승인 필요");
  expect(verdictOf(item({ kind: "unknown_tool" })).text).toBe("차단");
  expect([waitingLook({ gates: [] }).text, waitingLook({ gates: [{ gate_id: "g", undecidable_reason: null, undecidable_reason_ko: null }] }).text]).toEqual(["승인 필요", "판정 불가"]);
  const named = (change: Partial<ActivityItem>) => ["allow", "block", "undecidable"].filter((outcome) => isNamed(item(change), outcome));
  expect(named({})).toEqual(["allow", "block", "undecidable"]);
  expect(named({ verdict: "block" })).toEqual(["block"]);
  expect(named({ verdict: "needs_approval" })).toEqual(["undecidable"]);
  expect([named({ kind: "unknown_tool" }), named({ kind: "guard_error" })]).toEqual([[], []]);
});

it("처리: 표에 없는 값은 그대로 쓴다", () => {
  expect(handlingOf(item({ verdict: "needs_approval" }))).toBe("승인 뒤 도구가 실행했습니다");
  expect(handlingOf(item({ kind: "guard_error", outcome: null }))).toBe("처리 결과가 기록되지 않았습니다");
  expect(handlingOf(item({ kind: "unknown_tool", outcome: "executed" }))).toBe("executed");
});

it("남은 시간", () => {
  expect([102_000, 101_001, 60_000, 42_000, 999, 1, 0, -5000].map(remainingText)).toEqual(["1분 42초", "1분 42초", "1분 0초", "42초", "1초", "1초", "0초", "0초"]);
  expect(remainingOf("2026-01-01T00:01:42.000+00:00", "2026-01-01T00:00:00.500+00:00", 1500)).toBe(100_000);
});
