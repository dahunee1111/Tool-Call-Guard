import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createHashRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { createSource } from "./api/source.ts";
import { routes } from "./routes.tsx";
import "./styles/fonts.ts";
import "./styles/tokens.css";
import "./styles/base.css";

const root = document.getElementById("root");
if (root === null) throw new Error("index.html에 #root가 없다");
createRoot(root).render(
  <StrictMode>
    <RouterProvider router={createHashRouter(routes(__BUILD__, createSource(__BUILD__)))} />
  </StrictMode>,
);
