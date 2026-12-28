// live 빌드와 개발 서버: npm run build:live [-- http://localhost:8000]. 주소가 없으면 같은 출처의 서버를 부른다.
import { build, createServer } from "vite";

const [what, server = ""] = process.argv.slice(2);
process.env.WEB_BUILD = "live";
process.env.WEB_SERVER = server;
if (what === "build") await build();
else {
  const dev = await createServer();
  await dev.listen();
  dev.printUrls();
}
