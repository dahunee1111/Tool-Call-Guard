/** 빌드 결과(dist/)를 본다. npm run build 뒤에 돌린다. */
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { homedir, userInfo } from "node:os";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";
import { ICONS } from "../../src/parts/icons.ts";
import { LICENSES, LIVE_LICENSES } from "../support/licenses.ts";

const DIST = fileURLToPath(new URL("../../dist/", import.meta.url));
const files = new Map(
  readdirSync(DIST, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => `${entry.parentPath}/${entry.name}`)
    .map((path) => [path.slice(DIST.length).replaceAll("\\", "/").replace(/^\//, ""), readFileSync(path)] as const),
);
const names = [...files.keys()];
const text = (name: string) => files.get(name)?.toString("utf8") ?? "";
const code = names.filter((name) => /^(?:index\.html|assets\/.*\.(?:js|css|svg))$/.test(name));

/** 코드에 남아 있어도 요청하지 않는 주소. 라이브러리의 오류 안내, 이름공간, 자리만 채우는 주소다. */
const URLS = [
  "https://github.com/dahunee1111/Tool-Call-Guard",
  "https://react.dev/",
  "https://reactrouter.com/",
  "http://www.w3.org/",
  "http://localhost",
];

it("소스맵이 없고, 글꼴과 그림을 data: 주소로 끼워 넣지 않았다", () => {
  expect(names.filter((name) => name.endsWith(".map"))).toEqual([]);
  expect(code.filter((name) => text(name).includes("sourceMappingURL"))).toEqual([]);
  expect(names.filter((name) => name.endsWith(".css")).filter((name) => /url\(["']?data:/.test(text(name)))).toEqual([]);
  expect(names.filter((name) => name.endsWith(".woff2")).length).toBeGreaterThan(400);
  expect(names.filter((name) => /\.(?:woff|ttf|otf)$/.test(name))).toEqual([]);
});

it("자산의 주소가 상대 주소이고, CSP가 있다", () => {
  const html = text("index.html");
  const urls = [...html.matchAll(/(?:src|href)="([^"]*)"/g)].map((m) => m[1]);
  expect(urls.length).toBe(3);
  expect(urls.filter((url) => !url?.startsWith("./assets/"))).toEqual([]);
  expect(html.indexOf("Content-Security-Policy")).toBeGreaterThan(0);
  expect(html.indexOf("Content-Security-Policy")).toBeLessThan(html.indexOf("<script"));
});

it("시연 영상과 대표 그림이 저장소의 것과 같은 바이트이고, index.html은 영상을 가리키지 않는다", () => {
  const repo = (name: string) => readFileSync(new URL(`../../../docs/demo/${name}`, import.meta.url));
  const [video, poster] = ["tool-call-guard-demo.mp4", "tool-call-guard-demo.png"] as const;
  expect(names.filter((name) => name.startsWith("demo/")).sort()).toEqual([`demo/${video}`, `demo/${poster}`]);
  for (const name of [video, poster]) expect(files.get(`demo/${name}`)?.equals(repo(name)), name).toBe(true);
  const record = JSON.parse(repo("tool-call-guard-demo.json").toString("utf8")) as { sha256: string };
  expect(createHash("sha256").update(files.get(`demo/${video}`) ?? "").digest("hex")).toBe(record.sha256);
  const html = text("index.html");
  const policy = /http-equiv="Content-Security-Policy" content="([^"]*)"/.exec(html)?.[1]?.replaceAll("&#39;", "'").split("; ");
  expect(policy).toContain("media-src 'self'");
  expect(html).not.toContain("demo/");
});

it("밖의 주소는 요청하지 않는 것으로 아는 것뿐이다", () => {
  const found = code.flatMap((name) => [...text(name).matchAll(/https?:\/\/[^\s"'`<>)\\]*/g)].map(([url]) => url));
  expect(found.filter((url) => !URLS.some((known) => url.startsWith(known)))).toEqual([]);
});

it("묶음에 든 것과 τ²-bench의 라이선스만 있고, 출처 파일에는 live 빌드의 것까지 적혀 있다", () => {
  const top = (name: string) => readFileSync(new URL(`../../../${name}`, import.meta.url));
  const licenses = names.filter((name) => name.startsWith("licenses/")).sort();
  expect(licenses).toEqual(LICENSES);
  for (const name of ["react", "react-dom", "scheduler"]) {
    expect(text(`licenses/${name}.txt`)).toContain("MIT License");
    expect(text(`licenses/${name}.txt`)).toContain("Meta Platforms");
  }
  expect(text("licenses/react-router.txt")).toContain("MIT License");
  expect(text("licenses/react-router.txt")).toContain("Shopify");
  expect(text("licenses/rolldown.txt")).toContain("MIT License");
  expect(text("licenses/rolldown.txt")).toContain("VoidZero");
  expect(files.get("licenses/tau2-bench.txt")?.equals(top("licenses/tau2-bench.txt"))).toBe(true);
  const noted = [...top("THIRD_PARTY_NOTICES.md").toString("utf8").matchAll(/`(licenses\/[\w-]+\.txt)`/g)].map(([, name]) => name);
  expect([...new Set(noted)].sort()).toEqual(LIVE_LICENSES);
});

it("글꼴과 그림 기호의 라이선스와 스냅숏이 들어 있다", () => {
  for (const font of ["noto-sans-kr", "black-han-sans", "ibm-plex-mono"]) expect(text(`licenses/${font}.txt`)).toContain("SIL Open Font License");
  const lucide = text("licenses/lucide-react.txt");
  expect(lucide).toContain("ISC License");
  expect(lucide).toContain("The MIT License (MIT)"); // Feather에서 온 기호
  const listed = readFileSync(new URL("../../../results/snapshot.sha256", import.meta.url), "utf8").trimEnd().split("\n");
  expect(names.filter((name) => name.startsWith("data/")).sort()).toEqual(
    ["data/build-info.json", ...listed.map((line) => `data/${line.slice(66)}`)].sort(),
  );
});

it("빌드한 컴퓨터의 경로와 사용자 이름이 없다", () => {
  const slashes = (s: string) => s.replace(/[\\/]+/g, "/").toLowerCase();
  const root = fileURLToPath(new URL("../../../", import.meta.url));
  const user = slashes(userInfo().username);
  const places = [slashes(homedir()), slashes(root).replace(/\/$/, "")];
  const found = names.filter((name) => {
    if (name.endsWith(".woff2")) return false; // 받은 패키지의 파일 그대로다
    const body = slashes(text(name));
    return places.some((place) => body.includes(place)) || body.includes(`/users/${user}`) || body.includes(`/home/${user}`);
  });
  expect(places.every((place) => place.length > 3)).toBe(true);
  expect(found).toEqual([]);
});

it("운영 화면의 코드와 글이 없다", () => {
  const all = code.map(text).join("\n");
  expect(all).toContain("이 화면은 공개 사이트에 없습니다"); // 찾는 방법이 맞다
  for (const part of ["승인자 이름", "운영 키를 넣어", "운영 화면을 불러오지 못했습니다", "만료돼", "/v1/approvals", "/v1/activity", "Bearer"]) expect(all).not.toContain(part);
  expect(names.filter((name) => /Ops/.test(name))).toEqual([]);
});

it("쓰는 그림 기호만 들어 있다", () => {
  // 기호의 자료는 name, size, node의 차례다. 이름을 모두 찾아 표의 기호와 견준다
  const pascal = (name: string) => name.replace(/(?:^|-)(\w)/g, (_, letter: string) => letter.toUpperCase());
  const found = code.filter((name) => name.endsWith(".js")).flatMap((name) => [...text(name).matchAll(/name:[`"']([\w-]+)[`"'],size:24,node:/g)].map(([, icon]) => pascal(icon ?? "")));
  const used = new Set(Object.values(ICONS).map((icon) => icon.displayName));
  expect(used.size).toBeGreaterThan(25);
  expect(found.sort()).toEqual([...used].sort());
  console.log(`그림 기호 ${String(found.length)}개`);
});
