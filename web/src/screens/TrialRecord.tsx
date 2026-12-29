import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Fold, GateOutcome, RunTrials, Step, StepDecision, TrialOut } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { argumentLine, clip, endingNote, reservationId } from "../display/messages.ts";
import type { Input, Rule } from "../display/rules.ts";
import { Shown, ShownCode } from "../display/Shown.tsx";
import { entriesOf, stateOf, type Item, type WriteCall } from "../display/steps.ts";
import { DecisionStamp, PassedStamp } from "../parts/Stamp.tsx";
import { CallNumber, Ticket } from "../parts/Ticket.tsx";
import styles from "./TrialRecord.module.css";

interface Props {
  trial: At<TrialOut>;
  run: At<RunTrials>;
  /** 이 기록이 사라질 때 자리의 높이를 붙들고, 새 기록이 그려지면 놓는다. */
  hold?: (held: boolean) => void;
}

/** 시행 하나: 머리, 숫자 줄, 단계 목록, 결과 줄. 펼친 상태는 시행이 바뀌면 처음으로 돌아간다. */
export function TrialRecord({ trial, run, hold }: Props) {
  useLayoutEffect(() => {
    hold?.(false);
    return () => hold?.(true);
  }, [hold]);
  const caption = trial.get("caption").some();
  return (
    <>
      <Head trial={trial} run={run} />
      {caption && (
        <p className={styles.caption}>
          <Shown at={caption} as="text" />
        </p>
      )}
      <Counts trial={trial} />
      {trial.value.counts.write_calls === 0 && (
        <p className={styles.noWrites}>쓰기 호출이 없는 시행입니다. 게이트가 본 호출이 없고, 접어 둔 구간도 없습니다.</p>
      )}
      {entriesOf(trial).map((entry) =>
        entry.kind === "fold" ? (
          <Folded key={entry.fold.path} fold={entry.fold} items={entry.items} trial={trial} />
        ) : (
          <Row key={entry.at.path} item={entry} trial={trial} />
        ),
      )}
      <Verdict trial={trial} />
    </>
  );
}

function Head({ trial, run }: { trial: At<TrialOut>; run: At<RunTrials> }) {
  const name = trial.get("name").some();
  const where = (
    <>
      <Shown at={run.get("split")} as="split" /> 조건 <Shown at={run.get("condition")} as="text" />
    </>
  );
  const which = (
    <>
      과제 <Shown at={trial.get("ref").get("task")} as="text" />, 시행 <Shown at={trial.get("ref").get("trial")} as="count" />
    </>
  );
  return (
    <div className={styles.head}>
      <div>
        <h2>{name ? <Shown at={name} as="text" /> : which}</h2>
        <p>
          {where}
          {name && <>, {which}</>}
        </p>
      </div>
      <PassedStamp passed={trial.get("passed")} />
    </div>
  );
}

function Counts({ trial }: { trial: At<TrialOut> }) {
  const counts = trial.get("counts");
  const guarded = trial.value.mode === "enforce";
  const count = (key: "messages" | "write_calls" | "enforced" | "replans" | "would_block" | "undecidable") => <Shown at={counts.get(key)} as="count" />;
  return (
    <dl className={styles.counts}>
      <Count name="메시지">{count("messages")}</Count>
      <Count name="쓰기 호출">{count("write_calls")}</Count>
      {guarded && <Count name="차단">{count("enforced")}</Count>}
      {guarded && <Count name="다시 계획">{count("replans")}</Count>}
      {!guarded && <Count name="막았을 호출">{count("would_block")}</Count>}
      {counts.value.undecidable > 0 && <Count name="판정 불가">{count("undecidable")}</Count>}
      <Count name="걸린 시간">
        <Shown at={counts.get("duration_s")} as="seconds" />
      </Count>
    </dl>
  );
}

function Count({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Verdict({ trial }: { trial: At<TrialOut> }) {
  const failure = trial.get("failure_type").some();
  return (
    <div className={styles.verdict} data-part="verdict">
      <b>결과</b>
      <span>
        <Shown at={trial} as="verdict" />
      </span>
      {failure && (
        <span className={styles.failure}>
          실패 유형:{" "}
          <b>
            <Shown at={failure.get("label")} as="text" />
          </b>
          . 결과를 본 뒤에 대화를 읽어 나눈 것입니다.
        </span>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- 접힌 구간과 줄

function Folded({ fold, items, trial }: { fold: At<Fold>; items: Item[]; trial: At<TrialOut> }) {
  const [open, setOpen] = useState(false);
  const top = useRef<HTMLButtonElement>(null);
  const label = (
    <>
      <Shown at={fold.get("name")} as="text" /> {open ? "접기" : "펼치기"} (메시지 <Shown at={fold.get("messages")} as="count" />개, 도구 호출{" "}
      <Shown at={fold.get("tool_calls")} as="count" />번)
    </>
  );
  return (
    <>
      <button
        ref={top}
        type="button"
        className={styles.fold}
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
      >
        {label}
      </button>
      {open && (
        <>
          <div className={styles.opened} data-part="opened">
            {items.map((item) => (
              <Row key={item.at.path} item={item} trial={trial} />
            ))}
          </div>
          <button
            type="button"
            className={styles.fold}
            aria-expanded
            onClick={() => {
              setOpen(false);
              top.current?.focus(); // 이 단추는 사라진다
            }}
          >
            {label}
          </button>
        </>
      )}
    </>
  );
}

function Row({ item, trial }: { item: Item; trial: At<TrialOut> }) {
  const { at } = item;
  switch (item.kind) {
    case "write":
      return <Write write={item.write} trial={trial} />;
    case "message": {
      const text = at.get("text").some();
      const user = at.value.kind === "user";
      const note = user && text ? endingNote(text.value) : null;
      return (
        <Line who={user ? "사용자" : "에이전트"} at={at}>
          {text && <Long at={text} full="text" short="clipped" long={clip(text.value) !== null} />}
          {note !== null && (
            <div>
              <span className={styles.ending}>{note}</span>
            </div>
          )}
        </Line>
      );
    }
    case "call": {
      const call = at.get("call").some();
      return (
        <Line who="도구 호출" at={at} code>
          {call && (
            <>
              <ShownCode at={call.get("name")} as="text" />
              {Object.keys(call.value.arguments).length > 0 && <CallArguments call={call} />}
            </>
          )}
        </Line>
      );
    }
    case "result": {
      const text = at.get("text").some();
      return (
        <Line who="도구 결과" at={at} code>
          {text && <Long at={text} full="text" short="clipped" long={clip(text.value) !== null} />}
        </Line>
      );
    }
  }
}

function CallArguments({ call }: { call: At<Input<"argumentLine">> }) {
  return <Long at={call} full="argumentLine" short="argumentLineClipped" long={clip(argumentLine(call.value)) !== null} />;
}

/** 말한 사람과 메시지 번호, 본문. */
function Line({ who, at, code = false, children }: { who: string; at: At<Step>; code?: boolean; children: ReactNode }) {
  return (
    <div className={styles.line} data-part="line">
      <span className={styles.who}>
        {who}
        <br />
        <Shown at={at.get("message_index")} as="messageNumber" />
      </span>
      <div className={code ? styles.code : styles.text}>{children}</div>
    </div>
  );
}

/** 영어 원문. 길면 앞부분만 보이고 "전체 보기"로 편다. */
function Long<R extends Rule>({ at, full, short, long }: { at: At<Input<R>>; full: R; short: R; long: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <div lang="en">
        <Shown at={at} as={open || !long ? full : short} />
      </div>
      {long && (
        <Toggle
          open={open}
          onToggle={() => {
            setOpen(!open);
          }}
        >
          {open ? "접기" : "전체 보기"}
        </Toggle>
      )}
    </>
  );
}

function Toggle({ open, onToggle, children }: { open: boolean; onToggle: () => void; children: ReactNode }) {
  return (
    <button type="button" className={styles.toggle} aria-expanded={open} onClick={onToggle}>
      {children}
    </button>
  );
}

// ---------------------------------------------------------------- 쓰기 호출의 탑승권

function Write({ write, trial }: { write: WriteCall; trial: At<TrialOut> }) {
  const [open, setOpen] = useState(false);
  const call = write.call?.get("call").some();
  const decision = write.decision?.get("decision").some();
  const result = write.result?.get("text").some();
  const { before, outcome, failed } = stateOf(write);
  const booked = result && !failed && call?.value.name === "book_reservation" && reservationId(result.value) !== null;
  return (
    <>
      <div data-part="write">
        <Ticket low stub={<CallNumber label="쓰기" number={write.number} />}>
          <div className={styles.top}>
            {call && <ShownCode at={call.get("name")} as="text" />}
            {decision && <DecisionStamp decision={decision} />}
          </div>
          {call && (
            <div className={styles.summary} lang="en">
              <Shown at={call} as="argumentSummary" />
            </div>
          )}
          {decision && <Gates decision={decision} recorded={trial.value.mode === "record"} />}
          <div className={styles.state}>
            <span className={failed ? styles.failed : undefined} data-part="state">
              {before}
              {before !== "" && outcome !== "" && " "}
              {failed ? <b>{outcome}</b> : outcome}
              {failed && result && (
                <>
                  <br />
                  <span className={styles.error} lang="en">
                    <Shown at={result} as="text" />
                  </span>
                </>
              )}
              {booked && (
                <>
                  {" "}
                  예약 번호 <Shown at={result} as="reservationId" />.
                </>
              )}
            </span>
            <Toggle
              open={open}
              onToggle={() => {
                setOpen(!open);
              }}
            >
              {result ? "인자와 결과" : "인자"} {open ? "접기" : "보기"}
            </Toggle>
          </div>
          {open && (
            <div className={styles.raw}>
              {call && (
                <Raw name="인자">
                  <Shown at={call} as="argumentJson" />
                </Raw>
              )}
              {result && (
                <Raw name="결과">
                  <Shown at={result} as="resultJson" />
                </Raw>
              )}
            </div>
          )}
        </Ticket>
      </div>
      <Papers write={write} trial={trial} />
    </>
  );
}

function Raw({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <b>{name}</b>
      <pre lang="en">{children}</pre>
    </div>
  );
}

/** 그 호출을 본 게이트마다의 판정과, 정하지 못한 이유. */
function Gates({ decision, recorded }: { decision: At<StepDecision>; recorded: boolean }) {
  const gates = decision.get("gates").items();
  if (gates.length === 0) return <div className={styles.unseen}>이 도구를 보는 게이트가 없습니다.</div>;
  return (
    <>
      <div className={styles.gates}>
        {gates.map((gate) => (
          <span key={gate.path}>
            <ShownCode at={gate.get("gate_id")} as="text" />
            <b className={gate.value.outcome === "block" ? styles.red : undefined}>
              <Shown at={gate.get("outcome")} as={recorded ? "outcomeRecorded" : "outcome"} />
            </b>
          </span>
        ))}
      </div>
      {gates.map((gate) => {
        const [korean, english] = [gate.get("undecidable_reason_ko").some(), gate.get("undecidable_reason").some()];
        if (gate.value.outcome !== "undecidable") return null;
        return (
          <div key={gate.path} className={styles.undecidable}>
            {korean && <Shown at={korean} as="text" />}
            {korean && english && <br />}
            {english && (
              <span className={styles.error} lang="en">
                <Shown at={english} as="text" />
              </span>
            )}
          </div>
        );
      })}
    </>
  );
}

/** 탑승권 아래에 붙는 게이트의 글: 에이전트에게 보낸 안내(노랑)와, 보내지 않고 적어 두기만 한 기록(흰색). */
function Papers({ write: { decision: judged, sent }, trial }: { write: WriteCall; trial: At<TrialOut> }) {
  const decision = judged?.get("decision").some();
  const blocking = decision?.get("gates").items().filter(({ value }) => value.outcome === "block") ?? [];
  const text = sent?.get("text").some();
  // 이유를 보낸 실행에는 흰 탑승권이 없고, 근거는 노란 탑승권에 쓴다
  const told = text != null && trial.value.feedback_level !== "block_only";
  const kept = !told && blocking.length > 0;
  const grounds = blocking.length > 0 && (
    <>
      {" "}
      근거는 정책{" "}
      {blocking.map((gate, i) => (
        <span key={gate.path}>
          {i > 0 && ", "}
          <Shown at={gate.get("policy_lines")} as="policyLines" />
        </span>
      ))}
      입니다.
    </>
  );
  return (
    <>
      {text && (
        <div data-part="sent">
          <Ticket notice low={told} flat={!told} stub={<GateStub name="안내" />}>
            <Sent at={text} />
            <p className={styles.foot}>
              에이전트에게 돌려준 글 그대로입니다.
              {told ? grounds : " 이 조건은 이유와 고치는 법을 보내지 않습니다."}
            </p>
          </Ticket>
        </div>
      )}
      {kept && (
        <div data-part="kept">
          <Ticket flat stub={<GateStub name="기록" />}>
            {blocking.map((gate) => (
              <Kept key={gate.path} gate={gate} />
            ))}
            <p className={styles.foot}>에이전트에게 보내지 않았습니다. 판정 기록에만 남은 글입니다.{grounds}</p>
          </Ticket>
        </div>
      )}
    </>
  );
}

function GateStub({ name }: { name: string }) {
  return (
    <>
      <span>게이트</span>
      <span>{name}</span>
    </>
  );
}

/** 보낸 글. 글자는 하나도 바꾸지 않고 두 낱말만 굵게 한다. 줄 머리의 것만 본다. */
function Sent({ at }: { at: At<string> }) {
  const parts = at.value.split(/^((?:- | {2})?)(Reason:|How to fix:)/m);
  return (
    <div className={styles.sent} lang="en" data-at={at.path} data-as="text">
      {parts.map((part, i) => (i % 3 === 2 ? <b key={i}>{part}</b> : part))}
    </div>
  );
}

function Kept({ gate }: { gate: At<GateOutcome> }) {
  const [reason, hint] = [gate.get("reason").some(), gate.get("hint").some()];
  return (
    <div className={styles.kept} lang="en">
      {reason && (
        <div>
          <b>Reason:</b> <Shown at={reason} as="text" />
        </div>
      )}
      {hint && (
        <div>
          <b>How to fix:</b> <Shown at={hint} as="text" />
        </div>
      )}
    </div>
  );
}
