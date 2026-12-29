import type { ReactNode } from "react";
import { IconPlate } from "../parts/Icon.tsx";
import type { IconName } from "../parts/icons.ts";
import styles from "./Notice.module.css";

/** 안내 상자: 왼쪽에 그림 기호 판, 오른쪽에 굵은 한 줄, 설명, 단추나 링크 하나. */
export function Notice({ icon, title, action, children }: { icon: IconName; title: string; action: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.notice}>
      <IconPlate of={icon} />
      <div>
        <h2>{title}</h2>
        <p>{children}</p>
        <div>{action}</div>
      </div>
    </div>
  );
}
