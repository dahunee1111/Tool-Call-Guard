/** README와 포트폴리오에 쓰는 화면 사진 셋을 docs/screenshots/에 찍는다. 모델을 부르지 않는다. */
import { fileURLToPath } from "node:url";
import type { Locator, Page } from "@playwright/test";
import { expect, expectDrawn, test } from "../e2e/fixtures.ts";
import { GUARD_PORT, GUARD_URL, LIVE_SITE } from "../e2e/sites.ts";
import { makeKeys, startGuardServer } from "../support/guardServer.ts";
import { enter } from "../support/ops.ts";

const FOLDER = fileURLToPath(new URL("../../../docs/screenshots/", import.meta.url));
const WIDTH = 1280;

/** 페이지 맨 위에서부터 잰 자리. */
async function placeOf(target: Locator) {
  const box = await target.evaluate((element) => {
    const { left, top, right, bottom } = element.getBoundingClientRect();
    return { left: left + scrollX, top: top + scrollY, right: right + scrollX, bottom: bottom + scrollY };
  });
  expect(box.bottom).toBeGreaterThan(box.top);
  return box;
}

/** 초점과 마우스를 치우고, 글꼴이 다 실린 뒤에 찍는다. */
async function shoot(page: Page, name: string, area: () => Promise<{ left: number; top: number; right: number; bottom: number }>) {
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  });
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.fonts.ready);
  const { left, top, right, bottom } = await area();
  const [x, y] = [Math.round(left), Math.round(top)];
  const clip = { x, y, width: Math.round(right) - x, height: Math.round(bottom) - y };
  expect(clip.y + clip.height).toBeLessThanOrEqual(Math.ceil((await placeOf(page.locator("footer"))).top)); // 커밋과 날짜는 찍지 않는다
  await page.screenshot({ path: `${FOLDER}${name}.png`, fullPage: true, clip, animations: "disabled" });
  console.log(`${name}.png: ${String(clip.width * 2)}x${String(clip.height * 2)}`);
}

test("개요", async ({ page }) => {
  await page.goto("#/");
  await expectDrawn(page, "개요");
  const band = page.locator("main > section").nth(2);
  await expect(band).toContainText("보이지 못한 것");
  await shoot(page, "overview", async () => ({ left: 0, top: 0, right: WIDTH, bottom: (await placeOf(band)).bottom }));
});

test("실행 기록", async ({ page }) => {
  await page.goto("#/runs/d25_focus_E/20/12");
  await expectDrawn(page, "실행 기록");
  await expect(page.getByRole("group", { name: "보여 줄 언어" }).getByRole("button", { name: "한국어" })).toHaveAttribute("aria-pressed", "true");
  const calls = page.locator('[data-part="write"]').filter({ hasText: "book_reservation" });
  await expect(calls).toHaveCount(2);
  await expect(calls.nth(0)).toContainText("차단");
  await expect(calls.nth(1)).toContainText("도구가 실행했습니다");
  await shoot(page, "runs", async () => {
    const [first, last] = [await placeOf(calls.nth(0)), await placeOf(calls.nth(1))];
    return { left: first.left - 24, top: first.top - 24, right: first.right + 24, bottom: last.bottom + 10 };
  });
});

test.describe("운영", () => {
  test.use({ baseURL: LIVE_SITE.url });

  test("운영", async ({ page, watch }) => {
    test.setTimeout(180_000);
    watch.origins.add(GUARD_URL);
    const keys = makeKeys();
    const server = await startGuardServer(GUARD_PORT, [new URL(LIVE_SITE.url).origin], keys);
    try {
      const demo = server.demo(120);
      await page.goto("#/ops");
      await enter(page, keys.operator);
      await expect(page.getByRole("heading", { name: "승인 대기 2건" })).toBeVisible({ timeout: 40_000 });
      await expect(page.locator("main table tbody tr")).toHaveCount(5);
      await expect(page.getByLabel("운영 키", { exact: true })).toHaveCount(0);
      await page.getByLabel("승인자 이름").fill("운영자");
      await shoot(page, "ops", async () => ({ left: 0, top: 0, right: WIDTH, bottom: (await placeOf(page.locator("main"))).bottom }));

      // 시연 명령이 답을 받아 스스로 끝나게 한다
      const tickets = page.locator("main ul > li");
      await tickets.nth(0).getByRole("button", { name: "승인" }).click();
      await expect(tickets).toHaveCount(1);
      await tickets.nth(0).getByRole("button", { name: "거절" }).click();
      await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
      expect((await demo).code).toBe(0);
    } finally {
      await server.stop();
    }
  });
});
