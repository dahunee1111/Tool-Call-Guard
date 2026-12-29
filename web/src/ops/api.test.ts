import { expect, it, vi } from "vitest";
import { createOperatorApi, RequestError, type OpsFetcher } from "./api.ts";
import { canBeKey, Session } from "./session.ts";

const KEY = "k".repeat(40);
const { signal } = new AbortController();
const failing = async (answer: () => Promise<Response>) => {
  const error: unknown = await createOperatorApi("http://guard", answer).pending(KEY, signal).catch((e: unknown) => e);
  expect(error).toBeInstanceOf(RequestError);
  expect(JSON.stringify([String(error), (error as RequestError).stack])).not.toContain(KEY);
  expect((error as RequestError).cause).toBeUndefined();
  return (error as RequestError).kind;
};

it("키는 헤더로만 보낸다", async () => {
  const fetcher = vi.fn<OpsFetcher>(() => Promise.resolve(new Response("{}")));
  const api = createOperatorApi("http://guard", fetcher);
  await api.pending(KEY, signal);
  await api.activity(KEY, signal);
  await api.decide(KEY, "a/b", "reject", "이름");
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual(["http://guard/v1/approvals?status=pending", "http://guard/v1/activity", "http://guard/v1/approvals/a%2Fb/reject"]);
  for (const [, init] of fetcher.mock.calls) expect((init.headers as Record<string, string>).Authorization).toBe(`Bearer ${KEY}`);
  expect(fetcher.mock.calls[2]?.[1]).toMatchObject({ method: "POST", body: '{"by":"이름"}' });
});

it("실패의 종류를 가르고, 오류에 키가 없다", async () => {
  const status = (code: number) => () => Promise.resolve(new Response("{}", { status: code }));
  expect(await Promise.all([401, 403, 404, 409, 422, 500].map((code) => failing(status(code))))).toEqual(["wrong-key", "not-operator", "gone", "gone", "failed", "failed"]);
  expect(await failing(() => Promise.reject(new TypeError(`bad header ${KEY}`)))).toBe("failed");
  expect(await failing(() => Promise.resolve(new Response("<html>")))).toBe("failed");
});

it("키의 모양과 메모리", () => {
  expect([KEY, "a b", "키", ""].map(canBeKey)).toEqual([true, false, false, false]);
  const session = new Session();
  const heard = vi.fn();
  const stop = session.subscribe(heard);
  session.change({ by: "이름" });
  session.change({ key: KEY });
  stop();
  session.change({ key: "" });
  expect(session.read()).toEqual({ key: "", by: "이름" });
  expect(heard).toHaveBeenCalledTimes(2);
});
