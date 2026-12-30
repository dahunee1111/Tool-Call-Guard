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

/** 운영 API의 응답. live 빌드의 운영 화면만 쓴다. */
export type ApprovalsOut = Schemas["ApprovalsOut"];
export type Approval = Schemas["ApprovalOut"];
export type ActivityOut = Schemas["ActivityOut"];
export type ActivityItem = Schemas["ActivityItem"];

export type Num = Schemas["Num"];
export type Fact = Schemas["Fact"];
export type Text = Schemas["Text"];
export type TextNum = Schemas["TextNum"];
export type Comparison = Schemas["Comparison"];
export type RecoveryRow = Schemas["RecoveryRow"];
export type Split = Schemas["Split"];
export type ExampleCall = Schemas["ExampleCall"];
export type Call = Schemas["Call"];
export type Fold = Schemas["Fold"];
export type GateOutcome = Schemas["GateOutcome"];
export type RunTrials = Schemas["RunTrials"];
export type Step = Schemas["Step"];
export type StepDecision = Schemas["StepDecision"];
export type TrialSummary = Schemas["TrialSummary"];
