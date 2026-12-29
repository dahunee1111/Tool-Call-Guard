import type { ReactNode } from "react";
import styles from "./DataTable.module.css";

/** 표: 먹색 머리행, 가로줄, 강조할 행은 노랑. */
export function DataTable({ caption, head, children }: { caption: ReactNode; head: ReactNode[]; children: ReactNode }) {
  return (
    <table className={styles.table}>
      <caption>{caption}</caption>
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

/** 머리행 없이 이름과 값만 있는 표. */
export function FactTable({ label, rows }: { label: string; rows: [name: string, value: ReactNode][] }) {
  return (
    <table className={`${styles.table ?? ""} ${styles.facts ?? ""}`} aria-label={label}>
      <tbody>
        {rows.map(([name, value]) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            <td>{value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
