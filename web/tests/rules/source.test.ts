/** 소스 파일을 읽어 지키기로 한 규칙을 본다 (CLAUDE.md의 web/ 규칙). */
import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const WEB = new URL("../../", import.meta.url);
const TOKENS = "src/styles/tokens.css";
const ICON = "src/assets/icon.svg"; // SVG 파일은 CSS 변수를 읽지 못한다. 아래에서 토큰의 두 색뿐인지 본다
const GENERATED = "src/api/schema.ts";
const URLS = new Set([
  "https://github.com/dahunee1111/Tool-Call-Guard",
  "https://github.com/dahunee1111/Tool-Call-Guard#docker-compose로-띄우기",
  "http://www.w3.org/2000/svg",
]);

const names = [
  "index.html",
  ...readdirSync(new URL("src/", WEB), { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile() && !/\.test\.tsx?$/.test(entry.name))
    .map((entry) => `${entry.parentPath}/${entry.name}`.replace(/[\\/]+/g, "/").replace(/^.*\/web\/src\//, "src/")),
];
const read = (name: string) => readFileSync(new URL(name, WEB), "utf8");
const written = names.filter((name) => name !== GENERATED);

/** 규칙마다 걸리는 글과 걸리지 않는 글을 함께 둔다. 무늬가 틀려 아무것도 찾지 못하는 일을 막는다. */
const COLOR =
  /#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix)\(|:[^;{}\n]*\b(?:white|black|red|yellow|gold|orange|gr[ae]y|blue|green|silver)\b(?![-)])/i;
const RULES: Record<string, { pattern: RegExp; bad: string[]; good: string[] }> = {
  "토큰 파일 밖의 색 값": {
    pattern: COLOR,
    bad: ["color: #FFCB05;", "border: 1px solid #fff", "fill='#15171c80'", "background: rgb(0 0 0)", "color: white;", "a{color:red}"],
    good: ["color: var(--white);", 'getElementById("root")', "href={`#${pathname}`}", "white-space: nowrap;", "color: currentColor"],
  },
  dangerouslySetInnerHTML: { pattern: /dangerouslySetInnerHTML|\.innerHTML|\.outerHTML/, bad: ["dangerouslySetInnerHTML={x}"], good: ["children"] },
  "브라우저 저장소": {
    pattern: /localStorage|sessionStorage|indexedDB|document\.cookie|cookieStore|ScrollRestoration\b/i,
    bad: ["window.localStorage", "document.cookie", "indexedDB.open()", "<ScrollRestoration />"],
    good: ["useState"],
  },
  any: { pattern: /[:<,|&(=]\s*any\b(?!\s*[가-힣])|\bas any\b|\bany\[\]/, bad: ["x: any", "as any", "Array<any>"], good: ["company: string", "many"] },
};

describe.each(Object.entries(RULES))("%s", (rule, { pattern, bad, good }) => {
  it("무늬가 맞다", () => {
    expect(bad.filter((text) => !pattern.test(text))).toEqual([]);
    expect(good.filter((text) => pattern.test(text))).toEqual([]);
  });

  it("없다", () => {
    const skipped = rule.includes("색") ? [TOKENS, ICON] : [];
    const found = written
      .filter((name) => !skipped.includes(name))
      .flatMap((name) => read(name).split("\n").filter((line) => pattern.test(line)).map((line) => `${name}: ${line.trim()}`));
    expect(found).toEqual([]);
  });
});

it("읽은 파일에 빠진 것이 없다", () => {
  expect(names).toEqual(expect.arrayContaining(["index.html", TOKENS, ICON, GENERATED, "src/main.tsx", "src/shell/Layout.module.css"]));
});

it("밖의 주소는 허용한 것뿐이다", () => {
  const found = written.flatMap((name) => [...read(name).matchAll(/https?:\/\/[^\s"'`<>)]+/g)].map(([url]) => `${name}: ${url}`));
  expect(found.length).toBeGreaterThan(0);
  expect(found.filter((line) => !URLS.has(line.split(": ")[1] ?? ""))).toEqual([]);
  expect(written.filter((name) => /["'(]\/\/[a-z]/i.test(read(name)))).toEqual([]); // //host로 시작하는 주소
});

it("탭 아이콘은 노랑과 먹색만 쓴다", () => {
  const colors = (text: string) => new Set([...text.matchAll(/#[0-9a-f]{6}\b/gi)].map(([color]) => color.toLowerCase()));
  const token = (name: string) => new RegExp(`--${name}: (#\\w+);`).exec(read(TOKENS))?.[1];
  expect(colors(read(ICON))).toEqual(new Set([token("yellow"), token("ink")]));
});

it("패키지의 버전은 모두 정확한 값이다", () => {
  const { dependencies, devDependencies } = JSON.parse(read("package.json")) as Record<string, Record<string, string>>;
  const versions = Object.values({ ...dependencies, ...devDependencies });
  expect(versions.length).toBeGreaterThan(20);
  expect(versions.filter((v) => !/^\d+\.\d+\.\d+$/.test(v))).toEqual([]);
});

describe("그림 기호", () => {
  const sources = written.filter((name) => /\.tsx?$/.test(name));

  it("lucide-react의 버전이 고정돼 있고, 한 파일에서만 가져온다", () => {
    const { dependencies } = JSON.parse(read("package.json")) as { dependencies: Record<string, string> };
    expect(dependencies["lucide-react"]).toBe("1.96.0");
    expect(sources.filter((name) => read(name).includes("lucide-react"))).toEqual(["src/parts/icons.ts"]);
    expect(sources.filter((name) => /\bICONS\b/.test(read(name)))).toEqual(expect.arrayContaining(["src/parts/icons.ts", "src/parts/Icon.tsx"]));
    expect(sources.filter((name) => /\bICONS\b/.test(read(name))).length).toBe(2); // 그리는 부품은 하나다
  });

  it("표의 이름은 모두 화면이 쓴다", () => {
    const names = [...read("src/parts/icons.ts").matchAll(/^ {2}(\w+): \w+,$/gm)].map(([, name]) => name ?? "");
    expect(names.length).toBeGreaterThan(30);
    const used = sources.filter((name) => name !== "src/parts/icons.ts").map(read).join("\n");
    expect(names.filter((name) => !used.includes(`"${name}"`) && !used.includes(`OPS_ICONS.${name}`))).toEqual([]);
  });
});
