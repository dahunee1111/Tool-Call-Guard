import type { ReactNode } from "react";
import type { At } from "../display/at.ts";
import { Shown } from "../display/Shown.tsx";
import styles from "./FlowDiagram.module.css";
import { Icon } from "./Icon.tsx";
import type { IconName } from "./icons.ts";

type Point = [x: number, y: number];
/** 배치: 상자(사용자, 에이전트, 가드, 도구)와 글의 왼쪽 위와 크기, 화살표가 지나는 점. */
type Box = [icon: IconName, name: string, text: ReactNode];
interface Plan {
  width: number;
  height: number;
  /** 상자 안의 기호 크기. */
  icon: number;
  boxes: [x: number, y: number, width: number, height: number][];
  arrows: Point[][];
  labels: [x: number, y: number, width: number][];
}

const ACROSS: Plan = {
  width: 1144,
  height: 204,
  icon: 28,
  boxes: [[0, 28, 190, 92], [262, 28, 230, 92], [564, 28, 250, 92], [886, 28, 258, 92]],
  arrows: [[[190, 74], [262, 74]], [[492, 74], [564, 74]], [[814, 74], [886, 74]], [[689, 120], [689, 168], [377, 168], [377, 121]]],
  labels: [[190, 44, 72], [492, 44, 72], [814, 44, 72], [377, 176, 312]],
};
const DOWN: Plan = {
  width: 326,
  height: 496,
  icon: 26,
  boxes: [[0, 0, 216, 88], [0, 136, 216, 88], [0, 272, 216, 88], [0, 408, 216, 88]],
  arrows: [[[108, 88], [108, 136]], [[108, 224], [108, 272]], [[108, 360], [108, 408]], [[216, 316], [244, 316], [244, 180], [216, 180]]],
  labels: [[122, 101, 76], [122, 237, 76], [122, 373, 76], [254, 198, 72]],
};
const LABELS = ["요청", "도구 호출", "통과", "막으면 이유와 고치는 법을 돌려줍니다"];
const ARROWS = "사용자에서 에이전트로 요청, 에이전트에서 가드로 도구 호출, 가드에서 도구로 통과한 호출, 가드에서 에이전트로 이유와 고치는 법";

/** 동작 그림. 가로 그림이 다 들어가면 가로, 아니면 세로다. */
export function FlowDiagram({ gateCount }: { gateCount: At<number> }) {
  const boxes: Box[] = [
    ["user", "사용자", "요청을 말합니다"],
    ["agent", "에이전트", "LLM이 호출을 정합니다"],
    ["guard", "가드", <>게이트 <Shown at={gateCount} as="count" />개로 검사합니다</>],
    ["tool", "도구", "예약, 취소, 변경을 실행합니다"],
  ];
  return (
    <div className={styles.diagram}>
      <Drawing plan={ACROSS} boxes={boxes} className={styles.across} />
      <Drawing plan={DOWN} boxes={boxes} className={styles.down} />
    </div>
  );
}

function Drawing({ plan, boxes, className = "" }: { plan: Plan; boxes: Box[]; className?: string | undefined }) {
  return (
    // 화면보다 넓으면 상자 안에서 민다. 키보드로도 밀 수 있게 초점을 받는다
    <div className={className} role="group" aria-label="동작 그림" tabIndex={0}>
      <div className={styles.plane} style={{ width: plan.width, height: plan.height }}>
        <svg role="img" aria-label={ARROWS} width={plan.width} height={plan.height}>
          {plan.arrows.map((points, i) => (
            <Arrow key={i} points={points} />
          ))}
        </svg>
        {boxes.map(([icon, name, text], i) => {
          const [left, top, width, height] = plan.boxes[i] ?? [0, 0, 0, 0];
          return (
            <div key={name} className={[styles.box, icon === "guard" && styles.guard].filter(Boolean).join(" ")} style={{ left, top, width, height }}>
              <Icon of={icon} size={plan.icon} />
              <span>
                <b>{name}</b>
                <span>{text}</span>
              </span>
            </div>
          );
        })}
        {plan.labels.map(([left, top, width], i) => (
          <div key={i} className={styles.label} style={{ left, top, width }}>
            {LABELS[i]}
          </div>
        ))}
      </div>
    </div>
  );
}

/** 점을 잇는 선과, 마지막 점에 끝이 닿는 10px 화살촉. */
function Arrow({ points }: { points: Point[] }) {
  const [x, y] = points.at(-1) ?? [0, 0];
  const [fromX, fromY] = points.at(-2) ?? [0, 0];
  const [dx, dy] = [Math.sign(x - fromX), Math.sign(y - fromY)];
  const [backX, backY] = [x - 10 * dx, y - 10 * dy];
  const line = [...points.slice(0, -1), [backX, backY]].map(([a, b]) => `${String(a)},${String(b)}`).join(" ");
  const head = [[x, y], [backX + 5 * dy, backY + 5 * dx], [backX - 5 * dy, backY - 5 * dx]].map((p) => p.join(",")).join(" ");
  return (
    <>
      <polyline points={line} />
      <polygon points={head} />
    </>
  );
}
