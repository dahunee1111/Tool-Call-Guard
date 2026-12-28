// 스냅숏을 web/public/data에 만든다: npm run snapshot [-- --commit <커밋>]. 비교만 하려면: npm run snapshot -- --check
// 환경 변수를 넣는 방법이 셸마다 달라 Node로 한다.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const args = process.argv.slice(2);
const what = args.includes("--check") ? [] : ["--out", "web/public/data"];
const done = spawnSync("uv", ["run", "--frozen", "python", "-m", "server.snapshot", ...what, ...args], {
  cwd: fileURLToPath(new URL("../../", import.meta.url)),
  env: { ...process.env, PYTHONPATH: "src", PYTHONUTF8: "1" },
  stdio: "inherit",
});
if (done.error) console.error(`uv를 실행하지 못했다: ${done.error.message}`);
process.exit(done.status ?? 1);
