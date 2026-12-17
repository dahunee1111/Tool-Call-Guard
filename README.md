# Tool Call Guard

도구 호출 에이전트가 규칙을 어기는 호출을 하려는 순간, 실행 전에 막고 이유와 수정 힌트를 돌려주는 가드 계층.

> 상태: 1일차 준비 중 (2026-12-18 시작, 2027-01-16 종료 예정)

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
- 게이트는 실패한 실행 기록을 직접 읽고 분류한 결과에서 뽑는다.
- 효과는 τ²-bench 항공 도메인에서 측정한다. 점수는 벤치마크가 대화 종료 후의 데이터 상태로 매긴다.

## 측정 설계

| 조건 | 내용 |
| --- | --- |
| A | 기본 에이전트 |
| B | 프롬프트 강화: 게이트의 규칙을 시스템 프롬프트에 명시 |
| C | 게이트, 차단만 |
| D | 게이트, 차단과 이유 |
| E | 게이트, 차단과 이유와 수정 힌트 |

과제 50개는 τ²-bench의 공식 분할을 따라 개발 30개(train)와 시험 20개(test)로 나눈다. 다른 연구의 수치와 같은 기준으로 비교하기 위해서다. 게이트는 개발 집합만 보고 만들고, 시험 집합은 최종 측정 때 한 번만 돌린다.

## 결과

아직 없음. 측정 후 이 자리에 과제 수, 반복 횟수, 모델, 비용, 신뢰구간과 함께 싣는다.

## 문서

- [설계 문서](docs/design.md)
- [실험 일지](docs/experiment-log.md)
- [실패 분류표](docs/failure-taxonomy.md)
- [기획 요약](docs/plan-summary.md)
- [한계](docs/limitations.md)
