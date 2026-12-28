/** 실제 서버와 실제 스냅숏 파일을 두 구현으로 모두 읽어 비교한다. npm run snapshot 뒤에 돌린다. */
import { readFile } from "node:fs/promises";
import { afterAll, beforeAll, expect, it } from "vitest";
import { createSource, type Fetcher, type Load, type Source } from "../../src/api/source.ts";
import { startGuardServer, type GuardServer } from "../support/guardServer.ts";

const SCREENS = ["meta", "overview", "results", "gates", "limits", "runs"] as const;
const PUBLIC = new URL("../../public/", import.meta.url);
const signal = new AbortController().signal;

let server: GuardServer;
beforeAll(async () => {
  server = await startGuardServer(8792);
}, 90_000);
afterAll(() => server.stop());

it("두 구현이 읽은 값이 모두 같다", { timeout: 120_000 }, async () => {
  const read = { files: [] as string[], server: [] as string[] };
  const fromFile: Fetcher = async (url) => {
    read.files.push(url);
    return new Response(await readFile(new URL(url, PUBLIC)));
  };
  const fromServer: Fetcher = (url, init) => {
    read.server.push(url);
    return fetch(url, init);
  };
  const snapshot = createSource({ kind: "snapshot" }, fromFile);
  const live = createSource({ kind: "live", server: server.url }, fromServer);
  async function same(pick: (source: Source) => Load<unknown>) {
    const [a, b] = await Promise.all([pick(snapshot)(signal), pick(live)(signal)]);
    expect(a).toStrictEqual(b);
  }

  for (const name of SCREENS) await same((source) => source[name]);
  const { runs } = await live.runs(signal);
  const refs = runs.flatMap((r) => r.trials.map((t) => ({ run: r.run, task: t.task, trial: String(t.trial) })));
  for (const ref of refs) await same((source) => source.trial(ref));

  const listed = (await readFile(new URL("../../../results/snapshot.sha256", import.meta.url), "utf8")).trimEnd().split("\n");
  expect(new Set(read.files)).toEqual(new Set(listed.map((line) => `data/${line.slice(66)}`)));
  expect(new Set(read.server)).toEqual(new Set(listed.map((line) => `${server.url}/${line.slice(66).replace(/\.json$/, "")}`)));
  console.log(`snapshot과 live 비교: ${String(SCREENS.length + refs.length)}개가 모두 같다`);
});
