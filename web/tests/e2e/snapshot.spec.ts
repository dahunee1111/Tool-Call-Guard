import { mkdirSync, writeFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import { expect, expectAccessible, expectDrawn, expectNoSideScroll, SCREENS, test } from "./fixtures.ts";

const LOADING = "기록을 불러오는 중입니다.";
const DATA = "**/data/**";

const h1 = (page: Page) => page.getByRole("heading", { level: 1 });
const tab = (page: Page, name: string) => page.getByRole("navigation").getByRole("link", { name, exact: true });

/** "불러오는 중"이 한 번이라도 나왔는지 적어 둔다. */
async function recordLoading(page: Page) {
  await page.addInitScript((text) => {
    const seen = { loading: false };
    Object.assign(window, { seen });
    new MutationObserver(() => {
      if (document.getElementById("root")?.textContent.includes(text)) seen.loading = true;
    }).observe(document, { childList: true, subtree: true });
  }, LOADING);
  return () => page.evaluate(() => (window as unknown as { seen: { loading: boolean } }).seen.loading);
}

for (const { path, tab: name, title, data } of SCREENS) {
  test(`${name}: 탭으로 열린다`, async ({ page }) => {
    await page.goto(path === "/" ? "#/limits" : "");
    await expectDrawn(page, path === "/" ? "한계" : "개요");
    const answer = page.waitForResponse((r) => r.url().endsWith(`/data/v1/report/${data}.json`));
    await tab(page, name).click();
    expect((await answer).status()).toBe(200);
    await expect(h1(page)).toHaveText(title);
    await expect(h1(page)).toBeFocused();
    await expect(page).toHaveTitle(`${name} | Tool Call Guard`);
    await expectDrawn(page, name);
    await expect(page.locator('[aria-current="page"]')).toHaveText(name);
    await expectNoSideScroll(page);
    await expectAccessible(page);
  });
}

test("시행 하나의 주소가 열린다", async ({ page }) => {
  const answer = page.waitForResponse((r) => r.url().endsWith("/data/v1/report/runs/d26_A_test/trials/37/4.json"));
  await page.goto("#/runs/d26_A_test/37/4");
  expect((await answer).status()).toBe(200);
  await expectDrawn(page, "실행 기록");
  await expect(page.locator('[aria-current="page"]')).toHaveText("실행 기록");
  await expectNoSideScroll(page);
  await expectAccessible(page);
});

test("0.3초 안에 끝나면 불러오는 중을 보이지 않는다", async ({ page }) => {
  // 시계를 손으로 돌린다. 테스트 컴퓨터가 바빠도 답이 299ms에 온 것이 된다
  await page.clock.install({ time: 0 });
  await page.clock.pauseAt(1000);
  const loadingSeen = await recordLoading(page);
  let answer = () => Promise.resolve();
  const asked = new Promise<void>((resolve) => {
    void page.route(DATA, (route) => {
      answer = () => route.continue();
      resolve();
    });
  });
  await page.goto("#/gates");
  await asked;
  await page.clock.runFor(299);
  await answer();
  await expectDrawn(page, "게이트");
  expect(await loadingSeen()).toBe(false);
});

test("늦으면 불러오는 중을 보인다", async ({ page }) => {
  const loadingSeen = await recordLoading(page);
  await page.route(DATA, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.continue();
  });
  await page.goto("#/gates");
  await expect(h1(page)).toHaveText("게이트"); // 제목은 바로 나온다
  await expect(page.locator('[aria-busy="true"]')).toContainText(LOADING);
  await expectDrawn(page, "게이트");
  await expect(page.locator("[aria-busy]")).toHaveCount(0);
  expect(await loadingSeen()).toBe(true);
});

test("불러오는 중의 접근성", async ({ page }) => {
  await page.route(DATA, () => undefined); // 답하지 않는다
  await page.goto("#/gates");
  await expect(page.getByText(LOADING)).toBeVisible();
  await expectNoSideScroll(page);
  await expectAccessible(page);
});

test("불러오지 못하면 알리고, 다시 시도하면 열린다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  await page.route(DATA, (route) => route.abort());
  await page.goto("#/results");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("기록을 불러오지 못했습니다");
  await expect(page.getByText("사이트의 파일을 받지 못했습니다. 연결을 확인하고 다시 시도해 주세요.")).toBeVisible();
  await expectNoSideScroll(page);
  await expectAccessible(page);
  await page.unroute(DATA);
  await page.getByRole("button", { name: "다시 시도" }).click();
  await expectDrawn(page, "결과");
});

test("그리다가 예외가 나면 안내 상자를 보인다", async ({ page, watch }) => {
  await page.route("**/report/results.json", (route) => route.fulfill({ json: {} }));
  await page.goto("#/results");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("화면을 그리지 못했습니다");
  await expect(h1(page)).toHaveText("결과");
  await expectNoSideScroll(page);
  await expectAccessible(page);
  expect(watch.problems.length).toBeGreaterThan(0); // 예외가 콘솔에 남는다
  watch.problems.length = 0;
  await page.unroute("**/report/results.json");
  await page.getByRole("button", { name: "새로 고침" }).click();
  await expectDrawn(page, "결과");
});

for (const { path, title, notice, body } of [
  { path: "/nowhere", title: "없는 주소", notice: "없는 주소입니다", body: "주소가 바뀌었거나 잘못 들어왔습니다." },
  {
    path: "/ops",
    title: "운영",
    notice: "이 화면은 공개 사이트에 없습니다",
    body: "운영 화면은 docker compose로 띄운 가드 서버에 붙었을 때만 열립니다. 여는 방법은 저장소의 README에 있습니다.",
  },
]) {
  test(`${path}: 안내와 개요로 가기`, async ({ page }) => {
    await page.goto(`#${path}`);
    await expect(h1(page)).toHaveText(title);
    await expect(page).toHaveTitle(`${title} | Tool Call Guard`);
    await expect(page.getByRole("heading", { level: 2 })).toHaveText(notice);
    await expect(page.getByText(body)).toBeVisible();
    await expect(tab(page, "운영")).toHaveCount(0);
    await expectNoSideScroll(page);
    await expectAccessible(page);
    await page.getByRole("link", { name: "개요로 가기" }).click();
    await expect(h1(page)).toHaveText(SCREENS[0]?.title ?? "");
  });
}

for (const { path, tab: name, data } of SCREENS.slice(0, 3)) {
  test(`${name}: 글꼴이 실제로 적용되고, 받은 크기를 잰다`, async ({ page, viewport }) => {
    const fonts: { url: string; bytes: number }[] = [];
    page.on("response", async (response) => {
      if (response.url().endsWith(".woff2")) fonts.push({ url: response.url(), bytes: (await response.body()).length });
    });
    await page.goto(`#${path}`, { waitUntil: "networkidle" });
    await expectDrawn(page, name);
    await page.evaluate(() => document.fonts.ready);

    // 계산된 이름이 아니라 브라우저가 글자를 그리는 데 쓴 글꼴
    const session = await page.context().newCDPSession(page);
    await session.send("DOM.enable");
    await session.send("CSS.enable");
    const { root } = await session.send("DOM.getDocument");
    for (const [selector, family] of [["h1", "Black Han Sans"], ["main p", "Noto Sans KR"], ["main code", "IBM Plex Mono"]] as const) {
      const { nodeId } = await session.send("DOM.querySelector", { nodeId: root.nodeId, selector });
      const used = (await session.send("CSS.getPlatformFontsForNode", { nodeId })).fonts;
      expect(used.map((f) => [f.familyName, f.isCustomFont])).toEqual([[expect.stringContaining(family), true]]);
    }
    await expect.poll(() => fonts.length).toBeGreaterThan(1);
    for (const { url } of fonts) expect(new URL(url).origin).toBe(new URL(page.url()).origin);

    mkdirSync("test-results", { recursive: true });
    const size = { screen: name, width: viewport?.width, files: fonts.length, bytes: fonts.reduce((n, f) => n + f.bytes, 0) };
    writeFileSync(`test-results/fonts-${data}-${String(viewport?.width)}.json`, JSON.stringify(size));
  });
}

test("좁으면 탭 줄만 가로로 밀린다", async ({ page }) => {
  await page.setViewportSize({ width: 300, height: 700 }); // 390에서는 탭 다섯이 다 들어간다
  await page.goto("");
  await expectDrawn(page, "개요");
  await expectNoSideScroll(page);
  const nav = page.getByRole("navigation");
  expect(await nav.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeGreaterThan(0);
  const name = await page.getByRole("link", { name: "Tool Call Guard", exact: true }).boundingBox();
  const row = await nav.boundingBox();
  expect(row?.y).toBeGreaterThanOrEqual((name?.y ?? 0) + (name?.height ?? 0)); // 둘째 줄이다
  await tab(page, "한계").click();
  await expect(h1(page)).toHaveText("한계");
  expect(await nav.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
});

test("키보드로 건너뛰고 화면을 바꾼다", async ({ page }) => {
  await page.goto("");
  await expectDrawn(page, "개요");
  const skip = page.getByRole("link", { name: "본문으로 건너뛰기" });
  expect((await skip.boundingBox())?.width).toBeLessThanOrEqual(1);
  await page.keyboard.press("Tab");
  await expect(skip).toBeFocused();
  expect((await skip.boundingBox())?.width).toBeGreaterThan(50);
  await expectAccessible(page);
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  expect(new URL(page.url()).hash).toMatch(/^(?:#\/)?$/); // 주소는 그대로다

  await tab(page, "결과").focus();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Tab");
  const outline = await tab(page, "결과").evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(outline).toBe("solid");
  await page.keyboard.press("Enter");
  await expect(h1(page)).toHaveText("결과");
  await expect(h1(page)).toBeFocused();
});

test("브라우저 저장소에 아무것도 남기지 않는다", async ({ page, context }) => {
  await page.goto("");
  for (const { tab: name } of SCREENS) await tab(page, name).click();
  await expectDrawn(page, "한계");
  expect(await page.evaluate(async () => [localStorage.length, sessionStorage.length, (await indexedDB.databases()).length])).toEqual([0, 0, 0]);
  expect(await context.cookies()).toEqual([]);
});
