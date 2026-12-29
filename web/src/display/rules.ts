/** 응답의 값을 화면의 글자로 바꾸는 규칙 (docs/design-site.md "화면에서 계산하는 것"). 이 밖의 계산은 화면에서 하지 않는다. */
import type { Fact, Num, Text, TextNum } from "../api/types.ts";

const NONE = "해당 없음";
const SETTINGS: Readonly<Record<string, string>> = { disabled: "추론 끔", substring: "문자열 일치", percentile: "백분위" };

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

/** 하나면 "78줄", 이어지면 "143-147줄", 떨어지면 "110줄, 117줄". */
export function policyLines(lines: readonly number[]): string {
  const runs: [number, number][] = [];
  for (const line of lines) {
    const last = runs.at(-1);
    if (last?.[1] === line - 1) last[1] = line;
    else runs.push([line, line]);
  }
  return runs.map(([from, to]) => (from === to ? `${String(from)}줄` : `${String(from)}-${String(to)}줄`)).join(", ");
}

export const RULES = {
  /** 20,335 */
  count: numeric(whole),
  /** 84.7% */
  percent: numeric((value) => `${(value * 100).toFixed(1)}%`),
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
};
export type Rule = keyof typeof RULES;
export type Input<R extends Rule> = Parameters<(typeof RULES)[R]>[0];

export function show<R extends Rule>(rule: R, value: Input<R>): string {
  return (RULES[rule] as (value: Input<R>) => string)(value);
}
