import { useEffect, type ReactNode } from "react";
import styles from "./Screen.module.css";

interface Props {
  /** 탭과 문서 제목에 쓰는 이름. */
  name: string;
  /** 제목 띠의 제목. 없으면 name이다. */
  title?: string;
  /** 개요의 큰 제목. */
  home?: boolean;
  children: ReactNode;
}

/** 화면 하나: 문서 제목, 노란 제목 띠, 본문 자리. 제목 아래의 설명은 화면의 내용을 그릴 때 넣는다. */
export function Screen({ name, title = name, home = false, children }: Props) {
  useEffect(() => {
    document.title = `${name} | Tool Call Guard`;
  }, [name]);
  return (
    <>
      <section className={[styles.band, home && styles.home].filter(Boolean).join(" ")}>
        {/* 화면이 바뀌면 Layout이 여기로 초점을 옮긴다 */}
        <h1 tabIndex={-1}>{title}</h1>
      </section>
      <section className={styles.content}>{children}</section>
    </>
  );
}
