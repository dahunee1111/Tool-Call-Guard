import { startGuardServer, type GuardServer } from "../support/guardServer.ts";
import { expect, expectAccessible, expectDrawn, expectNoSideScroll, SCREENS, test } from "./fixtures.ts";
import { GUARD_PORT, GUARD_URL, LIVE_SITE, SNAPSHOT_SITE } from "./sites.ts";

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
    await expectDrawn(page, tab);
    await expect(page.getByRole("contentinfo")).toContainText("개발자 전다훈");
    await expect(page.getByRole("contentinfo")).not.toContainText("커밋"); // snapshot 빌드에만 있다
  });
}

for (const { path, tab } of SCREENS) {
  test(`${tab}: 본문의 글이 snapshot 빌드와 같다`, async ({ page, context }) => {
    const snapshot = await context.newPage();
    await page.goto(`#${path}`);
    await snapshot.goto(`${SNAPSHOT_SITE.url}#${path}`);
    const texts = [];
    for (const site of [page, snapshot]) {
      await expectDrawn(site, tab);
      texts.push(await site.locator("main").innerText());
    }
    expect(texts[0]?.length).toBeGreaterThan(700);
    expect(texts[0]).toBe(texts[1]);
  });
}

test("운영 탭이 있고, 좁아도 화면이 넘치지 않는다", async ({ page }) => {
  await page.goto("");
  await page.getByRole("navigation").getByRole("link", { name: "운영" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("운영");
  await expect(page.locator('[aria-current="page"]')).toHaveText("운영");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("운영 키를 넣어 주세요");
  await expectAccessible(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoSideScroll(page);
  await expectAccessible(page);
});

test("서버를 끄면 설정한 주소를 알린다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  await server.stop();
  await page.goto("#/gates");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("가드 서버에 닿지 못했습니다");
  await expect(page.getByText("에서 답이 없습니다. docker compose로 띄운 서버가 켜져 있는지 확인해 주세요.")).toContainText(GUARD_URL);
  await expect(page.getByRole("button", { name: "다시 시도" })).toBeVisible();
  await expectAccessible(page);
});
