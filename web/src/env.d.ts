import type { Build } from "./build.ts";

declare global {
  /** 빌드할 때 정한 설정. vite.config.ts가 넣는다. */
  const __BUILD__: Build;
}
