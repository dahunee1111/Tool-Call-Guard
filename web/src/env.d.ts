import type { Build } from "./build.ts";

declare global {
  /** 빌드할 때 정한 설정. vite.config.ts가 넣는다. */
  const __BUILD__: Build;
  /** live 빌드인지. 값 하나라서 거짓인 갈래를 빌드가 지울 수 있다. */
  const __LIVE__: boolean;
}
