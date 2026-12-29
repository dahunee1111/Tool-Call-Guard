/** 응답에 없는 기호를 이름이나 id로 고른다 (docs/design-reference/README.md "그림 기호"). */
import type { IconName } from "./icons.ts";

const pick = (from: Readonly<Record<string, IconName>>, key: string | undefined) => (key !== undefined && Object.hasOwn(from, key) ? from[key] : undefined);

const TARGETS: Readonly<Record<string, IconName>> = {
  update_reservation_baggages: "baggageChange",
  update_reservation_flights: "flightChange",
  cancel_reservation: "cancellation",
  book_reservation: "booking",
};

const LIMIT_GROUPS: Readonly<Record<string, IconName>> = { 실험: "experiment", 게이트: "guard", "분류와 기록": "document" };

const LIMITS: Readonly<Record<string, IconName>> = {
  no_effect_on_test: "passRate",
  recovery_on_dev_only: "recovery",
  few_tasks: "fewTasks",
  one_domain_one_model: "airline",
  builtin_agent_once: "agent",
  seven_sentences: "guard",
  undecided_calls: "undecided",
  uncovered_violations: "uncovered",
  failures_not_judged: "failures",
  classified_after_results: "classified",
  translated_by_ai: "language",
  recorded_not_live: "stored",
  test_set_searchable: "searchable",
};

/** 한계 묶음의 기호. 모르는 제목이면 없다. */
export const limitGroupIcon = (title: string) => pick(LIMIT_GROUPS, title);

/** 한계 항목의 기호. 모르는 id면 문서다. */
export const limitIcon = (id: string): IconName => pick(LIMITS, id) ?? "document";

/** 게이트가 보는 첫 도구의 기호. 모르는 도구면 없다. */
export const targetIcon = (tools: readonly string[]) => pick(TARGETS, tools[0]);
