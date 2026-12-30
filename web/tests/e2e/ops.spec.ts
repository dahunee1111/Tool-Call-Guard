/** 운영 화면의 상태. 서버의 답을 바꿔 끼운다. 실제 서버로 보는 것은 ops-demo.spec.ts다. */
import { randomBytes } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import type { Page, Route } from "@playwright/test";
import type { ActivityItem, Approval } from "../../src/api/types.ts";
import { LICENSES, LIVE_LICENSES, LIVE_ONLY } from "../support/licenses.ts";
import { expect, expectAccessible, expectDrawn, expectNoSideScroll, test } from "./fixtures.ts";
import { GUARD_URL, LIVE_SITE } from "./sites.ts";

test.use({ trace: "off" }); // 추적 파일에는 입력한 키가 남는다

/** 서버의 시계. 브라우저의 시계와 몇 해가 다르다. 섞어 세면 곧바로 드러난다. */
const SERVER_NOW = Date.parse("2021-03-04T05:06:07.000Z");
const iso = (ms: number) => new Date(ms).toISOString();

function approval(id: string, seconds: number, change: Partial<Approval> = {}): Approval {
  return {
    approval_id: id, decision_id: 1, status: "pending", reasons: ["cancel_eligibility could not decide."],
    requested_at: iso(SERVER_NOW), expires_at: iso(SERVER_NOW + seconds * 1000), decided_at: null, decided_by: null, note: null, recheck_decision_id: null,
    call: { name: "cancel_reservation", arguments: { reservation_id: id }, call_id: null, run_name: "demo", session_id: "s" },
    gates: [{ gate_id: "cancel_eligibility", undecidable_reason: "The reason is only in the conversation.", undecidable_reason_ko: "취소 사유가 대화에만 있습니다." }],
    ...change,
  };
}
const event = (seq: number, change: Partial<ActivityItem> = {}): ActivityItem => ({
  seq, kind: "decision", tool: "cancel_reservation", arguments: { reservation_id: `R${String(seq)}`, user_id: "someone" }, verdict: "allow",
  gates: [], outcome: "executed", executor: "proxy", approval_id: null, recorded_at: iso(SERVER_NOW), ...change,
});

/** 바꿔 끼운 서버. 두 목록과 답의 상태 코드를 테스트가 정한다. */
class FakeGuard {
  readonly key = randomBytes(24).toString("hex");
  approvals: Approval[] = [];
  activity: ActivityItem[] = [];
  /** 읽기의 답. null이면 끊긴다. */
  reading: number | null = 200;
  /** 승인과 거절의 답. */
  deciding: number | null = 200;
  /** 승인과 거절의 답을 붙들어 둔다. */
  hold: Promise<undefined> = Promise.resolve(undefined);
  reads = 0;
  readonly decided: { path: string; body: unknown }[] = [];
  readonly keysSeen = new Set<string | undefined>();
  #opened = 0;

  async install(page: Page) {
    await page.route(`${GUARD_URL}/**`, (route) => this.#answer(route));
  }

  async #answer(route: Route) {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.startsWith("/v1/report/")) {
      return route.fulfill({ path: `dist/data${url.pathname}.json`, headers: { "Access-Control-Allow-Origin": new URL(LIVE_SITE.url).origin } });
    }
    this.keysSeen.add(request.headers().authorization);
    const reply = (status: number | null, body: unknown) =>
      status === null ? route.abort("connectionrefused") : route.fulfill({ status, json: body, headers: { "Access-Control-Allow-Origin": new URL(LIVE_SITE.url).origin } });
    if (request.method() === "POST") {
      this.decided.push({ path: url.pathname, body: request.postDataJSON() });
      await this.hold;
      const id = url.pathname.split("/")[3];
      if (this.deciding === 200 || this.deciding === 409) this.approvals = this.approvals.filter((item) => item.approval_id !== id);
      return reply(this.deciding, {});
    }
    if (url.pathname === "/v1/activity") return reply(this.reading, { items: this.activity });
    this.reads += 1;
    this.#opened ||= Date.now();
    return reply(this.reading, { now: iso(SERVER_NOW + Date.now() - this.#opened), items: this.approvals });
  }
}

/** 키를 넣고 들어간다. 키는 fill의 로그에 남지 않게 브라우저 안에서 넣는다. */
async function open(page: Page, guard: FakeGuard, by = "검사하는 사람") {
  await guard.install(page);
  await page.goto("#/ops");
  await page.getByLabel("운영 키", { exact: true }).evaluate((input, key) => {
    (input as HTMLInputElement).value = key;
  }, guard.key);
  await page.keyboard.press("Tab");
  await page.getByLabel("운영 키", { exact: true }).press("Enter");
  await expect(page.getByRole("heading", { name: "최근 판정" })).toBeVisible();
  if (by !== "") await page.getByLabel("승인자 이름").fill(by);
}
const tickets = (page: Page) => page.locator("main ul > li");
const press = (page: Page, name: string, nth = 0) => tickets(page).nth(nth).getByRole("button", { name }).click();
/** 쓰는 폭 둘에서 접근성, 말투, 넘침을 본다. */
async function expectSound(page: Page) {
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expectNoSideScroll(page);
    await expectAccessible(page);
  }
}

test.beforeEach(({ watch }) => {
  watch.origins.add(GUARD_URL);
});

test("남은 시간은 서버의 시계로 세고, 0이 되면 만료다", async ({ page }) => {
  const guard = new FakeGuard();
  guard.approvals = [approval("AAAAAA", 6), approval("BBBBBB", 102)];
  await open(page, guard);
  await expect(tickets(page).nth(1)).toContainText(/남은 시간 1분 (?:4[0-2]|3\d)초/);
  await expect(tickets(page).nth(0)).toContainText(/남은 시간 [1-6]초/);
  const first = tickets(page).nth(0);
  await expect(first.getByText("만료", { exact: true })).toBeVisible({ timeout: 9000 });
  await expect(first).toContainText("시간 안에 정하지 않아 만료됐습니다. 호출은 실행하지 않았습니다.");
  await expect(first.getByRole("button")).toHaveCount(0);
  await expect(first).not.toContainText("남은 시간");
  await expect(tickets(page).nth(1).getByRole("button")).toHaveCount(2);
  await expect(page.locator("main [aria-live]")).toHaveCount(0);
  await expectSound(page);
  guard.approvals = [approval("BBBBBB", 102)]; // 서버가 만료로 바꾼 뒤
  await expect(tickets(page)).toHaveCount(1);
});

test("승인자 이름이 비었거나 공백이면 두 단추가 꺼지고 요청이 없다", async ({ page }) => {
  const guard = new FakeGuard();
  guard.approvals = [approval("AAAAAA", 100), approval("BBBBBB", 100)];
  await open(page, guard, "");
  for (const name of ["", "   "]) {
    await page.getByLabel("승인자 이름").fill(name);
    await expect(page.getByText("승인자 이름을 적어야 승인하거나 거절할 수 있습니다.")).toHaveCount(2);
    for (const button of await tickets(page).getByRole("button").all()) await expect(button).toBeDisabled();
    await tickets(page).nth(0).getByRole("button", { name: "승인" }).click({ force: true });
  }
  expect(guard.decided).toEqual([]);
  await expectSound(page);
  await page.getByLabel("승인자 이름").fill("  검사하는 사람 ");
  await expect(page.getByText("승인자 이름을 적어야")).toHaveCount(0);
  await press(page, "거절");
  await expect(page.getByRole("status")).toHaveText("거절했습니다. 호출은 실행하지 않습니다.");
  expect(guard.decided).toEqual([{ path: "/v1/approvals/AAAAAA/reject", body: { by: "검사하는 사람" } }]);
});

test("답을 기다리는 동안 그 탑승권만 잠기고, 목록에서 먼저 빠져도 남아 있다", async ({ page }) => {
  const guard = new FakeGuard();
  guard.approvals = [approval("AAAAAA", 100), approval("BBBBBB", 100)];
  let release: (value: undefined) => void = () => undefined;
  guard.hold = new Promise((resolve) => (release = resolve));
  await open(page, guard);
  await press(page, "승인");
  const first = tickets(page).nth(0);
  await expect(first.getByRole("button", { name: "승인하는 중" })).toBeDisabled();
  await expect(first.getByRole("button", { name: "거절" })).toBeDisabled();
  await expect(tickets(page).nth(1).getByRole("button", { name: "거절" })).toBeEnabled();
  guard.approvals = [approval("BBBBBB", 100)];
  const reads = guard.reads;
  await expect.poll(() => guard.reads).toBeGreaterThan(reads + 1);
  await expect(first).toContainText("AAAAAA");
  release(undefined);
  await expect(tickets(page)).toHaveCount(1);
  await expect(tickets(page).nth(0).getByRole("button", { name: "승인" })).toBeFocused();
  await expect(page.getByRole("status")).toHaveText("승인했습니다. 실행 직전에 한 번 더 판정합니다. 결과는 최근 판정에 나옵니다.");
  await expectSound(page);
  await expect(page.getByRole("status")).toHaveText("", { timeout: 5000 }); // 4초 뒤에 사라진다
});

for (const status of [409, 404]) {
  test(`${String(status)}: 이미 처리됐다고 알리고 목록을 바로 다시 읽는다`, async ({ page, watch }) => {
    watch.failedRequestsExpected = true;
    const guard = new FakeGuard();
    guard.approvals = [approval("AAAAAA", 100), approval("BBBBBB", 100)];
    guard.deciding = status;
    await open(page, guard);
    if (status === 404) await page.route("**/reject", (route) => { guard.approvals = guard.approvals.slice(1); return route.fallback(); });
    // 방금 읽은 뒤라서 2초마다 읽는 차례는 아직 멀다
    const before = guard.reads;
    await expect.poll(() => guard.reads, { intervals: [20] }).toBeGreaterThan(before);
    const reads = guard.reads;
    await press(page, "거절");
    await expect.poll(() => guard.reads, { intervals: [20], timeout: 1000 }).toBeGreaterThan(reads);
    await expect(page.getByRole("status")).toHaveText("이미 처리됐거나 만료된 호출입니다. 목록을 새로 읽었습니다.");
    await expect(tickets(page)).toHaveCount(1);
    await expect(tickets(page).nth(0)).toContainText("BBBBBB");
  });
}

for (const status of [500, 422, null]) {
  test(`승인이 실패하면(${String(status ?? "끊김")}) 탑승권을 그대로 두고 단추를 다시 켠다`, async ({ page, watch }) => {
    watch.failedRequestsExpected = true;
    const guard = new FakeGuard();
    guard.approvals = [approval("AAAAAA", 100)];
    guard.deciding = status;
    await open(page, guard);
    await press(page, "승인");
    await expect(page.getByRole("status")).toHaveText("요청이 실패했습니다. 서버가 켜져 있는지 확인하고 다시 눌러 주세요.");
    await expect(tickets(page)).toHaveCount(1);
    await expect(tickets(page).nth(0).getByRole("button", { name: "승인" })).toBeEnabled();
    await expect(tickets(page).nth(0).getByRole("button", { name: "승인" })).toBeFocused();
    await expect(tickets(page).nth(0).getByRole("button", { name: "거절" })).toBeEnabled();
    if (status === 500) await expectSound(page);
  });
}

for (const [status, text] of [[401, "키가 맞지 않습니다. 서버를 띄울 때 정한 운영 키를 넣어 주세요."], [403, "이 키는 운영 키가 아닙니다. 운영 키를 넣어 주세요."]] as const) {
  for (const where of ["reading", "deciding"] as const) {
    test(`쓰는 도중의 ${String(status)}(${where === "reading" ? "다시 읽기" : "승인"}): 키를 버리고 키 입력으로 돌아간다`, async ({ page, watch }) => {
      watch.failedRequestsExpected = true;
      const guard = new FakeGuard();
      guard.approvals = [approval("AAAAAA", 100)];
      await open(page, guard);
      guard[where] = status;
      if (where === "deciding") await press(page, "승인");
      const input = page.getByLabel("운영 키", { exact: true });
      await expect(input).toHaveAccessibleDescription(text);
      await expect(input).toHaveValue("");
      await expect(tickets(page)).toHaveCount(0);
      const reads = guard.reads;
      await page.waitForTimeout(2500);
      expect(guard.reads).toBe(reads); // 버린 키로 다시 읽지 않는다
    });
  }
}

test("서버가 꺼지면 안내를 보이고, 켜지면 돌아온다. 이름은 남는다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  const guard = new FakeGuard();
  guard.approvals = [approval("AAAAAA", 100)];
  await open(page, guard);
  guard.reading = null;
  await expect(page.getByRole("heading", { name: "가드 서버에 닿지 못했습니다" })).toBeVisible();
  await expect(page.locator("main")).toContainText(GUARD_URL);
  await expect(tickets(page)).toHaveCount(0);
  await expectSound(page);
  guard.reading = 200;
  await expect(tickets(page)).toHaveCount(1); // 누르지 않아도 돌아온다
  await expect(page.getByLabel("승인자 이름")).toHaveValue("검사하는 사람");
  guard.reading = 503;
  await expect(page.getByRole("heading", { name: "가드 서버에 닿지 못했습니다" })).toBeVisible();
  guard.reading = 200;
  const reads = guard.reads;
  await page.getByRole("button", { name: "다시 시도" }).click();
  await expect(tickets(page)).toHaveCount(1);
  expect(guard.reads).toBeGreaterThan(reads);
});

test("키를 물을 때 서버에 닿지 못하면 안내를 보이고, 다시 시도하면 들어간다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  const guard = new FakeGuard();
  guard.reading = null;
  await guard.install(page);
  await page.goto("#/ops");
  await page.getByLabel("운영 키", { exact: true }).evaluate((input, key) => {
    (input as HTMLInputElement).value = key;
  }, guard.key);
  await page.getByRole("button", { name: "들어가기" }).click();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("가드 서버에 닿지 못했습니다");
  guard.reading = 200;
  await page.getByRole("button", { name: "다시 시도" }).click();
  await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
  expect([...guard.keysSeen]).toEqual([`Bearer ${guard.key}`]);
});

test("다시 읽어도 적던 이름과 초점이 남고, 가려진 탭에서는 읽지 않는다", async ({ page }) => {
  const guard = new FakeGuard();
  guard.approvals = [approval("AAAAAA", 100)];
  await open(page, guard);
  const name = page.getByLabel("승인자 이름");
  await name.focus();
  guard.approvals = [approval("CCCCCC", 100), ...guard.approvals];
  await expect(tickets(page)).toHaveCount(2);
  await expect(name).toBeFocused();
  await expect(name).toHaveValue("검사하는 사람");
  await tickets(page).nth(1).getByRole("button", { name: "거절" }).focus();
  guard.approvals = guard.approvals.slice(1);
  await expect(tickets(page)).toHaveCount(1);
  await expect(tickets(page).nth(0).getByRole("button", { name: "거절" })).toBeFocused();

  const hide = (state: string) =>
    page.evaluate((state) => {
      Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
  await hide("hidden");
  await page.waitForTimeout(300); // 걸려 있던 것이 끝난다
  const reads = guard.reads;
  await page.waitForTimeout(2600);
  expect(guard.reads).toBe(reads);
  await hide("visible");
  await expect.poll(() => guard.reads, { timeout: 1000 }).toBe(reads + 1);
  await page.getByRole("navigation").getByRole("link", { name: "한계" }).click();
  await page.waitForTimeout(300);
  const left = guard.reads;
  await page.waitForTimeout(2600);
  expect(guard.reads).toBe(left); // 화면을 떠나면 멈춘다
});

test("승인을 받도록 정해 둔 도구와, 한국어 이유가 없는 게이트", async ({ page }) => {
  const guard = new FakeGuard();
  guard.approvals = [
    approval("AAAAAA", 100, { gates: [], reasons: ["This tool always needs approval."] }),
    approval("BBBBBB", 100, { gates: [{ gate_id: "cancel_eligibility", undecidable_reason: "Only the conversation tells.", undecidable_reason_ko: null }] }),
  ];
  await open(page, guard);
  const [first, second] = [tickets(page).nth(0), tickets(page).nth(1)];
  await expect(first.getByText("승인 필요", { exact: true })).toBeVisible();
  await expect(first).not.toContainText("판정 불가");
  await expect(first.locator('[lang="en"]', { hasText: "This tool always needs approval." })).toBeVisible();
  await expect(second.getByText("판정 불가", { exact: true })).toHaveCount(2); // 도장과 딱지
  await expect(second.locator('p[lang="en"]')).toHaveText("Only the conversation tells.");
  await expect(second.locator("p:not([lang])")).toHaveCount(0);
});

const UNDECIDED = [{ gate_id: "passed_gate", outcome: "allow" }, { gate_id: "unsure_gate", outcome: "undecidable" }];
const BLOCKING = [{ gate_id: "passed_gate", outcome: "allow" }, { gate_id: "blocking_gate", outcome: "block" }];
/** docs/design-reference/README.md의 열두 줄과, 표에 없는 값. 바꿀 것, 대상, 판정, 게이트, 처리. */
const ROWS: [change: Partial<ActivityItem> | { outcome: string }, target: string, verdict: string, gates: string, handling: string][] = [
  [{ gates: [{ gate_id: "one", outcome: "allow" }, { gate_id: "two", outcome: "allow" }] }, "R1", "통과", "one\ntwo", "도구가 실행했습니다"],
  [{ outcome: "upstream_error", arguments: { user_id: "someone" } }, "someone", "통과", "", "도구가 오류를 돌려줬습니다"],
  [{ verdict: "block", outcome: "not_executed", gates: BLOCKING }, "R3", "차단", "blocking_gate", "실행하지 않았습니다. 이유와 고치는 법을 돌려줬습니다"],
  [{ verdict: "needs_approval", outcome: "waiting", gates: UNDECIDED }, "R4", "판정 불가", "unsure_gate", "승인을 기다립니다"],
  [{ verdict: "needs_approval", outcome: "executed", gates: UNDECIDED }, "R5", "판정 불가", "unsure_gate", "승인 뒤 도구가 실행했습니다"],
  [{ verdict: "needs_approval", outcome: "upstream_error", gates: UNDECIDED }, "R6", "판정 불가", "unsure_gate", "승인 뒤 도구가 오류를 돌려줬습니다"],
  [{ verdict: "needs_approval", outcome: "rejected", gates: UNDECIDED }, "R7", "판정 불가", "unsure_gate", "거절해 실행하지 않았습니다"],
  [{ verdict: "needs_approval", outcome: "expired", gates: UNDECIDED }, "R8", "판정 불가", "unsure_gate", "만료돼 실행하지 않았습니다"],
  [{ verdict: "needs_approval", outcome: "recheck_blocked", gates: UNDECIDED }, "R9", "판정 불가", "unsure_gate", "승인했지만 다시 판정에서 막혀 실행하지 않았습니다"],
  [{ kind: "unknown_tool", verdict: "block", outcome: "not_executed" }, "목록에 없는 도구", "차단", "", "모르는 도구라서 전달하지 않았습니다"],
  [{ kind: "guard_error", verdict: "block", outcome: "not_executed", gates: BLOCKING }, "R11", "차단", "", "게이트 오류라서 전달하지 않았습니다"],
  [{ outcome: null, arguments: {} }, "", "통과", "", "처리 결과가 기록되지 않았습니다"],
  [{ outcome: "queued_elsewhere" }, "R13", "통과", "", "queued_elsewhere"],
  [{ verdict: "needs_approval", outcome: "waiting", gates: [{ gate_id: "passed_gate", outcome: "allow" }] }, "R14", "승인 필요", "", "승인을 기다립니다"],
];

test("최근 판정: 기록마다의 대상, 판정, 게이트, 처리", async ({ page }) => {
  const guard = new FakeGuard();
  guard.activity = ROWS.map(([change], i) => event(i + 1, change as Partial<ActivityItem>));
  await open(page, guard);
  const rows = page.locator("main table tbody tr");
  await expect(rows).toHaveCount(ROWS.length);
  const found = await rows.evaluateAll((all) => all.map((row) => [...row.children].slice(1).map((cell) => (cell as HTMLElement).innerText.trim())));
  expect(found).toEqual(ROWS.map(([, ...cells]) => cells));
  // 빨강은 "차단" 딱지뿐이고, 정하지 못한 것은 점선이다
  const badges = await rows.evaluateAll((all) =>
    all.map((row) => {
      const badge = row.children[2]?.firstElementChild as Element;
      const { color, borderTopColor, borderTopStyle } = getComputedStyle(badge);
      return [badge.textContent, color === "rgb(200, 32, 28)" && borderTopColor === color, borderTopStyle];
    }),
  );
  expect(badges).toEqual(ROWS.map(([, , verdict]) => [verdict, verdict === "차단", verdict === "통과" || verdict === "차단" ? "solid" : "dashed"]));
  await expectSound(page);
  // 휴대폰에서는 대상이 호출 아래로 내려간다
  expect((await rows.nth(0).evaluate((row) => (row as HTMLElement).innerText)).replace(/\s+/g, " ")).toBe("cancel_reservation R1 통과 도구가 실행했습니다");
});

test("키보드만으로 들어가서 승인한다", async ({ page }) => {
  const guard = new FakeGuard();
  guard.approvals = [approval("AAAAAA", 100)];
  await guard.install(page);
  await page.goto("#/ops");
  await expect(page.getByLabel("운영 키", { exact: true })).toBeVisible();
  const tabTo = async (matches: () => Promise<boolean>) => {
    for (let i = 0; i < 20; i += 1) {
      await page.keyboard.press("Tab");
      if (await matches()) return;
    }
    throw new Error("탭 키로 닿지 못했다");
  };
  const on = (role: "button" | "textbox", name: string) => () => page.getByRole(role, { name, exact: true }).evaluateAll((all) => all.includes(document.activeElement as HTMLElement));
  await tabTo(() => page.getByLabel("운영 키", { exact: true }).evaluate((e) => e === document.activeElement));
  await page.keyboard.insertText(guard.key);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "승인 대기 1건" })).toBeVisible();
  await tabTo(on("textbox", "승인자 이름"));
  await page.keyboard.insertText("검사하는 사람");
  await tabTo(on("button", "승인"));
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeFocused();
  expect(guard.decided.length).toBe(1);
});

test("운영 화면의 파일을 받지 못하면 운영 주소에만 안내가 보이고, 새로 고치면 다시 받는다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  const guard = new FakeGuard();
  await guard.install(page);
  let missing = true;
  await page.route("**/assets/Ops-*.js", (route) => (missing ? route.abort() : route.fallback()));
  await page.goto("");
  await expectDrawn(page, "개요");
  await page.getByRole("navigation").getByRole("link", { name: "운영" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("운영");
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("운영 화면을 불러오지 못했습니다");
  await expect(page.getByText("화면의 파일을 받지 못했습니다. 새로 고쳐도 같으면 가드 서버가 켜져 있는지 확인해 주세요.")).toBeVisible();
  await expectSound(page);
  missing = false;
  await page.getByRole("button", { name: "새로 고침" }).click();
  await expect(page.getByRole("heading", { level: 2 })).toHaveText("운영 키를 넣어 주세요");
  // 받지 못한 이유는 콘솔에 한 번 남긴다
  expect(watch.problems.splice(0)).toEqual([expect.stringContaining("Failed to fetch dynamically imported module")]);
});

test("live 빌드에는 운영 화면의 글과 주소가 있다", async ({ page }) => {
  await page.goto("#/ops");
  const code = readdirSync("dist-live/assets").filter((name) => name.endsWith(".js")).map((name) => readFileSync(`dist-live/assets/${name}`, "utf8")).join("\n");
  for (const text of ["승인자 이름", "/v1/approvals", "/v1/activity", "만료돼 실행하지 않았습니다"]) expect(code).toContain(text);
});

test("live 빌드에는 같은 라이선스 파일과 Vite의 것이 있다", async ({ page }) => {
  await page.goto("#/ops");
  expect(readdirSync("dist-live/licenses").map((name) => `licenses/${name}`).sort()).toEqual(LIVE_LICENSES);
  for (const name of LICENSES) expect(readFileSync(`dist-live/${name}`).equals(readFileSync(`dist/${name}`)), name).toBe(true);
  expect(readFileSync(`dist-live/${LIVE_ONLY}`).equals(readFileSync("node_modules/vite/LICENSE.md"))).toBe(true);
});
