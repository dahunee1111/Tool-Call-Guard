import { describe, expect, it } from "vitest";
import type { Call } from "../api/types.ts";
import { argumentLine, argumentSummary, clip, endingNote, indentJson, reservationId } from "./messages.ts";

const call = (name: string, args: Record<string, unknown>): Call => ({ id: "x", name, arguments: args });

describe("긴 메시지", () => {
  it("300자와 6줄까지는 그대로다", () => {
    expect(clip("a".repeat(300))).toBeNull();
    expect(clip("a".repeat(301))).not.toBeNull();
    expect(clip("1\n\n3\n4\n5\n6")).toBeNull();
    expect(clip("1\n\n3\n4\n5\n6\n7")).toBe("1\n\n3\n4");
  });

  it("글자는 이모지 하나를 하나로 센다", () => {
    expect(clip("✈️".repeat(1) + "😀".repeat(298))).toBeNull();
    expect(clip("😀".repeat(301))).toBe(`${"😀".repeat(200)}…`);
  });

  it("줄바꿈을 넣어 200자까지, 끝의 빈 줄은 뺀다", () => {
    const rest = "z".repeat(300);
    expect(clip(`${"a".repeat(99)}\n${"b".repeat(100)}\n${rest}`)).toBe(`${"a".repeat(99)}\n${"b".repeat(100)}`); // 딱 200자
    expect(clip(`${"a".repeat(100)}\n${"b".repeat(100)}\n${rest}`)).toBe("a".repeat(100)); // 201자
    expect(clip(`a\n\n${rest}`)).toBe("a");
  });

  it("첫 줄이 200자를 넘으면 200자 안의 마지막 빈칸에서 자른다", () => {
    expect(clip(`${"a".repeat(150)} ${"b".repeat(48)} ${"c".repeat(200)}`)).toBe(`${"a".repeat(150)} ${"b".repeat(48)}…`); // 빈칸이 200번째 글자
    expect(clip(`${"a".repeat(150)} ${"b".repeat(49)} ${"c".repeat(200)}`)).toBe(`${"a".repeat(150)}…`);
    expect(clip("a".repeat(200) + `\n${"b".repeat(200)}`)).toBe("a".repeat(200)); // 200자는 넘지 않는다
  });
});

it("대화를 끝내는 표시는 메시지의 끝에서만 찾는다", () => {
  expect(endingNote("###STOP###")).toContain("대화를 끝낼 때");
  expect(endingNote("Bye.\n\n###TRANSFER### \n")).toContain("상담원에게 넘겨졌을 때");
  expect(endingNote("No.\n\n###OUT-OF-SCOPE###")).toContain("이어 갈 수 없을 때");
  expect(endingNote("Thanks, bye.")).toBeNull();
  expect(endingNote("###STOP### and more")).toBeNull();
});

it("도구 호출의 인자 전부", () => {
  expect(argumentLine(call("search", { origin: "JFK", n: 2, on: null, list: [{ a: 1 }] }))).toBe('origin: JFK, n: 2, on: null, list: [{"a":1}]');
  expect(argumentLine(call("list_all_airports", {}))).toBe("");
});

describe("쓰기 호출의 인자 요약", () => {
  const flights = [
    { flight_number: "HAT023", date: "2024-05-26" },
    { flight_number: "HAT204", date: "2024-05-28" },
    { flight_number: "HAT100", date: "2024-05-28" },
  ];
  it.each<[string, Record<string, unknown>, string]>([
    [
      "book_reservation",
      { user_id: "u", cabin: "business", flights, payment_methods: [{ payment_id: "certificate_1", amount: 500 }, { payment_id: "credit_card_2", amount: 12.5 }] },
      "payment_methods: certificate_1 $500, credit_card_2 $12.5\nflights: HAT023 (2024-05-26), HAT204, HAT100 (2024-05-28), cabin: business",
    ],
    ["update_reservation_flights", { reservation_id: "DF89BM", cabin: "economy", flights: flights.slice(0, 2), payment_id: "p" }, "reservation_id: DF89BM, cabin: economy\nflights: HAT023 (2024-05-26), HAT204 (2024-05-28)"],
    ["cancel_reservation", { reservation_id: "NQNU5R" }, "reservation_id: NQNU5R"],
    ["update_reservation_baggages", { reservation_id: "A", total_baggages: 3, nonfree_baggages: 0, payment_id: "p" }, "reservation_id: A, total_baggages: 3, nonfree_baggages: 0"],
    ["update_reservation_passengers", { reservation_id: "A", passengers: [{ first_name: "Mia", last_name: "Li", dob: "1990-04-05" }] }, "reservation_id: A\npassengers: Mia Li"],
    ["send_certificate", { user_id: "u", amount: 100 }, "user_id: u, amount: $100"],
    ["unknown_tool", { a: "b", c: [1] }, "a: b, c: [1]"],
    ["cancel_reservation", { id: "모르는 모양" }, "id: 모르는 모양"],
    ["update_reservation_passengers", { reservation_id: "A", passengers: ["Mia"] }, 'reservation_id: A, passengers: ["Mia"]'],
  ])("%s", (name, args, expected) => {
    expect(argumentSummary(call(name, args))).toBe(expected);
  });
});

describe("원문 들여쓰기", () => {
  it("문자열 밖의 공백만 바꾼다", () => {
    const text = '{"b": 250.0, "a": [1,  2], "s": "x: {1,  \\"2\\"} ", "e": [], "o": { }, "n": null, "x": -1.5e3}';
    expect(indentJson(text)).toBe(
      '{\n  "b": 250.0,\n  "a": [\n    1,\n    2\n  ],\n  "s": "x: {1,  \\"2\\"} ",\n  "e": [],\n  "o": {},\n  "n": null,\n  "x": -1.5e3\n}',
    );
  });
  it("객체나 배열이 아니면 글 그대로다", () => {
    for (const text of ["Error: Gift card balance is not enough", "12", '"글"', "null", "", '{"a": 1'] ) expect(indentJson(text)).toBe(text);
  });
});

it("예약 번호", () => {
  expect(reservationId('{"reservation_id": "HATHAT"}')).toBe("HATHAT");
  for (const text of ["Error: x", "[]", "{}", '{"reservation_id": 1}']) expect(reservationId(text)).toBeNull();
});
