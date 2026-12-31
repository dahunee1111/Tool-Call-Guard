import { defineConfig } from "@playwright/test";
import { LIVE_SITE } from "./tests/e2e/sites.ts";

/** 시연 영상을 찍는다 (npm run video). 테스트가 아니라서 test:e2e와 CI에는 없다. 먼저 npm run build:live -- http://127.0.0.1:8791 을 한다. */
export default defineConfig({
  testDir: "tests/video",
  outputDir: "test-results/video-run",
  workers: 1,
  reporter: [["list"]],
  use: {
    browserName: "chromium",
    // 색을 정확히 빼야 해서 색 공간을 고정한다
    launchOptions: { args: ["--force-color-profile=srgb", "--hide-scrollbars"] },
    // 추적 파일에는 입력한 키가 남는다
    trace: "off",
    video: "off",
    screenshot: "off",
  },
  webServer: [{ command: `node tests/support/static.ts ${LIVE_SITE.folder} ${LIVE_SITE.url}`, url: LIVE_SITE.url, reuseExistingServer: false }],
});
