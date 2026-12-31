/** 올린 것을 확인하는 스크립트(scripts/check-site.mjs)를 본다. dist/의 복사본을 내주고, 하나씩 틀리게 한다. */
import { execFile, spawn, type ChildProcess } from "node:child_process";
import { cpSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, expect, it, vi } from "vitest";

const WEB = fileURLToPath(new URL("../../", import.meta.url));
const SITE = "http://127.0.0.1:4175/Tool-Call-Guard/";
const folder = mkdtempSync(join(tmpdir(), "tcg-site-"));
const INFO = join(folder, "data/build-info.json");
const DATA = join(folder, "data/v1/report/meta.json");
const commit = (JSON.parse(readFileSync(join(WEB, "dist/data/build-info.json"), "utf8")) as { commit: string }).commit;
const other = "0".repeat(40);
let server: ChildProcess;

beforeAll(async () => {
  cpSync(join(WEB, "dist"), folder, { recursive: true });
  server = spawn(process.execPath, ["tests/support/static.ts", folder, SITE], { cwd: WEB, stdio: "ignore" });
  await vi.waitFor(async () => { expect((await fetch(SITE)).status).toBe(200); }, { timeout: 10_000, interval: 100 });
  expect(server.exitCode).toBeNull(); // 포트를 쓰는 다른 서버가 답한 것이 아니다
});

afterAll(() => {
  server.kill();
  rmSync(folder, { recursive: true, force: true });
});

const check = (...args: string[]) =>
  new Promise<{ code: number; out: string }>((done) => {
    const child = execFile(process.execPath, ["scripts/check-site.mjs", ...args], { cwd: WEB }, (_, out, err) => {
      done({ code: child.exitCode ?? -1, out: out + err });
    });
  });
const quick = ["--wait", "0.3", "--every", "0.1"];

/** 파일 하나를 바꾸고 돌린 뒤 되돌린다. */
async function changed(path: string, change: (body: Buffer) => string | Buffer, ...args: string[]) {
  const before = readFileSync(path);
  writeFileSync(path, change(before));
  try {
    return await check(SITE, ...args);
  } finally {
    writeFileSync(path, before);
  }
}

it("고치지 않은 것은 통과하고, 내준 데이터를 모두 봤다", async () => {
  const files = readdirSync(join(folder, "data/v1"), { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile());
  for (const args of [[commit, ...quick], []]) {
    const { code, out } = await check(SITE, ...args);
    expect(code, out).toBe(0);
    expect(out).toContain(`데이터 ${String(files.length)}개가 커밋된 목록과 같다`);
    expect(out).toContain("시연 영상과 대표 그림도 같다");
    expect(out).toContain(commit);
  }
});

it("데이터 파일 하나가 다르면 실패하고 이름을 낸다", async () => {
  const { code, out } = await changed(DATA, (body) => `${body.toString("utf8")} `, commit, ...quick);
  expect(code).toBe(1);
  expect(out).toContain("1개가 목록과 다르다");
  expect(out).toContain("v1/report/meta.json: 내용이 다르다");
});

it("커밋이 다르면 실패하고 두 커밋을 낸다", async () => {
  const { code, out } = await check(SITE, other, ...quick);
  expect(code).toBe(1);
  expect(out).toContain(other);
  expect(out).toContain(commit);
});

it("늦게 바뀌면 기다렸다가 통과한다", async () => {
  const before = readFileSync(INFO, "utf8");
  writeFileSync(INFO, before.replace(commit, other));
  const waiting = check(SITE, commit, "--wait", "20", "--every", "0.2");
  await new Promise((done) => setTimeout(done, 1500));
  writeFileSync(INFO, before);
  const { code, out } = await waiting;
  expect(code, out).toBe(0);
});

it.each([".js", ".css"])("index.html이 가리키는 %s 파일이 없으면 실패한다", async (end) => {
  const html = readFileSync(join(folder, "index.html"), "utf8");
  const name = [...html.matchAll(/(?:src|href)="\.\/(assets\/[^"]+)"/g)].map(([, path]) => path ?? "").find((path) => path.endsWith(end)) ?? "";
  const path = join(folder, name);
  renameSync(path, `${path}.gone`);
  const { code, out } = await check(SITE, commit, ...quick).finally(() => {
    renameSync(`${path}.gone`, path);
  });
  expect(code).toBe(1);
  expect(out).toContain(`${name}: 404`);
});

it.each(["demo/tool-call-guard-demo.mp4", "demo/tool-call-guard-demo.png"])("%s의 바이트가 다르거나 파일이 없으면 실패하고 이름을 낸다", async (name) => {
  const path = join(folder, name);
  const flip = (body: Buffer) => {
    const other = Buffer.from(body); // 길이는 같고 가운데의 한 바이트만 다르다
    const middle = other.length >> 1;
    other[middle] = (other[middle] ?? 0) ^ 1;
    return other;
  };
  const different = await changed(path, flip, commit, ...quick);
  expect(different.code).toBe(1);
  expect(different.out).toContain(`${name}: 내용이 다르다`);
  renameSync(path, `${path}.gone`);
  const gone = await check(SITE, commit, ...quick).finally(() => {
    renameSync(`${path}.gone`, path);
  });
  expect(gone.code).toBe(1);
  expect(gone.out).toContain(`${name}: 404`);
});

it("빈 커밋과 주소 없음은 통과가 아니다", async () => {
  expect((await check(SITE, "")).code).toBe(1);
  expect((await check()).code).toBe(1);
});
