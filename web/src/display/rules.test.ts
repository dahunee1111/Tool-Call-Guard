import { describe, expect, it } from "vitest";
import type { Num, Text, TextNum } from "../api/types.ts";
import { At } from "./at.ts";
import { policyLines, show } from "./rules.ts";

const source = { file: "f.json", pointer: "/a" };
const num = (value: number | null, unit: Num["unit"] = "count"): Num => ({ value, unit, source });
const part = (value: number | null, format: TextNum["format"]): TextNum => ({ ...num(value), format });
const fact = (value: string) => ({ value, source });

it.each([
  [0.8466666666666666, "84.7%"],
  [0.8099999999999999, "81.0%"],
  [0.8789, "87.9%"], // 버리면 87.8
  [0, "0.0%"],
  [1, "100.0%"],
  [null, "해당 없음"],
])("비율 %s", (value, text) => {
  expect(show("percent", num(value))).toBe(text);
});

it.each([
  [0.01333333333333334, "+1.3"],
  [-0.026666666666666665, "-2.7"], // 버리면 -2.6
  [0.09999999999999999, "+10.0"],
  [0, "0.0"],
  [-0, "0.0"],
  [-2.7755575615628915e-18, "0.0"],
  [0.0004, "0.0"],
  [-0.0004, "0.0"],
  [0.0006, "+0.1"],
  [-0.0006, "-0.1"],
  [null, "해당 없음"],
])("차이 %s", (value, text) => {
  expect(show("points", num(value))).toBe(text);
});

it("신뢰 수준, 개수, 비용", () => {
  expect(show("confidence", num(0.95))).toBe("95%");
  expect(show("count", num(20335))).toBe("20,335");
  expect(show("count", 7)).toBe("7");
  expect(show("count", num(0))).toBe("0");
  expect(() => show("count", num(1.5))).toThrow("정수가 아니다");
  expect(show("dollars", num(60.7072756))).toBe("60.71달러");
  expect(show("dollars", num(1234.5))).toBe("1,234.50달러");
});

it("해시와 설정값", () => {
  expect(show("hash", fact("726bdde5193922b0"))).toBe("726bdde5");
  expect(["disabled", "substring", "percentile"].map((v) => show("setting", fact(v)))).toEqual(["추론 끔", "문자열 일치", "백분위"]);
  for (const unknown of ["enabled", "toString", ""]) expect(show("setting", fact(unknown))).toBe(unknown);
  expect(show("text", "E 가드")).toBe("E 가드");
});

it("정책 줄", () => {
  expect(policyLines([78])).toBe("78줄");
  expect(policyLines([143, 144, 145, 146, 147])).toBe("143-147줄");
  expect(policyLines([110, 117])).toBe("110줄, 117줄");
  expect(policyLines([110, 111, 117])).toBe("110-111줄, 117줄");
  expect(show("policyLine", 111)).toBe("111줄");
  const lines = (...all: number[]) => show("policyNumbers", all.map((line) => ({ line })));
  expect([lines(123), lines(110, 117), lines(143, 144, 145, 146, 147)]).toEqual(["123", "110, 117", "143-147"]);
});

it("도장", () => {
  expect([show("blocked", true), show("blocked", false), show("held", true), show("held", false)]).toEqual(["차단", "통과", "맞음", "틀림"]);
});

describe("문장", () => {
  const fill = (text: string, numbers: Text["numbers"]) => show("sentence", { text, numbers });

  it("자리마다 정해진 표기로 채운다", () => {
    const numbers = { n: part(20335, "int"), d: part(-0.04000000000000001, "pp_signed"), w: part(0.14, "pp_int"), c: part(100, "usd_int") };
    expect(fill("{n}개, {d}, {w}%p, {c}, 다시 {n}", numbers)).toBe("20,335개, -4.0, 14%p, $100, 다시 20,335");
    expect(fill("{z}", { z: part(-0, "pp_signed") })).toBe("0.0");
    expect(fill("{z}", { z: part(null, "int") })).toBe("해당 없음");
    expect(fill("자리가 없다", {})).toBe("자리가 없다");
  });

  it("맞지 않으면 던진다", () => {
    expect(() => fill("{a} {b}", { a: part(1, "int") })).toThrow("{b}");
    expect(() => fill("{toString}", {})).toThrow("{toString}");
    expect(() => fill("{a}", { a: part(1, "int"), b: part(2, "int") })).toThrow("쓰이지 않은 값이 있다 (b)");
    expect(() => fill("{w}", { w: part(-0.14, "pp_int") })).toThrow("부호");
  });
});

it("자리는 값과 포인터를 함께 준다", () => {
  const root = new At({ rows: [{ "a/b~c": 1 }, { "a/b~c": 2 }], gone: undefined });
  const second = root.get("rows").item(1).get("a/b~c");
  expect([second.value, second.path]).toEqual([2, "/rows/1/a~1b~0c"]);
  expect(root.get("rows").find("둘", (row) => row["a/b~c"] === 2).path).toBe("/rows/1");
  expect(() => root.get("rows").item(2)).toThrow("/rows/2");
  expect(() => root.get("rows").find("셋", () => false)).toThrow("셋");
  expect(() => root.get("gone")).toThrow("/gone");
});

it("구간의 양끝은 % 없이 소수 첫째 자리까지다", () => {
  expect([0.3833, 0.9987, 1, 0].map((value) => show("tenths", num(value, "ratio")))).toEqual(["38.3", "99.9", "100.0", "0.0"]);
});

it("빌드의 커밋은 앞 7자이고, 날짜는 한국 시간이다", () => {
  expect(show("commit", "35dd4e3f00000000000000000000000000000000")).toBe("35dd4e3");
  expect(["2026-12-29T14:59:59Z", "2026-12-29T15:00:00Z", "2026-12-31T15:00:00Z"].map((at) => show("koreanDate", at))).toEqual(["2026-12-29", "2026-12-30", "2027-01-01"]);
});
