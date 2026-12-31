/** 실제 가드 서버 프로세스와 시연 명령. 모델을 부르지 않는다. */
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const WINDOWS = process.platform === "win32";
const PYTHON = join(ROOT, ".venv", ...(WINDOWS ? ["Scripts", "python.exe"] : ["bin", "python"]));
const DB_NAME = "guard.sqlite3";
/** 영상에 적는 시연 명령과 실제로 넘기는 인자. 한곳에서 만들어 둘이 달라지지 않는다. */
const SHOWN_ARGS = ["-m", "airline_demo", "--db", DB_NAME];
export const SHOWN_COMMAND = ["python", ...SHOWN_ARGS].join(" ");

/** 실행할 때마다 새로 만드는 키. 자식의 환경 변수로만 넘기고 파일과 로그에 쓰지 않는다. */
export interface Keys {
  agent: string;
  operator: string;
}
export const makeKeys = (): Keys => ({ agent: randomBytes(24).toString("hex"), operator: randomBytes(24).toString("hex") });

/** 부모의 환경에 있는 키를 넘기지 않는다. */
const childEnv = () => ({
  ...Object.fromEntries(Object.entries(process.env).filter(([name]) => !/^TCG_|KEY|TOKEN|SECRET/i.test(name))),
  PYTHONPATH: "src",
  PYTHONUTF8: "1",
});

export interface GuardServer {
  url: string;
  /** 시연 명령(python -m airline_demo)을 같은 DB로 돌린다. 승인을 기다리는 시간(초)을 줄 수 있다. 끝나면 코드와 출력을 준다. */
  demo: (approvalTimeout?: number) => Promise<{ code: number | null; output: string }>;
  /** 시연 명령을 SHOWN_COMMAND 그대로, DB가 있는 폴더에서 돌린다. 표준 출력의 줄이 나올 때마다 알린다. 승인을 기다리는 시간은 시연 명령의 기본값이다. */
  watchDemo: (onLine: (line: string) => void) => Promise<{ code: number | null; errors: string }>;
  stop: () => Promise<void>;
}

/** keys를 주면 운영 API까지 열고, 게이트가 정하지 못한 호출을 승인 대기로 넘긴다. 없으면 보고용 API만 쓸 수 있다. */
export async function startGuardServer(port: number, corsOrigins: string[] = [], keys?: Keys): Promise<GuardServer> {
  const folder = mkdtempSync(join(tmpdir(), "web-guard-"));
  const config = join(folder, "server.json");
  const db = join(folder, DB_NAME);
  writeFileSync(
    config,
    JSON.stringify({
      port,
      db_path: db,
      state_snapshot: join(ROOT, "external/tau2-bench/data/tau2/domains/airline/db.json"),
      results_dir: join(ROOT, "results"),
      cors_origins: corsOrigins,
      ...(keys && { on_undecidable: "needs_approval" }),
    }),
  );
  const child = spawn(PYTHON, ["-m", "server", "--config", config], {
    cwd: ROOT,
    env: { ...childEnv(), ...(keys && { TCG_AGENT_KEY: keys.agent, TCG_OPERATOR_KEY: keys.operator }) },
    stdio: ["ignore", "ignore", "pipe"],
  });
  let errors = "";
  child.stderr.on("data", (chunk: Buffer) => (errors += chunk.toString()));
  const exited = once(child, "exit");
  let stopped = false;
  const stop = async () => {
    if (stopped) return;
    stopped = true;
    if (child.exitCode === null) {
      // Windows의 가상 환경은 파이썬을 자식으로 하나 더 띄운다
      if (WINDOWS) spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"]);
      else child.kill();
      await exited;
    }
    rmSync(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
  };
  const demo = async (approvalTimeout = 60) => {
    const run = spawn(PYTHON, ["-m", "airline_demo", "--db", db, "--approval-timeout", String(approvalTimeout)], { cwd: ROOT, env: childEnv(), stdio: ["ignore", "pipe", "pipe"] });
    let output = "";
    for (const stream of [run.stdout, run.stderr]) stream.on("data", (chunk: Buffer) => (output += chunk.toString()));
    const [code] = (await once(run, "close")) as [number | null];
    return { code, output };
  };
  const watchDemo = async (onLine: (line: string) => void) => {
    const run = spawn(PYTHON, SHOWN_ARGS, { cwd: folder, env: { ...childEnv(), PYTHONPATH: join(ROOT, "src") }, stdio: ["ignore", "pipe", "pipe"] });
    let rest = "";
    let errors = "";
    run.stdout.setEncoding("utf8").on("data", (text: string) => {
      const lines = (rest + text).split(/\r?\n/);
      rest = lines.pop() ?? "";
      lines.forEach((line) => {
        onLine(line);
      });
    });
    run.stderr.setEncoding("utf8").on("data", (text: string) => (errors += text));
    const [code] = (await once(run, "close")) as [number | null];
    if (rest !== "") onLine(rest);
    return { code, errors };
  };
  const url = `http://127.0.0.1:${String(port)}`;
  for (const end = Date.now() + 60_000; ; ) {
    if (child.exitCode !== null || Date.now() > end) {
      await stop();
      throw new Error(`가드 서버가 뜨지 않았다: ${errors}`);
    }
    if (await fetch(`${url}/health`).then((r) => r.ok, () => false)) return { url, demo, watchDemo, stop };
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}
