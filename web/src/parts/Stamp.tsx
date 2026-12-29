import type { At } from "../display/at.ts";
import { Shown } from "../display/Shown.tsx";
import styles from "./Stamp.module.css";

/** 도장. 차단만 빨강이고, 뜻은 글자로 읽힌다. */
export function CallStamp({ blocked }: { blocked: At<boolean> }) {
  return (
    <span className={`${styles.stamp ?? ""} ${blocked.value ? (styles.red ?? "") : ""}`}>
      <Shown at={blocked} as="blocked" />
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
