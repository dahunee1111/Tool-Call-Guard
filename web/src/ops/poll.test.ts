import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { startPoll, type Outcome, type Poll } from "./poll.ts";

let visible = "visible";
const look = (state: string) => {
  visible = state;
  document.dispatchEvent(new Event("visibilitychange"));
};
let poll: Poll;
let answers: ((value: number) => void)[];
let signals: AbortSignal[];
let shown: Outcome<number>[];
const start = () => {
  poll = startPoll<number>(
    (signal) => {
      signals.push(signal);
      return new Promise((resolve) => answers.push(resolve));
    },
    (outcome) => shown.push(outcome),
  );
};
const answer = async (nth: number, value: number) => {
  answers[nth]?.(value);
  await vi.advanceTimersByTimeAsync(0);
};

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visible as DocumentVisibilityState);
  [visible, answers, signals, shown] = ["visible", [], [], []];
});
afterEach(() => {
  poll.stop();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("바로 읽고 2초마다 읽는다. 앞의 요청이 끝나지 않았으면 건너뛴다", async () => {
  start();
  expect(answers.length).toBe(1);
  await vi.advanceTimersByTimeAsync(6000);
  expect(answers.length).toBe(1);
  await answer(0, 1);
  await vi.advanceTimersByTimeAsync(1999);
  expect(answers.length).toBe(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(answers.length).toBe(2);
  expect(shown).toEqual([{ data: 1 }]);
});

it("가려지면 멈추고, 다시 보이면 바로 한 번 읽는다", async () => {
  start();
  await answer(0, 1);
  look("hidden");
  await vi.advanceTimersByTimeAsync(20_000);
  expect(answers.length).toBe(1);
  look("visible");
  expect(answers.length).toBe(2);
  await answer(1, 2);
  await vi.advanceTimersByTimeAsync(2000);
  expect(answers.length).toBe(3);
});

it("가려진 채로 열리면 보일 때까지 읽지 않는다", async () => {
  visible = "hidden";
  start();
  await vi.advanceTimersByTimeAsync(5000);
  expect(answers.length).toBe(0);
  look("visible");
  expect(answers.length).toBe(1);
});

it("now는 걸린 요청을 버리고 새로 읽는다. 버린 답은 쓰지 않는다", async () => {
  start();
  poll.now();
  expect([signals[0]?.aborted, signals[1]?.aborted]).toEqual([true, false]);
  await answer(0, 1);
  await answer(1, 2);
  expect(shown).toEqual([{ data: 2 }]);
});

it("멈추면 걸린 요청을 끊고 더 읽지 않는다", async () => {
  start();
  poll.stop();
  expect(signals[0]?.aborted).toBe(true);
  await answer(0, 1);
  look("visible");
  await vi.advanceTimersByTimeAsync(9000);
  expect([answers.length, shown.length]).toEqual([1, 0]);
});
