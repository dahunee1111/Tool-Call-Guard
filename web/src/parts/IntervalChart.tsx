import type { ReactNode } from "react";
import type { Comparison, Num } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { drawn, Shown } from "../display/Shown.tsx";
import { AXIS, place } from "./axis.ts";
import { Badge } from "./Badge.tsx";
import { along, GridLines, TickNumbers } from "./Grid.tsx";
import styles from "./IntervalChart.module.css";

const TICKS = AXIS.ticks.map((tick) => ({ at: place(tick / 100), text: tick > 0 ? `+${String(tick)}` : String(tick) }));
/** 미리 정한 대표 비교의 역할 이름. */
export const MAIN = "대표";

const number = ({ value }: At<Num>) => {
  if (value.value === null) throw new Error("그릴 값이 없다");
  return value.value;
};

/** "+1.3%p (-2.7~+5.3)" */
export function DiffText({ at }: { at: At<Comparison> }) {
  return (
    <>
      <Shown at={at.get("diff")} as="points" />
      %p (<Shown at={at.get("interval").get("low")} as="points" />~<Shown at={at.get("interval").get("high")} as="points" />)
    </>
  );
}

/** 구간 그림의 한 묶음. 가로선이 구간, 점이 차이, 빨간 점선이 0이다. 값은 옆의 글로 읽힌다. */
export function IntervalChart({ caption, comparisons }: { caption: ReactNode; comparisons: At<Comparison>[] }) {
  return (
    <table role="table" className={styles.chart}>
      <caption>{caption}</caption>
      <tbody role="rowgroup">
        {comparisons.map((at) => {
          const interval = at.get("interval");
          const [low, high, diff] = [number(interval.get("low")), number(interval.get("high")), number(at.get("diff"))];
          const main = at.value.role === MAIN;
          return (
            <tr role="row" key={at.path}>
              <th role="rowheader" scope="row">
                <span>
                  <Shown at={at.get("compare_label")} as="text" /> -{" "}
                  {/* 기준선이 조건 A면 이름표 대신 "A"만 쓴다 */}
                  <Shown at={at.value.baseline === "A" ? at.get("baseline") : at.get("baseline_label")} as="text" />
                </span>{" "}
                <Badge yellow={main}>
                  <Shown at={at.get("role")} as="text" />
                </Badge>
              </th>
              <td role="cell">
                <span aria-hidden="true" className={styles.plot}>
                  <GridLines ticks={TICKS} zero="dashed" />
                  <span
                    className={styles.range}
                    style={{ left: along(place(low)), width: along(place(high) - place(low)) }}
                    {...drawn("range", interval, low, high)}
                  />
                  <span
                    className={[styles.point, main && styles.main].filter(Boolean).join(" ")}
                    style={{ left: along(place(diff)) }}
                    {...drawn("point", at.get("diff"), diff)}
                  />
                </span>
                <span className={styles.value}>
                  <DiffText at={at} />
                </span>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** 구간 그림 아래의 눈금. 값이 아니라 배치다. */
export function IntervalAxis() {
  return (
    <div aria-hidden="true" className={styles.axis}>
      <span className={styles.numbers}>
        <TickNumbers ticks={TICKS} />
      </span>
      <span className={styles.unit}>단위 %p</span>
    </div>
  );
}
