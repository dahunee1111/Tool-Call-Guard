import type { ReactNode } from "react";
import styles from "./Ticket.module.css";

/** 탑승권: 왼쪽 번호 칸, 절취선, 오른쪽 내용. notice는 에이전트에게 보낸 게이트 안내(노랑)다. */
export function Ticket({ stub, notice = false, children }: { stub: ReactNode; notice?: boolean; children: ReactNode }) {
  return (
    <div className={`${styles.ticket ?? ""} ${notice ? (styles.notice ?? "") : ""}`}>
      <div className={styles.stub}>{stub}</div>
      <div className={styles.body}>{children}</div>
    </div>
  );
}

export function CallNumber({ number }: { number: number }) {
  return (
    <>
      <span>호출</span>
      <span className={styles.number} data-fixed="call">
        {number}
      </span>
    </>
  );
}
