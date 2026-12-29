import type { ReactNode } from "react";
import styles from "./DataTable.module.css";
import { Icon } from "./Icon.tsx";
import type { IconName } from "./icons.ts";

/** 표: 먹색 머리행, 가로줄, 강조할 행은 노랑. 그래프 판 안에 넣고, 이름은 판의 제목이다. */
export function DataTable({ labelledBy, head, children }: { labelledBy: string; head: ReactNode[]; children: ReactNode }) {
  return (
    <table className={`${styles.table ?? ""} ${styles.numbers ?? ""}`} aria-labelledby={labelledBy}>
      <thead>
        <tr>
          {head.map((name, i) => (
            <th key={i} scope="col">
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

export function DataRow({ name, highlight = false, children }: { name: ReactNode; highlight?: boolean; children: ReactNode }) {
  return (
    <tr className={highlight ? styles.highlight : undefined}>
      <th scope="row">{name}</th>
      {children}
    </tr>
  );
}

/** 머리행 없이 이름과 값만 있는 표. 이름 앞의 기호는 좁으면 숨긴다. */
export function FactTable({ label, rows }: { label: string; rows: [icon: IconName, name: string, value: ReactNode][] }) {
  return (
    <table className={`${styles.table ?? ""} ${styles.facts ?? ""}`} aria-label={label}>
      <tbody>
        {rows.map(([icon, name, value]) => (
          <tr key={name}>
            <th scope="row">
              <span className={styles.fact}>
                <Icon of={icon} size={18} />
                {name}
              </span>
            </th>
            <td>{value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
