/** 빌드 결과(dist/)를 본다. npm run build 뒤에 돌린다. */
import { readdirSync, readFileSync } from "node:fs";
import { homedir, userInfo } from "node:os";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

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

it("밖의 주소는 요청하지 않는 것으로 아는 것뿐이다", () => {
  const found = code.flatMap((name) => [...text(name).matchAll(/https?:\/\/[^\s"'`<>)\\]*/g)].map(([url]) => url));
  expect(found.filter((url) => !URLS.some((known) => url.startsWith(known)))).toEqual([]);
});

it("글꼴의 라이선스와 스냅숏이 들어 있다", () => {
  for (const font of ["noto-sans-kr", "black-han-sans", "ibm-plex-mono"]) expect(text(`licenses/${font}.txt`)).toContain("SIL Open Font License");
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
