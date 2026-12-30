import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { createSource } from "./api/source.ts";
import { routes } from "./routes.tsx";
import { OpsNotLoaded } from "./screens/OpsNotLoaded.tsx";
import "./styles/fonts.ts";
import "./styles/tokens.css";
import "./styles/base.css";

const root = document.getElementById("root");
if (root === null) throw new Error("index.html에 #root가 없다");

function show(ops?: ReactNode) {
  if (root === null) return;
  createRoot(root).render(
    <StrictMode>
      <RouterProvider router={createHashRouter(routes(__BUILD__, createSource(__BUILD__), ops))} />
    </StrictMode>,
  );
}

// 빌드할 때 거짓이 되는 갈래는 지워진다. 그래서 snapshot 빌드에는 운영 화면의 파일이 없다
if (__LIVE__ && __BUILD__.kind === "live") {
  const { server } = __BUILD__;
  import("./screens/Ops.tsx").then(
    ({ opsScreen }) => {
      show(opsScreen({ kind: "live", server }));
    },
    (error: unknown) => {
      console.error(error);
      show(<OpsNotLoaded />); // 나머지 화면은 평소처럼 열린다
    },
  );
} else show();
