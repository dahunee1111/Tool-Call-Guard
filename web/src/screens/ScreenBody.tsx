import type { Load } from "../api/source.ts";
import { useLoad } from "../api/useLoad.ts";
import type { Build } from "../build.ts";
import { LoadFailed, Loading } from "../shell/LoadStates.tsx";

/** 본문 자리. 그 화면의 응답을 불러온다. 응답의 값은 화면을 그리는 PR에서 쓴다. */
export function ScreenBody<T>({ build, load }: { build: Build; load: Load<T> }) {
  const { loaded, retry } = useLoad(load);
  switch (loaded.status) {
    case "waiting":
      return null;
    case "loading":
      return <Loading />;
    case "failed":
      return <LoadFailed build={build} onRetry={retry} />;
    case "ready":
      return <Unfinished />;
  }
}

export function Unfinished() {
  return <p>이 화면의 내용은 아직 넣지 않았다.</p>;
}
