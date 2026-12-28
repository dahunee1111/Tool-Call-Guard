import { useEffect, useRef } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigationType } from "react-router";
import type { Build } from "../build.ts";
import styles from "./Layout.module.css";

const REPOSITORY = "https://github.com/dahunee1111/Tool-Call-Guard";

const TABS = [
  { to: "/", name: "개요" },
  { to: "/results", name: "결과" },
  { to: "/runs", name: "실행 기록" },
  { to: "/gates", name: "게이트" },
  { to: "/limits", name: "한계" },
];
const OPS_TAB = { to: "/ops", name: "운영" };

export function Layout({ build }: { build: Build }) {
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  useFocusOnNewScreen(main);
  const tabs = build.kind === "live" ? [...TABS, OPS_TAB] : TABS;
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        {/* 주소가 해시라 #main으로 갈 수 없다. 주소는 그대로 두고 초점만 옮긴다 */}
        <a
          className={styles.skip}
          href={`#${pathname}`}
          onClick={(event) => {
            event.preventDefault();
            main.current?.focus();
          }}
        >
          본문으로 건너뛰기
        </a>
        <div className={styles.bar}>
          <Link className={styles.name} to="/">
            Tool Call Guard
          </Link>
          <nav className={styles.tabs} aria-label="화면">
            {tabs.map(({ to, name }) => (
              <NavLink key={to} to={to} end={to === "/"}>
                {name}
              </NavLink>
            ))}
          </nav>
          <a className={styles.repository} href={REPOSITORY}>
            GitHub 저장소
          </a>
        </div>
      </header>
      <main ref={main} tabIndex={-1}>
        <Outlet />
      </main>
      <footer className={styles.footer}>
        <div>
          <span>만든 사람 전다훈</span>
          <a href={REPOSITORY}>github.com/dahunee1111/Tool-Call-Guard</a>
        </div>
      </footer>
    </div>
  );
}

/** 화면이 바뀌면 화면 제목으로 초점을 옮긴다. 처음 열 때는 옮기지 않는다. 뒤로 가기의 스크롤은 브라우저에 맡긴다. */
function useFocusOnNewScreen(main: React.RefObject<HTMLElement | null>) {
  const { pathname } = useLocation();
  const type: string = useNavigationType();
  const shown = useRef(pathname);
  useEffect(() => {
    if (shown.current === pathname) return;
    shown.current = pathname;
    if (type !== "POP") window.scrollTo(0, 0);
    main.current?.querySelector("h1")?.focus({ preventScroll: true });
  }, [pathname, type, main]);
}
