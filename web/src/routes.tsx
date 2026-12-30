import type { ReactNode } from "react";
import type { RouteObject } from "react-router";
import type { Source } from "./api/source.ts";
import type { Build } from "./build.ts";
import { Broken } from "./screens/Broken.tsx";
import { Gates } from "./screens/Gates.tsx";
import { Limits } from "./screens/Limits.tsx";
import { NotFound, OpsOnSnapshot } from "./screens/NoScreen.tsx";
import { Overview } from "./screens/Overview.tsx";
import { Results } from "./screens/Results.tsx";
import { Runs } from "./screens/Runs.tsx";
import { Plain, Screen } from "./screens/Screen.tsx";
import { Layout } from "./shell/Layout.tsx";

/** 화면과 주소. ops는 live 빌드에서만 주는 운영 화면이다. */
export function routes(build: Build, source: Source, ops?: ReactNode): RouteObject[] {
  const screens: RouteObject[] = [
    { path: "/", element: <Overview build={build} load={source.overview} /> },
    { path: "/results", element: <Results build={build} load={source.results} /> },
    // 목록을 한 번만 받고 초점이 남도록, 시행을 바꿔도 같은 요소가 그린다
    { path: "/runs", element: <Runs build={build} source={source} />, children: [{ index: true }, { path: ":run/:task/:trial" }] },
    { path: "/gates", element: <Gates build={build} load={source.gates} /> },
    { path: "/limits", element: <Limits build={build} load={source.limits} /> },
    {
      path: "/ops",
      element: ops ?? (
        <Screen name="운영">
          <Plain>
            <OpsOnSnapshot />
          </Plain>
        </Screen>
      ),
    },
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
