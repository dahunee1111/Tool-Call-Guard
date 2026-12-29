import type { ReactNode } from "react";
import styles from "./DarkBand.module.css";
import { Icon, IconPlate } from "./Icon.tsx";
import type { IconName } from "./icons.ts";

/** 어두운 띠: 노랑 큰 숫자들과, 선 아래의 경고 문단. */
export function DarkBand({ children, foot }: { children: ReactNode; foot: ReactNode }) {
  return (
    <section className={styles.band}>
      <div className={styles.numbers}>{children}</div>
      <div className={styles.foot}>
        <Icon of="caution" size={22} />
        {foot}
      </div>
    </section>
  );
}

export function BigNumber({ icon, value, title, dots, children }: { icon: IconName; value: ReactNode; title: ReactNode; dots: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.item}>
      <div className={styles.head}>
        <IconPlate of={icon} />
        <p className={styles.value}>{value}</p>
      </div>
      <p className={styles.title}>{title}</p>
      <div className={styles.dots}>{dots}</div>
      <p className={styles.note}>{children}</p>
    </div>
  );
}

/** 이름이 붙은 칸 그림 한 줄. */
export function DotRow({ name, children }: { name: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.row}>
      <span>{name}</span>
      {children}
    </div>
  );
}
