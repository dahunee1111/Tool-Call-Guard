/** 시행의 단계를 화면의 줄로 묶는다 (docs/design-site.md 결정 8 보충). */
import type { Fold, Step, StepDecision, TrialOut, TrialSummary } from "../api/types.ts";
import type { At } from "./at.ts";

/** 쓰기 호출 하나의 단계들. 없는 단계는 그리지 않는다. */
export interface WriteCall {
  number: number;
  call?: At<Step>;
  decision?: At<Step>;
  sent?: At<Step>;
  result?: At<Step>;
}

export type Item = { at: At<Step> } & (
  | { kind: "message" | "call" | "result" }
  | { kind: "write"; write: WriteCall }
);
export type Entry = Item | { kind: "fold"; fold: At<Fold>; items: Item[] };

/** 단계를 차례로 줄로 만든다. 판정이나 차단이 있는 호출은 쓰기 호출이고, 단계 여럿이 탑승권 하나가 된다. */
export function itemsOf(steps: At<Step[]>): Item[] {
  const groups = new Map<string, At<Step>[]>();
  for (const at of steps.items()) {
    const id = at.value.call_id;
    if (id != null) groups.set(id, [...(groups.get(id) ?? []), at]);
  }
  const writes = new Map<string, WriteCall>();
  const items: Item[] = [];
  for (const at of steps.items()) {
    const { kind, call_id: id } = at.value;
    const group = id == null ? [at] : (groups.get(id) ?? []);
    if (group.some(({ value }) => value.kind === "gate_decision" || value.kind === "blocked_call" || value.kind === "block_message")) {
      const key = id ?? at.path;
      if (writes.has(key)) continue;
      const write = { number: writes.size + 1, ...partsOf(group) };
      writes.set(key, write);
      items.push({ kind: "write", at, write });
    } else if (kind === "user" || kind === "agent") items.push({ kind: "message", at });
    else if (kind === "tool_call") items.push({ kind: "call", at });
    else if (kind === "tool_result") items.push({ kind: "result", at });
    // replan은 그리지 않는다. 숫자 줄에만 있다
  }
  return items;
}

function partsOf(group: At<Step>[]): Omit<WriteCall, "number"> {
  const of = (...kinds: Step["kind"][]) => group.find(({ value }) => kinds.includes(value.kind));
  const [call, decision, sent, result] = [of("tool_call", "blocked_call"), of("gate_decision"), of("block_message"), of("tool_result")];
  return { ...(call && { call }), ...(decision && { decision }), ...(sent && { sent }), ...(result && { result }) };
}

/** 응답이 준 구간에 든 줄을 한데 접는다. 메시지를 세지 않는다. */
export function entriesOf(trial: At<TrialOut>): Entry[] {
  const folds = trial.get("folds").items();
  const entries: Entry[] = [];
  for (const item of itemsOf(trial.get("steps"))) {
    const index = item.at.value.message_index;
    const fold = folds.find(({ value }) => value.from_message <= index && index <= value.to_message);
    const last = entries.at(-1);
    if (fold === undefined) entries.push(item);
    else if (last?.kind === "fold" && last.fold.path === fold.path) last.items.push(item);
    else entries.push({ kind: "fold", fold, items: [item] });
  }
  return entries;
}

export interface Stamp {
  text: string;
  /** 게이트가 막았거나 막았을 호출만 빨강이다. */
  alarm: boolean;
  dashed: boolean;
}

/** 호출마다 하나인 도장. */
export function stampOf({ enforced, would_block, gates }: StepDecision): Stamp {
  if (enforced) return { text: "차단", alarm: true, dashed: false };
  if (would_block) return { text: "막았을 호출", alarm: true, dashed: true };
  if (gates.some(({ outcome }) => outcome === "undecidable")) return { text: "판정 불가", alarm: false, dashed: true };
  return { text: "통과", alarm: false, dashed: false };
}

/** 탑승권의 상태 줄. failed이면 뒤의 글이 굵고 그 아래에 오류 글이 온다. */
export function stateOf({ call, decision, result }: WriteCall): { before: string; outcome: string; failed: boolean } {
  const judged = decision?.value.decision;
  if (judged?.withheld === true) return { before: "", outcome: "같은 메시지의 다른 호출이 막혀 함께 전달하지 않았습니다.", failed: false };
  if (judged?.enforced === true || call?.value.kind === "blocked_call") return { before: "", outcome: "도구에 전달하지 않았습니다.", failed: false };
  const stamp = judged ? stampOf(judged).text : "";
  const before = { "막았을 호출": "기록만 하는 조건이라 막지 않았습니다.", "판정 불가": "게이트가 정하지 못해 막지 않았습니다." }[stamp] ?? "";
  if (result === undefined) return { before, outcome: "", failed: false };
  const failed = result.value.is_error === true;
  return { before, outcome: failed ? "도구가 오류를 돌려줬습니다." : "도구가 실행했습니다.", failed };
}

const OUTCOMES: Readonly<Record<string, string>> = { allow: "통과", block: "차단", undecidable: "판정 불가" };
export const outcomeName = (outcome: string) => (Object.hasOwn(OUTCOMES, outcome) ? (OUTCOMES[outcome] ?? outcome) : outcome);

/** 결과 줄. */
export function verdictOf({ passed, db, communicate }: Pick<TrialOut, "passed" | "db" | "communicate">): string {
  if (passed) return "과제 통과. 끝난 뒤의 예약 DB가 정답과 같습니다.";
  if (db === null) return "채점되지 않았습니다. 대화가 중간에 멈췄습니다.";
  const silent = communicate !== null && communicate < 1;
  if (db >= 1) return silent ? "과제 실패. 예약 DB는 정답과 같지만 사용자에게 알려야 할 값을 말하지 않았습니다." : "과제 실패.";
  if (silent) return "과제 실패. 끝난 뒤의 예약 DB가 정답과 다르고, 사용자에게 알려야 할 값도 말하지 않았습니다.";
  return "과제 실패. 끝난 뒤의 예약 DB가 정답과 다릅니다.";
}

/** 시행 고르기의 글. 기록만 한 실행에는 막은 수가 없고 막았을 수만 있다. */
export function trialOption({ trial, passed, counts }: TrialSummary): string {
  const stopped = counts.enforced > 0 ? `, 차단 ${String(counts.enforced)}번` : counts.would_block > 0 ? `, 막았을 호출 ${String(counts.would_block)}번` : "";
  return `시행 ${String(trial)} (${passed ? "통과" : "실패"}${stopped})`;
}
