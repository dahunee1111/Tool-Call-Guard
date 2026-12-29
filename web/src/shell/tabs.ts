export const TABS = [
  { to: "/", name: "개요" },
  { to: "/results", name: "결과" },
  { to: "/runs", name: "실행 기록" },
  { to: "/gates", name: "게이트" },
  { to: "/limits", name: "한계" },
];
export const OPS_TAB = { to: "/ops", name: "운영" };

/** 주소의 첫 마디. 같으면 같은 화면이다 (/runs와 /runs/d26_A_test/37/4). */
export const screenOf = (pathname: string) => `/${pathname.split("/")[1] ?? ""}`;

export const tabName = (pathname: string) => [...TABS, OPS_TAB].find(({ to }) => to === screenOf(pathname))?.name ?? "없는 주소";
