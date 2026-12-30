/** 운영 화면을 실제 서버에 붙여 보는 테스트들이 함께 쓰는 것. */
import type { Page } from "@playwright/test";

/** 운영 키를 넣고 들어간다. fill은 실패하면 값을 로그에 쓴다. 키는 브라우저 안에서 넣는다. */
export async function enter(page: Page, key: string) {
  await page.getByLabel("운영 키", { exact: true }).evaluate((input, key) => {
    (input as HTMLInputElement).value = key;
  }, key);
  await page.getByRole("button", { name: "들어가기" }).click();
}

/** 표의 줄마다 보이는 글. 게이트가 여럿이면 줄이 바뀐다. */
export const cellsOf = (page: Page) => page.locator("main table tbody tr").evaluateAll((rows) => rows.map((row) => [...row.children].map((cell) => (cell as HTMLElement).innerText.trim())));

const flights = "update_reservation_flights";
/** 첫째를 승인하고 둘째를 거절한 뒤의 최근 판정. docs/design-reference/README.md의 시연 순서다. */
export const DEMO_ROWS = [
  [flights, "M20IZO", "통과", "basic_economy_no_flight_change\nno_cabin_change_after_flown", "도구가 실행했습니다"],
  ["cancel_reservation", "NQNU5R", "차단", "cancel_no_flown_segment", "실행하지 않았습니다. 이유와 고치는 법을 돌려줬습니다"],
  ["cancel_reservation", "Z7GOZK", "판정 불가", "cancel_eligibility", "승인 뒤 도구가 실행했습니다"],
  [flights, "DF89BM", "판정 불가", "basic_economy_no_flight_change", "거절해 실행하지 않았습니다"],
  ["delete_user_account", "목록에 없는 도구", "차단", "", "모르는 도구라서 전달하지 않았습니다"],
];
