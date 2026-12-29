import type { At } from "../display/at.ts";
import type { StepDecision } from "../api/types.ts";
import { stampOf } from "../display/steps.ts";
import { Shown } from "../display/Shown.tsx";
import styles from "./Stamp.module.css";

/** 도장. 차단만 빨강이고, 뜻은 글자로 읽힌다. */
export function CallStamp({ blocked }: { blocked: At<boolean> }) {
  return (
    <span className={`${styles.stamp ?? ""} ${styles.small ?? ""} ${blocked.value ? (styles.red ?? "") : ""}`}>
      <Shown at={blocked} as="blocked" />
    </span>
  );
}

/** 게이트의 판정 셋을 설명하는 도장. 호출의 판정이 아니라 정해진 글이다. */
export function VerdictStamp({ of, alarm = false, dashed = false }: { of: string; alarm?: boolean; dashed?: boolean }) {
  return <span className={[styles.stamp, styles.small, alarm && styles.red, dashed && styles.dashed].filter(Boolean).join(" ")}>{of}</span>;
}

/** 게이트가 판정한 호출의 도장. 기록만 한 차단과 판정 불가는 점선이다. */
export function DecisionStamp({ decision }: { decision: At<StepDecision> }) {
  const { alarm, dashed } = stampOf(decision.value);
  const look = [styles.stamp, styles.small, alarm && styles.red, dashed && styles.dashed].filter(Boolean).join(" ");
  return (
    <span className={look}>
      <Shown at={decision} as="stamp" />
    </span>
  );
}

export function PassedStamp({ passed }: { passed: At<boolean> }) {
  return (
    <span className={styles.stamp}>
      <Shown at={passed} as="passed" />
    </span>
  );
}

export function HeldStamp({ held }: { held: At<boolean> }) {
  return (
    <span className={`${styles.stamp ?? ""} ${styles.small ?? ""}`}>
      <Shown at={held} as="held" />
    </span>
  );
}
