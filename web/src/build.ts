/** 빌드의 종류. snapshot은 함께 배포한 파일을, live는 가드 서버를 읽는다. 빌드할 때 정하고 실행 중에 바뀌지 않는다. */
export type Build = { kind: "snapshot"; made?: Made } | { kind: "live"; server: string };

/** 이 사이트를 만든 커밋과 시각. 함께 배포하는 data/build-info.json의 값이다. */
export interface Made {
  commit: string;
  built_at: string;
}

/** build-info.json의 글을 읽는다. 모양이 다르면 던져서 빌드가 실패한다. */
export function readMade(text: string): Made {
  const { commit, built_at } = JSON.parse(text) as Partial<Record<keyof Made, unknown>>;
  if (typeof commit !== "string" || !/^[0-9a-f]{40}$/.test(commit)) throw new Error("build-info.json의 commit이 커밋 해시가 아니다");
  if (typeof built_at !== "string" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(built_at)) throw new Error("build-info.json의 built_at이 UTC 시각이 아니다");
  return { commit, built_at };
}

/**
 * 환경 변수 WEB_BUILD(snapshot, live)와 WEB_SERVER(live의 서버 주소)를 읽는다. 모르는 값이면 던져서 빌드가 실패한다.
 * TCG_로 시작하는 이름을 쓰지 않는다. 스냅숏의 누출 검사가 그런 변수의 값을 비밀로 본다.
 */
export function readBuild(env: Readonly<Record<string, string | undefined>>): Build {
  const kind = env.WEB_BUILD ?? "snapshot";
  const server = env.WEB_SERVER ?? "";
  if (kind === "snapshot") {
    if (server !== "") throw new Error("WEB_SERVER는 live 빌드에만 쓴다 (WEB_BUILD=live)");
    return { kind };
  }
  if (kind !== "live") throw new Error(`WEB_BUILD는 snapshot이나 live여야 한다: ${kind}`);
  if (server !== "" && !isOrigin(server)) {
    throw new Error(`WEB_SERVER는 http(s)://호스트[:포트]여야 한다 (경로와 끝의 / 없음): ${server}`);
  }
  return { kind, server };
}

function isOrigin(text: string): boolean {
  return /^https?:/.test(text) && URL.canParse(text) && new URL(text).origin === text;
}

/** 빌드한 index.html의 CSP. 연결은 자기 출처와 live의 서버만 된다. */
export function contentSecurityPolicy(build: Build): string {
  const server = build.kind === "live" && build.server !== "" ? ` ${build.server}` : "";
  return [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "font-src 'self'",
    "img-src 'self'",
    "media-src 'self'",
    `connect-src 'self'${server}`,
    "base-uri 'none'",
    "form-action 'none'",
  ].join("; ");
}
