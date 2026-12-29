/** 응답의 값을 화면의 글자로 바꾸는 규칙 (docs/design-site.md "화면에서 계산하는 것"). 이 밖의 계산은 화면에서 하지 않는다. */
import type { Call, Fact, GatesOut, Num, RunTrials, StepDecision, Text, TextNum } from "../api/types.ts";
import { argumentLine, argumentSummary, clip, indentJson, reservationId } from "./messages.ts";
import { outcomeName, stampOf, trialOption, verdictOf } from "./steps.ts";
import { plainOf } from "./translated.ts";

const NONE = "해당 없음";
const SETTINGS: Readonly<Record<string, string>> = { disabled: "추론 끔", substring: "문자열 일치", percentile: "백분위" };
const SPLITS = { dev: "개발 집합", focus: "집중 실험", test: "시험 집합" };

const grouped = (value: number) => value.toLocaleString("en-US", { maximumFractionDigits: 0 });
const cents = (value: number) => value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** 100을 곱해 소수 첫째 자리와 부호. 반올림해서 0이면 부호가 없다 (-0.0, -2.8e-18). */
function signedPoints(value: number): string {
  const size = Math.abs(value * 100).toFixed(1);
  if (size === "0.0") return size;
  return `${value < 0 ? "-" : "+"}${size}`;
}

function whole(value: number): string {
  if (!Number.isInteger(value)) throw new Error(`개수가 정수가 아니다: ${String(value)}`);
  return grouped(value);
}

function unsignedPoints(value: number): string {
  if (value < 0) throw new Error(`부호 없이 쓸 수 없는 값이다: ${String(value)}`);
  return grouped(Math.round(value * 100));
}

const numeric = (write: (value: number) => string) => (of: Num | number) => {
  const value = typeof of === "number" ? of : of.value;
  return value === null ? NONE : write(value);
};
const written = (write: (value: string) => string) => (of: Fact | string) => write(typeof of === "string" ? of : of.value);

const FORMATS: Record<TextNum["format"], (of: TextNum) => string> = {
  int: numeric(whole),
  pp_signed: numeric(signedPoints),
  pp_int: numeric(unsignedPoints),
  usd_int: numeric((value) => `$${grouped(value)}`),
};

/** 문장의 {이름} 자리를 numbers로 채운다. 빠진 이름이나 남는 이름이 있으면 던진다. */
function sentence({ text, numbers }: Text): string {
  const used = new Set<string>();
  const filled = text.replace(/\{([^{}]*)\}/g, (_, name: string) => {
    const number = Object.hasOwn(numbers, name) ? numbers[name] : undefined;
    if (number === undefined) throw new Error(`문장의 자리 {${name}}에 넣을 값이 없다: ${text}`);
    used.add(name);
    return FORMATS[number.format](number);
  });
  const left = Object.keys(numbers).filter((name) => !used.has(name));
  if (left.length > 0) throw new Error(`문장에 쓰이지 않은 값이 있다 (${left.join(", ")}): ${text}`);
  return filled;
}

/** 이어진 줄을 묶는다: 하나면 "78", 이어지면 "143-147", 떨어지면 "110"과 "117". */
function lineRanges(lines: readonly number[]): string[] {
  const runs: [number, number][] = [];
  for (const line of lines) {
    const last = runs.at(-1);
    if (last?.[1] === line - 1) last[1] = line;
    else runs.push([line, line]);
  }
  return runs.map(([from, to]) => (from === to ? String(from) : `${String(from)}-${String(to)}`));
}

/** 하나면 "78줄", 이어지면 "143-147줄", 떨어지면 "110줄, 117줄". */
export const policyLines = (lines: readonly number[]) => lineRanges(lines).map((range) => `${range}줄`).join(", ");

const KST_AHEAD = 9 * 60 * 60 * 1000;

export const RULES = {
  // 빌드의 정보 (결과가 아니다). 함께 배포한 data/build-info.json의 값이다
  /** 35dd4e3 */
  commit: (commit: string) => commit.slice(0, 7),
  /** UTC 시각의 한국 날짜: 2026-12-29 */
  koreanDate: (at: string) => new Date(Date.parse(at) + KST_AHEAD).toISOString().slice(0, 10),

  /** 20,335 */
  count: numeric(whole),
  /** 84.7% */
  percent: numeric((value) => `${(value * 100).toFixed(1)}%`),
  /** 64.7. 구간의 양끝처럼 옆에 단위가 있을 때 */
  tenths: numeric((value) => (value * 100).toFixed(1)),
  /** +1.3 */
  points: numeric(signedPoints),
  /** 95% */
  confidence: numeric((value) => `${grouped(value * 100)}%`),
  /** 60.71달러 */
  dollars: numeric((value) => `${cents(value)}달러`),
  policyLine: (line: number) => policyLines([line]),
  hash: written((value) => value.slice(0, 8)),
  setting: written((value) => (Object.hasOwn(SETTINGS, value) ? (SETTINGS[value] ?? value) : value)),
  text: written((value) => value),
  sentence,
  /** 도장: 미리 적은 예상 */
  held: (held: boolean) => (held ? "맞음" : "틀림"),
  /** 도장: 호출의 판정 */
  blocked: (blocked: boolean) => (blocked ? "차단" : "통과"),

  // 실행 기록. 규칙은 messages.ts와 steps.ts에 있다
  /** 35.7초 */
  seconds: (value: number) => `${value.toFixed(1)}초`,
  /** [17] */
  messageNumber: (index: number) => `[${String(index)}]`,
  split: (split: RunTrials["split"]) => SPLITS[split],
  taskName: (task: string) => `과제 ${task}`,
  trialOption,
  /** 시험 집합 실행들의 시행 목록의 길이를 더한 수. 응답의 한 자리가 아니라 목록을 센다. */
  testTrials: (runs: RunTrials[]) => grouped(runs.reduce((n, run) => n + (run.split === "test" ? run.trials.length : 0), 0)),
  /** 시행의 도장 */
  passed: (passed: boolean) => (passed ? "과제 통과" : "과제 실패"),
  verdict: verdictOf,
  /** 긴 글의 앞부분 */
  clipped: (text: string) => clip(text) ?? text,
  /** 옮긴 글. 꾸밈 기호는 모양이 된다 */
  korean: plainOf,
  koreanClipped: (text: string) => plainOf(clip(text) ?? text),
  argumentLine,
  argumentLineClipped: (call: Call) => clip(argumentLine(call)) ?? argumentLine(call),
  argumentSummary,
  argumentJson: (call: Call) => JSON.stringify(call.arguments, null, 2),
  resultJson: indentJson,
  reservationId: (result: string) => reservationId(result) ?? "",
  policyLines,
  /** 게이트 표의 "정책 줄" 칸. 머리행이 "줄"을 말하므로 번호만 쓴다: 110, 117 */
  policyNumbers: (policy: { line: number }[]) => lineRanges(policy.map(({ line }) => line)).join(", "),
  /** 차단이 한 번도 나오지 않은 게이트의 수. 응답의 한 자리가 아니라 게이트의 수에서 차단이 나온 게이트의 수를 뺀다. */
  gatesWithoutBlocks: ({ gates, scope }: GatesOut) => numeric((blocking) => whole(gates.length - blocking))(scope.blocking_gates),
  stamp: (decision: StepDecision) => stampOf(decision).text,
  outcome: outcomeName,
  /** 기록만 한 실행의 차단 */
  outcomeRecorded: (outcome: string) => (outcome === "block" ? "차단 (기록만)" : outcomeName(outcome)),
};
export type Rule = keyof typeof RULES;
export type Input<R extends Rule> = Parameters<(typeof RULES)[R]>[0];

export function show<R extends Rule>(rule: R, value: Input<R>): string {
  return (RULES[rule] as (value: Input<R>) => string)(value);
}
