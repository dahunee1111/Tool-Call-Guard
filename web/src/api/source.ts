/** 데이터 계층. 인터페이스 하나(Source)에 구현 둘(snapshot, live)이다. 화면은 어느 쪽인지 모른다. */
import type { Build } from "../build.ts";
import type { GatesOut, LimitsOut, MetaOut, OverviewOut, ResultsOut, RunsOut, TrialOut } from "./types.ts";

export type Load<T> = (signal: AbortSignal) => Promise<T>;

export interface TrialRef {
  run: string;
  task: string;
  trial: string;
}

export interface Source {
  readonly meta: Load<MetaOut>;
  readonly overview: Load<OverviewOut>;
  readonly results: Load<ResultsOut>;
  readonly gates: Load<GatesOut>;
  readonly limits: Load<LimitsOut>;
  readonly runs: Load<RunsOut>;
  readonly trial: (ref: TrialRef) => Load<TrialOut>;
}

/** missing: 없다 (404). unreachable: 닿지 못했다 (네트워크 오류, 그 밖의 상태 코드). malformed: JSON이 아니다. */
export type FailureKind = "missing" | "unreachable" | "malformed";

export class LoadError extends Error {
  readonly kind: FailureKind;

  constructor(kind: FailureKind, message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "LoadError";
    this.kind = kind;
  }
}

export type Fetcher = (url: string, init: { signal: AbortSignal }) => Promise<Response>;

const browserFetch: Fetcher = (url, init) => fetch(url, init);

export function createSource(build: Build, fetcher: Fetcher = browserFetch): Source {
  return build.kind === "snapshot" ? snapshotSource(fetcher) : liveSource(build.server, fetcher);
}

/** 함께 배포한 파일. 주소는 사이트가 놓인 곳에 상대적이다. */
export function snapshotSource(fetcher: Fetcher = browserFetch): Source {
  return sourceAt((name) => `data/v1/report/${name}.json`, fetcher);
}

/** 가드 서버의 보고용 API. server가 비어 있으면 같은 출처다. */
export function liveSource(server: string, fetcher: Fetcher = browserFetch): Source {
  return sourceAt((name) => `${server}/v1/report/${name}`, fetcher);
}

function sourceAt(urlOf: (name: string) => string, fetcher: Fetcher): Source {
  const at =
    <T>(name: string): Load<T> =>
    (signal) =>
      getJson<T>(urlOf(name), signal, fetcher);
  return {
    meta: at("meta"),
    overview: at("overview"),
    results: at("results"),
    gates: at("gates"),
    limits: at("limits"),
    runs: at("runs"),
    trial: ({ run, task, trial }) => {
      // 주소창에서 온 글자다. 이름으로 쓸 수 있는 글자만 요청에 넣는다
      if (![run, task, trial].every((part) => /^[A-Za-z0-9_-]+$/.test(part))) {
        return () => Promise.reject(new LoadError("missing", "실행, 과제, 시행의 이름이 아니다"));
      }
      return at(`runs/${run}/trials/${task}/${trial}`);
    },
  };
}

async function getJson<T>(url: string, signal: AbortSignal, fetcher: Fetcher): Promise<T> {
  let text: string;
  try {
    const response = await fetcher(url, { signal });
    if (response.status === 404) throw new LoadError("missing", `${url}: 404`);
    if (!response.ok) throw new LoadError("unreachable", `${url}: ${String(response.status)}`);
    text = await response.text();
  } catch (error) {
    if (error instanceof LoadError || signal.aborted) throw error;
    throw new LoadError("unreachable", `${url}: 답을 받지 못했다`, { cause: error });
  }
  try {
    // 모양은 서버의 응답 모델이 정하고, 스냅숏은 그 바이트 그대로다. 여기서는 JSON인지만 본다
    return JSON.parse(text) as T;
  } catch (error) {
    throw new LoadError("malformed", `${url}: JSON이 아니다`, { cause: error });
  }
}
