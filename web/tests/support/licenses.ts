/** 두 빌드(snapshot과 live)가 모두 내는 라이선스 파일. 공개 사이트는 이것이 전부다. */
export const LICENSES = [
  "licenses/black-han-sans.txt",
  "licenses/ibm-plex-mono.txt",
  "licenses/lucide-react.txt",
  "licenses/noto-sans-kr.txt",
  "licenses/react-dom.txt",
  "licenses/react-router.txt",
  "licenses/react.txt",
  "licenses/rolldown.txt",
  "licenses/scheduler.txt",
  "licenses/tau2-bench.txt",
];
/** live 빌드에만 있는 것. Vite의 도우미 코드가 live의 묶음에만 들어간다. */
export const LIVE_ONLY = "licenses/vite.txt";
/** live 빌드와 컨테이너의 사이트가 내는 것 */
export const LIVE_LICENSES = [...LICENSES, LIVE_ONLY].sort();
