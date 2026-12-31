// 올라간 사이트의 파일을 다시 받아 확인한다: node scripts/check-site.mjs <주소> [<커밋>] [--wait <초>] [--every <초>]
// 커밋을 주면 그 커밋의 것이 보일 때까지 기다린다 (기본 300초, 10초마다). 주지 않으면 지금 올라가 있는 것의 파일만 본다.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import { parseArgs } from "node:util";

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: { wait: { type: "string", default: "300" }, every: { type: "string", default: "10" } },
});
const [address, commit] = positionals;
const [wait, every] = [Number(values.wait), Number(values.every)];
const used = "node scripts/check-site.mjs <주소> [<커밋>] [--wait <초>] [--every <초>]";
if (!address || positionals.length > 2 || !(wait >= 0) || !(every > 0)) stop([`쓰는 법: ${used}`]);
// 빈 값이 오면 커밋을 보지 않고 통과하게 된다. 주지 않은 것과 구별한다
if (commit !== undefined && !/^[0-9a-f]{40}$/.test(commit)) stop([`커밋은 40자리여야 한다: "${commit}"`]);
const site = new URL(address.endsWith("/") ? address : `${address}/`);

const sha256 = (body) => createHash("sha256").update(body).digest("hex");

function stop(problems) {
  console.error(problems.join("\n"));
  process.exit(1);
}

/** 옛 캐시를 피하려고 질의를 붙인다. 되풀이할 때마다 질의가 달라야 앞에서 받은 옛 답이 다시 오지 않는다. */
async function get(url, query) {
  const target = new URL(url);
  target.search = query;
  for (let tries = 1; ; tries += 1) {
    try {
      const response = await fetch(target, { signal: AbortSignal.timeout(30_000) });
      const body = Buffer.from(await response.arrayBuffer());
      if (response.status < 500 || tries === 3) return { status: response.status, body };
    } catch (error) {
      if (tries === 3) return { status: `받지 못함 (${error.cause?.code ?? error.name})`, body: Buffer.alloc(0) };
    }
    await sleep(1000);
  }
}

async function liveCommit(query) {
  const { status, body } = await get(new URL("data/build-info.json", site), query);
  if (status !== 200) return `없음 (data/build-info.json: ${status})`;
  try {
    return String(JSON.parse(body.toString("utf8")).commit);
  } catch {
    return "없음 (data/build-info.json이 JSON이 아니다)";
  }
}

const tag = commit ?? `now-${Date.now()}`;
const end = Date.now() + wait * 1000;
let live = await liveCommit(`${tag}-1`);
for (let n = 2; commit !== undefined && live !== commit; n += 1) {
  if (Date.now() + every * 1000 > end) stop([`커밋이 다르다. 기다린 시간 ${wait}초`, `  올린 것: ${commit}`, `  받은 것: ${live}`]);
  await sleep(every * 1000);
  live = await liveCommit(`${tag}-${n}`);
}
console.log(`올라가 있는 커밋: ${live}`);

const problems = [];
const index = await get(site, tag);
if (index.status !== 200) problems.push(`index.html: ${index.status}`);
const tags = [...index.body.toString("utf8").matchAll(/<(script|link)\b[^>]*?\b(?:src|href)="([^"]+)"/g)];
const assets = tags.map(([, , path]) => path);
if (!tags.some(([, name]) => name === "script")) problems.push("index.html에 스크립트가 없다");
if (!assets.some((path) => path.endsWith(".css"))) problems.push("index.html에 스타일이 없다");
for (const path of assets) {
  const { status } = await get(new URL(path, site), tag);
  if (status !== 200) problems.push(`${path}: ${status}`);
}

const lines = readFileSync(new URL("../../results/snapshot.sha256", import.meta.url), "utf8").trimEnd().split("\n");
const list = lines.map((line) => /^([0-9a-f]{64}) {2}(\S+)$/.exec(line) ?? stop([`results/snapshot.sha256의 줄을 읽지 못했다: ${line}`]));
const wrong = [];
const queue = [...list];
await Promise.all(
  Array.from({ length: 8 }, async () => {
    for (let next = queue.shift(); next; next = queue.shift()) {
      const [, sha, path] = next;
      const { status, body } = await get(new URL(`data/${path}`, site), tag);
      if (status !== 200) wrong.push(`${path}: ${status}`);
      else if (sha256(body) !== sha) wrong.push(`${path}: 내용이 다르다`);
    }
  }),
);
if (wrong.length > 0) {
  problems.push(`데이터 ${list.length}개 가운데 ${wrong.length}개가 목록과 다르다`, ...wrong.sort().slice(0, 5).map((line) => `  ${line}`));
  if (wrong.length > 5) problems.push(`  그 밖에 ${wrong.length - 5}개`);
}

// 시연 영상은 찍은 기록과, 대표 그림은 저장소의 파일과 견준다
const demo = (name) => readFileSync(new URL(`../../docs/demo/${name}`, import.meta.url));
const recorded = JSON.parse(demo("tool-call-guard-demo.json").toString("utf8"));
const poster = demo("tool-call-guard-demo.png");
for (const [name, sha, bytes] of [
  [recorded.video, recorded.sha256, recorded.bytes],
  ["tool-call-guard-demo.png", sha256(poster), poster.length],
]) {
  const { status, body } = await get(new URL(`demo/${name}`, site), tag);
  if (status !== 200) problems.push(`demo/${name}: ${status}`);
  else if (body.length !== bytes || sha256(body) !== sha) problems.push(`demo/${name}: 내용이 다르다`);
}
if (problems.length > 0) stop(problems);
console.log(`index.html과 자산 ${assets.length}개가 열리고, 데이터 ${list.length}개가 커밋된 목록과 같다. 시연 영상과 대표 그림도 같다`);
