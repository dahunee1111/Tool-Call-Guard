import type { ReactNode } from "react";
import styles from "./Badge.module.css";

/** 딱지: 조건의 이름과 비교의 역할. 가드의 기본 설정과 대표 비교만 노랑이다. */
export function Badge({ yellow = false, children }: { yellow?: boolean; children: ReactNode }) {
  return <span className={[styles.badge, yellow && styles.yellow].filter(Boolean).join(" ")}>{children}</span>;
}
