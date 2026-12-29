import type { ReactNode } from "react";
import styles from "./Ticket.module.css";

/** 탑승권: 왼쪽 번호 칸, 절취선, 오른쪽 내용. notice는 에이전트에게 보낸 게이트 안내(노랑)다. low와 flat은 실행 기록의 낮은 것이다. */
export function Ticket({ stub, notice = false, low = false, flat = false, children }: { stub: ReactNode; notice?: boolean; low?: boolean; flat?: boolean; children: ReactNode }) {
  return (
    <div className={[styles.ticket, notice && styles.notice, low && styles.low, flat && styles.flat].filter(Boolean).join(" ")}>
      <div className={styles.stub}>{stub}</div>
      <div className={styles.body}>{children}</div>
    </div>
  );
}

export function CallNumber({ number, label = "호출" }: { number: number; label?: string }) {
  return (
    <>
      <span>{label}</span>
      <span className={styles.number} data-fixed="call">
        {number}
      </span>
    </>
  );
}
