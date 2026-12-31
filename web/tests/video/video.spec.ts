/**
 * 시연 영상을 docs/demo/에 찍는다 (npm run video). 모델을 부르지 않는다.
 *
 * 화면 둘을 같은 시각으로 따로 찍어 하나로 붙인다.
 * - 틀(stage.html): 왼쪽에 시연 명령이 낸 줄을 받은 그대로 적고, 아래에 자막을, 오른쪽 자리 위에 표시를 그린다.
 * - 운영 화면: 실제 가드 서버에 붙은 live 빌드다. 아무것도 넣지 않는다.
 * 틀의 오른쪽 자리는 한 가지 색이고, 붙일 때 그 색을 빼서 운영 화면이 비치게 한다.
 * 자막의 숫자는 돌고 있는 서버와 화면에서 읽어 text.json의 자리에 채운다.
 */
import { execFileSync, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, linkSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { GUARD_PORT, GUARD_URL, LIVE_SITE } from "../e2e/sites.ts";
import { makeKeys, SHOWN_COMMAND, startGuardServer } from "../support/guardServer.ts";
import { cellsOf, DEMO_ROWS } from "../support/ops.ts";

const HERE = fileURLToPath(new URL(".", import.meta.url));
const WEB = fileURLToPath(new URL("../../", import.meta.url));
const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const OUT = join(ROOT, "docs", "demo");
const WORK = join(WEB, "test-results", "video");
const NAME = "tool-call-guard-demo";
const FONTS = join(WEB, "node_modules", "@fontsource");
/** 틀이 받는 파일. 색과 글꼴의 이름은 사이트의 것을 그대로 쓴다. */
const STAGE_FILES: Record<string, string | undefined> = { "/": join(HERE, "stage.html"), "/tokens.css": join(WEB, "src", "styles", "tokens.css") };

const FRAME = { width: 1920, height: 1080 };
/** 틀에서 운영 화면이 들어가는 자리. stage.html의 #hole과 같아야 한다. */
const HOLE = { x: 640, y: 0, width: 1280, height: 1000 };
const HOLE_COLOR = "0x00ff00";
const FPS = 30;
const STAGE_URL = "http://stage.test/";
const TYPES: Record<string, string> = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff" };

interface Card {
  brand: string;
  title: string;
  items: string[];
  foot?: string;
}
interface Text {
  title: Card;
  labels: { ops: string; call: string };
  captions: Record<string, string>;
  end: Card;
}
const TEXT = JSON.parse(readFileSync(join(HERE, "text.json"), "utf8")) as Text;

/** 문장의 {이름} 자리에 값을 넣는다. 값이 없는 자리가 있으면 던진다. */
function fill(template: string, values: Record<string, number>): string {
  return template.replace(/\{(\w+)\}/g, (_, name: string) => {
    const value = values[name];
    if (value === undefined) throw new Error(`자리에 넣을 값이 없다: {${name}} ← ${template}`);
    return String(value);
  });
}
const fillCard = (card: Card, values: Record<string, number>): Card => ({ ...card, title: fill(card.title, values), items: card.items.map((item) => fill(item, values)) });

interface Shot {
  /** 찍힌 시각 (초) */
  at: number;
  file: string;
}
/** 화면이 바뀔 때마다 PNG 한 장과 그 시각을 받는다. */
async function cast(context: BrowserContext, page: Page, folder: string) {
  mkdirSync(folder, { recursive: true });
  const session = await context.newCDPSession(page);
  const shots: Shot[] = [];
  session.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
    const file = join(folder, `${String(shots.length).padStart(5, "0")}.png`);
    writeFileSync(file, Buffer.from(data, "base64"));
    shots.push({ at: metadata.timestamp ?? Date.now() / 1000, file });
    void session.send("Page.screencastFrameAck", { sessionId }).catch(() => undefined);
  });
  await session.send("Page.startScreencast", { format: "png", everyNthFrame: 1 });
  return { shots, stop: () => session.send("Page.stopScreencast").catch(() => undefined) };
}

/** 초마다 FPS장이 되도록, 그 시각에 보이던 장을 차례로 이어 붙인다 (같은 장은 다시 쓰지 않고 잇는다). */
function sequence(shots: Shot[], folder: string, from: number, to: number): string {
  mkdirSync(folder, { recursive: true });
  let shown = 0;
  let count = 0;
  for (let at = from; at <= to; at += 1 / FPS) {
    while (shown + 1 < shots.length && (shots[shown + 1]?.at ?? Infinity) <= at) shown += 1;
    const source = shots[shown]?.file ?? "";
    const target = join(folder, `${String(count).padStart(6, "0")}.png`);
    try {
      linkSync(source, target);
    } catch {
      copyFileSync(source, target);
    }
    count += 1;
  }
  return join(folder, "%06d.png");
}

/** 환경 변수 FFMPEG이 있으면 그것을, 없으면 imageio-ffmpeg 꾸러미에 든 것을 쓴다 (uv가 그때 받는다). */
function ffmpegPath(): string {
  const set = process.env.FFMPEG ?? "";
  if (set !== "") return set;
  const found = spawnSync("uv", ["run", "--no-project", "--with", "imageio-ffmpeg==0.6.0", "python", "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], { encoding: "utf8" });
  const path = found.stdout.trim().split(/\r?\n/).at(-1) ?? "";
  if (found.status !== 0 || path === "") throw new Error(`ffmpeg을 찾지 못했다. 환경 변수 FFMPEG에 경로를 넣거나 uv를 쓸 수 있어야 한다: ${found.stderr}`);
  return path;
}
function run(command: string, args: string[]): string {
  const done = spawnSync(command, args, { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  if (done.status !== 0) throw new Error(`${command}이 실패했다 (${String(done.status)}): ${done.stderr.slice(-2000)}`);
  return done.stdout;
}
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const count = <T>(items: T[], test: (item: T) => boolean) => items.filter(test).length;

test("시연 영상", async ({ browser }) => {
  test.setTimeout(480_000);
  rmSync(WORK, { recursive: true, force: true });
  mkdirSync(OUT, { recursive: true });
  const ffmpeg = ffmpegPath();
  const keys = makeKeys();
  const server = await startGuardServer(GUARD_PORT, [new URL(LIVE_SITE.url).origin], keys);
  /** 시연 명령이 낸 줄과 그 시각 */
  const lines: { at: number; line: string }[] = [];
  /** 자막과 그 시각 */
  const captions: { at: number; text: string }[] = [];
  const problems: string[] = [];
  let stageShots: Shot[] = [];
  let opsShots: Shot[] = [];
  let stopped = 0;
  try {
    // ---- 틀
    const stageContext = await browser.newContext({ viewport: FRAME, deviceScaleFactor: 1 });
    const stagePage = await stageContext.newPage();
    await stagePage.route(`${STAGE_URL}**`, async (route) => {
      const path = decodeURIComponent(new URL(route.request().url()).pathname);
      const file = STAGE_FILES[path] ?? (path.startsWith("/fonts/") && !path.includes("..") ? join(FONTS, path.slice("/fonts/".length)) : "");
      try {
        await route.fulfill({ status: 200, contentType: TYPES[extname(file)] ?? "application/octet-stream", body: readFileSync(file) });
      } catch {
        await route.fulfill({ status: 404, body: "" });
      }
    });
    stagePage.on("pageerror", (error) => problems.push(`틀: ${error.message}`));
    await stagePage.goto(STAGE_URL);
    const stage = (name: string, ...args: unknown[]) =>
      stagePage.evaluate(([name, args]) => (window as unknown as { stage: Record<string, (...args: unknown[]) => unknown> }).stage[name]?.(...args), [name, args] as const);

    // ---- 운영 화면
    const opsContext = await browser.newContext({ viewport: { width: HOLE.width, height: HOLE.height }, deviceScaleFactor: 1, baseURL: LIVE_SITE.url });
    const opsPage = await opsContext.newPage();
    opsPage.on("pageerror", (error) => problems.push(`운영 화면: ${error.message}`));
    opsPage.on("console", (message) => {
      if (message.type() === "error") problems.push(`운영 화면의 콘솔: ${message.text()}`);
    });
    await opsPage.goto("#/ops");
    await expect(opsPage.getByRole("heading", { level: 2 })).toHaveText("운영 키를 넣어 주세요");

    // ---- 숫자: 서버와 화면에서 읽는다
    const overview = (await (await fetch(`${GUARD_URL}/v1/report/overview`)).json()) as { gate_count: number };
    const calls = DEMO_ROWS.length; // 끝에서 화면의 표와 견준다
    const title = fillCard(TEXT.title, { calls });
    const say = async (name: string, ms: number, values: Record<string, number> = {}) => {
      const template = TEXT.captions[name];
      if (template === undefined) throw new Error(`없는 자막이다: ${name}`);
      const text = fill(template, values);
      captions.push({ at: Date.now() / 1000, text });
      await stage("caption", text);
      await sleep(ms);
    };
    const box = async (target: Locator, extra: { label?: string; side?: string; pad?: number } = {}) => {
      const place = await target.boundingBox();
      if (place === null) throw new Error("표시할 자리가 화면에 없다");
      return { ...place, ...extra };
    };
    const mark = (...boxes: object[]) => stage("mark", boxes);
    const callLabel = (number: number) => fill(TEXT.labels.call, { number });
    const said = (start: string) => lines.some(({ line }) => line.startsWith(start));

    // 뒤에 나올 글자의 글꼴을 미리 받고, 제목부터 찍는다
    await stage("card", title);
    const waiting = await stage("warm", [JSON.stringify(TEXT), SHOWN_COMMAND, "0123456789 프록시에 연결했다. 도구 개 번 실행됨 실행되지 않음 운영자의 결정을 기다린다 (최대 초). 시연 순서는 승인, 거절이다 예약 등급 상태 없음 (취소되지 않음)"]);
    expect(waiting).toBe(0);
    await opsPage.evaluate(() => document.fonts.ready);
    const stageCast = await cast(stageContext, stagePage, join(WORK, "stage"));
    const opsCast = await cast(opsContext, opsPage, join(WORK, "ops"));
    stageShots = stageCast.shots;
    opsShots = opsCast.shots;
    await sleep(4500);

    // 1. 구성을 소개하고 운영자가 들어간다
    await stage("intro", true);
    await stage("card", null);
    await say("flow", 6000, { gates: overview.gate_count });
    await mark({ x: 0, y: 0, width: HOLE.width, height: HOLE.height, pad: 0, side: "center", at: 0.76, label: TEXT.labels.ops });
    await say("ops", 5500);
    await mark();
    await say("key", 900);
    const key = opsPage.getByLabel("운영 키", { exact: true });
    await key.focus();
    await sleep(500);
    // fill은 실패하면 값을 로그에 쓴다. 키는 브라우저 안에서 넣는다
    await key.evaluate((input, value) => {
      (input as HTMLInputElement).value = value;
    }, keys.operator);
    await sleep(800);
    const enter = opsPage.getByRole("button", { name: "들어가기" });
    await enter.hover();
    await sleep(350);
    await enter.click();
    await expect(opsPage.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
    await sleep(600);
    const name = opsPage.getByLabel("승인자 이름");
    await name.click();
    await name.pressSequentially("운영자", { delay: 160 });
    await sleep(400);
    await name.blur();
    await say("empty", 2600);

    // 2. 에이전트 쪽에서 시연 명령을 돌린다
    await say("run", 700, { calls });
    await stage("intro", false);
    await stage("command", SHOWN_COMMAND);
    const demo = server.watchDemo((line) => {
      lines.push({ at: Date.now() / 1000, line });
      void stage("line", line).catch(() => undefined);
    });
    const rows = opsPage.locator("main table tbody tr");
    const tickets = opsPage.locator("main ul > li");
    await expect(opsPage.getByRole("heading", { name: "승인 대기 2건" })).toBeVisible({ timeout: 90_000 });
    await expect(rows).toHaveCount(calls);
    await sleep(500);
    // 대기열과 표가 한 화면에 들어오게 내린다
    const top = await opsPage.getByRole("heading", { name: "승인 대기 2건" }).evaluate((heading) => Math.round(heading.getBoundingClientRect().top + scrollY));
    await opsPage.evaluate((y) => {
      scrollTo({ top: y, behavior: "smooth" });
    }, top - 30);
    const early = await cellsOf(opsPage);
    const verdict = (cells: string[][], word: string) => count(cells, (row) => row[2] === word);
    await say("decided", 4500, { decided: verdict(early, "통과") + verdict(early, "차단"), asked: verdict(early, "판정 불가") });

    // 3. 하나씩 짚는다
    await stage("focus", ["call1"]);
    await mark(await box(rows.nth(0), { label: callLabel(1), side: "left" }));
    await say("call1", 5200, { gates: (early[0]?.[3] ?? "").split("\n").filter((gate) => gate !== "").length });
    await stage("focus", ["call2"]);
    await mark(await box(rows.nth(1), { label: callLabel(2), side: "left" }));
    await say("call2", 7500);
    await stage("focus", ["call5"]);
    await mark(await box(rows.nth(4), { label: callLabel(5), side: "left" }));
    await say("call5", 5200);
    await stage("focus", ["wait"]);
    await mark(await box(tickets.nth(0), { label: callLabel(3), side: "in" }), await box(tickets.nth(1), { label: callLabel(4), side: "in" }));
    await say("waiting", 6000);

    // 4. 3번을 승인한다
    await mark(await box(tickets.nth(0), { label: callLabel(3), side: "in" }));
    await say("call3", 6500);
    const approve = tickets.nth(0).getByRole("button", { name: "승인" });
    await mark(await box(approve, { pad: 7 }));
    await say("approve", 1800);
    await approve.hover();
    await sleep(500);
    await approve.click();
    await mark();
    await expect(opsPage.getByRole("heading", { name: "승인 대기 1건" })).toBeVisible();
    await expect.poll(() => said("3번 "), { timeout: 30_000 }).toBe(true);
    await expect(rows.nth(2)).toContainText("승인 뒤 도구가 실행했습니다");
    await stage("focus", ["call3"]);
    await mark(await box(rows.nth(2), { label: callLabel(3), side: "left" }));
    await say("approved", 4000);

    // 5. 4번을 거절한다
    await stage("focus", ["wait"]);
    await mark(await box(tickets.nth(0), { label: callLabel(4), side: "in" }));
    await say("call4", 7000);
    const reject = tickets.nth(0).getByRole("button", { name: "거절" });
    await mark(await box(reject, { pad: 7 }));
    await say("reject", 1500);
    await reject.hover();
    await sleep(500);
    await reject.click();
    await mark();
    await expect(opsPage.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
    await expect.poll(() => said("예약 DF89BM"), { timeout: 30_000 }).toBe(true);
    await expect(rows.nth(3)).toContainText("거절해 실행하지 않았습니다");
    await sleep(600);
    await stage("focus", ["call4"]);
    await mark(await box(rows.nth(3), { label: callLabel(4), side: "left" }));
    await say("rejected", 5000);

    // 6. 마무리
    await stage("focus", ["final"]);
    await mark(await box(opsPage.locator("main table")));
    await say("final", 6500);
    const result = await demo;
    const final = await cellsOf(opsPage);
    await stage("focus", null);
    await mark();
    await stage(
      "card",
      fillCard(TEXT.end, {
        calls: final.length,
        passed: verdict(final, "통과"),
        blocked: verdict(final, "차단"),
        asked: verdict(final, "판정 불가"),
        approved: count(final, (row) => row[4] === "승인 뒤 도구가 실행했습니다"),
        rejected: count(final, (row) => row[4] === "거절해 실행하지 않았습니다"),
      }),
    );
    await sleep(6000);
    stopped = Date.now() / 1000;
    await stageCast.stop();
    await opsCast.stop();

    // 찍은 것이 시연 순서 그대로인지 본다
    expect(result.errors).not.toContain("Traceback");
    expect(result.code).toBe(0);
    expect(final).toEqual(DEMO_ROWS);
    for (const start of ["1번 update_reservation_flights M20IZO: 실행됨", "2번 cancel_reservation NQNU5R: 실행되지 않음", "3번 cancel_reservation Z7GOZK: 실행됨", "4번 update_reservation_flights DF89BM: 실행되지 않음", "5번 delete_user_account", "예약 M20IZO: 등급 business", "예약 Z7GOZK: 등급 basic_economy, 상태 cancelled"])
      expect(said(start), start).toBe(true);
    expect(problems).toEqual([]);
    await stageContext.close();
    await opsContext.close();
  } finally {
    await server.stop();
  }

  // ---- 붙이기: 두 화면을 같은 시각에서 시작해 초마다 FPS장으로 잇고, 틀의 초록 자리에 운영 화면을 넣는다
  const from = Math.max(stageShots[0]?.at ?? 0, opsShots[0]?.at ?? 0);
  const video = join(OUT, `${NAME}.mp4`);
  run(ffmpeg, [
    "-y", "-loglevel", "error",
    "-framerate", String(FPS), "-i", sequence(stageShots, join(WORK, "stage-frames"), from, stopped),
    "-framerate", String(FPS), "-i", sequence(opsShots, join(WORK, "ops-frames"), from, stopped),
    "-filter_complex", `[1:v]pad=${String(FRAME.width)}:${String(FRAME.height)}:${String(HOLE.x)}:${String(HOLE.y)}:color=black[ops];[0:v]colorkey=${HOLE_COLOR}:0.01:0.0[stage];[ops][stage]overlay=0:0:format=rgb,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[out]`,
    "-map", "[out]", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-movflags", "+faststart", "-r", String(FPS),
    // HD 영상의 색 규격(BT.709)으로 바꾸고 그렇게 적는다. 적지 않으면 재생기마다 색이 조금씩 달라진다.
    // 적는 일은 필터의 setparams가 한다: ffmpeg 7.1은 아래 인자만으로는 파일에 적지 않는다 (6.1과 7.0은 적는다)
    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
    "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
    video,
  ]); // prettier-ignore
  // 대표 그림: 막힌 호출을 짚는 장면
  const poster = (captions.find(({ text }) => text === TEXT.captions.call2)?.at ?? from) - from + 3;
  run(ffmpeg, ["-y", "-loglevel", "error", "-ss", poster.toFixed(2), "-i", video, "-frames:v", "1", join(OUT, `${NAME}.png`)]);

  const seconds = Math.round((stopped - from) * 10) / 10;
  const bytes = readFileSync(video);
  const git = (...args: string[]) => execFileSync("git", args, { cwd: ROOT, encoding: "utf8" }).trim();
  const record = {
    video: `${NAME}.mp4`,
    bytes: statSync(video).size,
    sha256: createHash("sha256").update(bytes).digest("hex"),
    seconds,
    width: FRAME.width,
    height: FRAME.height,
    fps: FPS,
    recorded_at: new Date(stopped * 1000).toISOString().replace(/\.\d+Z$/, "Z"),
    commit: git("rev-parse", "HEAD"),
    browser: `${browser.browserType().name()} ${browser.version()}`,
    ffmpeg: (run(ffmpeg, ["-version"]).split(/\r?\n/)[0] ?? "").trim(),
    command: SHOWN_COMMAND,
    captions: captions.map(({ at, text }) => ({ at: Math.round((at - from) * 10) / 10, text })),
    output: lines.map(({ at, line }) => ({ at: Math.round((at - from) * 10) / 10, line })),
  };
  writeFileSync(join(OUT, `${NAME}.json`), `${JSON.stringify(record, null, 2)}\n`);
  console.log(`${NAME}.mp4: ${String(seconds)}초, ${String(record.bytes)}바이트, 찍은 장 수 ${String(stageShots.length)}와 ${String(opsShots.length)}`);
  expect(seconds).toBeGreaterThan(60);
  expect(seconds).toBeLessThan(180);
});
