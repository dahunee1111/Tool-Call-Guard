/** 다시 읽는 간격 (밀리초). */
export const EVERY_MS = 2000;

export type Outcome<T> = { data: T } | { error: unknown };

export interface Poll {
  /** 걸린 요청을 버리고 바로 한 번 읽는다. 방금 바꾼 것이 앞의 요청의 답에 가려지지 않는다. */
  now: () => void;
  stop: () => void;
}

/** 바로 한 번, 그 뒤로 2초마다 읽는다. 앞의 요청이 끝나지 않았으면 건너뛴다. 탭이 가려져 있으면 멈추고, 다시 보이면 바로 읽는다. */
export function startPoll<T>(read: (signal: AbortSignal) => Promise<T>, show: (outcome: Outcome<T>) => void): Poll {
  let running: AbortController | null = null;
  let timer: ReturnType<typeof setInterval> | undefined;

  const run = () => {
    const mine = new AbortController();
    running = mine;
    const finish = (outcome: Outcome<T>) => {
      if (running !== mine) return; // 버린 요청의 답이다
      running = null;
      show(outcome);
    };
    read(mine.signal).then(
      (data) => {
        finish({ data });
      },
      (error: unknown) => {
        finish({ error });
      },
    );
  };
  const now = () => {
    running?.abort();
    run();
  };
  const follow = () => {
    clearInterval(timer);
    if (document.visibilityState === "hidden") return;
    now();
    timer = setInterval(() => {
      if (running === null) run();
    }, EVERY_MS);
  };

  document.addEventListener("visibilitychange", follow);
  follow();
  return {
    now,
    stop: () => {
      document.removeEventListener("visibilitychange", follow);
      clearInterval(timer);
      running?.abort();
      running = null;
    },
  };
}
