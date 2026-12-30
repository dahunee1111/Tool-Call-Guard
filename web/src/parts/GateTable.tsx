import type { GatesOut, Num } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { drawn, Shown, ShownCode } from "../display/Shown.tsx";
import table from "./DataTable.module.css";
import styles from "./GateTable.module.css";
import { Icon } from "./Icon.tsx";
import { targetIcon } from "./pickIcon.ts";
import { GatePlate } from "./Plate.tsx";

type Gate = GatesOut["gates"][number];

/** 게이트마다 한 행. 1000px보다 좁으면 정책 줄, 대상, 검사를 숨긴다. 휴대폰에서는 막대도 숨기고 게이트 ID가 "막는 경우" 아래로 내려간다. */
export function GateTable({ labelledBy, gates, totals }: { labelledBy: string; gates: At<Gate[]>; totals: At<GatesOut["totals"]> }) {
  // 두 열의 막대를 견줄 수 있도록 끝값 하나를 같이 쓴다
  const full = Math.max(...gates.value.flatMap(({ counts }) => [counts.would_block.value ?? 0, counts.undecidable.value ?? 0]));
  return (
    // 표가 화면보다 넓으면 이 안에서 옆으로 민다
    <div className={styles.scroll} role="group" aria-labelledby={labelledBy} tabIndex={0}>
      <table className={`${table.table ?? ""} ${styles.gates ?? ""}`} aria-labelledby={labelledBy}>
        <thead>
          <tr>
            <th scope="col" className={styles.gate}>게이트</th>
            <th scope="col" className={`${styles.widest ?? ""} ${styles.policy ?? ""}`}>정책 줄</th>
            <th scope="col" className={`${styles.widest ?? ""} ${styles.target ?? ""}`}>대상</th>
            <th scope="col" className={styles.when}>막는 경우</th>
            <th scope="col" className={`${styles.widest ?? ""} ${styles.checked ?? ""}`}>검사</th>
            <th scope="col" className={styles.blocks}>차단</th>
            <th scope="col" className={styles.undecidable}>판정 불가</th>
          </tr>
        </thead>
        <tbody>
          {gates.items().map((gate) => (
            <GateRow key={gate.path} gate={gate} full={full} />
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">합계</th>
            <td className={styles.widest} />
            <td className={styles.widest} />
            <td />
            <td className={styles.widest} />
            <td className={styles.number}>
              <Shown at={totals.get("would_block")} as="count" />
            </td>
            <td className={styles.number}>
              <Shown at={totals.get("undecidable")} as="count" />
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function GateRow({ gate, full }: { gate: At<Gate>; full: number }) {
  const icon = targetIcon(gate.value.tools);
  const counts = gate.get("counts");
  const id = <ShownCode at={gate.get("gate_id")} as="text" />;
  return (
    <tr>
      <th scope="row">
        <span className={styles.name}>
          <GatePlate number={gate.get("number")} />
          <span className={styles.wide}>{id}</span>
        </span>
      </th>
      <td className={styles.widest}>
        <Shown at={gate.get("policy")} as="policyNumbers" />
      </td>
      <td className={styles.widest}>
        <span className={styles.tool}>
          {icon && <Icon of={icon} size={16} />}
          <Shown at={gate.get("target")} as="text" />
        </span>
      </td>
      <td>
        <Shown at={gate.get("blocks_when")} as="text" />
        <div className={styles.narrow}>{id}</div>
      </td>
      <td className={`${styles.widest ?? ""} ${styles.number ?? ""}`}>
        <Shown at={counts.get("checked")} as="count" />
      </td>
      <td>
        <BarCell at={counts.get("would_block")} full={full} look={styles.red} />
      </td>
      <td>
        <BarCell at={counts.get("undecidable")} full={full} look={styles.hatched} />
      </td>
    </tr>
  );
}

/** 표 안의 막대와 수. 막대는 꾸밈이고 값은 수로 읽는다. 0이면 옅은 선만 있다. */
function BarCell({ at, full, look }: { at: At<Num>; full: number; look: string | undefined }) {
  const value = at.value.value ?? 0;
  return (
    <span className={styles.cell}>
      <span aria-hidden="true" className={styles.track}>
        {value > 0 && <span className={`${styles.bar ?? ""} ${look ?? ""}`} style={{ width: `${String((value / full) * 100)}%` }} {...drawn("bar", at, value)} />}
      </span>
      <span className={value > 0 ? styles.some : styles.none}>
        <Shown at={at} as="count" />
      </span>
    </span>
  );
}

/** 두 막대의 뜻. 막대가 없는 좁은 화면에서는 숨긴다. */
export function BarLegend() {
  return (
    <span className={styles.wide}>
      <span aria-hidden="true" className={`${styles.swatch ?? ""} ${styles.red ?? ""}`} />
      차단과 <span aria-hidden="true" className={`${styles.swatch ?? ""} ${styles.hatched ?? ""}`} />
      판정 불가의 막대는 같은 눈금입니다.{" "}
    </span>
  );
}
