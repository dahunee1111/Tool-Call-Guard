import type { ReactNode } from "react";
import styles from "./DarkBand.module.css";

/** 어두운 띠: 노랑 큰 숫자들과, 선 아래의 긴 글. */
export function DarkBand({ children, foot }: { children: ReactNode; foot: ReactNode }) {
  return (
    <section className={styles.band}>
      <div className={styles.numbers}>{children}</div>
      <div className={styles.foot}>{foot}</div>
    </section>
  );
}

export function BigNumber({ value, title, children }: { value: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className={styles.item}>
      <p className={styles.value}>{value}</p>
      <p className={styles.title}>{title}</p>
      <p className={styles.note}>{children}</p>
    </div>
  );
}
