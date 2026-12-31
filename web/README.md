# 웹

측정 결과와 실행 기록을 보여 주는 화면이다. 모양과 문구는 `docs/design-reference/`, 설계는 `docs/design-site.md`를 따른다. 화면은 여섯이고, 운영 화면은 가드 서버에 붙는 live 빌드에만 있다.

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

## 운영 화면 열기

게이트가 정하지 못한 호출을 승인하거나 거절하는 화면이다 (`#/ops`). 키 둘로 띄운 가드 서버가 있어야 한다. 모델을 부르지 않는다. 열어 보기만 하려면 맨 위 [README](../README.md#docker-compose로-띄우기)의 Docker로 띄우는 법이 가장 쉽다.

아래는 화면을 고치면서 볼 때의 방법이다. 1번과 3번은 저장소의 맨 위 폴더에서 한다.

1. `examples/airline-demo/server.json`을 복사해 `"cors_origins": ["http://localhost:5173"]`을 더한다. 복사한 파일은 커밋하지 않는다. 환경 변수 `TCG_AGENT_KEY`와 `TCG_OPERATOR_KEY`에 32자 이상의 서로 다른 값을 넣고 서버를 띄운다.

   ```
   PYTHONUTF8=1 PYTHONPATH=src uv run python -m server --config <복사한 파일>
   ```

2. 다른 터미널의 `web/`에서 `npm run dev:live -- http://127.0.0.1:8765`를 하고 `http://localhost:5173/#/ops`를 연다. 운영 키는 `TCG_OPERATOR_KEY`에 넣은 값이다.
3. 또 다른 터미널에서 시연 명령을 돌린다. 승인 대기 2건이 나온다. 300초 안에 정하지 않으면 만료된다.

   ```
   PYTHONUTF8=1 PYTHONPATH=src uv run python -m airline_demo --db demo.sqlite3
   ```

키는 주소, 파일, 명령줄에 적지 않는다.

## 빌드

| 명령 | 결과 | 데이터를 읽는 곳 |
| --- | --- | --- |
| `npm run build` | `dist/` | 함께 넣은 스냅숏 |
| `npm run build:live` | `dist-live/` | 같은 출처의 가드 서버 |
| `npm run build:live -- http://localhost:8765` | `dist-live/` | 그 주소의 가드 서버 |

환경 변수로는 `WEB_BUILD`(`snapshot`, `live`)와 `WEB_SERVER`다. 모르는 값이면 빌드가 실패한다.

snapshot 빌드는 바닥글에 어느 커밋으로 언제 만들었는지를 적는다. `npm run snapshot`이 만든 `public/data/build-info.json`에서 빌드할 때 읽으므로 스냅숏을 먼저 만들어야 한다. live 빌드에는 이 줄이 없다.

두 빌드 모두 `../docs/demo/`의 시연 영상(`tool-call-guard-demo.mp4`)과 대표 그림(`.png`)을 읽어 사이트의 `demo/`에 같은 이름으로 낸다. 파일이 없으면 빌드가 실패한다. `web/` 안에 복사본을 두지 않는다. 개발 서버도 같은 주소로 내준다.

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
| `npm run test:claims` | 결과에 기댄 문장이 참이고, 값을 바꾸면 거짓이 됨 | `snapshot` |
| `npm run test:trials` | 공개하는 시행 302개를 두 언어로 모두 그려 응답과 비교. 도장과 구간의 수를 보려면 `-- --reporter=default` | `snapshot` |
| `npm run test:compare` | snapshot과 live 구현이 모든 응답에서 같음 | `snapshot` |
| `npm run test:dist` | 빌드 결과 (소스맵, 밖의 주소, 경로, 라이선스, 쓰는 그림 기호만 있음, 운영 화면이 없음), 올린 것을 확인하는 스크립트 (포트 4175) | `snapshot`, `build` |
| `npm run test:e2e` | 브라우저 (폭 1280과 390, 화면의 숫자와 그림, 말투, 접근성, live, 운영 화면과 시연 명령) | `snapshot`, `build`, `build:live -- http://127.0.0.1:8791` |
| `npm run test:docker` | 이미지를 만들고 docker compose로 띄워 시연까지 (포트 18765). 처음에는 몇 분 걸린다 | Docker를 켠다 |
| `node scripts/check-site.mjs <주소> [<커밋>]` | 올라간 사이트의 파일을 다시 받아 커밋된 목록과 비교. 커밋을 주면 그 커밋의 것이 보일 때까지 5분까지 기다린다 | |
| `npm run sizes` | 글꼴과 빌드의 크기 | `build` |

`test:compare`와 `test:e2e`는 가드 서버를 실제로 띄운다 (포트 8792와 8791). 모델을 쓰지 않는다. 운영 화면의 테스트가 쓰는 키는 실행할 때마다 만들고 어디에도 적지 않는다.

## 공개 사이트와 QR 코드

main에 병합되면 `pages` 워크플로가 사이트를 올리고, 올린 것을 `check-site.mjs`로 확인한다. 공개 주소는 `package.json`의 `homepage`에 있다. 주소가 바뀌면 `homepage`와 맨 위 README를 고치고 `npm run qr`로 `docs/qr/site.svg`를 다시 만든다.

## 화면 사진 찍기

맨 위 README에 넣은 사진 셋을 다시 찍는다. 화면을 바꾸면 다시 찍어 함께 커밋한다. 저절로 바뀌지 않는다.

```
npm run snapshot
npm run build
npm run build:live -- http://127.0.0.1:8791
npm run shots
```

`docs/screenshots/`에 `overview.png`(개요), `runs.png`(막힌 호출이 고쳐져 통과하는 기록), `ops.png`(시연 명령을 돌린 직후의 운영 화면)가 나온다. 운영 화면은 가드 서버를 임시 키로 띄워 찍고, 찍은 뒤 끈다. 키는 어디에도 남지 않는다. 찍을 때마다 "남은 시간"의 숫자가 조금 다르다. CI에서는 돌지 않는다. 찍은 뒤에는 사진을 열어 본다.

## 시연 영상 찍기

맨 위 README에 건 시연 영상을 다시 찍는다. 운영 화면이나 시연 명령의 출력, 영상에 넣는 글(`tests/video/text.json`)을 바꾸면 다시 찍어 함께 커밋한다. 저절로 바뀌지 않는다.

```
npm run build:live -- http://127.0.0.1:8791
npm run video
```

`docs/demo/`에 영상(`tool-call-guard-demo.mp4`), 대표 그림(`.png`), 기록(`.json`)이 나온다. 몇 분 걸린다. 가드 서버를 임시 키로 띄우고 시연 명령을 돌려, 틀(`tests/video/stage.html`)과 운영 화면을 같은 시각으로 따로 찍어 붙인다. 모델을 부르지 않는다. 포트 4174와 8791을 쓴다.

영상을 붙이는 ffmpeg은 `uv`가 `imageio-ffmpeg` 꾸러미로 그때 받는다. 이미 깔린 것을 쓰려면 환경 변수 `FFMPEG`에 경로를 넣는다. 찍은 장은 `test-results/video/`에 남고 커밋하지 않는다. 찍은 것이 기록과 맞는지는 저장소 맨 위에서 `uv run pytest tests/test_demo_video.py`가 본다.

## 라이선스 파일

빌드는 묶음에 실제로 든 것의 라이선스 파일과 τ²-bench의 것을 `licenses/`에 함께 낸다. 목록은 `vite.config.ts`의 `LICENSES`이고, 코드나 글꼴이 들어가는 패키지 여덟과 묶음에 짧은 도우미 코드를 넣는 빌드 도구 둘(rolldown, vite)이 있다. Vite의 도우미는 live의 묶음에만 들어가므로 snapshot은 열 개, live는 `licenses/vite.txt`까지 열한 개를 낸다.

목록에 없는 패키지가 묶음에 들어가면 빌드가 실패한다. 그때는 이 목록, 맨 위의 `THIRD_PARTY_NOTICES.md`, `tests/support/licenses.ts`에 더한다. 어디에서 왔는지 모르는 모듈이 있어도 실패한다. 빌드 도구가 새 도우미를 넣은 것이면 `vite.config.ts`의 `HELPERS`에 그 id의 앞부분을 더한다.

## 그림 기호

[Lucide](https://lucide.dev)의 기호를 `lucide-react`(버전 고정)에서 가져온다. 가져오는 곳은 `src/parts/icons.ts` 하나이고 (운영 화면의 것은 `OPS_ICONS`), 화면은 쓰임의 이름으로 `<Icon of="..." size={...} />`나 `<IconPlate>`를 쓴다. 기호는 꾸밈이라 낭독기가 읽지 않는다. 뜻은 옆의 글로 적는다. 라이선스(ISC, 일부는 MIT)는 빌드가 `licenses/lucide-react.txt`로 넣는다.

응답에 없는 기호를 도구 이름이나 `id`로 고르는 표는 `src/parts/pickIcon.ts`에 있다. 응답에 새 이름이 생기면 여기에 더한다.

## 화면에 글을 더할 때

- 문장은 합니다체로 쓴다. 브라우저 테스트와 `test:trials`가 본다.
- 응답에서 온 값은 `<Shown at={...} as="...">`로 그린다. 표시 규칙은 `src/display/rules.ts`에 있고, 다른 계산은 하지 않는다.
- 한국어로 옮긴 글은 `<Translated>`로 그린다. 굵게, 줄 머리의 "- ", 백틱만 꾸민다 (`src/display/translated.ts`). 영어 원문은 `<Shown>`으로 글자를 바꾸지 않고 그리고 `lang="en"`을 건다.
- 숫자가 든 고정 문구는 `tests/e2e/screens.spec.ts`의 목록에 이유와 함께 적는다.
- 결과가 달라지면 거짓이 되는 문장은 `src/claims.ts`에 참인지 보는 함수와 함께 넣고 `<Claim id="...">`로 감싼다. 거짓으로 만드는 값은 `tests/claims/`에 적는다.
- 새 화면은 `tests/e2e/screens.spec.ts`의 `CHECKS`에 이름과 응답 파일을 더한다. 응답 둘을 쓰는 실행 기록은 `tests/e2e/runs.spec.ts`에 따로 있다.
