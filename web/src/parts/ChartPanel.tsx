import { useId, type ReactNode } from "react";
import styles from "./ChartPanel.module.css";
import { Icon } from "./Icon.tsx";
import type { IconName } from "./icons.ts";

interface Props {
  icon: IconName;
  title: ReactNode;
  /** 머리줄 오른쪽의 범위. */
  scope: ReactNode;
  /** 바닥줄의 설명. */
  foot?: ReactNode;
  /** 표를 여백 없이 넣는다. */
  flush?: boolean;
  /** 표의 이름으로 쓸 제목의 id를 받는다. */
  children: (titleId: string) => ReactNode;
}

/** 그래프 판: 검은 머리줄, 본문, 패널 색 바닥줄. */
export function ChartPanel({ icon, title, scope, foot, flush = false, children }: Props) {
  const id = useId();
  return (
    <div className={styles.panel}>
      <div className={styles.head}>
        <span className={styles.title}>
          <Icon of={icon} size={18} />
          <span id={id}>{title}</span>
        </span>
        <span className={styles.scope}>{scope}</span>
      </div>
      <div className={flush ? styles.flush : styles.body}>{children(id)}</div>
      {foot !== undefined && <div className={styles.foot}>{foot}</div>}
    </div>
  );
}
