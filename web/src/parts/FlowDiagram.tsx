import type { ReactNode } from "react";
import type { At } from "../display/at.ts";
import { Shown } from "../display/Shown.tsx";
import styles from "./FlowDiagram.module.css";

type Point = [x: number, y: number];
/** 배치: 상자(사용자, 에이전트, 가드, 도구)와 글의 왼쪽 위와 크기, 화살표가 지나는 점. */
interface Plan {
  width: number;
  height: number;
  boxes: [x: number, y: number, width: number, height: number][];
  arrows: Point[][];
  labels: [x: number, y: number, width: number][];
}

const ACROSS: Plan = {
  width: 1040,
  height: 200,
  boxes: [[0, 24, 170, 88], [250, 24, 210, 88], [540, 24, 230, 88], [850, 24, 190, 88]],
  arrows: [[[170, 68], [249, 68]], [[460, 68], [539, 68]], [[770, 68], [849, 68]], [[655, 112], [655, 160], [355, 160], [355, 113]]],
  labels: [[190, 40, 40], [468, 40, 64], [786, 40, 48], [375, 172, 260]],
};
const DOWN: Plan = {
  width: 326,
  height: 460,
  boxes: [[0, 0, 196, 76], [0, 128, 196, 76], [0, 256, 196, 76], [0, 384, 196, 76]],
  arrows: [[[98, 76], [98, 128]], [[98, 204], [98, 256]], [[98, 332], [98, 384]], [[196, 294], [224, 294], [224, 166], [196, 166]]],
  labels: [[110, 94, 60], [110, 222, 76], [110, 350, 60], [234, 196, 92]],
};
const LABELS = ["요청", "도구 호출", "통과", "막으면 이유와 고치는 법을 돌려줍니다"];
const ARROWS = "사용자에서 에이전트로 요청, 에이전트에서 가드로 도구 호출, 가드에서 도구로 통과한 호출, 가드에서 에이전트로 이유와 고치는 법";

/** 동작 그림. 가로 그림이 다 들어가면 가로, 아니면 세로다. */
export function FlowDiagram({ gateCount }: { gateCount: At<number> }) {
  const boxes: [string, ReactNode][] = [
    ["사용자", "요청을 말합니다"],
    ["에이전트", "LLM이 호출을 정합니다"],
    ["가드", <>게이트 <Shown at={gateCount} as="count" />개로 검사합니다</>],
    ["도구", "예약, 취소, 변경을 실행합니다"],
  ];
  return (
    <div className={styles.diagram}>
      <Drawing plan={ACROSS} boxes={boxes} className={styles.across} />
      <Drawing plan={DOWN} boxes={boxes} className={styles.down} />
    </div>
  );
}

function Drawing({ plan, boxes, className = "" }: { plan: Plan; boxes: [string, ReactNode][]; className?: string | undefined }) {
  return (
    // 화면보다 넓으면 상자 안에서 민다. 키보드로도 밀 수 있게 초점을 받는다
    <div className={className} role="group" aria-label="동작 그림" tabIndex={0}>
      <div className={styles.plane} style={{ width: plan.width, height: plan.height }}>
        <svg role="img" aria-label={ARROWS} width={plan.width} height={plan.height}>
          {plan.arrows.map((points, i) => (
            <Arrow key={i} points={points} />
          ))}
        </svg>
        {plan.boxes.map(([left, top, width, height], i) => (
          <div key={i} className={`${styles.box ?? ""} ${boxes[i]?.[0] === "가드" ? (styles.guard ?? "") : ""}`} style={{ left, top, width, height }}>
            <span>
              <b>{boxes[i]?.[0]}</b>
              <br />
              {boxes[i]?.[1]}
            </span>
          </div>
        ))}
        {plan.labels.map(([left, top, width], i) => (
          <div key={i} className={styles.label} style={{ left, top, width }}>
            {LABELS[i]}
          </div>
        ))}
      </div>
    </div>
  );
}

/** 점을 잇는 선과, 마지막 점에 끝이 닿는 8px 화살촉. */
function Arrow({ points }: { points: Point[] }) {
  const [x, y] = points.at(-1) ?? [0, 0];
  const [fromX, fromY] = points.at(-2) ?? [0, 0];
  const [dx, dy] = [Math.sign(x - fromX), Math.sign(y - fromY)];
  const [backX, backY] = [x - 8 * dx, y - 8 * dy];
  const line = [...points.slice(0, -1), [backX, backY]].map(([a, b]) => `${String(a)},${String(b)}`).join(" ");
  const head = [[x, y], [backX + 4 * dy, backY + 4 * dx], [backX - 4 * dy, backY - 4 * dx]].map((p) => p.join(",")).join(" ");
  return (
    <>
      <polyline points={line} />
      <polygon points={head} />
    </>
  );
}
