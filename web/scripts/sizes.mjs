// 빌드 결과의 크기를 표로 쓴다. CI에서는 작업 요약에도 적는다.
import { appendFileSync, existsSync, readFileSync, readdirSync } from "node:fs";
import { gzipSync } from "node:zlib";

const assets = new URL("../dist/assets/", import.meta.url);
const files = readdirSync(assets).map((name) => ({ name, body: readFileSync(new URL(name, assets)) }));
const sum = (list, size) => list.reduce((total, file) => total + size(file.body), 0).toLocaleString("en-US");
const raw = (body) => body.length;
const gzip = (body) => gzipSync(body).length;

const rows = [["", "파일", "바이트", "gzip"], ["---", "---:", "---:", "---:"]];
for (const [name, end] of [["JavaScript", ".js"], ["CSS", ".css"]]) {
  const list = files.filter((f) => f.name.endsWith(end));
  rows.push([name, list.length, sum(list, raw), sum(list, gzip)]);
}
const fonts = files.filter((f) => f.name.endsWith(".woff2"));
for (const [name, start] of [["Noto Sans KR", "noto-sans-kr"], ["Black Han Sans", "black-han-sans"], ["IBM Plex Mono", "ibm-plex-mono"]]) {
  for (const weight of ["400", "500", "600", "700"]) {
    const list = fonts.filter((f) => f.name.startsWith(start) && f.name.includes(`-${weight}-normal`));
    if (list.length > 0) rows.push([`${name} ${weight}`, list.length, sum(list, raw), ""]);
  }
}
rows.push(["글꼴 합계", fonts.length, sum(fonts, raw), ""]);
let text = `### 빌드 크기 (snapshot)\n\n${rows.map((r) => `| ${r.join(" | ")} |`).join("\n")}\n`;
// 브라우저 테스트가 재어 둔 것
const measured = new URL("../test-results/", import.meta.url);
for (const name of existsSync(measured) ? readdirSync(measured).filter((file) => /^fonts-.*\.json$/.test(file)).sort() : []) {
  const { screen, width, files: count, bytes } = JSON.parse(readFileSync(new URL(name, measured), "utf8"));
  text += `\n${screen}을(를) 처음 열 때 받는 글꼴 (폭 ${width}): ${count}개, ${bytes.toLocaleString("en-US")}바이트\n`;
}
console.log(text);
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, text);
