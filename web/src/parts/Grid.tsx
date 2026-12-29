import styles from "./Grid.module.css";

/** 그림 자리의 왼쪽 끝이 0, 오른쪽 끝이 1인 자리의 left나 width. 값 글자의 자리(--room)는 뺀다. */
export const along = (part: number) => `calc((100% - var(--room)) * ${String(part)})`;

export interface Tick {
  /** 0에서 1까지의 자리. */
  at: number;
  text: string;
}

/** 한 줄의 눈금선. 줄마다 그려서 이어지게 한다. zero는 0의 선을 그리는 법이다. */
export function GridLines({ ticks, zero = "solid" }: { ticks: Tick[]; zero?: "solid" | "dashed" }) {
  return (
    <span aria-hidden="true" className={styles.lines}>
      {ticks.map(({ at, text }) => (
        <span key={text} className={/^0%?$/.test(text) ? styles[zero] : styles.line} style={{ left: along(at) }} />
      ))}
    </span>
  );
}

/** 그림 아래의 눈금의 수. 값이 아니라 배치다. */
export function TickNumbers({ ticks }: { ticks: Tick[] }) {
  return (
    <>
      {ticks.map(({ at, text }) => (
        <span key={text} data-fixed="tick" data-tick={at} className={styles.number} style={{ left: along(at) }}>
          {text}
        </span>
      ))}
    </>
  );
}
