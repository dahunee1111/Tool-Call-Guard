import type { Num } from "../api/types.ts";
import type { At } from "../display/at.ts";
import { drawn } from "../display/Shown.tsx";
import styles from "./Dots.module.css";

/** 칸 그림: 전체 total칸 가운데 filled칸을 채운다. 값은 옆의 큰 숫자와 설명으로 읽는다. guard는 노랑, 아니면 흰색이다. 한 줄에 25칸, wide는 32칸까지다. */
export function Dots({ filled, total, guard = false, wide = false }: { filled: At<Num>; total: At<Num>; guard?: boolean; wide?: boolean }) {
  const [part, whole] = [filled.value.value ?? 0, total.value.value ?? 0];
  return (
    <span aria-hidden="true" className={[styles.dots, guard && styles.guard, wide && styles.wide].filter(Boolean).join(" ")} data-draw-of={total.path} {...drawn("dots", filled, part, whole)}>
      {Array.from({ length: whole }, (_, i) => (
        <span key={i} className={i < part ? styles.filled : undefined} />
      ))}
    </span>
  );
}
