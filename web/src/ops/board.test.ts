import { expect, it } from "vitest";
import type { Approval } from "../api/types.ts";
import { EMPTY, reduce, remainingOn, type Board, type Event, type Lists } from "./board.ts";

const item = (id: string) => ({ approval_id: id, expires_at: "2021-03-04T05:06:17.000+00:00" }) as Approval;
const lists = (...ids: string[]): Lists => ({ approvals: { now: "2021-03-04T05:06:07.000+00:00", items: ids.map(item) }, activity: { items: [] } });
const after = (...events: Event[]) => events.reduce(reduce, EMPTY);
const ids = ({ lists }: Board) => lists?.approvals.items.map(({ approval_id }) => approval_id);
const pressed: Event = { type: "pressed", id: "b", decision: "approve" };

it("남은 시간은 받은 뒤로 흐른 만큼 준다. 새로 받으면 그때부터 다시 센다", () => {
  const read: Event = { type: "read", lists: lists("a"), at: 500_000 };
  expect(remainingOn(after(read), item("a"))).toBe(10_000);
  expect(remainingOn(after(read, { type: "tick", at: 503_000 }), item("a"))).toBe(7000);
  expect(remainingOn(after(read, { type: "tick", at: 511_000 }), item("a"))).toBe(-1000);
  expect(remainingOn(after(read, { type: "tick", at: 503_000 }, { ...read, at: 503_100 }), item("a"))).toBe(10_000);
});

it("답을 기다리는 탑승권은 목록에서 빠져도 제자리에 남고, 답이 오면 빠진다", () => {
  const waiting = after({ type: "read", lists: lists("a", "b", "c"), at: 0 }, pressed, { type: "read", lists: lists("a", "c", "d"), at: 1 });
  expect(ids(waiting)).toEqual(["a", "b", "c", "d"]);
  const done = reduce(waiting, { type: "answered", id: "b", done: true });
  expect([ids(done), done.acting]).toEqual([["a", "c", "d"], {}]);
  const failed = reduce(waiting, { type: "answered", id: "b", done: false });
  expect([ids(failed), failed.acting]).toEqual([["a", "b", "c", "d"], {}]);
});

it("닿지 못하면 받은 목록을 지우고, 다시 읽으면 돌아온다", () => {
  const lost = after({ type: "read", lists: lists("a"), at: 0 }, { type: "unreachable" });
  expect([lost.status, lost.lists]).toEqual(["failed", null]);
  expect(ids(reduce(lost, { type: "read", lists: lists("a"), at: 1 }))).toEqual(["a"]);
  expect(after({ type: "slow" }).status).toBe("loading");
  expect(reduce(lost, { type: "slow" }).status).toBe("failed");
});
