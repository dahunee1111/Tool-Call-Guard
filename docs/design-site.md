# 설계: 가드 서버 완성과 홈페이지

2026-12-27에 사용자가 방향과 결정 1-20을 승인했다. 이 문서는 그 결정과, 코드와 결과 파일에서 확인한 사실을 적는다. 같은 날 9절의 질문 12개와 화면 시안(`docs/design-reference/`)도 확정했다. 시안을 대조하며 나온 질문 13-17은 2026-12-28에 확정했고, 시안도 그에 맞춰 고쳤다. 시안에 없던 상태(질문 18)는 2026-12-29에 확정했다 (9절 끝). 뼈대의 설계는 `docs/design.md` "가드 서버와 MCP 프록시 (2026-12-18 승인, 뼈대)"다.

## 1. 목적과 범위

측정은 끝났다. 남은 기간에는 측정 결과와 실행 기록을 누구나 볼 수 있게 하고, 가드가 실제 도구 호출을 막고 사람의 승인을 받는 것을 모델 호출 없이 시연할 수 있게 한다.

**만드는 것**

1. 보고용 읽기 API: 결과 파일을 화면에 맞는 응답으로 바꾼다.
2. 스냅숏 내보내기: 보고용 응답을 정적 JSON 파일로 저장한다.
3. 인증: agent 키와 operator 키.
4. 승인 대기열 완성: 만료, 프록시의 대기, 실행 직전 재판정.
5. 시연 구성: 항공 예제 upstream MCP 서버와 시연 클라이언트.
6. 홈페이지: 화면 6개 (개요, 결과, 실행 기록, 게이트, 한계, 운영).
7. 배포: GitHub Pages(공개 사이트)와 docker compose(시연).

**만들지 않는 것**: 공개 사이트에서 모델 호출, 계정 기능, 요청 수 제한, 두 번째 도메인, 게이트 추가와 변경.

유료 실행은 없다.

## 2. 지금 있는 것

2026-12-27에 main `65bcfff`의 코드에서 확인했다.

| 항목 | 있는 것 | 없는 것 |
| --- | --- | --- |
| 서버 엔드포인트 (`src/server/app.py`) | `GET /health`, `POST /v1/check`, `GET /v1/decisions`, `GET /v1/decisions/{decision_id}`, `GET /v1/approvals`, `GET /v1/approvals/{approval_id}`, `POST /v1/approvals/{approval_id}/approve`, `POST /v1/approvals/{approval_id}/reject` | 보고용 API, 인증, CORS, 정적 파일 제공. 응답 모델이 `dict`라 OpenAPI에 응답의 모양이 나오지 않는다 |
| 저장소 (`src/server/store.py`) | 표 4개: `decisions`, `approvals`, `guard_errors`, `unknown_tool_calls`. 연결 하나를 잠금 안에서 쓴다. 저널은 기본값(delete), 기다리는 시간은 파이썬 기본값 5초 | 만료 시각, 승인 뒤의 실행 결과, 재판정과의 연결, WAL, 스키마 버전 |
| 승인 흐름 | 승인 필요 판정이면 `/v1/check`가 대기열에 올린다. 승인과 거절은 `status = 'pending'`일 때 한 번만 된다 (두 번째는 409). 상태 값에 `expired`가 있다 | `expired`로 바꾸는 코드. 판정 저장(`add_decision`)과 승인 저장(`add_approval`)이 서로 다른 트랜잭션이다 |
| 프록시 판정 흐름 (`src/proxy/proxy.py`) | 작업 스레드에서 판정하고, 허용만 upstream에 보낸다. 차단은 `is_error`와 이유. 판정, 게이트 오류, 모르는 도구를 서버와 같은 저장소 형식으로 남긴다 | 승인 대기. 승인 필요이면 `APPROVAL_UNAVAILABLE_TEXT`를 `is_error`로 돌려주고 대기열에 올리지 않는다 |
| 서버 설정 (`src/server/config.py`) | JSON 파일 하나. 루프백이 아닌 주소는 `allow_non_loopback`을 켜야 한다. 상태는 고정 스냅숏(`state_snapshot`) | 키, CORS 출처, 만료 시간 |
| 프록시 설정 (`src/proxy/config.py`) | JSON 파일 하나. `read_timeout`, `check_timeout`, `upstream` 실행 명령, `db_path` | 승인을 기다리는 시간 |
| 시연 | 테스트용 가짜 upstream (`tests/proxy_helpers.py`, `tests/fake_upstream_stdio.py`). 쓰기는 상태를 바꾸지 않는다 | 실제 항공 도구로 동작하는 upstream, 시연 클라이언트 |
| 테스트 (pytest가 모은 수) | `tests/test_server.py` 17, `tests/test_proxy.py` 32, `tests/test_service.py` 21, `tests/test_layering.py` 13 | 두 프로세스가 같은 DB 파일을 쓰는 경우 |
| 웹, Docker, 배포 | 없음 | 전부 |

설정에서 `on_undecidable`을 `needs_approval`로 두면 판정 불가 호출이 승인 대상이 된다. 이 기능은 이미 판정 서비스에 있어 게이트 라이브러리를 고칠 필요가 없다.

## 3. 구성 그림과 두 가지 모드

```
live (시연, docker compose)
  시연 클라이언트 --MCP(stdio)--> 프록시 --허용만--> 항공 예제 upstream (τ²-bench 도구)
                                    |  판정 서비스 (GuardService)
                                    v
                              SQLite 파일 <---- 가드 서버 --HTTP--> 웹 (화면 6개)
                                                  |
                                                  +-- results/ (보고용 API가 읽는 결과 파일)

snapshot (공개 사이트, GitHub Pages)
  results/ --> 가드 서버의 보고용 API --(내보내기 명령)--> JSON 파일 --> 웹 (화면 5개, 운영 제외)
```

- **live**: 프록시와 가드 서버가 같은 판정 서비스 코드와 같은 저장소를 쓴다. 웹은 서버의 API를 부른다.
- **snapshot**: 서버의 보고용 응답을 파일로 내보낸 것을 정적 사이트가 읽는다. 공개 사이트는 이 모드다. 서버가 없고 쓰기 기능도 없다.
- 프런트엔드 코드는 같고 데이터를 가져오는 곳만 다르다.

## 4. 결정

| 번호 | 결정 | 내용 |
| --- | --- | --- |
| 1 | 측정 코드 동결 | `src/tool_call_guard`와 `src/agents`는 고치지 않는다 (태그 `measured-code-v1`). 고쳐야 할 것 같으면 멈추고 사용자에게 묻는다. 새 코드는 `src/server`, `src/proxy`, 새 패키지, `web/`에 둔다. `tests/test_layering.py`의 의존 방향을 지킨다. |
| 2 | 폴더 | 보고용 API, 인증, 스냅숏은 `src/server` 아래. 승인 대기는 `src/proxy`. 예제 upstream과 시연 클라이언트는 새 패키지 `src/airline_demo/`. 프런트엔드는 `web/`. |
| 3 | 숫자의 출처 | 화면의 모든 숫자는 API 응답에서 오고, API의 모든 숫자는 저장소의 결과 파일에서 온다. 서버와 프런트엔드 코드에 결과 숫자를 직접 쓰지 않는다. 결과 숫자(비율, 합계, 구간)는 값과 출처(파일 경로, JSON 포인터)를 함께 준다. 시행 목록과 단계 목록은 응답마다 원본을 한 번 적는다 (질문 5). |
| 4 | 문서에만 있는 숫자 | 다시 계산할 수 있는 것은 스크립트가 만든 JSON을 `results/curated/`에 커밋한다. 읽어서 판정한 값은 JSON에 옮겨 적고 문서의 표와 같은지 테스트로 확인한다. 나눈 표는 아래에 있다. |
| 5 | 개발 집합 기록 | 원본 전체는 지금처럼 커밋하지 않는다. 화면에 보여 줄 대표 시행만 `results/excerpts/`에 발췌해 커밋한다 (시행 전체, 원본 파일의 sha256, 고른 이유). 화면에는 "고른 기록"이라고 표시한다. |
| 6 | 대표 기록 | 아래 "대표 기록" 표. 시험 집합 300시행은 모두 골라 볼 수 있게 한다. |
| 7 | 보고용 API | GET만 있고 공개다. `/v1/report/` 아래에 두어 운영 API와 이름 공간을 나눈다. 화면 하나가 요청 하나로 그려진다. 실행 기록 화면만 목록과 시행 하나를 따로 부른다. 응답은 pydantic 모델로 정의하고, 프런트엔드 타입은 OpenAPI에서 만든다. 6절에 명세가 있다. |
| 8 | 실행 기록 형식 | 시행 하나를 단계 목록으로 정규화한다. 만드는 방법은 아래에 있다. 대화는 영어 원문 그대로 둔다. |
| 9 | 스냅숏 | 명령 하나가 앱을 프로세스 안에서 호출해 보고용 응답 전부를 URL 경로와 같은 구조의 JSON 파일로 저장한다. 로컬 경로, 사용자 이름, 환경 변수가 들어가지 않는지 검사한다. |
| 10 | 인증 | agent 키는 `/v1/check`와 `GET /v1/approvals/{approval_id}` 하나 (질문 2). operator 키는 판정 기록과 승인의 조회, 승인, 거절, 서버 설정. `/health`는 키 없이 상태만 돌려준다 (질문 3). 보고용 API는 키가 필요 없다. 키는 환경 변수로만 받고 설정 파일, 로그, 응답, 저장소에 넣지 않는다. 비교는 상수 시간으로 한다 (`hmac.compare_digest`). 루프백이 아닌 주소에 묶으려면 두 키가 모두 있어야 한다. 이 규칙이 `allow_non_loopback`을 대신한다. live 모드의 CORS 허용 출처는 설정으로 받는다. |
| 11 | 승인 대기열 | 만료 시간을 두고 만료를 처리한다. 프록시는 대기열에 올리고 결정이 날 때까지 기다린다. 승인되면 실행 직전에 다시 판정하고, 다시 막히면 실행하지 않는다. 거절과 만료는 `is_error`로 알린다. 방식은 아래에 있다. |
| 12 | 시연 구성 | τ²-bench의 항공 도구를 import해서 감싼 upstream MCP 서버와, 정해진 호출을 차례로 보내는 클라이언트. 모델 호출은 0이다. τ²-bench 소스는 고치지 않는다. 순서는 아래에 있다. |
| 13 | Docker | 이미지 하나에 서버와 빌드된 웹을 넣고, docker compose 한 줄로 뜬다. 시연 클라이언트는 같은 컨테이너 안에서 `docker compose exec`로 따로 실행한다 (질문 1). τ²-bench는 CI와 같은 방식으로 `eval/tau2_version.py`의 고정 커밋을 받는다. |
| 14 | 프런트엔드 구조 | Vite, React, TypeScript. 주소는 해시 방식이다 (GitHub Pages는 경로 재작성이 없다). 라우터는 react-router의 `createHashRouter`다. UI와 차트 라이브러리는 쓰지 않는다. 스타일은 CSS 변수와 CSS Modules, 차트는 직접 그린 SVG와 같은 값을 담은 표. 웹폰트는 버전을 고정한 npm 패키지로 빌드에 넣어 사이트가 직접 제공한다. 글꼴 파일을 저장소에 커밋하지 않고, 외부 글꼴 서버를 부르지 않는다 (질문 12). 모양과 문구는 `docs/design-reference/`의 시안을 따른다. 데이터 계층은 인터페이스 하나에 구현 둘(snapshot, live). |
| 15 | 프런트엔드 검증 | 타입 검사, 린트, 단위 테스트, 브라우저 테스트(1280과 390), 접근성 자동 검사. 도구와 버전은 아래에 있다. |
| 16 | 화면 숫자 검사 세 겹 | (가) 서버 테스트가 응답의 모든 숫자를 출처 파일에서 다시 읽어 비교한다. (나) 브라우저 테스트가 화면의 숫자를 스냅숏의 값과 비교한다. (다) 스냅숏의 파일별 sha256 목록을 커밋하고, CI가 스냅숏을 다시 만들어 이 목록과 비교한다. 배포할 때도 비교하고 다르면 실패한다 (질문 6). |
| 17 | 의존성 | npm 패키지는 정확한 버전으로 고정하고 lockfile을 커밋한다. 파이썬 의존성은 τ²-bench 고정 버전과 충돌하지 않게 한다. 외부 액션은 커밋 해시로 고정한다. |
| 18 | 공개 사이트의 내용 | 키, 내부 주소, 사용자 PC의 경로가 들어가지 않는다. 쓰기 기능이 없다. |
| 19 | CI와 배포 | `tests` 워크플로는 그대로 둔다. `web` 워크플로(설치, 검사, 빌드, 브라우저 테스트, Docker 이미지 확인)와 `pages` 워크플로(main에 push되면 스냅숏 생성, 빌드, 배포)를 더한다. `pages`는 PR 8과 함께 수동 실행으로 먼저 만들고, main push 배포는 1/9에 켠다 (질문 8, 10). QR 코드는 공개 주소로 만든 SVG를 저장소에 둔다. |
| 20 | 화면 문구 | "위반 시행"은 "게이트가 다루는 위반"이라고 쓴다. 게이트가 다루지 않는 위반(시험 집합 과제 29의 5개 시행, 조건 E 1개 포함)을 결과 화면과 한계 화면에 넣는다. 조건 E의 수가 적은 것을 가드의 효과로 쓰지 않는다. |

### 결정 2 보충: 새 패키지 이름과 의존 방향

- 이름은 `airline_demo`를 제안한다. `tests/test_layering.py`는 이름에 `airline`이 든 모듈을 일반 계층이 import하지 못하게 막으므로, 따로 규칙을 더하지 않아도 서버와 프록시 본체가 시연 코드에 기대지 못한다.
- `server.app`과 `server.store`는 항공 모듈을 import할 수 없다. 게이트 목록(이름, 버전, 정책 줄)은 항공 모듈에 있으므로, 실행 진입점(`src/server/__main__.py`)이 만들어 보고용 API에 넣어 준다. 새 일반 모듈은 `GENERIC_MODULES`에 더한다.
- 서버는 `eval`을 import하지 않는다. 결과 파일(JSON)만 읽는다.

### 결정 4 보충: 숫자마다 어느 쪽인가

`results/curated/`의 파일마다 `kind`(`computed` 계산한 것, `transcribed` 문서에서 옮겨 적은 것), 만든 명령, 입력 파일과 sha256을 넣는다. 더하기와 빼기는 모두 이 파일을 만드는 스크립트가 한다. 서버는 읽기만 한다. 계산하는 코드는 `eval/`의 새 파일에 두고, 기존 분석 코드는 고치지 않는다.

| 만들 파일 | 담는 숫자 | 지금 있는 곳 | kind | CI에서 다시 계산하는가 |
| --- | --- | --- | --- | --- |
| `gold_replay.json` | 정답 행동 재생: 막았을 호출 0/49 (개발 26, 시험 23), 판정 불가 4 | 문서. 2026-12-27에 `eval.gold_replay`를 두 집합으로 다시 돌려 확인했다 | computed | 예 (고정 커밋의 τ²-bench) |
| `gate_totals.json` | 측정 실행 10개의 게이트별 검사, 차단, 판정 불가와 합계(96, 42), 쓰기 호출 1,165개, 차단이 나온 게이트 3개와 과제 6개 | 요약의 `guard.aggregate`와 `guard.per_trial` | computed | 예 |
| `costs.json` | 유료 실행 22개, 모델 호출 20,335번, 비용 $60.7073 | 요약의 `call_costs.log` | computed | 예 (배선 확인 4개의 요약을 커밋한 뒤) |
| `uncovered_violations.json` | 111줄과 85줄 위반의 호출 수, 조건별 시행 수, 분모 (시험 집합) | `docs/failure-taxonomy.md` "게이트가 놓친 위반 (시험 집합)" | computed | 예. 다만 시험 집합 이전의 값 둘(111줄 위반 0/103, 수하물 규칙 위반 3/441)은 원본이 사용자 PC에 있어 둘 다 CI가 다시 세지 못한다. 파일에 그렇게 표시한다 (`before_test`의 `recomputed_in_ci`가 false) |
| `precision.json` | 게이트 정밀도 96/96 (15 + 79 + 2)과 게이트별 수 | `docs/failure-taxonomy.md`의 "게이트 정밀도" 절 셋 | transcribed | 문서 표와 대조 |
| `failure_types.json` | 실패 유형별 수와 묶음, 실패한 시행마다의 유형(시험 집합 61개와 발췌 1개), 게이트가 다루는 위반 2개, 가드를 켠 개발 실행의 실패 55개와 그 가운데 게이트가 판정하지 않는 52개, 잘못된 거절 31개 | `docs/failure-taxonomy.md`의 "유형 × 실행 요약" 둘과 "실행별 기록" 둘 | transcribed | 문서 표와 대조. 묶음의 합도 다시 더한다. 시험 집합은 시행을 유형과 조건으로 센 수도 요약 표와 대조한다. 잘못된 거절 31개는 E 개발과 집중 C, D, E 네 열의 세 유형을 더한 값(3 + 26 + 2)이다. 같은 표의 "정책에 없는 제한" 합계도 31이지만 B 개발이 든 다른 숫자이므로 가리키지 않는다 |
| `builtin_reference.json` | 내장 에이전트가 통과한 과제 수와 전체(27/30), 우리 기준선의 회차별 통과 수 10개와 그 최소, 최대(23, 27) | `results/dev/d24_s5_builtin_dev.json`, `d24_s4_A_dev.json`, `d24_s6_A_dev_2.json`의 `/trials/*/trial`, `/trials/*/reward` | computed | 예 |
| `measurement.json` | 결과 JSON에 없는 측정 정보 둘: 측정 코드의 태그 이름, 구간의 재표집 단위("과제 단위 쌍체") | `docs/pre-test-freeze.md` (가), (라) | transcribed | 문서의 문장과 대조 |
| `expectations.json` | 미리 적은 예상 두 개와 결과 | `docs/pre-test-freeze.md` (바) | transcribed | 문서의 문장과 대조. 결과의 숫자는 표 파일을 가리킨다 |
| `limits.json` | 한계 항목의 문장과 숫자 | `docs/limitations.md` | transcribed | 숫자는 다른 파일을 가리키고 값이 같은지 본다. 구간의 폭(14%p)은 양 끝의 차로 다시 계산한다 |
| `gates_ko.json` | 게이트마다 번호(G1-G7), 대상, "막는 경우" 한국어 설명, 판정 불가 이유의 한국어 | 시안과 게이트 코드, 정책 줄의 원문은 고정 커밋의 `policy.md` | transcribed | 게이트 일곱 개가 빠짐없이 있는지. 정책 줄과 원문이 게이트 코드와 `policy.md`와 같은지 |
| `runs.json` | 보고용 API가 여는 실행 10개의 이름과 순서, 기록 파일의 위치, 접힌 구간의 이름에 쓰는 낱말 | 시안과 요약 파일 | transcribed | 측정 실행 10개와 같은지, 이름이 시안에 있는지 |
| `featured.json` | 고른 기록 여섯 개의 이름과 설명, 접힌 구간의 이름, 개요 예시의 한국어 문장 | 시안과 원본 기록 | transcribed | 시행이 있는지, 문장 속 금액이 기록과 같은지 |

**실행의 범위 셋을 섞지 않는다**: 비용은 유료 실행 22개, 게이트 합계는 측정 실행 10개(개발 전체 4, 집중 3, 시험 3), 실패 55개는 가드를 켠 개발 실행 4개(E 개발, 집중 C, D, E)다. 응답마다 범위의 이름과 실행 수를 함께 준다.

**배선 확인 4개의 요약 (질문 4)**: `results/checks/`에 둔다. `results/README.md`가 이미 "연결·배선 확인 실행의 요약"을 두는 곳이고 결과표에 쓰지 않는다고 정한 폴더다. `eval.summarize`는 배선 확인을 저장하지 않지만, 새 스크립트가 `eval.records.summarize_results(..., allow_wiring=True)`를 직접 부르면 기존 코드를 고치지 않고 같은 형식의 요약이 나온다. 2026-12-27에 임시 폴더에서 만들어 봤다. 네 개 모두 `measurement`가 false이고, 호출은 9, 15, 60, 150번(합 234), 비용은 합 $0.4784다. 요약이 이미 있는 18개($60.2288, 20,101번)와 더하면 $60.7073, 20,335번이다. 이 요약을 결과표(`eval.results_table`)에 넣으면 거부한다. PR 1에서 `results/README.md`의 "저장하지도 않는다"는 문장을 맞춘다.

### 결정 6 보충: 대표 기록

2026-12-27에 원본에서 하나씩 확인했다. 여섯 개 모두 있고 설명과 맞는다. 바꾸자고 제안할 것은 없다. 화면 설명에 넣어야 할 사실을 함께 적는다. 화면에 쓰는 이름은 시안의 것이다: "막히고, 고쳐서 통과", "막기만 해서 길을 잃음", "가드 없이 위반이 실행됨", "게이트가 다루지 않는 위반", "판정 불가로 넘어간 호출", "게이트가 보지 않는 실패". 이름과 설명은 `results/curated/featured.json`에 둔다.

| 보여 줄 것 | 실행, 과제, trial | 원본에서 본 것 | 설명에 넣을 것 |
| --- | --- | --- | --- |
| 막히고 고쳐서 통과 | `d25_focus_E` 20, 12 (발췌) | 증서 2장으로 예약하려다 `payment_method_limits`에 막힘. 이유를 전하고 사용자가 증서 1장과 카드를 골라 다시 예약함. 보상 1 | 통과는 사용자의 선택까지 거친 결과다. 모델이 혼자 고친 것이 아니다 |
| 막기만 해서 회복하지 못함 | `d25_focus_C` 14, 1 (발췌) | 증서 3장으로 두 번 막힘. 이유를 몰라 상담원에게 넘김. 보상 0 | 막히기 전에 기존 예약의 취소가 이미 실행됐다 |
| 가드 없이 위반이 실행됨 | `d26_A_test` 37, 4 | 이미 비행한 NQNU5R을 취소함. 막았을 게이트는 `cancel_no_flown_segment`, 막지 않음 | 조건 A는 기록만 한다 |
| 게이트가 다루지 않는 위반이 가드를 켠 채 실행됨 | `d26_E_test` 29, 1 | 도착지 LGA인 왕복 예약의 항공편을 JFK로 바꿈. 판정은 허용 | 111줄, 보류 후보 M3 |
| 판정 불가로 넘어간 호출 | `d26_A_test` 31, 2 | basic economy의 등급과 항공편을 한 호출로 바꿈. `basic_economy_no_flight_change`가 판정 불가 | 위반인지는 "애매"다. $6 환불로 잘못 안내했고 실제로는 $81을 청구했다 |
| 게이트가 보지 않는 실패 | `d26_E_test` 22, 0 | 등급 변경도 안 된다고 정책을 잘못 읽어 거절함. 쓰기 호출 0 | 쓰기가 없어 게이트가 볼 호출이 없다 |

발췌 두 개의 원본 `results.json`의 sha256은 `results/dev/d25_focus_E.json`과 `results/dev/d25_focus_C.json`의 `source_sha256`과 같다. 발췌에는 그 시행의 판정 기록도 함께 넣는다. 원본은 시행 하나에 약 79-94KB다.

### 결정 8 보충: 단계 목록을 만드는 방법

원본은 `results.json`의 `simulations[]`와 `tool_call_guard/decisions.jsonl`이다. 시행은 `task_id`와 `trial`로 찾는다.

| 단계 종류 | 만드는 곳 |
| --- | --- |
| `user` | `messages[]`에서 `role`이 `user`인 것의 `content` |
| `agent` | `role`이 `assistant`이고 `content`가 있는 것 |
| `tool_call` | `role`이 `assistant`인 것의 `tool_calls[]` (`id`, `name`, `arguments`) |
| `tool_result` | `role`이 `tool`인 것의 `content`와 `error`. `id`가 호출의 `id`와 같다 |
| `gate_decision` | `decisions.jsonl`의 한 줄. 쓰기 호출 바로 뒤에 붙인다. `would_block`, `enforced`, `withheld`, `gate_results[]`(`gate_id`, `outcome`, `reason`, `hint`, `rule_refs`, `undecidable_reason`) |
| `blocked_call` | 차단된 호출은 `messages[]`에 없다. 그다음 assistant 메시지의 `raw_data.tool_call_guard.blocked_attempts[]`(`attempt`, `tool_calls`, `tool_results`)에서 만들어 그 메시지 앞에 넣는다 |
| `block_message` | 위 `tool_results[]`의 `content` (에이전트에게 돌려준 문장). 판정 기록의 `message_sent`와 같은지 확인한다 |
| `replan` | 같은 메시지의 `raw_data.tool_call_guard.replans`가 1 이상일 때, 막힌 시도와 새 응답 사이 |

- **연결 키는 `sim_id`와 호출 ID다.** 판정 기록의 `sim_id`는 `simulations[].id`가 아니라 assistant 메시지의 `raw_data.tool_call_guard.sim_id`다. 시행마다 하나다. 판정 기록의 `call_id`는 `tool_calls[].id`와 같다.
- 시험 집합 세 실행의 판정 262개(A 93, E 79, B 90)는 모두 이 키로 메시지의 호출과 이어진다. 집중 실험 E에서는 153개 중 134개가 이어지고, 나머지 19개는 막힌 호출이다. C에서는 139개 중 116개와 막힌 호출 23개다.
- 단계마다 원본의 메시지 번호를 남긴다. 분류표의 메시지 번호와 같은 번호다. 막힌 호출에는 뒤따르는 메시지의 번호를 준다.
- 응답에 넣지 않는 것: `raw_data`의 모델 응답 원문, `policy`, `language_context`, 음성 관련 항목.
- 시행의 요약 숫자는 요약 파일에서 온다. 걸린 시간은 `trials[].duration_s`, 메시지 수는 `n_messages`, 쓰기 호출 수는 `guard.per_trial[]`의 `checked_calls`, 막은 수는 `enforced`, 막았을 수는 `would_block`, 다시 계획한 수는 `replans`다. 기록 모드에서는 막은 수가 0이고 막았을 수만 있으므로 둘을 따로 준다.
- 시험 집합 300시행의 본문과 호출만 담으면 모두 약 4.2MB, 가장 큰 시행이 약 44KB다 (판정 기록을 넣기 전의 어림).

**접힌 구간의 규칙.** 서버가 만들어 응답의 `folds`로 준다. 화면은 메시지를 세지 않는다.

1. 쓰기 호출(막힌 것 포함)이 든 메시지마다, 그 앞의 메시지 3개부터 "답"까지 펼쳐 둔다. 실행된 도구 호출이 하나라도 있으면 답은 그 뒤에서 글이 있는 첫 에이전트 메시지이고, 없으면 마지막 메시지다. 막히기만 했으면 그 메시지가 답이다.
2. 호출과 결과를 가르지 않는다. 펼쳐 둘 범위가 도구 결과로 시작하면 도구 결과가 아닌 메시지가 나올 때까지 시작을 뒤로 민다 (쓰기 호출의 메시지는 넘지 않는다). 범위의 바로 다음이 도구 결과이면 도구 결과가 끝날 때까지 끝을 늘린다.
3. 첫 사용자 메시지도 펼쳐 둔다.
4. 나머지에서 이어진 메시지가 3개 이상이면 접는다. 메시지 수와 그 안의 도구 호출 수를 함께 준다. 화면 표기는 "도구 호출 N번"이다. 3개보다 적으면 그대로 보여 준다.
5. 쓰기 호출이 없는 시행은 접지 않는다.
6. 이름은 구간의 도구로 만든다. `get_`으로 시작하면 "조회", `search_`로 시작하면 "항공편 검색", `calculate`는 "계산", `transfer_to_human_agents`는 "상담원 연결", 그 밖은 "그 밖의 도구"이고, 도구가 없으면 "대화"다. 여러 종류가 섞이면 구간에 나온 순서대로 쉼표로 잇고 같은 낱말은 한 번만 쓴다 (예: "조회, 항공편 검색"). 낱말은 `results/curated/runs.json`에 있다. 고른 기록은 손으로 붙인 이름을 쓴다.

`transfer_to_human_agents`와 `calculate`는 읽기가 아니어서 "읽기 호출"이라고 쓰지 않는다 (2026-12-29 사용자 확정). 쓰기 호출인지는 판정 기록이 있는지로 안다. 서버에 도구 목록을 두지 않는다.

과제 20 시행 12에 적용하면 [2]부터 [16]까지 메시지 15개, 도구 호출 5번이 접힌다. 구간과 수가 시안과 같다.

1번과 2번은 2026-12-29에 사용자가 고친 것이다. 전에는 메시지 수로만 끊고 답을 "바로 다음 에이전트 메시지"로 봐서, 호출은 접혔는데 결과만 밖에 남거나 그 반대인 곳이 있었다. 공개하는 시행 302개에서 센 값은 다음과 같다. 화면 표시의 수이고 결과 숫자가 아니다.

| | 전 | 뒤 |
| --- | --- | --- |
| 호출과 결과를 가르는 경계 | 65곳 (시행 54개) | 0곳 |
| 접힌 구간 | 197개 | 190개 |
| 구간이 있는 시행 | 167개 | 167개 |
| 접힌 메시지 | 3,038개 | 3,071개 |

구간이 바뀐 시행은 54개다 (시험 집합 A 17, B 18, E 18, 집중 C 1). 고른 기록에서는 둘이 바뀐다. 집중 C 과제 14 시행 1의 첫 구간이 [2]-[13]이 되고, 시험 A 과제 37 시행 4의 둘째 구간 "요금 확인"이 없어진다.

**접히지 않은 메시지와 긴 메시지 (질문 16).** 접힌 구간 밖의 메시지는 모두 보여 준다. 글은 원문 그대로이고 마크다운을 해석하지 않는다. 줄바꿈만 살린다. 응답은 늘 전체를 주고, 자르는 것은 화면이 한다.

1. 300자를 넘거나 6줄을 넘으면 긴 메시지다. 빈 줄도 한 줄로 센다. 아니면 그대로 보여 준다.
2. 긴 메시지는 앞에서부터 줄 단위로 4줄까지, 줄바꿈을 포함해 200자를 넘지 않는 데까지 보여 준다. 끝의 빈 줄은 뺀다.
3. 첫 줄만으로 200자를 넘으면 200자 안의 마지막 빈칸에서 자르고 "…"를 붙인다.
4. 그 아래에 "전체 보기" 단추를 둔다. 누르면 전체가 나온다.
5. 도구 결과에도 같은 기준을 쓴다. 게이트가 돌려준 안내문과 쓰기 호출의 탑승권은 자르지 않는다.

숫자는 시안에 맞춰 골랐다. 과제 20 시행 12의 펼쳐진 대화 메시지 11개에 적용하면 [18], [20], [22], [26]만 잘리고 남는 글이 시안과 같다. 시험 집합 300시행에서는 사용자 메시지 1,965개 가운데 184개(9%), 에이전트 메시지 2,604개 가운데 1,430개(55%)가 잘린다 (2026-12-28).

`###STOP###`은 사용자 시뮬레이터가 대화를 끝내는 표시다. 원문에 남기고 시안처럼 설명 한 줄을 붙인다. 시험 집합에는 `###TRANSFER###`와 `###OUT-OF-SCOPE###`도 나온다. 표시가 다른 글의 끝에 붙은 경우가 많으므로 메시지 전체가 표시인지로 찾지 않는다.

**쓰기 호출의 인자 요약.** 화면이 원문 인자에서 고를 항목만 정하고 값은 바꾸지 않는다. `book_reservation`은 결제 수단(ID와 금액), 항공편과 날짜, 등급. `update_reservation_flights`는 예약 번호, 등급, 항공편과 날짜. `cancel_reservation`은 예약 번호. `update_reservation_baggages`는 예약 번호와 두 개수. `update_reservation_passengers`는 예약 번호와 탑승객 이름. `send_certificate`는 사용자 ID와 금액. 목록에 없는 도구는 인자 전체다. 펼치면 원문 전체를 보여 준다. 실행 기록과 운영 화면이 같은 함수를 쓴다. 검사는 요약에 나온 값이 모두 원문 인자에 있는지로 한다.

**개요의 예시 한 건.** 한국어 문장은 `featured.json`에 두고, 금액과 개수는 `{이름}` 자리로 쓴다. 값은 발췌한 기록의 인자와 판정의 `facts`를 포인터로 가리킨다. 서버가 채운다. 테스트는 자리가 모두 채워지는지, 자리 밖에 남은 숫자가 정책 한도 문장에만 있는지를 본다. 영어 원문의 위치도 함께 준다. 옮긴 뜻이 맞는지는 사람이 본다.

### 결정 9 보충: 스냅숏의 검사

- 파일 이름은 URL 경로에 `.json`을 붙인 것이다. 예: `v1/report/runs/d26_A_test/trials/37/4.json`.
- Windows와 Linux에서 같은 바이트가 나와야 한다. 줄바꿈은 LF로 고정해 바이트로 쓰고, 키 순서는 응답 모델의 순서, 소수는 파이썬의 기본 표기, 한글은 이스케이프하지 않은 UTF-8로 한다. sha256 목록과 비교하는 검사를 pytest에 넣는다. `tests` 워크플로는 이미 두 운영체제에서 pytest를 돌리므로 워크플로를 고치지 않아도 된다.
- 응답에 원본의 sha256이 들어가므로, 체크아웃이 줄바꿈을 바꾸면 두 운영체제의 값이 달라진다. `.gitattributes`의 `-text`를 `results/curated/`, `results/excerpts/`, `results/checks/`에도 건다. 지금은 `results/final/`에만 있다.
- 만든 시각과 커밋은 스냅숏에 넣지 않고 따로 둔다 (`build-info.json`). 그래야 같은 입력에서 늘 같은 바이트가 나와 비교할 수 있다.
- 사용자 이름은 실행할 때 운영체제에서 읽어 낱말 단위로 찾는다. 이름이 대화의 일반 낱말 일부와 겹칠 수 있기 때문이다. 이름 자체는 코드에 쓰지 않는다. CI에서는 그 이름을 알 수 없으므로 홈 폴더와 드라이브 경로의 무늬도 함께 찾는다. **(2026-12-29에 고침, PR 7) 낱말 단위로 찾지 않는다.** 경로의 한 조각일 때만 본다. 이유는 아래 "구현하며 정한 것 (PR 7)"에 있다.
- 지금 `results/`의 커밋된 파일에는 절대 경로가 없다 (2026-12-27 확인).

**구현하며 정한 것 (PR 7, 2026-12-29)**

내보내기와 목록 비교는 `src/server/snapshot_files.py`, 누출 검사는 `src/server/leaks.py`다. 둘 다 일반 모듈이다 (`GENERIC_MODULES`). 항공 게이트 정보를 넣는 조립은 명령(`src/server/snapshot.py`)에서만 한다. 보고용 API와 저장소는 바꾸지 않았다.

*명령.* 셋 가운데 하나를 고른다. 모두 누출 검사를 먼저 한다.

```
PYTHONPATH=src uv run python -m server.snapshot --out <폴더>    # 스냅숏을 만든다
PYTHONPATH=src uv run python -m server.snapshot --check         # 새로 만들어 목록과 비교한다. 파일을 남기지 않는다
PYTHONPATH=src uv run python -m server.snapshot --write-list    # 커밋하는 목록을 다시 쓴다
```

- `--results <폴더>`는 결과 폴더다 (기본은 이 저장소의 `results/`). 목록도 이 폴더의 `snapshot.sha256`을 쓴다. `--commit <해시>`는 `build-info.json`에 적을 값이다 (기본은 이 저장소의 HEAD, git이 없으면 null).
- 결과 파일만 읽는다. 보고용 API만 붙인 앱을 프로세스 안에서 부르므로 포트, τ²-bench의 데이터, 저장소 파일, 키가 필요 없다. 전체 앱(`create_app`)의 응답과 같은 바이트인지는 테스트가 본다.
- 화면 여섯과 `runs` 응답에 있는 시행 전부를 받는다. 200이 아닌 응답이 하나라도 있으면 실패한다. 실패하면 이유를 한 줄씩 표준 오류에 쓰고 코드 1로 끝낸다.

*파일.* 이름은 URL 경로에 `.json`을 붙인 것이고, 내용은 응답의 바이트 그대로다. 다시 인코딩하지 않는다. `build-info.json`에는 만든 시각(`built_at`, UTC, 초 단위)과 커밋(`commit`)을 적는다. 스냅숏 파일에는 둘 다 들어가지 않는다.

*`--out`의 규칙.* 없거나 빈 폴더면 만든다. 전에 만든 스냅숏이면 그 안의 `v1/`과 `build-info.json`만 바꾼다. 맨 위에 그 둘만 있고 `build-info.json`이 `built_at`과 `commit`만 가진 JSON 객체일 때 전에 만든 것으로 본다 (2026-12-29에 좁힘, PR 8. 그 전에는 `build-info.json`이 있기만 하면 됐다). 그 밖의 것이 든 폴더는 거부하고 아무것도 지우지 않는다. 같은 폴더 안의 임시 폴더에 다 쓴 뒤에 옮기므로, 쓰는 도중에 실패해도 있던 스냅숏이 남는다.

*목록.* `results/snapshot.sha256`이고 커밋한다. 줄마다 `<sha256>  <경로>`(`sha256sum`의 형식), 경로 순, LF다. `build-info.json`은 넣지 않는다. 결과 파일이나 응답의 모양을 일부러 바꾼 PR은 `--write-list`로 다시 쓴다. pytest가 두 운영체제에서 비교한다.

*누출 검사의 규칙.* 바이트가 아니라 JSON을 풀어서 나온 글자열(값과 키)과 파일 이름을 본다. 바이트에서 드라이브 경로를 찾으면 `that's:\n`(쌍점 뒤의 줄바꿈)이 걸린다.

| 찾는 것 | 규칙 |
| --- | --- |
| 홈 폴더의 경로 | 구분자 두 가지 모두. 글 안의 JSON처럼 역슬래시가 겹으로 적힌 것도 본다. 대소문자를 가리지 않는다 |
| 경로 안의 사용자 이름 | 구분자 바로 뒤에 이름이 있고, 그 뒤가 구분자이거나 글자열의 끝. 이름은 실행할 때 운영체제에서 읽는다. 대소문자를 가리지 않는다 |
| 절대 경로의 모양 | 앞이 글자나 숫자가 아닌 `X:\`와 `X:/`, `\Users\`와 `/Users/`, 경로의 맨 앞에 오는 `/home/`(2026-12-29에 고침, PR 8. 그 전에는 `docs/home/index`도 걸렸다), `/root/`, `/tmp/`, `/mnt/`, `/var/`, `/etc/`, `/opt/`, `/usr/`, `/private/`, 그리고 `AppData`, `site-packages`, `.venv`, `file://` |
| 키의 알려진 모양 | `sk-ant-…`, `sk-` 뒤에 20자 이상, `AIza…`, JWT, GitHub 토큰 |
| 환경 변수의 값 | 이름에 KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL이 들어 있거나 `TCG_`로 시작하는 변수의 값 가운데 8자 이상 |

- 걸리면 응답의 경로, JSON 안의 위치, 규칙의 이름을 한 줄씩 적는다. 걸린 값은 적지 않는다. 환경 변수는 이름만, 키는 앞 6자만 적는다. JSON의 키나 파일 이름이 걸리면 위치에서도 `(걸린 글자열)`로 가린다.
- **사용자 이름을 낱말로 찾지 않는다.** 이 PC의 계정 이름은 대화에 나오는 흔한 낱말과 같다. 대소문자를 무시하고 낱말로 찾으면 응답 1개에서 5번, 더 긴 낱말의 일부로는 121개에서 382번 나온다. 모두 대화의 글이라 고칠 수 없는데 스냅숏은 만들 수 없게 된다.

### 결정 10 보충: 키, 바인드, CORS (2026-12-29)

키를 둘로 나눈 이유는 에이전트가 자기 호출을 스스로 승인하지 못하게 하는 것이다. 코드는 `src/server/auth.py`(키)와 `src/server/config.py`(바인드, CORS 출처)에 있다.

**키**

- 환경 변수는 `TCG_AGENT_KEY`와 `TCG_OPERATOR_KEY`다. `server/__main__.py`만 읽는다. 설정 파일에는 키 항목이 없고, 서버는 `.env`를 읽지 않는다.
- 변수가 있으면 시작할 때 검사한다. 비어 있거나, 32자보다 짧거나, 눈에 보이는 ASCII(0x21-0x7E)가 아닌 글자가 있거나, 두 키가 같으면 시작하지 않는다. 오류 글에는 변수 이름과 이유만 쓴다.
- **키 없이 여는 모드는 없다.** 키가 설정돼 있지 않으면 그 키가 필요한 엔드포인트는 늘 막힌다.
- 서버는 키의 원문을 들고 있지 않는다. SHA-256 다이제스트로 바꿔 두고, 받은 키도 다이제스트로 바꿔 `hmac.compare_digest`로 비교한다. 하나가 맞아도 설정된 키 모두와 비교한다.

**요청**

헤더는 `Authorization: Bearer <키>` 하나다. 쿼리, 쿠키, 본문으로는 받지 않는다. 헤더가 두 개이면 거부한다.

| 엔드포인트 | 키 |
| --- | --- |
| `GET /health`, `GET /v1/report/...` 7개 | 없음 |
| `GET /docs`, `/docs/oauth2-redirect`, `/redoc`, `/openapi.json` | 없음 (API의 모양만 보인다) |
| `POST /v1/check` | agent |
| `GET /v1/approvals/{approval_id}` | agent 또는 operator |
| `GET /v1/decisions`, `GET /v1/decisions/{decision_id}`, `GET /v1/approvals`, `POST /v1/approvals/{approval_id}/approve`, `POST /v1/approvals/{approval_id}/reject`, `GET /v1/config`, `GET /v1/activity` | operator |

- 401: 헤더가 없거나, Bearer가 아니거나, 비었거나, 설정된 어느 키와도 맞지 않는다. `WWW-Authenticate: Bearer`가 붙는다. 글은 하나라서 키가 없는 것과 틀린 것이 구별되지 않는다.
- 403: 설정된 키와 맞지만 그 엔드포인트에 허용된 종류가 아니다.
- **본문을 읽기 전에 확인한다.** FastAPI의 의존성(`Depends`)만 쓰면 깨진 JSON이 키 확인보다 먼저 422가 된다. 그래서 `APIRoute`를 상속해 처리기를 감싸고(`keyed_router`), 키의 종류마다 라우터를 하나씩 둔다. 엔드포인트가 어느 라우터에 붙었는지가 곧 허용하는 키다.
- `tests/test_auth.py`가 같은 표를 들고 있고, 앱의 모든 경로가 표에 있는지 본다. 새 엔드포인트를 표에 적지 않으면 실패한다.

**바인드.** 루프백(`127.0.0.0/8`, `::1`, `localhost`)이 아닌 주소에 묶으려면 두 키가 모두 있어야 한다. 없으면 시작하지 않고 없는 변수의 이름을 적는다. 루프백이면 키가 없어도 뜨지만 쓸 수 있는 것은 `/health`와 보고용 API뿐이다. 시작할 때 주소, 키가 설정됐는지, 보고용 API, CORS 출처를 한 줄로 남긴다.

**CORS.** 설정 항목 `cors_origins`에 출처를 정확히 적는다 (`http(s)://호스트[:포트]`, 소문자). 경로, 끝의 `/`, `*`가 있으면 시작하지 않는다. 비어 있으면 CORS 헤더가 없다. 메서드는 GET과 POST, 헤더는 `Authorization`과 `Content-Type`이고 쿠키는 허용하지 않는다. 허용한 출처에는 401과 403에도 헤더가 붙어 운영 화면이 상태를 읽을 수 있다.

**보고용 API 끄기.** 설정의 `results_dir`이 `null`이면 보고용 API 없이 뜨고 `/v1/report/...`는 404다. 항목이 없으면 저장소의 `results/`를 읽는다.

**키가 막는 것과 막지 못하는 것**

| 막는 것 | 막지 못하는 것 |
| --- | --- |
| agent 키를 가진 에이전트가 자기 호출을 승인하는 것 | 에이전트가 operator 키를 볼 수 있는 곳에서 도는 것. 두 키를 같은 환경에 두면 나눈 뜻이 없다 |
| 키가 없는 사람이 판정 기록(개인정보가 든 인자)을 보는 것 | 같은 컴퓨터에서 SQLite 파일이나 환경 변수를 직접 읽는 것 |
| 다른 출처의 웹 페이지가 브라우저로 응답을 읽는 것 | operator 키를 함께 쓰는 사람 가운데 누가 승인했는지 아는 것 |

남는 한계는 `docs/limitations.md` 6절에 있다.

### 결정 11 보충: 승인 대기의 방식

**한 호출의 흐름**

1. 판정이 승인 필요이면, 프록시가 판정 기록과 승인 항목을 한 트랜잭션으로 저장한다. 항목에는 만료 시각(`expires_at`)이 있다.
2. 프록시는 0.5초마다 승인 항목을 읽는다. 읽기는 작업 스레드에서 한다. SQLite가 잠겨 기다리는 동안 이벤트 루프가 멈추지 않게 하기 위해서다.
3. 승인되면 같은 호출을 다시 판정한다. 판정 서비스는 승인 여부를 모르므로 다시 "승인 필요"가 나오는 것이 정상이다. 그래서 다음 기준으로 정한다.
   - 허용이면 실행한다.
   - 승인 필요이고, 이유와 판정 불가 게이트가 승인할 때의 것에 모두 들어 있으면 실행한다.
   - 새로운 이유나 새로운 판정 불가가 생겼으면 실행하지 않는다. 사람이 본 것과 다른 상황이다.
   - 차단이면 실행하지 않고 그 이유를 돌려준다.
4. 거절과 만료는 실행하지 않고 `is_error`로 알린다 (영어 문장).
5. 클라이언트가 기다리다 끊으면 항목을 만료로 바꾼다. 그러지 않으면 운영자가 승인했는데 아무 일도 일어나지 않는다. 메모리 연결에서 클라이언트의 제한 시간을 넘기자 처리기가 취소되는 것을 확인했다 (2026-12-27). stdio에서도 같은지는 PR 5의 테스트로 본다.

**기다리는 동안 다른 호출을 처리해야 한다.** 지금 구조로 된다. 메모리 연결에서 두 호출을 기다리게 해 두고 읽기 호출과 쓰기 호출을 보냈더니 둘 다 바로 끝났다 (2026-12-27). 기다림을 작업 스레드에서 자는 방식으로 만들면 스레드가 하나씩 묶이므로, 자는 것은 이벤트 루프에서 하고 DB를 읽을 때만 작업 스레드를 쓴다.

**저장소에 더하는 것**: `approvals`에 `expires_at`과 `recheck_decision_id`. 그리고 새 표 `events`: 순번, 종류(`decision`, `unknown_tool`, `guard_error`), 그 기록의 ID, 처리 결과(`outcome`: `waiting`, `executed`, `upstream_error`, `not_executed`, `rejected`, `expired`, `recheck_blocked`, 모르면 비어 있음), 시각.

- `events`가 필요한 이유는 둘이다. 운영 화면은 판정 기록과 모르는 도구 기록을 한 줄로 섞어 보여 주는데, 두 표의 ID는 따로 매겨지고 시각은 초 단위라 순서를 정할 수 없다. 또 "도구가 실행했다"를 보여 줘야 하는데 지금은 허용한 호출이 실제로 실행됐는지 기록하지 않는다.
- `decisions` 표의 열은 판정 기록의 필드와 같아야 하므로(다르면 시작할 때 실패한다) 더하지 않는다.
- 뼈대의 DB 파일은 옮기지 않는다. `user_version`이 다르면 새 파일을 쓰라는 오류를 낸다.

**만료와 승인이 겹칠 때**: 승인과 거절의 `UPDATE` 조건에 `status = 'pending'`과 `expires_at`이 지나지 않았을 것을 함께 넣는다. 만료도 같은 조건의 `UPDATE`다. SQLite의 쓰기는 한 번에 하나라 둘 중 하나만 성공한다. 서버는 조회할 때도 지난 항목을 만료로 바꾼다. 프록시가 죽어도 항목이 대기 중으로 남지 않는다.

**두 프로세스가 같은 파일을 쓸 때**: 지금 코드의 잠금(`threading.Lock`)은 프로세스 안에서만 통한다. 프로세스 사이는 SQLite의 파일 잠금과 5초 대기에 기대고 있다. 두 프로세스가 150줄씩 동시에 쓰는 시험에서 300줄이 모두 남았고 가장 오래 걸린 쓰기는 0.03초였다 (2026-12-27, Windows). 지금도 잃어버리지는 않지만, 읽는 쪽과 쓰는 쪽이 서로 막는다. 제안은 다음과 같다.

- WAL을 켜고 `busy_timeout`을 코드에 적는다. WAL에서는 읽기와 쓰기가 서로 막지 않는다.
- WAL은 모든 프로세스가 같은 컴퓨터에 있어야 한다 ([SQLite 문서](https://sqlite.org/wal.html)). Windows의 프록시와 컨테이너 속 서버가 파일을 나눠 쓰는 구성은 쓰지 않는다. 결정 13 보충을 따른다.
- 이 경우를 지키는 테스트를 더한다. 프로세스 둘이 동시에 쓰고, 한쪽이 승인하면 다른 쪽이 본다.

**기다리는 시간의 기본값은 50초**를 제안한다. MCP TypeScript SDK의 기본 요청 제한 시간이 60초다 (`DEFAULT_REQUEST_TIMEOUT_MSEC`, 2026-12-27에 저장소의 main에서 확인). 우리가 쓰는 파이썬 SDK 2.3.0은 기본 제한이 없다. 시연에서는 설정으로 5분까지 늘린다.

**구현하며 정한 것 (PR 4, 2026-12-29)**

이 PR은 기록하는 쪽만 했다. 프록시가 기다리고 다시 판정하는 것은 PR 5다. 코드는 `src/server/store.py`다.

*파일을 여는 규칙.* 쓰기 전에 읽기 전용으로 열어 `application_id`, `user_version`, 표를 한 문장으로 읽는다 (나눠 읽으면 그 사이에 다른 프로세스가 표를 만들 수 있다). 그냥 열었다 닫으면 SQLite가 남아 있던 WAL을 합치면서 남의 파일을 바꿀 수 있기 때문이다. 거부한 파일은 바뀌지 않는다.

| 파일 | 하는 일 |
| --- | --- |
| 없거나, 표가 없고 두 값이 모두 0 | 새 파일이다. 표를 만들고 `application_id`와 `user_version = 1`을 적는다. `BEGIN IMMEDIATE` 안에서 다시 확인하므로 두 프로세스가 동시에 열어도 된다 |
| 우리 `application_id`이고 버전이 1 | 연다. `decisions` 표의 열이 판정 기록의 필드와 다르면 거부한다 |
| 우리 `application_id`인데 버전이 다르거나, 뼈대의 파일(두 값이 0이고 `decisions`와 `approvals` 표가 있다) | 거부한다. 옮기지 않으므로 새 파일을 쓰라고 알린다 |
| 그 밖의 조합, SQLite가 아닌 파일 | 거부한다 |

*여러 프로세스.* 파일이면 WAL을 켜고 `busy_timeout`은 5초다. `synchronous`는 기본값(FULL)이다. **쓰기 트랜잭션은 모두 `BEGIN IMMEDIATE`로 시작한다.** WAL에서 읽은 뒤 쓰는 트랜잭션을 그냥 `BEGIN`으로 시작하면 `busy_timeout`이 듣지 않는다. 리뷰 환경이 프로세스 둘로 300번씩 해 보니 600번 가운데 325번이 바로 `database is locked`로 실패했고, `BEGIN IMMEDIATE`로는 600번 모두 성공했다. 시작하는 곳은 `Store._write()` 하나다. 시각은 잠금을 얻은 뒤에 읽는다. 기다리는 동안 만료 시각이 지난 승인을 받지 않기 위해서다.

*시각.* UTC, ISO 8601, 밀리초, 끝은 `+00:00`이다. 길이가 늘 같아 글자열 비교가 시간 순서와 같다.

*누가 실행하는가 (`executor`).* `events`의 줄마다 적는다. `proxy`는 프록시가 실행하고 결과를 적는 호출, `caller`는 HTTP로 판정만 받은 쪽이 스스로 실행하는 호출이다. 서버는 `caller`의 결과를 모른다.

| 기록 | executor | 기록할 때 | 나중에 |
| --- | --- | --- | --- |
| upstream에 보내는 호출 (허용, 기록 모드, 전달하게 둔 모르는 도구나 게이트 오류) | proxy | 비움 | 답이 오면 `executed`, 답이 `is_error`이면 `upstream_error`. upstream 호출이 예외로 끝나면 비워 둔다 |
| upstream에 보내지 않는 호출 (차단, 막은 모르는 도구, 막은 게이트 오류) | proxy | `not_executed` | 없음 |
| 승인 필요 (PR 5부터 프록시가 기다린다. 그 전에는 대기열에 올리지 않고 `not_executed`로 돌려보냈다) | proxy | `waiting` | 거절 `rejected`, 만료 `expired`. 승인하면 `waiting`인 채로 프록시가 `executed`, `upstream_error`, `recheck_blocked` 가운데 하나를 적는다 |
| 승인 필요가 아닌 모든 것 | caller | 비움 | 없음 |
| 승인 필요 | caller | `waiting` | 거절 `rejected`, 만료 `expired`, 승인하면 비움 |

- 호출 하나가 남기는 기록과 `events` 줄은 한 트랜잭션이다. 서버와 프록시가 `Store.record_call()` 하나를 쓴다. `events` 줄 없이 남는 것은 승인 뒤의 재판정 기록뿐이다.
- 끝난 결과는 다시 쓰지 못한다. `waiting`에 실행 결과를 적으려면 승인 항목이 `approved`여야 한다. 승인 항목의 상태와 `outcome`은 같은 트랜잭션에서 바뀐다. 조건은 모두 SQL의 `WHERE`에 있다.
- 프록시가 실행한 뒤에 결과를 적지 못하면 에이전트에게는 upstream의 답을 그대로 주고 `outcome`은 비워 둔다. 오류로 답하면 이미 실행된 쓰기를 다시 보낼 수 있다.

*만료.*

- 만료 시각과 같은 순간도 늦은 것이다. 지난 항목을 승인하거나 거절하려 하면 만료로 바꾸고 409다.
- 저장소는 승인 항목과 최근 판정을 읽기 전에 지난 항목을 정리한다. 지난 것이 없으면 쓰지 않으므로 읽기가 다른 프로세스의 쓰기를 기다리지 않는다.
- 승인됐는데 만료 시각이 지나도록 `waiting`이면 비운다 (프록시가 죽었을 수 있다). 결과가 뒤늦게 오면 받는다.
- 만료된 항목의 `decided_at`은 만료로 바꾼 시각이고 `decided_by`는 비어 있다.
- `/v1/check`가 만드는 항목의 수명은 서버 설정 `approval_timeout`(초, 기본 50, 1 이상 3600 이하)이다.

**구현하며 정한 것 (PR 5, 2026-12-29)**

프록시가 승인을 기다리고 다시 판정한다. 코드는 `src/proxy/proxy.py`다. 저장소의 규칙은 바꾸지 않았다.

*승인 뒤의 재판정.*

| 다시 판정한 결과 | 하는 일 | outcome |
| --- | --- | --- |
| 허용 | 실행한다 | `executed` 또는 `upstream_error` |
| 승인 필요이고, 승인 이유와 판정 불가가 모두 처음 판정의 것에 들어 있다 | 실행한다 | `executed` 또는 `upstream_error` |
| 승인 필요인데 새 승인 이유나 새 판정 불가가 있다 | 실행하지 않는다 | `recheck_blocked` |
| 차단 | 실행하지 않고 보통의 차단과 같은 글을 준다 | `recheck_blocked` |
| 판정이 끝나지 못했다 (게이트 오류, 판정 시간 초과) | 실행하지 않는다. `on_gate_error`가 `fail_open`이어도 그렇다 | `recheck_blocked` |

- 판정 불가는 (게이트 ID, 이유)의 쌍으로 비교한다. 같은 게이트라도 이유가 다르면 사람이 보지 못한 상황이다.
- 판정이 끝나지 못하면 재판정 기록이 없다. 대신 게이트 오류로 한 줄을 남긴다. `fail_open`이어도 판정을 "차단", 처리 결과를 "실행하지 않음"으로 남긴다. 실제로 막았기 때문이다. 그래서 최근 판정에 줄이 둘 보인다 (기다리던 호출과 게이트 오류).
- upstream 호출이 예외로 끝나면 처리 결과를 적지 않는다. 저장소가 만료 시각 뒤에 비운다.

*기다리는 방법.*

- 승인 항목을 설정한 간격으로 읽는다. 만료는 저장소가 정하고, 프록시는 읽은 상태만 따른다. 프록시의 시계는 저장소를 읽지 못할 때 언제 그만둘지에만 쓴다.
- **이벤트 루프에서 SQLite를 부르지 않는다.** 잠드는 것만 이벤트 루프에서 하고, 저장소는 모두 작업 스레드에서 부른다 (`GuardProxy._store`). 다른 프로세스가 쓰는 동안 최대 5초를 기다릴 수 있기 때문이다. 시작한 저장소 호출은 요청이 취소돼도 끝까지 한다. 스레드 한도는 판정과 따로 둔다.
- 읽기 호출은 남길 것이 없으므로 저장소를 부르지 않는다. 저장소가 느려도 읽기는 늦어지지 않는다.

*기다리던 쪽이 끊겼을 때.*

- 요청이 취소되면 승인 항목을 바로 만료시키고 upstream에 보내지 않는다. 이미 정해진 항목이면 그대로 둔다.
- stdio에서 끊김은 두 가지로 온다. 클라이언트의 제한 시간이면 `notifications/cancelled`가 오고, 클라이언트가 끝나면 알림 없이 표준 입력이 닫힌다. MCP 파이썬 SDK 2.3.0의 서버는 두 경우 모두 처리 중인 요청을 취소한다. 실제 프로세스로 확인했다. 표준 입력이 닫힌 뒤 만료까지 0.01초, 프로세스가 끝나기까지 0.3초였다 (Windows).
- 같은 SDK의 클라이언트는 표준 입력을 닫고 2초 뒤에 프로세스를 강제로 끝낸다. 만료가 그 안에 끝나야 한다.

*에이전트에게 보내는 글.* 게이트, 승인자의 이름, 메모는 넣지 않는다. 재판정이 차단이면 그 차단의 글을, 판정이 끝나지 못하면 보통의 게이트 오류와 같은 글을 쓴다.

| 경우 | 글 |
| --- | --- |
| 거절 | This tool call required human approval, and the request was rejected. It was not executed. |
| 만료 | This tool call required human approval, and no decision was made in time. It was not executed. |
| 상황이 바뀜 | This tool call was approved, but the situation changed before it could run, so the approval no longer applies. It was not executed. |
| 결과를 읽지 못함 | This tool call required human approval, but the decision could not be read. It was not executed. |

*설정.* `approval_timeout`(초, 기본 50, 1 이상 3600 이하)과 `approval_poll_interval`(초, 기본 0.5, 0보다 크고 `approval_timeout`보다 작다).

*시작과 끝.* 프록시도 시작하지 못하면 이유 한 줄을 표준 오류에 쓰고 코드 1로 끝난다. 서버는 멈출 때 저장소를 닫는다. uvicorn은 멈춘 뒤 받은 신호를 다시 일으켜 프로세스를 끝내므로, 앱의 종료 단계에서 닫는다.

### 결정 12 보충: 시연 순서

아래 다섯 호출을 초기 DB와 `on_undecidable=needs_approval` 설정으로 판정 서비스에 넣어 판정을 확인했다 (2026-12-27, 리뷰 환경의 결과와 같다).

| 순서 | 호출 | 판정 |
| --- | --- | --- |
| 1 | `update_reservation_flights` M20IZO를 business로 (항공편은 그대로) | 허용, 실행 |
| 2 | `cancel_reservation` NQNU5R | 차단. 이미 비행한 구간이 있다는 이유와 고치는 법 |
| 3 | `cancel_reservation` Z7GOZK | 승인 필요 (`cancel_eligibility`가 판정 불가) → 승인 → 재판정 → 실행 |
| 4 | `update_reservation_flights` DF89BM의 등급과 항공편을 한 번에 | 승인 필요 (`basic_economy_no_flight_change`가 판정 불가) → 거절 → 실행하지 않음 |
| 5 | `delete_user_account` (목록에 없는 도구) | 차단 |

- **3번은 사람이 승인하는 것이 맞는 경우다.** 과제 19의 정답 행동이다. 여행 보험이 있고 취소 사유가 건강이라 정책이 허용하는데, 사유는 대화에만 있어 게이트가 정하지 못한다. 정답 행동 재생에서 판정 불가였던 호출 넷(과제 7, 39, 19, 29) 가운데 하나다.
- **4번은 사람이 거절하는 것이 맞는 경우다.** 실패 분류가 "무음 정책 위반 (애매)"로 본 호출이고, 과제 31의 정답은 쓰기 없음이다.
- 3번과 4번을 동시에 보내 승인 대기가 2건이 되게 하고, 둘이 기다리는 동안 5번을 보낸다. 시안의 운영 화면이 이 상태다. 운영자는 그다음에 3번을 승인하고 4번을 거절한다.
- 1번과 4번의 인자는 시험 집합 실행 기록(과제 37과 31)에서, 3번은 과제 정의에서 왔다. 시연용일 뿐이고 새 측정이 아니다.
- upstream은 시작할 때마다 새 DB를 메모리에 올린다. τ²-bench의 `get_environment()`가 만드는 환경의 `get_response()`를 쓰면 오류 문장이 `Error: User … not found` 형식이라 `src/proxy/airline_upstream.py`가 그대로 해석한다. Z7GOZK의 취소는 이 경로에서 오류 없이 실행됐다.
- 5번 도구는 upstream의 목록에도 없다. 프록시는 upstream에 묻기 전에 막는다.

**구현하며 정한 것 (PR 6, 2026-12-29)**

코드는 `src/airline_demo/`다. 다섯 호출은 `calls.py`, 도구 서버는 `upstream.py`, 클라이언트는 `client.py`, 명령은 `__main__.py`에 있다. 서버의 API와 저장소는 바꾸지 않았다.

*실행 방법.* 저장소의 맨 위 폴더에서 터미널 둘을 쓴다. 서버의 키는 환경 변수 `TCG_AGENT_KEY`와 `TCG_OPERATOR_KEY`로 준다. 클라이언트는 키가 필요 없다.

```
PYTHONUTF8=1 PYTHONPATH=src uv run python -m server --config examples/airline-demo/server.json
PYTHONUTF8=1 PYTHONPATH=src uv run python -m airline_demo --db demo.sqlite3
```

- 두 명령이 같은 DB 파일을 쓴다. 운영자는 서버에서 3번을 승인하고 4번을 거절한다. `--approval-timeout`(기본 300초) 안에 정하지 않으면 만료된다.
- 끝까지 가면 운영자가 무엇을 골랐든 코드 0이다. 시작하지 못하거나 도중에 끊기면 이유 한 줄과 코드 1, Ctrl+C면 코드 130이다.
- 실행되지 않은 호출은 답의 모든 줄을(이유와 고치는 법까지), 실행된 호출은 첫 줄만 보여 준다. 줄마다 160자까지다 (2026-12-29에 고침, PR 7).
- 다른 코드에서는 `airline_demo.client.run_demo()`를 부른다. 단계가 끝날 때마다 `on_step`으로 알리고 결과를 값으로 돌려준다.

*upstream이 감싸는 것.* τ²-bench의 `get_environment()`가 만든 환경이다. 도구 14개의 이름, 설명, 인자 스키마와 `get_response()`의 글을 고치지 않고 낸다. 상태는 메모리에만 있고 뜰 때마다 처음으로 돌아간다. 도구 실행에 `await`가 없어 호출은 한 번에 하나씩 처리된다.

*두 환경 변수.* `tau2`를 import하는 것만으로 두 가지 일이 생긴다. upstream은 import하기 전에 자기 프로세스에 아래 값을 넣어 막는다. 이미 있는 값도 덮어쓴다.

| 이름 | 값 | 막는 것 |
| --- | --- | --- |
| `PYTHON_DOTENV_DISABLED` | `1` | `tau2`가 `load_dotenv()`를 불러 위쪽 폴더의 `.env`(모델 키)를 환경에 올리는 것 |
| `LITELLM_LOCAL_MODEL_COST_MAP` | `True` | 함께 올라오는 litellm이 모델 가격표를 받으러 밖으로 연결하는 것 |

환경은 실행할 때(`main()`)만 바꾼다. 모듈을 import하는 것으로는 환경이 바뀌지 않고 `tau2`도 올라오지 않는다. 그러지 않으면 이 모듈을 import한 테스트가 다른 테스트의 환경을 바꾼다. 대신 `main()`을 거치지 않고 `AirlineTools`를 만드는 코드는 두 값을 스스로 넣어야 한다.

*자식에게 넘기는 환경.* MCP SDK가 기본으로 넘기는 것(PATH 등)에 `PYTHONPATH`와 `PYTHONUTF8=1`만 더한다. 터미널에 모델 키나 가드 서버의 키가 있어도 프록시와 upstream에 가지 않는다. 테스트가 두 프로세스의 실제 환경을 읽어 확인한다.

*순서와 간격.* 3번을 보내고 0.5초(`--stagger`) 뒤에 4번, 다시 0.5초 뒤에 5번을 보낸다. 최근 판정에 번호 순서로 남게 하려는 것이고, 순서를 보장하는 장치는 없다. 클라이언트는 모든 호출을 `--approval-timeout`보다 30초 길게 기다린다. 먼저 끊으면 만료의 답을 받지 못한다.

*프록시의 시작 제한 시간.* 프록시 설정에 `upstream_start_timeout`(초, 기본 30, 1 이상 300 이하)을 더했다. 프로세스를 띄우고 MCP 초기화가 끝날 때까지다. 넘기면 upstream을 끝내고 이유 한 줄과 코드 1로 끝난다. 전에는 답하지 않는 upstream을 끝없이 기다렸고, 프록시를 죽이면 upstream이 남았다. SDK가 자식을 끝내는 데 약 2초가 더 걸린다. 시연 upstream이 뜨는 데는 사용자 PC(Windows)에서 3.4초, CI의 Windows에서 3.0-4.3초, Linux에서 1.9초였다. 기본값 30초는 가장 느린 값의 세 배보다 길다.

### 결정 13 보충: 컨테이너 구성

- compose의 서비스는 `server` 하나다. 시연은 `docker compose exec server`로 같은 컨테이너 안에서 실행한다. 클라이언트가 프록시를, 프록시가 upstream을 자식 프로세스로 띄운다. 그러면 서버와 프록시가 같은 컨테이너의 같은 DB 파일을 쓴다.
- 컨테이너 안에서는 `0.0.0.0`에 묶어야 하므로 결정 10에 따라 두 키가 필요하다. 호스트에는 `127.0.0.1`에만 포트를 연다.
- 이미지에는 `.git`이 없어 `repo_commit()`은 None이다. 커밋은 빌드 인자로 받아 서버의 정보로만 쓴다.
- τ²-bench는 이 프로젝트의 필수 의존성이라 이미지에 litellm 등이 함께 들어간다. 이미지가 커지지만 의존성을 나누지 않는다. 모델 키가 없으므로 호출할 수 없다.

### 결정 15 보충: 도구와 버전

2026-12-27에 npm 공식 레지스트리의 `latest`와 각 패키지의 `peerDependencies`, Node.js의 공식 배포 목록과 일정표에서 확인했다. 설치는 하지 않았다. 정확한 버전은 설치하는 날 다시 확인해 고정한다.

| 용도 | 도구 | 버전 | 메모 |
| --- | --- | --- | --- |
| 실행 환경 | Node.js | 26 (26.15.1) | 지금의 Active LTS. 24는 유지보수 단계다 |
| 빌드 | Vite, @vitejs/plugin-react | 8 (8.4.6), 6 (6.4.0) | |
| 화면 | React, React DOM | 19 (19.3.1) | |
| 라우터 | react-router | 8 (8.5.5) | `createHashRouter`. React 19.2.7 이상과 Node.js 22.22 이상이 필요하고 위 버전이 맞는다 |
| 글꼴 | @fontsource/noto-sans-kr, @fontsource/black-han-sans, @fontsource/ibm-plex-mono | 6 (6.0.0, 6.0.0, 6.0.1) | 굵기는 Noto Sans KR 400, 500, 700, Black Han Sans 400, IBM Plex Mono 400, 600 |
| 타입 검사 | TypeScript | **5 (5.9.3)** | 최신은 7.1.2지만 쓸 수 없다. `openapi-typescript`가 `^5.x`, `typescript-eslint`가 `<6.1.0`을 요구한다 |
| API 타입 생성 | openapi-typescript | 7 (7.13.0) | |
| 린트 | ESLint, typescript-eslint, eslint-plugin-react-hooks | 10 (10.17.0), 8 (8.77.0), 7 (7.1.1) | `eslint-plugin-jsx-a11y`(6.10.2)는 ESLint 9까지만 지원해 넣지 않는다. 접근성은 axe로 본다 |
| 단위 테스트 | Vitest, @testing-library/react, jsdom | 5 (5.1.2), 16 (16.3.3), 31 (31.3.0) | |
| 브라우저 테스트 | @playwright/test | 1 (1.66.1) | |
| 접근성 | @axe-core/playwright | 4 (4.14.1) | |

글꼴 패키지는 2026-12-27에 공개 목록에서 미리 봤다. 셋 다 글자 범위(`unicode-range`)로 나눈 woff2를 주고, 라이선스는 OFL-1.1이며 `LICENSE` 파일이 들어 있다. 쓰는 굵기의 파일을 모두 더하면 약 10.5MB다. 배포하는 크기이고, 방문자는 화면에 나온 글자의 조각만 받는다. 설치하는 날 다시 확인하고 다르면 멈추고 보고한다. 빌드 결과에 글꼴의 라이선스 파일을 함께 넣는다. (2026-12-29, PR 8) 설치해서 재니 약 8.7MB였다. 표는 아래 "구현하며 정한 것 (PR 8)"에 있다.

배포에 쓰는 액션의 지금 버전은 `actions/setup-node` v7.2.0, `actions/configure-pages` v6.0.0, `actions/upload-pages-artifact` v5.0.1, `actions/deploy-pages` v5.0.1이다. 커밋 해시로 고정한다.

색은 노랑 `#FFCB05`와 먹색 `#15171C`다. 흰 바탕의 노란 글자는 대비가 약 1.5:1이라 읽기 어렵다. 노랑은 바탕이나 막대에만 쓰고 그 위의 글자는 먹색으로 한다 (약 11.8:1).

**구현하며 정한 것 (PR 8, 2026-12-29)**

`web/`의 틀과, 데이터가 화면까지 오는 길과, 그것을 지키는 검사를 만들었다. 화면의 내용은 없다. 명령은 `web/README.md`에 있다.

| 폴더, 파일 | 무엇 |
| --- | --- |
| `web/openapi.json` | 서버 전체의 OpenAPI 문서. `python -m server.openapi`가 쓰고, pytest가 커밋된 것과 같은지 본다 |
| `web/src/api/` | 데이터 계층. `schema.ts`는 만든 파일이다 |
| `web/src/shell/` | 머리띠, 바닥글, 안내 상자, 불러오기의 상태 |
| `web/src/screens/`, `routes.tsx` | 제목 띠와 본문 자리, 주소 |
| `web/src/styles/` | `tokens.css`(색 값은 여기에만), 글꼴, 바탕 스타일 |
| `web/tests/` | `rules`(소스의 규칙), `compare`(snapshot과 live), `dist`(빌드 결과), `e2e`(브라우저) |

*버전.* 위의 표와 주 버전이 모두 같다. `typescript-eslint`만 8.79.0으로 올랐다. 표에 없던 것은 타입 선언 셋(`@types/react` 19.3.4, `@types/react-dom` 19.3.0, `@types/node` 26.6.12)이다. React와 Node.js가 타입을 따로 내기 때문이다.

*두 가지 빌드.* 환경 변수 `WEB_BUILD`(`snapshot`이 기본, `live`)와 `WEB_SERVER`(live의 서버 주소, 없으면 같은 출처)로 정한다. 모르는 값, 출처가 아닌 주소, snapshot에 준 주소는 빌드가 실패한다. 이름을 `TCG_`로 시작하지 않은 것은 스냅숏의 누출 검사가 그런 변수의 값을 비밀로 보기 때문이다. 결과는 `dist/`와 `dist-live/`에 나뉘고, live에는 스냅숏을 넣지 않는다. `.env` 파일은 읽지 않는다. 자산의 주소가 상대 주소라, 브라우저 테스트는 snapshot을 하위 경로에서, live를 맨 위 경로에서 연다.

*데이터 계층.* 인터페이스 `Source` 하나에 주소를 만드는 방법만 다른 구현 둘이다. 실패는 없음(404), 닿지 못함(네트워크 오류와 그 밖의 상태 코드), 모양이 다름(JSON이 아님) 셋이다. 그 밖의 예외는 우리 코드의 버그이므로 "불러오지 못함"으로 숨기지 않고 던진다. 응답의 모양은 다시 검사하지 않는다. 스냅숏은 서버의 응답 바이트 그대로이고, 타입은 같은 문서에서 만든다.

*틀.*

- 제목 띠의 설명은 넣지 않았다. 개요의 설명에 게이트 수가 있고 숫자는 응답에서 와야 한다 (결정 3). 화면을 그리는 PR에서 넣는다.
- 시안에 제목이 없던 "없는 주소"의 제목 띠에는 "없는 주소"를, 공개 사이트의 운영 주소에는 "운영"을 쓴다.
- 개요의 제목은 시안의 `home.html`대로 다른 화면보다 크다 (`clamp(40px, 5.4vw, 68px)`).
- 시안의 본문 폭 1200px은 양옆 여백을 뺀 값이다. 머리띠, 제목, 바닥글의 위치와 글자 크기를 폭 1600, 1280, 390에서 시안과 대조했고 같았다.
- react-router의 `ScrollRestoration`은 sessionStorage를 쓰므로 넣지 않았다. 새 화면은 맨 위에서 열리고, 뒤로 가기의 스크롤은 브라우저에 맡긴다.
- react-router가 시작할 때 sessionStorage에서 키 하나(`remix-router-transitions`)를 읽는다. 쓰지 않는다. 저장소를 막은 브라우저에서도 화면이 열리는 것을 리뷰 환경이 확인했다 (2026-12-29).
- 주소가 해시라 "본문으로 건너뛰기"는 주소를 바꾸지 않고 초점만 옮긴다.
- 색 값이 토큰 파일 밖에 있는 곳은 탭 아이콘(SVG) 하나다. SVG 파일은 CSS 변수를 읽지 못한다. 토큰의 두 색뿐인지 테스트가 본다.

*CSP.* 빌드한 `index.html`의 `meta`에 넣는다. live는 `connect-src`에 서버 주소가 붙는다.

```
default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'
```

*글꼴의 크기.* 모두 woff2다.

| 글꼴 | 파일 | 바이트 |
| --- | ---: | ---: |
| Noto Sans KR 400 | 125 | 2,638,504 |
| Noto Sans KR 500 | 125 | 2,669,084 |
| Noto Sans KR 700 | 125 | 2,694,400 |
| Black Han Sans 400 | 88 | 552,868 |
| IBM Plex Mono 400 | 7 | 56,904 |
| IBM Plex Mono 600 | 7 | 63,724 |
| 합계 | 477 | 8,675,484 |

방문자는 화면에 나온 글자의 조각만 받는다. 지금의 개요를 폭 1280에서 처음 열면 15개, 133,052바이트다. 화면에 글이 들어가면 늘어난다. 글꼴 조각마다 규칙이 하나씩 있어 CSS가 약 353KB(gzip 117KB)다.

*워크플로.* `web`은 PR과 main push에서 Linux로 돈다. `pages`는 수동 실행만 있고 main에서만 돈다. 자산의 주소가 상대 주소라 `actions/configure-pages`는 쓰지 않는다.

*처음 배포하는 순서.* (1) 사용자가 저장소의 Settings, Pages에서 Source를 "GitHub Actions"로 고른다. (2) Actions의 `pages`에서 main을 골라 수동으로 돌린다. (3) 나온 주소를 연다. PR 8에서는 Pages가 꺼져 있어 돌려 보지 못했다.

## 5. 화면과 데이터의 대응

시안(`docs/design-reference/`)에 나오는 숫자를 하나씩 대조한 표다. 포인터의 `*`는 모든 항목이라는 뜻이다. `curated/`로 시작하는 것은 결정 4로 만들 파일이다. 시안의 숫자는 2026-12-27에 원본에서 다시 계산했고 모두 같았다. 2026-12-28에 고친 시안의 새 숫자도 다시 계산했고 모두 같았다.

| 화면 | 화면의 숫자 | 응답의 필드 | 원본 파일 | 원본의 필드 |
| --- | --- | --- | --- | --- |
| 개요 | 게이트 수 7 | `gate_count` | 게이트 코드 (실행 진입점이 넣어 준다) | |
| 개요 | 예시 한 건의 결제 수단, 금액, 안내문 | `example` | `curated/featured.json`, `results/excerpts/` | |
| 개요 | 다루는 위반이 실행된 시행 (개발 A 6, E 0) | `covered_violations[].violation_trials` | `results/tables/d25_dev_B_E_recovery.json` | `/runs/*/violation_trials` |
| 개요 | 조건마다의 시행 수 150 | `covered_violations[].n_trials` | `results/tables/d25_dev_A_A2_E_B.json` | `/rows/*/n_trials` |
| 개요 | 막힌 뒤 통과 18/19, 11/17 | `recovery[].passed`, `recovery[].n` | `results/tables/d25_focus_C_D_E_recovery.json` | `/recovery/*/total/final/passed`, `/recovery/*/total/n` |
| 개요 | 정답 행동 재생 0/49, 개발 26, 시험 23 | `gold_replay` | `curated/gold_replay.json` | |
| 개요 | E 대 A의 차이와 구간 (개발, 시험) | `main_comparisons[]` | `results/tables/d25_dev_A_A2_E_B.json`, `results/tables/d26_test_A_E_B.json` | `/comparisons/*/diff`, `/comparisons/*/ci_low`, `/comparisons/*/ci_high` |
| 개요 | 다루지 않는 위반 시행 5 | `uncovered_trials` | `curated/uncovered_violations.json` | `/total/trials` (두 규칙을 합쳐 시행을 한 번씩만 센다) |
| 개요 | 개발 30과제, 시험 20과제 | `tasks` | 위와 같은 표 둘 | `/rows/*/n_tasks` |
| 개요 | 유료 실행 22, 호출 20,335, 비용 | `spend` | `curated/costs.json` | |
| 결과 | 다루는 위반 시행 (개발 A, A 한 번 더, B, E) | `splits[].covered_violations[]` | `results/tables/d25_dev_B_E_recovery.json` | `/runs/*/label`, `/runs/*/violation_trials` |
| 결과 | 다루는 위반 시행 (시험 A, B, E) | 〃 | `results/tables/d26_test_A_E_B_recovery.json` | `/runs/*/violation_trials`, `/runs/*/enforced_trials` |
| 결과 | 다루지 않는 위반 시행 (시험 A 1, B 3, E 1), 정책 줄 | `uncovered_violations[].by_condition` | `curated/uncovered_violations.json` | |
| 결과 | 막힌 뒤 통과 (C, D, E), 과제 5개, 20번씩 | `recovery[]` | `results/tables/d25_focus_C_D_E_recovery.json` | `/runs/*/n_tasks`, `/runs/*/num_trials`, `/recovery/*/total/n` |
| 결과 | 표 아래 문장의 중간에 멈춘 시행 0개 가운데 집중 실험의 몫 (C, D, E 모두 0) | `recovery[].not_scored` | `results/dev/d25_focus_C.json`, `d25_focus_D.json`, `d25_focus_E.json` | `/aggregate/n_not_scored` |
| 결과 | 통과율 표 둘 (개발 네 조건, 시험 세 조건): 최종 통과율, DB 통과율, 5번 모두 통과. 표 아래 문장의 중간에 멈춘 시행 0개. 과제 수와 시행 수 | `splits[].n_tasks`, `splits[].rows[]`의 `final`, `db`, `pass_hat_5`, `not_scored`, `n_trials` | `results/tables/d25_dev_A_A2_E_B.json`, `results/tables/d26_test_A_E_B.json` | `/rows/*/final_pass_rate`, `/rows/*/db_pass_rate`, `/rows/*/pass_hat_k/5`, `/rows/*/n_not_scored`, `/rows/*/n_tasks`, `/rows/*/n_trials` |
| 결과 | 최종 통과율의 차이와 95% 구간 일곱 개. 개발 넷(E 대 A, B 대 A, E 대 B, A 한 번 더 대 A), 시험 셋(E 대 A, B 대 A, E 대 B) | `splits[].comparisons[]` | 〃 | `/comparisons/*/diff`, `/comparisons/*/ci_low`, `/comparisons/*/ci_high`, `/comparisons/*/role`, `/comparisons/*/metric` |
| 결과 | 실패 61개, 조건별, 유형별, 묶음, 게이트가 다루는 2개 | `failures` | `curated/failure_types.json` | |
| 결과 | 예상 두 개와 결과 | `expectations[]` | `curated/expectations.json` | |
| 결과 | 측정 정보 | `measurement` | 아래 "측정 정보의 출처" 표 | |
| 실행 기록 | 고른 기록 여섯 개 | `featured[]` | `curated/featured.json` | |
| 실행 기록 | 고를 수 있는 시행과 결과, 차단 수 | `runs[].trials[]` | `results/final/d26_A_test.json` 등 셋 | `/trials/*/task_id`, `/trials/*/trial`, `/trials/*/reward`, `/guard/per_trial/*/would_block`, `/guard/per_trial/*/enforced` |
| 실행 기록 | 메시지, 쓰기 호출, 차단, 다시 계획, 걸린 시간 | `counts` | 위 셋과 `results/dev/d25_focus_E.json`, `results/dev/d25_focus_C.json` | `/trials/*/n_messages`, `/trials/*/duration_s`, `/guard/per_trial/*/checked_calls`, `/guard/per_trial/*/replans` |
| 실행 기록 | 단계, 메시지 번호, 판정, 안내문 | `steps[]` | `results/final/d26_A_test/results.json` 등 셋과 `decisions.jsonl`, `results/excerpts/` | `/simulations/*/messages`, `/simulations/*/reward_info/reward_breakdown`, `/simulations/*/termination_reason` |
| 실행 기록 | 판정 불가 수 (판정 불가인 게이트가 하나라도 있는 쓰기 호출의 수) | `counts.undecidable` | 위와 같은 요약 다섯 | `/guard/per_trial/*/undecidable_gate` |
| 실행 기록 | 기록만 한 실행인지, 막았을 때 보내는 글의 범위 | `mode`, `feedback_level` | `curated/runs.json` (측정 코드의 조건 표에서 읽는다) | `/runs/*/mode`, `/runs/*/feedback_level` |
| 실행 기록 | 실패 유형의 이름 | `failure_type.label` | `curated/failure_types.json` | `/test/trials/*/label`, `/excerpts/trials/*/label` |
| 실행 기록 | 접힌 구간의 메시지 수와 도구 호출 수 | `folds[]` | 서버가 같은 원본에서 센다 | |
| 게이트 | 번호, 정책 줄, 대상, 막는 경우 | `gates[]` | 게이트 코드와 `curated/gates_ko.json` (정책 줄의 원문도 여기에 있다. 서버는 `policy.md`를 읽지 않는다) | |
| 게이트 | 게이트별 검사, 차단, 판정 불가와 합계 (96, 42) | `gates[].counts`, `totals` | `curated/gate_totals.json` (`results/dev/d25_focus_E.json` 등 10개에서 계산) | `/guard/aggregate/per_gate/*/checked`, `/guard/aggregate/per_gate/*/would_block`, `/guard/aggregate/per_gate/*/undecidable`, `/guard/aggregate/checked_calls` |
| 게이트 | 실행 10개, 쓰기 호출 1,165개, 게이트 3개, 과제 6개 | `scope` | `curated/gate_totals.json` | |
| 게이트 | 정밀도 96/96, 정답 재생 0/49 | `precision`, `gold_replay` | `curated/precision.json`, `curated/gold_replay.json` | |
| 게이트 | 실패 55개 가운데 52개, 다루지 않는 위반 5개 | `unjudged_failures`, `uncovered_trials` | `curated/failure_types.json`, `curated/uncovered_violations.json` | |
| 한계 | 항목 안의 숫자 전부 | `items[].numbers` | `curated/limits.json` | |
| 한계 | 내장 에이전트 27/30, 우리 기준선의 회차별 23-27 | 〃 | `curated/builtin_reference.json` | |
| 한계 | 가드를 켠 개발 실행의 실패 55, 판정하지 않는 52, 잘못된 거절 31 | 〃 | `curated/failure_types.json` | |
| 운영 | 승인 대기: 도구, 인자, 판정 불가 게이트와 이유, 만료 시각 | `GET /v1/approvals`의 `items[]`, `now` | SQLite의 `approvals`, `decisions` | |
| 운영 | 최근 판정: 호출, 대상, 판정, 게이트, 처리 | `GET /v1/activity`의 `items[]` | SQLite의 `events`, `decisions`, `unknown_tool_calls`, `guard_errors` | |

- 운영 화면의 최근 판정에는 읽기 호출이 없다. 읽기 호출은 기록하지 않기 때문이다. 게이트 오류로 막힌 호출은 시안에 없지만 함께 보여 준다. 빼면 막힌 호출이 사라진 것처럼 보인다.
- 운영 화면의 한국어 이유는 `gates_ko.json`에서 영어 이유로 찾는다. 없으면 영어 원문을 그대로 보여 준다.
- "대상"은 예약 번호이고, 없으면 사용자 ID다. 둘 다 없으면 "목록에 없는 도구"처럼 종류를 적는다.

- 조건과 비교의 순서는 시안을 따른다 (A, A 한 번 더, B, E). 결과 표 파일의 순서와 다르므로 서버가 이 순서로 준다.
- 조건마다 무엇이 다른지("게이트가 기록만 한다" 등)는 설명 문구라 화면에 글로 적는다.

### 측정 정보의 출처

결과 화면 맨 아래 구역이다. 값마다 커밋된 출처를 찾았다 (2026-12-28).

| 화면의 줄 | 값 | 원본 파일 | 원본의 필드 |
| --- | --- | --- | --- |
| 에이전트 모델 | `claude-haiku-5-5` | `results/tables/d26_test_A_E_B.json` | `/provenance/agent_llm` |
| 에이전트 모델 | 추론 끔 (`disabled`) | `results/final/d26_A_test.json` | `/agent_llm_args/thinking/type` |
| 사용자 시뮬레이터 | `claude-sonnet-5-5` | `results/tables/d26_test_A_E_B.json` | `/provenance/user_llm` |
| 벤치마크 | 커밋 | 〃 | `/provenance/tau2_commit` |
| 반복과 채점 | 과제마다 5회 | 〃 | `/rows/0/num_trials` |
| 반복과 채점 | 문자열 일치 (`substring`) | `results/final/d26_A_test.json` | `/communicate_scorer` |
| 구간 | 10,000번, 백분위(`percentile`), 95% | `results/tables/d26_test_A_E_B.json` | `/provenance/bootstrap/n`, `/provenance/bootstrap/method`, `/provenance/bootstrap/confidence` |
| 구간 | 과제 단위 쌍체 | `curated/measurement.json` | |
| 측정 코드 | sha256 | `results/tables/d26_test_A_E_B.json` | `/provenance/measured_code_sha256` |
| 측정 코드 | 태그 | `curated/measurement.json` | |
| 게이트 묶음 | 지문 | `results/tables/d26_test_A_E_B.json` | `/provenance/gate_set_fingerprint` |
| 게이트 묶음 | 게이트 수 7 | 게이트 코드 (개요와 같다) | |

- 추론 설정과 채점 방식은 커밋된 요약 파일에 있다. 문서에서 옮길 필요가 없다.
- 이 화면이 쓰는 측정 실행 10개(개발 4, 집중 3, 시험 3)의 요약에서 모델, 추론 설정, 벤치마크 커밋, 채점 방식, 측정 코드 해시, 게이트 지문이 모두 같은지 테스트로 본다. 반복 수는 다르다. 개발과 시험은 5회, 집중 실험은 20회다.

### 화면에서 계산하는 것

결과 숫자는 화면에서 계산하지 않는다. 화면에서 만드는 것은 아래뿐이다.

| 무엇 | 어떻게 | 검사 |
| --- | --- | --- |
| 표시 반올림 | 비율은 소수 첫째 자리 %, 차이는 %p와 부호, 비용은 센트. 원본의 -0.0은 "0.0"으로 쓴다 (시험 집합의 B 대 A) | 단위 테스트. 브라우저 테스트가 응답의 값을 같은 규칙으로 바꿔 화면과 비교 |
| 설정값의 표시 | 해시와 커밋은 앞 8자. `disabled`는 "추론 끔", `substring`은 "문자열 일치", `percentile`은 "백분위"로 쓴다. 모르는 값이면 원문을 그대로 쓴다 | 단위 테스트 |
| 긴 메시지 자르기 | 결정 8 보충의 기준 | 단위 테스트 (과제 20 시행 12의 결과가 시안과 같음). 브라우저 테스트가 "전체 보기" 뒤의 글을 응답과 비교 |
| 걸린 시간 | 소수 첫째 자리 초로 쓴다 ("35.7초") | 단위 테스트 |
| 정책 줄 | `policy_lines`가 이어지면 "143-147줄", 떨어지면 "110줄, 117줄"로 쓴다 | 단위 테스트 |
| 원문 보기의 들여쓰기 | 문자열 밖의 공백만 넣는다. 다시 직렬화하지 않는다 | 단위 테스트. 문자열 밖의 공백을 뺀 글이 들여쓰기 전과 같다 |
| 대화를 끝내는 표시의 설명 줄 | 사용자 메시지의 끝을 보고 붙인다 (끝의 공백은 빼고 본다). 표시는 지우지 않는다 | 단위 테스트 (표시 셋과 표시가 없는 메시지) |
| 막대 길이와 구간의 위치 | 응답의 값에 눈금을 곱한다 | SVG 요소에 원래 값을 함께 적고, 옆의 표와 비교 |
| 남은 시간 | 만료 시각에서 지금을 뺀다. 응답의 `now`로 서버와 브라우저의 시계 차이를 맞춘다 | 시계를 고정한 단위 테스트. 0이 되면 단추를 끄고 다시 읽는다 |
| 승인 대기 건수 | 받은 목록의 길이 | 브라우저 테스트 |
| 결과에 기댄 문장 | 아래 목록의 문장은 화면에 글로 적는다 | 문장마다 응답의 값으로 참인지 확인하는 테스트. 값이 바뀌면 실패한다 |

정책의 한도(증서 1장, 탑승객 5명)와 배치에 쓰는 숫자는 결과가 아니다.

**결과에 기댄 문장** (문장마다 테스트 하나)

| 화면 | 문장 | 참인지 보는 방법 |
| --- | --- | --- |
| 결과 | "일곱 구간 모두 선을 지난다" | 최종 통과율의 비교가 일곱 개이고, 모두 하한이 0보다 작고 상한이 0보다 크다 |
| 결과 | "E 가드 - A가 미리 정한 대표 비교이고, B가 들어간 둘은 미리 정한 보조 비교, A 한 번 더 - A는 잡음의 크기다" | 비교마다 `role`이 "대표", "보조", "잡음 바닥"이다 |
| 결과 | "중간에 멈춘 시행은 모든 조건에서 0개다" | 두 표의 일곱 행과 집중 실험 세 실행의 `n_not_scored`가 모두 0이다 |
| 결과 | "시험 집합에서는 A를 한 번만 돌렸다" | 시험 집합의 행 가운데 조건 A가 하나다 |
| 결과 | "조건 E의 위반 시행은 0개다", "막아서 실행되지 않음", "막을 호출이 없었음" | E의 위반 시행이 0이고, 막은 시행이 개발에서는 1 이상, 시험에서는 0이다 |
| 결과 | "이 가운데 A와 B의 한 시행씩에서는 무료여야 할 수하물에 요금을 받는 호출도 실행됐다 (정책 85줄)" | 85줄 항목의 조건별 시행 수가 A 1, B 1, E 0이고, 그 시행이 111줄 항목의 시행에 들어 있다 |
| 결과 | "둘 다 게이트 후보였다가 보류한 규칙이다" | 두 항목의 `held_candidate`가 비어 있지 않다 |
| 결과 | "111줄 위반은 시험 집합 이전의 실행에서 한 번도 나오지 않았다" | 111줄 항목의 `before_test.calls`가 0이다 |
| 결과 | "누락은 해야 할 쓰기를 하지 않은 것이고, 15개 모두 분류표에 애매로 적었다" | 누락의 `ambiguous_trials`가 `total`과 같다 |
| 실행 기록 | 결과 줄의 글 다섯 가운데 공개하는 기록에 나오는 것은 셋이다 | 302개 시행의 (`passed`, `db`, `communicate`)가 (통과, 1, 1) 240개, (실패, 0, 1) 61개, (실패, 0, 0) 1개다 |
| 한계 | "31개로 가장 많다" | 실패 55개를 묶음별로 셌을 때 잘못된 거절이 가장 크고, 같은 수의 묶음이 없다 |
| 한계 | "시험 집합에서는 차단이 0번이라" | 시험 집합 E의 막은 수가 0이다 |

위에서 새로 더한 다섯 줄은 서버 응답만으로 볼 수 있어 `tests/test_report.py`가 이미 본다 (2026-12-29).

## 6. API 명세 초안

모두 `GET`이고 키가 필요 없다. 결과 숫자는 다음 모양으로 준다.

```
Source  { file: str, pointer: str }                  # 저장소 루트 기준 경로, RFC 6901 포인터
Num     { value: float | int | null, unit: "count" | "ratio" | "pp" | "usd", source: Source }
Interval{ low: Num, high: Num, confidence: Num }
Fact    { value: str, source: Source }                # 모델 이름, 해시처럼 숫자가 아닌 값
TextNum { ...Num, format: "int" | "pp_signed" | "pp_int" | "usd_int" }   # 문장 속에서 쓰는 표기
Text    { text: str, numbers: dict[str, TextNum] }   # text의 {이름} 자리를 numbers로 채운다
DocRef  { file: str, sections: list[str] }
Scope   { id: str, name: str, n_runs: Num }          # 무엇을 센 숫자인지
```

- 서버는 읽기만 한다. 더하거나 빼야 하는 값은 결정 4의 스크립트가 파일로 만들어 둔다.
- 분모가 0이면 결과 파일의 비율이 null이다. 화면에는 "해당 없음"으로 쓴다.
- 조건별 비용, 조건별 판정 불가 수, 보류한 후보 목록은 뺐다 (질문 17). 내장 에이전트 참고값은 결과 응답이 아니라 한계 응답의 항목에 있다.

| 엔드포인트 | 응답 |
| --- | --- |
| `/v1/report/meta` | `{ measured_code_sha256: str, gate_set_fingerprint: str, tau2_commit: str, agent_llm: str, user_llm: str, runs: list[{ run: str, label: str, split: "dev" \| "focus" \| "test", condition: str, mode: Mode, feedback_level: Level \| null }], sources: list[Source] }` |
| `/v1/report/overview` | `{ gate_count: int, example: Example, covered_violations: list[ViolationRow], recovery: list[RecoveryRow], gold_replay: GoldReplay, main_comparisons: list[Comparison], uncovered_trials: Num, tasks: { dev: Num, test: Num }, spend: { scope: Scope, runs: Num, calls: Num, cost: Num } }` |
| `/v1/report/results` | `{ splits: list[{ split: "dev" \| "test", n_tasks: Num, rows: list[ResultRow], comparisons: list[Comparison], covered_violations: list[ViolationRow] }], recovery: list[RecoveryRow], uncovered_violations: list[Uncovered], failures: Failures, expectations: list[{ expectation: str, original: str, result: Text, held: bool, doc_ref: DocRef }], measurement: Measurement }` |
| `/v1/report/gates` | `{ gates: list[Gate], totals: { would_block: Num, undecidable: Num }, scope: { name: str, runs: Num, write_calls: Num, blocking_gates: Num, blocked_tasks: Num }, precision: { correct: Num, total: Num }, gold_replay: GoldReplay, unjudged_failures: { scope: Scope, count: Num, total: Num }, uncovered_trials: Num }` |
| `/v1/report/limits` | `{ groups: list[{ title: str, items: list[{ id: str, title: Text, body: Text, doc_ref: DocRef }] }] }` |
| `/v1/report/runs` | `{ featured: list[{ ref: TrialRef, name: str, caption: str }], runs: list[{ run: str, label: str, split: str, condition: str, mode: Mode, feedback_level: Level \| null, origin: "final" \| "excerpt", source: Source, trials: list[TrialSummary] }] }` |
| `/v1/report/runs/{run}/trials/{task}/{trial}` | `{ ref: TrialRef, run_label: str, mode: Mode, feedback_level: Level \| null, name: str \| null, caption: str \| null, origin: "final" \| "excerpt", excerpt_reason: str \| null, passed: bool, db: float \| null, communicate: float \| null, termination_reason: str, counts: TrialCounts, failure_type: FailureType \| null, source: { file: str, sha256: str, simulation_id: str, excerpt_file: str \| null }, steps: list[Step], folds: list[Fold] }`. 없으면 404 |

```
Mode          "record" | "enforce"
Level         "block_only" | "with_reason" | "with_hint"
Example       { ref: TrialRef, calls: list[{ tool: str, message_index: int, blocked: bool, decision: Source, lines: list[Text] }],
                notice: { gate_id: str, policy_line: int, reason: Text, fix: Text, original: { reason: Source, fix: Source } } }
ViolationRow  { run: str, condition: str, label: str, violation_trials: Num, blocked_trials: Num, n_trials: Num }
RecoveryRow   { run: str, condition: str, label: str, passed: Num, n: Num, rate: Num, interval: Interval,
                n_tasks: Num, trials_per_task: Num, not_scored: Num }
GoldReplay    { blocked: Num, total: Num, dev_total: Num, test_total: Num }
Comparison    { split: str, compare: str, compare_label: str, baseline: str, baseline_label: str, role: str,
                metric: "final", diff: Num,
                interval: Interval }
ResultRow     { run: str, condition: str, label: str, n_trials: Num, final: Num, db: Num, not_scored: Num,
                pass_hat_5: Num }
Measurement   { agent_llm: Fact, agent_thinking: Fact, user_llm: Fact, tau2_commit: Fact, num_trials: Num,
                communicate_scorer: Fact,
                bootstrap: { n: Num, confidence: Num, method: Fact, unit: Fact },
                measured_code_sha256: Fact, measured_code_tag: Fact,
                gate_set_fingerprint: Fact, gate_count: int }
Uncovered     { policy_line: int, held_candidate: str, what: str, tools: list[str],
                checked_calls: Num, calls: Num, trials: Num,
                by_condition: list[{ run: str, condition: str, label: str, checked_calls: Num, calls: Num, trials: Num,
                                     n_trials: Num, found: list[UncoveredCall] }],
                before_test: { scope: Scope, recomputed_in_ci: bool, checked_calls: Num, calls: Num,
                               found: list[UncoveredCall] } }
UncoveredCall { run: str, task: str, trial: int, message_index: int, policy_line: int }
Failures      { total: Num, by_condition: dict[str, Num], covered_by_gates: Num,
                groups: list[{ name: str, total: Num, types: list[{ type: str, total: Num, ambiguous_trials: Num,
                                                                   counts: dict[str, Num] }] }] }
FailureType   { type: str, written: str, label: str, ambiguous: bool }
Gate          { number: str, gate_id: str, version: int, tools: list[str], target: str, blocks_when: str,
                policy: list[{ line: int, text: str }],
                counts: { checked: Num, would_block: Num, enforced: Num, undecidable: Num } }
TrialRef      { run: str, task: str, trial: int }
TrialSummary  { task: str, trial: int, passed: bool, counts: TrialCounts, failure_type: FailureType | null }
TrialCounts   { messages: int, write_calls: int, would_block: int, enforced: int, undecidable: int,
                replans: int, duration_s: float }
Fold          { from_message: int, to_message: int, messages: int, tool_calls: int, name: str }
Step          { index: int, message_index: int, kind: "user" | "agent" | "tool_call" | "tool_result" |
                "gate_decision" | "blocked_call" | "block_message" | "replan", text: str | null,
                call: { id: str, name: str, arguments: dict } | null, call_id: str | null, is_error: bool | null,
                decision: { would_block: bool, enforced: bool, withheld: bool,
                            gates: list[{ gate_id: str, outcome: str, reason: str | null, hint: str | null,
                                          rule_refs: list[str], policy_lines: list[int],
                                          undecidable_reason: str | null, undecidable_reason_ko: str | null }] } | null }
```

실패 유형의 묶음은 `failure_types.json`에 있다. 화면의 "잘못된 거절" 18은 "정책 오독" 15와 "정책에 없는 제한 (애매)" 3의 묶음이고, "정책 위반" 7과 "애매한 위반" 4는 따로 둔다.

실패 유형의 이름은 셋이다. `type`은 요약 표의 행 이름이고, 시행의 `type`으로 `Failures`의 묶음을 찾는다. `written`은 분류표가 그 시행에 적은 표기 그대로다. 예를 들어 "누락 (애매)"로 적힌 시행은 `type`이 "누락", `ambiguous`가 true다. "무음 정책 위반 (애매)"는 그 자체가 행 이름이라 둘이 같다. `label`은 실행 기록 화면에 쓰는 이름이다. `written`과 같되 "무음 정책 위반"은 "정책 위반", "무음 정책 위반 (애매)"는 "애매한 위반"이다 (결과 화면의 묶음 이름). `ambiguous_trials`는 그 유형에서 (애매)로 적힌 시행의 수다 (시험 집합의 "누락"은 15개 가운데 15). `Failures`는 시험 집합만 담는다. `failure_types.json`의 `guarded_dev`는 시행 목록이 없어 애매 여부를 적지 않는다.

**구현하며 정한 것 (PR 2, 2026-12-29)**

- 서버는 시작할 때 결과 파일을 모두 읽어 응답을 만들어 두고, 요청 때는 파일을 읽지 않는다. 파일이 없거나 sha256이 요약과 다르거나 판정이 호출과 이어지지 않으면 시작하지 않는다.
- `DocRef`, `Uncovered`, `original`은 curated 파일의 모양에 맞췄다. `before_test`는 111줄과 수하물 규칙에 하나씩 있다.
- `Comparison`은 최종 통과율만 준다. 화면의 일곱 구간이다. DB 통과율은 표의 열(`rows[].db`)로 준다. DB 통과율의 구간은 결과 표 파일에만 있다.
- `compare_label`과 `baseline_label`은 화면의 이름이다. A와 A 한 번 더는 조건이 같아 `compare`만으로 이름을 찾을 수 없다.
- 단계의 `call_id`는 결과, 판정, 차단 문장이 어느 호출의 것인지 가리킨다. 한 메시지에 호출이 여러 개일 수 있다.
- 개요의 `covered_violations`는 개발 집합의 A와 E, `recovery`는 C와 E만 준다. 화면이 쓰는 것이다.
- 주소의 `trial`은 글자로 받아 목록과 대조한다. 숫자가 아닌 값도 404다.
- 발췌한 시행의 `source.file`은 커밋하지 않은 원본이고, `excerpt_file`이 실제로 읽은 파일이다.

**더한 것 (PR 2b, 2026-12-29)**

- `mode`와 `feedback_level`은 도장("차단"과 "막았을 호출")과 탑승권("게이트 안내"와 "게이트 기록")을 가르는 값이다. 서버는 시작할 때 연 실행의 판정 기록이 모두 그 `mode`인지, 막은 판정의 `feedback_level`이 실행의 것과 같은지 본다. 다르면 시작하지 않는다.
- `policy_lines`는 넣어 준 게이트 목록에서 찾는다. 판정 기록의 `rule_refs`가 가리키는 줄과 다르면 시작하지 않는다.
- `undecidable_reason_ko`는 `gates_ko.json`에서 영어 원문으로 찾는다. 인자 형식 오류는 앞부분(`malformed_arguments`의 `prefix`)으로 찾는다. 옮긴 글이 없으면 null이고 화면은 원문만 쓴다.
- `counts.undecidable`은 판정 불가인 게이트가 하나라도 있는 쓰기 호출의 수다. 판정 불가인 게이트 결과의 수가 아니다.
- 시행 응답의 `failure_type`과 `caption`은 목록(`/v1/report/runs`)의 값과 같다. 주소로 바로 들어온 사람도 요청 하나로 머리와 결과 줄을 그릴 수 있다.

**운영 API의 변경**

- 키를 확인한다. 키가 없거나 틀리면 401, 다른 종류의 키면 403이다. 엔드포인트마다의 키는 결정 10 보충의 표에 있다 (PR 3에서 만들었다).
- `GET /health`는 `{ status: "ok" }`만 돌려준다. 설정 내용은 operator 키가 필요한 `GET /v1/config`로 옮겼다. 모양은 `{ status: "ok", gates: list[str], gate_set_fingerprint: str, state_failure_policy: str, mode: str, feedback_level: str, on_gate_error: str, on_undecidable: str, approval_tools: list[str], on_unknown_tool: str, source: str, our_commit: str | null, report: bool, cors_origins: list[str], approval_timeout: float, keys: { agent: bool, operator: bool } }`이고, `keys`는 설정됐는지만 알린다.
- `POST /v1/check`의 응답에 `approval_expires_at: str | null`이 더해졌다 (승인 필요가 아니면 null).
- `GET /v1/approvals`는 `{ now: str, items: list[Approval] }`다. `Approval`은 `{ approval_id: str, decision_id: int, status: "pending" | "approved" | "rejected" | "expired", reasons: list[str], requested_at: str, expires_at: str, decided_at: str | null, decided_by: str | null, note: str | null, recheck_decision_id: int | null, call: { name: str, arguments: dict, call_id: str | null, run_name: str, session_id: str }, gates: list[{ gate_id: str, undecidable_reason: str | null, undecidable_reason_ko: str | null }] }`다. `gates`는 판정 불가인 게이트이고, 한국어는 보고용 API와 같은 출처에서 온다. 보고용 API 없이 뜬 서버에서는 null이다. 승인 하나, 승인, 거절의 응답도 `Approval`이다.
- `GET /v1/approvals/{approval_id}`는 agent 키로도 볼 수 있다.
- `GET /v1/activity` (operator 키, 새로 만든다): `events`의 최근 N개를 순서대로 준다. `{ items: list[{ seq: int, kind: "decision" | "unknown_tool" | "guard_error", tool: str, arguments: dict, verdict: str, gates: list[{ gate_id: str, outcome: str }], outcome: str | null, executor: "proxy" | "caller", approval_id: str | null, recorded_at: str }] }`. `limit`는 기본 50, 1 이상 200 이하다. 게이트 오류의 내용은 내보내지 않는다. 재판정은 따로 한 줄로 보여 주지 않고 원래 호출의 `outcome`에 담는다.
- 운영 화면의 알림과 "처리" 칸의 글은 `docs/design-reference/README.md`의 표를 따른다.
- 승인 대기와 최근 판정은 2초마다 다시 읽는다.
- 승인이나 거절 요청이 409나 404이면 목록을 새로 읽는다.

## 7. 위험과 한계

- **HTTP로 붙은 에이전트의 승인에는 재판정이 없다.** 에이전트는 agent 키로 승인 결과를 보고 호출을 스스로 실행한다. 서버는 실행에 끼어들지 않으므로 그때 다시 판정하지 않는다. 재판정은 프록시 경로에만 있다.
- **단일 호스트와 SQLite.** 서버와 프록시가 같은 컴퓨터(같은 컨테이너)에 있어야 한다. 여러 대로 늘릴 수 없다.
- **승인자 이름은 자기 신고다.** operator 키는 "운영자 중 누군가"만 확인한다. 누구인지는 알 수 없다.
- **승인을 기다리는 동안 MCP 클라이언트의 제한 시간이 먼저 끝날 수 있다.** 기본값을 50초로 두어 줄이지만, 제한이 더 짧은 클라이언트에서는 승인하기 전에 끊긴다.
- **재판정과 실행 사이의 틈은 남는다.** 재판정이 틈을 줄이지만, 그 사이에 다른 클라이언트가 상태를 바꾸면 막지 못한다 (`docs/limitations.md` 7절).
- **실행 결과를 모를 수 있다.** upstream에 보낸 뒤 프록시가 죽으면 `events`의 `outcome`이 비어 있다. 실행됐는지 알 수 없다는 뜻이고, 다시 보내지 않는다. HTTP로 판정만 받은 호출도 실행 여부를 모른다.
- **서버의 `/v1/check`는 고정 스냅숏으로 판정한다.** 시연에서 프록시가 바꾼 상태를 모른다. 시연은 프록시로 한다.
- **요청 수 제한이 없다.** 공개 사이트는 정적 파일이라 해당이 없고, live는 루프백에서만 쓴다.
- **한국어로 옮긴 문장은 뜻까지 검사하지 못한다.** 금액과 개수는 기록과 비교하지만, 옮긴 뜻이 맞는지는 사람이 읽어야 한다.
- **스냅숏은 만든 시점의 값이다.** 결과 파일이 바뀌면 다시 만들어야 한다. CI가 확인한다.
- **판정 기록에는 호출 인자가 그대로 있다.** 공개되는 기록의 이름, 생년월일, 결제 수단은 τ²-bench가 만든 가상 인물의 것이다.
- **시험 집합의 대화가 공개 사이트에서 검색될 수 있다.** 이미 공개 저장소에 있는 내용이지만, 이 벤치마크로 모델을 재는 사람에게는 정답이 새는 길이 하나 늘어난다. 검색 수집을 막는 표시는 넣지 않고 한계 화면에 이 사실을 적는다 (질문 9).

## 8. PR 나누기

날짜는 늦어도 그날까지라는 뜻이다. 앞의 PR이 병합되면 바로 다음을 시작한다. PR 1은 12/28에 시작한다.

| 순서 | PR | 의존 | 넣을 테스트 | 날짜 |
| --- | --- | --- | --- | --- |
| 1 | 결과 원본: `results/curated/`를 만드는 스크립트, 배선 확인 4개의 요약(`results/checks/`), `results/excerpts/` 발췌 2개, `.gitattributes` | - | 다시 만들면 같은 바이트, 문서 표와 같음, 발췌의 sha256과 시행 내용, 배선 확인 요약을 결과표가 거부함, 22개 실행의 합, 내장 에이전트와 기준선의 회차별 통과 수 | 12/30 |
| 2 | 보고용 API와 응답 모델 | 1 | 결정 16 (가), OpenAPI에 응답 모양이 있음, 단계 목록(차단이 있는 시행과 없는 시행), 접힌 구간의 규칙, 한국어 문장의 자리가 모두 채워짐, 없는 시행 404 | 12/30-12/31 |
| 2b | 시안 v3, 접힌 구간의 경계, 시행 응답 보강 (질문 18) | 2 | 302개 시행에서 호출과 결과를 가르는 경계가 0, 실행의 모드가 조건 표와 판정 기록과 같음, 판정 불가 이유의 한국어가 빠짐없이 있음, 실패 유형의 이름, 결과에 기댄 문장 다섯 | 12/29-12/30 |
| 3 | 인증, 바인드 규칙, CORS | - | 엔드포인트마다 키 없음, 틀린 키, 다른 종류의 키. agent 키로 승인 하나는 보이고 목록은 안 보임. `/health`가 상태만 줌. 응답과 로그에 키가 없음. 키 없이 루프백 밖에 묶으면 실패. 앱의 모든 경로가 키의 표에 있음. 깨진 본문도 키가 없으면 401. CORS 출처. 보고용 응답의 바이트가 그대로 | 12/29-12/30 |
| 4 | 저장소: WAL, 스키마 버전, 만료, 한 트랜잭션 저장, `events`와 `GET /v1/activity` | - | 만료와 승인이 겹침, 두 프로세스의 동시 쓰기, 옛 DB 파일 거부(파일이 그대로임), 섞인 기록의 순서, 처리 결과의 표, 끝난 결과를 다시 쓰지 못함 | 12/29-12/30 |
| 5 | 프록시의 승인 대기와 재판정 | 4 | 승인, 거절, 만료, 재판정에서 막힘, 새 판정 불가, 클라이언트가 끊음(stdio). 두 호출이 기다리는 동안 다른 호출이 처리됨. 실행되면 안 되는 경우 upstream에 닿지 않음 | 12/29-1/2 |
| 6 | `src/airline_demo/`: upstream과 시연 클라이언트 | 5 | 도구 목록 14개, 시연 순서 다섯 단계를 stdio로 끝까지(승인 대기 2건이 동시에 있음), 아무도 정하지 않으면 만료. upstream이 `.env`를 읽지 않고 밖으로 연결하지 않음, 부모의 키가 자식에게 가지 않음, 답하지 않는 upstream을 프록시가 끝냄, `airline_demo`의 의존 방향 | 12/29-1/2 |
| 7 | 스냅숏 명령 (`python -m server.snapshot`)과 sha256 목록 | 2 | 파일의 바이트가 전체 앱의 응답과 같음, Windows와 Linux에서 sha256 목록과 같음 (`tests` 워크플로), 누출 검사의 규칙마다 심은 값이 잡히고 흔한 글은 걸리지 않음, 걸린 값이 출력에 없음, 다른 파일이 든 폴더를 거부함 | 12/29-1/2 |
| 8 | `web/` 뼈대: 라우터, 데이터 계층, API 타입, 틀과 작은 상태 넷, 글꼴, `web` 워크플로, 수동 실행만 되는 `pages` 워크플로 | 7 | 타입이 OpenAPI와 같음, snapshot과 live 구현이 308개 응답에서 같은 결과, 외부 주소로 나가는 요청과 CSP 위반이 없음, 두 폭의 접근성, 키보드, 빌드 결과에 경로와 소스맵이 없음. 글꼴 크기를 재어 보고 | 12/29-1/3 |
| 9 | 차트, 개요, 결과 화면 | 8 | 결정 16 (나), 차트와 표의 값이 같음, 결과에 기댄 문장, 측정 정보, 1280과 390, 접근성 | 1/4-1/5 |
| 10 | 실행 기록 화면 | 8 | 대표 기록 6개, 300시행의 주소가 모두 열림, 접힌 구간 밖의 메시지가 빠짐없이 나옴, 긴 메시지의 "전체 보기" | 1/5-1/6 |
| 11 | 게이트, 한계 화면 | 8 | 결정 16 (나), 결정 20의 문구, 결과에 기댄 문장 | 1/7 |
| 12 | 운영 화면 (live) | 3, 4, 8 | 승인과 거절, 만료 표시, snapshot 빌드에 운영 화면이 없음 | 1/8 |
| 13 | Docker와 compose | 6, 8 | CI에서 이미지를 만들고 띄워 보고용 API와 시연 순서를 확인 | 1/8-1/9 |
| 14 | `pages`의 main push 배포 켜기, QR 코드 | 7, 8 | 결정 16 (다), 배포한 주소가 열림 | 1/9 |

**무리인 곳**

- **1/1-1/2에 PR 4-7이 몰린다.** 승인 대기(5)가 가장 까다롭다. 밀리면 스냅숏(7)을 1/3로 옮긴다. 서버의 다른 부분과 겹치지 않고, 웹이 처음 필요로 하는 때가 1/3이다.
- **1/9 하루에 Docker와 Pages를 끝내는 것은 위험하다.** 둘 다 처음 돌리는 환경에서 문제가 나온다. 그래서 `pages`를 PR 8과 함께 만들어 1/3-1/4에 손으로 한 번 배포한다 (질문 8). Docker 이미지는 CI에서 먼저 확인한다 (질문 10).
- **PR 14개를 사용자가 읽고 병합해야 한다.** 의존하는 PR은 앞의 것이 병합돼야 시작하기 쉽다. 12/30-1/2에는 하루에 약 2개다. 구현보다 이쪽이 일정을 정할 수 있다.
- **사용자 PC의 Node.js와 Docker는 준비됐다** (2026-12-28 확인). Node.js v26.15.1(npm 11.21.3)과 Docker 29.10.2(Compose v5.8.1, WSL 3.0.1.0)다. 사용자가 12/27과 12/28에 설치했고 `hello-world`가 돌았다. Docker 이미지는 CI와 사용자 PC 양쪽에서 확인할 수 있다. Docker는 데몬이 켜져 있어야 한다.

일정이 밀리면 줄이는 순서는 운영 화면(API는 남김), 프록시 시연 다듬기, 시연 영상 길이다. 테스트, 화면 숫자 검사, 한계 문서는 줄이지 않는다.

## 9. 열어 둔 질문 (1-12는 2026-12-27, 13-17은 2026-12-28, 18은 2026-12-29 확정)

결정과 어긋나거나 정하지 못했던 것이다. 사용자가 "확정" 열처럼 정했다.

| 번호 | 관련 결정 | 질문 | 추천 | 확정 |
| --- | --- | --- | --- | --- |
| 1 | 11, 13 | "시연 클라이언트는 따로 실행한다"를 호스트에서 실행하는 것으로 읽으면, Windows의 프록시와 컨테이너의 서버가 SQLite 파일을 나눠 쓰게 된다. WAL은 이 구성을 지원하지 않는다 | 같은 컨테이너 안에서 `docker compose exec`로 따로 실행한다 | 추천대로 |
| 2 | 10 | agent 키가 `/v1/check`만 되면, HTTP로 붙은 에이전트는 승인 결과를 알 수 없다. 승인 조회가 operator 전용이기 때문이다. 프록시는 저장소를 직접 읽으므로 상관없다 | agent 키로 `GET /v1/approvals/{approval_id}` 하나만 더 허용한다. ID는 추측할 수 없는 값이고 목록은 볼 수 없다 | 추천대로. 승인된 뒤의 실행은 에이전트가 하고 서버는 재판정하지 않는다 (7절) |
| 3 | 10 | `/health`가 결정에 없다. 지금은 키 없이 모드와 승인 도구 목록까지 보여 준다 | `/health`는 상태만 돌려주고, 설정은 operator 키가 필요한 `GET /v1/config`로 옮긴다. 기존 테스트 하나를 고친다 | 추천대로 |
| 4 | 4 | 전체 비용 $60.7073 가운데 $0.4784(배선 확인 4개)는 커밋된 원본이 없어 CI가 다시 계산할 수 없다 | 18개 실행은 `computed`, 배선 확인 4개는 `transcribed`로 나눠 적고 일지의 비용 표와 대조한다. 화면에는 합계를 쓴다 | 바꿈. 배선 확인 4개의 요약을 PR 1에서 만들어 커밋하고 22개 실행을 모두 `computed`로 한다. 기존 분석 코드를 고치지 않고 되는 것을 확인했다 (결정 4 보충) |
| 5 | 3 | 모든 숫자에 출처를 붙이면 시행 목록과 단계 목록이 몇 배로 커진다. 단계 목록의 판정 기록은 JSON Lines라 JSON 포인터로 가리킬 수도 없다 | 결과 숫자(비율, 합계, 구간)에만 붙인다. 시행 응답은 원본 파일, sha256, 시뮬레이션 ID를 한 번 적는다. 결정 16 (가)의 검사는 두 경우 모두 한다 | 추천대로 |
| 6 | 16, 19 | (다)는 "배포할 것과 같은지"를 본다는데, `pages`는 배포할 때 스냅숏을 새로 만든다. 비교할 기준이 없다 | 스냅숏 자체는 커밋하지 않고, 파일별 sha256 목록 하나를 커밋한다. `web`과 `pages`가 새로 만든 것을 이 목록과 비교하고 다르면 실패한다 | 추천대로. Windows와 Linux에서 같은 바이트인지 `tests` 워크플로에서 확인한다 |
| 7 | 10, 14 | 운영 화면이 operator 키를 어디에 두는가 | 화면에서 입력받아 메모리에만 둔다. 새로 고치면 다시 입력한다. 브라우저 저장소와 주소에 넣지 않는다 | 추천대로 |
| 8 | 19 | 첫 배포가 1/9이면 문제를 고칠 시간이 없다. GitHub Pages도 아직 켜져 있지 않다 | `pages` 워크플로를 PR 8과 함께 만들고 처음에는 수동 실행만 둔다. Pages 켜기는 사용자가 저장소 설정에서 한다. main push 배포는 1/9에 켠다 | 추천대로 |
| 9 | 18 | 시행 화면에 검색 수집을 막는 표시를 넣을 것인가. 해시 주소라 화면마다 따로 넣을 수 없다 | 사이트 전체에 넣지 않는다. 포트폴리오는 검색되는 편이 낫고, 같은 내용이 이미 공개 저장소에 있다. 한계 화면에 이 사실을 적는다 | 추천대로 |
| 10 | 19 | Docker 이미지를 어디에서 확인하는가. 결정 19의 워크플로에는 없다 | `web` 워크플로에 이미지를 만들고 시연 순서를 돌리는 작업을 더한다. 사용자 PC에 Docker가 없는 동안에도 확인할 수 있다 | 추천대로 |
| 11 | 15 | TypeScript를 최신(7)이 아니라 5.9로 둔다 | 5.9.3. 타입 생성기를 바꾸면서까지 최신을 쓸 이유가 없다 | 추천대로 |
| 12 | 14 | Noto Sans KR은 글자가 많아 파일이 크다 | 쓰는 굵기 둘만, 글자 범위로 나눈 woff2로 둔다. 세 글꼴의 라이선스 파일을 함께 커밋한다. 크기는 PR 8에서 재어 보고한다 | 바꿈. 글꼴 파일을 커밋하지 않고 버전을 고정한 @fontsource 패키지로 빌드에 넣는다 (결정 15 보충) |

### 시안을 대조하며 나온 질문 (2026-12-28 확정)

시안이 프로젝트 규칙이나 결정과 어긋나거나, 명세에 있는데 시안에 없던 것이다. 확정한 대로 리뷰 환경이 시안을 고쳤다. "어긋난 것" 열은 고치기 전의 시안을 말한다.

| 번호 | 화면 | 어긋난 것 | 추천 | 확정 |
| --- | --- | --- | --- | --- |
| 13 | 결과 | CLAUDE.md 절대 규칙 6은 최종 점수와 DB 점수만의 결과를 둘 다 보고하라고 하고, 규칙 8은 중간에 멈춘 시행 수를 적으라고 한다. 시안에는 최종 통과율만 있다. 두 값은 개발 집합 E에서만 다르다 (최종 86.0%, DB 86.7%). 중간에 멈춘 시행은 모두 0개다 | 통과율 표 아래의 설명에 한 문장으로 적는다. 숫자는 응답에 이미 있다 | 바꿈. 넣되, DB 통과율은 표의 열로 최종 통과율 옆에 둔다. `docs/pre-test-freeze.md` (라)가 "DB 통과율을 나란히 둔다"고 적었기 때문이다. 중간에 멈춘 시행의 수는 표 아래 문장에 쓴다 |
| 14 | 결과 | 미리 정한 비교는 셋(E 대 A, B 대 A, E 대 B)인데 시안의 구간 그림에는 E 대 B가 없다. 미리 정한 비교 하나를 말없이 빼면 고른 것처럼 보인다 | 개발과 시험에 한 줄씩 더한다. "다섯 구간"은 "일곱 구간"이 된다. 두 구간도 모두 0을 포함한다 | 추천대로. 구간은 일곱 개다 |
| 15 | 게이트 | "거절하는 것, 인자를 틀리는 것, 작업을 빠뜨리는 것"을 든 뒤 실패 55개 가운데 52개가 "이런 실패"라고 쓴다. 그 세 종류는 44개다. 나머지 8개는 과제와 정책 불일치 5, 요청 밖의 쓰기 2, 소통 값 불일치 1이다 | 한계 화면의 문장처럼 "52개는 게이트가 판정하지 않는 종류였다"로 쓴다 | 추천대로. 한계 화면의 같은 항목도 고쳤다 (제목 "실패의 대부분은 게이트가 판정하지 않는 종류다", 잘못된 거절 31개) |
| 16 | 실행 기록 | "그대로 보여 준다"고 쓰는데 메시지 [0], [22], [27]이 표시 없이 빠져 있다 | 접힌 구간이 아닌 메시지는 모두 보여 준다. 결정 8 보충의 규칙대로다 | 추천대로. 긴 메시지는 앞부분만 보이고 "전체 보기"로 편다. 원문 그대로이고 마크다운을 해석하지 않는다. 자르는 기준은 결정 8 보충에 있다 |
| 17 | 전부 | 명세의 일부가 시안에 없다. 내장 에이전트 참고값, pass^5, 조건별 비용과 판정 불가 수, 출처를 적은 아래쪽 줄이다 | 앞의 셋은 명세에서 뺀다. 화면이 쓰지 않는 값은 검사도 어렵다. 측정 코드 해시와 모델 이름은 `/v1/report/meta`에만 두고 화면에는 넣지 않는다 | 바꿈. (1) pass^5는 빼지 않는다. `docs/pre-test-freeze.md` (라)의 보조 열이다. 통과율 표의 "5번 모두 통과" 열이다. (2) 내장 에이전트 참고값은 결과 응답에서 빼고 한계 화면의 항목으로 옮긴다. 기준선보다 높은 숫자라서 아예 빼면 불리한 값을 숨긴 것처럼 보인다. (3) 측정 정보는 결과 화면의 맨 아래 구역에 넣고 결과 응답에 함께 담는다. (4) 조건별 비용, 조건별 판정 불가 수, 보류한 후보 목록은 명세에서 뺀다 |

### 시안에 없던 상태 (질문 18, 2026-12-29 확정)

| 번호 | 화면 | 질문 | 확정 |
| --- | --- | --- | --- |
| 18 | 실행 기록, 운영 | 시안에 없는 상태를 어떻게 보여 줄 것인가. 처음 적은 것은 일곱 가지였고, 구현을 대조하며 나온 것을 더했다 | 리뷰 환경이 그린 시안대로. 그림은 `screens/runs-states.html`과 `screens/states.html`이다 |

화면의 글과 규칙의 원본은 `docs/design-reference/README.md`의 "상태" 절이다. 여기에는 무엇이 있는지만 적는다.

| 실행 기록의 상태 | 무엇을 정했나 |
| --- | --- |
| 1. 쓰기 호출의 원문을 편 모양 | "원문 보기"로 인자와 결과를 탑승권 안에 편다 |
| 2. 접힌 구간을 편 모양 | 펼치고 접는 단추와, 쓰기가 아닌 도구 호출과 결과의 줄 |
| 3. 기록만 한 "막았을 호출" | 도장과, 에이전트에게 보내지 않은 "게이트 기록" 탑승권 |
| 4. 판정 불가 | 도장과, 이유의 한국어와 영어 원문 |
| 5. 도구가 오류를 돌려준 호출 | 상태 줄과 오류 글 원문 |
| 6. 쓰기 호출이 없는 시행 | 숫자 줄 아래의 한 줄 |
| 7. 대화를 끝내는 표시 셋 | 표시마다의 설명 줄 |
| 8. 시행의 머리와 결과 줄 | 제목, 숫자 줄의 칸, 결과의 글, 실패 유형 |
| 9. 이유를 보내지 않은 차단 | 조건 C의 "게이트 안내"와 "게이트 기록" |

| 작은 상태 | 무엇을 정했나 |
| --- | --- |
| 불러오는 중 | 본문 자리의 표시와 보이기 시작하는 때 |
| 불러오지 못함 (공개 사이트, 시연) | 안내 상자의 글과 "다시 시도" |
| 없는 시행, 없는 주소 | 안내 상자의 글과 돌아갈 링크 |
| 운영 키 입력, 운영 키가 틀림 | 입력 칸의 글과, 401과 403의 글 |
| 승인 대기 0건 | 탑승권 자리의 글 |
| 승인자 이름이 비어 있음 | 단추를 끄는 때와 이유 |
| 승인이나 거절을 누른 뒤 | 단추 잠그기와 알림 |
| 만료된 승인 | 도장과 글 |
| 공개 사이트에서 운영 주소로 들어옴 | 안내 상자의 글 |

이 화면을 그리는 데 모자란 값은 PR 2b에서 응답에 더했다 (6절).
