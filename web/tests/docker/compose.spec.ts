/** 이미지를 만들고 docker compose로 띄워 시연까지 끝낸다. 모델을 부르지 않는다. 앞의 테스트가 띄운 것을 뒤의 테스트가 쓴다. */
import { createHash, randomBytes } from "node:crypto";
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { connect } from "node:net";
import { test as plain } from "@playwright/test";
import { expect, expectDrawn, test } from "../e2e/fixtures.ts";
import { makeKeys } from "../support/guardServer.ts";
import { LIVE_LICENSES } from "../support/licenses.ts";
import { cellsOf, DEMO_ROWS, enter } from "../support/ops.ts";
import { compose, docker, IMAGE, inImage, inside, PORT, PROJECT, ROOT, SITE } from "./compose.ts";

plain.describe.configure({ mode: "serial" });

const keys = makeKeys();
/** CI에서만 심는 가짜 .env의 값. 사용자의 컴퓨터에는 진짜 .env가 있어 켜지 않는다. */
const canary = process.env.DOCKER_CANARY === "1" ? `canary-${randomBytes(24).toString("hex")}` : null;
const planted: string[] = [];

const down = () => compose(["down", "--remove-orphans", "--timeout", "5"]);

// plain은 브라우저를 쓰지 않는 테스트다. test는 요청과 콘솔을 지켜본다
plain.beforeAll(async () => {
  plain.setTimeout(20 * 60_000);
  if (canary !== null) {
    for (const path of [`${ROOT}.env`, `${ROOT}web/.env`]) {
      // wx: 이미 있으면 실패한다. 있는 파일을 읽지도 덮어쓰지도 않는다
      writeFileSync(path, `CANARY=${canary}\nTCG_AGENT_KEY=${canary}-agent\nTCG_OPERATOR_KEY=${canary}-operator\n`, { flag: "wx" });
      planted.push(path);
    }
  }
  await down(); // 지난번에 끊긴 것이 남아 있으면 치운다
  const start = Date.now();
  const built = await compose(["--progress", "plain", "build"]);
  expect(built.code, built.err.slice(-4000)).toBe(0);
  const size = await docker(["image", "inspect", IMAGE, "--format", "{{.Size}}"]);
  const versions = [await docker(["version", "--format", "{{.Server.Version}}"]), await docker(["compose", "version", "--short"])];
  console.log(
    `빌드 ${String(Math.round((Date.now() - start) / 1000))}초, 이미지 ${(Number(size.out) / 1e6).toFixed(0)}MB (inspect의 Size), Docker ${versions.map(({ out }) => out.trim()).join(", Compose ")}`,
  );
});

plain.afterAll(async () => {
  for (const path of planted) rmSync(path);
  await down();
});

plain("키를 만드는 줄은 표준 출력에 키 하나만 쓴다", async () => {
  const readme = readFileSync(`${ROOT}README.md`, "utf8");
  const code = "import secrets; print(secrets.token_urlsafe(32))";
  expect(readme).toContain(`docker compose run --rm --no-deps -T server python -c "${code}"`);
  const { code: exit, out } = await compose(["run", "--rm", "--no-deps", "-T", "server", "python", "-c", code]);
  expect(exit).toBe(0);
  expect(/^[\w-]{32,}\r?\n$/.test(out)).toBe(true); // 값을 로그에 쓰지 않는다
});

plain("이미지에는 필요한 것만 있고, 루트가 아닌 사용자로 돈다", async () => {
  const config = JSON.parse((await docker(["image", "inspect", IMAGE, "--format", "{{json .Config}}"])).out) as { User: string; Env: string[]; Labels: Record<string, string> };
  expect(config.User).toBe("10001:10001");
  expect(config.Labels["org.opencontainers.image.revision"]).toBe(process.env.TCG_COMMIT ?? "");
  expect(config.Env.map((line) => line.split("=")[0]).filter((name) => /KEY|SECRET|TOKEN|ANTHROPIC/i.test(name ?? ""))).toEqual(["GPG_KEY"]); // 파이썬 공식 이미지의 것. 공개 서명의 지문이다
  const { code, out, err } = await inImage(`
import json, os
found, names = [], {".git", "docs", "tests", "node_modules"}
for folder, folders, files in os.walk("/"):
    folders[:] = [f for f in folders if os.path.join(folder, f) not in ("/proc", "/sys")]
    if folder.startswith("/app/.venv"):
        names_here = {".git"}
    else:
        names_here = names if folder.startswith("/app") else {".git"}
    found += [os.path.join(folder, n) for n in folders + files if n in names_here or n.startswith(".env")]
bench = "/app/external/tau2-bench/data"
data = [os.path.relpath(os.path.join(f, n), bench) for f, _, files in os.walk(bench) for n in files]
print(json.dumps({"found": found, "app": sorted(os.listdir("/app")), "bench": sorted(os.listdir("/app/external/tau2-bench")), "data": sorted(data),
  "index": open("/app/site/index.html", encoding="utf-8").read()}))`);
  expect(code, err).toBe(0);
  const seen = JSON.parse(out) as { found: string[]; app: string[]; bench: string[]; data: string[]; index: string };
  expect(seen.found).toEqual([]);
  expect(seen.app).toEqual([".venv", "deploy", "external", "results", "site", "src"]);
  expect(seen.bench).toEqual(["LICENSE", "README.md", "data", "pyproject.toml", "src"]);
  expect(seen.data).toContain("tau2/domains/airline/db.json");
  expect(seen.data.filter((path) => !path.replaceAll("\\", "/").startsWith("tau2/domains/airline/"))).toEqual([]);
  expect(/connect-src ([^;"]*)/.exec(seen.index.replaceAll("&#39;", "'"))?.[1]).toBe("'self'");
});

plain("맨 위와 web의 .env가 이미지와 compose에 들어가지 않는다", async () => {
  plain.skip(canary === null, "DOCKER_CANARY=1일 때만 (CI)");
  const { code, out, err } = await inImage(
    `
import os, sys
wanted, hits, read = sys.stdin.read().encode(), [], 0
for folder, folders, files in os.walk("/"):
    folders[:] = [f for f in folders if os.path.join(folder, f) not in ("/proc", "/sys", "/dev")]
    for name in files:
        path = os.path.join(folder, name)
        if os.path.isfile(path) and not os.path.islink(path):
            read += 1
            if wanted in open(path, "rb").read():
                hits.append(path)
print(read, hits)`,
    canary ?? "",
  );
  expect(code, err).toBe(0);
  expect(out.trim()).toMatch(/^\d{4,} \[\]$/);
  for (const args of [["image", "inspect", IMAGE], ["history", "--no-trunc", IMAGE]]) expect((await docker(args)).out.includes(canary ?? "")).toBe(false);
  for (const args of [["config", "--environment"], ["config"]]) {
    const { code, out } = await compose(args);
    expect([code, out.length > 0, out.includes(canary ?? "")]).toEqual([0, true, false]);
  }
});

plain("키가 없으면 뜨지 않고 이유 한 줄을 남긴다", async () => {
  const up = await compose(["up", "-d", "--wait"]);
  expect(up.code).not.toBe(0);
  const logs = await compose(["logs", "--no-log-prefix"]);
  expect(logs.out.trim()).toBe(
    "가드 서버를 시작하지 못했다: 루프백이 아닌 주소(0.0.0.0)에 묶으려면 두 키가 모두 필요하다. 없는 환경 변수: TCG_AGENT_KEY, TCG_OPERATOR_KEY",
  );
  expect(await opens()).toBe(false);
  await down();
});

/** 호스트의 포트가 열려 있는지. */
const opens = () =>
  new Promise<boolean>((resolve) => {
    const socket = connect(PORT, "127.0.0.1", () => {
      socket.destroy();
      resolve(true);
    });
    socket.on("error", () => {
      resolve(false);
    });
  });

plain("키와 함께 띄우면 이 컴퓨터에만 열린다", async () => {
  const start = Date.now();
  const up = await compose(["up", "-d", "--wait"], { keys });
  expect(up.code, up.err).toBe(0);
  console.log(`뜨기까지 ${((Date.now() - start) / 1000).toFixed(1)}초`);
  expect((await compose(["port", "server", "8765"])).out.trim()).toBe(`127.0.0.1:${String(PORT)}`);
  // 키 값이 보이지 않게 필요한 것만 뽑는다
  const id = (await compose(["ps", "-q", "server"])).out.trim();
  const { out } = await docker(["inspect", id, "--format", "{{json .HostConfig.PortBindings}} {{.HostConfig.ReadonlyRootfs}} {{json .HostConfig.CapDrop}} {{json .HostConfig.SecurityOpt}} {{.State.Health.Status}}"]);
  expect(out.trim()).toBe(`{"8765/tcp":[{"HostIp":"127.0.0.1","HostPort":"${String(PORT)}"}]} true ["ALL"] ["no-new-privileges:true"] healthy`);
});

plain("사이트와 API가 한 주소에 있고, 보고용 응답이 커밋된 목록과 모두 같다", async () => {
  const get = (path: string, key?: string) => fetch(`${SITE}${path}`, key === undefined ? {} : { headers: { Authorization: `Bearer ${key}` } });
  const index = await get("");
  expect([index.status, index.headers.get("cache-control"), (await index.text()).includes('<div id="root">')]).toEqual([200, "no-cache", true]);
  expect((await get("health")).status).toBe(200);
  expect([(await get("v1/approvals")).status, (await get("v1/approvals", keys.agent)).status, (await get("v1/approvals", keys.operator)).status]).toEqual([401, 403, 200]);
  const config = (await (await get("v1/config", keys.operator)).json()) as { our_commit: string | null; on_undecidable: string };
  expect([config.our_commit, config.on_undecidable]).toEqual([process.env.TCG_COMMIT ?? null, "needs_approval"]);

  const list = readFileSync(`${ROOT}results/snapshot.sha256`, "utf8").trim().split("\n").map((line) => line.split("  "));
  expect(list.length).toBe(308);
  const different: string[] = [];
  for (const [sha256, path = ""] of list) {
    const body = Buffer.from(await (await get(path.replace(/\.json$/, ""))).arrayBuffer());
    if (createHash("sha256").update(body).digest("hex") !== sha256) different.push(path);
  }
  expect(different).toEqual([]);
});

plain("사이트에서 라이선스 파일이 모두 열린다", async () => {
  const sizes: string[] = [];
  for (const path of LIVE_LICENSES) {
    const response = await fetch(`${SITE}${path}`);
    const body = Buffer.from(await response.arrayBuffer());
    expect([path, response.status, body.toString("utf8").includes("<div id=")]).toEqual([path, 200, false]);
    expect(body.length, path).toBeGreaterThan(500);
    if (path === "licenses/tau2-bench.txt") expect(body.equals(readFileSync(`${ROOT}${path}`))).toBe(true);
    sizes.push(`${path} ${String(body.length)}`);
  }
  console.log(`라이선스 파일의 바이트: ${sizes.join(", ")}`);
});

plain("시연 영상이 기록의 것과 같은 바이트로 열리고, 일부만 달라는 요청에 일부만 준다", async () => {
  const record = JSON.parse(readFileSync(`${ROOT}docs/demo/tool-call-guard-demo.json`, "utf8")) as { video: string; bytes: number; sha256: string };
  const whole = await fetch(`${SITE}demo/${record.video}`);
  const body = Buffer.from(await whole.arrayBuffer());
  expect([whole.status, whole.headers.get("content-type"), createHash("sha256").update(body).digest("hex")]).toEqual([200, "video/mp4", record.sha256]);
  const part = await fetch(`${SITE}demo/${record.video}`, { headers: { Range: "bytes=0-99" } });
  expect([part.status, part.headers.get("content-range")]).toEqual([206, `bytes 0-99/${String(record.bytes)}`]);
  expect(Buffer.from(await part.arrayBuffer()).equals(body.subarray(0, 100))).toBe(true);
});

plain("컨테이너 안에서는 /data와 /tmp에만 쓸 수 있고, 모두 uid 10001이다", async () => {
  const { code, out, err } = await inside(`
import glob, json, os
def writes(folder):
    path = os.path.join(folder, "probe")
    try:
        open(path, "w").close()
        os.remove(path)
        return True
    except OSError:
        return False
uids = set()
for p in glob.glob("/proc/[0-9]*/status"):
    try:
        status = open(p).read()
    except OSError:  # 상태 확인 프로세스가 그 사이에 끝났다
        continue
    # 컨테이너에 막 들어온 Docker의 실행기다. uid를 내리기 전에 잠깐 루트로 보인다
    if not status.startswith("Name:\\trunc:["):
        uids |= {line for line in status.splitlines() if line.startswith("Uid:")}
print(json.dumps([{f: writes(f) for f in ("/", "/app", "/app/results", "/app/site", "/app/src", "/var/tmp", "/data", "/tmp")}, [u.split()[1:] for u in uids]]))`);
  expect(code, err).toBe(0);
  const no = { "/": false, "/app": false, "/app/results": false, "/app/site": false, "/app/src": false, "/var/tmp": false };
  expect(JSON.parse(out)).toEqual([{ ...no, "/data": true, "/tmp": true }, [["10001", "10001", "10001", "10001"]]]);
});

test("시연: 브라우저로 첫째를 승인하고 둘째를 거절한다", async ({ page }) => {
  test.setTimeout(150_000);
  await page.goto("");
  await expectDrawn(page, "개요");
  const demo = compose(["exec", "-T", "server", "python", "-m", "airline_demo", "--db", "/data/guard.sqlite3", "--approval-timeout", "120"]);
  await page.getByRole("navigation").getByRole("link", { name: "운영" }).click();
  await enter(page, keys.operator);
  await expect(page.getByRole("heading", { name: "승인 대기 2건" })).toBeVisible({ timeout: 90_000 });
  await page.getByLabel("승인자 이름").fill("검사하는 사람");
  const tickets = page.locator("main ul > li");
  await expect(tickets.nth(0)).toContainText("Z7GOZK");
  await tickets.nth(0).getByRole("button", { name: "승인" }).click();
  await expect(tickets).toHaveCount(1);
  await expect(tickets.nth(0)).toContainText("DF89BM");
  await tickets.nth(0).getByRole("button", { name: "거절" }).click();
  await expect(page.getByRole("heading", { name: "승인 대기 0건" })).toBeVisible();
  const { code, out, err } = await demo;
  expect([code, err], out).toEqual([0, ""]);
  await expect.poll(() => cellsOf(page)).toEqual(DEMO_ROWS);
});

plain("로그에 키가 없고, 컨테이너에 모델 키가 없다", async () => {
  const { out, err } = await compose(["logs"]);
  expect(out).toContain("GET /v1/approvals"); // 접속 로그가 실제로 있다
  expect([keys.agent, keys.operator].some((key) => (out + err).includes(key))).toBe(false);
  const names = (await inside("import os; print(' '.join(sorted(os.environ)))")).out.trim().split(" ");
  expect(names).toEqual(expect.arrayContaining(["TCG_AGENT_KEY", "TCG_OPERATOR_KEY"]));
  expect(names.filter((name) => /ANTHROPIC|OPENAI|CANARY/i.test(name))).toEqual([]);
  if (canary !== null) expect((await inside("import os; print(sum('canary-' in v for v in os.environ.values()))")).out.trim()).toBe("0");
});

plain("내리면 컨테이너와 네트워크가 남지 않는다", async () => {
  const mine = ["--filter", `label=com.docker.compose.project=${PROJECT}`, "-q"];
  expect((await docker(["ps", "-a", ...mine])).out.trim()).not.toBe("");
  expect((await down()).code).toBe(0);
  for (const args of [["ps", "-a"], ["network", "ls"], ["volume", "ls"]]) expect((await docker([...args, ...mine])).out.trim()).toBe("");
  expect(await opens()).toBe(false);
});
