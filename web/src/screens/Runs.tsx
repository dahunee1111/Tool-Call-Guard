import { useCallback, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { Source, TrialRef } from "../api/source.ts";
import type { RunsOut, RunTrials, TrialSummary } from "../api/types.ts";
import { useLoad } from "../api/useLoad.ts";
import type { Build } from "../build.ts";
import { At } from "../display/at.ts";
import { show } from "../display/rules.ts";
import { Claim, Shown } from "../display/Shown.tsx";
import { ArrowLink } from "../parts/Action.tsx";
import { Icon, IconPlate } from "../parts/Icon.tsx";
import type { IconName } from "../parts/icons.ts";
import { LoadFailed, Loading } from "../shell/LoadStates.tsx";
import { Notice } from "../shell/Notice.tsx";
import styles from "./Runs.module.css";
import { LoadedScreen } from "./Screen.tsx";
import { TrialRecord } from "./TrialRecord.tsx";

const hrefOf = ({ run, task, trial }: { run: string; task: string; trial: number | string }) => `/runs/${run}/${task}/${String(trial)}`;

/** 실행 기록: 왼쪽에서 시행을 고르고 오른쪽에서 읽는다. 목록은 한 번, 시행은 고를 때마다 받는다. */
export function Runs({ build, source }: { build: Build; source: Source }) {
  return (
    <LoadedScreen
      name="실행 기록"
      build={build}
      load={source.runs}
      lead={
        <p>
          에이전트와 사용자의 대화, 도구 호출, 게이트의 판정을 한 시행씩 보여 줍니다. 대화는 영어로 진행됐고,{" "}
          <Claim id="featured-translated">고른 기록 여섯 개는 한국어로 옮겨 두었습니다.</Claim>
        </p>
      }
    >
      {(at) => <Records build={build} source={source} runs={new At(at.value, "/runs")} />}
    </LoadedScreen>
  );
}

function Records({ build, source, runs }: { build: Build; source: Source; runs: At<RunsOut> }) {
  const params = useParams();
  const first = runs.get("featured").item(0).value.ref;
  // 주소에 시행이 없으면 고른 기록의 첫째다. 주소는 바꾸지 않는다
  const { run = first.run, task = first.task, trial = String(first.trial) } = params;
  const inRun = runs.get("runs").items().find((r) => r.value.run === run);
  const summary = inRun?.get("trials").items().find(({ value }) => value.task === task && String(value.trial) === trial);

  const path = hrefOf({ run, task, trial });
  const [korean, setKorean] = useState(true); // 시행을 바꿔도 남는다. 주소와 저장소에는 넣지 않는다
  const [shown, setShown] = useState({ path, moved: false });
  if (shown.path !== path) setShown({ path, moved: true });

  const box = useRef<HTMLDivElement>(null);
  /** 새 시행을 기다리는 동안 높이를 지킨다. 화면이 줄어들면 브라우저가 위로 민다. */
  const hold = useCallback((held: boolean) => {
    if (box.current !== null) box.current.style.minHeight = held ? `${String(box.current.offsetHeight)}px` : "";
  }, []);

  const missing = summary === undefined;
  useLayoutEffect(() => {
    if (missing) hold(false);
  }, [missing, path, hold]);

  return (
    <section className={styles.content}>
      <Picker runs={runs} chosen={{ run, task, trial }} />
      <div ref={box} className={styles.record}>
        <p role="status" className="spoken" data-spoken>
          {shown.moved &&
            (inRun && summary ? (
              <>
                고른 기록: <Where run={inRun} />, <Which summary={summary} />
              </>
            ) : (
              "이 시행은 기록에 없습니다"
            ))}
        </p>
        {inRun && summary ? (
          <Trial key={path} build={build} source={source} of={{ run, task, trial }} run={inRun} korean={korean} onKorean={setKorean} hold={hold} />
        ) : (
          <MissingTrial of={{ run, task, trial }} />
        )}
      </div>
    </section>
  );
}

/** "시험 집합 조건 B" */
function Where({ run }: { run: At<RunTrials> }) {
  return (
    <>
      <Shown at={run.get("split")} as="split" /> 조건 <Shown at={run.get("condition")} as="text" />
    </>
  );
}

function Which({ summary }: { summary: At<TrialSummary> }) {
  return (
    <>
      과제 <Shown at={summary.get("task")} as="text" />, 시행 <Shown at={summary.get("trial")} as="count" />
    </>
  );
}

interface TrialProps {
  build: Build;
  source: Source;
  of: TrialRef;
  run: At<RunTrials>;
  korean: boolean;
  onKorean: (korean: boolean) => void;
  hold: (held: boolean) => void;
}

function Trial({ build, source, of, run, korean, onKorean, hold }: TrialProps) {
  const load = useMemo(() => source.trial(of), [source, of.run, of.task, of.trial]); // eslint-disable-line react-hooks/exhaustive-deps -- of는 렌더링마다 새 객체다
  const { loaded, retry } = useLoad(load);
  const failed = loaded.status === "failed";
  useLayoutEffect(() => {
    if (failed) hold(false);
  }, [failed, hold]);
  switch (loaded.status) {
    case "ready":
      return <TrialRecord trial={new At(loaded.data, "/trial")} run={run} korean={korean} onKorean={onKorean} hold={hold} />;
    case "loading":
      return <Loading />;
    case "failed":
      return loaded.kind === "missing" ? <MissingTrial of={of} /> : <LoadFailed build={build} onRetry={retry} />;
    case "waiting":
      return null;
  }
}

function MissingTrial({ of: { run, task, trial } }: { of: TrialRef }) {
  // 누르면 이 링크가 사라진다. 초점을 잃지 않게 먼저 화면 제목으로 옮긴다
  const back = (
    <ArrowLink
      to="/runs"
      onClick={() => {
        document.querySelector("h1")?.focus({ preventScroll: true });
      }}
    >
      고른 기록으로 가기
    </ArrowLink>
  );
  return (
    <Notice icon="noTrial" title="이 시행은 기록에 없습니다" action={back}>
      <code>{run}</code> 과제 {task} 시행 {trial}은 기록에 없습니다. 주소를 확인하거나 다른 시행을 골라 주세요.
    </Notice>
  );
}

// ---------------------------------------------------------------- 고르기

/** 고른 기록의 기호. 응답에 없어서 이름으로 고른다. 모르는 이름이면 글만 보인다. */
const FEATURED_ICONS: Readonly<Record<string, IconName>> = {
  "막히고, 고쳐서 통과": "fixed",
  "막기만 해서 길을 잃음": "lost",
  "가드 없이 위반이 실행됨": "ranUnguarded",
  "게이트가 다루지 않는 위반": "uncovered",
  "판정 불가로 넘어간 호출": "undecided",
  "게이트가 보지 않는 실패": "failures",
};

function Picker({ runs, chosen }: { runs: At<RunsOut>; chosen: TrialRef }) {
  const all = runs.get("runs");
  return (
    <div className={styles.picker}>
      <h2>
        <Claim id="six-featured">보여 주려고 고른 기록 여섯 개</Claim>
      </h2>
      <ul className={styles.featured}>
        {runs.get("featured").items().map((item) => {
          const { ref, name } = item.value;
          const icon = Object.hasOwn(FEATURED_ICONS, name) ? FEATURED_ICONS[name] : undefined;
          const current = hrefOf(ref) === hrefOf(chosen);
          const run = all.find(`실행 ${ref.run}`, (r) => r.run === ref.run);
          return (
            <li key={item.path}>
              <Link to={hrefOf(ref)} aria-current={current ? "true" : undefined}>
                {icon && <IconPlate of={icon} size={36} white={current} />}
                <span className={styles.name}>
                  <b>
                    <Claim id="featured-names">
                      <Shown at={item.get("name")} as="text" />
                    </Claim>
                  </b>
                  <span>
                    <Shown at={run.get("label")} as="text" />, <Shown at={item.get("ref").get("task")} as="taskName" />
                  </span>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
      <h2 className={styles.second}>전체 기록에서 고르기</h2>
      <p>
        <Claim id="all-test-trials">
          시험 집합 세 실행의 <Shown at={all} as="testTrials" />
          시행은 모두 고를 수 있습니다. 개발 집합은 고른 기록만 있습니다.
        </Claim>
      </p>
      <Selects runs={all} chosen={chosen} />
    </div>
  );
}

/** 실행, 과제, 시행. 실행이나 과제를 바꾸면 그 안의 첫 시행으로 간다. */
function Selects({ runs, chosen }: { runs: At<RunTrials[]>; chosen: TrialRef }) {
  const navigate = useNavigate();
  const run = runs.items().find(({ value }) => value.run === chosen.run);
  const trials = run?.get("trials").items() ?? [];
  const tasks = trials.filter(({ value }, i) => trials.findIndex((other) => other.value.task === value.task) === i);
  const inTask = trials.filter(({ value }) => value.task === chosen.task);
  const open = (of: string, summary: At<TrialSummary> | undefined) => {
    if (summary) void navigate(hrefOf({ run: of, ...summary.value }));
  };
  return (
    <>
      <Select
        label="실행"
        value={run ? chosen.run : null}
        onChange={(name) => {
          open(name, runs.items().find(({ value }) => value.run === name)?.get("trials").items()[0]);
        }}
      >
        {runs.items().map((r) => (
          <option key={r.path} value={r.value.run} data-at={r.get("label").path} data-as="text">
            {show("text", r.value.label)}
          </option>
        ))}
      </Select>
      <Select
        label="과제"
        value={inTask.length > 0 ? chosen.task : null}
        onChange={(task) => {
          open(chosen.run, tasks.find(({ value }) => value.task === task));
        }}
      >
        {tasks.map((t) => (
          <option key={t.path} value={t.value.task} data-at={t.get("task").path} data-as="taskName">
            {show("taskName", t.value.task)}
          </option>
        ))}
      </Select>
      <Select
        label="시행"
        value={inTask.some(({ value }) => String(value.trial) === chosen.trial) ? chosen.trial : null}
        onChange={(trial) => {
          open(chosen.run, inTask.find(({ value }) => String(value.trial) === trial));
        }}
      >
        {inTask.map((t) => (
          <option key={t.path} value={String(t.value.trial)} data-at={t.path} data-as="trialOption">
            {show("trialOption", t.value)}
          </option>
        ))}
      </Select>
    </>
  );
}

/** value가 null이면 주소의 것이 목록에 없는 것이다. */
function Select({ label, value, onChange, children }: { label: string; value: string | null; onChange: (value: string) => void; children: ReactNode[] }) {
  const id = useId();
  return (
    <div className={styles.select}>
      <label htmlFor={id}>{label}</label>
      <span className={styles.box}>
        <select
          id={id}
          value={value ?? ""}
          disabled={children.length === 0}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        >
          {value === null && (
            <option value="" disabled>
              고르지 않음
            </option>
          )}
          {children}
        </select>
        <Icon of="choose" size={16} />
      </span>
    </div>
  );
}
