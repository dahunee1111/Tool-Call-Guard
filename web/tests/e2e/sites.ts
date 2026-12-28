/** snapshot은 GitHub Pages처럼 하위 경로에서, live는 Docker처럼 맨 위 경로에서 연다. */
export const SNAPSHOT_SITE = { folder: "dist", url: "http://127.0.0.1:4173/Tool-Call-Guard/" };
export const LIVE_SITE = { folder: "dist-live", url: "http://127.0.0.1:4174/" };
/** 테스트용 live 빌드가 부르는 가드 서버. npm run build:live -- http://127.0.0.1:8791 */
export const GUARD_PORT = 8791;
export const GUARD_URL = `http://127.0.0.1:${String(GUARD_PORT)}`;
