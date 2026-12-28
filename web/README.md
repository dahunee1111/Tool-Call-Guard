# 웹

측정 결과와 실행 기록을 보여 주는 화면이다. 모양과 문구는 `docs/design-reference/`, 설계는 `docs/design-site.md`를 따른다. 화면의 내용은 아직 넣지 않았다 (PR 9-12).

Node.js의 버전은 `.node-version`에 있다. 스냅숏과 가드 서버에는 저장소의 파이썬 환경(`uv sync`)이 필요하다. 명령은 모두 `web/`에서 한다.

## 설치

```
npm ci
npx playwright install --only-shell chromium
```

둘째 줄은 브라우저 테스트에만 필요하다.

## 스냅숏 만들기

```
npm run snapshot
npm run snapshot -- --check
```

첫 줄은 보고용 응답을 `public/data/`에 만든다. 커밋하지 않는다. 둘째 줄은 커밋된 목록(`results/snapshot.sha256`)과 비교만 한다.

## 개발 서버

```
npm run dev
npm run dev:live -- http://localhost:8765
```

첫 줄은 스냅숏을 읽는다. 둘째 줄은 가드 서버를 읽는다. 서버 설정의 `cors_origins`에 개발 서버의 출처(`http://localhost:5173`)를 넣어야 한다.

## 빌드

| 명령 | 결과 | 데이터를 읽는 곳 |
| --- | --- | --- |
| `npm run build` | `dist/` | 함께 넣은 스냅숏 |
| `npm run build:live` | `dist-live/` | 같은 출처의 가드 서버 |
| `npm run build:live -- http://localhost:8765` | `dist-live/` | 그 주소의 가드 서버 |

환경 변수로는 `WEB_BUILD`(`snapshot`, `live`)와 `WEB_SERVER`다. 모르는 값이면 빌드가 실패한다.

## API 타입

`src/api/schema.ts`는 `openapi.json`에서 만든다. 손으로 고치지 않는다. 서버의 응답 모양을 바꿨으면 저장소의 맨 위 폴더에서 첫 줄을, `web/`에서 둘째 줄을 한다.

```
PYTHONUTF8=1 PYTHONPATH=src uv run python -m server.openapi
npm run types
```

## 검사와 테스트

| 명령 | 보는 것 | 먼저 할 것 |
| --- | --- | --- |
| `npm run types:check` | 타입 파일이 `openapi.json`과 같음 | |
| `npm run lint`, `npm run typecheck` | 린트, 타입 | |
| `npm test` | 단위 테스트, 소스 파일의 규칙 | |
| `npm run test:compare` | snapshot과 live 구현이 모든 응답에서 같음 | `snapshot` |
| `npm run test:dist` | 빌드 결과 (소스맵, 밖의 주소, 경로) | `snapshot`, `build` |
| `npm run test:e2e` | 브라우저 (폭 1280과 390, 접근성, live) | `snapshot`, `build`, `build:live -- http://127.0.0.1:8791` |
| `npm run sizes` | 글꼴과 빌드의 크기 | `build` |

`test:compare`와 `test:e2e`는 가드 서버를 실제로 띄운다 (포트 8792와 8791). 키와 모델을 쓰지 않는다.
