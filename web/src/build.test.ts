import { describe, expect, it } from "vitest";
import { contentSecurityPolicy, readBuild, readMade } from "./build.ts";

describe("readBuild", () => {
  it("기본은 snapshot이다", () => {
    expect(readBuild({})).toEqual({ kind: "snapshot" });
    expect(readBuild({ WEB_BUILD: "snapshot", WEB_SERVER: "" })).toEqual({ kind: "snapshot" });
  });

  it("live는 서버 주소를 받고, 없으면 같은 출처다", () => {
    expect(readBuild({ WEB_BUILD: "live" })).toEqual({ kind: "live", server: "" });
    for (const server of ["http://localhost:8000", "https://guard.example"]) {
      expect(readBuild({ WEB_BUILD: "live", WEB_SERVER: server })).toEqual({ kind: "live", server });
    }
  });

  it.each(["", "Live", "production"])("모르는 종류는 실패한다: %j", (kind) => {
    expect(() => readBuild({ WEB_BUILD: kind })).toThrow("WEB_BUILD");
  });

  it.each(["localhost:8000", "http://localhost:8000/", "http://a/b", "ftp://a", "http://a; script-src *", "javascript:alert(1)"])(
    "출처가 아닌 주소는 실패한다: %s",
    (server) => {
      expect(() => readBuild({ WEB_BUILD: "live", WEB_SERVER: server })).toThrow("WEB_SERVER");
    },
  );

  it("snapshot에 서버 주소를 주면 실패한다", () => {
    expect(() => readBuild({ WEB_SERVER: "http://localhost:8000" })).toThrow("live");
  });
});

it("CSP의 연결은 자기 출처와 설정한 서버뿐이다", () => {
  const connect = (build: Parameters<typeof contentSecurityPolicy>[0]) =>
    contentSecurityPolicy(build).split("; ").find((rule) => rule.startsWith("connect-src"));
  expect(connect({ kind: "snapshot" })).toBe("connect-src 'self'");
  expect(connect({ kind: "live", server: "" })).toBe("connect-src 'self'");
  expect(connect({ kind: "live", server: "http://localhost:8000" })).toBe("connect-src 'self' http://localhost:8000");
  expect(contentSecurityPolicy({ kind: "snapshot" })).toMatch(/^default-src 'none'; /);
  expect(contentSecurityPolicy({ kind: "live", server: "http://localhost:8000" }).split("; ")).toContain("media-src 'self'");
});

describe("readMade", () => {
  const info = { commit: "35dd4e3f00000000000000000000000000000000", built_at: "2026-12-29T03:04:05Z" };

  it("커밋과 시각만 꺼낸다", () => {
    expect(readMade(JSON.stringify({ ...info, other: 1 }))).toEqual(info);
  });

  it.each([{ commit: "35dd4e3" }, { commit: undefined }, { built_at: "2026-12-29" }, { built_at: "2026-12-29T03:04:05+09:00" }])("모양이 다르면 실패한다: %j", (change) => {
    expect(() => readMade(JSON.stringify({ ...info, ...change }))).toThrow("build-info.json");
  });
});
