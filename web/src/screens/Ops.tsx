/** 운영: 가드 서버에 붙는 live 빌드에만 있다. main.tsx가 그때만 불러오므로 snapshot 빌드에는 이 파일이 들어가지 않는다. */
import { useCallback, useEffect, useId, useReducer, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { flushSync } from "react-dom";
import type { ActivityItem, Approval } from "../api/types.ts";
import { QUIET_MS } from "../api/useLoad.ts";
import type { Build } from "../build.ts";
import { At } from "../display/at.ts";
import { Shown, ShownCode } from "../display/Shown.tsx";
import { createOperatorApi, refusalOf, RequestError, type Decision, type OperatorApi, type OpsFetcher, type Refusal } from "../ops/api.ts";
import { EMPTY, reduce, remainingOn, type Board, type Lists } from "../ops/board.ts";
import { startPoll, type Poll } from "../ops/poll.ts";
import { EXPIRED, handlingOf, isNamed, remainingText, targetOf, verdictOf, waitingLook, type Look } from "../ops/rules.ts";
import { canBeKey, Session } from "../ops/session.ts";
import { Button } from "../parts/Action.tsx";
import { Badge } from "../parts/Badge.tsx";
import table from "../parts/DataTable.module.css";
import { Icon, IconPlate } from "../parts/Icon.tsx";
import { OPS_ICONS, type Drawable } from "../parts/icons.ts";
import { Note, Section } from "../parts/Section.tsx";
import { VerdictStamp } from "../parts/Stamp.tsx";
import { CallNumber, Ticket } from "../parts/Ticket.tsx";
import { LoadFailed, Loading } from "../shell/LoadStates.tsx";
import { Notice } from "../shell/Notice.tsx";
import styles from "./Ops.module.css";
import { Plain, Screen } from "./Screen.tsx";

/** 키와 이름은 이 요소와 함께 살아 있다. 다른 탭에 갔다 와도 남고, 새로 고치면 사라진다. */
export function opsScreen(build: Extract<Build, { kind: "live" }>, fetcher?: OpsFetcher): ReactNode {
  return <Ops build={build} api={createOperatorApi(build.server, fetcher)} session={new Session()} />;
}

function Ops({ build, api, session }: { build: Build; api: OperatorApi; session: Session }) {
  const { key, by } = useSyncExternalStore(session.subscribe, session.read);
  const [refused, setRefused] = useState<{ why: Refusal } | null>(null);
  const [notice, setNotice] = useState<{ of: keyof typeof ANSWERS; count: number } | null>(null);
  // 어느 요청이든 키가 거부되면 키를 버리고 처음으로 돌아간다
  const refuse = useCallback(
    (why: Refusal) => {
      session.change({ key: "" });
      setRefused({ why });
    },
    [session],
  );
  const say = useCallback((of: keyof typeof ANSWERS) => {
    setNotice((last) => ({ of, count: (last?.count ?? 0) + 1 }));
  }, []);
  return (
    <Screen
      name="운영"
      lead={
        <p>
          게이트가 정하지 못한 호출을 사람이 승인하거나 거절합니다. docker compose로 띄운 가드 서버에 붙었을 때만 보이는 화면이고, 공개
          사이트에는 없습니다.
        </p>
      }
    >
      {key === "" ? (
        <KeyEntry
          build={build}
          api={api}
          refused={refused}
          onRefused={refuse}
          onEnter={(entered) => {
            setRefused(null);
            session.change({ key: entered });
            document.querySelector("h1")?.focus(); // 입력 칸이 사라진다
          }}
        />
      ) : (
        <Boards
          build={build}
          api={api}
          operatorKey={key}
          by={by}
          onBy={(name) => {
            session.change({ by: name });
          }}
          onRefused={refuse}
          onAnswer={say}
        />
      )}
      <AnswerNotice notice={notice} onDone={setNotice} />
    </Screen>
  );
}

// ---------------------------------------------------------------- 운영 키

const REFUSALS: Record<Refusal, string> = {
  "wrong-key": "키가 맞지 않습니다. 서버를 띄울 때 정한 운영 키를 넣어 주세요.",
  "not-operator": "이 키는 운영 키가 아닙니다. 운영 키를 넣어 주세요.",
};

interface KeyEntryProps {
  build: Build;
  api: OperatorApi;
  refused: { why: Refusal } | null;
  onRefused: (why: Refusal) => void;
  onEnter: (key: string) => void;
}

function KeyEntry({ build, api, refused, onRefused, onEnter }: KeyEntryProps) {
  const id = useId();
  // 값은 입력 칸에만 있다. React의 상태로 들고 있으면 문서의 value 속성에 키가 적힌다
  const input = useRef<HTMLInputElement>(null);
  const asking = useRef<AbortController | null>(null);
  /** 서버에 닿지 못했을 때 다시 물을 키. */
  const [unanswered, setUnanswered] = useState<string | null>(null);
  const raise = useRaise();

  useEffect(() => () => asking.current?.abort(), []);
  useEffect(() => {
    if (refused !== null) input.current?.focus(); // 이유가 입력 칸의 설명으로 읽힌다
  }, [refused]);

  const ask = (typed: string) => {
    const key = typed.trim();
    if (!canBeKey(key)) {
      onRefused("wrong-key");
      return;
    }
    asking.current?.abort();
    const mine = new AbortController();
    asking.current = mine;
    api.pending(key, mine.signal).then(
      () => {
        if (!mine.signal.aborted) onEnter(key);
      },
      (error: unknown) => {
        if (mine.signal.aborted) return;
        const why = refusalOf(error);
        if (why !== null) {
          setUnanswered(null);
          onRefused(why);
        } else if (error instanceof RequestError) setUnanswered(key);
        else raise(error);
      },
    );
  };

  if (unanswered !== null) {
    return (
      <Plain>
        <LoadFailed
          build={build}
          onRetry={() => {
            ask(unanswered);
          }}
        />
      </Plain>
    );
  }
  const form = (
    <form
      className={styles.key}
      onSubmit={(event) => {
        event.preventDefault();
        ask(input.current?.value ?? "");
      }}
    >
      <label htmlFor={`${id}key`}>운영 키</label>
      <input
        ref={input}
        id={`${id}key`}
        type="password"
        autoComplete="off"
        aria-invalid={refused !== null}
        aria-describedby={refused !== null ? `${id}why` : undefined}
      />
      {refused !== null && (
        <p id={`${id}why`} className={styles.refused}>
          <Icon of="caution" size={18} />
          {REFUSALS[refused.why]}
        </p>
      )}
      <div className={styles.enter}>
        <Button after="onward">들어가기</Button>
        <span>키는 이 탭의 메모리에만 둡니다. 저장하지 않으므로 새로 고치면 다시 넣어야 합니다.</span>
      </div>
    </form>
  );
  return (
    <Plain>
      <Notice icon={OPS_ICONS.key} title="운영 키를 넣어 주세요" action={form}>
        승인과 거절, 최근 판정은 운영 키가 있어야 보입니다. 키는 가드 서버를 띄울 때 환경 변수로 정한 값입니다.
      </Notice>
    </Plain>
  );
}

/** 우리 코드의 버그를 그리기 오류로 올린다. 서버가 꺼진 것으로 보이게 하지 않는다. */
function useRaise(): (error: unknown) => void {
  const [, set] = useState(null);
  return useCallback((error: unknown) => {
    set(() => {
      throw error;
    });
  }, []);
}

// ---------------------------------------------------------------- 두 목록

interface BoardsProps {
  build: Build;
  api: OperatorApi;
  operatorKey: string;
  by: string;
  onBy: (by: string) => void;
  onRefused: (why: Refusal) => void;
  onAnswer: (of: keyof typeof ANSWERS) => void;
}

function Boards({ build, api, operatorKey, by, onBy, onRefused, onAnswer }: BoardsProps) {
  const [board, dispatch] = useReducer(reduce, EMPTY);
  const poll = useRef<Poll | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const tickets = useRef<HTMLUListElement>(null);
  const raise = useRaise();

  useEffect(() => {
    const read = async (signal: AbortSignal): Promise<Lists> => {
      const [approvals, activity] = await Promise.all([api.pending(operatorKey, signal), api.activity(operatorKey, signal)]);
      return { approvals, activity };
    };
    const reading = startPoll(read, (outcome) => {
      if ("data" in outcome) {
        dispatch({ type: "read", lists: outcome.data, at: performance.now() });
        return;
      }
      const why = refusalOf(outcome.error);
      if (why !== null) onRefused(why);
      else if (outcome.error instanceof RequestError) dispatch({ type: "unreachable" });
      else raise(outcome.error);
    });
    poll.current = reading;
    const slow = setTimeout(() => {
      dispatch({ type: "slow" });
    }, QUIET_MS);
    const second = setInterval(() => {
      dispatch({ type: "tick", at: performance.now() });
    }, 1000);
    return () => {
      reading.stop();
      clearTimeout(slow);
      clearInterval(second);
    };
  }, [api, operatorKey, onRefused, raise]);

  const decide = (id: string, decision: Decision, button: HTMLButtonElement) => {
    const ticket = button.closest("li");
    /** 누른 뒤 사용자가 다른 곳으로 초점을 옮겼으면 건드리지 않는다. */
    const free = () => document.activeElement === null || document.activeElement === document.body || ticket?.contains(document.activeElement) === true;
    dispatch({ type: "pressed", id, decision });
    api.decide(operatorKey, id, decision, by.trim()).then(
      () => {
        const [move, place] = [free(), [...(tickets.current?.children ?? [])].findIndex((item) => item === ticket)];
        flushSync(() => {
          dispatch({ type: "answered", id, done: true });
        });
        if (move) {
          const left = tickets.current?.children;
          const next = left?.[place] ?? left?.[left.length - 1];
          (next?.querySelector<HTMLElement>("button:not(:disabled)") ?? heading.current)?.focus();
        }
        onAnswer(decision);
        poll.current?.now();
      },
      (error: unknown) => {
        const why = refusalOf(error);
        if (why !== null) {
          onRefused(why);
          return;
        }
        if (!(error instanceof RequestError)) {
          raise(error);
          return;
        }
        const move = free();
        flushSync(() => {
          dispatch({ type: "answered", id, done: false });
        });
        if (move) button.focus(); // 잠근 동안 초점을 잃었다
        onAnswer(error.kind === "gone" ? "gone" : "failed");
        if (error.kind === "gone") poll.current?.now();
      },
    );
  };

  if (board.lists === null) {
    return (
      <Plain>
        {board.status === "loading" && <Loading />}
        {board.status === "failed" && <LoadFailed build={build} onRetry={() => poll.current?.now()} />}
      </Plain>
    );
  }
  const at = new At(board.lists);
  const items = at.get("approvals").get("items");
  return (
    <>
      <Section>
        <div className={styles.head}>
          <div className={styles.title}>
            <IconPlate of={OPS_ICONS.waiting} />
            <h2 ref={heading} tabIndex={-1}>
              승인 대기 <Live at={items}>{String(items.value.length)}</Live>건
            </h2>
          </div>
          <label className={styles.approver}>
            승인자 이름
            <span>
              <Icon of={OPS_ICONS.approver} size={18} />
              <input
                type="text"
                autoComplete="off"
                value={by}
                onChange={(event) => {
                  onBy(event.target.value);
                }}
              />
            </span>
          </label>
        </div>
        {items.value.length === 0 ? (
          <p className={styles.empty}>기다리는 호출이 없습니다. 게이트가 정하지 못한 호출이 들어오면 여기에 나옵니다.</p>
        ) : (
          <ul ref={tickets} className={styles.tickets}>
            {items.items().map((item, i) => (
              <li key={item.value.approval_id}>
                <WaitingTicket at={item} number={i + 1} board={board} named={by.trim() !== ""} onDecide={decide} />
              </li>
            ))}
          </ul>
        )}
        <Note>
          시간 안에 정하지 않으면 만료되고 호출은 실행되지 않습니다. 승인한 호출은 실행 직전에 한 번 더 판정합니다. 승인자 이름은 스스로 적는
          값이고 확인하지 않습니다.
        </Note>
      </Section>
      <Recent items={at.get("activity").get("items")} />
    </>
  );
}

/** 규칙으로 고른 글. 살아 있는 값이라 원본 파일은 없고, 응답의 어디를 보고 골랐는지만 적는다. */
function Live({ at, children }: { at: At<unknown>; children: ReactNode }) {
  return <span data-at={at.path}>{children}</span>;
}

// ---------------------------------------------------------------- 승인 대기

interface WaitingTicketProps {
  at: At<Approval>;
  number: number;
  board: Board;
  /** 승인자 이름을 적었는지. */
  named: boolean;
  onDecide: (id: string, decision: Decision, button: HTMLButtonElement) => void;
}

function WaitingTicket({ at, number, board, named, onDecide }: WaitingTicketProps) {
  const id = useId();
  const { approval_id } = at.value;
  const acting = board.acting[approval_id];
  const remaining = remainingOn(board, at.value);
  const expired = acting === undefined && remaining <= 0;
  const look = expired ? EXPIRED : waitingLook(at.value);
  const button = (decision: Decision, icon: Drawable, name: string) => (
    <Button
      plain={decision === "reject"}
      before={icon}
      disabled={!named || acting !== undefined}
      describedBy={`${id}call ${id}summary`}
      onClick={(event) => {
        onDecide(approval_id, decision, event.currentTarget);
      }}
    >
      {acting === decision ? `${name}하는 중` : name}
    </Button>
  );
  return (
    <Ticket low stub={<CallNumber label="대기" number={number} />}>
      <div className={styles.top}>
        <span id={`${id}call`}>
          <ShownCode at={at.get("call").get("name")} as="text" />
        </span>
        <VerdictStamp of={look.text} dashed={look.dashed} />
      </div>
      <div id={`${id}summary`} className={styles.summary} lang="en">
        <Shown at={at.get("call")} as="argumentSummary" />
      </div>
      {expired ? (
        <p>시간 안에 정하지 않아 만료됐습니다. 호출은 실행하지 않았습니다.</p>
      ) : (
        <>
          <Why at={at} />
          {!named && (
            <p className={styles.unnamed}>
              <Icon of={OPS_ICONS.info} size={18} />
              승인자 이름을 적어야 승인하거나 거절할 수 있습니다.
            </p>
          )}
          <div className={styles.decide}>
            {button("approve", OPS_ICONS.approve, "승인")}
            {button("reject", OPS_ICONS.reject, "거절")}
            <span className={styles.remaining}>
              <Icon of={OPS_ICONS.remaining} size={18} />
              <span>
                남은 시간 <Live at={at.get("expires_at")}>{remainingText(remaining)}</Live>
              </span>
            </span>
          </div>
        </>
      )}
    </Ticket>
  );
}

/** 정하지 못한 게이트와 이유. 게이트가 없으면 승인을 받도록 정해 둔 도구이고, 그 이유는 영어 원문뿐이다. */
function Why({ at }: { at: At<Approval> }) {
  const gates = at.get("gates").items();
  if (gates.length === 0) {
    return at.get("reasons").items().map((reason) => (
      <p key={reason.path} lang="en">
        <Shown at={reason} as="text" />
      </p>
    ));
  }
  return gates.map((gate) => {
    const [korean, english] = [gate.get("undecidable_reason_ko").some(), gate.get("undecidable_reason").some()];
    return (
      <div key={gate.path} className={styles.gate}>
        <span>
          <ShownCode at={gate.get("gate_id")} as="text" />
          <Badge dashed>판정 불가</Badge>
        </span>
        {korean && (
          <p>
            <Shown at={korean} as="text" />
          </p>
        )}
        {!korean && english && (
          <p lang="en">
            <Shown at={english} as="text" />
          </p>
        )}
      </div>
    );
  });
}

// ---------------------------------------------------------------- 최근 판정

function Recent({ items }: { items: At<ActivityItem[]> }) {
  const id = useId();
  return (
    <Section tone="panel" tight>
      <div className={styles.title}>
        <IconPlate of={OPS_ICONS.recent} />
        <h2 id={id}>최근 판정</h2>
      </div>
      {items.value.length === 0 ? (
        <p className={`${styles.empty ?? ""} ${styles.onPanel ?? ""}`}>아직 판정한 호출이 없습니다.</p>
      ) : (
        <table className={`${table.table ?? ""} ${styles.recent ?? ""}`} aria-labelledby={id}>
          <thead>
            <tr>
              <th scope="col" className={styles.call}>호출</th>
              <th scope="col" className={`${styles.wide ?? ""} ${styles.target ?? ""}`}>대상</th>
              <th scope="col" className={styles.verdict}>판정</th>
              <th scope="col" className={`${styles.wide ?? ""} ${styles.gates ?? ""}`}>게이트</th>
              <th scope="col" className={styles.handling}>처리</th>
            </tr>
          </thead>
          <tbody>
            {items.items().map((item) => (
              <RecentRow key={item.value.seq} at={item} />
            ))}
          </tbody>
        </table>
      )}
      <Note>시연 클라이언트가 보낸 호출입니다. 모델을 부르지 않습니다. 측정 결과와는 따로 저장합니다.</Note>
    </Section>
  );
}

function RecentRow({ at }: { at: At<ActivityItem> }) {
  const item = at.value;
  const target = <Live at={at}>{targetOf(item)}</Live>;
  return (
    <tr>
      <th scope="row">
        <ShownCode at={at.get("tool")} as="text" />
        <div className={styles.narrow}>{target}</div>
      </th>
      <td className={styles.wide}>{target}</td>
      <td>
        <Verdict look={verdictOf(item)} />
      </td>
      <td className={styles.wide}>
        {at.get("gates").items().filter((gate) => isNamed(item, gate.value.outcome)).map((gate) => (
          <div key={gate.path}>
            <ShownCode at={gate.get("gate_id")} as="text" />
          </div>
        ))}
      </td>
      <td>
        <Live at={at}>{handlingOf(item)}</Live>
      </td>
    </tr>
  );
}

function Verdict({ look: { text, alarm, dashed } }: { look: Look }) {
  return (
    <Badge alarm={alarm} dashed={dashed}>
      {text}
    </Badge>
  );
}

// ---------------------------------------------------------------- 알림

const ANSWERS = {
  approve: { icon: "passed", text: "승인했습니다. 실행 직전에 한 번 더 판정합니다. 결과는 최근 판정에 나옵니다." },
  reject: { icon: "failed", text: "거절했습니다. 호출은 실행하지 않습니다." },
  gone: { icon: OPS_ICONS.info, text: "이미 처리됐거나 만료된 호출입니다. 목록을 새로 읽었습니다." },
  failed: { icon: "caution", text: "요청이 실패했습니다. 서버가 켜져 있는지 확인하고 다시 눌러 주세요." },
} satisfies Record<string, { icon: Drawable; text: string }>;

export const NOTICE_MS = 4000;

/** 화면 아래쪽에 4초 동안 보이는 한 줄. 낭독기가 읽도록 자리는 늘 있다. */
function AnswerNotice({ notice, onDone }: { notice: { of: keyof typeof ANSWERS; count: number } | null; onDone: (none: null) => void }) {
  useEffect(() => {
    if (notice === null) return;
    const timer = setTimeout(() => {
      onDone(null);
    }, NOTICE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [notice, onDone]);
  return (
    <div role="status" className={styles.notice}>
      {notice && (
        <div key={notice.count}>
          <Icon of={ANSWERS[notice.of].icon} size={20} />
          <span>{ANSWERS[notice.of].text}</span>
        </div>
      )}
    </div>
  );
}
