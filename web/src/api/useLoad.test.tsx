import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LoadError, type Load } from "./source.ts";
import { QUIET_MS, useLoad } from "./useLoad.ts";

/** 손으로 끝내는 요청. */
function requests() {
  const all: { signal: AbortSignal; resolve: (value: string) => void; reject: (error: Error) => void }[] = [];
  const load: Load<string> = (signal) =>
    new Promise((resolve, reject) => {
      all.push({ signal, resolve, reject });
    });
  const at = (i: number) => {
    const found = all[i];
    if (!found) throw new Error(`요청이 ${String(i + 1)}번 나가지 않았다`);
    return found;
  };
  return { load, all, at };
}

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("0.3초 안에 끝나면 불러오는 중을 보이지 않는다", async () => {
  const { load, at } = requests();
  const seen: string[] = [];
  const { result } = renderHook(() => {
    const value = useLoad(load);
    seen.push(value.loaded.status);
    return value;
  });
  await wait(QUIET_MS - 1);
  at(0).resolve("값");
  await wait(1000);
  expect(QUIET_MS).toBe(300);
  expect(result.current.loaded).toEqual({ status: "ready", data: "값" });
  expect(new Set(seen)).toEqual(new Set(["waiting", "ready"]));
});

it("0.3초가 지나면 불러오는 중이고, 끝나면 바뀐다", async () => {
  const { load, at } = requests();
  const { result } = renderHook(() => useLoad(load));
  await wait(QUIET_MS);
  expect(result.current.loaded.status).toBe("loading");
  at(0).resolve("값");
  await wait(0);
  expect(result.current.loaded.status).toBe("ready");
});

it("화면을 떠나면 요청을 버린다", async () => {
  const { load, at } = requests();
  const { unmount } = renderHook(() => useLoad(load));
  expect(at(0).signal.aborted).toBe(false);
  unmount();
  expect(at(0).signal.aborted).toBe(true);
  at(0).reject(new Error("버린 요청의 오류는 보이지 않는다"));
  await wait(1000);
});

it("다른 것을 불러오면 앞의 답을 쓰지 않는다", async () => {
  const first = requests();
  const second = requests();
  const { result, rerender } = renderHook(({ load }) => useLoad(load), { initialProps: { load: first.load } });
  first.at(0).resolve("앞");
  await wait(0);
  expect(result.current.loaded).toEqual({ status: "ready", data: "앞" });
  rerender({ load: second.load });
  expect(result.current.loaded.status).toBe("waiting");
  expect(first.at(0).signal.aborted).toBe(true);
  second.at(0).resolve("뒤");
  await wait(0);
  expect(result.current.loaded).toEqual({ status: "ready", data: "뒤" });
});

it("실패하면 종류를 주고, 다시 시도하면 한 번 더 부른다", async () => {
  const { load, all, at } = requests();
  const { result } = renderHook(() => useLoad(load));
  at(0).reject(new LoadError("missing", "없다"));
  await wait(0);
  expect(result.current.loaded).toEqual({ status: "failed", kind: "missing" });
  act(() => {
    result.current.retry();
  });
  expect(result.current.loaded.status).toBe("waiting");
  expect(all).toHaveLength(2);
  at(1).resolve("값");
  await wait(0);
  expect(result.current.loaded).toEqual({ status: "ready", data: "값" });
});

it("우리 코드의 버그는 불러오기 실패로 숨기지 않는다", async () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const { load, at } = requests();
  renderHook(() => useLoad(load));
  at(0).reject(new RangeError("버그"));
  await expect(wait(0)).rejects.toThrow("버그");
});
