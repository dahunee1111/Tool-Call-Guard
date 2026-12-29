import { useMemo } from "react";
import { useParams } from "react-router";
import type { Source } from "../api/source.ts";
import type { Build } from "../build.ts";
import { LoadedScreen, Unfinished } from "./Screen.tsx";

/** 주소의 실행, 과제, 시행 하나. 이름이 될 수 없는 글자는 데이터 계층이 거른다. */
export function Trial({ build, source }: { build: Build; source: Source }) {
  const { run = "", task = "", trial = "" } = useParams();
  const load = useMemo(() => source.trial({ run, task, trial }), [source, run, task, trial]);
  return (
    <LoadedScreen name="실행 기록" build={build} load={load}>
      {() => <Unfinished />}
    </LoadedScreen>
  );
}
