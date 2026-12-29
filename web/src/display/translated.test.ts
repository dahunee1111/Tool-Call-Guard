import { expect, it } from "vitest";
import { clip } from "./messages.ts";
import { paragraphsOf, piecesOf, plainOf } from "./translated.ts";

const piece = (text: string, ...looks: ("bold" | "code")[]) => ({ text, bold: looks.includes("bold"), code: looks.includes("code") });

it("굵게와 고정폭을 조각으로 나누고 기호를 뺀다", () => {
  expect(piecesOf("**이유** 증서 2장(`certificate_1`)")).toEqual([piece("이유", "bold"), piece(" 증서 2장("), piece("certificate_1", "code"), piece(")")]);
  expect(piecesOf("**`a_b`를** 쓴다")).toEqual([piece("a_b", "bold", "code"), piece("를", "bold"), piece(" 쓴다")]);
});

it("줄 머리의 '- '만 목록 기호다. 들여 쓴 것도 바꾸고, 번호와 줄 안의 것은 글자로 남는다", () => {
  expect(plainOf("- 하나\n  - 둘\n1. 셋 - 넷\n-다섯\n-1")).toBe("• 하나\n  • 둘\n1. 셋 - 넷\n-다섯\n-1");
  expect(plainOf("- **편명:** HAT136")).toBe("• 편명: HAT136");
  expect(plainOf("# 제목 *기울임* | 표 | ###STOP###")).toBe("# 제목 *기울임* | 표 | ###STOP###");
});

it("짝이 없는 기호는 끝에서 닫힌다", () => {
  expect(piecesOf("앞 **굵게")).toEqual([piece("앞 "), piece("굵게", "bold")]);
  expect(piecesOf("앞 `고정폭")).toEqual([piece("앞 "), piece("고정폭", "code")]);
  // 꾸밈 기호도 글자로 세어 자르고, 그 뒤에 꾸민다
  const long = `**${"가나다라 ".repeat(70)}**`;
  const short = clip(long) ?? "";
  expect(Array.from(short).length).toBeLessThanOrEqual(201);
  expect(piecesOf(short).every(({ bold }) => bold)).toBe(true);
  expect(plainOf(short)).toMatch(/^가나다라.*…$/);
});

it("문단은 빈 줄로 나눈다", () => {
  expect(paragraphsOf("하나\n둘\n\n셋")).toEqual(["하나\n둘", "셋"]);
});
