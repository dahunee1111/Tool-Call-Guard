/** 개요의 시연 영상 구역. 영상을 받는 데까지만 보고 재생되는지는 보지 않는다: 딸린 Chromium에는 H.264 해석기가 없을 수 있다. CSP 위반과 밖의 요청은 fixtures.ts가 모든 테스트에서 본다. */
import type { Page } from "@playwright/test";
import { expect, expectAccessible, expectDrawn, expectNoSideScroll, test } from "./fixtures.ts";

const TITLE = "시연 영상: 가드 서버, MCP 프록시, 운영 화면이 함께 돌아가는 모습";
const VIDEO = "demo/tool-call-guard-demo.mp4";

const section = (page: Page) => page.locator("main section").filter({ has: page.getByRole("heading", { level: 2, name: TITLE, exact: true }) });
const play = (page: Page) => section(page).getByRole("button", { name: "영상 재생", exact: true });
const video = (page: Page) => section(page).locator("video");
/** 그림과 영상이 놓이는 틀. */
const frame = (page: Page) => section(page).locator(":has(> img), :has(> video)");
const topOf = (page: Page) => section(page).evaluate((e) => e.getBoundingClientRect().top);

/** 페이지 맨 위에서부터 잰 자리와 크기. */
const placeOf = (page: Page) =>
  frame(page).evaluate((e) => {
    const { left, top, width, height } = e.getBoundingClientRect();
    return { left, top: top + scrollY, width, height };
  });

test.beforeEach(async ({ page }) => {
  await page.goto("");
  await expectDrawn(page, "개요");
});

test("시연 영상: 글과 링크와 대체 글", async ({ page }) => {
  await expect(section(page)).toHaveCount(1);
  await expect(section(page).getByRole("heading", { level: 3 })).toHaveText(["영상에 나오는 순서"]);
  await expect(section(page).getByRole("listitem")).toHaveText([
    "시연 명령이 정해 둔 호출을 MCP 프록시로 보냅니다.",
    "가드가 통과시키거나 막습니다. 게이트가 막으면 이유와 고치는 법을 돌려줍니다.",
    "판정할 수 없는 호출은 운영 화면의 승인 대기에 올라갑니다.",
    "사람이 승인하면 실행되고, 거절하면 실행되지 않습니다.",
  ]);
  await expect(section(page).locator("p")).toHaveText([
    "소리가 없는 영상이고 설명은 자막으로 나옵니다. 스크립트로 찍었고 모델은 부르지 않습니다. 화면의 판정과 승인은 실제 가드 서버와 운영 화면에서 일어난 것입니다.",
  ]);
  const link = section(page).getByRole("link");
  await expect(link).toHaveText(["직접 띄우는 순서 보기"]);
  expect(await link.getAttribute("href")).toBe("https://github.com/dahunee1111/Tool-Call-Guard#docker-compose로-띄우기");
  await expect(section(page).getByRole("img")).toHaveAttribute("alt", "시연 영상의 한 장면: 왼쪽에 시연 명령의 출력, 오른쪽에 운영 화면");
  await expect(play(page)).toHaveText("영상 재생");
});

test("시연 영상: 누르기 전에는 영상을 받지 않고, 누르면 받고 초점이 영상으로 간다", async ({ page, watch }) => {
  // 그림은 화면을 여는 동안 이미 받았을 수도 있어 응답을 기다리지 않고, 그려진 것을 본다
  const poster = section(page).getByRole("img");
  await section(page).scrollIntoViewIfNeeded();
  await expect.poll(() => poster.evaluate((i: HTMLImageElement) => [i.complete, i.naturalWidth])).toEqual([true, 1920]);
  const image = await page.request.get(await poster.evaluate((i: HTMLImageElement) => i.currentSrc));
  expect([image.status(), image.headers()["content-type"]]).toEqual([200, "image/png"]);
  await page.waitForLoadState("networkidle");
  await expect(video(page)).toHaveCount(0);
  expect(watch.urls.filter((url) => url.includes(".mp4"))).toEqual([]);

  const before = await placeOf(page);
  expect(Math.abs(before.width / before.height - 16 / 9)).toBeLessThan(0.02);
  const answer = page.waitForResponse((r) => r.url().endsWith(".mp4"));
  await play(page).click();
  const response = await answer;
  expect([200, 206]).toContain(response.status());
  expect(response.headers()["content-type"]).toBe("video/mp4");
  await expect(video(page)).toBeFocused();
  await expect(play(page)).toHaveCount(0);
  const seen = await video(page).evaluate((v: HTMLVideoElement) => ({
    source: v.src,
    poster: v.poster,
    name: v.getAttribute("aria-label"),
    described: document.getElementById(v.getAttribute("aria-describedby") ?? "")?.children.length,
    set: [v.controls, v.autoplay, v.muted, v.playsInline],
  }));
  expect(seen.source.endsWith(`/${VIDEO}`)).toBe(true);
  expect(seen.poster.endsWith("/demo/tool-call-guard-demo.png")).toBe(true);
  expect([seen.name, seen.described, seen.set]).toEqual(["시연 영상", 4, [true, true, true, true]]);
  expect(await placeOf(page)).toEqual(before);
});

for (const reducedMotion of ["no-preference", "reduce"] as const) {
  test(`시연 영상 보기: 구역이 위로 오고 초점이 간다 (움직임 ${reducedMotion})`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion });
    const [address, history] = [page.url(), await page.evaluate(() => window.history.length)];
    const show = page.getByRole("button", { name: "시연 영상 보기", exact: true });
    expect(await topOf(page)).toBeGreaterThan(100);
    await show.click();
    if (reducedMotion === "no-preference") await expect.poll(async () => Math.abs((await topOf(page)) - 50) <= 50).toBe(true);
    const top = await topOf(page); // 움직임을 줄이면 기다리지 않아도 이미 와 있다
    expect(top).toBeGreaterThanOrEqual(0);
    expect(top).toBeLessThanOrEqual(100);
    await expect(play(page)).toBeFocused();

    // 재생을 시작한 뒤에는 초점이 영상으로 간다
    await page.keyboard.press("Enter");
    await expect(video(page)).toBeFocused();
    await show.click();
    await expect(video(page)).toBeFocused();
    await expect(video(page)).toHaveCount(1);
    expect([page.url(), await page.evaluate(() => window.history.length)]).toEqual([address, history]);
  });
}

test("시연 영상: 넓으면 순서가 오른쪽에, 좁으면 아래에 있다", async ({ page, viewport }) => {
  const player = await frame(page).boundingBox();
  const order = await section(page).getByRole("heading", { level: 3 }).boundingBox();
  if (player === null || order === null) throw new Error("재생기나 순서가 보이지 않는다");
  if ((viewport?.width ?? 0) > 760) {
    expect(order.x).toBeGreaterThan(player.x + player.width);
    expect(Math.abs(order.y - player.y)).toBeLessThanOrEqual(1);
  } else {
    expect(order.y).toBeGreaterThan(player.y + player.height);
    expect(Math.abs(order.x - player.x)).toBeLessThanOrEqual(1);
  }
  await expectNoSideScroll(page);
});

test("시연 영상: 키보드로 시작하고, 앞뒤의 접근성 검사에 걸리는 것이 없다", async ({ page }) => {
  await expectAccessible(page);
  const focused = () => play(page).evaluate((e) => e === document.activeElement);
  for (let presses = 0; presses < 40 && !(await focused()); presses += 1) await page.keyboard.press("Tab");
  await expect(play(page)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(video(page)).toBeFocused();
  await expectNoSideScroll(page);
  await expectAccessible(page);
});
