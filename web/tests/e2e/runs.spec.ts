/** 실행 기록 화면. 시행 하나하나의 내용은 tests/trials가 모두 그려서 본다. 여기서는 브라우저에서만 보이는 것을 본다. */
import type { Page } from "@playwright/test";
import type { RunsOut, TrialOut } from "../../src/api/types.ts";
import { CLAIMS } from "../../src/claims.ts";
import { show, type Input, type Rule } from "../../src/display/rules.ts";
import { expect, expectAccessible, expectDrawn, expectNoSideScroll, test } from "./fixtures.ts";
import { changed, claimsOf, expectNoLooseNumbers, expectShown, isNumeric, marksOf, resolve, snapshotOf } from "./shown.ts";

const runs = snapshotOf("runs") as RunsOut;
const trialOf = (run: string, task: string, trial: number | string) => snapshotOf(`runs/${run}/trials/${task}/${String(trial)}`) as TrialOut;
const SPLITS = { dev: "개발 집합", focus: "집중 실험", test: "시험 집합" };

const record = (page: Page) => page.locator("main > section").last().locator("> div").last();
const picker = (page: Page) => page.locator("main > section").last().locator("> div").first();
const select = (page: Page, name: string) => page.getByRole("combobox", { name, exact: true });
const top = (page: Page) => page.evaluate(() => window.scrollY);

/** 머리의 제목과 그 아래 줄. */
function headOf({ run, task, trial }: { run: string; task: string; trial: number }) {
  const { split, condition } = runs.runs.find((r) => r.run === run) as RunsOut["runs"][number];
  const name = runs.featured.find(({ ref }) => ref.run === run && ref.task === task && ref.trial === trial)?.name;
  const which = `과제 ${task}, 시행 ${String(trial)}`;
  const where = `${SPLITS[split]} 조건 ${condition}`;
  return name === undefined ? [which, where] : [name, `${where}, ${which}`];
}
const headNow = async (page: Page) => [await record(page).locator("h2").textContent(), await record(page).locator("h2 + p").textContent()];
const expectHead = (page: Page, ref: { run: string; task: string; trial: number }) => expect.poll(() => headNow(page).catch(() => [])).toEqual(headOf(ref));

/** 빨강으로 쓴 글. 게이트가 막았거나 막았을 때만 쓴다. */
const redTexts = (page: Page) =>
  record(page).evaluate((root) => {
    const probe = document.createElement("i");
    probe.style.color = "var(--red)";
    root.append(probe);
    const red = getComputedStyle(probe).color;
    probe.remove();
    return [...root.querySelectorAll("*")]
      .filter((e) => getComputedStyle(e).color === red && getComputedStyle(e.parentElement as Element).color !== red)
      .map((e) => e.textContent);
  });

/** README의 "상태"에 쓴 기록과 고른 기록. */
const STATES = [
  ["d25_focus_E", "20", 12], ["d25_focus_C", "14", 1], ["d26_A_test", "37", 4], ["d26_E_test", "29", 1], ["d26_A_test", "31", 2],
  ["d26_E_test", "22", 0], ["d26_A_test", "25", 1], ["d26_A_test", "13", 0], ["d26_B_test", "8", 0],
] as const;

for (const [run, task, trial] of STATES) {
  test(`${run} ${task} ${String(trial)}: 접은 모양과 편 모양의 글, 숫자, 접근성`, async ({ page }) => {
    const document = { runs, trial: trialOf(run, task, trial) };
    await page.goto(`#/runs/${run}/${task}/${String(trial)}`);
    await expectDrawn(page, "실행 기록");
    expect(await headNow(page)).toEqual(headOf({ run, task, trial }));
    const caption = runs.featured.find(({ ref }) => ref.run === run && ref.task === task && ref.trial === trial)?.caption;
    if (caption !== undefined) await expect(record(page).getByText(caption, { exact: true })).toBeVisible();
    const fixed = Array.from({ length: document.trial.counts.write_calls }, (_, i) => ({ text: String(i + 1), fixed: "call", why: "쓰기 호출의 차례" }));
    const english = record(page).getByRole("button", { name: "영어 원문" });
    await expect(english).toHaveCount(document.trial.translated === "none" ? 0 : 1);
    for (const shape of ["접은", "편", "영어 원문"]) {
      if (shape === "영어 원문") {
        if (document.trial.translated === "none") continue;
        await english.click();
        await expect(english).toHaveAttribute("aria-pressed", "true");
      }
      if (shape === "편") {
        const closed = record(page).locator('button[aria-expanded="false"]');
        while ((await closed.count()) > 0) await closed.first().click();
      }
      expectShown(await marksOf(page), document);
      await expectNoLooseNumbers(page, fixed);
      await expectNoSideScroll(page);
      await expectAccessible(page);
      expect((await redTexts(page)).filter((text) => !["차단", "차단 (기록만)", "막았을 호출"].includes(text))).toEqual([]);
    }
    const blocks = document.trial.counts.would_block;
    expect((await redTexts(page)).length).toBe(2 * blocks); // 도장과 게이트의 판정
  });
}

test("고른 기록 여섯이 링크로 열리고, 주소가 없으면 첫 기록이다", async ({ page }) => {
  await page.goto("#/runs");
  const links = picker(page).getByRole("link");
  await expect(links).toHaveCount(runs.featured.length);
  for (const [i, { ref, name, caption }] of runs.featured.entries()) {
    if (i > 0) await links.nth(i).click();
    await expectHead(page, ref);
    await expect(links.nth(i)).toHaveText(`${name}${runs.runs.find((r) => r.run === ref.run)?.label ?? ""}, 과제 ${ref.task}`);
    await expect(record(page).getByText(caption, { exact: true })).toBeVisible();
    await expect(picker(page).locator("[aria-current]")).toHaveText(await links.nth(i).innerText().then((t) => t.replace("\n", "")));
    expect(new URL(page.url()).hash).toBe(i === 0 ? "#/runs" : `#/runs/${ref.run}/${ref.task}/${String(ref.trial)}`);
    if (i > 0) await expect(links.nth(i)).toBeFocused();
  }
});

test("고른 기록마다 그림 기호가 하나씩 있다", async ({ page }) => {
  // 기호는 이름으로 고른다. 이름이 바뀌면 기호가 조용히 사라진다
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  const icons = await picker(page).getByRole("link").evaluateAll((all) => all.map((link) => link.querySelectorAll('svg[aria-hidden="true"]').length));
  expect(icons).toEqual(runs.featured.map(() => 1));
});

test("옮긴 글 안의 고정폭 식별자는 줄 가운데에서 끊기지 않는다", async ({ page }) => {
  let seen = 0;
  for (const { ref } of runs.featured) {
    await page.goto(`#/runs/${ref.run}/${ref.task}/${String(ref.trial)}`);
    await expectHead(page, ref);
    const closed = record(page).locator('button[aria-expanded="false"]');
    while ((await closed.count()) > 0) await closed.first().click();
    const codes = await record(page).locator('[data-as="korean"] code').evaluateAll((all) => all.map((code) => [code.textContent, code.getClientRects().length]));
    expect(codes.filter(([, lines]) => lines !== 1)).toEqual([]);
    seen += codes.length;
    await expectNoSideScroll(page);
  }
  expect(seen).toBeGreaterThan(5);
});

test("선택 상자 셋으로 시행을 바꾼다. 초점이 남고 화면이 움직이지 않으며 한 줄로 알린다", async ({ page, watch }) => {
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  await expect(page.getByRole("status")).toBeEmpty();
  // 답이 늦어도 화면의 높이가 줄지 않아야 한다
  await page.route("**/trials/**", async (route) => {
    await new Promise((done) => setTimeout(done, 400));
    await route.continue();
  });
  await select(page, "실행").focus();
  await page.evaluate(() => {
    window.scrollTo(0, 500);
  });
  const before = await top(page);
  expect(before).toBeGreaterThan(300);

  const [first] = (runs.runs.find((r) => r.run === "d26_A_test") as RunsOut["runs"][number]).trials;
  await page.keyboard.press("ArrowDown"); // 집중 실험 E에서 시험 집합 A로
  if (first) await expectHead(page, { run: "d26_A_test", ...first });
  await expect(select(page, "실행")).toBeFocused();
  await expect(page.getByRole("status")).toHaveText(`고른 기록: 시험 집합 조건 A, 과제 ${first?.task ?? ""}, 시행 ${String(first?.trial)}`);
  expect(await top(page)).toBe(before);

  await select(page, "과제").selectOption("37");
  await expectHead(page, { run: "d26_A_test", task: "37", trial: 0 });
  await select(page, "시행").focus();
  await page.keyboard.press("End");
  await expectHead(page, { run: "d26_A_test", task: "37", trial: 4 });
  await expect(select(page, "시행")).toBeFocused();
  expect(await top(page)).toBe(before);
  expect(new URL(page.url()).hash).toBe("#/runs/d26_A_test/37/4");
  expect(watch.urls.filter((url) => url.endsWith("/report/runs.json")).length).toBe(1); // 목록은 한 번만 받는다

  const options = (name: string) => select(page, name).locator("option").allTextContents();
  const run = runs.runs.find((r) => r.run === "d26_A_test") as RunsOut["runs"][number];
  expect(await options("실행")).toEqual(runs.runs.map((r) => r.label));
  expect(await options("과제")).toEqual([...new Set(run.trials.map((t) => `과제 ${t.task}`))]);
  expect(await options("시행")).toEqual(run.trials.filter((t) => t.task === "37").map((t) => show("trialOption", t)));
});

test("구간, 긴 글, 원문을 펴고 접는다. 시행을 바꾸면 처음으로 돌아간다", async ({ page }) => {
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  const [fold] = trialOf("d25_focus_E", "20", 12).folds;
  const button = record(page).getByRole("button", { name: `${fold?.name ?? ""} ` });
  const opened = record(page).locator('[data-part="opened"]');
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(opened).toBeVisible();
  await expect(button).toHaveCount(2);
  await expect(button.last()).toHaveAttribute("aria-expanded", "true");
  await button.last().click(); // 아래의 단추로 접으면 위의 단추로 초점이 간다
  await expect(opened).toHaveCount(0);
  await expect(button).toBeFocused();
  await expect(button).toHaveAttribute("aria-expanded", "false");
  await button.click();

  const line = record(page).locator('[data-part="line"]').filter({ has: page.getByText("[18]", { exact: true }) });
  const text = line.locator("[data-at$=text_ko]");
  const short = await text.innerText();
  await line.getByRole("button", { name: "전체 보기" }).click();
  await expect(line.getByRole("button", { name: "접기" })).toHaveAttribute("aria-expanded", "true");
  expect((await text.innerText()).length).toBeGreaterThan(short.length);
  await line.getByRole("button", { name: "접기" }).click();
  expect(await text.innerText()).toBe(short);

  const ticket = record(page).locator('[data-part="write"]').last();
  await ticket.getByRole("button", { name: "인자와 결과 보기" }).click();
  await expect(ticket.locator("pre")).toHaveCount(2);
  await expect(ticket.getByRole("button", { name: "인자와 결과 접기" })).toHaveAttribute("aria-expanded", "true");

  await picker(page).getByRole("link").nth(2).click();
  await expectHead(page, { run: "d26_A_test", task: "37", trial: 4 });
  await expect(record(page).locator('[aria-expanded="true"]')).toHaveCount(0);
  await picker(page).getByRole("link").first().click();
  await expectHead(page, { run: "d25_focus_E", task: "20", trial: 12 });
  await expect(record(page).locator('[aria-expanded="true"]')).toHaveCount(0);
});

test("언어: 처음은 한국어이고, 자판으로 바꾸고, 시행을 바꿔도 남고, 새로 고치면 돌아온다", async ({ page }) => {
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  const button = (name: string) => record(page).getByRole("button", { name, exact: true });
  const chosen = () => record(page).locator('[data-part="language"] [aria-pressed="true"]');
  const first = record(page).locator('[data-part="line"]').first();
  const [hello] = trialOf("d25_focus_E", "20", 12).steps;
  const stored = () => page.evaluate(async () => [localStorage.length, sessionStorage.length, document.cookie, (await indexedDB.databases()).length]);

  await expect(chosen()).toHaveText("한국어");
  await expect(first).toContainText(hello?.text_ko ?? "-");
  const at = page.url();
  await button("한국어").focus();
  await page.keyboard.press("Tab");
  await expect(button("영어 원문")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(chosen()).toHaveText("영어 원문");
  await expect(button("영어 원문")).toBeFocused();
  await expect(first).toContainText(hello?.text ?? "-");
  await expect(first.locator('[lang="en"]')).toHaveCount(1);
  expect(page.url()).toBe(at);

  // 게이트의 글만 옮긴 시행, 옮긴 글이 없는 시행을 거쳐도 남는다
  for (const { task, trial } of [{ task: "31", trial: 2 }, { task: "13", trial: 0 }, { task: "37", trial: 4 }]) {
    await page.evaluate((hash) => {
      window.location.hash = hash;
    }, `#/runs/d26_A_test/${task}/${String(trial)}`);
    await expectHead(page, { run: "d26_A_test", task, trial });
    if (trialOf("d26_A_test", task, trial).translated !== "none") await expect(chosen()).toHaveText("영어 원문");
    expect(new URL(page.url()).hash).toBe(`#/runs/d26_A_test/${task}/${String(trial)}`);
  }
  expect(await stored()).toEqual([0, 0, "", 0]);

  await page.reload();
  await expectDrawn(page, "실행 기록");
  await expect(chosen()).toHaveText("한국어");
  await button("영어 원문").click();
  await button("한국어").focus();
  await page.keyboard.press("Space");
  await expect(chosen()).toHaveText("한국어");
});

for (const [name, path, where] of [
  ["목록에 없는 시행", "d26_A_test/99/0", ["d26_A_test", "99", "0"]],
  ["없는 실행", "%3Cb%3Ex/1/2", ["<b>x", "1", "2"]],
] as const) {
  test(`없는 시행: ${name}`, async ({ page }) => {
    await page.goto(`#/runs/${path}`);
    await expect(record(page).locator("h2")).toHaveText("이 시행은 기록에 없습니다");
    await expect(record(page)).toContainText(`${where[0]} 과제 ${where[1]} 시행 ${where[2]}은 기록에 없습니다. 주소를 확인하거나 다른 시행을 골라 주세요.`);
    await expect(picker(page).getByRole("link")).toHaveCount(runs.featured.length);
    await expect(picker(page).locator("[aria-current]")).toHaveCount(0);
    await expectNoSideScroll(page);
    await expectAccessible(page);
    await page.getByRole("link", { name: "고른 기록으로 가기" }).click();
    await expectDrawn(page, "실행 기록");
    expect(new URL(page.url()).hash).toBe("#/runs");
    await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  });
}

test("목록에는 있는데 파일이 없으면 없는 시행이고, 닿지 못하면 다시 시도한다", async ({ page, watch }) => {
  watch.failedRequestsExpected = true;
  await page.route("**/trials/37/4.json", (route) => route.fulfill({ status: 404 }));
  await page.goto("#/runs/d26_A_test/37/4");
  await expect(record(page).locator("h2")).toHaveText("이 시행은 기록에 없습니다");
  await page.route("**/trials/31/2.json", (route) => route.abort());
  await picker(page).getByRole("link", { name: "판정 불가로 넘어간 호출" }).click();
  await expect(record(page).locator("h2")).toHaveText("기록을 불러오지 못했습니다");
  await page.unroute("**/trials/31/2.json");
  await record(page).getByRole("button", { name: "다시 시도" }).click();
  await expectHead(page, { run: "d26_A_test", task: "31", trial: 2 });
});

test("응답을 바꾸면 화면도 모두 바뀐다", async ({ page }) => {
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  const response = { runs, trial: trialOf("d25_focus_E", "20", 12) };
  // 실행과 과제는 시행을 찾는 열쇠이고, split의 이름은 고정 문구다
  const keep = /\/split$|\/task$/;
  const other = changed(response, await marksOf(page), keep) as typeof response;
  // 숫자와 글이 아닌 자리: 목록의 길이, 인자, 판정
  other.runs.runs.at(-1)?.trials.pop();
  for (const step of other.trial.steps) {
    if (step.call) step.call.arguments = { ...step.call.arguments, reservation_id: "변", 변: "변" };
    if (step.decision) Object.assign(step.decision, step.decision.enforced ? { enforced: false, would_block: false } : { enforced: true, would_block: true });
  }
  await page.route("**/data/v1/report/runs.json", (route) => route.fulfill({ json: other.runs }));
  await page.route("**/trials/**", (route) => route.fulfill({ json: other.trial }));
  await page.reload();
  await expectDrawn(page, "실행 기록");
  const marks = await marksOf(page);
  expectShown(marks, other);
  const same = marks.filter(({ at, as, text }) => {
    if (keep.test(at)) return false;
    try {
      return text === show(as, resolve(response, at) as Input<Rule>);
    } catch {
      return false; // 바꾸기 전에는 없던 자리다
    }
  });
  // 예약 도구의 요약은 정한 인자만 쓴다. 안쪽 숫자(금액)는 changed가 바꾼다
  expect(same).toEqual([]);
  expect(marks.filter(isNumeric).length).toBeGreaterThan(5);
});

test("결과에 기댄 문장, 제목의 차례, 760px과 761px", async ({ page }) => {
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  const listed = Object.entries(CLAIMS).filter(([, claim]) => claim.screen === "runs").flatMap(([id, claim]) => claim.places.map((text) => `${id}: ${text}`));
  const sorted = (texts: string[]) => page.evaluate((all) => all.sort(), texts);
  // 옮긴 글이 없는 시행에만 나오는 문장이 하나 있다
  const only = listed.filter((text) => text.startsWith("only-featured-translated: "));
  expect(only.length).toBe(1);
  expect(await claimsOf(page)).toEqual(await sorted(listed.filter((text) => !only.includes(text))));
  expect(trialOf("d26_B_test", "8", 0).translated).toBe("none");
  await page.goto("#/runs/d26_B_test/8/0");
  await expectHead(page, { run: "d26_B_test", task: "8", trial: 0 });
  expect(await claimsOf(page)).toEqual(await sorted(listed));
  await page.goto("#/runs");
  await expectHead(page, { run: "d25_focus_E", task: "20", trial: 12 });
  await expect(page.locator("main :is(h1, h2, h3, h4)")).toHaveText(["실행 기록", "보여 주려고 고른 기록 여섯 개", "전체 기록에서 고르기", runs.featured[0]?.name ?? ""]);
  for (const width of [760, 761]) {
    await page.setViewportSize({ width, height: 900 });
    await expectNoSideScroll(page);
    await expectAccessible(page);
    const row = await picker(page).locator("ul").evaluate((ul) => ul.scrollWidth > ul.clientWidth);
    expect(row).toBe(width === 760);
  }
});

test("공개하는 시행의 주소를 한 탭에서 모두 연다 @once", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("#/runs");
  await expectDrawn(page, "실행 기록");
  const wrong: unknown[] = [];
  for (const { run, trials } of runs.runs) {
    for (const { task, trial } of trials) {
      const expected = headOf({ run, task, trial });
      const found = await page.evaluate(
        async ([hash, expected]) => {
          window.location.hash = hash;
          const head = () => [...document.querySelectorAll("main > section:last-of-type > div:last-child :is(h2, h2 + p)")].map((e) => e.textContent);
          for (let i = 0; i < 300 && head().join("|") !== expected; i++) await new Promise((done) => setTimeout(done, 10));
          return head();
        },
        [`#/runs/${run}/${task}/${String(trial)}`, expected.join("|")] as const,
      );
      if (found.join("|") !== expected.join("|")) wrong.push([run, task, trial, found]);
    }
  }
  expect(wrong).toEqual([]);
});
