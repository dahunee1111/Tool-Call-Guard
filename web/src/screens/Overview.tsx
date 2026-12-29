import type { ReactNode } from "react";
import type { Load } from "../api/source.ts";
import type { Comparison, ExampleCall, OverviewOut } from "../api/types.ts";
import type { Build } from "../build.ts";
import type { At } from "../display/at.ts";
import { Claim, Figure, Fraction, Shown, ShownCode } from "../display/Shown.tsx";
import { ArrowLink, ButtonLink } from "../parts/Action.tsx";
import { BigNumber, DarkBand, DotRow } from "../parts/DarkBand.tsx";
import { Dots } from "../parts/Dots.tsx";
import { FlowDiagram } from "../parts/FlowDiagram.tsx";
import { Icon, IconPlate } from "../parts/Icon.tsx";
import type { IconName } from "../parts/icons.ts";
import { DiffText } from "../parts/IntervalChart.tsx";
import { Plate } from "../parts/Plate.tsx";
import { Section } from "../parts/Section.tsx";
import { CallStamp } from "../parts/Stamp.tsx";
import { CallNumber, Ticket } from "../parts/Ticket.tsx";
import styles from "./Overview.module.css";
import { LoadedScreen } from "./Screen.tsx";

export function Overview({ build, load }: { build: Build; load: Load<OverviewOut> }) {
  return (
    <LoadedScreen
      name="개요"
      title="에이전트의 도구 호출을 실행 전에 검사합니다"
      home
      build={build}
      load={load}
      lead={(at) => (
        <>
          <p>
            LLM 에이전트가 예약을 바꾸거나 환불을 실행하기 전에, 가드가 그 호출을 정책 게이트 <Shown at={at.get("gate_count")} as="count" />
            개로 검사합니다. 정책을 어기면 막고, 이유와 고치는 방법을 돌려줍니다.
          </p>
          <div className={styles.buttons}>
            <ButtonLink to="/results" after="onward">
              결과 보기
            </ButtonLink>
            <ButtonLink to="/runs" plain before="openRuns">
              실행 기록 열기
            </ButtonLink>
          </div>
        </>
      )}
    >
      {(at) => (
        <>
          <Example at={at.get("example")} />
          <Findings at={at} />
          <HowItWorks gateCount={at.get("gate_count")} />
          <HowMeasured at={at} />
        </>
      )}
    </LoadedScreen>
  );
}

function Example({ at }: { at: At<OverviewOut["example"]> }) {
  const [first, second] = [at.get("calls").item(0), at.get("calls").item(1)];
  const notice = at.get("notice");
  const { run, task, trial } = at.value.ref;
  return (
    <Section>
      <div className={styles.example}>
        <div className={styles.title}>
          <IconPlate of="example" size={36} />
          <h2>실제 실행 기록에서: 호출 한 장이 게이트를 지나는 과정</h2>
        </div>
        <div className={styles.tickets}>
          <CallTicket number={1} at={first} />
          <Then />
          <Ticket
            notice
            stub={
              <>
                <span>게이트</span>
                <span>안내</span>
              </>
            }
          >
            <p className={styles.notice}>
              <b>이유</b> <Shown at={notice.get("reason")} as="sentence" />
            </p>
            <p className={styles.notice}>
              <b>고치는 법</b> <Shown at={notice.get("fix")} as="sentence" />
            </p>
            <p className={styles.gate}>
              <ShownCode at={notice.get("gate_id")} as="text" />, 정책 <Shown at={notice.get("policy_line")} as="policyLine" />
            </p>
          </Ticket>
          <Then />
          <CallTicket number={2} at={second} />
        </div>
        <div className={styles.about}>
          <p>
            <Claim id="example">
              집중 실험 조건 E, 과제 <Shown at={at.get("ref").get("task")} as="text" />의 한 시행입니다.
            </Claim>{" "}
            메시지는 한국어로 옮겼습니다.
          </p>
          <ArrowLink small to={`/runs/${run}/${task}/${String(trial)}`}>
            이 기록 전체 보기
          </ArrowLink>
        </div>
      </div>
    </Section>
  );
}

/** 탑승권 사이의 화살표. 좁으면 아래를 향한다. */
function Then() {
  return (
    <span className={styles.then}>
      <Icon of="next" size={28} />
    </span>
  );
}

function CallTicket({ number, at }: { number: number; at: At<ExampleCall> }) {
  return (
    <Ticket stub={<CallNumber number={number} />}>
      <ShownCode at={at.get("tool")} as="text" />
      <p className={styles.lines}>
        {at.get("lines").items().map((line) => (
          <span key={line.path}>
            <Shown at={line} as="sentence" />
          </span>
        ))}
      </p>
      <div className={styles.stamp}>
        <CallStamp blocked={at.get("blocked")} />
      </div>
    </Ticket>
  );
}

function Findings({ at }: { at: At<OverviewOut> }) {
  const violations = at.get("covered_violations");
  const [off, on] = [violations.item(0), violations.item(1)]; // 조건 A와 E다 (claims.ts의 dev-violations)
  const [blockOnly, guarded] = [at.get("recovery").item(0), at.get("recovery").item(1)]; // 조건 C와 E다 (recovery-c-e)
  const gold = at.get("gold_replay");
  const main = at.get("main_comparisons");
  const [before, after] = [off.get("violation_trials"), on.get("violation_trials")];
  return (
    <DarkBand
      foot={
        <>
          <p>
            <b>보이지 못한 것</b>{" "}
            <Claim id="not-raised">
              최종 통과율은 올리지 못했습니다. 개발 집합 <Difference at={main.item(0)} />, 시험 집합 <Difference at={main.item(1)} />로 두 구간 모두 0을
              포함합니다.
            </Claim>{" "}
            <Claim id="uncovered-total">
              게이트가 다루지 않는 위반은 가드를 켠 조건에서도 실행됐습니다. 시험 집합의 세 조건을 합쳐{" "}
              <Shown at={at.get("uncovered_trials")} as="count" />개 시행입니다.
            </Claim>
          </p>
          <ArrowLink to="/limits">한계 읽기</ArrowLink>
        </>
      }
    >
      <BigNumber
        icon="covered"
        title="게이트가 다루는 위반이 실행된 시행"
        dots={
          <>
            <DotRow name={<Claim id="dev-violations">기록만 할 때</Claim>}>
              <Dots filled={before} total={before} />
            </DotRow>
            <DotRow name={<Claim id="dev-violations">막을 때</Claim>}>
              <Dots filled={after} total={before} guard />
            </DotRow>
          </>
        }
        value={
          <Figure
            spoken={
              <>
                <Shown at={before} as="count" />개에서 <Shown at={after} as="count" />개로
              </>
            }
          >
            <Shown at={before} as="count" /> → <Shown at={after} as="count" />
          </Figure>
        }
      >
        <Claim id="dev-violations">
          개발 집합 <Shown at={off.get("n_trials")} as="count" />시행 가운데 기록만 할 때 <Shown at={before} as="count" />개, 막을 때{" "}
          <Shown at={after} as="count" />개입니다.
        </Claim>
      </BigNumber>
      <BigNumber
        icon="recovery"
        title="막힌 뒤 과제를 제대로 끝낸 시행"
        value={<Fraction part={guarded.get("passed")} whole={guarded.get("n")} />}
        dots={
          <>
            <DotRow name={<Shown at={guarded.get("label")} as="text" />}>
              <Dots filled={guarded.get("passed")} total={guarded.get("n")} guard />
            </DotRow>
            <DotRow name={<Shown at={blockOnly.get("label")} as="text" />}>
              <Dots filled={blockOnly.get("passed")} total={blockOnly.get("n")} />
            </DotRow>
          </>
        }
      >
        <Claim id="recovery-c-e">
          이유와 고치는 법을 줄 때입니다. 막기만 하면 <Fraction part={blockOnly.get("passed")} whole={blockOnly.get("n")} />입니다.
        </Claim>
      </BigNumber>
      <BigNumber
        icon="goldCalls"
        title="정답 호출을 잘못 막은 수"
        value={<Fraction part={gold.get("blocked")} whole={gold.get("total")} />}
        dots={<Dots filled={gold.get("blocked")} total={gold.get("total")} guard />}
      >
        <Claim id="gold-split">
          개발 <Shown at={gold.get("dev_total")} as="count" />개, 시험 <Shown at={gold.get("test_total")} as="count" />개의 정답 쓰기 호출을 게이트에 넣어 봤습니다.
        </Claim>
      </BigNumber>
    </DarkBand>
  );
}

function Difference({ at }: { at: At<Comparison> }) {
  return <DiffText at={at} />;
}

function HowItWorks({ gateCount }: { gateCount: At<number> }) {
  return (
    <Section
      roomy
      title="어떻게 동작하나요"
      lead="에이전트가 도구를 부르면 가드가 먼저 받습니다. 정책에 맞으면 도구로 넘기고, 어기면 실행하지 않고 에이전트에게 되돌립니다."
    >
      <FlowDiagram gateCount={gateCount} />
      <div className={styles.points}>
        <Point icon="writesOnly" title="쓰기 호출만 검사합니다">
          조회 같은 읽기 호출은 그대로 지나갑니다. 예약, 취소, 변경처럼 상태를 바꾸는 호출만 게이트를 거칩니다.
        </Point>
        <Point icon="notRun" title="막은 호출은 실행되지 않습니다">
          도구에 전달하지 않습니다. 에이전트는 이유와 고치는 법을 받고 다시 계획합니다.
        </Point>
        <Point icon="airline" title="항공 예약은 실험에 쓴 예제입니다">
          게이트는 정책 문서에서 만듭니다. 다른 업무에는 그 업무의 정책으로 만든 게이트를 넣습니다.
        </Point>
      </div>
    </Section>
  );
}

function HowMeasured({ at }: { at: At<OverviewOut> }) {
  const [tasks, spend] = [at.get("tasks"), at.get("spend")];
  return (
    <Section roomy tone="panel" title="어떻게 쟀나요">
      <div className={styles.steps}>
        <Step number={1} icon="decidedFirst" title="비교를 먼저 정했습니다">
          결과를 보기 전에 비교할 조건, 지표, 통계 방법을 문서로 고정했습니다.
        </Step>
        <Step number={2} icon="frozenCode" title="코드를 고정했습니다">
          측정 코드에 태그와 해시를 걸었습니다. 바꾸면 모든 실행을 다시 돌려야 합니다.
        </Step>
        <Step number={3} icon="testOnce" title={<Claim id="test-once">시험 과제는 한 번만 열었습니다</Claim>}>
          개발 <Shown at={tasks.get("dev")} as="count" />과제로 준비하고,{" "}
          <Claim id="test-once">
            시험 <Shown at={tasks.get("test")} as="count" />과제는 마지막에 한 번 돌렸습니다.
          </Claim>
        </Step>
        <Step number={4} icon="published" title="기록을 전부 공개했습니다">
          시험 집합의 실행 기록, 비용, 한계를 저장소에 올렸습니다.
        </Step>
      </div>
      <div className={styles.spend}>
        <Icon of="spend" size={20} />
        <p>
          유료 실행 <Shown at={spend.get("runs")} as="count" />번, 모델 호출 <Shown at={spend.get("calls")} as="count" />번, 비용{" "}
          <Shown at={spend.get("cost")} as="dollars" />입니다. 청구 화면의 토큰 수와 호출 기록이 같습니다.
        </p>
      </div>
    </Section>
  );
}

interface ItemProps {
  icon: IconName;
  title: ReactNode;
  children: ReactNode;
}

function Point({ icon, title, children }: ItemProps) {
  return (
    <div className={styles.point}>
      <IconPlate of={icon} />
      <div>
        <h3>{title}</h3>
        <p>{children}</p>
      </div>
    </div>
  );
}

function Step({ number, icon, title, children }: ItemProps & { number: number }) {
  return (
    <div className={styles.step}>
      <div>
        <Plate number={number} />
        <Icon of={icon} size={24} />
      </div>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}
