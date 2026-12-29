/** 운영 화면을 실제 가드 서버와 시연 명령에 붙여 본다. 모델을 부르지 않는다. */
import type { Page } from "@playwright/test";
import { makeKeys, startGuardServer, type GuardServer } from "../support/guardServer.ts";
import { expect, expectAccessible, expectNoSideScroll, test } from "./fixtures.ts";
import { GUARD_PORT, GUARD_URL, LIVE_SITE } from "./sites.ts";

test.describe.configure({ mode: "serial" });
test.use({ trace: "off" }); // 추적 파일에는 입력한 키가 남는다

const keys = makeKeys();
let server: GuardServer;
test.beforeAll(async () => {
  server = await startGuardServer(GUARD_PORT, [new URL(LIVE_SITE.url).origin], keys);
});
test.afterAll(() => server.stop());
test.beforeEach(({ watch }) => {
  watch.origins.add(GUARD_URL);
});

/** fill은 실패하면 값을 로그에 쓴다. 키는 브라우저 안에서 넣는다. */
async function enter(page: Page, key: string) {
  await page.getByLabel("운영 키", { exact: true }).evaluate((input, key) => {
    (input as HTMLInputElement).value = key;
  }, key);
  await page.getByRole("button", { name: "들어가기" }).click();
}
/** 표의 줄마다 보이는 글. 게이트가 여럿이면 줄이 바뀐다. */
const cellsOf = (page: Page) => page.locator("main table tbody tr").evaluateAll((rows) => rows.map((row) => [...row.children].map((cell) => (cell as HTMLElement).innerText.trim())));

test("키가 없거나 틀리면 들어가지 못하고, 맞으면 메모리에만 둔다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true; // 401과 403도 콘솔에 적힌다
  /** 거쳐 간 주소와 콘솔에 적힌 글. 잠깐 남았다가 지워진 것도 본다. */
  const passed: string[] = [];
  page.on("framenavigated", (frame) => passed.push(frame.url()));
  page.on("console", (message) => passed.push(message.text()));
  const expectNothingKept = async (name?: string) => {
    const kept = await page.evaluate(async () =>
      JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage), document.cookie, await indexedDB.databases(), history.state, location.href, window.name, document.title]),
    );
    const places = [kept, await page.content(), ...passed, ...watch.urls];
    // 실패해도 키가 로그에 남지 않게 참과 거짓만 견준다
    for (const secret of [keys.operator, keys.agent]) expect(places.some((place) => place.includes(secret))).toBe(false);
    if (name !== undefined) expect([kept, ...passed, ...watch.urls].some((place) => place.includes(name) || place.includes(encodeURIComponent(name)))).toBe(false);
    expect(await page.context().cookies()).toEqual([]);
  };
  await page.goto("#/ops");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("운영 키를 넣어 주세요");
  const input = page.getByLabel("운영 키", { exact: true });
  await expect(input).toHaveAttribute("type", "password");
  await expect(input).toHaveAttribute("autocomplete", "off");
  await expectAccessible(page);

  await enter(page, makeKeys().operator);
  await expect(input).toHaveAccessibleDescription("키가 맞지 않습니다. 서버를 띄울 때 정한 운영 키를 넣어 주세요.");
  await expect(input).toHaveAttribute("aria-invalid", "true");
  await expect(input).toBeFocused();
  await expectAccessible(page);
  await enter(page, keys.agent);
  await expect(input).toHaveAccessibleDescription("이 키는 운영 키가 아닙니다. 운영 키를 넣어 주세요.");

  await enter(page, keys.operator);
  await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
  await expect(page.getByText("기다리는 호출이 없습니다. 게이트가 정하지 못한 호출이 들어오면 여기에 나옵니다.")).toBeVisible();
  await expect(page.getByText("아직 판정한 호출이 없습니다.")).toBeVisible();
  await expect(input).toHaveCount(0);
  await expectNothingKept();
  await expectAccessible(page);

  const name = "검사하는 사람";
  await page.getByLabel("승인자 이름").fill(name);
  await expectNothingKept(name);
  await page.getByRole("navigation").getByRole("link", { name: "한계" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("한계");
  await page.getByRole("navigation").getByRole("link", { name: "운영" }).click();
  await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
  await expect(page.getByLabel("승인자 이름")).toHaveValue(name);

  await expectNothingKept(name);

  await page.reload();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("운영 키를 넣어 주세요");
});

test("시연: 둘을 기다리게 하고, 첫째를 승인하고 둘째를 거절한다", async ({ page }) => {
  test.setTimeout(90_000);
  const demo = server.demo();
  await page.goto("#/ops");
  await enter(page, keys.operator);
  await expect(page.getByRole("heading", { name: "승인 대기 2건" })).toBeVisible({ timeout: 40_000 });
  await expect(page.locator("main table tbody tr")).toHaveCount(5);
  const tickets = page.locator("main ul > li");
  await expect(tickets.nth(0)).toContainText("reservation_id: Z7GOZK");
  await expect(tickets.nth(0)).toContainText("예약에 여행 보험이 있습니다. 취소 사유가 보험에 드는지는 대화에만 있어서 게이트가 정할 수 없습니다.");
  await expect(tickets.nth(1)).toContainText("reservation_id: DF89BM, cabin: economy");
  await expect(tickets.nth(1)).toContainText("basic_economy_no_flight_change");
  await expect(tickets.nth(0).getByRole("button", { name: "승인" })).toBeDisabled();
  await expect(tickets.nth(0)).toContainText("승인자 이름을 적어야 승인하거나 거절할 수 있습니다.");
  await page.getByLabel("승인자 이름").fill("검사하는 사람");
  await expectAccessible(page);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expectNoSideScroll(page);
    if (process.env.OPS_SHOTS) await page.screenshot({ path: `${process.env.OPS_SHOTS}/my-ops-${String(width)}.png`, fullPage: true });
  }
  await expectAccessible(page);
  await page.setViewportSize({ width: 1280, height: 900 });

  await tickets.nth(0).getByRole("button", { name: "승인" }).click();
  await expect(page.getByRole("status")).toHaveText("승인했습니다. 실행 직전에 한 번 더 판정합니다. 결과는 최근 판정에 나옵니다.");
  await expect(page.getByRole("heading", { name: "승인 대기 1건" })).toBeVisible();
  await expect(tickets).toHaveCount(1);
  await expect(tickets.nth(0).getByRole("button", { name: "승인" })).toBeFocused();
  await tickets.nth(0).getByRole("button", { name: "거절" }).click();
  await expect(page.getByRole("status")).toHaveText("거절했습니다. 호출은 실행하지 않습니다.");
  await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeFocused();
  await expectAccessible(page);

  const { code, output } = await demo;
  expect(output).not.toContain("Traceback");
  expect(code).toBe(0);
  // docs/design-reference/README.md의 시연 순서
  const flights = "update_reservation_flights";
  await expect.poll(() => cellsOf(page)).toEqual([
    [flights, "M20IZO", "통과", "basic_economy_no_flight_change\nno_cabin_change_after_flown", "도구가 실행했습니다"],
    ["cancel_reservation", "NQNU5R", "차단", "cancel_no_flown_segment", "실행하지 않았습니다. 이유와 고치는 법을 돌려줬습니다"],
    ["cancel_reservation", "Z7GOZK", "판정 불가", "cancel_eligibility", "승인 뒤 도구가 실행했습니다"],
    [flights, "DF89BM", "판정 불가", "basic_economy_no_flight_change", "거절해 실행하지 않았습니다"],
    ["delete_user_account", "목록에 없는 도구", "차단", "", "모르는 도구라서 전달하지 않았습니다"],
  ]);
});
