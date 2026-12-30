/** docker compose를 부르는 것. 사용자가 띄워 둔 것(tool-call-guard, 8765)과 이름과 포트가 다르다. */
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import type { Keys } from "../support/guardServer.ts";

export const PROJECT = "tool-call-guard-test";
export const PORT = 18765;
export const SITE = `http://127.0.0.1:${String(PORT)}/`;
export const IMAGE = "tool-call-guard:local";
export const ROOT = fileURLToPath(new URL("../../../", import.meta.url));

/** 부모의 환경에 있는 키와 compose의 설정을 넘기지 않는다. 커밋만 그대로 넘긴다. */
const BASE = {
  ...Object.fromEntries(Object.entries(process.env).filter(([name]) => !/^TCG_|^COMPOSE_|KEY|TOKEN|SECRET/i.test(name))),
  TCG_PORT: String(PORT),
  ...(process.env.TCG_COMMIT && { TCG_COMMIT: process.env.TCG_COMMIT }),
};

export interface Done {
  code: number | null;
  out: string;
  err: string;
}

/** docker를 deploy/에서 부른다. 키는 자식의 환경 변수로만 간다. */
export function docker(args: string[], { keys, input = "" }: { keys?: Keys | undefined; input?: string } = {}): Promise<Done> {
  return new Promise((resolve, reject) => {
    const child = spawn("docker", args, {
      cwd: `${ROOT}deploy`,
      env: { ...BASE, ...(keys && { TCG_AGENT_KEY: keys.agent, TCG_OPERATOR_KEY: keys.operator }) },
    });
    const [out, err]: Buffer[][] = [[], []];
    child.stdout.on("data", (chunk: Buffer) => out?.push(chunk));
    child.stderr.on("data", (chunk: Buffer) => err?.push(chunk));
    child.on("error", reject);
    child.on("close", (code) => {
      resolve({ code, out: Buffer.concat(out ?? []).toString(), err: Buffer.concat(err ?? []).toString() });
    });
    child.stdin.on("error", () => undefined); // 읽지 않고 끝나는 명령도 있다
    child.stdin.end(input);
  });
}

export const compose = (args: string[], options?: Parameters<typeof docker>[1]) => docker(["compose", "-p", PROJECT, ...args], options);
/** 떠 있는 컨테이너 안에서 파이썬을 돌린다. */
export const inside = (code: string, options?: Parameters<typeof docker>[1]) => compose(["exec", "-T", "server", "python", "-c", code], options);
/** 이미지를 한 번 띄워 파이썬을 돌린다. 루트로 돌려 모든 파일을 읽는다. */
export const inImage = (code: string, input = "") =>
  docker(["run", "--rm", "-i", "--network", "none", "--user", "0", "--entrypoint", "python", IMAGE, "-c", code], { input });
