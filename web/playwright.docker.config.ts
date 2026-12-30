import { defineConfig } from "@playwright/test";
import { SITE } from "./tests/docker/compose.ts";

/** docker compose로 띄운 것을 본다 (npm run test:docker). Docker가 켜져 있어야 한다. 차례대로 하나씩 돈다. */
export default defineConfig({
  testDir: "tests/docker",
  outputDir: "test-results/docker",
  workers: 1,
  forbidOnly: process.env.CI !== undefined,
  reporter: [["list"]],
  // 추적 파일에는 입력한 키가 남는다
  use: { browserName: "chromium", trace: "off", baseURL: SITE, viewport: { width: 1280, height: 800 } },
});
