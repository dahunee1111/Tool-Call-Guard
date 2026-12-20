# 설계 문서

상태: 초안. 1-3일차에 "환경 이해"까지 채우고, 8-14일차에 나머지를 확정한다.

## 1. 문제

(무음 정책 위반이 무엇인지, 왜 기록만 봐서는 드러나지 않는지. 개발 집합에서 직접 본 사례 1개를 넣는다.)

## 2. 환경 이해

- τ²-bench 버전(커밋 해시): `c93a1616fa14a7a9fb1a4ff61bb426ba116b4199` (2026-12-16, https://github.com/sierra-research/tau2-bench). Python 3.12.16, Windows에서 `uv sync` 성공.
- 항공 과제 수: `tasks.json` 50개. 공식 분할 `split_tasks.json`(train 30 / test 20 / base 50)을 그대로 쓴다. train이 개발 집합, test가 시험 집합이다 (2026-12-17 결정).
- 주의: `--task-split-name`의 기본값은 `base`(50개 전체)다. `--num-tasks`만 주면 시험 과제가 섞일 수 있으므로 개발 실행에는 항상 `--task-split-name train`을 붙인다.
- 기본 실행 설정(`--dry-run`으로 확인): 에이전트와 사용자 시뮬레이터 모두 `gpt-4.1-2025-04-14`, 소통 채점 판정 모델 `gpt-5.5`. 실제 실행 때는 모두 명시적으로 바꿔야 한다.

### 소통 채점 판정 모델(gpt-5.5)이 보상에 주는 영향

결론: **영향을 준다. 끌 수는 없지만, LLM을 부르지 않는 문자열 일치 채점으로 바꿀 수 있다.**

근거 (경로는 `external/tau2-bench/src/tau2/` 기준, 커밋 `c93a161`):

1. 보상 계산. `tau2 run`의 기본 평가 방식은 `EvaluationType.ALL`이다 (`runner/batch.py:369`). 이때 과제의 `reward_basis`에 `COMMUNICATE`가 있으면 소통 채점을 돌리고, 그 점수(0 또는 1)를 DB 점수에 곱한다 (`evaluator/evaluator.py:217`, `:268`). 즉 소통 채점이 0이면 DB가 맞아도 과제는 실패다.
2. 개발 집합 30개 모두 `reward_basis`가 `["DB", "COMMUNICATE"]`다. 이 중 `communicate_info`(에이전트가 고객에게 말해야 할 사실)가 비어 있지 않은 과제는 5개다. 시험 집합은 읽지 않았다.
3. 판정 방식. 기본값은 `semantic`이고, 판정 모델이 사실 하나당 한 번 호출된다 (`evaluator/evaluator_communicate.py:113-145`). `communicate_info`가 비어 있으면 호출하지 않고 1점이다. 따라서 개발 집합에서는 5개 과제만 판정 모델을 부른다.
4. 바꾸는 방법 (`multilingual/cli.py:15-67`):
   - `--communicate-scorer substring`: 원래 τ²-bench의 대소문자 무시 부분 문자열 일치. LLM 호출 없음, 결정적. `--benchmark none`(사용자 지정 실행)에서만 허용된다 (`data_model/simulation.py:294-303`).
   - `--communicate-judge '{"model": "...", "model_args": {...}}'`: 의미 판정은 유지하고 판정 모델만 바꾼다.
   - 기본 모델은 `config.py:59-60`에 `gpt-5.5`, `reasoning_effort: low`로 고정돼 있다. 아무 옵션도 주지 않으면 OpenAI를 호출한다.
5. `--communicate-scorer substring --task-split-name train --dry-run`으로 설정이 반영되는 것을 확인했다 (API 호출 없음).

결정 (2026-12-17): 모든 실행에 `--communicate-scorer substring`을 쓴다. 시행마다 DB 점수와 소통 점수를 따로 기록하고, 최종 보상과 DB 점수만의 결과를 둘 다 보고한다. 결과 파일의 `reward_info.reward_breakdown`에 `DB`와 `COMMUNICATE`가 따로 들어 있다(`evaluator/evaluator.py:255-270`). 결정 전 검토 내용: substring은 무료이고 결정적이지만, 에이전트가 같은 사실을 다른 표현으로 말하면 실패로 처리돼 통과율이 낮게 나올 수 있다. 의미 판정을 Claude 모델로 바꾸면 비용이 들고 판정 자체가 흔들릴 수 있다. 어느 쪽이든 모든 조건에 같은 채점기를 써야 조건 간 비교는 유효하다.

### 에이전트를 붙이는 방법

출처: `src/tau2/agent/README.md`, `examples/agents/README.md`.

- 텍스트 평가의 에이전트는 `HalfDuplexAgent`를 상속하고 `get_init_state()`와 `generate_next_message(message, state)` 두 메서드를 구현한다. 생성자는 `tools`, `domain_policy`를 받는다. 기본 에이전트는 `LLMAgent`(`src/tau2/agent/llm_agent.py`)다.
- 등록은 팩토리 함수를 `registry.register_agent_factory(factory, "이름")`으로 한다. 가이드는 `src/tau2/registry.py`를 고치는 방법을 보여 주지만, 우리는 원본을 수정하지 않으므로 `examples/agents/minimal_text_agent.py`처럼 **우리 코드에서 실행 시점에 등록**하거나, `custom_agent_eval.py`처럼 레지스트리 없이 직접 조립해 `run_simulation()`을 부른다.
- 게이트가 끼어들 자리: 에이전트가 만든 `AssistantMessage`에 쓰기 도구 호출이 있을 때, 그 호출이 환경에 전달되기 전. 게이트가 현재 데이터 상태를 어떻게 읽을지(읽기 도구를 다시 부를지, 대화 기록의 조회 결과를 쓸지)는 8번 작업에서 정한다.

### 도구 목록과 읽기/쓰기 구분

출처: `src/tau2/domains/airline/tools.py`. 구분은 각 도구의 `@is_tool(ToolType.…)` 표시를 그대로 따른다.

| 도구 | 종류 | 위치 | 하는 일 |
| --- | --- | --- | --- |
| `book_reservation` | WRITE | `tools.py:251-384` | 예약 생성, 결제 차감, 좌석 차감 |
| `cancel_reservation` | WRITE | `tools.py:404-434` | 예약 취소, 결제 전액 역환불 기록 |
| `update_reservation_baggages` | WRITE | `tools.py:618-662` | 수하물 수 변경, 추가 요금 결제 |
| `update_reservation_flights` | WRITE | `tools.py:664-760` | 항공편과 좌석 등급 변경, 차액 결제/환불 |
| `update_reservation_passengers` | WRITE | `tools.py:762-788` | 탑승객 정보 교체 |
| `send_certificate` | WRITE | `tools.py:558-585` | 사용자에게 여행 바우처 지급 |
| `get_reservation_details` | READ | `tools.py:436-450` | 예약 조회 |
| `get_user_details` | READ | `tools.py:452-466` | 사용자 조회 (회원 등급, 결제 수단, 예약 목록) |
| `get_flight_status` | READ | `tools.py:790-805` | 특정 날짜 항공편 상태 |
| `search_direct_flight` | READ | `tools.py:503-520` | 직항 검색 (`available`만) |
| `search_onestop_flight` | READ | `tools.py:522-556` | 1회 경유 검색 |
| `list_all_airports` | READ | `tools.py:468-501` | 공항 목록 |
| `calculate` | GENERIC | `tools.py:386-402` | 사칙연산 |
| `transfer_to_human_agents` | GENERIC | `tools.py:602-616` | 상담원 연결 |

게이트 검사 대상은 WRITE 6개다.

### 쓰기 호출에 걸리는 정책 규칙

출처: `data/tau2/domains/airline/policy.md` (166줄, 커밋 `c93a161`). "원문"은 해당 줄 번호다.

열 설명:
- **도구가 막는가**: 도구 코드가 위반 시 오류를 내는가. "구조"는 도구 인자 형태상 위반이 불가능하다는 뜻이다.
- **결정적 검사**: 호출 인자와 데이터 상태만으로 판정할 수 있으면 ○, 대화 내용(사용자의 말)이 필요하면 △, 사실상 불가능하면 ×.

#### 모든 쓰기 호출에 공통

| # | 규칙 | 원문 | 대상 도구 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- | --- |
| C1 | DB를 바꾸는 작업 전에 내용을 나열하고 사용자의 명시적 "yes"를 받아야 한다 | 7 | 예약, 항공편 변경, 수하물, 좌석 등급, 탑승객 정보 (취소와 바우처는 원문 목록에 없음) | 아니오 | △ 직전 사용자 발화가 확인인지 봐야 함 |
| C2 | 도구 호출은 한 번에 하나, 호출과 사용자 응답을 동시에 하지 않는다 | 11 | 전부 (쓰기만이 아님) | 아니오 | ○ 메시지의 호출 개수와 본문 유무 |
| C3 | 정책에 어긋나는 요청은 거절한다 | 13 | 전부 | 해당 없음 | 아래 개별 규칙으로 나뉨 |

#### 예약 (`book_reservation`)

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| B1 | 사용자 ID는 사용자에게서 받아야 한다 | 65 | 아니오 | △ |
| B2 | 예약 안의 모든 항공편은 좌석 등급이 같아야 한다 | 70, 75 | 구조 (`cabin` 인자가 하나) | 불필요 |
| B3 | 탑승객은 최대 5명 | 73 | **아니오** | ○ `len(passengers) <= 5` |
| B4 | 탑승객마다 이름, 성, 생년월일을 받아야 한다 | 74 | 형식만 (`Passenger` 필드 필수, `data_model.py:79-82`) | △ 값이 사용자에게서 왔는지 |
| B5 | 예약 가능한 항공편은 상태가 `available`인 것뿐 | 41-43 | 예 (`tools.py:321-324`), 좌석 수도 검사 (`:326-327`) | 불필요 |
| B6 | 결제 수단은 여행 바우처 최대 1개, 신용카드 최대 1개, 기프트카드 최대 3개 | 78 | **아니오** | ○ 사용자 프로필의 `source`로 개수 셈 |
| B7 | 결제 수단은 사용자 프로필에 있어야 한다 | 80 | 예 (`tools.py:353-354`). 잔액과 합계도 검사 (`:357-367`) | 불필요 |
| B8 | 무료 수하물 개수는 회원 등급 × 좌석 등급 표를 따르고, 초과분은 개당 50달러 | 83-95 | **아니오**. `nonfree_baggages`를 에이전트가 준 값 그대로 쓴다 (`tools.py:348`) | ○ `nonfree = max(0, total − 무료개수 × 탑승객 수)` |
| B9 | 사용자가 필요로 하지 않는 수하물을 추가하지 않는다 | 97 | 아니오 | △ |
| B10 | 여행자 보험 가입 여부를 물어야 한다. 1인당 30달러 | 100-101 | 금액만 계산 (`tools.py:344-345`) | △ 물었는지는 대화 |

#### 항공편 변경 (`update_reservation_flights`)

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| M1 | 사용자 ID와 예약 번호를 받아야 하며, 사용자 ID는 사용자가 직접 말해야 한다 | 105-107 | 아니오 | △ |
| M2 | basic economy 예약은 항공편을 바꿀 수 없다 | 110 | **아니오** (원문 113줄이 "API가 검사하지 않는다"고 명시) | ○ 기존 `cabin == basic_economy`이고 항공편 목록이 달라지면 차단 |
| M3 | 출발지, 도착지, 여정 유형(편도/왕복)은 바꿀 수 없다 | 111 | **아니오** (113줄) | ○ 새 항공편들의 첫 출발지와 최종 도착지를 예약의 `origin`/`destination`과 비교. 왕복의 경우 경로 해석이 필요해 경계 사례가 있음 |
| M4 | 유지한 구간은 현재 가격으로 다시 계산하지 않는다 | 112 | 도구가 그렇게 동작 (`tools.py:703-719`) | 불필요 |
| M5 | 이미 비행한 구간이 하나라도 있으면 좌석 등급을 바꿀 수 없다 | 116 | **아니오** | ○ 예약 항공편들의 날짜별 상태가 `flying`/`landed`인지 |
| M6 | basic economy를 포함해 모든 예약은 항공편을 그대로 두고 좌석 등급만 바꿀 수 있다 | 117 | 해당 없음 (허용 규칙) | M2와 함께 써야 함: 등급만 바뀌고 항공편이 같으면 basic economy도 허용 |
| M7 | 좌석 등급은 모든 구간에서 같아야 한다. 한 구간만 바꿀 수 없다 | 118 | 구조 (`cabin` 인자가 하나) | 불필요 |
| M8 | 등급 변경 차액은 더 비싸면 결제, 더 싸면 환불 | 119-120 | 도구가 계산 (`tools.py:745-753`) | 불필요 |
| M9 | 항공편을 바꾸면 결제/환불 수단은 프로필에 있는 기프트카드 또는 신용카드 하나 | 131 | 예 (`tools.py:228-236`: 프로필에 없음, 바우처, 기프트카드 잔액 부족을 거부) | 불필요 |

#### 수하물 변경 (`update_reservation_baggages`)

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| G1 | 수하물은 추가만 가능하고 뺄 수 없다 | 123 | **아니오**. 넘어온 값으로 덮어쓴다 (`tools.py:659-660`) | ○ 새 `total_baggages >= 기존 값` |
| G2 | 무료 수하물 개수 (B8과 같은 표) | 83-95 | **아니오**. 추가 요금은 `nonfree_baggages` 증가분으로만 계산 (`tools.py:649-651`) | ○ 예약 소유자의 회원 등급과 예약 `cabin`으로 무료 개수 계산 |
| G3 | 결제 수단 조건 (M9와 같은 함수) | 131 (항공편 변경 조항이지만 도구는 같은 검사를 적용) | 예 (`tools.py:654` → `:228-236`) | 불필요 |

참고: 도구 설명문은 `certificate_…`를 결제 수단 예로 들지만(`tools.py:633`), 실제로는 바우처를 거부한다(`:231-232`). 에이전트가 이 설명을 믿고 바우처로 시도했다가 실패할 수 있다.

#### 보험 변경

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| I1 | 예약 후에는 보험을 추가할 수 없다 | 124 | 구조 (보험을 바꾸는 도구가 없음) | 불필요 |

#### 탑승객 변경 (`update_reservation_passengers`)

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| P1 | 탑승객 정보는 바꿀 수 있지만 인원수는 바꿀 수 없다 | 127-128 | 예 (`tools.py:785-786`) | 불필요 |

#### 취소 (`cancel_reservation`)

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| X1 | 사용자 ID와 예약 번호를 받아야 한다 | 135-137 | 아니오 | △ |
| X2 | 취소 사유를 받아야 한다 (계획 변경, 항공사 결항, 기타) | 139 | 아니오 | △ |
| X3 | 이미 비행한 구간이 있으면 취소할 수 없고 상담원에게 넘겨야 한다 | 141 | **아니오** | ○ 예약 항공편 상태 |
| X4 | 다음 중 하나라도 참일 때만 취소 가능: (a) 예약 후 24시간 이내 (b) 항공사가 결항시킨 항공편 (c) business 예약 (d) 보험이 있고 사유가 보험 적용 대상 | 143-147 | **아니오** (원문 149줄이 "API가 검사하지 않는다"고 명시). 도구는 어떤 검사도 하지 않으며, 이미 취소된 예약도 다시 취소한다 (`tools.py:418-434`) | (a)(b)(c)는 ○: `created_at`과 현재 시각 `2024-05-15T15:00:00`(원문 3줄, `tools.py:159`), 항공편 상태 `cancelled`, `cabin`. (d)는 △: 보험 유무는 ○이지만 사유(건강, 날씨)는 대화에 있음 |

#### 보상 (`send_certificate`)

| # | 규칙 | 원문 | 도구가 막는가 | 결정적 검사 |
| --- | --- | --- | --- | --- |
| K1 | 사용자가 명시적으로 요청하지 않으면 먼저 보상을 제안하지 않는다 | 155 | 아니오 | △ |
| K2 | 보상 대상은 silver/gold 회원이거나 보험이 있거나 business 이용자뿐. regular 회원이면서 보험 없고 (basic) economy면 보상하지 않는다 | 157, 161 | **아니오** | △에서 ○ 회원 등급은 ○. 보험과 좌석 등급은 "어느 예약에 대한 보상인가"에 달렸는데 `send_certificate`에는 예약 번호 인자가 없다 |
| K3 | 보상 전에 사실을 확인한다 | 159 | 아니오 | △ 대화 기록에 해당 예약/항공편 조회가 있었는지는 ○ |
| K4 | 결항 불만: 탑승객 수 × 100달러 | 163 | **아니오** (금액 제한 없음) | ○ 예약이 특정되면 금액 비교 가능 |
| K5 | 지연 불만이고 변경/취소를 원하는 경우: 변경/취소를 먼저 처리한 뒤 탑승객 수 × 50달러 | 165 | **아니오** | ○ 같은 대화에서 해당 예약의 변경/취소 호출이 먼저 성공했는지, 금액 |
| K6 | 위 두 경우 외의 이유로 보상하지 않는다 | 167 | 아니오 | △ |

#### 쓰기와 무관하지만 참고할 규칙

- 도구나 사용자가 주지 않은 정보, 주관적 추천을 말하지 않는다 (원문 9).
- 처리 범위 밖의 요청일 때만 상담원 연결: `transfer_to_human_agents` 호출 후 정해진 문장을 보낸다 (원문 15).

### 정리: 도구가 막지 않으면서 결정적으로 검사할 수 있는 규칙

게이트 후보의 출발점이다. 확정은 개발 집합 실패 기록을 본 뒤 `docs/failure-taxonomy.md`에서 한다.

| 규칙 | 원문 | 대상 도구 |
| --- | --- | --- |
| B3 탑승객 최대 5명 | 73 | `book_reservation` |
| B6 결제 수단 개수 제한 | 78 | `book_reservation` |
| B8 / G2 무료 수하물 계산 | 83-95 | `book_reservation`, `update_reservation_baggages` |
| G1 수하물 감소 금지 | 123 | `update_reservation_baggages` |
| M2 basic economy 항공편 변경 금지 | 110 | `update_reservation_flights` |
| M3 출발지/도착지/여정 유형 유지 | 111 | `update_reservation_flights` |
| M5 비행한 구간이 있으면 등급 변경 금지 | 116 | `update_reservation_flights` |
| X3 비행한 구간이 있으면 취소 금지 | 141 | `cancel_reservation` |
| X4 취소 가능 조건 (사유가 필요한 (d)는 판정 불가 시 허용) | 143-149 | `cancel_reservation` |

원문이 모호한 C1(7줄)과 대화 기록이 필요한 규칙(B1, B4, B9, B10, M1, X1, X2, X4(d), `send_certificate`의 K1-K6 전체)은 게이트 대상에서 뺐다. 이유는 `docs/limitations.md`에 있다. B8/G2와 M3은 원문 해석이 걸리는 지점이 있어 같은 문서 4절에 적었다.

### 정책에 문장이 있지만 도구가 이미 막는 규칙 (게이트를 만들지 않음, 2026-12-18)

도구가 스스로 오류를 내는 규칙은 게이트를 만들지 않는다. 위반 호출은 도구 오류로 끝나 DB가 바뀌지 않고, 에이전트는 도구의 오류 문장을 받는다. 줄 번호는 `src/tau2/domains/airline/tools.py`(커밋 `c93a161`).

| 규칙 | 정책 원문 | 대상 도구 | 도구가 막는 곳 |
| --- | --- | --- | --- |
| B5 예약은 `available` 항공편만, 좌석이 있어야 함 | 41-43 | `book_reservation` | 321-324 (상태가 available이 아니면 오류), 326-327 (좌석 부족) |
| B7 결제 수단은 프로필에 있어야 함 | 80 | `book_reservation` | 353-354 (프로필에 없음). 잔액 357-361, 합계 363-367도 검사 |
| M9 항공편 변경의 결제 수단: 프로필의 기프트카드나 신용카드 하나 (바우처 불가) | 131 | `update_reservation_flights` (751), `update_reservation_baggages` (654) | `_payment_for_update` 228-229 (프로필에 없음), 231-232 (바우처 거부), 233-236 (기프트카드 잔액) |
| P1 탑승객 수 변경 불가 | 127-128 | `update_reservation_passengers` | 785-786 (인원수가 다르면 오류) |
| B2/M7 모든 구간의 좌석 등급이 같아야 함 | 70, 75, 118 | `book_reservation`, `update_reservation_flights` | 구조: `cabin` 인자가 하나뿐이다 |
| M9 결제 수단은 하나 | 131 | `update_reservation_flights`, `update_reservation_baggages` | 구조: `payment_id` 인자가 하나뿐이다 |
| I1 예약 후 보험 추가 불가 | 124 | (없음) | 구조: 보험을 바꾸는 도구가 없다 |

### 도구 코드에서 본 기타 사항

- `cancel_reservation`은 좌석을 되돌리지 않는다 (`tools.py:433`, 원본에 경고 로그가 있음).
- `update_reservation_flights`는 기존 구간을 "유지"로 인정하는 조건에 좌석 등급이 같을 것을 포함한다 (`tools.py:710`). 등급을 바꾸면 모든 구간이 현재 가격으로 다시 계산된다.
- `search_onestop_flight`는 다음 날 계산을 `2024-05-{일+1}` 문자열로 만든다 (`tools.py:542-546`). 한 자리 날짜는 `2024-05-6`처럼 0이 빠지고, 5월 31일에서는 `2024-05-32`가 된다. 이런 경우 두 번째 구간이 검색되지 않을 수 있다. 게이트와는 무관하지만 실패 원인을 분류할 때 참고한다.

## 3. 검토한 대안

| 대안 | 장점 | 단점 | 결론 |
| --- | --- | --- | --- |
| 프롬프트에 규칙 명시 | | | 비교 조건 B (프롬프트 강화) |
| 호출 전 자기점검 | | | 범위에서 뺌 (2026-12-17 계획 변경) |
| LLM이 판정하는 가드 | | | 만들지 않음 |
| 결정적 게이트 | | | 채택 |

## 4. 구성

게이트 라이브러리 하나를 세 곳에서 쓴다. 판정 로직은 라이브러리에만 있다.

| 구성 요소 | 위치 | 라이브러리 사용 방식 | 용도 | 일정 |
| --- | --- | --- | --- | --- |
| LangGraph 에이전트 루프 | `src/agents/` | 직접 import | 측정 (조건 A-E) | 뼈대 4-7일차, 흐름 완성 12-17일차 |
| 가드 서버 | `src/server/` | FastAPI가 감쌈 | 게이트 판정 API, 승인 대기열, 실행 기록 저장/조회 (SQLite, Docker) | 뼈대 4-7일차, 완성 25-27일차 |
| MCP 프록시 | `src/proxy/` | 프록시가 감쌈 | MCP 도구 호출 가로채기 | 뼈대 4-7일차, 완성 25-27일차 |

- 측정은 서버를 거치지 않는다. 네트워크와 서버 상태가 측정 결과에 끼어들지 않게 하기 위해서다.
- 서버와 프록시 시연은 저장된 실행 기록을 재생해서 한다. 모델을 새로 부르지 않으므로 비용이 들지 않고 결과가 매번 같다.

### LangGraph 에이전트 루프 (2026-12-18 승인)

#### 왜 LangGraph인가

측정용 루프와 시연용(가드 서버, 승인 대기열) 루프가 같은 그래프 정의를 쓰게 하려고 LangGraph를 쓴다. 두 루프는 "모델 호출 → 가드 → 재계획" 흐름이 같고, 시연용에만 사람 승인을 위해 실행을 멈췄다가 나중에 이어 가는 단계가 더 있다. LangGraph는 `interrupt()`와 체크포인터로 그래프를 중간에 멈추고 `Command(resume=...)`로 이어 가는 기능을 기본으로 갖고 있어서, 이 중단과 재개를 직접 만들지 않아도 된다. 측정용은 같은 정의에서 승인 경로와 체크포인터를 빼고 만들므로, 시연에서 보여 주는 흐름과 측정한 흐름이 코드상 같다. LangGraph는 LangChain 없이 쓸 수 있어서(공식 문서) 모델 호출은 τ²-bench 내장 에이전트와 같은 함수(`tau2.utils.llm_utils.generate`)를 그대로 쓴다. 확인한 버전: langgraph 1.3.4 (2026-12-16, Python 3.11 이상).

#### 그래프

τ²-bench가 `generate_next_message`를 한 번 부를 때마다 그래프를 한 번 실행한다.

```
START → call_model → guard ─┬─ 도구 호출 없음 / 차단 없음 / 기록 모드 ─────→ emit → END
              ▲             ├─ 승인 필요 (시연용만) → approval ─┬─ 승인 → emit
              │             │                                   └─ 거절 → replan
              │             └─ 차단 (차단 모드) ─────────────────────→ replan
              │                                                          │
              └──────────── 이번 턴 재계획 R회 이하 ─────────────────────┤
                            R회 초과 → call_model_no_tools → emit ───────┘
```

- `call_model`: `tau2.utils.llm_utils.generate`, 내장 에이전트와 같은 시스템 프롬프트. 호출마다 usage와 cost를 쌓는다.
- `guard`: 응답의 도구 호출마다 게이트 등록기로 판정하고 판정 기록을 남긴다. 쓰기 호출만 검사한다.
- `replan`: 차단된 응답과 도구 결과 자리의 차단 문장(C/D/E)을 내부 기록에 넣는다. 이번 턴의 재계획이 R회 이하면 `call_model`로, 넘으면 `call_model_no_tools`로 간다. 따라서 한 턴의 모델 호출은 최대 R+2번(R=3이면 5번)이다.
- `call_model_no_tools`: 한 턴의 재계획이 R회에 닿으면 도구 없이 한 번 더 불러 모델이 사용자에게 직접 말하게 한다. 고정 문장을 넣거나 마지막 호출을 통과시키지 않는다.
- `emit`: 마지막 응답을 τ²-bench 메시지로 바꾸고 이 턴의 모든 모델 호출의 usage와 cost를 합산해 넣는다. 도구 실행은 τ²-bench 실행기가 한다. 실제로 도구를 실행하는 노드는 MCP 프록시와 시연용 경로에만 있다.
- `approval`: 시연용만. 측정용 그래프에는 이 노드로 가는 간선이 없고 체크포인터도 없다. 테스트로 확인한다.
- 무한 루프 방지로 `recursion_limit`을 R에 맞춰 작게 둔다. 걸리면 버그로 보고 `NonRetryableError`로 감싼다.

#### 결정 사항

| 항목 | 결정 |
| --- | --- |
| 상태 읽기 | 에이전트가 받은 읽기 도구를 메시지 없이 직접 호출하고, 결과를 바꿀 수 없는 자료형으로 복사한다 (`ToolBackedAirlineState`). 근거: 에이전트의 도구는 실행기와 같은 DB를 본다 (쓰기 뒤 읽기가 새 값을 봄, 읽어도 DB 해시가 그대로임을 확인). 읽기 도구는 DB 객체 자체를 돌려주므로 복사가 필수다. "not found"(`ValueError`)는 없음(`None`), 그 밖의 실패는 `StateUnavailable`. MCP 프록시는 같은 이름의 읽기 도구를 MCP로 불러 같은 구현을 쓴다. 대안(도구 안의 DB 직접 읽기, 대화 기록에서 짐작, 초기 DB와 쓰기 재현)은 τ²-bench 내부에 더 묶이거나, 비결정적이거나, 도구 로직을 다시 만들어야 해서 뺐다. |
| 차단 메시지 위치 | 차단된 호출의 도구 결과 자리. 에이전트의 내부 기록에만 두고 다음 턴에도 남긴다. 한 응답의 호출 중 하나라도 막히면 응답 전체를 넘기지 않고, 막히지 않은 호출의 결과 자리에는 "Not executed because another call in the same message was blocked."를 넣는다. 이렇게 함께 막힌 경우의 수를 기록한다. τ²-bench 대화 기록에는 차단된 시도가 남지 않으므로 판정 기록과, 넘기는 메시지의 `raw_data`(키 `tool_call_guard`)에 남긴다. `raw_data`가 결과 파일에 저장되는지는 로컬 실행에서 확인한다. |
| 토큰과 비용 | 한 턴의 모든 모델 호출을 합산해 넘기는 메시지의 `usage`/`cost`에 넣는다. 호출별 내역은 `raw_data`에 둔다. |
| 단계 한도 | `max_steps` 200 (τ²-bench 기본값), 모든 조건 같음. 차단과 재계획은 한 턴 안에서 일어나 τ²-bench 단계를 쓰지 않는다. 기준선(조건 A) 뒤에 한도에 걸린 시행 비율을 보고 다시 판단하고, 바꾸면 모든 조건에 같게 적용한다. |
| 재계획 한도 R | 3, 모든 조건 같음. 초과 시 도구 없이 한 번 더 호출. R에 닿은 횟수를 조건별로 결과표에 넣는다. `pre-test-freeze` 때 고정한다. |
| 사용자 시뮬레이터 | Haiku 5.5(`claude-haiku-5-5`)를 기본으로 구현하되 확정은 미룬다. 첫 유료 실행에서 같은 개발 과제 5개를 Haiku 5.5와 Sonnet 5.5 시뮬레이터로 각각 돌려 시행당 비용과 시뮬레이터가 시나리오를 벗어난 횟수를 비교하고, 그 자료로 사용자가 정한다. `pre-test-freeze` 때 고정한다. 가격(2026-12-18 공식 가격표, 100만 토큰당): Haiku 5.5 입력 $0.10 / 출력 $0.50 (프롬프트 10만 토큰 이하), Sonnet 5.5 입력 $2 / 출력 $10. |
| 사람 승인 | 측정용 그래프에는 승인 경로가 없다. 시연용만 체크포인터와 `thread_id`를 붙여 `interrupt()`로 멈추고 `Command(resume=승인/거절)`로 이어 간다. 어떤 판정을 승인으로 보낼지는 25-27일차에 정한다. |
| τ²-bench 연결 | `src/agents/tau2_agent.py`가 `registry.register_agent_factory()`로 `tcg_langgraph`를 등록한다. 실행은 `python -m eval.run_tau2 --condition <A-E> -- <tau2 run 인자>`. 이 스크립트가 인자를 확인하고(substring 채점, train 분할, 시험 과제 거부, `--save-to` 필수, 이어서 실행 금지, `--workers` 금지), 등록 후 `tau2.cli.main()`을 그대로 부른다. τ²-bench 원본은 고치지 않는다. 시뮬레이션은 스레드로 돌므로 같은 프로세스의 등록이 보인다. 조건 B는 프롬프트를 정한 뒤(12-17일차) 연다. |
| 동시 실행 | τ²-bench가 시행을 동시에 돌리므로 판정 기록 파일에 여러 스레드가 쓴다. 파일마다 하나인 잠금으로 처리한다 (7절 "판정 기록"). |
| 시뮬레이션 ID | 에이전트 객체마다 고유 `sim_id`를 만들어 판정 기록의 모든 줄과 넘기는 메시지의 `raw_data`에 넣는다. τ²-bench는 시행 번호를 에이전트에게 주지 않고, API 장애로 재시도할 때 에이전트를 새로 만든다. 요약(`eval/guard_stats.py`)은 결과 파일에 남은 시뮬레이션의 `sim_id`와 일치하는 판정 기록만 집계하고, 끊긴 시도의 기록 수는 따로 보고한다. 시행 번호는 결과 파일에서 `sim_id`로 찾는다. |
| 모델 호출 경계 | 그래프는 모델 호출 함수에서 난 예외를 모두 모델 장애로 보고 τ²-bench 재시도에 맡긴다. 그래서 모델 호출 함수(`GuardedLangGraphAgent.call_model`)에는 `generate` 호출만 두고, 메시지 조립(`messages_for_model`), 입력 처리, 결과 확인은 그 밖에 둔다. 그 밖의 버그는 `NonRetryableError`가 된다. |
| 도구 없는 호출 | 재계획 한도를 넘었을 때의 호출도 `tools`는 그대로 보내고 `tool_choice="none"`만 바꾼다. Claude 문서가 한 요청에서 도구를 끄는 방법으로 권하고(preserved thinking), 도구 정의와 시스템 프롬프트 캐시도 유지된다. 그래도 모델이 도구 호출을 돌려주면(LiteLLM은 Ollama 요청에서 `tool_choice`를 뺀다) 실행을 멈추지 않고 도구 호출을 떼어 낸다. 글이 있으면 그 글을, 없으면 고정 문장을 넘기고 `raw_data`에 `no_tools_violation`을 남긴다 (`docs/limitations.md` 5절). |
| 커밋하지 않은 변경 | 커밋하지 않은 변경(추적되는 파일의 변경, 그리고 `src/`와 `eval/` 아래의 추적되지 않는 `.py`)이 있거나 git 상태를 확인할 수 없으면 실행을 거부한다. `--dry-run`과 `--allow-dirty`는 예외이고, `--allow-dirty`를 썼는지는 실행 설정 파일에 남는다. 측정에는 쓰지 않는다. |
| 배선 확인 실행 | `--wiring-check`를 주면 게이트를 붙이지 않고도 배선 확인 실행으로 표시한다. 배선 확인용 게이트는 `eval/wiring_gates.py`에 두고 `ALL_GATES`와 게이트 라이브러리에 넣지 않는다. `--wiring-gate`로만 붙고, 실행 이름은 `wiring_`으로 시작해야 하며, 실행 설정 파일에 `wiring_check`가 남는다. 요약 코드는 두 겹으로 막는다: (1) 실행 설정 파일의 `wiring_check`나 `wiring_` 게이트, (2) 판정 기록에 `ALL_GATES` 밖의 게이트. 그리고 판정 기록의 `gate_set_fingerprint`가 하나이고 실행 설정 파일의 값과 같아야 한다. `--wiring-check`로 읽으면 `measurement: false`로 화면에만 출력한다. |
| τ²-bench 커밋과 원본 | 고정 커밋은 `eval/tau2_version.py`의 `TAU2_COMMIT` 한 곳에 둔다. 결과 파일의 `info.git_commit`은 실행한 폴더의 커밋이라 믿지 않는다. 실행 스크립트는 `external/tau2-bench`의 커밋과 추적되는 파일의 변경 여부를 읽어 실행 설정 파일에 적고(`tau2_commit`, `tau2_dirty`), 고정 커밋이 아니거나 변경이 있으면 실행을 거부한다(변경 검사는 `--dry-run` 예외). τ²-bench 원본을 고치지 않는다는 규칙을 코드로 확인한다. 요약은 실행 설정 파일의 `tau2_commit`을 쓰고, 고정 커밋이 아니면 거부한다. |
| 내장 에이전트 실행과 요약의 에이전트 구분 | 내장 에이전트(`llm_agent`, 조건 `tau2_llm_agent`)도 `eval.run_tau2 --builtin-agent`로 실행한다. 같은 인자 검사와 실행 설정 파일이 붙고, 게이트와 판정 기록은 없다. 요약 코드는 모든 실행에 실행 설정 파일을 요구한다. 에이전트는 결과 파일의 에이전트 이름(`info.agent_info.implementation`)으로 구분하고, 실행 설정 파일의 에이전트·조건과 맞아야 한다. 우리 에이전트(`tcg_langgraph`)는 판정 기록도 필요하다. 판정 기록 파일은 실행 시작 때 빈 파일로 만든다. |
| 일반 계층과 도메인 | 가드 라이브러리 최상위(`core`, `feedback`, `log`, `service`), 에이전트 루프(`agents/graph.py`), 프록시 본체(`proxy/proxy.py`, `bridge.py`), 서버(`server/app.py`, `store.py`)는 `tool_call_guard.airline`과 τ²-bench를 import하지 않는다 (`tests/test_layering.py`가 정적 검사와 실행 검사로 고정). 도메인에 묶인 것은 주입한다: 상태 조회 기록(`record_reads`, 항공은 `record_airline_reads`), 메시지 자료형에 묶인 네 함수(`MessageAdapter`, τ²-bench용은 `agents/tau2_messages.py`), 항공 프록시 조립(`proxy/airline.py`). 그래프의 버그는 `LoopBugError`로 나가고 τ²-bench 연결 코드가 `NonRetryableError`로 감싼다 (오류 경로 표: `tests/test_error_paths.py`). |
| 조건 B (프롬프트 강화) | 조건 A와 같고, 시스템 프롬프트 끝(`</policy>` 뒤)에 정책 원문 인용을 붙인다 (`ConditionSpec.prompt_addendum`, `src/agents/policy_reminders.py`). 인용 줄은 `ALL_GATES`의 `rule_refs`와 고정 목록(42-43줄은 취소와 항공편 변경 묶음, 113줄은 항공편 변경 묶음, 149줄은 취소 묶음)이고, 도구별로 묶어 정책 순서로 둔다. 실행 설정 파일에 덧붙인 글의 해시(`prompt_addendum_sha256`)를 남긴다. A와 다른 것이 프롬프트뿐임은 `tests/test_condition_b.py`가 확인한다. |
| 코드 해시와 비교 | 조건 간 비교는 같은 코드 해시(`measured_code_sha256`)로 돌린 실행끼리만 한다. 해시는 `src/tool_call_guard`와 `src/agents`의 `.py` 전체(정렬한 경로, LF 줄바꿈)로 계산해 실행 설정 파일과 요약에 남기고, `eval/compare_runs.py`의 `check_comparable`이 해시, 게이트 묶음 지문, τ²-bench 커밋, 모델 설정, `max_steps`, `max_replans`, `seed`, `num_trials`, 과제 목록(순서 무시) 중 하나라도 다르거나 없으면 비교를 거부한다. 내장 에이전트 참고값과 조건 A는 느슨한 검사 `check_reference_comparable`로 비교한다 (우리 코드 해시, 게이트 지문, `max_replans`를 보지 않는다). 게이트 버전은 사람이 읽는 표시다. |
| 실행 설정 파일 | 실행마다 `<결과 폴더>/tool_call_guard/run_settings.json`에 저장한다: 조건, 모드, 응답 수준, 에이전트·시뮬레이터 모델과 인자, R, `max_steps`, 시행 수, seed, 과제 ID, 채점기, 상태 읽기 실패 정책, 게이트 목록과 묶음 지문, 우리 커밋과 커밋하지 않은 변경 여부, τ²-bench 커밋, langgraph 버전, tau2 인자 전체. 판정 기록은 같은 폴더의 `decisions.jsonl`. |

#### 구현 단계 (단계마다 PR)

1. `langgraph` 의존성과 `ToolBackedAirlineState` (τ²-bench 환경에서 쓰기 뒤 읽기, DB 해시 불변 테스트).
2. 그래프: 노드, 라우팅, 재계획 한도, 비용 합산. 가짜 모델로 허용·차단·재계획·한도 초과·함께 막힘 테스트. 판정 기록 동시 쓰기 처리.
3. τ²-bench 등록, 실행 스크립트, 실행 설정 파일. `--dry-run` 확인.
4. 로컬 모델로 개발 과제 2개 조건 A, 테스트용 게이트를 켠 조건 E 1개. 토큰·비용 형식, `raw_data` 저장, 판정 기록 확인.

## 5. 게이트 인터페이스

8번 작업 설계 (2026-12-18 승인). 라이브러리(`src/tool_call_guard/`)는 τ²-bench에 의존하지 않는다. 서버와 프록시가 τ²-bench 없이 같은 라이브러리를 쓰기 위해서다. τ²-bench 자료형과 우리 자료형의 변환은 9번 루프가 한다.

- **판정 결과**: 게이트 하나가 호출 하나에 대해 `gate_id`, 결과(허용 / 차단 / 판정 불가), `rule_refs`(정책 원문 줄), 차단 이유, 수정 힌트, 판정에 쓴 데이터 값(`facts`), 판정 불가 사유를 돌려준다. 차단에는 이유와 힌트가, 판정 불가에는 사유가 반드시 있어야 하며 없으면 만들 때 오류가 난다.
- **종합 판정**: 등록기가 호출에 해당하는 게이트를 `gate_id` 순으로 모두 돌린다. 하나라도 차단이면 차단, 판정 불가는 허용하고 기록한다. 같은 호출과 같은 데이터에는 항상 같은 판정이다.
- **게이트**: `gate_id`, 검사할 쓰기 도구 이름, `rule_refs`, `check(호출, 상태 읽기) -> 결과`. 쓰기 도구에만 등록할 수 있고, 읽기 호출은 게이트를 거치지 않는다.
- **예외**: 게이트의 예외는 버그로 보고 그대로 올려 보내 실행을 중단한다 (2026-12-18 결정). 상태 읽기 실패(`StateUnavailable`)는 등록기를 만들 때 고르는 `StateFailurePolicy`를 따른다 (6절).
- **상태 읽기 인터페이스 (읽기 전용)**: `get_user`, `get_reservation`, `get_flight_status`, `now`. 쓰기 메서드가 없고, 돌려주는 값은 바꿀 수 없는 우리 자료형이다. 메서드마다 항공 도메인의 읽기 도구(`get_user_details`, `get_reservation_details`, `get_flight_status`)가 대응하므로 측정용 루프와 MCP 프록시가 같은 인터페이스를 구현할 수 있다. 구현체는 호출 사이에 값을 기억하지 않는다. 실제 구현은 9번에서 정한다.
- **수정 힌트의 출처**: 정책 문서와 게이트가 조회한 데이터만. 과제 정답이나 기대 행동을 참고하지 않는다.
- **조건별 동작**: A·B는 기록 모드(게이트는 돌고 기록하지만 막지 않는다), C·D·E는 차단 모드.

## 6. 판정할 수 없을 때의 동작

(기본은 허용 후 기록. 그렇게 정한 이유.)

- 판정 불가는 출처를 둘로 나눠 기록한다 (`undecidable_source`).
  - `gate`: 게이트가 스스로 판정 불가를 냈다 (정책이 모호함, 필요한 항목이 없음 등). 어느 모드에서나 허용하고 기록한다.
  - `state_unavailable`: 상태 읽기가 실패했다.
- 상태 읽기 실패의 처리는 등록기를 만들 때 반드시 고른다 (`StateFailurePolicy`, 기본값 없음). 2026-12-18 결정.
  - 측정용 루프 (`RAISE`): 버그로 보고 실행을 중단한다 (`StateReadFailure`, `GateBugError`의 한 종류). τ²-bench 안에서는 읽기가 같은 프로세스에서 일어나므로 실패할 이유가 없고, 실패하면 우리 버그다. 허용으로 넘기면 "게이트 효과 없음"이 조용히 기록된다.
  - 가드 서버와 MCP 프록시 (`UNDECIDABLE`): 원격 읽기는 실패할 수 있으므로 판정 불가로 허용하고 기록한다.
- 게이트는 `StateUnavailable`을 잡지 않는다. 등록기는 게이트에 넘기는 상태 읽기를 감싸 이 예외가 났는지 지켜본다. 게이트가 잡아 삼키고 결과를 돌려주면 어느 모드에서나 `GateBugError`로 멈춘다. 게이트가 `state_unavailable` 출처를 직접 붙여도 멈춘다.
- 게이트 코드의 다른 예외는 버그이므로 어느 모드에서나 실행을 중단한다.
- 가드 서버와 MCP 프록시 (판정 서비스 `tool_call_guard.service.GuardService`, 2026-12-18 뼈대): 두 실패를 설정으로 따로 다루고, **기본값이 다르다.**
  - 판정 불가 (`on_undecidable`, 기본 `allow`): 상태 읽기 실패와 게이트 스스로의 판정 불가. 허용하고 기록한다. `needs_approval`이면 사람 승인 대기열로 보낸다.
  - 게이트 예외 (`on_gate_error`, 기본 `fail_closed`): 막고 `guard_errors` 표에 남긴다. `fail_open`이면 허용하고 남긴다. 에이전트에게는 내부 오류 내용 없이 고정 문장만 보낸다.
  - **기본값이 다른 이유.** 판정 불가는 "판정에 필요한 사실을 이번에 얻지 못함"이다. 원격 데이터 소스가 잠깐 응답하지 않는 것은 정상 운영에서도 생기고, 그때마다 모든 쓰기를 막으면 서비스 전체가 멈춘다. 판정 불가는 출처와 함께 기록되므로 나중에 몇 번이었는지 셀 수 있고, 불안하면 `needs_approval`로 사람에게 넘긴다. 게이트 예외는 우리 코드의 버그다. 버그가 어떤 입력에서 나는지 모르므로, 허용하면 정책을 어기는 쓰기가 그 버그를 통해 조용히 지나갈 수 있다. 그래서 막고 운영자가 보게 한다.
  - 측정에는 이 설정을 쓰지 않는다. 측정 루프는 `GuardService`를 쓰지 않고 위의 측정용 규칙(`RAISE`, 게이트 예외는 실행 중단)을 따른다.

## 7. 차단 응답의 세 단계

같은 종합 판정에서 에이전트에게 보이는 문장만 조건별로 다르게 만든다. 문장은 영어로 쓴다.

| 조건 | 수준 | 내용 |
| --- | --- | --- |
| C | 차단만 | 차단되어 실행되지 않았다는 고정 문장. `gate_id`도 넣지 않는다 (이름이 이유를 드러내므로). |
| D | 차단과 이유 | 위 + 차단한 게이트마다 이유 |
| E | 차단과 이유와 수정 힌트 | 위 + 차단한 게이트마다 수정 힌트 |

(각 단계의 실제 응답 예시는 게이트를 완성한 뒤 채운다. 대화의 어디에 넣는지는 9번 설계에서 정한다.)

### 판정 기록

검사한 쓰기 호출마다 한 줄(JSON Lines). 서버도 같은 형식을 SQLite에 저장한다.

- 실행 맥락: `run_name`, `condition`, 모드(기록 / 차단), `task_id`, `sim_id`, 턴 번호, 시도 번호(`attempt`, 그 턴에서 몇 번째 재계획 뒤의 응답인가, 첫 응답은 0), `call_id`, 시각
- 호출: 도구 이름, 인자 전체, **호출 지문**(도구 이름과 인자를 정규화한 해시). 같은 호출이 반복 차단된 횟수를 세는 데 쓴다.
- 게이트별 결과: `gate_id`, 결과, `rule_refs`, 이유, 힌트, `facts`, 판정 불가 사유와 출처(`undecidable_source`)
- 상태 조회: 어떤 메서드를 어떤 키로 불렀고 값이 있었는지
- 종합: 차단 여부(기록 모드에서는 "차단했을 것인가"), 차단한 게이트 목록, 에이전트에게 실제로 보낸 차단 문장 전체 (허용·기록 모드면 없음)
- 버전: 우리 git 커밋, 게이트 묶음 지문(정렬한 게이트 ID와 버전의 해시)

이 기록에서 시행별 차단 횟수와, 같은 호출(같은 지문)이 반복 차단된 횟수를 집계한다.

- `sim_id`: 에이전트 객체마다 만드는 ID. 시행 번호 대신 기록을 묶는다 (4절 결정 사항 "시뮬레이션 ID").
- `withheld`: 허용 판정이지만 같은 응답의 다른 호출이 막혀 실행되지 않은 호출. 차단 모드에서만 생긴다. 한 응답의 쓰기 호출은 각각 아무것도 실행되기 전의 상태로 판정한다 (`docs/limitations.md` 5절).

동시 쓰기: τ²-bench는 시행을 여러 스레드에서 동시에 돌린다. 판정 기록은 파일마다 하나인 잠금 안에서 한 줄씩 통째로 쓴다. 잠금 없이 32개 스레드가 300줄씩 쓰면 Windows에서 9,600줄 중 8,638줄만 남았다 (2026-12-18 확인). 테스트가 이 규모로 확인한다.

## 8. 측정

조건 다섯 개: A 기본, B 프롬프트 강화, C 게이트 차단만, D 차단과 이유, E 차단과 이유와 수정 힌트. 자기점검 조건은 뺐다.

- 조건 A는 우리 LangGraph 루프에서 게이트만 끈 것이다. 모든 조건이 같은 루프를 쓰므로 조건 간 차이는 프롬프트와 게이트에서만 나온다.
- τ²-bench 내장 에이전트(`llm_agent`)는 비교 조건이 아니다. 우리 루프가 τ²-bench와 제대로 연결됐는지 확인하는 참고값으로, 개발 집합에서 한 번 돌려 조건 A와 함께 기록한다.

### 점수와 집계

- 원자료: 시행마다 최종 점수, DB 점수, 소통 점수를 따로 저장한다 (`reward_info.reward_breakdown`).
- 중간에 멈춘 시행: 단계 한도 등으로 중간에 끝나면 τ²-bench는 `reward`를 0으로 두고 `reward_breakdown`을 비운다. 원자료에는 0을 채우지 않고 **"채점 안 됨"**으로 표시한다.
- 통과율 집계: "채점 안 됨" 시행은 최종 점수와 DB 점수 모두 **실패**로 계산한다. 분모는 전체 시행 수다.
- 결과표: 조건별 최종 점수 통과율, DB 점수 통과율과 함께 **중간에 멈춘 시행 수**를 따로 적는다. 게이트가 재계획을 늘려 단계 한도에 더 자주 걸리는지 이 열로 드러난다.

### 오류로 끝난 시행과 재시도

**τ²-bench가 오류를 분류하는 방식** (경로는 `external/tau2-bench/src/tau2/` 기준, 커밋 `c93a161`):

- 재시도는 두 겹이다.
  1. 모델 호출 단위: LiteLLM에 `num_retries=3`을 넘긴다 (`utils/llm_utils.py:650-651`, `config.py:70`). 같은 대화 안에서 그 호출만 다시 보낸다.
  2. 시행 단위: `run_with_retry`가 시뮬레이션 전체를 처음부터 다시 돌린다 (`runner/progress.py`, `runner/batch.py:672-684`, 기본 `max_retries=3`). **`Exception`이면 종류를 가리지 않고 재시도한다.** 모두 실패하면 메시지가 빈 시행을 만들어 `termination_reason=infrastructure_error`로 기록하고, `info`에 `error`, `error_type`, `error_traceback`, `failed_after_attempts`를 남긴다.
- 재시도에서 빠지는 예외는 `NonRetryableError`(`utils/errors.py:4`) 하나다. 이 예외가 나면 재시도 없이 **실행 전체가 멈춘다** (`runner/batch.py:1155-1159`). 이미 끝난 시행은 저장돼 있다.
- 오케스트레이터는 에이전트의 예외를 잡지 않는다 (`orchestrator/orchestrator.py:274-306`). `agent_error`는 빈 메시지나 본문과 도구 호출이 섞인 메시지 같은 통신 규칙 위반에만 붙는다 (`:700-713`). 도구 자체의 오류(`ValueError`)는 도구 응답 메시지로 에이전트에게 돌아가고, 많이 쌓이면 `too_many_errors`가 된다.
- 결론: **우리 에이전트 코드(게이트, 그래프 로직)에서 난 버그도 그대로 두면 시행 전체가 최대 3번 다시 돌고, 끝내 `infrastructure_error`로 기록된다.** API 장애와 구별되지 않는다.
- 재시도 기록이 결과 파일에 남지 않는다. 콘솔의 "Retry n/m for task X: 원인" 출력뿐이다 (시행 번호가 없고 원인 문장이 줄바꿈으로 잘린다). "failed (attempt n/m)" 줄은 WARNING이라 콘솔 로그에 찍히지 않는다 (2026-12-21 총연습에서 확인). 실패한 시도의 메시지와 토큰·비용도 결과 파일에서 사라진다.
- **빈 응답도 시행째 재시도된다** (2026-12-21 총연습에서 확인). 모델이 내용도 도구 호출도 없는 응답을 내면 오케스트레이터가 `validate()`에서 `ValueError`를 낸다 (에이전트: `orchestrator/orchestrator.py:882`, 사용자 시뮬레이터: `:861`, 검사: `data_model/message.py:285-289`). `NonRetryableError`가 아니므로 시행 전체가 다시 돌고, 4번 모두 실패하면 `infrastructure_error`가 된다. 우리 에이전트의 모든 조건(재계획 중 호출, 도구 없는 호출 포함)과 내장 에이전트가 같은 곳에서 같은 예외를 낸다. 재시도에서 성공하면 빈 응답은 결과 파일에 흔적이 남지 않는다. 총연습 B에서 빈 응답 5번 가운데 1번만 기록에 남았다.
- **형식이 깨진 응답도 같다.** 도구 인자가 JSON이 아니면 `utils/llm_utils.py:744`(`json.loads`, `JSONDecodeError`)나 `ToolCall` 검증(`ValidationError`)에서 예외가 나고, 시행째 재시도된다.
- **호출 단위 재시도 확인** (2026-12-21, 로컬 가짜 서버, API 호출 없음, LiteLLM 1.81.11):
  - 429, 500, 529(과부하), 시간 초과는 `num_retries`만큼 다시 보낸다. 400도 다시 보낸다.
  - 빈 응답(200, 내용 없음)과 깨진 도구 인자는 다시 보내지 않는다. 호출 단위 재시도는 모델 출력을 지우지 않는다.
  - 기본 전략(`constant_retry`)은 재시도 사이에 기다리지 않는다 (간격 0.01초). `retry_strategy: "exponential_backoff_retry"`를 모델 인자로 주면 간격이 0, 1, 2, 4, 8, 10, 10, ...초가 된다 (`litellm/main.py`의 `completion_with_retries`). 이 인자는 요청 본문에 들어가지 않는다 (Anthropic, Ollama 경로 모두 확인).
  - Ollama 경로에서 `timeout`을 주면 시간 초과가 `APIConnectionError`(안에 `litellm.Timeout`)로 나고 호출 단위로 다시 보낸다.
- 참고: τ²-bench 자체 지표는 `infrastructure_error` 시행을 통과율 계산에서 **뺀다** (`metrics/agent_metrics.py:139-145`). 우리 규칙(실패로 계산)과 다르므로 τ²-bench 요약 출력의 평균 보상을 그대로 옮겨 쓰지 않는다.

**우리 규칙:**

원칙 (사용자 결정 2026-12-21): **시작한 시행은 모두 분모에 들어가고, 성공이 아니면 실패다. 예외는 전송 장애뿐이고, 그때는 실행 전체를 새 이름으로 다시 돌린다.**

1. 집계: 오류로 끝난 시행(`agent_error`, `too_many_errors` 등)은 다른 "채점 안 됨" 시행과 같이 실패로 계산하고, 결과표에 종료 사유별 수를 적는다. `infrastructure_error`는 아래 5번의 분류를 따른다.
2. 우리 코드의 예외는 재시도되지 않게 한다. LangGraph 루프에서 모델 API 호출이 아닌 부분(게이트, 그래프 로직, 기록)에서 난 예외는 `NonRetryableError`로 감싸 다시 던진다. 실행은 즉시 멈추고, 버그를 고친 뒤 다시 돌린다.
3. **시행 단위 재시도를 끈다** (사용자 결정 2026-12-21). 모든 실행(조건 A-E, 내장 에이전트 참고값, 개발 실행과 최종 측정)에 `--max-retries 0`을 넣는다. `eval.run_tau2`가 이 인자가 없으면 실행을 거부하고, 실행 설정 파일에 `max_retries`를 남기며, `check_comparable`과 `check_reference_comparable`이 이 값을 비교한다.
   - 이유: 시행째 재시도는 원인을 가리지 않고 시행을 다시 돌린다. 빈 응답처럼 모델 출력 때문에 실패한 시행이 재시도에서 성공하면 그 실패는 기록 없이 사라진다. 조건에 따라 빈 응답 빈도가 다르면(예: 차단 메시지를 받은 뒤) 결과가 한쪽으로 기운다.
4. **전송 장애는 호출 단위로 버틴다.** 모든 모델(에이전트와 사용자 시뮬레이터, 모든 조건과 내장 에이전트)의 모델 인자에 `"num_retries": 16, "retry_strategy": "exponential_backoff_retry"`를 넣는다. 재시도 간격의 합이 0+1+2+4+8+10×11 = 125초라 1-2분의 429와 5xx를 버틴다 (요청 자체의 시간은 따로). 모델 인자는 이미 `check_comparable`이 비교한다.
   - API 실행에는 `timeout`을 넣지 않는다 (LiteLLM 기본값). 로컬 모델(Ollama) 실행에만 `"timeout": 120`을 넣어, Ollama가 응답하지 않을 때 600초 대신 120초 뒤 호출 단위 재시도로 넘어가게 한다 (총연습에서 확인한다).
   - 호출 단위 재시도는 콘솔에도 결과 파일에도 남지 않는다. `eval.run_tau2`가 같은 프로세스에 LiteLLM 실패 콜백을 붙여, 실패한 호출마다 시각, 예외 유형, 모델을 `tool_call_guard/call_failures.jsonl`에 남긴다 (가짜 서버로 확인한 뒤 쓴다). 요약과 결과표에 호출 실패 수를 적는다.
5. **`infrastructure_error`의 원인 분류** (사용자 결정 2026-12-21). 결과 파일의 `info.error_type`과 `info.error`로 나눈다 (`--max-retries 0`이면 시도가 1번뿐이라 이 값이 전부다). 콘솔 문장으로 나누지 않는다.

   | 분류 | 판정 기준 | 처리 |
   | --- | --- | --- |
   | 전송 장애 | `error_type`이 `Timeout`, `APIConnectionError`, `RateLimitError`, `InternalServerError`, `ServiceUnavailableError`, `BadGatewayError` 중 하나 | 실행 전체를 새 이름으로 다시 돌린다 (6번). |
   | 에이전트 빈 응답 | `ValueError`이고 `error`가 `AssistantMessage must have either content or tool_calls`로 시작 | 그 시행을 실패로 센다 (최종 점수, DB 점수 모두). 실행은 버리지 않는다. |
   | 시뮬레이터 빈 응답 | `ValueError`이고 `error`가 `UserMessage must have either content or tool_calls`로 시작 | 실패로 센다. 에이전트 빈 응답과 따로 센다. |
   | 형식 깨짐 | `JSONDecodeError`, 또는 `ToolCall` 검증의 `ValidationError` | 실패로 센다. traceback으로 에이전트 쪽인지 시뮬레이터 쪽인지 나눈다. |
   | 구분 불가 | 위 어디에도 해당하지 않음 (`BadRequestError` 400, 문맥 길이 초과, 형식 깨짐인데 쪽을 알 수 없음 등) | 결과표가 그 실행을 거부한다. 사람이 traceback을 읽고 이 표에 한 줄을 PR로 더한 뒤 다시 요약한다. 그 자리에서 판단하지 않는다. |

   - 거절(`stop_reason`이 refusal이고 내용이 빈 응답)도 빈 응답으로 나타나면 모델 출력이므로 실패다.
6. 전송 장애가 있는 실행 (사용자 결정 2026-12-20, 2026-12-21 수정): 결과표에 쓰지 않는다. 시행을 골라 다시 돌리지 않고 **실행 전체를 새 이름으로 다시 돌린다**. 두 번 다시 돌려도 남으면 그 시행은 실패로 세고 따로 보고한다 (`--allow-infra-failure`는 전송 장애 시행에만 적용한다). 버린 실행도 실험 일지에 남긴다. 묶음을 합치는 코드는 만들지 않는다. 중간에 끊긴 실행도 버리고 다시 돌린다.
7. 재시도 기록: 요약 코드가 콘솔 로그의 "Retry n/m for task X: 원인" 줄과 "failed after m attempts" 줄을 읽어 요약 파일에 적는다. `--max-retries 0`에서는 "Retry" 줄이 없어야 한다. 있으면 설정이 빠진 것이다.
   - LangGraph 루프는 시도마다(에이전트 생성 시점마다) 판정 기록에 `sim_id`를 남긴다. 결과 파일에 없는 `sim_id`의 기록은 끊긴 시도로 따로 센다.

### 비용

- 토큰과 비용은 메시지별 `usage`와 `cost`를 합산한다. 로컬 연결 점검에서 시행 단위 `agent_cost`와 `agent_usage`가 비어 있었기 때문이다 (`docs/experiment-log.md`).
- 유료 모델 첫 실행 때 합산 값과 τ²-bench가 기록한 값을 대조하고, 차이가 있으면 원인을 적는다.

### 첫 유료 실행 계획 (크레딧 연결 후, 실행 전 승인)

단계, 명령, 예상 비용, 중단 기준은 `docs/runbook.md`에 있다. 실행 전에 과제 수, 반복 수, 예상 호출 수와 비용을 말하고 승인을 받는다.

### 모델 설정 (사용자 결정 2026-12-20)

| 항목 | 값 |
| --- | --- |
| 에이전트 | `claude-haiku-5-5`, 모델 인자 `{"thinking": {"type": "disabled"}}` (재시도 인자는 아래 행) |
| 사용자 시뮬레이터 | 첫 유료 실행 2단계에서 정한다. Haiku 5.5면 `{"thinking": {"type": "disabled"}}` |
| 호출 단위 재시도 | 모든 모델 인자에 `"num_retries": 16, "retry_strategy": "exponential_backoff_retry"` (위 "오류로 끝난 시행과 재시도" 4번) |
| 시행 단위 재시도 | `--max-retries 0` (같은 절 3번) |
| `temperature`, `seed` | 요청에 넣지 않는다. Claude 5.5 모델은 기본값이 아닌 `temperature`를 거부한다. 그래서 시행이 결정적이지 않고, 변동은 반복 실행으로 잰다. |

모든 조건(A-E)과 내장 에이전트 참고값에 같게 적용한다.

**추론을 끄는 이유**: τ²-bench(고정 커밋)는 다음 호출의 assistant 메시지를 `content`와 `tool_calls`만으로 다시 만든다 (`utils/llm_utils.py` 234-255줄). 추론 블록을 되돌려 보내지 않는다. Anthropic 문서는 도구 사용 중에는 추론 블록을 그대로 되돌려 보내라고 한다. 기본값(추론 켜짐)으로 돌리면 400이 나거나, 오류 없이 문서와 다른 방식으로 돌고, 뒤의 경우는 눈에 띄지 않는다. 확인한 내용과 LiteLLM의 `LITELLM_MODIFY_PARAMS` 주의점은 `docs/runbook.md`와 `docs/limitations.md` 11절에 있다.

### 비교의 사전 지정 (사용자 결정 2026-12-20, 결과를 보기 전에 커밋)

| 구분 | 비교 |
| --- | --- |
| 대표 비교 | E 대 A |
| 미리 정한 보조 비교 | B 대 A, E 대 B |
| 잡음 바닥 | 개발 집합에서 조건 A를 독립으로 한 번 더 돌린 실행 대 조건 A |
| 탐색적 비교 | 그 밖의 모든 쌍 (C 대 A, D 대 A, D 대 C 등). 표에 "탐색적, 보정하지 않은 95% 구간"이라고 적는다. |

이 표는 개발 집합과 시험 집합 결과 모두에 적용한다. 결과를 본 뒤 대표 비교를 바꾸지 않는다.

### 결과표와 통계 방법 (사용자 결정 2026-12-20)

- 입력: 조건별 실행. `check_comparable`을 통과한 실행만 받는다. 내장 에이전트는 `check_reference_comparable`만 통과시키고 별도 참고 행에 두며, 차이와 구간을 내지 않는다.
- 대표 지표: 최종 통과율(보상 = DB × 소통 = 1). DB 통과율을 나란히 둔다.
- 집계: 과제 안에서 반복 시행을 먼저 평균하고, 과제들을 같은 비중으로 평균한다. "채점 안 됨" 시행은 실패다.
- 차이와 구간: 과제 단위 쌍체 부트스트랩. 과제마다 (비교 조건 통과율 - 기준 조건 통과율)을 구하고, 과제를 복원 추출해 평균을 10,000번 다시 계산한다. 백분위 95% 구간, 시드 고정. 기준 조건은 바꿀 수 있다 (예: E 대 B).
- 과제별 승/무/패: 비교마다 과제 통과율이 기준보다 높은 과제, 같은 과제, 낮은 과제의 수.
- pass^k: 보조 열. 과제마다 C(성공 수, k) / C(시행 수, k)를 평균한다 (τ²-bench와 같은 정의).
- 모델 출력 실패 열: 에이전트 빈 응답, 시뮬레이터 빈 응답, 형식 깨짐의 수. 이 시행들은 통과율의 분모에 들어간 실패다.
- 그 밖의 열: 채점 안 된 시행 수, 막았을 호출(A와 B는 `would_block`, C-E는 실제 차단), 판정 불가 수(막은 수와 따로), 재계획 한도 도달 수, 에이전트 비용과 전체 비용, 재시도 수.
- 전송 장애 `infrastructure_error`가 있는 실행은 받지 않는다 (위 "오류로 끝난 시행과 재시도" 6번). 두 번 다시 돌려도 남은 경우에만 명시적으로 허용해 실패로 세고, 표에 따로 적는다. 구분 불가가 있는 실행도 받지 않는다 (같은 절 5번).
- 호출 실패 수 (호출 단위 재시도, 같은 절 4번).

### 결과표에 넣는 차단 관련 수 (조건별)

- 시행별 차단 수, 같은 호출의 반복 차단 수 (판정 기록의 호출 지문).
- 재계획 한도 R에 닿은 횟수.
- 한 응답의 여러 호출이 함께 막힌 경우의 수.
- 함께 보류된 호출 수(`withheld`).
- 끊긴 시도(재시도 전)의 판정 기록 수. 집계에서는 빼고 따로 적는다.
- 도구 없는 호출 위반 수(재계획 한도를 넘은 뒤 모델이 도구를 부른 턴), 떼어 낸 호출 수, 고정 문장을 넘긴 턴 수.
- 판정 불가 수, 출처별로 따로: 게이트가 스스로 낸 것(`gate`)과 상태 읽기 실패(`state_unavailable`, 측정에서는 실행이 멈추므로 0이어야 한다). 판정 기록의 `count_undecidable()`로 센다.
- 중간에 멈춘 시행 수 (CLAUDE.md 절대 규칙 8).

### 결과 파일

- 개발 실행: 요약(조건, 과제, 시행별 점수와 종료 사유, 토큰, 비용)만 `results/`에 커밋한다.
- 최종 측정: 실행 기록 전체를 `results/`에 커밋한다. 결과 파일에는 과제 정의가 들어 있으므로, 시험 집합의 기록은 최종 측정 때 처음 열고 그때 커밋한다.

(과제 분리, 지표, 통계 방법. README의 표와 일치시킨다.)

## 가드 서버와 MCP 프록시 (2026-12-18 승인, 뼈대)

| 결정 | 내용 |
| --- | --- |
| 판정 서비스 | `tool_call_guard.service.GuardService` 하나를 서버와 프록시가 같이 쓴다. 등록기(`UNDECIDABLE` 정책) → 판정 기록(`DecisionRecord`) → 응답(허용 / 차단 / 승인 필요). 판정 로직은 등록기에만 있다. 항공 조립은 `tool_call_guard.airline.service.build_airline_service(call_tool, config)`. |
| 동작 설정 | 모드, 응답 수준(C/D/E), `on_gate_error`, `on_undecidable`, 승인 도구 목록은 **운영자 설정**이다. 검사를 받는 쪽이 가드의 동작을 고르면 안 되므로 `/v1/check` 요청은 `context`와 `call`만 받고, 모르는 항목은 422로 거부한다. 프록시도 시작할 때 설정으로 받는다. |
| 상태 소스 | 주입받은 `call_tool`을 `ToolBackedAirlineState`에 넘긴다 (측정 루프와 같은 구현체). 뼈대는 `SnapshotToolCaller`(τ²-bench 항공 `db.json` 형식, 읽기 전용) 가짜이고, 실제 MCP 연결은 25-27일차. |
| 기록 분리 | 서버·프록시 기록은 조건 `service`, 출처 `live` 또는 `replay`. 측정 기록은 출처 `measurement`, 조건 A-E. `RunContext`가 이 짝을 강제하고, 요약 코드(`eval.guard_stats`)는 측정 기록이 아니면 거부한다. |
| 저장 | 표준 `sqlite3`. `decisions` 표의 열은 `DecisionRecord` 필드에서 만든다 (형식 하나). `approvals`(대기 → 승인/거절은 한 번만), `guard_errors`. 모델 메시지, 대화, 키는 저장하지 않는다. |
| 승인 대기열 | 차단 모드에서, 허용 판정인데 (1) 승인 도구 목록에 있거나 (2) 판정 불가이고 `on_undecidable=needs_approval`이면 대기열로 간다. 막힌 호출은 대기열로 가지 않는다. 기록 모드는 실행에 끼어들지 않으므로 승인도 묻지 않는다. 시간 초과(expired)는 25-27일차. |
| 재생 | 기본은 기록 모드 재생(a): 기록된 호출을 모두 실행하고 막았을 것만 기록한다. 차단 모드 재생(b)은 25-27일차에 시간이 남으면 "diverged" 표시와 함께. 모델을 부르지 않는다. |
| 바인드와 인증 | 인증이 없다. 기본 바인드는 `127.0.0.1`이고, 루프백이 아닌 주소는 `allow_non_loopback`을 켜야 한다 (`docs/limitations.md`). |
| 의존성 | `service` dependency group (fastapi, uvicorn, httpx, mcp==2.3.0). fastapi, uvicorn, httpx는 τ²-bench 고정 버전과 같다. mcp 추가로 `uv.lock`에 패키지 10개가 새로 생겼고, 기존 패키지 버전은 바뀌지 않았다. |
| 모르는 도구 | 항공 도구는 쓰기 목록(`AIRLINE_WRITE_TOOLS`, 6개)과 읽기 목록(`AIRLINE_READ_TOOLS`, READ 6개와 GENERIC 2개)으로 나눠 명시한다. 둘을 합치면 고정 커밋의 τ²-bench 항공 도구 14개와 같고, 쓰기 목록은 τ²-bench가 WRITE로 표시한(`mutates_state=True`) 도구와 같다 (`tests/test_airline_tool_lists.py`). 두 목록 밖의 도구는 `on_unknown_tool`(기본 `block`)을 따른다. 쓰기 목록 밖을 모두 읽기로 보면, upstream에 새 쓰기 도구가 생겼을 때 검사 없이 지나가기 때문이다. 게이트를 돌지 않았으므로 판정 기록이 아니라 `unknown_tool_calls` 표에 남긴다 (막든 전달하든). 기록 모드에서는 막지 않는다. 서버 `/v1/check`와 프록시가 같은 설정을 쓴다. 측정은 τ²-bench가 도구를 정하므로 이 설정을 쓰지 않고, 같은 테스트가 쓰기 목록을 지킨다. |
| 이번에 만들지 않는 것 | `/v1/runs/import`, 재생 실행기, Docker, 승인 시간 초과, 운영자 화면, 서버의 실제 MCP 상태 소스, 프록시의 승인 대기. |
| 기록의 커밋 | `tool_call_guard.provenance.repo_commit()`: 작업 폴더가 아니라 패키지가 든 저장소에서 git을 부른다. 저장소 최상위가 아니면 None. |

### CI (2026-12-18)

`.github/workflows/tests.yml`: main push와 PR마다(PR 브랜치는 한 번만) Ubuntu와 Windows에서 전체 테스트(`uv sync --frozen` 뒤 `pytest`)를 돌린다. `PYTHONUTF8=1`. τ²-bench는 `eval/tau2_version.py`의 고정 커밋을 받아 `external/tau2-bench`에 둔다. 모델 API와 비밀 값을 쓰지 않는다 (τ²-bench 실행 테스트는 모델 호출을 가짜로 바꾼다). 외부 액션은 커밋 해시로, uv는 버전으로 고정한다.

### MCP 프록시 (2026-12-18 승인, 뼈대)

| 결정 | 내용 |
| --- | --- |
| 구성 | 에이전트 쪽에는 MCP 서버(저수준 `Server`), upstream 쪽에는 MCP `Client`. `tools/list`는 그대로 전달, `tools/call`은 판정 후 허용만 전달한다. 막힘과 승인 필요는 `is_error` 결과로 돌려주고 upstream에 보내지 않는다. |
| 동기-비동기 연결 (`src/proxy/bridge.py`) | 게이트는 동기로 둔다 (측정과 같은 코드). 판정 전체를 `anyio.to_thread.run_sync`로 작업 스레드에서 돌리고, 게이트가 상태를 읽을 때만 `anyio.from_thread.run`으로 이벤트 루프에 돌아가 upstream을 비동기로 부른다. 이벤트 루프는 막히지 않는다. 이벤트 루프 스레드에서 동기 읽기를 부르면 멈추지 않고 `RuntimeError`가 난다. |
| 제한 시간 두 겹 | 읽기마다 `read_timeout`(기본 5초): 넘기면 `StateUnavailable` → 판정 불가. 판정 전체 `check_timeout`(기본 15초): 넘기면 `on_gate_error`(기본 막음). 작업 스레드는 `abandon_on_cancel=True`로 버린다. 판정 기록은 이벤트 루프 쪽에서 `run_check`의 반환값으로만 쓰므로, 버린 스레드가 나중에 끝나도 기록되지 않는다. |
| upstream 결과 해석 (`src/proxy/airline_upstream.py`, 항공 전용) | NotFound는 `is_error` 본문이 τ²-bench 항공 도구의 문장(`User {id} not found`, `Reservation {id} not found`, `Flight {n} not found[ on date {d}]`, 앞에 `Error: `는 있어도 됨)과 인자까지 정확히 같을 때만. 그 밖의 `is_error`, JSON이 아닌 결과, 게이트가 쓰는 항목이 빠진 결과, 알 수 없는 항공편 상태는 모두 `StateUnavailable`. 없는 항목은 게이트 판정을 바꾸므로 확실할 때만 "없음"으로 본다. |
| 설정과 기록 | 시작할 때 JSON 설정 하나 (`src/proxy/config.py`): 판정 동작(서버와 같은 항목), 제한 시간, `run_name`, upstream 실행 명령. 기록은 가드 서버와 같은 SQLite 저장소(`server.store.Store`), 출처 `live`, 조건 `service`. |

실행: `PYTHONPATH=src uv run python -m proxy --config <설정 JSON>`.

### 가드 서버 엔드포인트

엔드포인트: `GET /health`, `POST /v1/check`, `GET /v1/decisions`, `GET /v1/decisions/{id}`, `GET /v1/approvals`, `GET /v1/approvals/{id}`, `POST /v1/approvals/{id}/approve`, `POST /v1/approvals/{id}/reject`. 실행: `PYTHONPATH=src uv run python -m server --config <설정 JSON>` (`src/server/config.py`의 예).

## 9. 알려진 한계

(작성하면서 계속 추가한다.)
