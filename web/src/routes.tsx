import type { RouteObject } from "react-router";
import type { Source } from "./api/source.ts";
import type { Build } from "./build.ts";
import { NotFound, OpsOnSnapshot } from "./screens/NoScreen.tsx";
import { Screen } from "./screens/Screen.tsx";
import { ScreenBody, Unfinished } from "./screens/ScreenBody.tsx";
import { Trial } from "./screens/Trial.tsx";
import { Layout } from "./shell/Layout.tsx";

/** 화면과 주소. 화면의 내용은 PR 9-12에서 넣는다. */
export function routes(build: Build, source: Source): RouteObject[] {
  return [
    {
      element: <Layout build={build} />,
      children: [
        {
          path: "/",
          element: (
            <Screen name="개요" title="에이전트의 도구 호출을 실행 전에 검사한다" home>
              <ScreenBody build={build} load={source.overview} />
            </Screen>
          ),
        },
        {
          path: "/results",
          element: (
            <Screen name="결과">
              <ScreenBody build={build} load={source.results} />
            </Screen>
          ),
        },
        {
          path: "/runs",
          element: (
            <Screen name="실행 기록">
              <ScreenBody build={build} load={source.runs} />
            </Screen>
          ),
        },
        {
          path: "/runs/:run/:task/:trial",
          element: (
            <Screen name="실행 기록">
              <Trial build={build} source={source} />
            </Screen>
          ),
        },
        {
          path: "/gates",
          element: (
            <Screen name="게이트">
              <ScreenBody build={build} load={source.gates} />
            </Screen>
          ),
        },
        {
          path: "/limits",
          element: (
            <Screen name="한계">
              <ScreenBody build={build} load={source.limits} />
            </Screen>
          ),
        },
        {
          path: "/ops",
          element: <Screen name="운영">{build.kind === "live" ? <Unfinished /> : <OpsOnSnapshot />}</Screen>,
        },
        {
          path: "*",
          element: (
            <Screen name="없는 주소">
              <NotFound />
            </Screen>
          ),
        },
      ],
    },
  ];
}
