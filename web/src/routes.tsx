import type { RouteObject } from "react-router";
import type { Load, Source } from "./api/source.ts";
import type { Build } from "./build.ts";
import { Broken } from "./screens/Broken.tsx";
import { NotFound, OpsOnSnapshot } from "./screens/NoScreen.tsx";
import { Overview } from "./screens/Overview.tsx";
import { Results } from "./screens/Results.tsx";
import { LoadedScreen, Plain, Screen, Unfinished } from "./screens/Screen.tsx";
import { Trial } from "./screens/Trial.tsx";
import { Layout } from "./shell/Layout.tsx";

/** 화면과 주소. 실행 기록, 게이트, 한계, 운영의 내용은 PR 10-12에서 넣는다. */
export function routes(build: Build, source: Source): RouteObject[] {
  const unfinished = (name: string, load: Load<unknown>) => (
    <LoadedScreen name={name} build={build} load={load}>
      {() => <Unfinished />}
    </LoadedScreen>
  );
  const screens: RouteObject[] = [
    { path: "/", element: <Overview build={build} load={source.overview} /> },
    { path: "/results", element: <Results build={build} load={source.results} /> },
    { path: "/runs", element: unfinished("실행 기록", source.runs) },
    { path: "/runs/:run/:task/:trial", element: <Trial build={build} source={source} /> },
    { path: "/gates", element: unfinished("게이트", source.gates) },
    { path: "/limits", element: unfinished("한계", source.limits) },
    { path: "/ops", element: <Screen name="운영">{build.kind === "live" ? <Unfinished /> : <Plain><OpsOnSnapshot /></Plain>}</Screen> },
    {
      path: "*",
      element: (
        <Screen name="없는 주소">
          <Plain>
            <NotFound />
          </Plain>
        </Screen>
      ),
    },
  ];
  // 그리다가 난 예외는 errorElement가 받는다. Layout 안이라 머리띠와 바닥글은 남는다
  return [{ element: <Layout build={build} />, children: [{ errorElement: <Broken />, children: screens }] }];
}
