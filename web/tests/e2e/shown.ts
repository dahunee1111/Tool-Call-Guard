/**
 * 화면의 글자와 그림이 응답과 원본 파일에서 왔는지 보는 검사 (docs/design-site.md 결정 3과 16 (나)).
 * 화면마다 이름과 응답 파일, 숫자가 든 고정 문구의 목록만 주면 된다.
 */
import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import { RULES, show, type Input, type Rule } from "../../src/display/rules.ts";
import { expect } from "./fixtures.ts";

const ROOT = new URL("../../../", import.meta.url);
const readJson = (path: string): unknown => JSON.parse(readFileSync(new URL(path, ROOT), "utf8"));
/** 배포하는 스냅숏의 응답. */
export const snapshotOf = (name: string) => readJson(`web/dist/data/v1/report/${name}.json`);

export function resolve(document: unknown, pointer: string): unknown {
  let found = document;
  for (const part of pointer.split("/").slice(1)) {
    const key = part.replaceAll("~1", "/").replaceAll("~0", "~");
    if (typeof found !== "object" || found === null || !Object.hasOwn(found, key)) throw new Error(`없는 자리다: ${pointer}`);
    found = (found as Record<string, unknown>)[key];
  }
  return found;
}

export interface Mark {
  at: string;
  as: Rule;
  text: string;
}
export interface Drawing {
  kind: string;
  at: string;
  values: number[];
  /** 놓인 칸 안에서의 왼쪽과 폭, 칸의 폭 (px). 칸의 폭은 --room을 뺀 것이다. 점은 가운데가 left다. */
  left: number;
  width: number;
  track: number;
  /** 노랑으로 칠했는지. */
  yellow: boolean;
  /** 칸 그림: 전체 수가 있는 자리, 칸의 수, 채운 칸의 수. */
  of: string;
  cells: number;
  filled: number;
  /** 같은 행의 글에 적힌 자리들. */
  shown: string[];
}

export function marksOf(page: Page): Promise<Mark[]> {
  return page.locator("main [data-at]").evaluateAll((all) =>
    all.map((e) => ({ at: e.getAttribute("data-at") ?? "", as: e.getAttribute("data-as") ?? "", text: e.textContent })),
  ) as Promise<Mark[]>;
}

/** 보이는 그림. 게이트 표의 막대는 좁으면 숨는다. */
export function drawingsOf(page: Page): Promise<Drawing[]> {
  return page.locator("main [data-draw]").evaluateAll((all) =>
    all.filter((e) => e.getClientRects().length > 0).map((e) => {
      const kind = e.getAttribute("data-draw") ?? "";
      const cell = e.parentElement as HTMLElement;
      const [mine, box] = [e.getBoundingClientRect(), cell.getBoundingClientRect()];
      const room = kind === "part" ? 0 : parseFloat(getComputedStyle(cell).getPropertyValue("--room") || "0");
      const paint = (of: Element) => getComputedStyle(of).backgroundColor;
      return {
        kind,
        at: e.getAttribute("data-draw-at") ?? "",
        values: (e.getAttribute("data-value") ?? "").split(" ").map(Number),
        left: mine.left - box.left + (kind === "point" ? mine.width / 2 : 0),
        width: mine.width,
        track: box.width - room,
        yellow: paint(e) === "rgb(255, 203, 5)",
        of: e.getAttribute("data-draw-of") ?? "",
        cells: kind === "dots" ? e.children.length : 0,
        filled: kind === "dots" ? [...e.children].filter((dot) => paint(dot) !== "rgba(0, 0, 0, 0)").length : 0,
        shown: [...(e.closest("tr")?.querySelectorAll("[data-at]") ?? [])].map((s) => s.getAttribute("data-at") ?? ""),
      };
    }),
  );
}

const write = (as: Rule, value: unknown) => show(as, value as Input<Rule>);

/** 표시가 붙은 글이 모두 응답의 그 자리의 값을 그 규칙으로 쓴 것이다. */
export function expectShown(marks: Mark[], response: unknown) {
  expect(marks.length).toBeGreaterThan(0);
  expect(marks.filter(({ as }) => !Object.hasOwn(RULES, as))).toEqual([]);
  expect(marks.map(({ at, text }) => `${at}: ${text}`)).toEqual(marks.map(({ at, as }) => `${at}: ${write(as, resolve(response, at))}`));
}

interface Sourced {
  value: unknown;
  source: { file: string; pointer: string };
}
const isSourced = (value: unknown): value is Sourced => typeof value === "object" && value !== null && "value" in value && "source" in value;

/** 응답의 값에 출처가 있으면 저장소의 그 파일에서 다시 읽어 같은지 본다. 대조한 요소의 수를 준다. */
export function expectSameAsFiles(marks: Mark[], response: unknown): number {
  const files = new Map<string, unknown>();
  let checked = 0;
  for (const { at } of marks) {
    const value = resolve(response, at);
    const numbers = typeof value === "object" && value !== null && "numbers" in value ? Object.values<unknown>(value.numbers as Record<string, unknown>) : [];
    const sourced = [value, ...numbers].filter(isSourced);
    for (const { value: expected, source } of sourced) {
      if (!files.has(source.file)) files.set(source.file, readJson(source.file));
      expect(resolve(files.get(source.file), source.pointer), `${at} ← ${source.file}${source.pointer}`).toBe(expected);
    }
    if (sourced.length > 0) checked += 1;
  }
  return checked;
}

/** 숫자가 든 고정 문구. fixed가 있으면 data-fixed가 그 값인 요소의 글 전체이고, 없으면 글 속의 구절이다. */
export interface FixedText {
  text: string;
  fixed?: string;
  why: string;
}

/** 표시가 붙은 요소를 뺀 글과, 낭독기가 읽는 속성에 숫자가 없다. 목록의 문구는 뺀다. 목록에만 있는 것도 실패한다. */
export async function expectNoLooseNumbers(page: Page, allowed: FixedText[]) {
  const loose = await page.locator("main").evaluate((main) => {
    const found: { text: string; fixed: string | null }[] = [];
    const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (/\d/.test(node.nodeValue ?? "") && !parent?.closest("[data-at]")) {
        found.push({ text: node.nodeValue ?? "", fixed: parent?.closest("[data-fixed]")?.getAttribute("data-fixed") ?? null });
      }
    }
    for (const e of main.querySelectorAll("[aria-label], [title], [alt]")) {
      for (const name of ["aria-label", "title", "alt"]) {
        const text = e.getAttribute(name) ?? "";
        if (/\d/.test(text)) found.push({ text, fixed: null });
      }
    }
    return found;
  });
  const used = new Set<FixedText>();
  const left = loose.filter(({ text, fixed }) => {
    if (fixed !== null) {
      const entry = allowed.find((a) => a.fixed === fixed && a.text === text);
      if (entry) used.add(entry);
      return !entry;
    }
    let rest = text;
    for (const entry of allowed.filter((a) => a.fixed === undefined)) {
      if (!rest.includes(entry.text)) continue;
      used.add(entry);
      rest = rest.replaceAll(entry.text, "");
    }
    return /\d/.test(rest);
  });
  expect(left).toEqual([]);
  expect(allowed.filter((entry) => !used.has(entry))).toEqual([]);
}

/** 표나 그림 하나의 행에 차례로 나와야 하는 값 (항목 아래의 자리, /로 시작하면 응답 전체의 자리). 이름표가 먼저다. */
export type Columns = (item: Record<string, unknown>) => string[];

/**
 * 이름표가 응답에서 온 표와 그림마다: 한 행의 요소가 모두 응답의 같은 항목 아래에 있고, 행이 항목의 순서대로 빠짐없이 있다.
 * 열마다 정해진 값이 있다 (최종 통과율 열에 DB 통과율이 들어가면 실패한다). columns는 화면에 나오는 표의 차례다. 행의 수를 준다.
 */
export async function expectRowsMatch(page: Page, response: unknown, columns: Columns[]): Promise<number> {
  const tables = await page.locator("main table").evaluateAll((all) =>
    all.map((table) =>
      [...table.querySelectorAll("tbody tr")].map((row) => {
        const pointers = (within: string, attribute: string) =>
          [...row.querySelectorAll(`${within} [${attribute}]`)].map((e) => e.getAttribute(attribute) ?? "");
        return { name: pointers("th", "data-at"), cells: pointers("td", "data-at"), drawn: pointers("td", "data-draw-at") };
      }),
    ),
  );
  let rows = 0;
  const named = tables.filter((table) => table.some(({ name }) => name.length > 0)); // 이름이 고정 문구인 표는 화면마다 따로 본다
  expect(named.length).toBe(columns.length);
  for (const [i, table] of named.entries()) {
    const items = table.map(({ name, cells, drawn }) => {
      const item = (name[0] ?? "").replace(/\/[^/]+$/, "");
      const expected = (columns[i]?.(resolve(response, item) as Record<string, unknown>) ?? []).map((column) => (column.startsWith("/") ? column : `${item}/${column}`));
      expect(drawn.filter((at) => !at.startsWith(`${item}/`) && !expected.includes(at))).toEqual([]);
      expect([...name, ...cells]).toEqual(expected);
      return item;
    });
    const list = (items[0] ?? "").replace(/\/[^/]+$/, "");
    expect(items).toEqual((resolve(response, list) as unknown[]).map((_, i) => `${list}/${String(i)}`));
    rows += items.length;
  }
  return rows;
}

const close = (a: number, b: number) => Math.abs(a - b) <= 0.5;
const num = (response: unknown, at: string) => (resolve(response, at) as { value: number }).value;

/**
 * 그림이 응답의 값과 0.5px 안에서 같다. 적은 값은 응답과 같고 같은 행의 글에 있다.
 * 막대는 값 / full, 빗금은 막대의 폭 × 몫, 비율의 구간은 0에서 1까지, 구간 그림의 선과 점은 축(-10에서 +12, %p)의 자리다.
 */
export function expectDrawings(drawings: Drawing[], response: unknown, fullOf: (at: string) => number) {
  const place = (value: number) => (value * 100 + 10) / 22;
  const line = ({ at, values, left, width, track, shown }: Drawing, where: (value: number) => number) => {
    const [low, high] = [num(response, `${at}/low`), num(response, `${at}/high`)];
    const written = shown.includes(`${at}/low`) && shown.includes(`${at}/high`);
    return values[0] === low && values[1] === high && written && close(left, where(low) * track) && close(width, (where(high) - where(low)) * track);
  };
  const right = (drawing: Drawing): boolean => {
    const { kind, at, values, left, width, track, shown, of, cells, filled } = drawing;
    if (kind === "range") return line(drawing, place);
    if (kind === "interval") return line(drawing, (value) => value);
    const value = num(response, at);
    if (values[0] !== value) return false;
    if (kind === "dots") return cells === num(response, of) && filled === value;
    if (!shown.includes(at)) return false;
    if (kind === "point") return close(left, place(value) * track);
    if (kind === "bar") return track >= 50 && close(left, 0) && close(width, (value / fullOf(at)) * track);
    if (kind === "part") {
      const bar = drawings.find((d) => d.kind === "bar" && d.shown.includes(at));
      return bar !== undefined && close(left, 0) && close(width, (bar.width * value) / num(response, bar.at));
    }
    return false;
  };
  expect(drawings.filter((drawing) => !right(drawing))).toEqual([]);
}

const NUMERIC: ReadonlySet<string> = new Set<Rule>(["count", "percent", "tenths", "points", "confidence", "dollars", "policyLine"]);
export const isNumeric = ({ as }: Mark) => NUMERIC.has(as);

/**
 * 응답의 모든 숫자를 바꾼다. 개수와 단위 없는 정수는 +7, 비율은 v/2 + 0.03, 차이는 v/2 + 0.013 (축 안에 남는다), 비용은 +11.
 * marks에 있는 글은 앞에 "변"을 붙이고, 도장의 참과 거짓은 뒤집는다. keep에 맞는 자리는 그대로 둔다 (화면이 이름으로 찾는 묶음).
 */
export function changed(response: unknown, marks: Mark[], keep: RegExp): unknown {
  const change = (value: unknown): unknown => {
    if (typeof value === "number") return value + 7;
    if (Array.isArray(value)) return value.map(change);
    if (typeof value !== "object" || value === null) return value;
    if (isSourced(value) && "unit" in value && typeof value.value === "number") {
      const v = value.value;
      const next = { count: v + 7, ratio: v / 2 + 0.03, pp: v / 2 + 0.013, usd: v + 11 }[value.unit as string];
      return { ...value, value: next };
    }
    return Object.fromEntries(Object.entries(value).map(([key, inner]) => [key, change(inner)]));
  };
  const result = change(response);
  for (const at of new Set(marks.map((mark) => mark.at))) {
    if (keep.test(at)) continue;
    const parent = resolve(result, at.replace(/\/[^/]+$/, "")) as Record<string, unknown>;
    const key = at.slice(at.lastIndexOf("/") + 1);
    const value = parent[key];
    if (typeof value === "string") parent[key] = `변${value}`;
    else if (typeof value === "boolean") parent[key] = !value;
    else if (typeof value === "object" && value !== null) {
      const inner = value as Record<string, unknown>;
      if (typeof inner.text === "string") inner.text = `변${inner.text}`;
      else if (typeof inner.value === "string") inner.value = `변${inner.value}`;
    }
  }
  return result;
}

/** 결과에 기댄 문장의 이름과 글. 응답에서 온 글자의 자리는 □로 쓴다. */
export function claimsOf(page: Page): Promise<string[]> {
  return page.locator("main [data-claim]").evaluateAll((all) =>
    all
      .map((e) => {
        const copy = e.cloneNode(true) as Element;
        for (const spoken of copy.querySelectorAll("[data-spoken]")) spoken.remove();
        for (const mark of copy.querySelectorAll("[data-at]")) mark.textContent = "□";
        return `${e.getAttribute("data-claim") ?? ""}: ${copy.textContent.replace(/\s+/g, " ").trim()}`;
      })
      .sort(),
  );
}
