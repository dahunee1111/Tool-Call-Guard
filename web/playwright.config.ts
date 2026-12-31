import { defineConfig } from "@playwright/test";
import { LIVE_SITE, SNAPSHOT_SITE } from "./tests/e2e/sites.ts";

const serve = (site: { folder: string; url: string }) => ({
  command: `node tests/support/static.ts ${site.folder} ${site.url}`,
  url: site.url,
  reuseExistingServer: false,
});

/** Chromium만 본다. @once가 붙은 테스트는 폭과 상관없어 1280에서만 돈다. snapshot은 두 폭, live는 실제 가드 서버에 붙여서 돈다. 먼저 npm run snapshot, build, build:live를 한다. */
export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: true,
  forbidOnly: process.env.CI !== undefined,
  reporter: [["list"], ["html", { open: "never" }]],
  use: { browserName: "chromium", trace: "retain-on-failure" },
  webServer: [serve(SNAPSHOT_SITE), serve(LIVE_SITE)],
  projects: [
    { name: "snapshot-1280", testMatch: ["snapshot.spec.ts", "screens.spec.ts", "runs.spec.ts", "demo.spec.ts"], use: { baseURL: SNAPSHOT_SITE.url, viewport: { width: 1280, height: 800 } } },
    { name: "snapshot-390", grepInvert: /@once/, testMatch: ["snapshot.spec.ts", "screens.spec.ts", "runs.spec.ts", "demo.spec.ts"], use: { baseURL: SNAPSHOT_SITE.url, viewport: { width: 390, height: 844 } } },
    { name: "ops", testMatch: "ops.spec.ts", use: { baseURL: LIVE_SITE.url, viewport: { width: 1280, height: 800 } } },
    // 가드 서버를 띄우는 파일들이다. live 빌드에 박힌 주소가 하나라서 동시에 돌리지 않는다
    { name: "live", testMatch: ["live.spec.ts", "ops-demo.spec.ts"], workers: 1, use: { baseURL: LIVE_SITE.url, viewport: { width: 1280, height: 800 } } },
  ],
});
