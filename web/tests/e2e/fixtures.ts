import AxeBuilder from "@axe-core/playwright";
import { plainEndings } from "../support/tone.ts";
import { test as base, expect, type Page } from "@playwright/test";

export { expect };

interface Watch {
  /** 요청한 주소 전부. */
  urls: string[];
  /** 콘솔 오류, 잡히지 않은 예외, CSP 위반. */
  problems: string[];
  /** 요청해도 되는 출처. 처음에는 사이트의 출처뿐이다. */
  origins: Set<string>;
  /** 데이터 요청을 일부러 막는 테스트에서만 켠다. 브라우저가 실패한 요청을 콘솔 오류로 적는다. */
  failedRequestsExpected: boolean;
}

/** 모든 테스트에서 요청의 출처와 콘솔을 지켜보고, 끝날 때 확인한다. */
export const test = base.extend<{ watch: Watch }>({
  watch: [
    async ({ page, baseURL }, use) => {
      const watch: Watch = { urls: [], problems: [], origins: new Set([new URL(baseURL ?? "").origin]), failedRequestsExpected: false };
      page.on("request", (request) => watch.urls.push(request.url()));
      page.on("console", (message) => {
        if (message.type() !== "error") return;
        if (watch.failedRequestsExpected && message.text().startsWith("Failed to load resource")) return;
        watch.problems.push(message.text());
      });
      page.on("pageerror", (error) => watch.problems.push(String(error)));
      await page.addInitScript(() => {
        document.addEventListener("securitypolicyviolation", (event) => {
          console.error(`CSP 위반: ${event.violatedDirective} ${event.blockedURI}`);
        });
      });
      await use(watch);
      expect(watch.problems).toEqual([]);
      expect(watch.urls.length).toBeGreaterThan(0);
      expect(watch.urls.filter((url) => !watch.origins.has(new URL(url).origin))).toEqual([]);
    },
    { auto: true },
  ],
});

/** 화면의 문장은 합니다체다. 보이는 글과 낭독기가 읽는 글에서 "다"로 끝나는 문장은 모두 "니다"로 끝난다. */
export async function expectPolite(page: Page) {
  const texts = await page.locator("body").evaluate((body) => [
    (body as HTMLElement).innerText,
    ...[...body.querySelectorAll("[aria-label], [title], [alt]")].flatMap((e) => ["aria-label", "title", "alt"].map((name) => e.getAttribute(name) ?? "")),
    document.querySelector('meta[name="description"]')?.getAttribute("content") ?? "",
  ]);
  expect(texts.join("\n").length).toBeGreaterThan(50);
  expect(texts.flatMap(plainEndings)).toEqual([]);
}

/** 접근성과 말투. 모든 화면과 상태에서 부른다. */
export async function expectAccessible(page: Page) {
  await expectPolite(page);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" ")}`)).toEqual([]);
}

/** 화면이 가로로 넘치지 않는다. */
export async function expectNoSideScroll(page: Page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBe(0);
}

/** 화면의 내용이 그려진 것을 아는 글. 맨 아래나 그 위 구역의 제목이고, 실행 기록은 결과 줄의 이름, 한계는 맨 아래 단추의 글이다. 운영은 응답이 살아 있어 따로 본다 (ops.spec.ts, ops-demo.spec.ts). */
export const SCREENS = [
  { path: "/", tab: "개요", title: "에이전트의 도구 호출을 실행 전에 검사합니다", data: "overview", drawn: "어떻게 쟀나요" },
  { path: "/results", tab: "결과", title: "결과", data: "results", drawn: "미리 적어 둔 예상" },
  { path: "/runs", tab: "실행 기록", title: "실행 기록", data: "runs", drawn: "결과" },
  { path: "/gates", tab: "게이트", title: "게이트", data: "gates", drawn: "게이트가 보지 않는 것" },
  { path: "/limits", tab: "한계", title: "한계", data: "limits", drawn: "한계 문서 전체 읽기 (저장소)" },
];

/** 화면의 내용이 그려질 때까지 기다린다. */
export async function expectDrawn(page: Page, tab: string) {
  const text = SCREENS.find((screen) => screen.tab === tab)?.drawn;
  if (text === undefined) throw new Error(`모르는 화면이다: ${tab}`);
  await expect(page.locator("main").getByText(text, { exact: true })).toBeVisible();
}
