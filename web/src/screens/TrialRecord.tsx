import { createContext, Fragment, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Fold, GateOutcome, RunTrials, Step, StepDecision, TrialOut } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { argumentLine, clip, endingNote, reservationId } from "../display/messages.ts";
import type { Input, Rule } from "../display/rules.ts";
import { Claim, Shown, ShownCode } from "../display/Shown.tsx";
import { entriesOf, stateOf, type Item, type WriteCall } from "../display/steps.ts";
import { Badge } from "../parts/Badge.tsx";
import { Icon } from "../parts/Icon.tsx";
import type { IconName } from "../parts/icons.ts";
import { DecisionStamp, PassedStamp } from "../parts/Stamp.tsx";
import { CallNumber, Ticket } from "../parts/Ticket.tsx";
import { Translated, TranslatedParagraphs } from "../parts/Translated.tsx";
import styles from "./TrialRecord.module.css";

/** 옮긴 글을 보이는지. 아니면 모두 영어 원문이다. */
const Korean = createContext(true);

interface Props {
  trial: At<TrialOut>;
  run: At<RunTrials>;
  korean: boolean;
  onKorean: (korean: boolean) => void;
  /** 이 기록이 사라질 때 자리의 높이를 붙들고, 새 기록이 그려지면 놓는다. */
  hold?: (held: boolean) => void;
}

/** 시행 하나: 머리, 숫자 줄, 언어 줄, 단계 목록, 결과 줄. 펼친 상태는 시행이 바뀌면 처음으로 돌아간다. */
export function TrialRecord({ trial, run, korean, onKorean, hold }: Props) {
  useLayoutEffect(() => {
    hold?.(false);
    return () => hold?.(true);
  }, [hold]);
  const caption = trial.get("caption").some();
  return (
    <Korean value={korean}>
      <Head trial={trial} run={run} />
      {caption && (
        <p className={styles.caption}>
          <Shown at={caption} as="text" />
        </p>
      )}
      <Counts trial={trial} />
      <Language translated={trial.value.translated} korean={korean} onKorean={onKorean} />
      {trial.value.counts.write_calls === 0 && (
        <p className={styles.noWrites}>
          <Icon of="writes" size={20} />
          <span>쓰기 호출이 없는 시행입니다. 게이트가 본 호출이 없고, 접어 둔 구간도 없습니다.</span>
        </p>
      )}
      {entriesOf(trial).map((entry) =>
        entry.kind === "fold" ? (
          <Folded key={entry.fold.path} fold={entry.fold} items={entry.items} trial={trial} />
        ) : (
          <Row key={entry.at.path} item={entry} trial={trial} />
        ),
      )}
      <Verdict trial={trial} />
    </Korean>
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
      <Count icon="messages" name="메시지">{count("messages")}</Count>
      <Count icon="writes" name="쓰기 호출">{count("write_calls")}</Count>
      {guarded && <Count icon="blocked" name="차단">{count("enforced")}</Count>}
      {guarded && <Count icon="replans" name="다시 계획">{count("replans")}</Count>}
      {!guarded && <Count icon="wouldBlock" name="막았을 호출">{count("would_block")}</Count>}
      {counts.value.undecidable > 0 && <Count icon="undecided" name="판정 불가">{count("undecidable")}</Count>}
      <Count icon="duration" name="걸린 시간">
        <Shown at={counts.get("duration_s")} as="seconds" />
      </Count>
    </dl>
  );
}

function Count({ icon, name, children }: { icon: IconName; name: string; children: ReactNode }) {
  return (
    <div>
      <dt>
        <Icon of={icon} size={22} />
        {name}
      </dt>
      <dd>{children}</dd>
    </div>
  );
}

const LANGUAGE = {
  conversation: { korean: "대화를 한국어로 옮겨 보여 줍니다. AI가 옮긴 글이고 원문은 영어입니다.", english: "대화를 영어 원문 그대로 보여 줍니다." },
  gate_texts: { korean: "게이트의 글을 한국어로 옮겨 보여 줍니다. AI가 옮긴 글이고 대화는 영어 원문 그대로입니다.", english: "모든 글을 영어 원문 그대로 보여 줍니다." },
};

/** 언어 줄: 지금 보이는 글이 옮긴 것인지 원문인지와, 옮긴 글이 하나라도 있는 시행의 전환 단추. */
function Language({ translated, korean, onKorean }: { translated: TrialOut["translated"]; korean: boolean; onKorean: (korean: boolean) => void }) {
  return (
    <div className={styles.language} data-part="language">
      <p>
        <Icon of="language" size={18} />
        <span>
          {translated === "none" ? (
            <>
              이 시행의 대화는 영어 원문 그대로입니다. <Claim id="only-featured-translated">한국어로 옮긴 것은 고른 기록 여섯 개입니다.</Claim>
            </>
          ) : (
            LANGUAGE[translated][korean ? "korean" : "english"]
          )}
        </span>
      </p>
      {translated !== "none" && (
        <div role="group" aria-label="보여 줄 언어" className={styles.switch}>
          {[true, false].map((value) => (
            <button
              key={String(value)}
              type="button"
              aria-pressed={korean === value}
              onClick={() => {
                onKorean(value);
              }}
            >
              {value ? "한국어" : "영어 원문"}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Verdict({ trial }: { trial: At<TrialOut> }) {
  const failure = trial.get("failure_type").some();
  return (
    <div className={styles.verdict} data-part="verdict">
      <Icon of={trial.value.passed ? "passed" : "failed"} size={22} />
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
      <Icon of={open ? "unfolded" : "folded"} size={16} />
      <span>
        <Shown at={fold.get("name")} as="text" /> {open ? "접기" : "펼치기"} (메시지 <Shown at={fold.get("messages")} as="count" />개, 도구 호출{" "}
        <Shown at={fold.get("tool_calls")} as="count" />번)
      </span>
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
  const korean = useContext(Korean);
  const { at } = item;
  switch (item.kind) {
    case "write":
      return <Write write={item.write} trial={trial} />;
    case "message": {
      const text = at.get("text").some();
      const translated = korean ? at.get("text_ko").some() : null;
      const user = at.value.kind === "user";
      const note = user && text ? endingNote(text.value) : null;
      return (
        <Line speaker={user ? "user" : "agent"} at={at}>
          {translated ? (
            <Long long={clip(translated.value) !== null}>
              {(all) => (
                <div>
                  <Translated at={translated} as={all ? "korean" : "koreanClipped"} />
                </div>
              )}
            </Long>
          ) : (
            text && <Original at={text} full="text" short="clipped" long={clip(text.value) !== null} />
          )}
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
        <Line speaker="tool" at={at}>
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
        <Line speaker="toolResult" at={at}>
          {text && <Original at={text} full="text" short="clipped" long={clip(text.value) !== null} />}
        </Line>
      );
    }
  }
}

function CallArguments({ call }: { call: At<Input<"argumentLine">> }) {
  return <Original at={call} full="argumentLine" short="argumentLineClipped" long={clip(argumentLine(call.value)) !== null} />;
}

const SPEAKERS = { agent: "에이전트", user: "사용자", tool: "도구 호출", toolResult: "도구 결과" };

/** 말하는 쪽의 표시, 이름과 메시지 번호, 본문. */
function Line({ speaker, at, children }: { speaker: keyof typeof SPEAKERS; at: At<Step>; children: ReactNode }) {
  const tool = speaker === "tool" || speaker === "toolResult";
  return (
    <div className={styles.line} data-part="line">
      <span className={[styles.mark, tool ? styles.machine : styles[speaker]].join(" ")}>
        <Icon of={speaker} size={tool ? 18 : 20} />
      </span>
      <div className={styles.said}>
        <div className={styles.who}>
          <b>{SPEAKERS[speaker]}</b>
          <Shown at={at.get("message_index")} as="messageNumber" />
        </div>
        <div className={tool ? styles.code : styles.text}>{children}</div>
      </div>
    </div>
  );
}

/** 영어 원문. */
function Original<R extends Rule>({ at, full, short, long }: { at: At<Input<R>>; full: R; short: R; long: boolean }) {
  return (
    <Long long={long}>
      {(all) => (
        <div lang="en">
          <Shown at={at} as={all ? full : short} />
        </div>
      )}
    </Long>
  );
}

/** 길면 앞부분만 보이고 "전체 보기"로 편다. */
function Long({ long, children }: { long: boolean; children: (all: boolean) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {children(open || !long)}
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
  const inKorean = useContext(Korean);
  const gates = decision.get("gates").items();
  if (gates.length === 0) return <div className={styles.unseen}>이 도구를 보는 게이트가 없습니다.</div>;
  return (
    <>
      <div className={styles.gates}>
        {gates.map((gate) => (
          <span key={gate.path}>
            <ShownCode at={gate.get("gate_id")} as="text" />
            <Badge alarm={gate.value.outcome === "block"} dashed={gate.value.outcome === "undecidable" || (recorded && gate.value.outcome === "block")}>
              <Shown at={gate.get("outcome")} as={recorded ? "outcomeRecorded" : "outcome"} />
            </Badge>
          </span>
        ))}
      </div>
      {gates.map((gate) => {
        const [korean, english] = [inKorean ? gate.get("undecidable_reason_ko").some() : null, gate.get("undecidable_reason").some()];
        if (gate.value.outcome !== "undecidable") return null;
        return (
          <div key={gate.path} className={styles.undecidable}>
            {korean && <Shown at={korean} as="text" />}
            {!korean && english && (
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
  const korean = useContext(Korean);
  const decision = judged?.get("decision").some();
  const blocking = decision?.get("gates").items().filter(({ value }) => value.outcome === "block") ?? [];
  const text = sent?.get("text").some();
  const translated = korean ? sent?.get("text_ko").some() : null;
  // 옮긴 글이 하나라도 없으면 기록 전체를 원문으로 쓴다. 두 언어를 섞지 않는다
  const keptInKorean = korean && blocking.every(({ value: g }) => (g.reason === null || g.reason_ko !== null) && (g.hint === null || g.hint_ko !== null));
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
          <Ticket notice flat stub={<GateStub name="안내" />}>
            {translated ? <TranslatedParagraphs at={translated} /> : <Sent at={text} />}
            <p className={styles.foot}>
              {translated ? "에이전트에게 돌려준 글을 한국어로 옮겼습니다." : "에이전트에게 돌려준 글 그대로입니다."}
              {told ? grounds : " 이 조건은 이유와 고치는 법을 보내지 않습니다."}
            </p>
          </Ticket>
        </div>
      )}
      {kept && (
        <div data-part="kept">
          <Ticket flat stub={<GateStub name="기록" />}>
            {blocking.map((gate) => (
              <Fragment key={gate.path}>{keptInKorean ? <KeptInKorean gate={gate} /> : <Kept gate={gate} />}</Fragment>
            ))}
            <p className={styles.foot}>
              에이전트에게 보내지 않았습니다. {keptInKorean ? "판정 기록에만 남은 글을 한국어로 옮겼습니다." : "판정 기록에만 남은 글입니다."}
              {grounds}
            </p>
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

function KeptInKorean({ gate }: { gate: At<GateOutcome> }) {
  const [reason, hint] = [gate.get("reason_ko").some(), gate.get("hint_ko").some()];
  return (
    <>
      {reason && (
        <div className={styles.keptInKorean}>
          <b>이유</b> <Translated at={reason} as="korean" />
        </div>
      )}
      {hint && (
        <div className={styles.keptInKorean}>
          <b>고치는 법</b> <Translated at={hint} as="korean" />
        </div>
      )}
    </>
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
