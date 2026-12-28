import type { ReactNode } from "react";
import styles from "./Notice.module.css";

/** 안내 상자: 굵은 한 줄, 설명, 단추나 링크 하나. */
export function Notice({ title, action, children }: { title: string; action: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.notice}>
      <h2>{title}</h2>
      <p>{children}</p>
      <div>{action}</div>
    </div>
  );
}
