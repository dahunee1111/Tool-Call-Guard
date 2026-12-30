# Tool Call Guard

[![tests](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/dahunee1111/Tool-Call-Guard/actions/workflows/tests.yml)

도구 호출 에이전트가 규칙을 어기는 호출을 하려는 순간, 실행 전에 막고 이유와 수정 힌트를 돌려주는 가드 계층.

측정 결과와 실행 기록을 보여 주는 사이트: <https://dahunee1111.github.io/Tool-Call-Guard/>

<img src="docs/qr/site.svg" width="160" alt="공개 사이트의 QR 코드">

> 상태: 7일차 (2026-12-24). 첫 유료 실행을 마치고 개발 집합에서 조건 A 기준선을 측정했다. 수치는 [실험 일지](docs/experiment-log.md)의 7일차 절과 [개발 집합 결과표](results/tables/d24_dev_A_A2.md)에 있다. (2026-12-18 시작, 2027-01-16 종료 예정)

## 풀려는 문제

도구가 형식만 맞으면 무엇이든 실행하는 환경에서는 에이전트가 규칙을 어겨도 오류가 나지 않는다. 실행 기록은 성공처럼 보이고 데이터만 틀린다.

τ²-bench 항공 도메인의 정책 문서(`data/tau2/domains/airline/policy.md`, 커밋 `c93a161`)도 이 점을 직접 적고 있다. 항공편 변경 규칙(113줄)과 취소 규칙(149줄)에 대해:

> The API does not check these for the agent, so the agent must make sure the rules apply before calling the API!
>
> — policy.md 113줄 (Modify flight)

> The API does not check that cancellation rules are met, so the agent must make sure the rules apply before calling the API!
>
> — policy.md 149줄 (Cancel flight)

## 접근

- LLM을 부르지 않는 결정적 검사 규칙(게이트)을 에이전트와 도구 사이에 둔다.
- 에이전트 실행 루프는 LangGraph로 직접 구현한다. 모델 호출, 가드, 도구 실행, 차단 후 재계획, 사람 승인 대기가 그래프의 노드다.
- 같은 게이트 라이브러리를 세 곳에서 쓴다: 측정용 에이전트 루프(직접 호출), 가드 서버(FastAPI, 승인 대기열, 실행 기록), MCP 프록시. 서버와 프록시 시연은 저장된 실행 기록을 재생해서 한다.
- 게이트 후보는 정책 문서에서 뽑고, 개발 집합의 실패 기록을 직접 읽고 분류한 결과로 우선순위를 정한다.
- 효과는 τ²-bench 항공 도메인에서 측정한다. 과제 점수는 **DB 점수 × 소통 점수**이고 둘 다 0 또는 1이다.
  - DB 점수: 대화가 끝난 뒤의 데이터 상태가 정답 행동을 실행한 상태와 같으면 1.
  - 소통 점수: 에이전트가 고객에게 꼭 전해야 할 사실을 메시지에 문자열 그대로(대소문자 무시) 포함했으면 1. 전해야 할 사실이 없는 과제는 1. 판정은 LLM 없이 문자열 일치(`--communicate-scorer substring`)로 한다.
  - 단계 한도 등으로 대화가 중간에 끝나면 채점하지 않고 0점이다.
  - 결과는 최종 점수와 DB 점수만의 결과를 둘 다 보고한다.

## 측정 설계

| 조건 | 내용 |
| --- | --- |
| A | 기본: 우리 LangGraph 루프에서 게이트만 끈 것 |
| B | 프롬프트 강화: 게이트의 규칙을 시스템 프롬프트에 명시 |
| C | 게이트, 차단만 |
| D | 게이트, 차단과 이유 |
| E | 게이트, 차단과 이유와 수정 힌트 |

τ²-bench 내장 에이전트는 비교 조건이 아니라 우리 루프를 검증하는 참고값으로, 개발 집합에서 한 번 돌려 함께 기록한다.

과제 50개는 τ²-bench의 공식 분할을 따라 개발 30개(train)와 시험 20개(test)로 나눈다. 다른 연구의 수치와 같은 기준으로 비교하기 위해서다. 게이트는 개발 집합만 보고 만들고, 시험 집합은 최종 측정 때 한 번만 돌린다.

## 결과

아직 없음. 측정 후 이 자리에 과제 수, 반복 횟수, 모델, 비용, 신뢰구간과 함께 싣는다.

## docker compose로 띄우기

가드 서버와 사이트를 이 컴퓨터에서 띄운다. 공개 사이트에 없는 운영 화면(사람의 승인과 거절)도 열린다. Docker만 있으면 된다. 모델을 부르지 않는다. 명령은 모두 `deploy/` 폴더의 한 터미널에서 한다.

1. 이미지를 만든다. 처음에는 몇 분 걸린다.

   ```
   docker compose build
   ```

2. 키 둘을 만들어 이 터미널의 환경 변수에 넣는다. 화면에는 나오지 않는다. 모델 키와 다른 것이고, `.env` 파일을 읽지 않는다.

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

3. 띄우고 `http://127.0.0.1:8765/`를 연다.

   ```
   docker compose up --wait
   ```

4. 운영 화면(`http://127.0.0.1:8765/#/ops`)에 넣을 운영 키를 본다. 키를 만든 터미널에서만 보인다.

   ```
   $env:TCG_OPERATOR_KEY
   ```

   bash에서는 `echo "$TCG_OPERATOR_KEY"`다.

5. 시연 명령을 돌린다. 호출 다섯을 보내고, 둘은 운영 화면에서 승인하거나 거절할 때까지 기다린다 (300초).

   ```
   docker compose exec server python -m airline_demo --db /data/guard.sqlite3
   ```

6. 끈다. 기록은 메모리에만 있어 함께 사라진다.

   ```
   docker compose down
   ```

뜨지 않으면 `docker compose logs`에 이유가 한 줄로 나온다. 8765 포트를 다른 프로그램이 쓰고 있으면 환경 변수 `TCG_PORT`에 다른 번호를 넣는다.

## 설치

Windows 10, Python 3.12, uv 기준.

```
git clone https://github.com/dahunee1111/Tool-Call-Guard.git
cd Tool-Call-Guard
git clone https://github.com/sierra-research/tau2-bench external/tau2-bench
git -C external/tau2-bench checkout c93a1616fa14a7a9fb1a4ff61bb426ba116b4199
uv sync
uv run pytest
```

τ²-bench는 수정하지 않고 편집 가능 설치로만 쓴다. 의존성 버전은 τ²-bench의 `uv.lock`과 같게 고정했다 (`pyproject.toml`의 `constraint-dependencies`). Windows에서 `tau2` 명령과 요약 명령은 `PYTHONUTF8=1`을 붙여 실행한다.

Windows 주의 (근거: [실험 일지](docs/experiment-log.md) 2026-12-24 "환경 다시 만들기"):

- OneDrive가 동기화하는 폴더 밖에 클론한다 (바탕화면이나 문서 폴더가 OneDrive 아래로 옮겨진 경우도 포함). 동기화 폴더 안에서는 `uv run`이 `.venv`의 파일을 지우지 못해 `os error 5`로 실패했다.
- `uv sync`가 `os error 396`으로 실패하면 uv 캐시를 OneDrive 밖으로 옮긴다. 사용자 환경 변수 `UV_CACHE_DIR`을 OneDrive 밖의 폴더(예: `C:\dev\uv-cache`)로 둔다.

실행 기록 요약:

```
PYTHONUTF8=1 uv run python -m eval.summarize <τ²-bench results.json> --condition A --run-name <이름>
```

## 문서

- [설계 문서](docs/design.md)
- [실험 일지](docs/experiment-log.md)
- [실패 분류표](docs/failure-taxonomy.md)
- [기획 요약](docs/plan-summary.md)
- [한계](docs/limitations.md)
