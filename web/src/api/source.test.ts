import { describe, expect, it, vi } from "vitest";
import { createSource, LoadError, type Fetcher, type Source } from "./source.ts";

const signal = () => new AbortController().signal;
const SCREENS = ["meta", "overview", "results", "gates", "limits", "runs"] as const;
const REF = { run: "d26_A_test", task: "37", trial: "4" };

async function urls(source: (fetcher: Fetcher) => Source) {
  const fetcher = vi.fn<Fetcher>(() => Promise.resolve(new Response("{}")));
  const s = source(fetcher);
  for (const name of SCREENS) await s[name](signal());
  await s.trial(REF)(signal());
  return fetcher.mock.calls.map(([url]) => url);
}

describe("주소", () => {
  it("snapshot은 함께 배포한 파일을 상대 주소로 읽는다", async () => {
    expect(await urls((f) => createSource({ kind: "snapshot" }, f))).toEqual([
      ...SCREENS.map((name) => `data/v1/report/${name}.json`),
      "data/v1/report/runs/d26_A_test/trials/37/4.json",
    ]);
  });

  it.each(["http://localhost:8000", ""])("live는 설정한 서버를 읽는다: %j", async (server) => {
    expect(await urls((f) => createSource({ kind: "live", server }, f))).toEqual([
      ...SCREENS.map((name) => `${server}/v1/report/${name}`),
      `${server}/v1/report/runs/d26_A_test/trials/37/4`,
    ]);
  });

  it.each(["", "..", "a/b", "a\\b", "a%2Fb", "a?b", "a#b", "가", "a b", "a\n"])("이름이 아닌 글자는 요청하지 않고 없음이다: %j", async (bad) => {
    const fetcher = vi.fn<Fetcher>();
    for (const build of [{ kind: "snapshot" }, { kind: "live", server: "" }] as const) {
      const source = createSource(build, fetcher);
      for (const key of ["run", "task", "trial"]) {
        await expect(source.trial({ ...REF, [key]: bad })(signal())).rejects.toMatchObject({ kind: "missing" });
      }
    }
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("답", () => {
  const load = (answer: () => Promise<Response>) => createSource({ kind: "snapshot" }, answer).meta(signal());

  it("JSON을 그대로 준다", async () => {
    expect(await load(() => Promise.resolve(new Response('{"a": [1, "가"]}')))).toEqual({ a: [1, "가"] });
  });

  it.each([
    ["missing", () => Promise.resolve(new Response("{}", { status: 404 }))],
    ["unreachable", () => Promise.resolve(new Response("{}", { status: 500 }))],
    ["unreachable", () => Promise.resolve(new Response("{}", { status: 403 }))],
    ["unreachable", () => Promise.reject(new TypeError("Failed to fetch"))],
    ["malformed", () => Promise.resolve(new Response("<!doctype html>"))],
    ["malformed", () => Promise.resolve(new Response(""))],
  ] as const)("실패를 나눈다: %s", async (kind, answer) => {
    const error: unknown = await load(answer).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(LoadError);
    expect(error).toMatchObject({ kind });
  });

  it("본문을 받다가 끊기면 닿지 못함이다", async () => {
    const broken = new ReadableStream({
      start(controller) {
        controller.error(new TypeError("network error"));
      },
    });
    await expect(load(() => Promise.resolve(new Response(broken)))).rejects.toMatchObject({ kind: "unreachable" });
  });

  it("버린 요청은 실패로 바꾸지 않는다", async () => {
    const controller = new AbortController();
    const source = createSource({ kind: "snapshot" }, (_url, init) => {
      controller.abort();
      return Promise.reject(init.signal.reason as Error);
    });
    await expect(source.meta(controller.signal)).rejects.toMatchObject({ name: "AbortError" });
  });
});
