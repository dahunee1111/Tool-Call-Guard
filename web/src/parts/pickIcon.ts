/** 응답에 없는 기호를 이름이나 id로 고른다 (docs/design-reference/README.md "그림 기호"). */
import type { IconName } from "./icons.ts";

const pick = (from: Readonly<Record<string, IconName>>, key: string | undefined) => (key !== undefined && Object.hasOwn(from, key) ? from[key] : undefined);

const TARGETS: Readonly<Record<string, IconName>> = {
  update_reservation_baggages: "baggageChange",
  update_reservation_flights: "flightChange",
  cancel_reservation: "cancellation",
  book_reservation: "booking",
};

/** 게이트가 보는 첫 도구의 기호. 모르는 도구면 없다. */
export const targetIcon = (tools: readonly string[]) => pick(TARGETS, tools[0]);
