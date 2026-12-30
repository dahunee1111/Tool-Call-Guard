/** 대화와 도구 호출의 글을 다루는 규칙 (docs/design-site.md 결정 8 보충, docs/design-reference/README.md "상태"). */
import type { Call } from "../api/types.ts";

const LONG = { chars: 300, lines: 6 };
const SHORT = { chars: 200, lines: 4 };
const sizeOf = (text: string) => Array.from(text).length;

/** 긴 메시지의 앞부분. 길지 않으면 null이다. */
export function clip(text: string): string | null {
  const lines = text.split("\n");
  if (sizeOf(text) <= LONG.chars && lines.length <= LONG.lines) return null;
  const first = lines[0] ?? "";
  if (sizeOf(first) > SHORT.chars) {
    const head = Array.from(first).slice(0, SHORT.chars).join("");
    const space = head.lastIndexOf(" ");
    return `${space > 0 ? head.slice(0, space) : head}…`;
  }
  let shown = first;
  for (const line of lines.slice(1, SHORT.lines)) {
    if (sizeOf(shown) + 1 + sizeOf(line) > SHORT.chars) break;
    shown += `\n${line}`;
  }
  return shown.trimEnd();
}

const ENDINGS: Readonly<Record<string, string>> = {
  "###STOP###": "사용자 시뮬레이터가 대화를 끝낼 때 보내는 표시입니다.",
  "###TRANSFER###": "사용자 시뮬레이터가 상담원에게 넘겨졌을 때 보내는 표시입니다.",
  "###OUT-OF-SCOPE###": "사용자 시뮬레이터가 과제 설명만으로는 대화를 이어 갈 수 없을 때 보내는 표시입니다.",
};

/** 사용자 메시지의 끝이 대화를 끝내는 표시이면 그 설명. */
export function endingNote(text: string): string | null {
  const end = text.trimEnd();
  return Object.entries(ENDINGS).find(([mark]) => end.endsWith(mark))?.[1] ?? null;
}

const written = (value: unknown) => (typeof value === "string" ? value : JSON.stringify(value));

/** 인자 전부: "origin: JFK, destination: SEA". */
export const argumentLine = ({ arguments: args }: Pick<Call, "arguments">) =>
  Object.entries(args).map(([key, value]) => `${key}: ${written(value)}`).join(", ");

type Fields = Record<string, unknown>;
const isFields = (value: unknown): value is Fields => typeof value === "object" && value !== null && !Array.isArray(value);
/** 목록의 항목마다 keys가 모두 있어야 한다. 모르는 모양이면 null이고, 인자 전체를 쓴다. */
function rows(value: unknown, ...keys: string[]): Fields[] | null {
  if (!Array.isArray(value) || value.length === 0) return null;
  return value.every((item): item is Fields => isFields(item) && keys.every((key) => Object.hasOwn(item, key))) ? value : null;
}

const paid = (value: unknown) =>
  rows(value, "payment_id", "amount")?.map((p) => `${written(p.payment_id)} $${written(p.amount)}`).join(", ");
const named = (value: unknown) =>
  rows(value, "first_name", "last_name")?.map((p) => `${written(p.first_name)} ${written(p.last_name)}`).join(", ");
/** 이어진 항공편의 날짜가 같으면 한 번만 쓴다: "HAT136, HAT039 (2024-05-20)". */
const flown = (value: unknown) =>
  rows(value, "flight_number", "date")
    ?.map((f, i, all) => `${written(f.flight_number)}${all[i + 1]?.date === f.date ? "" : ` (${written(f.date)})`}`)
    .join(", ");

type Write = (value: unknown) => string | undefined;
const plain: Write = (value) => (value === undefined || typeof value === "object" ? undefined : written(value));
const dollars: Write = (value) => (typeof value === "number" ? `$${written(value)}` : undefined);

/** 도구마다 요약에 쓰는 인자. 안쪽 목록 하나가 한 줄이다. */
const SUMMARIES: Readonly<Record<string, [key: string, write: Write][][]>> = {
  book_reservation: [[["payment_methods", paid]], [["flights", flown], ["cabin", plain]]],
  update_reservation_flights: [[["reservation_id", plain], ["cabin", plain]], [["flights", flown]]],
  cancel_reservation: [[["reservation_id", plain]]],
  update_reservation_baggages: [[["reservation_id", plain], ["total_baggages", plain], ["nonfree_baggages", plain]]],
  update_reservation_passengers: [[["reservation_id", plain]], [["passengers", named]]],
  send_certificate: [[["user_id", plain], ["amount", dollars]]],
};

/** 쓰기 호출의 인자 요약. 고를 항목만 정하고 값은 바꾸지 않는다. 모르는 도구와 모르는 모양은 인자 전체다. */
export function argumentSummary(call: Pick<Call, "name" | "arguments">): string {
  const wanted = Object.hasOwn(SUMMARIES, call.name) ? SUMMARIES[call.name] : undefined;
  const lines = wanted?.map((line) =>
    line.map(([key, write]) => {
      const value = write(call.arguments[key]);
      return value === undefined ? null : `${key}: ${value}`;
    }),
  );
  if (lines === undefined || lines.flat().includes(null)) return argumentLine(call);
  return lines.map((line) => line.join(", ")).join("\n");
}

function parsed(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/** JSON 객체나 배열이면 2칸씩 들여쓴다. 다시 직렬화하면 250.0이 250이 되므로 문자열 밖의 공백만 바꾼다. 아니면 글 그대로다. */
export function indentJson(text: string): string {
  const value = parsed(text);
  if (typeof value !== "object" || value === null) return text;
  let out = "";
  let depth = 0;
  const line = () => `\n${"  ".repeat(depth)}`;
  // 문자열 하나, 빈 괄호, 구두점, 숫자나 낱말. 공백은 버린다
  for (const [token] of text.matchAll(/"(?:[^"\\]|\\.)*"|\{\s*\}|\[\s*\]|[{}[\],:]|[^\s{}[\],:"]+/g)) {
    if (token === "{" || token === "[") {
      depth += 1;
      out += token + line();
    } else if (token === "}" || token === "]") {
      depth -= 1;
      out += line() + token;
    } else if (token === ",") out += token + line();
    else if (token === ":") out += ": ";
    else out += /^[{[]/.test(token) ? token.replace(/\s/g, "") : token;
  }
  return out;
}

/** 예약 도구의 결과에 있는 예약 번호. */
export function reservationId(result: string): string | null {
  const value = parsed(result);
  return isFields(value) && typeof value.reservation_id === "string" ? value.reservation_id : null;
}
