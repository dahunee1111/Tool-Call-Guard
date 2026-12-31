# Tool Call Guard

[![tests](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/tests.yml)
[![web](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/web.yml/badge.svg?branch=main)](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/web.yml)
[![pages](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/pages.yml)

LLM 에이전트가 정책을 어기는 도구 호출을 하려는 순간, **실행 전에** 막고 이유와 고치는 법을 돌려주는 가드 계층입니다. 검사는 LLM을 부르지 않는 결정적 규칙(게이트)이 합니다. 효과는 τ²-bench 항공 도메인에서 가드를 켠 조건과 끈 조건으로 나눠 쟀고, 보인 것과 보이지 못한 것을 모두 적었습니다.

측정 결과와 실행 기록을 보여 주는 사이트: <https://dahunee1111.github.io/Tool-Call-Guard/>

<img src="docs/qr/site.svg" width="120" alt="공개 사이트의 QR 코드">

<img src="docs/screenshots/overview.png" width="860" alt="사이트의 개요 화면. 증서 두 장으로 결제하려던 예약 호출이 막히고, 게이트 안내를 받은 뒤 고친 호출이 통과하는 과정과 주요 결과">

## 풀려는 문제

도구가 형식만 맞으면 무엇이든 실행하는 환경에서는 에이전트가 정책을 어겨도 오류가 나지 않습니다. 실행 기록은 성공처럼 보이고 데이터만 틀립니다.

τ²-bench 항공 도메인의 정책 문서도 이 점을 적고 있습니다. 항공편 변경과 취소의 규칙은 API가 대신 검사해 주지 않으므로("The API does not check these for the agent") 에이전트가 호출 전에 스스로 확인해야 한다는 것입니다 (`policy.md` 113줄과 149줄).

## 하는 일

- **쓰기 호출을 실행 전에 검사합니다.** 예약, 변경, 취소처럼 상태를 바꾸는 호출은 도구에 닿기 전에 게이트를 거칩니다. 조회 호출은 그대로 지나갑니다.
- **게이트는 결정적입니다.** 게이트 하나는 정책 문장 하나를 코드로 옮긴 검사입니다. LLM을 부르지 않고 데이터를 읽기만 하므로, 같은 호출과 같은 상태에는 늘 같은 판정이 나옵니다.
- **판정은 통과, 차단, 판정 불가 셋입니다.** 차단한 호출은 실행하지 않고, 이유와 고치는 법을 에이전트에게 돌려줍니다. 에이전트는 그것을 읽고 다시 계획합니다.
- **정할 수 없는 호출은 사람에게 넘깁니다.** 게이트가 가진 정보로는 정할 수 없는 호출이 있습니다. 예를 들어 취소 사유가 보험에 드는지는 대화에만 있습니다. 가드 서버는 이런 호출을 승인 대기열에 올리고, 운영자가 승인하거나 거절합니다. 측정에서는 통과시키고 기록했습니다.

<img src="docs/screenshots/runs.png" width="640" alt="실행 기록 화면의 한 장면. 막힌 예약 호출, 게이트 안내, 에이전트와 사용자의 대화, 통과한 예약 호출이 차례로 나옵니다">

실행 기록 화면의 한 장면입니다. 증서 두 장으로 결제하려던 예약 호출이 막히고, 게이트 안내를 받은 에이전트가 사용자에게 고를 수 있는 방법을 설명하고, 사용자가 고른 대로 고친 호출이 통과합니다. 대화는 영어로 진행됐고, 화면의 한국어는 AI가 옮긴 글입니다.

## 결과

<!-- 결과 절 시작: python -m server.readme --write 로 만듦. 손으로 고치지 않음 -->
τ²-bench 항공 도메인의 과제 50개를 공식 분할대로 개발 30개와 시험 20개로 나눴습니다. 게이트는 개발 집합만 보고 만들었고, 시험 집합은 설정을 고정한 뒤 한 번만 돌렸습니다. 두 집합 전체를 돌린 실행은 조건마다 과제당 5번씩 돌렸습니다. 에이전트는 `claude-haiku-5-5`(추론 끔), 사용자 역은 `claude-sonnet-5-5`입니다.

**보인 것**

- 게이트가 다루는 위반이 실행된 시행은 개발 집합 150시행 가운데 가드를 끄면 6개, 켜면 0개였습니다.
- 막힌 뒤에 과제를 끝낸 시행은 막기만 하면 17개 가운데 11개, 이유를 알려 주면 25개 가운데 23개, 고치는 법까지 알려 주면 19개 가운데 18개였습니다. 위반이 나오는 개발 과제 5개를 20번씩 돌린 집중 실험입니다.
- 과제의 정답 쓰기 호출 49개를 게이트에 넣었을 때 잘못 막은 것은 0개입니다. 측정 실행에서 게이트가 막았거나 막았을 호출 96개는 정책 원문과 초기 데이터로 다시 판정했을 때 모두 위반이 맞았습니다. 다만 차단은 게이트 3개에서만 나왔습니다.

**보이지 못한 것**

- 최종 통과율은 올리지 못했습니다. 가드를 켠 조건(E)과 끈 조건(A)의 차이는 개발 집합 +1.3%p (95% 구간 [-2.7, +5.3]), 시험 집합 +2.0%p (95% 구간 [-4.0, +10.0])로 두 구간 모두 0을 포함합니다. 게이트가 다루는 위반이 드물었습니다. 시험 집합의 조건 A 100시행 가운데 1개였습니다.
- 게이트가 다루지 않는 위반은 가드를 켜도 실행됩니다. 시험 집합의 세 조건을 합쳐 5개 시행에서 나왔습니다.

| 집합 | 조건 | 시행 | 최종 통과율 | 5번 모두 통과 | 위반이 실행된 시행 |
| --- | --- | --- | --- | --- | --- |
| 개발 | A 기준 | 150 | 84.7% | 70.0% | 6 |
| 개발 | B 프롬프트 | 150 | 85.3% | 63.3% | 6 |
| 개발 | E 가드 | 150 | 86.0% | 70.0% | 0 |
| 시험 | A 기준 | 100 | 79.0% | 60.0% | 1 |
| 시험 | B 프롬프트 | 100 | 79.0% | 65.0% | 1 |
| 시험 | E 가드 | 100 | 81.0% | 75.0% | 0 |

A는 가드를 끈 기준, B는 게이트의 규칙을 시스템 프롬프트에 적은 조건, E는 가드를 켜고 이유와 고치는 법을 돌려주는 조건입니다. A와 B에서도 게이트는 돌지만 기록만 하고 막지 않습니다. 5번 모두 통과는 다섯 시행을 전부 통과한 과제의 비율이고, 보조 지표라서 구간은 계산하지 않았습니다.

유료 실행 22번, 모델 호출 20,335번, 비용 60.71달러입니다.
<!-- 결과 절 끝 -->

조건별 표 전체는 [results/tables/](results/tables/)에, 실패한 시행의 분류는 [docs/failure-taxonomy.md](docs/failure-taxonomy.md)에 있습니다.

## 구성

```mermaid
flowchart LR
    BENCH["τ²-bench<br/>항공 도메인"]
    LOOP["에이전트 루프<br/>LangGraph"]
    MCP["MCP 클라이언트<br/>(에이전트)"]
    PROXY["MCP 프록시"]
    WEB["홈페이지<br/>React"]
    SERVER["가드 서버<br/>FastAPI, SQLite"]
    LIB(["게이트<br/>라이브러리"])

    BENCH -- "측정" --> LOOP
    MCP -- "도구 호출" --> PROXY
    WEB -- "보고용 API, 운영 API" --> SERVER
    LOOP --> LIB
    PROXY --> LIB
    SERVER --> LIB
    PROXY -. "승인 대기, 판정 기록" .-> SERVER
```

- **게이트 라이브러리** (`src/tool_call_guard/`): 판정 서비스와 항공 게이트입니다. 에이전트 루프, 가드 서버, MCP 프록시가 모두 이 라이브러리로 판정합니다.
- **에이전트 루프** (`src/agents/`): LangGraph로 직접 만든 실행 루프입니다. 모델 호출, 가드, 차단 뒤 다시 계획, 승인 대기가 그래프의 노드입니다. 측정은 이 루프로 했습니다.
- **가드 서버** (`src/server/`): FastAPI 서버입니다. 판정 API, 승인 대기열, 판정 기록(SQLite), 홈페이지가 읽는 보고용 API가 있습니다.
- **MCP 프록시** (`src/proxy/`): 에이전트와 MCP 도구 서버 사이에서 도구 호출을 가로채 판정합니다. 승인이 필요한 호출은 사람이 정할 때까지 기다립니다.
- **홈페이지** (`web/`): 개요, 결과, 실행 기록, 게이트, 한계, 운영 화면입니다. React, TypeScript, Vite로 만들었습니다.

서버와 프록시는 라이브러리를 감쌀 뿐 판정 로직을 따로 갖지 않습니다. 프록시와 서버는 같은 SQLite 파일을 써서, 프록시가 올린 승인 대기를 서버의 운영 화면에서 처리합니다.

## 측정을 믿을 수 있게 하려고 한 것

- **비교를 먼저 정했습니다.** 비교할 조건, 지표, 통계 방법(과제 단위 쌍체 부트스트랩)을 결과를 보기 전에 문서로 고정했습니다 ([docs/pre-test-freeze.md](docs/pre-test-freeze.md)).
- **시험 과제는 한 번만 열었습니다.** 게이트는 개발 집합만 보고 만들었습니다. 시험 집합은 측정 설정에 태그(`pre-test-freeze`)를 건 뒤에 한 번 돌렸고, 결과를 본 뒤에는 코드, 게이트, 차단 문장을 고치지 않았습니다.
- **측정 코드를 해시로 고정했습니다.** 측정에 쓴 코드(`src/tool_call_guard`, `src/agents`)의 sha256이 실행 기록마다 남습니다 (태그 `measured-code-v1`). CI는 이 값이 Windows와 Linux에서 같은지 확인합니다.
- **숫자는 결과 파일에서만 옵니다.** 사이트의 숫자는 모두 API 응답에서, 응답의 숫자는 모두 `results/`의 파일에서 옵니다. 코드에 결과 숫자를 적지 않았고 테스트가 이것을 확인합니다. 이 README의 결과 절도 같은 응답에서 만듭니다.
- **실패한 시행을 모두 분류했습니다.** 효과가 없거나 나빠진 결과도 지우지 않았습니다. 분류는 모델이 대화를 읽어서 했고, 사람이 읽은 검증은 없습니다 ([docs/failure-taxonomy.md](docs/failure-taxonomy.md)).
- **테스트가 PR마다 돕니다.** 파이썬 테스트 1,500여 개와 웹 테스트 1,100여 개(단위, 문장, 화면, 브라우저), Docker로 띄워 보는 검사가 CI에서 돕니다.

## 시연 영상

<a href="https://dahunee1111.github.io/Tool-Call-Guard/demo/tool-call-guard-demo.mp4"><img src="docs/demo/tool-call-guard-demo.png" width="860" alt="시연 영상의 한 장면. 왼쪽에는 시연 명령의 출력에서 막힌 2번 호출과 그 이유, 고치는 법이 보이고, 오른쪽 운영 화면에는 승인을 기다리는 호출 둘과 최근 판정의 표가 있습니다"></a>

그림을 누르면 공개 사이트에 올린 영상이 재생됩니다. [사이트의 개요 화면](https://dahunee1111.github.io/Tool-Call-Guard/)에서도 볼 수 있습니다. 길이는 1분 41초이고 소리는 없습니다. 정해진 호출 다섯 개를 MCP 프록시로 보내고, 게이트가 정하지 못한 두 개를 운영 화면에서 하나는 승인하고 하나는 거절합니다. 모델은 부르지 않습니다.

- 왼쪽은 시연 명령이 실제로 낸 출력이고, 오른쪽은 가드 서버에 붙은 실제 운영 화면입니다. 두 화면을 같은 시각으로 따로 찍어 하나로 붙였습니다.
- 자막, 파란 네모, 처음의 구성 그림, 처음과 끝의 제목은 영상에 덧그린 것입니다. 운영 화면에는 아무것도 넣지 않았습니다.
- 손으로 찍지 않았습니다. `web/`에서 `npm run video`를 하면 서버와 시연 명령을 띄워 다시 찍습니다. 자막의 숫자는 그때 서버와 화면에서 읽어 넣습니다.
- 찍은 커밋, 자막, 명령의 출력은 [`docs/demo/tool-call-guard-demo.json`](docs/demo/tool-call-guard-demo.json)에 있습니다. 영상은 Docker 없이 같은 서버와 같은 명령을 직접 띄워 찍었습니다.

## docker compose로 띄우기

가드 서버와 홈페이지를 이 컴퓨터에서 띄웁니다. 공개 사이트에 없는 운영 화면(사람의 승인과 거절)도 열립니다. Docker만 있으면 되고 모델을 부르지 않습니다. 명령은 모두 `deploy/` 폴더의 한 터미널에서 합니다.

1. 이미지를 만듭니다. 처음에는 몇 분 걸립니다.

   ```
   docker compose build
   ```

2. 키 둘을 만들어 이 터미널의 환경 변수에 넣습니다. 화면에는 나오지 않습니다. 모델 키와 다른 것이고, `.env` 파일을 읽지 않습니다.

   PowerShell:

   ```
   $env:TCG_AGENT_KEY = docker compose run --rm --no-deps -T server python -c "import secrets; print(secrets.token_urlsafe(32))"
   $env:TCG_OPERATOR_KEY = docker compose run --rm --no-deps -T server python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

   bash:

   ```
   export TCG_AGENT_KEY=$(docker compose run --rm --no-deps -T server python -c "import secrets; print(secrets.token_urlsafe(32))")
   export TCG_OPERATOR_KEY=$(docker compose run --rm --no-deps -T server python -c "import secrets; print(secrets.token_urlsafe(32))")
   ```

3. 띄우고 `http://127.0.0.1:8765/`를 엽니다.

   ```
   docker compose up --wait
   ```

4. 운영 화면(`http://127.0.0.1:8765/#/ops`)에 넣을 운영 키를 봅니다. 키를 만든 터미널에서만 보입니다.

   ```
   $env:TCG_OPERATOR_KEY
   ```

   bash에서는 `echo "$TCG_OPERATOR_KEY"`입니다.

5. 시연 명령을 돌립니다. 호출 다섯을 보내고, 그중 둘은 운영 화면에서 승인하거나 거절할 때까지 기다립니다 (300초).

   ```
   docker compose exec server python -m airline_demo --db /data/guard.sqlite3
   ```

6. 끕니다. 기록은 메모리에만 있어서 함께 사라집니다.

   ```
   docker compose down
   ```

뜨지 않으면 `docker compose logs`에 이유가 한 줄로 나옵니다. 8765 포트를 다른 프로그램이 쓰고 있으면 환경 변수 `TCG_PORT`에 다른 번호를 넣습니다.

<img src="docs/screenshots/ops.png" width="860" alt="운영 화면. 승인을 기다리는 호출 둘과 최근 판정이 나옵니다">

시연 명령을 돌린 직후의 운영 화면입니다. 게이트가 정하지 못한 호출 둘이 승인을 기다립니다.

## 숫자 다시 확인하기

모델을 부르지 않고 키도 필요 없습니다. Python 3.12와 uv가 있으면 됩니다.

```
git clone https://github.com/dahunee1111/Tool-Call-Guard.git
cd Tool-Call-Guard
git clone https://github.com/sierra-research/tau2-bench external/tau2-bench
git -C external/tau2-bench checkout c93a1616fa14a7a9fb1a4ff61bb426ba116b4199
uv sync
PYTHONUTF8=1 uv run pytest
PYTHONUTF8=1 uv run python -m eval.curated --check
PYTHONUTF8=1 PYTHONPATH=src uv run python -m server.snapshot --check
PYTHONUTF8=1 PYTHONPATH=src uv run python -m server.readme --check
```

| 명령 | 확인하는 것 |
| --- | --- |
| `uv run pytest` | 게이트, 에이전트 루프, 서버, 프록시의 테스트 전부 |
| `eval.curated --check` | 화면이 읽는 숫자 파일을 결과 파일과 문서에서 다시 만들어 커밋된 것과 견줍니다 |
| `server.snapshot --check` | 사이트가 읽는 응답을 전부 다시 만들어 커밋된 sha256 목록과 견줍니다 |
| `server.readme --check` | 이 README의 결과 절을 다시 만들어 견줍니다 |

명령은 bash 기준입니다. `PYTHONUTF8=1`은 Windows에서 파이썬이 글 파일을 UTF-8로 읽고 쓰게 하는 설정입니다. CI의 Windows 작업은 이 변수를 넣고, Linux 작업은 빼고 테스트를 돌립니다. PowerShell에서는 `$env:PYTHONUTF8 = "1"`처럼 환경 변수를 먼저 넣습니다. Windows에서는 저장소를 OneDrive가 동기화하는 폴더 밖에 둡니다. 안에 두면 `uv`가 파일을 지우지 못해 실패합니다 (기록은 [실험 일지](docs/experiment-log.md)의 2026-12-24 "환경 다시 만들기").

홈페이지의 빌드와 테스트는 [web/README.md](web/README.md)에 있습니다. 측정 자체를 다시 돌리려면 모델 API 비용이 듭니다. 순서와 설정은 [docs/runbook.md](docs/runbook.md)와 [docs/pre-test-freeze.md](docs/pre-test-freeze.md)에 있습니다.

## 한계

중요한 것만 적습니다. 전체는 사이트의 한계 화면과 [docs/limitations.md](docs/limitations.md)에 있습니다.

- **통과율을 올린다는 것은 보이지 못했습니다.** 최종 통과율의 차이는 구간이 0을 포함합니다. 게이트가 다루는 위반이 드물어서 막을 호출이 거의 없었습니다.
- **과제가 적고, 한 업무와 한 모델로만 쟀습니다.** 항공 예약 업무를 추론을 끈 Claude Haiku 5.5로 쟀고, 사용자는 LLM이 흉내 냈습니다. 다른 업무와 모델에서도 같다고 말할 수 없습니다.
- **정책의 일부만 게이트로 옮겼습니다.** 게이트가 다루지 않는 위반은 가드를 켜도 실행됩니다. 실패의 대부분은 해 줘야 할 일을 거절하는 것처럼 게이트가 판정하지 않는 종류였습니다.
- **막힌 뒤의 회복은 고른 과제에서만 쟀습니다.** 위반이 나오는 것을 보고 고른 개발 과제들입니다.
- **가드 서버와 프록시는 시연용입니다.** 인증은 나눠 쓰는 키 둘이 전부이고 TLS가 없습니다. 프록시의 검사와 실행은 한 묶음이 아니어서, 그 사이에 상태가 바뀌면 낡은 상태로 판정한 것이 됩니다.

## 선행 연구

새 방법을 주장하지 않습니다. 결정적 게이트가 τ²-bench 항공 도메인의 통과율을 올린다고 보고한 2026년 논문 [Reason Less, Verify More](https://arxiv.org/abs/2607.07405)에서 출발했고, 그 논문이 한계로 적은 것 가운데 셋을 실험에 넣었습니다. 게이트를 만든 과제와 평가한 과제를 나눴고, 규칙을 프롬프트에 적는 방식과 비교했고, 막기만 할 때와 이유와 고치는 법을 줄 때를 나눠 쟀습니다. 모델도 GPT 계열이 아닌 Claude 계열로 쟀습니다.

벤치마크는 Sierra의 [τ²-bench](https://github.com/sierra-research/tau2-bench)이고, 고정한 커밋을 고치지 않고 씁니다.

## 저장소 구조

```
src/tool_call_guard/   게이트 라이브러리 (판정 서비스, 항공 게이트, 차단 응답)
src/agents/            LangGraph 에이전트 루프와 τ²-bench 연결
src/server/            가드 서버 (판정 API, 승인 대기열, 판정 기록, 보고용 API)
src/proxy/             MCP 프록시
src/airline_demo/      시연용 항공 도구 서버와 시연 명령
web/                   홈페이지 (React, TypeScript, Vite)
deploy/                Dockerfile과 compose 설정
eval/                  측정 실행, 요약, 결과표, 신뢰구간
tests/                 파이썬 테스트
results/               결과 파일 (시험 집합은 실행 기록 전체)
docs/                  설계 문서, 실험 일지, 실패 분류표, 한계
```

## 문서

- [설계 문서](docs/design.md): 문제, 환경 이해, 게이트 인터페이스, 측정 설계
- [홈페이지와 가드 서버의 설계](docs/design-site.md)
- [측정 설정을 고정한 문서](docs/pre-test-freeze.md)
- [실험 일지](docs/experiment-log.md): 날짜별로 한 일, 결정과 이유, 실패한 시도, 비용
- [실패 분류표](docs/failure-taxonomy.md)
- [한계](docs/limitations.md)
- [결과 폴더 안내](results/README.md)

2026년 12월 18일에 시작한 1인 프로젝트이고, AI 코딩 도구(Claude Code)와 함께 만들었습니다. 작업 규칙은 [CLAUDE.md](CLAUDE.md)에, 날짜별 결정과 이유는 실험 일지에 있습니다.

## 라이선스

이 저장소는 [MIT 라이선스](LICENSE)로 공개합니다. 결과 파일에 든 τ²-bench의 내용과 사이트의 묶음에 든 패키지는 각자의 라이선스를 따릅니다. 출처와 전문은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.
