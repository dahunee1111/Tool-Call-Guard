import type { ReactNode } from "react";
import styles from "./Section.module.css";

interface Props {
  title?: string | ReactNode;
  /** 제목 아래의 설명. */
  lead?: ReactNode;
  tone?: "plain" | "panel";
  /** 개요의 넓은 구역 (위아래 64px, 사이 28px). */
  wide?: boolean;
  children: ReactNode;
}

/** 구역 하나: 흰 바탕이나 패널 바탕, 제목, 설명, 내용. */
export function Section({ title, lead, tone = "plain", wide = false, children }: Props) {
  return (
    <section className={[styles.section, styles[tone], wide && styles.wide].filter(Boolean).join(" ")}>
      {title !== undefined && <h2>{title}</h2>}
      {lead !== undefined && <p className={styles.lead}>{lead}</p>}
      {children}
    </section>
  );
}

/** 그림과 표 아래의 작은 설명. */
export function Note({ children }: { children: ReactNode }) {
  return <p className={styles.note}>{children}</p>;
}
