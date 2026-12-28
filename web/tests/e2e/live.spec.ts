import { startGuardServer, type GuardServer } from "../support/guardServer.ts";
import { expect, expectAccessible, expectNoSideScroll, SCREENS, test, UNFINISHED } from "./fixtures.ts";
import { GUARD_PORT, GUARD_URL, LIVE_SITE } from "./sites.ts";

test.describe.configure({ mode: "serial" }); // 마지막 테스트가 서버를 끈다

let server: GuardServer;
test.beforeAll(async () => {
  server = await startGuardServer(GUARD_PORT, [new URL(LIVE_SITE.url).origin]);
});
test.afterAll(() => server.stop());
test.beforeEach(({ watch }) => {
  watch.origins.add(GUARD_URL);
});

for (const { path, tab, title, data } of SCREENS) {
  test(`${tab}: 서버에서 데이터를 받아 열린다`, async ({ page }) => {
    const answer = page.waitForResponse(`${GUARD_URL}/v1/report/${data}`);
    await page.goto(`#${path}`);
    expect((await answer).status()).toBe(200);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
    await expect(page.getByText(UNFINISHED)).toBeVisible();
  });
}

test("운영 탭이 있고, 좁아도 화면이 넘치지 않는다", async ({ page }) => {
  await page.goto("");
  await page.getByRole("navigation").getByRole("link", { name: "운영" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("운영");
  await expect(page.locator('[aria-current="page"]')).toHaveText("운영");
  await expect(page.getByText(UNFINISHED)).toBeVisible();
  await expectAccessible(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoSideScroll(page);
  await expectAccessible(page);
});

test("서버를 끄면 설정한 주소를 알린다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  await server.stop();
  await page.goto("#/gates");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("가드 서버에 닿지 못했다");
  await expect(page.getByText("에서 답이 없다. docker compose로 띄운 서버가 켜져 있는지 확인한다.")).toContainText(GUARD_URL);
  await expect(page.getByRole("button", { name: "다시 시도" })).toBeVisible();
  await expectAccessible(page);
});
