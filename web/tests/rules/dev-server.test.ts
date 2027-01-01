/** 개발 서버(`npm run dev`)가 `/demo/` 아래에서 내는 것. 빌드한 사이트는 `tests/dist`와 브라우저 테스트가 본다. */
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createServer, type ViteDevServer } from "vite";
import { afterAll, beforeAll, expect, it } from "vitest";

const at = (path: string) => fileURLToPath(new URL(path, import.meta.url));
const FILES = { "tool-call-guard-demo.mp4": "video/mp4", "tool-call-guard-demo.png": "image/png" };
let server: ViteDevServer | undefined;
let base = "";

beforeAll(async () => {
  server = await createServer({ root: at("../../"), configFile: at("../../vite.config.ts"), logLevel: "silent", server: { host: "127.0.0.1", port: 0, watch: null } });
  await server.listen();
  const address = server.httpServer?.address();
  if (address === null || address === undefined || typeof address === "string") throw new Error("개발 서버의 포트를 읽지 못했다");
  base = `http://127.0.0.1:${String(address.port)}`;
});
afterAll(async () => {
  await server?.close();
});

const ask = async (path: string) => {
  const response = await fetch(base + path);
  return { status: response.status, type: response.headers.get("content-type"), bytes: (await response.arrayBuffer()).byteLength };
};

it.each(Object.entries(FILES))("%s을 저장소의 파일과 같은 크기로, 형식 %s으로 낸다", async (name, type) => {
  expect(await ask(`/demo/${name}`)).toEqual({ status: 200, type, bytes: statSync(at(`../../../docs/demo/${name}`)).size });
});

/** 표가 객체라서 `DEMO["constructor"]`는 객체의 기본 속성을 집는다. 그것을 형식으로 쓰면 404가 아니라 500이 난다. */
it.each(["constructor", "toString", "valueOf", "hasOwnProperty", "__proto__", "nope.png"])("표에 없는 이름 %s에는 404다", async (name) => {
  expect((await ask(`/demo/${name}`)).status).toBe(404);
});
