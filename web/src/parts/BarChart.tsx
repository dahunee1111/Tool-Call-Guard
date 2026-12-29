import type { ReactNode } from "react";
import type { Num } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { drawn } from "../display/Shown.tsx";
import styles from "./BarChart.module.css";
import { along, GridLines, TickNumbers } from "./Grid.tsx";
import { ticksUpTo } from "./ticks.ts";

export interface Bar {
  name: ReactNode;
  /** 막대의 길이가 되는 값. */
  at: At<Num>;
  /** 막대 옆의 글. */
  text: ReactNode;
  /** 빨강. 가드를 켰는데 실행된 위반과 정책 위반에만 쓴다. */
  alarm?: boolean;
  /** 값 가운데 빗금을 겹칠 몫. */
  part?: At<Num>;
  /** 값이 0일 때 숫자판 옆에 쓰는 이유. */
  zeroReason?: ReactNode;
}

interface Props {
  /** 표의 이름이 되는 요소의 id. */
  labelledBy: string;
  bars: Bar[];
  /** 길이가 100%인 값. 눈금을 같이 쓰는 그림에는 같은 값을 준다. */
  full: number;
  unit: string;
  /** 이름 칸과 값 글자의 자리가 넓은 그림. */
  wide?: boolean;
}

/** 가로 막대 그림. 표로 읽히고, 막대와 눈금은 장식이다. 값이 0이면 막대 대신 노란 숫자판이다. */
export function BarChart({ labelledBy, bars, full, unit, wide = false }: Props) {
  const ticks = ticksUpTo(full).map((tick) => ({ at: full === 0 ? 0 : tick / full, text: String(tick) }));
  return (
    <div className={wide ? styles.wide : styles.counts}>
      {/* display를 바꾼 표는 표로 읽지 않는 브라우저가 있어 역할을 적는다 */}
      <table role="table" className={styles.chart} aria-labelledby={labelledBy}>
        <tbody role="rowgroup">
          {bars.map(({ name, at, text, alarm = false, part, zeroReason }) => (
            <tr role="row" key={at.path}>
              <th role="rowheader" scope="row">
                {name}
              </th>
              <td role="cell">
                <GridLines ticks={ticks} />
                {at.value.value === 0 ? (
                  <>
                    <span className={styles.zero}>{text}</span>
                    {zeroReason !== undefined && <span className={styles.text}>{zeroReason}</span>}
                  </>
                ) : (
                  <>
                    <span
                      aria-hidden="true"
                      className={[styles.bar, alarm && styles.alarm].filter(Boolean).join(" ")}
                      style={{ width: along((at.value.value ?? 0) / full) }}
                      {...drawn("bar", at, at.value.value)}
                    >
                      {part && <Part at={part} whole={at.value.value ?? 0} />}
                    </span>
                    <span className={styles.text}>{text}</span>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div aria-hidden="true" className={styles.axis}>
        <span>
          <TickNumbers ticks={ticks} />
          <span className={styles.unit}>{unit}</span>
        </span>
      </div>
    </div>
  );
}

function Part({ at, whole }: { at: At<Num>; whole: number }) {
  const value = at.value.value ?? 0;
  if (value === 0) return null;
  return <span className={styles.part} style={{ width: `${String((value / whole) * 100)}%` }} {...drawn("part", at, value)} />;
}
