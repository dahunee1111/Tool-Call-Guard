import type { ReactNode } from "react";
import type { Num } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { drawn } from "../display/Shown.tsx";
import styles from "./BarChart.module.css";

export interface Bar {
  name: ReactNode;
  /** 막대의 길이가 되는 값. */
  at: At<Num>;
  /** 막대 옆의 글. */
  text: ReactNode;
  /** alarm(빨강)은 가드를 켰는데 실행된 위반과 정책 위반에만 쓴다. */
  look?: "plain" | "alarm" | "middle" | "faint";
  /** 값이 0일 때 숫자판 옆에 쓰는 이유. */
  zeroReason?: ReactNode;
}

interface Props {
  caption: ReactNode;
  bars: Bar[];
  /** 길이가 100%인 값. 눈금을 같이 쓰는 그림에는 같은 값을 준다. */
  full: number;
  /** wide는 이름 칸이 넓은 그림, fractions는 옆의 글이 "18 / 19"인 그림이다. */
  shape?: "counts" | "wide" | "fractions";
  note: ReactNode;
}

/** 가로 막대 그림. 표로 읽히고, 막대는 칸의 장식이다. 값이 0이면 막대 대신 노란 숫자판이다. */
export function BarChart({ caption, bars, full, shape = "counts", note }: Props) {
  return (
    <div className={`${styles.figure ?? ""} ${styles[shape] ?? ""}`}>
      {/* display를 바꾼 표는 표로 읽지 않는 브라우저가 있어 역할을 적는다 */}
      <table role="table" className={styles.chart}>
        <caption>{caption}</caption>
        <tbody role="rowgroup">
          {bars.map(({ name, at, text, look = "plain", zeroReason }) => (
            <tr role="row" key={at.path}>
              <th role="rowheader" scope="row">
                {name}
              </th>
              <td role="cell">
                {at.value.value === 0 ? (
                  <>
                    <span className={styles.zero}>{text}</span>
                    {zeroReason !== undefined && <span className={styles.text}>{zeroReason}</span>}
                  </>
                ) : (
                  <>
                    <span
                      aria-hidden="true"
                      className={`${styles.bar ?? ""} ${styles[look] ?? ""}`}
                      style={{ width: `calc((100% - var(--room)) * ${String((at.value.value ?? 0) / full)})` }}
                      {...drawn("bar", at, at.value.value)}
                    />
                    <span className={styles.text}>{text}</span>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className={styles.note}>{note}</p>
    </div>
  );
}
