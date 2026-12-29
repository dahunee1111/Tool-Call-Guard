import { useEffect, type ReactNode } from "react";
import type { Load } from "../api/source.ts";
import { useLoad } from "../api/useLoad.ts";
import type { Build } from "../build.ts";
import { At } from "../display/at.ts";
import { LoadFailed, Loading } from "../shell/LoadStates.tsx";
import styles from "./Screen.module.css";

interface FrameProps {
  /** 탭과 문서 제목에 쓰는 이름. */
  name: string;
  /** 제목 띠의 제목. 없으면 name이다. */
  title?: string;
  /** 개요의 큰 제목 띠. 제목과 설명이 두 칸이다. */
  home?: boolean;
  /** 제목 아래의 설명과 단추. */
  lead?: ReactNode;
  children: ReactNode;
}

/** 화면 하나: 문서 제목, 노란 제목 띠, 본문. */
export function Screen({ name, title = name, home = false, lead, children }: FrameProps) {
  useEffect(() => {
    document.title = `${name} | Tool Call Guard`;
  }, [name]);
  return (
    <>
      <section className={[styles.band, home && styles.home].filter(Boolean).join(" ")}>
        {/* 화면이 바뀌면 Layout이 여기로 초점을 옮긴다 */}
        <h1 tabIndex={-1}>{title}</h1>
        {/* 개요는 설명이 오기 전에도 자리를 둔다. 제목의 폭이 바뀌지 않는다 */}
        {(home || lead !== undefined) && <div className={styles.lead}>{lead}</div>}
      </section>
      {children}
    </>
  );
}

/** 제목 띠 아래의 한 칸짜리 본문. 안내 상자와 불러오기의 상태를 담는다. */
export function Plain({ children }: { children: ReactNode }) {
  return <section className={styles.content}>{children}</section>;
}

interface LoadedProps<T> extends Omit<FrameProps, "lead" | "children"> {
  build: Build;
  load: Load<T>;
  /** 응답이 없어도 그릴 수 있으면 그대로, 응답이 있어야 하면 함수로 준다. */
  lead?: ReactNode | ((at: At<T>) => ReactNode);
  children: (at: At<T>) => ReactNode;
}

/** 응답 하나로 그리는 화면. 제목은 처음부터 있고, 응답이 와도 같은 요소로 남는다. */
export function LoadedScreen<T>({ build, load, lead, children, ...frame }: LoadedProps<T>) {
  const { loaded, retry } = useLoad(load);
  const at = loaded.status === "ready" ? new At(loaded.data) : null;
  return (
    <Screen {...frame} lead={typeof lead === "function" ? at && lead(at) : lead}>
      {at !== null ? (
        children(at)
      ) : (
        <Plain>
          {loaded.status === "loading" && <Loading />}
          {loaded.status === "failed" && <LoadFailed build={build} onRetry={retry} />}
        </Plain>
      )}
    </Screen>
  );
}

export function Unfinished() {
  return (
    <Plain>
      <p>이 화면의 내용은 아직 넣지 않았습니다.</p>
    </Plain>
  );
}
