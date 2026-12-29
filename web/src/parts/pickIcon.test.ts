import { expect, it } from "vitest";
import { limitGroupIcon, limitIcon, targetIcon } from "./pickIcon.ts";

it("표에 없는 한계 항목은 문서 기호다", () => {
  expect(limitIcon("translated_by_ai")).toBe("language");
  for (const unknown of ["new_limit", "", "toString"]) expect(limitIcon(unknown)).toBe("document");
});

it("모르는 묶음과 도구에는 기호가 없다", () => {
  expect(limitGroupIcon("게이트")).toBe("guard");
  expect(limitGroupIcon("새 묶음")).toBeUndefined();
  expect(targetIcon(["cancel_reservation", "book_reservation"])).toBe("cancellation"); // 첫 도구로 고른다
  for (const tools of [[], ["send_certificate"], ["constructor"]]) expect(targetIcon(tools)).toBeUndefined();
});
