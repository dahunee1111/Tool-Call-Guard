import { useId, type ReactNode } from "react";
import type { Load } from "../api/source.ts";
import type { GatesOut } from "../api/types.ts";
import type { Build } from "../build.ts";
import type { At } from "../display/at.ts";
import { Claim, Fraction, Shown } from "../display/Shown.tsx";
import { ArrowLink } from "../parts/Action.tsx";
import { BigNumber, DarkBand } from "../parts/DarkBand.tsx";
import { Dots } from "../parts/Dots.tsx";
import { BarLegend, GateTable } from "../parts/GateTable.tsx";
import { IconPlate } from "../parts/Icon.tsx";
import type { IconName } from "../parts/icons.ts";
import { Note, Section } from "../parts/Section.tsx";
import { VerdictStamp } from "../parts/Stamp.tsx";
import styles from "./Gates.module.css";
import { LoadedScreen } from "./Screen.tsx";

export function Gates({ build, load }: { build: Build; load: Load<GatesOut> }) {
  return (
    <LoadedScreen
      name="게이트"
      build={build}
      load={load}
      lead={<p>게이트 하나는 정책 문장 하나를 코드로 옮긴 검사입니다. 쓰기 호출이 올 때마다 해당하는 게이트가 세 가지 판정 가운데 하나를 냅니다.</p>}
    >
      {(at) => (
        <>
          <Verdicts />
          <SevenGates at={at} />
          <Accuracy at={at} />
          <NotSeen at={at} />
        </>
      )}
    </LoadedScreen>
  );
}

function Verdicts() {
  return (
    <Section>
      <ul className={styles.verdicts}>
        <Verdict icon="passed" stamp={<VerdictStamp of="통과" />} title="정책에 맞습니다">
          호출을 도구에 전달합니다.
        </Verdict>
        <Verdict icon="blocked" stamp={<VerdictStamp of="차단" alarm />} title="정책을 어깁니다">
          실행하지 않습니다. 이유와 고치는 법을 에이전트에게 돌려줍니다.
        </Verdict>
        <Verdict icon="undecided" stamp={<VerdictStamp of="판정 불가" dashed />} title="가진 정보로는 정할 수 없습니다">
          측정에서는 통과시키고 기록했습니다. 실제 서비스에서는 사람의 승인으로 넘깁니다.
        </Verdict>
      </ul>
    </Section>
  );
}

function Verdict({ icon, stamp, title, children }: { icon: IconName; stamp: ReactNode; title: string; children: ReactNode }) {
  return (
    <li>
      <div className={styles.head}>
        <IconPlate of={icon} />
        {stamp}
      </div>
      <b>{title}</b>
      <p>{children}</p>
    </li>
  );
}

function SevenGates({ at }: { at: At<GatesOut> }) {
  const id = useId();
  const scope = at.get("scope");
  return (
    <Section
      tone="panel"
      tight
      title={
        <span id={id}>
          <Claim id="seven-gates">게이트 일곱 개</Claim>
        </span>
      }
    >
      <GateTable labelledBy={id} gates={at.get("gates")} totals={at.get("totals")} />
      <Note>
        <BarLegend />
        측정 실행 <Shown at={scope.get("runs")} as="count" />개의 쓰기 호출 <Shown at={scope.get("write_calls")} as="count" />개를 센 값입니다.{" "}
        <Claim id="recorded-counted">기록만 하는 조건에서 막았을 호출도 차단으로 셌습니다.</Claim>
      </Note>
    </Section>
  );
}

function Accuracy({ at }: { at: At<GatesOut> }) {
  const [precision, gold, scope] = [at.get("precision"), at.get("gold_replay"), at.get("scope")];
  return (
    <DarkBand
      foot={
        <p>
          <b>읽을 때 주의</b>{" "}
          <Claim id="few-gates-blocked">
            차단은 게이트 <Shown at={scope.get("blocking_gates")} as="count" />개와 과제 <Shown at={scope.get("blocked_tasks")} as="count" />개에서만
            나왔습니다. 나머지 게이트 <Shown at={at} as="gatesWithoutBlocks" />개가 얼마나 정확한지는 이 자료로 말할 수 없습니다.
          </Claim>
        </p>
      }
    >
      <BigNumber
        icon="blocksRight"
        title={<Claim id="blocks-right">차단 판정이 옳았습니다</Claim>}
        value={<Fraction part={precision.get("correct")} whole={precision.get("total")} />}
        dots={<Dots filled={precision.get("correct")} total={precision.get("total")} guard wide />}
      >
        <Claim id="blocks-right">막았거나 막았을 호출 전부를 정책 원문과 초기 DB로 다시 판정했습니다.</Claim>
      </BigNumber>
      <BigNumber
        icon="goldCalls"
        title="정답 호출을 잘못 막은 수"
        value={<Fraction part={gold.get("blocked")} whole={gold.get("total")} />}
        dots={<Dots filled={gold.get("blocked")} total={gold.get("total")} guard wide />}
      >
        과제의 정답 쓰기 호출을 게이트에 넣어 본 결과입니다.
      </BigNumber>
    </DarkBand>
  );
}

function NotSeen({ at }: { at: At<GatesOut> }) {
  const failures = at.get("unjudged_failures");
  return (
    <Section tight title="게이트가 보지 않는 것" lead="게이트는 쓰기 호출이 정책을 어기는지만 봅니다. 아래 네 가지는 보지 않습니다.">
      <ul className={styles.unseen}>
        <Unseen icon="wrongRefusal" name="잘못된 거절">
          해 줘야 할 일을 거절하는 것
        </Unseen>
        <Unseen icon="wrongArgument" name="인자 오류">
          호출의 인자를 틀리는 것
        </Unseen>
        <Unseen icon="omission" name="누락">
          해야 할 작업을 빠뜨리는 것
        </Unseen>
        <Unseen icon="uncovered" name="옮기지 않은 규칙">
          게이트로 옮기지 않은 정책 문장을 어기는 호출
        </Unseen>
      </ul>
      <p className={styles.numbers}>
        <Claim id="failures-unjudged">
          <Shown at={failures.get("scope").get("name")} as="text" />의 실패 <Shown at={failures.get("total")} as="count" />개 가운데{" "}
          <Shown at={failures.get("count")} as="count" />개는 게이트가 판정하지 않는 종류였습니다.
        </Claim>{" "}
        <Claim id="destination-ran">
          시험 집합에서는 예약의 목적지를 바꾼 호출이 <Shown at={at.get("uncovered_trials")} as="count" />개 시행에서 그대로 실행됐습니다.
        </Claim>
      </p>
      <div>
        <ArrowLink to="/limits">한계 읽기</ArrowLink>
      </div>
    </Section>
  );
}

function Unseen({ icon, name, children }: { icon: IconName; name: string; children: ReactNode }) {
  return (
    <li>
      <IconPlate of={icon} size={40} white />
      <div>
        <h3>{name}</h3>
        <p>{children}</p>
      </div>
    </li>
  );
}
