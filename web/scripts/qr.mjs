// 공개 사이트의 QR 코드를 만든다: npm run qr. 주소는 package.json의 homepage 하나뿐이다.
// 테스트는 다른 주소와 다른 파일로 돌려 본다: node scripts/qr.mjs <주소> <파일>
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { encode } from "uqr";

const { homepage } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
const [address = homepage, out = fileURLToPath(new URL("../../docs/qr/site.svg", import.meta.url))] = process.argv.slice(2);
const MARGIN = 4; // 조용한 여백. 규격의 최솟값이다

const { data, size, version } = encode(address, { ecc: "Q", boostEcc: false, border: 0 });
const side = size + MARGIN * 2;
// 가로로 이어진 검은 칸을 사각형 하나로 그린다
const rows = data.map((row, y) =>
  [...row.map((dark) => (dark ? "1" : "0")).join("").matchAll(/1+/g)]
    .map(({ index, 0: run }) => `M${index + MARGIN} ${y + MARGIN}h${run.length}v1h-${run.length}z`)
    .join(""),
);
const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${side} ${side}" shape-rendering="crispEdges" role="img">
<title>Tool Call Guard 공개 사이트의 QR 코드</title>
<path fill="#fff" d="M0 0h${side}v${side}h-${side}z"/>
<path fill="#000" d="${rows.join("\n")}"/>
</svg>
`;
mkdirSync(dirname(resolve(out)), { recursive: true });
writeFileSync(out, svg);
console.log(`${address}: 버전 ${version}, ${size}칸, ${Buffer.byteLength(svg)}바이트`);
