/** 공개하는 시행을 모두 그려 본다. 기대값은 화면의 코드를 쓰지 않고 응답에서 다시 정한다. npm run snapshot 뒤에 돌린다. */
import { readFileSync } from "node:fs";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterAll, afterEach, expect, it } from "vitest";
import type { GateOutcome, RunsOut, Step, TrialOut } from "../../src/api/types.ts";
import { CLAIMS } from "../../src/claims.ts";
import { At } from "../../src/display/at.ts";
import { show, type Input, type Rule } from "../../src/display/rules.ts";
import { plainEndings } from "../support/tone.ts";
import { Translated } from "../../src/parts/Translated.tsx";
import { TrialRecord } from "../../src/screens/TrialRecord.tsx";

const read = (name: string): unknown => JSON.parse(readFileSync(`public/data/v1/report/${name}.json`, "utf8"));
const runs = read("runs") as RunsOut;
const all = runs.runs.flatMap((run, i) => run.trials.map((summary) => ({ run, i, summary, name: `${run.run} ${summary.task} ${String(summary.trial)}` })));

const tally = new Map<string, number>();
const count = (what: string, by = 1) => tally.set(what, (tally.get(what) ?? 0) + by);
afterEach(cleanup);
afterAll(() => {
  console.log([...tally].sort().map(([what, n]) => `${what}: ${String(n)}`).join("\n"));
});

const texts = (root: ParentNode, selector: string) => [...root.querySelectorAll(selector)].map((e) => e.textContent);
const resolve = (document: unknown, pointer: string) =>
  pointer.split("/").slice(1).reduce<unknown>((at, key) => (at as Record<string, unknown>)[key], document);

/** README의 도장과 상태 줄을 판정과 결과에서 다시 정한다. */
function expectedWrite(group: Step[]) {
  const decision = group.find((s) => s.kind === "gate_decision")?.decision;
  const result = group.find((s) => s.kind === "tool_result");
  const undecided = decision?.gates.some((g) => g.outcome === "undecidable") ?? false;
  const stamp = decision?.enforced ? "차단" : decision?.would_block ? "막았을 호출" : undecided ? "판정 불가" : "통과";
  const before = { 차단: "", "막았을 호출": "기록만 하는 조건이라 막지 않았습니다. ", "판정 불가": "게이트가 정하지 못해 막지 않았습니다. ", 통과: "" }[stamp];
  if (stamp === "차단") return { stamp, state: "도구에 전달하지 않았습니다." };
  if (result?.is_error) return { stamp, state: `${before}도구가 오류를 돌려줬습니다.${result.text ?? ""}` };
  const name = group.find((s) => s.kind === "tool_call")?.call?.name;
  const booked = name === "book_reservation" ? ` 예약 번호 ${(JSON.parse(result?.text ?? "") as { reservation_id: string }).reservation_id}.` : "";
  return { stamp, state: `${before}도구가 실행했습니다.${booked}` };
}

const VERDICTS = {
  passed: "과제 통과. 끝난 뒤의 예약 DB가 정답과 같습니다.",
  wrong: "과제 실패. 끝난 뒤의 예약 DB가 정답과 다릅니다.",
  wrongAndSilent: "과제 실패. 끝난 뒤의 예약 DB가 정답과 다르고, 사용자에게 알려야 할 값도 말하지 않았습니다.",
};

const noop = () => undefined;
const record = (trial: TrialOut, i: number, korean: boolean, onKorean: (korean: boolean) => void = noop) => (
  <TrialRecord trial={new At(trial, "/trial")} run={new At(runs.runs[i] as RunsOut["runs"][number], `/runs/runs/${String(i)}`)} korean={korean} onKorean={onKorean} />
);
const LANGUAGES = [["한국어", true], ["영어 원문", false]] as const;

/** README 상태 10의 언어 줄. */
const LANGUAGE_LINE = {
  conversation: ["대화를 한국어로 옮겨 보여 줍니다. AI가 옮긴 글이고 원문은 영어입니다.", "대화를 영어 원문 그대로 보여 줍니다."],
  gate_texts: ["게이트의 글을 한국어로 옮겨 보여 줍니다. AI가 옮긴 글이고 대화는 영어 원문 그대로입니다.", "모든 글을 영어 원문 그대로 보여 줍니다."],
  none: Array<string>(2).fill("이 시행의 대화는 영어 원문 그대로입니다. 한국어로 옮긴 것은 고른 기록 여섯 개입니다."),
};
/** 옮긴 글을 꾸민 뒤에 남는 글자. 화면의 코드와 다른 방법으로 다시 만든다. */
const decorated = (text: string) =>
  text.split("\n").map((line) => (line.trimStart().startsWith("- ") ? line.replace("- ", "• ") : line)).join("\n").replaceAll("**", "").replaceAll("`", "");
/** 줄이는 규칙(300자나 6줄을 넘으면 4줄, 200자 안쪽)을 따른 앞부분인지. */
const isLong = (text: string) => Array.from(text).length > 300 || text.split("\n").length > 6;

it("시행이 있다", () => {
  expect(all.length).toBeGreaterThan(2);
});

it.each(all.flatMap((one) => LANGUAGES.map(([language, korean]) => ({ ...one, language, korean }))))("$name $language", ({ run, i, summary, korean }) => {
  const trial = read(`runs/${run.run}/trials/${summary.task}/${String(summary.trial)}`) as TrialOut;
  const document_ = { runs, trial };
  const { container } = render(record(trial, i, korean));
  const { steps, folds, counts } = trial;

  // 기대하는 줄: 쓰기 호출은 그 호출의 첫 단계 자리에 탑승권 하나, 나머지는 메시지 번호가 붙은 줄 하나
  const judged = new Set(steps.filter((s) => s.kind === "gate_decision").map((s) => s.call_id));
  const writes = [...judged].map((id) => steps.filter((s) => s.call_id === id));
  const row = (step: Step) => {
    if (step.kind === "replan") return [];
    if (step.call_id == null || !judged.has(step.call_id)) return [`[${String(step.message_index)}]`];
    const index = writes.findIndex((group) => group[0] === step);
    return index < 0 ? [] : [`쓰기${String(index + 1)}`];
  };
  const foldOf = (step: Step) => folds.find((f) => f.from_message <= step.message_index && step.message_index <= f.to_message);
  const rowsNow = () =>
    [...container.querySelectorAll('[data-part="line"], [data-part="write"]')].map((e) =>
      e.getAttribute("data-part") === "write" ? (e.firstElementChild?.firstElementChild?.textContent ?? "") : (e.querySelector('[data-as="messageNumber"]')?.textContent ?? ""),
    );

  // 접힌 채로: 구간 밖의 줄이 차례로 있고, 구간 밖의 메시지는 빠짐없이 줄이나 탑승권에 들어 있다
  const outside = steps.filter((s) => foldOf(s) === undefined);
  expect(rowsNow()).toEqual(outside.flatMap(row));
  const covered = new Set(outside.filter((s) => s.kind !== "replan").map((s) => s.message_index));
  const messages = Array.from({ length: counts.messages }, (_, n) => n).filter((n) => !folds.some((f) => f.from_message <= n && n <= f.to_message));
  expect([...covered]).toEqual(messages);
  if (counts.write_calls === 0) expect(folds).toEqual([]);
  expect(container.textContent.includes("접어 둔 구간도 없습니다")).toBe(counts.write_calls === 0);
  count("줄여 보인 글 (접힌 채로)", texts(container, "button").filter((t) => t === "전체 보기").length);

  const buttons = [...container.querySelectorAll("button")].filter((b) => b.textContent.includes("펼치기"));
  expect(buttons.map((b) => b.textContent)).toEqual(folds.map((f) => `${f.name} 펼치기 (메시지 ${String(f.messages)}개, 도구 호출 ${String(f.tool_calls)}번)`));
  buttons.forEach((b) => fireEvent.click(b));
  expect(rowsNow()).toEqual(steps.flatMap(row));
  for (const [n, opened] of container.querySelectorAll('[data-part="opened"]').entries()) {
    const inside = steps.filter((s) => foldOf(s) === folds[n]);
    expect(texts(opened, '[data-as="messageNumber"]')).toEqual(inside.flatMap(row));
    expect(new Set(inside.map((s) => s.message_index)).size).toBe(folds[n]?.messages);
    expect(inside.filter((s) => s.kind === "tool_call").length).toBe(folds[n]?.tool_calls);
  }
  count("접힌 구간", folds.length);
  count("줄여 보인 글 (구간을 편 뒤)", texts(container, "button").filter((t) => t === "전체 보기").length);

  // 탑승권
  const expected = writes.map(expectedWrite);
  expect(writes.length).toBe(counts.write_calls);
  expect(texts(container, '[data-as="stamp"]')).toEqual(expected.map((w) => w.stamp));
  expect(texts(container, '[data-part="state"]')).toEqual(expected.map((w) => w.state));
  expected.forEach(({ stamp }) => count(`도장 ${stamp}`));
  const of = (stamp: string) => expected.filter((w) => w.stamp === stamp).length;
  expect([of("차단"), of("막았을 호출"), of("차단") + of("막았을 호출")]).toEqual([counts.enforced, counts.would_block - counts.enforced, counts.would_block]);
  expect(steps.filter((s) => s.decision?.gates.some((g) => g.outcome === "undecidable")).length).toBe(counts.undecidable);
  expect(steps.filter((s) => s.kind === "replan").length).toBe(counts.replans);

  // 게이트의 글: 보낸 것은 글자까지 같고, 보내지 않은 것은 흰 탑승권에만 있다
  const messages_ = steps.filter((s) => s.kind === "block_message");
  const sent = messages_.map((s) => (korean ? decorated(s.text_ko ?? "") : s.text));
  expect(texts(container, '[data-part="sent"] [data-at]:not([data-as="policyLines"])')).toEqual(sent);
  const labels = korean ? /\*\*(이유|고치는 법)\*\*/g : /Reason:|How to fix:/g;
  expect(texts(container, '[data-part="sent"] b').length).toBe(messages_.reduce((n, s) => n + ((korean ? s.text_ko : s.text)?.match(labels)?.length ?? 0), 0));
  const kept = trial.feedback_level === "with_hint" ? 0 : counts.would_block;
  expect(container.querySelectorAll('[data-part="kept"]').length).toBe(kept);
  const blocking = kept === 0 ? [] : steps.flatMap((s) => (s.decision?.would_block ? s.decision.gates.filter((g) => g.outcome === "block") : []));
  const keptTexts = (g: GateOutcome) => (korean ? [g.reason_ko, g.hint_ko].map((t) => t && decorated(t)) : [g.reason, g.hint]).filter((t) => t != null);
  expect(texts(container, '[data-part="kept"] [data-at]:not([data-as="policyLines"])')).toEqual(blocking.flatMap(keptTexts));

  // 어느 언어의 글인지 말하는 문장이 보이는 글과 같다
  const feet = texts(container, '[data-part="sent"], [data-part="kept"]').join("");
  const told = (words: string) => feet.split(words).length - 1;
  expect([told("에이전트에게 돌려준 글을 한국어로 옮겼습니다."), told("에이전트에게 돌려준 글 그대로입니다.")]).toEqual(korean ? [sent.length, 0] : [0, sent.length]);
  expect([told("판정 기록에만 남은 글을 한국어로 옮겼습니다."), told("판정 기록에만 남은 글입니다.")]).toEqual(korean ? [kept, 0] : [0, kept]);
  expect(texts(container, '[data-part="language"] p')).toEqual([LANGUAGE_LINE[trial.translated][korean ? 0 : 1]]);
  expect([...container.querySelectorAll("button[aria-pressed]")].map((b) => [b.textContent, b.getAttribute("aria-pressed")])).toEqual(
    trial.translated === "none" ? [] : LANGUAGES.map(([name, value]) => [name, String(value === korean)]),
  );

  // 정하지 못한 이유는 고른 언어로만 쓴다
  const unsure = steps.flatMap((s) => s.decision?.gates.filter((g) => g.undecidable_reason !== null) ?? []);
  for (const g of unsure) {
    const [shown, hidden] = korean ? [g.undecidable_reason_ko, g.undecidable_reason] : [g.undecidable_reason, g.undecidable_reason_ko];
    expect(container.textContent).toContain(shown);
    if (hidden) expect(container.textContent).not.toContain(hidden);
  }
  count("게이트 안내", sent.length);
  count("게이트 기록", kept);

  // 숫자 줄과 결과 줄
  const guarded = trial.mode === "enforce";
  expect([...container.querySelectorAll("dl > div")].map((d) => `${d.querySelector("dt")?.textContent ?? ""} ${d.querySelector("dd")?.textContent ?? ""}`)).toEqual([
    `메시지 ${String(counts.messages)}`,
    `쓰기 호출 ${String(counts.write_calls)}`,
    ...(guarded ? [`차단 ${String(counts.enforced)}`, `다시 계획 ${String(counts.replans)}`] : [`막았을 호출 ${String(counts.would_block)}`]),
    ...(counts.undecidable > 0 ? [`판정 불가 ${String(counts.undecidable)}`] : []),
    `걸린 시간 ${counts.duration_s.toFixed(1)}초`,
  ]);
  const verdict = trial.passed ? VERDICTS.passed : trial.communicate === 0 ? VERDICTS.wrongAndSilent : VERDICTS.wrong;
  const failure = trial.failure_type ? `실패 유형: ${trial.failure_type.label}. 결과를 본 뒤에 대화를 읽어 나눈 것입니다.` : "";
  expect(texts(container, '[data-part="verdict"]')).toEqual([`결과${verdict}${failure}`]);
  expect([trial.db, trial.failure_type === null]).toEqual(trial.passed ? [1, true] : [0, false]);
  count(`결과 줄: ${verdict}`);

  // 원문을 모두 펴도 표시가 붙은 글은 응답과 같고, 인자는 다시 써도 글자가 바뀌지 않는다
  for (const button of container.querySelectorAll('button[aria-expanded="false"]')) fireEvent.click(button);
  for (const mark of container.querySelectorAll("[data-at]")) {
    const at = mark.getAttribute("data-at") ?? "";
    expect(mark.textContent, at).toBe(show(mark.getAttribute("data-as") as Rule, resolve(document_, at) as Input<Rule>));
  }
  // 대화: 옮긴 글이 있으면 그것을 꾸며서, 없거나 원문을 골랐으면 원문을 한 글자도 바꾸지 않고 쓴다
  const spoken = steps.filter((s) => s.kind === "user" || s.kind === "agent");
  for (const step of spoken) {
    const shownText = (korean ? step.text_ko : null) ?? step.text ?? "";
    const isKorean = korean && step.text_ko != null;
    const where = `/trial/steps/${String(steps.indexOf(step))}/${isKorean ? "text_ko" : "text"}`;
    const mark = container.querySelector(`[data-part="line"] [data-at="${where}"]`);
    expect(mark?.textContent, where).toBe(isKorean ? decorated(shownText) : shownText);
    expect(mark?.closest("[lang]")?.getAttribute("lang") ?? "ko").toBe(isKorean ? "ko" : "en");
    const toggle = mark?.closest('[data-part="line"]')?.querySelector("button");
    expect(toggle?.textContent).toBe(isLong(shownText) ? "접기" : undefined);
  }
  if (korean) count(`translated ${trial.translated}`);
  if (!korean) expect(container.querySelector('[data-at$="_ko"]')).toBeNull();

  const squeezed = (json: string) => json.replace(/("(?:[^"\\]|\\.)*")|\s+/g, "$1");
  expect(texts(container, '[data-as="argumentJson"]').map(squeezed)).toEqual(writes.map((group) => JSON.stringify(group.find((s) => s.call)?.call?.arguments)));
  for (const [n, raw] of container.querySelectorAll('[data-as="resultJson"]').entries()) {
    const text = writes.filter((group) => group.some((s) => s.kind === "tool_result"))[n]?.find((s) => s.kind === "tool_result")?.text ?? "";
    if (text.startsWith("{")) expect(squeezed(raw.textContent)).toBe(squeezed(text));
    else expect(raw.textContent).toBe(text);
  }
  const summaries = texts(container, '[data-as="argumentSummary"]');
  writes.forEach((group, n) => {
    const args = JSON.stringify(group.find((s) => s.call)?.call?.arguments);
    for (const value of (summaries[n] ?? "").split(/[\s,()$]+|\w+: /).filter(Boolean)) expect(args).toContain(value);
  });
  expect(plainEndings(container.textContent)).toEqual([]); // 합니다체
  expect(container.textContent).not.toMatch(/undefined|\[object Object\]/);
  // 원문의 null(결과의 "status": null 등)은 응답의 글자다. 표시가 없는 글에는 없어야 한다
  container.querySelectorAll("[data-at]").forEach((e) => {
    e.remove();
  });
  expect(container.textContent).not.toContain("null");
});

const trials = all.map((one) => ({ ...one, trial: read(`runs/${one.run.run}/trials/${one.summary.task}/${String(one.summary.trial)}`) as TrialOut }));

it("대화를 옮긴 시행은 고른 기록 여섯 개다", () => {
  const key = (run: string, task: string, trial: number) => `${run} ${task} ${String(trial)}`;
  const translated = trials.filter(({ trial }) => trial.translated === "conversation").map(({ name }) => name);
  expect(translated.sort()).toEqual(runs.featured.map(({ ref }) => key(ref.run, ref.task, ref.trial)).sort());
  expect(translated.length).toBe(6);
  expect([CLAIMS["featured-translated"].places, CLAIMS["only-featured-translated"].places]).toEqual([["고른 기록 여섯 개는 한국어로 옮겨 두었습니다."], ["한국어로 옮긴 것은 고른 기록 여섯 개입니다."]]);
  // 옮긴 시행의 대화에는 옮기지 않은 메시지가 없다
  for (const { trial } of trials) {
    const said = trial.steps.filter((s) => s.kind === "user" || s.kind === "agent");
    expect(said.filter((s) => s.text_ko != null).length).toBe(trial.translated === "conversation" ? said.length : 0);
  }
});

it("게이트의 글만 옮긴 시행은 단추를 눌러도 대화가 바뀌지 않는다", () => {
  for (const { trial, i } of trials.filter(({ trial }) => trial.translated === "gate_texts")) {
    const [korean, english] = LANGUAGES.map(([, value]) => texts(render(record(trial, i, value)).container, '[data-part="line"]'));
    expect(korean).toEqual(english);
    cleanup();
  }
});

it("단추를 누르면 고른 언어를 알린다", () => {
  const { trial, i } = trials.find((one) => one.trial.translated === "conversation") as (typeof trials)[number];
  const asked: boolean[] = [];
  const { getByRole } = render(record(trial, i, true, (value) => asked.push(value)));
  fireEvent.click(getByRole("button", { name: "영어 원문" }));
  fireEvent.click(getByRole("button", { name: "한국어" }));
  expect(asked).toEqual([false, true]);
});

it("옮긴 글마다 꾸밈 기호가 남지 않고, 굵게와 고정폭과 목록이 제자리에 있다", () => {
  const seen = new Set<string>();
  for (const { trial } of trials) {
    const all_ = trial.steps.flatMap((s) => [s.text_ko, ...(s.decision?.gates ?? []).flatMap((g) => [g.reason_ko, g.hint_ko])]).filter((t) => t != null);
    for (const text of all_.filter((t) => !seen.has(t))) {
      seen.add(text);
      const { container } = render(<Translated at={new At(text, "/x")} as="korean" />);
      expect(container.textContent).toBe(decorated(text));
      expect(container.textContent).not.toMatch(/\*\*|`|^\s*- /m);
      expect(texts(container, "b").join("")).toBe([...text.matchAll(/\*\*(.+?)\*\*/gs)].map(([, bold]) => decorated(bold ?? "")).join(""));
      expect(texts(container, "code")).toEqual([...text.matchAll(/`(.+?)`/g)].map(([, code]) => code));
      expect(container.textContent.match(/^\s*\d+\. /gm)).toEqual(text.match(/^\s*\d+\. /gm));
      cleanup();
    }
  }
  count("서로 다른 옮긴 글", seen.size);
  expect(seen.size).toBeGreaterThan(6);
});

it("인자의 숫자는 다시 써도 글자가 바뀌지 않는다", () => {
  for (const { run, summary } of all) {
    const text = readFileSync(`public/data/v1/report/runs/${run.run}/trials/${summary.task}/${String(summary.trial)}.json`, "utf8");
    for (const [, start] of [...text.matchAll(/"arguments":\s*/g)].map((m) => [m, m.index + m[0].length] as const)) {
      // 문자열 밖의 괄호를 세어 인자 객체의 끝을 찾는다
      let [depth, end] = [0, start];
      for (const m of text.slice(start).matchAll(/"(?:[^"\\]|\\.)*"|[{}]/g)) {
        depth += m[0] === "{" ? 1 : m[0] === "}" ? -1 : 0;
        end = start + m.index + 1;
        if (depth === 0) break;
      }
      const raw = text.slice(start, end);
      expect(JSON.stringify(JSON.parse(raw))).toBe(raw);
    }
  }
});

it("고른 기록 과제 20 시행 12에서 줄여 보이는 메시지는 시안과 같다", () => {
  const trial = read("runs/d25_focus_E/trials/20/12") as TrialOut;
  const { container } = render(record(trial, runs.runs.findIndex((r) => r.run === "d25_focus_E"), false));
  const lines = [...container.querySelectorAll('[data-part="line"]')];
  expect(lines.length).toBe(11);
  const short = lines.filter((l) => l.querySelector("button"));
  expect(short.map((l) => [l.querySelector('[data-as="messageNumber"]')?.textContent, l.querySelector('[data-as="clipped"]')?.textContent])).toEqual([
    ["[18]", "Before booking, here are the details and the cost.\n\n**Flight (one way, May 20, 2024, economy):**\n- HAT136: JFK → ATL, departs 7:00 PM, arrives 9:30 PM"],
    ["[20]", "I can't book with both certificates. Each reservation can use at most one travel certificate.\n\nYour options for this booking are:"],
    ["[22]", "Here's the updated payment plan for confirmation:\n\n- **Certificate_7504069:** $250\n- **Visa ending 7447 (credit_card_4421486):** $5"],
    ["[26]", "Your flight is booked. Reservation number: **HATHAT**\n\n- **Route:** JFK → ATL → SEA, one way, May 20, 2024"],
  ]);
});
