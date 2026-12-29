import styles from "./Icon.module.css";
import { ICONS, type Drawable } from "./icons.ts";

/** 그림 기호. 꾸밈이라 낭독기는 읽지 않는다. 뜻은 옆의 글로 전한다. 색은 놓인 자리의 글자색이다. */
export function Icon({ of, size }: { of: Drawable; size: number }) {
  const Drawn = typeof of === "string" ? ICONS[of] : of;
  return <Drawn aria-hidden="true" className={styles.icon} color="currentColor" size={size} strokeWidth={2} />;
}

/** 판의 크기와 그 안의 기호. 32는 로고, 36은 핵심 숫자와 예시 줄, 40은 줄지어 나오는 목록의 흰 판, 44는 나머지다. */
const PLATES = { 32: 18, 36: 20, 40: 22, 44: 24 };

/** 노란 판에 넣은 기호. 한 덩어리가 무엇에 관한 것인지 알릴 때 덩어리마다 하나만 쓴다. 노란 바탕 위에서는 흰 판이다. */
export function IconPlate({ of, size = 44, white = false }: { of: Drawable; size?: keyof typeof PLATES; white?: boolean }) {
  return (
    <span className={[styles.plate, styles[`plate${String(size)}`], white && styles.white].filter(Boolean).join(" ")}>
      <Icon of={of} size={PLATES[size]} />
    </span>
  );
}
