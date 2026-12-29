import type { RecoveryRow } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { drawn, Fraction, Shown } from "../display/Shown.tsx";
import { along, GridLines, TickNumbers } from "./Grid.tsx";
import styles from "./RateChart.module.css";

const TICKS = [0, 25, 50, 75, 100].map((percent) => ({ at: percent / 100, text: `${String(percent)}%` }));

/** 통과 비율 그림: 막대가 비율, 겹친 가는 선이 구간이다. guard는 노란 막대로 그릴 조건이다. */
export function RateChart({ labelledBy, rows, guard }: { labelledBy: string; rows: At<RecoveryRow>[]; guard: string }) {
  return (
    <div className={styles.figure}>
      <table role="table" className={styles.chart} aria-labelledby={labelledBy}>
        <tbody role="rowgroup">
          {rows.map((row, i) => {
            const [rate, interval] = [row.get("rate"), row.get("interval")];
            const [low, high] = [interval.get("low"), interval.get("high")];
            const [from, to] = [low.value.value ?? 0, high.value.value ?? 0];
            const look = row.value.condition === guard ? styles.guard : i > 0 ? styles.second : undefined;
            return (
              <tr role="row" key={row.path}>
                <th role="rowheader" scope="row">
                  <Shown at={row.get("label")} as="text" />
                </th>
                <td role="cell">
                  <GridLines ticks={TICKS} />
                  <span
                    aria-hidden="true"
                    className={[styles.bar, look].filter(Boolean).join(" ")}
                    style={{ width: along(rate.value.value ?? 0) }}
                    {...drawn("bar", rate, rate.value.value)}
                  />
                  <span
                    aria-hidden="true"
                    className={styles.interval}
                    style={{ left: along(from), width: along(to - from) }}
                    {...drawn("interval", interval, from, to)}
                  />
                  <span className={styles.value}>
                    <b>
                      <Fraction part={row.get("passed")} whole={row.get("n")} />
                    </b>{" "}
                    <span>
                      <Shown at={rate} as="percent" /> (<Shown at={low} as="tenths" />~<Shown at={high} as="tenths" />)
                    </span>
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div aria-hidden="true" className={styles.axis}>
        <span>
          <TickNumbers ticks={TICKS} />
        </span>
      </div>
    </div>
  );
}
