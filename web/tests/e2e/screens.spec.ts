/** 내용을 그린 화면의 검사. 숫자와 그림이 응답과 원본에서 왔는지, 문장마다 참인지 보는 함수가 있는지 본다. */
import type { OverviewOut, ResultsOut } from "../../src/api/types.ts";
import { CLAIMS } from "../../src/claims.ts";
import { show, type Input, type Rule } from "../../src/display/rules.ts";
import { expect, expectAccessible, expectDrawn, expectNoSideScroll, test } from "./fixtures.ts";
import {
  changed, claimsOf, drawingsOf, expectDrawings, expectNoLooseNumbers, expectRowsMatch, expectSameAsFiles, expectShown, isNumeric, marksOf,
  resolve, snapshotOf, type Columns, type FixedText,
} from "./shown.ts";

interface ScreenCheck {
  tab: string;
  path: string;
  data: "overview" | "results";
  headings: string[];
  fixed: FixedText[];
  /** 이름표가 응답에서 온 행의 수. 응답에서 센다. */
  rows: (response: unknown) => number;
  /** 그 표와 그림마다 행에 나오는 값의 차례. */
  columns: Columns[];
  /** 그려진 막대, 빗금, 선, 점, 칸 그림의 수. 값이 0인 막대는 숫자판이라 세지 않는다. */
  drawings: (response: unknown) => number;
  /** 막대의 길이가 100%인 값. */
  fullOf: (response: unknown) => (at: string) => number;
  /** 바꾼 응답에서 그대로 두는 자리. */
  keep: RegExp;
}

const value = ({ value: v }: { value: number | null }) => v ?? 0;

/** 이 응답이었다면 화면에 나왔을 글. */
function expectedTexts(marks: { at: string; as: Rule }[], response: unknown): string[] {
  return marks.map(({ at, as }) => show(as, resolve(response, at) as Input<Rule>));
}

const PASS_RATES: Columns = () => ["label", "final", "db", "pass_hat_5"];
const COMPARISON: Columns = ({ baseline }) => ["compare_label", baseline === "A" ? "baseline" : "baseline_label", "role", "diff", "interval/low", "interval/high"];
/** "18 / 19"와 낭독기용 "19개 가운데 18개", 비율과 구간. */
const RECOVERY: Columns = () => ["label", "passed", "n", "n", "passed", "rate", "interval/low", "interval/high"];
const FAILURES: Columns = ({ name }) => ["name", "total", ...(name === "정책 위반" ? ["/failures/covered_by_gates"] : [])];

const CHECKS: ScreenCheck[] = [
  {
    tab: "개요",
    path: "/",
    data: "overview",
    headings: ["실제 실행 기록에서: 호출 한 장이 게이트를 지나는 과정", "어떻게 동작하나요", "어떻게 쟀나요"],
    fixed: [
      ...["1", "2"].map((text) => ({ text, fixed: "call", why: "탑승권의 차례" })),
      ...["1", "2", "3", "4"].map((text) => ({ text, fixed: "plate", why: "번호판" })),
      { text: "0을 포함합니다", why: "차이가 없다는 뜻의 0. 참인지는 not-raised가 본다" },
    ],
    rows: () => 0,
    columns: [],
    drawings: () => 5, // 칸 그림: 기록만 할 때와 막을 때, 고치는 법까지와 막기만, 정답 호출
    fullOf: () => () => 1,
    keep: /^$/,
  },
  {
    tab: "결과",
    path: "/results",
    data: "results",
    headings: ["위반이 실행된 시행", "막힌 뒤에 과제를 끝냈나요", "통과율은 달라지지 않았습니다", "실패한 시행은 무엇이었나요", "미리 적어 둔 예상", "측정 정보"],
    fixed: [
      { text: "5번 모두 통과", why: "지표의 이름. 참인지는 five-times가 본다" },
      { text: "sha256", why: "해시 방식의 이름" },
      ...["-10", "-5", "0", "+5", "+10"].map((text) => ({ text, fixed: "tick", why: "구간 그림의 눈금" })),
      ...["0%", "25%", "50%", "75%", "100%"].map((text) => ({ text, fixed: "tick", why: "통과 비율 그림의 눈금" })),
      ...["2", "4", "6", "5", "10", "15"].map((text) => ({ text, fixed: "tick", why: "막대 그림의 눈금. 끝값에서 나온다" })),
    ],
    rows: (response) => {
      const r = response as ResultsOut;
      const inSplits = r.splits.flatMap((s) => [s.rows, s.comparisons, s.covered_violations]);
      return [...inSplits, r.recovery, r.uncovered_violations[0]?.by_condition ?? [], r.failures.groups].reduce((n, list) => n + list.length, 0);
    },
    columns: [
      () => ["label", "violation_trials"],
      () => ["label", "violation_trials"],
      () => ["label", "trials"],
      RECOVERY,
      PASS_RATES,
      PASS_RATES,
      COMPARISON,
      COMPARISON,
      FAILURES,
    ],
    drawings: (response) => {
      const r = response as ResultsOut;
      const covered = r.splits.flatMap((s) => s.covered_violations.map((row) => row.violation_trials));
      const bars = [...covered, ...(r.uncovered_violations[0]?.by_condition ?? []).map((row) => row.trials), ...r.recovery.map((row) => row.rate), ...r.failures.groups.map((g) => g.total)];
      return bars.filter((bar) => value(bar) !== 0).length + 1 + r.recovery.length + 2 * r.splits.flatMap((s) => s.comparisons).length;
    },
    fullOf: (response) => {
      const r = response as ResultsOut;
      const covered = r.splits.flatMap((s) => s.covered_violations.map((row) => value(row.violation_trials)));
      const violations = Math.max(...covered, ...(r.uncovered_violations[0]?.by_condition ?? []).map((row) => value(row.trials)));
      const failures = Math.max(...r.failures.groups.map((group) => value(group.total)));
      return (at) => (at.startsWith("/failures/") ? failures : at.startsWith("/recovery/") ? 1 : violations);
    },
    // 화면이 "정책 위반"과 "누락"을 이름으로 찾고, 기준선이 "A"인지 보고 이름을 고른다
    keep: /^\/failures\/groups\/\d+\/name$|\/baseline$/,
  },
];

for (const { tab, path, data, headings, fixed, rows, columns, drawings: count, fullOf, keep } of CHECKS) {
  test(`${tab}: 표시가 붙은 글이 응답과 같고, 응답은 원본 파일과 같다`, async ({ page, viewport }) => {
    await page.goto(`#${path}`);
    await expectDrawn(page, tab);
    const [marks, response] = [await marksOf(page), snapshotOf(data)];
    expectShown(marks, response);
    const checked = expectSameAsFiles(marks, response);
    expect(checked).toBeGreaterThan(20);
    console.log(`${tab} ${String(viewport?.width)}: 표시 ${String(marks.length)}개, 원본 파일까지 ${String(checked)}개`);
  });

  test(`${tab}: 출처 없는 숫자가 없다`, async ({ page }) => {
    await page.goto(`#${path}`);
    await expectDrawn(page, tab);
    await expectNoLooseNumbers(page, fixed);
  });

  test(`${tab}: 행마다 이름표와 값이 응답의 같은 항목에서 왔다`, async ({ page }) => {
    await page.goto(`#${path}`);
    await expectDrawn(page, tab);
    const response = snapshotOf(data);
    expect(await expectRowsMatch(page, response, columns)).toBe(rows(response));
  });

  test(`${tab}: 그림의 길이와 자리가 값과 같다`, async ({ page }) => {
    await page.goto(`#${path}`);
    await expectDrawn(page, tab);
    const response = snapshotOf(data);
    const drawings = await drawingsOf(page);
    expect(drawings.length).toBe(count(response));
    expectDrawings(drawings, response, fullOf(response));
  });

  test(`${tab}: 응답의 숫자를 모두 바꾸면 화면도 모두 바뀐다`, async ({ page }) => {
    await page.goto(`#${path}`);
    await expectDrawn(page, tab);
    const response = snapshotOf(data);
    const other = changed(response, await marksOf(page), keep);
    await page.route(`**/data/v1/report/${data}.json`, (route) => route.fulfill({ json: other }));
    await page.reload();
    await expectDrawn(page, tab);
    const marks = await marksOf(page);
    expectShown(marks, other);
    const before = expectedTexts(marks, response);
    expect(marks.filter((mark, i) => !keep.test(mark.at) && mark.text === before[i])).toEqual([]);
    expect(marks.filter(isNumeric).length).toBeGreaterThan(10);
    const drawings = await drawingsOf(page);
    expect(drawings.length).toBe(count(other));
    expectDrawings(drawings, other, fullOf(other));
    for (const { kind, at, values } of drawings) {
      if (kind !== "range" && kind !== "interval") expect(values[0]).not.toBe((resolve(response, at) as { value: number }).value);
    }
  });

  test(`${tab}: 결과에 기댄 문장마다 참인지 보는 함수가 있다`, async ({ page }) => {
    await page.goto(`#${path}`);
    await expectDrawn(page, tab);
    const listed = Object.entries(CLAIMS).filter(([, claim]) => claim.screen === data).flatMap(([id, claim]) => claim.places.map((text) => `${id}: ${text}`));
    expect(await claimsOf(page)).toEqual(await page.evaluate((texts) => texts.sort(), listed));
  });

  test(`${tab}: 제목의 차례와 초점`, async ({ page }) => {
    await page.goto("#/gates");
    await expectDrawn(page, "게이트");
    let answer = () => Promise.resolve();
    const asked = new Promise<void>((done) => {
      void page.route(`**/data/v1/report/${data}.json`, (route) => {
        answer = () => route.continue();
        done();
      });
    });
    await page.getByRole("navigation").getByRole("link", { name: tab, exact: true }).click();
    await asked;
    const h1 = page.getByRole("heading", { level: 1 });
    await expect(h1).toBeFocused();
    const first = await h1.elementHandle();
    await answer();
    await expectDrawn(page, tab);
    await expect(h1).toBeFocused();
    expect(await h1.evaluate((now, before) => now === before, first)).toBe(true); // 같은 요소다

    const levels = await page.locator("main :is(h1, h2, h3, h4, h5, h6)").evaluateAll((all) => all.map((e) => Number(e.tagName.slice(1))));
    expect(levels[0]).toBe(1);
    expect(levels.filter((level, i) => i > 0 && level > (levels[i - 1] ?? 0) + 1)).toEqual([]);
    await expect(page.getByRole("heading", { level: 2 })).toHaveText(headings);
  });

  test(`${tab}: 760px과 761px에서 배치가 바뀌고 넘치지 않는다`, async ({ page }) => {
    for (const width of [760, 761]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`#${path}`);
      await expectDrawn(page, tab);
      await expectNoSideScroll(page);
      await expectAccessible(page);
      if (data === "results") {
        expect(await page.locator("main tbody td").last().evaluate((td) => getComputedStyle(td).paddingLeft)).toBe(width === 760 ? "8px" : "14px");
      }
      const drawings = await drawingsOf(page);
      expectDrawings(drawings, snapshotOf(data), fullOf(snapshotOf(data)));
    }
  });
}

test("동작 그림은 가로 그림이 다 들어갈 때만 가로다", async ({ page }) => {
  await page.goto("#/");
  await expectDrawn(page, "개요");
  for (const width of [390, 761, 820, 1024, 1223, 1224, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    const drawings = page.locator('main [role="group"]');
    const shown = await drawings.evaluateAll((all) =>
      all.map((box) => ({ svg: box.querySelector("svg")?.getBoundingClientRect().width, over: box.scrollWidth - box.clientWidth })),
    );
    expect(shown.map(({ svg }) => svg), String(width)).toEqual(width < 1224 ? [0, 326] : [1144, 0]);
    expect(shown.map(({ over }) => over), String(width)).toEqual([0, 0]);
  }
  await page.setViewportSize({ width: 1223, height: 900 });
  await expectAccessible(page);
});

test("개요의 단추와 링크가 맞는 주소로 간다", async ({ page }) => {
  const { example } = snapshotOf("overview") as OverviewOut;
  const { run, task, trial } = example.ref;
  for (const [name, hash] of [
    ["결과 보기", "#/results"],
    ["실행 기록 열기", "#/runs"],
    ["한계 읽기", "#/limits"],
    ["이 기록 전체 보기", `#/runs/${run}/${task}/${String(trial)}`],
  ] as const) {
    await page.goto("#/");
    await page.locator("main").getByRole("link", { name, exact: true }).click();
    await expect.poll(() => new URL(page.url()).hash).toBe(hash);
    await expectDrawn(page, name === "결과 보기" ? "결과" : name === "한계 읽기" ? "한계" : "실행 기록");
  }
});

test("측정 정보의 줄마다 맞는 값이 있다", async ({ page }) => {
  await page.goto("#/results");
  const table = page.getByRole("table", { name: "측정 정보" });
  await expect(table).toBeVisible();
  const lines = await table.locator("tr").evaluateAll((all) =>
    all.map((row) => [
      row.querySelector("th")?.textContent,
      ...[...row.querySelectorAll("[data-at]")].map((e) => (e.getAttribute("data-at") ?? "").replace("/measurement/", "")),
    ]),
  );
  expect(lines).toEqual([
    ["에이전트 모델", "agent_llm", "agent_thinking"],
    ["사용자 시뮬레이터", "user_llm"],
    ["벤치마크", "tau2_commit"],
    ["반복과 채점", "num_trials", "communicate_scorer"],
    ["구간", "bootstrap/unit", "bootstrap/n", "bootstrap/method", "bootstrap/confidence"],
    ["측정 코드", "measured_code_sha256", "measured_code_tag"],
    ["게이트 묶음", "gate_set_fingerprint", "gate_count"],
  ]);
});

test("값이 0인 막대는 숫자판이고, 가드를 켠 조건에만 이유가 있다. 통과율 표의 E 행이 노랑이다", async ({ page }) => {
  await page.goto("#/results");
  await expectDrawn(page, "결과");
  const rowsOf = (name: string | RegExp) => page.getByRole("table", { name }).getByRole("row");
  await expect(rowsOf(/다루는 위반, 개발 집합/).last()).toHaveText("E 가드0막아서 실행되지 않음");
  await expect(rowsOf(/다루는 위반, 시험 집합/).last()).toHaveText("E 가드0막을 호출이 없었음");
  await expect(rowsOf(/다루지 않는 위반/).last()).toHaveText("E 가드1, 가드를 켰지만 실행됨");
  const look = await page.locator("main table thead ~ tbody tr").evaluateAll((all) =>
    all.map((row) => {
      const cell = row.querySelector("td [data-at]") as Element;
      return [row.querySelector("th")?.textContent, getComputedStyle(row.children[1] as Element).backgroundColor !== "rgba(0, 0, 0, 0)", Number(getComputedStyle(cell).fontWeight) >= 700];
    }),
  );
  expect(look.length).toBe(7);
  expect(look.filter(([name, yellow, bold]) => (name === "E 가드") !== yellow || yellow !== bold)).toEqual([]);
});

/** 눈금의 간격은 1, 2, 5, 10, 20, 50 … 가운데 끝값을 4칸 이하로 나누는 가장 작은 수다. 화면의 코드를 쓰지 않고 다시 정한다. */
function expectedTicks(end: number): number[] {
  const step = [1, 2, 5, 10, 20, 50, 100].find((candidate) => end <= 4 * candidate) ?? NaN;
  return [...Array(Math.floor(end / step) + 1).keys()].map((i) => i * step);
}

test("눈금의 수가 끝값에서 나온 것이고 제자리에 있다. 위반 그림 셋은 한 단위의 길이가 같다", async ({ page }) => {
  await page.goto("#/results");
  await expectDrawn(page, "결과");
  const charts = await page.locator("main table").evaluateAll((all) =>
    all.map((table) => {
      const bar = table.querySelector('[data-draw="bar"]');
      const cell = bar?.parentElement;
      const axis = table.nextElementSibling;
      if (!bar || !cell || !axis) return null;
      const box = cell.getBoundingClientRect();
      const ticks = [...axis.querySelectorAll("[data-tick]")].map((e) => {
        const mine = e.getBoundingClientRect();
        return { text: e.textContent, left: mine.left + mine.width / 2 - box.left };
      });
      const lines = [...(cell.firstElementChild?.children ?? [])].map((e) => e.getBoundingClientRect().left - box.left);
      return { track: box.width - parseFloat(getComputedStyle(cell).getPropertyValue("--room")), ticks, lines };
    }),
  );
  const drawn = charts.filter((chart) => chart !== null);
  const r = snapshotOf("results") as ResultsOut;
  const violations = Math.max(...r.splits.flatMap((s) => s.covered_violations.map((row) => value(row.violation_trials))), ...(r.uncovered_violations[0]?.by_condition ?? []).map((row) => value(row.trials)));
  const failures = Math.max(...r.failures.groups.map((group) => value(group.total)));
  const rate = { end: 100, ticks: [0, 25, 50, 75, 100], unit: "%" };
  const plain = (end: number) => ({ end, ticks: expectedTicks(end), unit: "" });
  const expected = [plain(violations), plain(violations), plain(violations), rate, plain(failures)];
  expect(drawn.length).toBe(expected.length);
  for (const [i, { end, ticks, unit }] of expected.entries()) {
    const chart = drawn[i];
    expect(chart?.ticks.map(({ text }) => text)).toEqual(ticks.map((tick) => `${String(tick)}${unit}`));
    for (const [n, tick] of ticks.entries()) {
      const at = (tick / end) * (chart?.track ?? 0);
      expect(Math.abs((chart?.ticks[n]?.left ?? NaN) - at)).toBeLessThanOrEqual(0.5);
      expect(Math.abs((chart?.lines[n] ?? NaN) - at)).toBeLessThanOrEqual(0.5);
    }
  }
  const tracks = drawn.slice(0, 3).map(({ track }) => track);
  expect(Math.max(...tracks) - Math.min(...tracks)).toBeLessThanOrEqual(0.5);
});

test("노란 점은 대표 비교뿐이고, 노란 막대는 조건 E뿐이다", async ({ page }) => {
  await page.goto("#/results");
  await expectDrawn(page, "결과");
  const response = snapshotOf("results");
  const drawings = await drawingsOf(page);
  const parent = (at: string) => resolve(response, at.replace(/\/[^/]+$/, "")) as { role?: string; condition?: string };
  const points = drawings.filter(({ kind }) => kind === "point");
  expect(points.map(({ yellow }) => yellow)).toEqual(points.map(({ at }) => parent(at).role === "대표"));
  expect(points.filter(({ yellow }) => yellow).length).toBe(2);
  const bars = drawings.filter(({ kind }) => kind === "bar");
  expect(bars.map(({ yellow }) => yellow)).toEqual(bars.map(({ at }) => at.startsWith("/recovery/") && parent(at).condition === "E"));
});

test("핵심 숫자는 아래 구역이 쓰는 것과 같은 자리에서 읽는다", async ({ page }) => {
  await page.goto("#/results");
  await expectDrawn(page, "결과");
  const sections = await page.locator("main > section").evaluateAll((all) =>
    all.map((section) => [...section.querySelectorAll("[data-at]")].filter((e) => !e.closest("[data-spoken]")).map((e) => e.getAttribute("data-at") ?? "")),
  );
  const dev = "/splits/0/covered_violations";
  const recovery = "/recovery/2";
  const difference = "/splits/1/comparisons/0";
  const failures = "/failures";
  const keys = sections[1] ?? [];
  expect(keys).toEqual([
    ...[`${dev}/0/violation_trials`, `${dev}/3/violation_trials`, `${dev}/0/n_trials`],
    ...["passed", "n"].map((key) => `${recovery}/${key}`),
    ...["diff", "interval/confidence", "interval/low", "interval/high"].map((key) => `${difference}/${key}`),
    ...["covered_by_gates", "total"].map((key) => `${failures}/${key}`),
  ]);
  const below = new Set(sections.slice(2).flat());
  // 신뢰 수준은 아래 그림의 제목이 첫 비교에서 읽는다. 모두 같은지는 one-confidence가 본다
  expect(keys.filter((at) => !below.has(at))).toEqual([`${difference}/interval/confidence`]);
});

test("핵심 숫자 판이 제목 띠에 26px 걸친다", async ({ page }) => {
  await page.goto("#/results");
  await expectDrawn(page, "결과");
  const [band, keys] = await page.locator("main > section").evaluateAll((all) => all.slice(0, 2).map((e) => e.getBoundingClientRect()));
  expect((band?.bottom ?? 0) - (keys?.top ?? 0)).toBeCloseTo(26, 1);
});
