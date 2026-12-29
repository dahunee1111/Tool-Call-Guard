import type { ReactNode } from "react";
import type { ClaimId } from "../claims.ts";
import type { At } from "./at.ts";
import { show, type Input, type Rule } from "./rules.ts";

/** 응답에서 온 글자. 어디에서 왔는지(data-at)와 어느 규칙으로 썼는지(data-as)를 적는다. 브라우저 테스트가 이것으로 원본과 대조한다. */
export function Shown<R extends Rule>({ at, as }: { at: At<Input<R>>; as: R }) {
  return (
    <span data-at={at.path} data-as={as}>
      {show(as, at.value)}
    </span>
  );
}

/** 도구 이름과 게이트 ID, 해시. 밑줄 뒤에서만 줄을 바꾼다. */
export function ShownCode<R extends "text" | "hash">({ at, as }: { at: At<Input<R>>; as: R }) {
  const parts = show(as, at.value).split(/(?<=_)/);
  return (
    <code data-at={at.path} data-as={as}>
      {parts.map((part, i) => (
        <span key={i}>
          {i > 0 && <wbr />}
          {part}
        </span>
      ))}
    </code>
  );
}

/** 결과가 달라지면 거짓이 되는 문장. 참인지는 claims.ts의 같은 이름의 함수가 테스트에서 본다. */
export function Claim({ id, children }: { id: ClaimId; children: ReactNode }) {
  return <span data-claim={id}>{children}</span>;
}

/** 화살표와 빗금이 든 숫자. 낭독기에는 spoken을 읽힌다. */
export function Figure({ children, spoken }: { children: ReactNode; spoken: ReactNode }) {
  return (
    <>
      <span aria-hidden="true" className="unbroken">
        {children}
      </span>
      <span className="spoken" data-spoken>
        {spoken}
      </span>
    </>
  );
}

/** "18 / 19": 전체 whole 가운데 part. */
export function Fraction({ part, whole }: { part: At<Input<"count">>; whole: At<Input<"count">> }) {
  return (
    <Figure
      spoken={
        <>
          <Shown at={whole} as="count" />개 가운데 <Shown at={part} as="count" />개
        </>
      }
    >
      <Shown at={part} as="count" /> / <Shown at={whole} as="count" />
    </Figure>
  );
}

/** 막대, 빗금, 선, 점, 칸에 적는 표시: 응답의 어디에서 온 값이고 원래 값이 얼마인지. */
export function drawn(kind: "bar" | "part" | "interval" | "range" | "point" | "dots", at: At<unknown>, ...values: (number | null)[]) {
  return { "data-draw": kind, "data-draw-at": at.path, "data-value": values.map(String).join(" ") };
}
