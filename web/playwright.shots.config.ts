import { defineConfig } from "@playwright/test";
import { LIVE_SITE, SNAPSHOT_SITE } from "./tests/e2e/sites.ts";

const serve = (site: { folder: string; url: string }) => ({
  command: `node tests/support/static.ts ${site.folder} ${site.url}`,
  url: site.url,
  reuseExistingServer: false,
});

/** README의 화면 사진을 찍는다 (npm run shots). 테스트가 아니라서 test:e2e와 CI에는 없다. 먼저 npm run snapshot, build, build:live를 한다. */
export default defineConfig({
  testDir: "tests/shots",
  outputDir: "test-results/shots",
  workers: 1,
  reporter: [["list"]],
  use: {
    browserName: "chromium",
    baseURL: SNAPSHOT_SITE.url,
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 2,
    contextOptions: { reducedMotion: "reduce" },
    // 추적 파일에는 입력한 키가 남는다
    trace: "off",
    video: "off",
    screenshot: "off",
  },
  webServer: [serve(SNAPSHOT_SITE), serve(LIVE_SITE)],
});
