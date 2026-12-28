import { useCallback, useEffect, useState } from "react";
import { LoadError, type FailureKind, type Load } from "./source.ts";

/** 이보다 빨리 끝나면 "불러오는 중"을 보이지 않는다 (밀리초). */
export const QUIET_MS = 300;

/** waiting은 아직 0.3초가 지나지 않은 때다. 화면에 아무것도 보이지 않는다. */
export type Loaded<T> =
  | { status: "waiting" }
  | { status: "loading" }
  | { status: "ready"; data: T }
  | { status: "failed"; kind: FailureKind };

interface Answer<T> {
  load: Load<T>;
  attempt: number;
  loaded: Loaded<T>;
}

/** load를 부르고 상태를 준다. load가 바뀌거나 화면을 떠나면 앞의 요청을 버린다. load는 렌더링마다 새로 만들지 않는다. */
export function useLoad<T>(load: Load<T>): { loaded: Loaded<T>; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState<Answer<T> | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const show = (loaded: Loaded<T>) => {
      if (!controller.signal.aborted) setAnswer({ load, attempt, loaded });
    };
    const timer = setTimeout(() => {
      show({ status: "loading" });
    }, QUIET_MS);
    load(controller.signal)
      .then(
        (data) => {
          show({ status: "ready", data });
        },
        (error: unknown) => {
          if (controller.signal.aborted) return;
          if (error instanceof LoadError) show({ status: "failed", kind: error.kind });
          else
            setAnswer(() => {
              throw error; // 우리 코드의 버그다. 불러오기 실패로 보이게 하지 않는다
            });
        },
      )
      .finally(() => {
        clearTimeout(timer);
      });
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [load, attempt]);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);
  // 앞의 요청에서 온 답은 쓰지 않는다
  const current = answer !== null && answer.load === load && answer.attempt === attempt;
  return { loaded: current ? answer.loaded : { status: "waiting" }, retry };
}
