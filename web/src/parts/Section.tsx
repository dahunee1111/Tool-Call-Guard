import type { ReactNode } from "react";
import styles from "./Section.module.css";

interface Props {
  title?: string | ReactNode;
  /** 제목 아래의 설명. */
  lead?: ReactNode;
  tone?: "plain" | "panel";
  /** 결과의 첫 구역. 위아래 여백이 좁다. */
  first?: boolean;
  /** 개요의 두 구역. 제목과 내용의 사이가 조금 넓다. */
  roomy?: boolean;
  /** 게이트의 두 구역. 제목과 내용의 사이가 조금 좁다. */
  tight?: boolean;
  children: ReactNode;
}

/** 구역 하나: 흰 바탕이나 패널 바탕, 제목, 설명, 내용. */
export function Section({ title, lead, tone = "plain", first = false, roomy = false, tight = false, children }: Props) {
  return (
    <section className={[styles.section, styles[tone], first && styles.first, roomy && styles.roomy, tight && styles.tight].filter(Boolean).join(" ")}>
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
