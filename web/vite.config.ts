import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import { contentSecurityPolicy, readBuild, readMade, type Build } from "./src/build.ts";

/** 묶음에 코드나 글꼴이 들어가는 패키지와 빌드 도구, 그 라이선스 파일. 더하면 맨 위의 THIRD_PARTY_NOTICES.md에도 더한다. */
const LICENSES: Record<string, string> = {
  react: "LICENSE",
  "react-dom": "LICENSE",
  scheduler: "LICENSE",
  "react-router": "LICENSE.md",
  "lucide-react": "LICENSE",
  "@fontsource/noto-sans-kr": "LICENSE",
  "@fontsource/black-han-sans": "LICENSE",
  "@fontsource/ibm-plex-mono": "LICENSE",
  rolldown: "LICENSE",
  vite: "LICENSE.md",
};
/** 빌드 도구가 묶음에 스스로 넣는 도우미 코드의 id. 파일이 아니라서 경로에 패키지 이름이 없다. */
const HELPERS: Record<string, string> = { "\0rolldown/": "rolldown", "\0vite/": "vite" };
const at = (path: string) => new URL(path, import.meta.url);
const WEB = fileURLToPath(at("./")).replaceAll("\\", "/");

/** 묶음에 든 모듈이 온 곳: 패키지나 빌드 도구의 이름, 우리 것이면 "web". 모르면 undefined. */
function originOf(id: string): string | undefined {
  const path = id.replaceAll("\\", "/");
  // 앞의 .*가 마지막 node_modules를 찾는다. 패키지 안에 따로 설치된 패키지도 제 이름으로 센다
  const name = /.*\/node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(path)?.[1];
  if (name !== undefined) return name;
  const helper = Object.keys(HELPERS).find((prefix) => id.startsWith(prefix));
  if (helper !== undefined) return HELPERS[helper];
  return path.startsWith(WEB) ? "web" : undefined;
}

/** 빌드에만 하는 일: 스냅숏이 있는지 보고, CSP를 넣고, 묶음에 실제로 든 것과 τ²-bench의 라이선스 파일을 함께 낸다. */
function site(build: Build): Plugin {
  return {
    name: "site",
    apply: "build",
    buildStart() {
      if (build.kind === "snapshot" && !existsSync(at("public/data/v1/report/runs.json"))) {
        this.error("web/public/data에 스냅숏이 없다. 먼저 npm run snapshot을 한다");
      }
    },
    transformIndexHtml: () => [
      {
        tag: "meta",
        attrs: { "http-equiv": "Content-Security-Policy", content: contentSecurityPolicy(build) },
        injectTo: "head-prepend",
      },
    ],
    generateBundle(_, bundle) {
      const used = new Set<string>();
      const unknown = new Set<string>();
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== "chunk") continue;
        for (const id of Object.keys(chunk.modules)) {
          const origin = originOf(id);
          if (origin === undefined) unknown.add(id);
          else if (origin !== "web") used.add(origin);
        }
      }
      if (unknown.size > 0) this.error(`묶음에 어디에서 왔는지 모르는 모듈이 있다: ${[...unknown].sort().map((id) => JSON.stringify(id)).join(", ")}`);
      const missing = [...used].filter((name) => !Object.hasOwn(LICENSES, name));
      if (missing.length > 0) this.error(`묶음에 든 패키지의 라이선스 파일이 목록에 없다: ${missing.sort().join(", ")}`);
      const emit = (name: string, path: string) => this.emitFile({ type: "asset", fileName: `licenses/${name}.txt`, source: readFileSync(at(path)) });
      for (const [name, file] of Object.entries(LICENSES)) if (used.has(name)) emit(name.replace(/^@[^/]+\//, ""), `node_modules/${name}/${file}`);
      emit("tau2-bench", "../licenses/tau2-bench.txt"); // 실행 기록에 τ²-bench의 항공 데이터가 들어 있다
    },
  };
}

/** 시연 영상과 대표 그림. docs/demo/의 것을 사이트의 demo/에 같은 이름으로 낸다. 개발 서버에서는 그 자리에서 읽어 준다. */
const DEMO: Record<string, string> = { "tool-call-guard-demo.mp4": "video/mp4", "tool-call-guard-demo.png": "image/png" };
function demo(): Plugin {
  const read = (name: string) => readFileSync(at(`../docs/demo/${name}`));
  return {
    name: "demo",
    generateBundle() {
      for (const name of Object.keys(DEMO)) this.emitFile({ type: "asset", fileName: `demo/${name}`, source: read(name) });
    },
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const name = /^\/demo\/([\w.-]+)$/.exec((request.url ?? "").split("?")[0] ?? "")?.[1];
        const type = name !== undefined && Object.hasOwn(DEMO, name) ? DEMO[name] : undefined;
        if (name === undefined || type === undefined) {
          next();
          return;
        }
        response.setHeader("Content-Type", type);
        response.end(read(name));
      });
    },
  };
}

const INFO = at("public/data/build-info.json");
const asked = readBuild(process.env);
/** 바닥글에 쓰는 커밋과 날짜. 빌드할 때 넣고, 실행 중에 받지 않는다. 스냅숏이 없는 개발 서버와 live에는 없다. */
const build: Build = asked.kind === "snapshot" && existsSync(INFO) ? { ...asked, made: readMade(readFileSync(INFO, "utf8")) } : asked;

export default defineConfig({
  base: "./", // 하위 경로(GitHub Pages)와 맨 위 경로(Docker)에서 같은 빌드가 열린다
  appType: "mpa", // 없는 파일에 index.html 대신 404를 준다
  envDir: false, // .env 파일을 읽지 않는다
  publicDir: build.kind === "snapshot" ? "public" : false, // live 빌드에는 스냅숏을 넣지 않는다
  define: { __BUILD__: JSON.stringify(build), __LIVE__: JSON.stringify(build.kind === "live") },
  plugins: [react(), site(build), demo()],
  build: {
    outDir: build.kind === "snapshot" ? "dist" : "dist-live",
    assetsInlineLimit: 0,
    sourcemap: false,
    modulePreload: { polyfill: false },
  },
  test: {
    projects: [
      { extends: true, test: { name: "unit", include: ["src/**/*.test.{ts,tsx}"], environment: "jsdom" } },
      { extends: true, test: { name: "rules", include: ["tests/rules/*.test.ts"], environment: "node" } },
      { extends: true, test: { name: "claims", include: ["tests/claims/*.test.ts"], environment: "node" } },
      { extends: true, test: { name: "trials", include: ["tests/trials/*.test.tsx"], environment: "jsdom" } },
      { extends: true, test: { name: "compare", include: ["tests/compare/*.test.ts"], environment: "node" } },
      { extends: true, test: { name: "dist", include: ["tests/dist/*.test.ts"], environment: "node" } },
    ],
  },
});
