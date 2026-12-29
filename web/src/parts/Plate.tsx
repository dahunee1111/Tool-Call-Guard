import type { At } from "../display/at.ts";
import { Shown } from "../display/Shown.tsx";
import styles from "./Plate.module.css";

/** 게이트의 번호판: G1. 번호는 응답에서 온다. */
export function GatePlate({ number }: { number: At<string> }) {
  return (
    <span className={`${styles.plate ?? ""} ${styles.gate ?? ""}`}>
      <Shown at={number} as="text" />
    </span>
  );
}

/** 차례의 번호판. */
export function Plate({ number }: { number: number }) {
  return (
    <div className={styles.plate} data-fixed="plate">
      {number}
    </div>
  );
}
