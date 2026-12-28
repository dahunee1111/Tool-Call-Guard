/** 보고용 응답의 타입. schema.ts는 web/openapi.json에서 만든 것이고 손으로 고치지 않는다 (npm run types). */
import type { components } from "./schema.ts";

type Schemas = components["schemas"];

export type MetaOut = Schemas["MetaOut"];
export type OverviewOut = Schemas["OverviewOut"];
export type ResultsOut = Schemas["ResultsOut"];
export type GatesOut = Schemas["GatesOut"];
export type LimitsOut = Schemas["LimitsOut"];
export type RunsOut = Schemas["RunsOut"];
export type TrialOut = Schemas["TrialOut"];
