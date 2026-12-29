import { useEffect, useRef } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigationType } from "react-router";
import type { Build, Made } from "../build.ts";
import { At } from "../display/at.ts";
import { Shown } from "../display/Shown.tsx";
import { Icon, IconPlate } from "../parts/Icon.tsx";
import styles from "./Layout.module.css";
import { OPS_TAB, screenOf, TABS } from "./tabs.ts";

const REPOSITORY = "https://github.com/dahunee1111/Tool-Call-Guard";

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
            <IconPlate of="guard" size={32} />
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
            <span>
              GitHub<span className={styles.wide}> 저장소</span>
            </span>
            <Icon of="outside" size={16} />
          </a>
        </div>
      </header>
      <main ref={main} tabIndex={-1}>
        <Outlet />
      </main>
      <footer className={styles.footer}>
        <div>
          <span className={styles.developer}>
            <Icon of="developer" size={18} />
            <span>
              개발자 <b>전다훈</b>
            </span>
          </span>
          {build.kind === "snapshot" && build.made && <MadeFrom made={new At(build.made)} />}
          <a className={styles.address} href={REPOSITORY}>
            github.com/dahunee1111/Tool-Call-Guard
            <Icon of="outside" size={15} />
          </a>
        </div>
      </footer>
    </div>
  );
}

/** 어느 커밋으로 만든 사이트인지. 결과가 아니라 빌드의 정보다. */
function MadeFrom({ made }: { made: At<Made> }) {
  return (
    <span className={styles.made}>
      커밋{" "}
      <code>
        <Shown at={made.get("commit")} as="commit" />
      </code>
      에서 만든 사이트입니다 (<Shown at={made.get("built_at")} as="koreanDate" />)
    </span>
  );
}

/** 화면이 바뀌면 화면 제목으로 초점을 옮긴다. 처음 열 때와 한 화면 안에서 시행만 바꿀 때는 옮기지 않는다. 뒤로 가기의 스크롤은 브라우저에 맡긴다. */
function useFocusOnNewScreen(main: React.RefObject<HTMLElement | null>) {
  const screen = screenOf(useLocation().pathname);
  const type: string = useNavigationType();
  const shown = useRef(screen);
  useEffect(() => {
    if (shown.current === screen) return;
    shown.current = screen;
    if (type !== "POP") window.scrollTo(0, 0);
    main.current?.querySelector("h1")?.focus({ preventScroll: true });
  }, [screen, type, main]);
}
