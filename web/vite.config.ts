import { existsSync, readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import { contentSecurityPolicy, readBuild, readMade, type Build } from "./src/build.ts";

const FONTS = ["noto-sans-kr", "black-han-sans", "ibm-plex-mono"];
const at = (path: string) => new URL(path, import.meta.url);

/** 빌드에만 하는 일: 스냅숏이 있는지 보고, CSP를 넣고, 글꼴과 그림 기호의 라이선스 파일을 함께 낸다. */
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
    generateBundle() {
      for (const font of FONTS) {
        const source = readFileSync(at(`node_modules/@fontsource/${font}/LICENSE`));
        this.emitFile({ type: "asset", fileName: `licenses/${font}.txt`, source });
      }
      this.emitFile({ type: "asset", fileName: "licenses/lucide-react.txt", source: readFileSync(at("node_modules/lucide-react/LICENSE")) });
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
  plugins: [react(), site(build)],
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
