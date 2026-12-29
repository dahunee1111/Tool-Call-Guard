/** 운영 화면의 글을 고르는 규칙 (docs/design-reference/README.md "최근 판정 표의 판정과 처리"). */
import type { ActivityItem, Approval } from "../api/types.ts";

const named = (value: unknown) => (typeof value === "string" || typeof value === "number" ? String(value) : "");

/** 대상: 예약 번호, 없으면 사용자 ID. 목록에 없는 도구의 인자는 해석하지 않는다. */
export function targetOf({ kind, arguments: args }: Pick<ActivityItem, "kind" | "arguments">): string {
  if (kind === "unknown_tool") return "목록에 없는 도구";
  return named(args.reservation_id) || named(args.user_id);
}

export interface Look {
  text: string;
  alarm: boolean;
  dashed: boolean;
}

const PASSED: Look = { text: "통과", alarm: false, dashed: false };
const BLOCKED: Look = { text: "차단", alarm: true, dashed: false };
const UNDECIDED: Look = { text: "판정 불가", alarm: false, dashed: true };
/** 승인을 받도록 정해 둔 도구다. 판정 불가인 게이트가 없다. */
const NEEDS_APPROVAL: Look = { text: "승인 필요", alarm: false, dashed: true };
export const EXPIRED: Look = { text: "만료", alarm: false, dashed: true };

/** 판정 칸의 딱지. */
export function verdictOf({ kind, verdict, gates }: Pick<ActivityItem, "kind" | "verdict" | "gates">): Look {
  if (kind !== "decision" || verdict === "block") return BLOCKED;
  if (verdict === "allow") return PASSED;
  return gates.some(({ outcome }) => outcome === "undecidable") ? UNDECIDED : NEEDS_APPROVAL;
}

/** 기다리는 호출의 도장. 응답의 gates는 판정 불가인 게이트뿐이다. */
export const waitingLook = ({ gates }: Pick<Approval, "gates">): Look => (gates.length > 0 ? UNDECIDED : NEEDS_APPROVAL);

/** 게이트 칸에 쓰는 게이트인지. 그 판정을 낸 게이트만 쓴다. */
export function isNamed({ kind, verdict }: Pick<ActivityItem, "kind" | "verdict">, outcome: string): boolean {
  if (kind !== "decision") return false;
  if (verdict === "allow") return true;
  return outcome === (verdict === "block" ? "block" : "undecidable");
}

const HANDLED: Readonly<Record<string, string>> = {
  "allow executed": "도구가 실행했습니다",
  "allow upstream_error": "도구가 오류를 돌려줬습니다",
  "block not_executed": "실행하지 않았습니다. 이유와 고치는 법을 돌려줬습니다",
  "needs_approval waiting": "승인을 기다립니다",
  "needs_approval executed": "승인 뒤 도구가 실행했습니다",
  "needs_approval upstream_error": "승인 뒤 도구가 오류를 돌려줬습니다",
  "needs_approval rejected": "거절해 실행하지 않았습니다",
  "needs_approval expired": "만료돼 실행하지 않았습니다",
  "needs_approval recheck_blocked": "승인했지만 다시 판정에서 막혀 실행하지 않았습니다",
  "unknown_tool not_executed": "모르는 도구라서 전달하지 않았습니다",
  "guard_error not_executed": "게이트 오류라서 전달하지 않았습니다",
};

/** 처리 칸. 표에 없는 값이면 값을 그대로 쓴다. */
export function handlingOf({ kind, verdict, outcome }: Pick<ActivityItem, "kind" | "verdict" | "outcome">): string {
  if (outcome === null) return "처리 결과가 기록되지 않았습니다";
  const row = `${kind === "decision" ? verdict : kind} ${outcome}`;
  return Object.hasOwn(HANDLED, row) ? (HANDLED[row] ?? outcome) : outcome;
}

/** 받은 때부터 흐른 시간(elapsed)을 뺀 남은 밀리초. 만료 시각과 지금은 둘 다 서버의 시계다. */
export const remainingOf = (expiresAt: string, serverNow: string, elapsed: number) => Date.parse(expiresAt) - Date.parse(serverNow) - elapsed;

/** 1분 42초, 42초, 0초. 남은 시간이 있으면 0초라고 쓰지 않는다. */
export function remainingText(ms: number): string {
  const seconds = Math.ceil(Math.max(0, ms) / 1000);
  const minutes = Math.floor(seconds / 60);
  return `${minutes > 0 ? `${String(minutes)}분 ` : ""}${String(seconds % 60)}초`;
}
