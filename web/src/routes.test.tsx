import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createSource, type Fetcher } from "./api/source.ts";
import type { Build } from "./build.ts";
import { routes } from "./routes.tsx";

const SNAPSHOT: Build = { kind: "snapshot" };
const LIVE: Build = { kind: "live", server: "http://localhost:8000" };
const ok: Fetcher = () => Promise.resolve(new Response("{}"));
const down: Fetcher = () => Promise.reject(new TypeError("Failed to fetch"));
const silent: Fetcher = () => new Promise(() => undefined);

function open(path: string, build: Build = SNAPSHOT, fetcher: Fetcher = ok) {
  const spy = vi.fn(fetcher);
  render(<RouterProvider router={createMemoryRouter(routes(build, createSource(build, spy)), { initialEntries: [path] })} />);
  return spy;
}
const tabs = () => within(screen.getByRole("navigation")).getAllByRole("link").map((a) => a.textContent);

beforeEach(() => {
  vi.stubGlobal("scrollTo", vi.fn());
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("운영 탭은 live 빌드에만 있다", () => {
  const five = ["개요", "결과", "실행 기록", "게이트", "한계"];
  open("/gates", SNAPSHOT, silent);
  expect(tabs()).toEqual(five);
  cleanup();
  open("/gates", LIVE, silent);
  expect(tabs()).toEqual([...five, "운영"]);
});

it.each([
  ["/", "에이전트의 도구 호출을 실행 전에 검사합니다", "개요", "overview"],
  ["/results", "결과", "결과", "results"],
  ["/runs", "실행 기록", "실행 기록", "runs"],
  ["/runs/d26_A_test/37/4", "실행 기록", "실행 기록", "runs"],
  ["/gates", "게이트", "게이트", "gates"],
  ["/limits", "한계", "한계", "limits"],
])("%s", async (path, title, name, data) => {
  // 화면의 내용은 실제 응답으로 브라우저 테스트가 본다. 여기서는 답하지 않는다
  const fetcher = open(path, SNAPSHOT, silent);
  await waitFor(() => { expect(fetcher).toHaveBeenCalled(); });
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(title);
  expect(document.title).toBe(`${name} | Tool Call Guard`);
  expect(screen.getByRole("link", { current: "page" }).textContent).toBe(name);
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([`data/v1/report/${data}.json`]);
});

it("공개 사이트의 운영 주소와 없는 주소", () => {
  const fetcher = open("/ops");
  expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("이 화면은 공개 사이트에 없습니다");
  cleanup();
  open("/nowhere/1");
  expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("없는 주소입니다");
  expect(screen.queryByRole("link", { current: "page" })).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});

it("live의 운영 주소는 받은 화면을 그린다", () => {
  render(<RouterProvider router={createMemoryRouter(routes(LIVE, createSource(LIVE, silent), <h1>받은 화면</h1>), { initialEntries: ["/ops"] })} />);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("받은 화면");
  expect(screen.getByRole("link", { current: "page" }).textContent).toBe("운영");
});

it("불러오지 못함의 글은 빌드마다 다르다", async () => {
  open("/gates", SNAPSHOT, down);
  expect(await screen.findByText("기록을 불러오지 못했습니다")).toBeTruthy();
  cleanup();
  open("/gates", LIVE, down);
  expect(await screen.findByText("가드 서버에 닿지 못했습니다")).toBeTruthy();
  expect(screen.getByText("http://localhost:8000").tagName).toBe("CODE");
  cleanup();
  open("/gates", { kind: "live", server: "" }, down);
  expect(await screen.findByText(window.location.origin)).toBeTruthy();
});

it("모양이 깨진 응답이면 안내 상자를 보이고, 다른 화면으로 갈 수 있다", async () => {
  const logged = vi.spyOn(console, "error").mockImplementation(() => undefined);
  open("/results", SNAPSHOT, (url, init) => (url.includes("results") ? Promise.resolve(new Response('{"failures": {}}')) : silent(url, init)));
  expect((await screen.findByRole("heading", { level: 2 })).textContent).toBe("화면을 그리지 못했습니다");
  expect(screen.getByText("받은 기록이 이 화면이 아는 모양과 다릅니다. 새로 고쳐도 같으면 사이트와 기록의 버전이 서로 다른 것입니다.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "새로 고침" })).toBeTruthy();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("결과");
  expect(screen.getByRole("contentinfo").textContent).toContain("개발자 전다훈");
  expect(JSON.stringify(logged.mock.calls.map((call) => call.map(String)))).toContain("응답에 없는 자리다");
  fireEvent.click(screen.getByRole("link", { name: "게이트" }));
  await waitFor(() => { expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("게이트"); });
  expect(screen.queryByText("화면을 그리지 못했습니다")).toBeNull();
  logged.mockRestore();
});
