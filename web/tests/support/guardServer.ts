/** 실제 가드 서버 프로세스. 보고용 API만 쓰므로 키를 주지 않는다. 모델을 부르지 않는다. */
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const WINDOWS = process.platform === "win32";
const PYTHON = join(ROOT, ".venv", ...(WINDOWS ? ["Scripts", "python.exe"] : ["bin", "python"]));

export interface GuardServer {
  url: string;
  stop: () => Promise<void>;
}

export async function startGuardServer(port: number, corsOrigins: string[] = []): Promise<GuardServer> {
  const folder = mkdtempSync(join(tmpdir(), "web-guard-"));
  const config = join(folder, "server.json");
  writeFileSync(
    config,
    JSON.stringify({
      port,
      db_path: join(folder, "guard.sqlite3"),
      state_snapshot: join(ROOT, "external/tau2-bench/data/tau2/domains/airline/db.json"),
      results_dir: join(ROOT, "results"),
      cors_origins: corsOrigins,
    }),
  );
  // 부모의 환경에 있는 키를 넘기지 않는다
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => !/^TCG_|KEY|TOKEN|SECRET/i.test(name)));
  const child = spawn(PYTHON, ["-m", "server", "--config", config], {
    cwd: ROOT,
    env: { ...env, PYTHONPATH: "src", PYTHONUTF8: "1" },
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
  const url = `http://127.0.0.1:${String(port)}`;
  for (const end = Date.now() + 60_000; ; ) {
    if (child.exitCode !== null || Date.now() > end) {
      await stop();
      throw new Error(`가드 서버가 뜨지 않았다: ${errors}`);
    }
    if (await fetch(`${url}/health`).then((r) => r.ok, () => false)) return { url, stop };
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}
