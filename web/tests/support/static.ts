/** 빌드한 폴더를 그대로 내주는 서버. 없는 파일은 404다. node tests/support/static.ts <폴더> <주소> */
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { extname, resolve, sep } from "node:path";

const [folder = "", address = ""] = process.argv.slice(2);
const { hostname, port, pathname: base } = new URL(address);
const root = resolve(folder);
const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".mp4": "video/mp4",
  ".woff2": "font/woff2",
  ".json": "application/json",
};

createServer((request, response) => {
  const { pathname } = new URL(request.url ?? "/", address);
  const file = resolve(root, pathname.slice(base.length) || "index.html");
  const inside = pathname.startsWith(base) && file.startsWith(root + sep);
  (inside ? readFile(file) : Promise.reject(new Error("밖의 파일"))).then(
    (body) => response.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" }).end(body),
    () => response.writeHead(404).end(),
  );
}).listen(Number(port), hostname);
