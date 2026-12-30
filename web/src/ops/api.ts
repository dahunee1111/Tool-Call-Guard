/** 가드 서버의 운영 API. 키는 헤더로만 보내고, 오류 글에 넣지 않는다. */
import type { ActivityOut, ApprovalsOut } from "../api/types.ts";

/** 서버가 키를 받지 않았다. wrong-key는 401, not-operator는 403이다. */
export type Refusal = "wrong-key" | "not-operator";
/** gone: 이미 정해졌거나 만료됐거나 없다 (409, 404). failed: 닿지 못했거나 그 밖의 답이다. */
export type RequestFailure = Refusal | "gone" | "failed";

export class RequestError extends Error {
  readonly kind: RequestFailure;

  constructor(kind: RequestFailure, message: string) {
    super(message);
    this.name = "RequestError";
    this.kind = kind;
  }
}

export const refusalOf = (error: unknown): Refusal | null =>
  error instanceof RequestError && (error.kind === "wrong-key" || error.kind === "not-operator") ? error.kind : null;

export type Decision = "approve" | "reject";
export type OpsFetcher = (url: string, init: RequestInit) => Promise<Response>;

export interface OperatorApi {
  pending: (key: string, signal: AbortSignal) => Promise<ApprovalsOut>;
  activity: (key: string, signal: AbortSignal) => Promise<ActivityOut>;
  decide: (key: string, approvalId: string, decision: Decision, by: string) => Promise<void>;
}

/** 이 안에 답이 없으면 닿지 못한 것으로 본다 (밀리초). 서버가 저장소의 차례를 기다리는 시간(5초)보다 길다. */
export const TIMEOUT_MS = 10_000;

const FAILURES: Readonly<Record<number, RequestFailure>> = { 401: "wrong-key", 403: "not-operator", 404: "gone", 409: "gone" };

const browserFetch: OpsFetcher = (url, init) => fetch(url, init);

/** server가 비어 있으면 같은 출처다. */
export function createOperatorApi(server: string, fetcher: OpsFetcher = browserFetch): OperatorApi {
  async function send(path: string, key: string, init: { method?: string; body?: string; headers?: Record<string, string>; signal?: AbortSignal }): Promise<string> {
    const limit = AbortSignal.timeout(TIMEOUT_MS);
    try {
      const response = await fetcher(`${server}${path}`, {
        ...init,
        cache: "no-store",
        headers: { ...init.headers, Authorization: `Bearer ${key}` },
        signal: init.signal ? AbortSignal.any([init.signal, limit]) : limit,
      });
      if (!response.ok) throw new RequestError(FAILURES[response.status] ?? "failed", `${path}: ${String(response.status)}`);
      return await response.text();
    } catch (error) {
      if (error instanceof RequestError) throw error;
      throw new RequestError("failed", `${path}: 답을 받지 못했다`);
    }
  }
  async function read<T>(path: string, key: string, signal: AbortSignal): Promise<T> {
    const text = await send(path, key, { signal });
    try {
      return JSON.parse(text) as T;
    } catch {
      throw new RequestError("failed", `${path}: JSON이 아니다`);
    }
  }
  return {
    pending: (key, signal) => read("/v1/approvals?status=pending", key, signal),
    activity: (key, signal) => read("/v1/activity", key, signal),
    decide: async (key, approvalId, decision, by) => {
      await send(`/v1/approvals/${encodeURIComponent(approvalId)}/${decision}`, key, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ by }),
      });
    },
  };
}
