/** 커밋된 QR 코드(docs/qr/site.svg)를 파일에서부터 읽어 본다. 만드는 패키지(uqr)와 읽는 패키지(qr)가 다르다. */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import decodeQR from "qr/decode.js";
import { afterAll, describe, expect, it } from "vitest";

const WEB = fileURLToPath(new URL("../../", import.meta.url));
const FILE = join(WEB, "../docs/qr/site.svg");
const svg = readFileSync(FILE, "utf8");
const { homepage } = JSON.parse(readFileSync(join(WEB, "package.json"), "utf8")) as { homepage: string };
const folder = mkdtempSync(join(tmpdir(), "tcg-qr-"));
afterAll(() => {
  rmSync(folder, { recursive: true, force: true });
});

/** 스크립트를 돌려 만든 파일의 바이트. */
function made(...address: [] | [string]): Buffer {
  const out = join(folder, "made.svg");
  execFileSync(process.execPath, ["scripts/qr.mjs", address[0] ?? homepage, out], { cwd: WEB });
  return readFileSync(out);
}

/** SVG의 칸(여백까지)을 읽는다. 모르는 모양이 하나라도 있으면 실패한다. */
function cells(text: string): boolean[][] {
  const [, side = "", white = "", black = ""] =
    /^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg" viewBox="0 0 (\d+) \1" shape-rendering="crispEdges" role="img">\n<title>[^<]+<\/title>\n<path fill="#fff" d="([^"]+)"\/>\n<path fill="#000" d="([^"]+)"\/>\n<\/svg>\n$/.exec(text) ?? [];
  const n = Number(side);
  expect(n).toBeGreaterThan(0);
  expect(white).toBe(`M0 0h${side}v${side}h-${side}z`);
  const grid = Array.from({ length: n }, () => Array.from({ length: n }, () => false));
  const rest = black.replace(/M(\d+) (\d+)h(\d+)v1h-(\d+)z\n?/g, (_, x: string, y: string, width: string, back: string) => {
    expect(back).toBe(width);
    for (let i = 0; i < Number(width); i += 1) {
      const row = grid[Number(y)];
      expect(row?.[Number(x) + i]).toBe(false); // 그림 안이고, 겹치지 않는다
      if (row) row[Number(x) + i] = true;
    }
    return "";
  });
  expect(rest).toBe("");
  return grid;
}

/** 칸 하나를 8픽셀로 그려 읽는다. */
function read(grid: boolean[][]): string {
  const scale = 8;
  const side = grid.length * scale;
  const data = new Uint8Array(side * side * 4).fill(255);
  for (let y = 0; y < side; y += 1) {
    for (let x = 0; x < side; x += 1) {
      if (grid[Math.floor(y / scale)]?.[Math.floor(x / scale)]) data.fill(0, (y * side + x) * 4, (y * side + x) * 4 + 3);
    }
  }
  return decodeQR({ width: side, height: side, data }, { timeLimit: Infinity }); // 기본값은 화면 한 장의 시간이라 느린 컴퓨터에서 달라진다
}

/** 여백을 뺀 자리로 칸들을 뒤집는다. */
function flipped(grid: boolean[][], where: (x: number, y: number) => boolean): boolean[][] {
  return grid.map((row, y) => row.map((dark, x) => dark !== where(x - 4, y - 4)));
}

it("다시 만들면 커밋된 파일과 같은 바이트다", () => {
  expect(made().equals(readFileSync(FILE))).toBe(true);
});

it("커밋된 파일을 읽으면 공개 주소가 나온다", () => {
  expect(homepage).toMatch(/^https:\/\/[\w.-]+\/[\w-]+\/$/);
  expect(read(cells(svg))).toBe(homepage);
});

it("33칸이고, 여백이 네 칸이고, 오류 정정 수준이 Q다", () => {
  const grid = cells(svg);
  const dark = grid.flatMap((row, y) => row.flatMap((on, x) => (on ? [{ x, y }] : [])));
  const [xs, ys] = [dark.map(({ x }) => x), dark.map(({ y }) => y)];
  expect([Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys), grid.length]).toEqual([4, 36, 4, 36, 41]);
  // 형식 정보의 앞 두 칸이 수준이다. Q(11)에 규격의 마스크(10)를 씌우면 01이다
  expect([grid[12]?.[4], grid[12]?.[5]]).toEqual([false, true]);
});

it("검정과 흰색뿐이고, 밖을 가리키는 것이 없다", () => {
  expect(new Set(svg.match(/#[0-9a-z]+\b/gi))).toEqual(new Set(["#fff", "#000"]));
  expect(svg).toContain("<title>Tool Call Guard 공개 사이트의 QR 코드</title>");
  expect(svg).not.toMatch(/href|url\(|<image|<script|<style|<use|<foreignObject|\son\w+=/i);
  expect(svg.match(/https?:[^"]*/g)).toEqual(["http://www.w3.org/2000/svg"]);
});

describe("테스트가 정말 읽고 있다", () => {
  it("칸 하나를 뒤집어도 읽힌다", () => {
    expect(read(flipped(cells(svg), (x, y) => x === 20 && y === 20))).toBe(homepage);
  });

  it("칸 여럿을 뒤집으면 그 주소가 나오지 않는다", () => {
    expect(() => read(flipped(cells(svg), (x, y) => x >= 9 && x < 24 && y >= 9 && y < 24))).toThrow();
  });

  it("한 글자 다른 주소로 만들면 그 주소가 나온다", () => {
    const other = homepage.replace("Guard", "Guerd");
    expect(other).not.toBe(homepage);
    expect(read(cells(made(other).toString("utf8")))).toBe(other);
  });
});

it("README에 같은 주소와 이 그림이 있다", () => {
  const readme = readFileSync(join(WEB, "../README.md"), "utf8");
  expect(readme.match(/https:\/\/[\w-]+\.github\.io[^\s)>"\]]*/g)).toEqual([homepage, `${homepage}demo/tool-call-guard-demo.mp4`, homepage]); // 맨 위, 시연 영상의 그림, 그 아래 문단
  expect(readme).toContain('src="docs/qr/site.svg"');
});
