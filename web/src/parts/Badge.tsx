import type { ReactNode } from "react";
import styles from "./Badge.module.css";

/** 딱지: 조건의 이름, 비교의 역할, 게이트의 판정. 가드의 기본 설정과 대표 비교만 노랑이고, 차단만 빨강이다. 막지 않은 것은 점선이다. */
export function Badge({ yellow = false, alarm = false, dashed = false, children }: { yellow?: boolean; alarm?: boolean; dashed?: boolean; children: ReactNode }) {
  return <span className={[styles.badge, yellow && styles.yellow, alarm && styles.alarm, dashed && styles.dashed].filter(Boolean).join(" ")}>{children}</span>;
}
