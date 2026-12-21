# 24일 실행 계획서 (첫 유료 실행)

이 문서는 크레딧이 연결된 뒤 첫날(2026-12-24 예정) 무엇을 어떤 순서로 돌리는지 정한다. 결정 출처: 사용자 결정 2026-12-20.
측정 코드는 `measured-code-v1` 태그(`96871b1`, `measured_code_sha256` `726bdde5193922b0bdec18028ac3a139c0d2cf510482c0e5182f670915f11c76`, 게이트 묶음 지문 `5e72972113f69bddf8af870139fa70a9433ba7dc1c97fb327cd82a26491e0bec`)로 고정돼 있다. 이 날 측정 코드(`src/tool_call_guard`, `src/agents`)는 고치지 않는다.

## 공통 설정

| 항목 | 값 | 이유 |
| --- | --- | --- |
| 에이전트 모델 | `claude-haiku-5-5` | CLAUDE.md "가장 작은 Claude 모델" |
| 에이전트 모델 인자 | `{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}` | 아래 "추론(thinking)을 끄는 이유", "재시도 설정", "출력 상한" |
| 사용자 시뮬레이터 | 2단계에서 정한다 (후보 `claude-haiku-5-5`, `claude-sonnet-5-5`) | 모든 조건에서 같은 모델로 고정 |
| 사용자 시뮬레이터 인자 | Haiku: `{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}`, Sonnet: `{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}` | Sonnet 5.5는 `disabled`를 400으로 거부한다 |
| 시행 단위 재시도 | `--max-retries 0` | 아래 "재시도 설정". `eval.run_tau2`가 없으면 거부한다 |
| `temperature` | 보내지 않는다 | τ²-bench 기본값은 `temperature: 0.0`을 보내는데(dry-run 확인), Claude 5.5 모델은 기본값이 아닌 `temperature`를 거부한다. 모델 인자를 명시하면 기본값이 빠진다 (dry-run 확인). |
| 채점 | `--communicate-scorer substring` | 절대 규칙 6 |
| 분할 | `--task-split-name train` | 절대 규칙 7 |
| `max_steps`, 시드 | τ²-bench 기본값 (200, 300) | 모든 실행에 같게 |

같은 설정을 모든 조건(A-E)과 내장 에이전트 참고값에 똑같이 쓴다. 실행 설정 파일에 모델 인자와 `max_retries`가 남고, `check_comparable`이 이 값이 다른 실행을 한 표로 비교하지 않는다.

### 재시도 설정 (사용자 결정 2026-12-21, 근거: `docs/design.md` 8절 "오류로 끝난 시행과 재시도")

- 원칙: 시작한 시행은 모두 분모에 들어가고, 성공이 아니면 실패다. 예외는 전송 장애뿐이고, 그때는 실행 전체를 새 이름으로 다시 돌린다.
- 시행 단위 재시도를 끈다 (`--max-retries 0`). τ²-bench의 시행 재시도는 빈 응답처럼 모델 출력 때문에 실패한 시행도 다시 돌려, 재시도에서 성공하면 그 실패를 지운다.
- 전송 장애(429, 5xx, 시간 초과)는 호출 단위 재시도로 버틴다: `num_retries` 16, `retry_strategy` `exponential_backoff_retry`. 재시도 간격 합 125초. 빈 응답과 깨진 도구 인자는 호출 단위에서 다시 보내지 않는다 (로컬 가짜 서버로 확인, 2026-12-21).
- 400도 호출 단위로 16번 다시 보낸다 (가짜 서버 확인). 400은 과금되지 않지만, 400이 나면 오류가 보일 때까지 2분쯤 걸린다.

### 출력 상한 (사용자 결정 2026-12-21, 근거: `docs/design.md` 8절 "출력 상한")

- 모든 모델 인자에 `"max_tokens": 8192`를 넣는다 (에이전트와 시뮬레이터, 모든 조건과 내장 에이전트, 유료와 로컬). `eval.run_tau2`가 없거나 다른 값이면 거부한다.
- 없으면 LiteLLM이 두 모델 모두 128,000을 넣는다 (LiteLLM 1.81.11에서 확인).
- Sonnet 5.5는 추론이 켜져 있고, 추론 토큰이 이 상한에 포함된다. 추론만 하다 상한에 걸리면 내용 없는 응답이 되어 시뮬레이터 빈 응답(실패)으로 기록된다.
- 유료 실행에는 `timeout`을 넣지 않는다. LiteLLM 기본값은 600초다 (`litellm/main.py:1333`). 8,192토큰을 600초 안에 만들려면 초당 13.7토큰이면 된다. 실제 생성 속도는 1단계에서 잰다.

### 추론(thinking)을 끄는 이유

- τ²-bench(고정 커밋 `c93a161`)는 다음 호출의 assistant 메시지를 `content`와 `tool_calls`만으로 다시 만든다 (`src/tau2/utils/llm_utils.py` 234-255줄). 추론 블록을 되돌려 보내지 않는다.
- Anthropic 문서(Thinking, "Preserving thinking blocks")는 도구 사용 중에는 추론 블록을 그대로 되돌려 보내야 한다고 한다. 기본값(추론 켜짐)으로 돌리면 400이 나거나, 오류 없이 문서와 다른 방식으로 돈다. 뒤의 경우는 눈에 띄지 않는다.
- Haiku 5.5는 `{"type": "disabled"}`를 `high` effort 이하에서 받는다 (문서의 모델별 표). 우리는 effort를 보내지 않으므로 기본값(`medium`)이다.
- 로컬 가짜 서버로 τ²-bench `generate()`의 요청 본문을 받아 확인했다 (2026-12-20, 모델 호출 없음): `thinking: {"type": "disabled"}`가 그대로 들어가고, `temperature`와 `seed`는 들어가지 않으며, 이전 assistant 메시지에는 `tool_use` 블록만 있다. LiteLLM 1.81.11의 비용 계산은 입력 100만 + 출력 100만 토큰에 $0.60(= $0.10 + $0.50)을 냈다.
- **주의 (LiteLLM)**: 환경 변수 `LITELLM_MODIFY_PARAMS`가 설정돼 있으면 LiteLLM은 "마지막 도구 호출 메시지에 추론 블록이 없을 때" `thinking` 인자를 조용히 뺀다 (`litellm/llms/anthropic/chat/transformation.py` 1154-1171줄). `disabled`도 빠진다. 그러면 첫 도구 호출 다음부터 모델이 기본값(추론 켜짐)으로 돈다. LiteLLM은 `bool(os.getenv(...))`로 읽으므로 값이 `False`라는 글자여도 켜진다. 0단계에서 이 변수가 없는지 확인한다.
- Sonnet 5.5는 `disabled`를 받지 않는다. 시뮬레이터 비교에서 Sonnet은 추론이 켜진 채로 돌고, 추론 토큰이 출력으로 과금되어 예상 비용이 더 클 수 있다.

## 비용 어림

가격 (1M 토큰당, 입력 / 출력): Haiku 5.5 $0.10 / $0.50 (프롬프트 10만 토큰 이하. 그 위는 $0.50 / $2.50), Sonnet 5.5 $2 / $10. 0단계에서 공식 목록으로 다시 확인한다.

시행당 토큰 가정 (실제 값은 1단계에서 잰다):

| | 에이전트 입력 / 출력 | 사용자 입력 / 출력 |
| --- | --- | --- |
| 보통 시행 | 20만 / 1만 | 6만 / 3천 (Sonnet은 추론 포함 1만) |
| 최악 시행 (200단계, 12-17 로컬 실행) | 135만 / 1만 | 84만 / 1만 |

| 조합 (에이전트 / 사용자) | 보통 시행 | 최악 시행 |
| --- | --- | --- |
| Haiku / Haiku | 약 $0.03 | 약 $0.23 |
| Haiku / Sonnet | 약 $0.25 | 약 $1.9 |

호출 하나의 최악 비용 (출력이 상한까지 간 경우. 입력은 중단 기준 3번의 10만 토큰으로 잡았다):

| | 출력 상한 8,192: 출력 / 입력 포함 | 상한이 없을 때 (128,000): 출력 / 입력 포함 |
| --- | --- | --- |
| Haiku 5.5 | $0.004 / $0.014 | $0.064 / $0.074 |
| Sonnet 5.5 | $0.082 / $0.28 | $1.28 / $1.48 |

- 위 최악 시행 어림에는 상한까지 가는 호출이 없다. 상한에 걸린 호출 하나마다 출력 비용이 Haiku 약 $0.004, Sonnet 약 $0.08 늘고, 잘린 글이 대화에 남아 이후 호출의 입력도 최대 8,192토큰씩 늘어난다.
- 호출 하나는 전송 장애 때 최대 17번 보낸다. 시간 초과로 끊긴 호출이 과금됐는지는 우리 기록에 남지 않으므로, 이때의 비용은 Console에서 본다.

1단계 뒤에는 가정 대신 실제 시행당 비용으로 다시 어림한다: `예상 = 시행 수 × 1단계 시행당 비용`.

## 중단 기준 (모든 단계)

다음 중 하나라도 해당하면 그 자리에서 멈추고 사용자에게 알린다.

1. 단계 비용이 그 단계 예상의 3배를 넘는다.
2. 시행 하나의 비용이 최악 시행 어림(Haiku/Haiku $0.25, Haiku/Sonnet $2)을 넘는다.
3. 호출 하나의 입력이 10만 토큰을 넘는다 (Haiku 5.5는 그 위에서 단가가 5배).
4. 누적 비용이 50달러를 넘는다 (절대 규칙 3, 최종 측정 외의 실행을 멈춘다).
5. 400 오류, 토큰은 있는데 `cost`가 0인 메시지, `NonRetryableError`.

1, 3, 4는 실행 중에 다른 터미널에서 아래 명령으로 확인한다. 호출 기록만 읽으므로 실행에 영향을 주지 않는다.

```
PYTHONUTF8=1 uv run python -m eval.spend <이름> [<이름> ...]
```

합계 비용, 호출당 최대 입력 토큰, 10만 토큰을 넘은 호출 수를 출력한다. 10만 토큰을 넘은 호출이나 비용을 모르는 호출이 있으면 "멈춘다"를 출력하고 종료 코드 3을 낸다. 단계 비용의 3배 상한은 사람이 합계와 비교한다. 누적 비용(4)은 그날 돌린 실행 이름을 모두 넣고 이전 누적에 더한다.

2는 실행이 끝난 뒤 요약의 시행별 비용으로 확인한다 (호출 기록에는 시행 번호가 없다). 실패한 호출은 비용을 모르므로 Console의 사용량 화면(늦게 반영된다)도 함께 본다. 최후의 상한은 선불 크레딧 100달러다.

## 실행이 깨졌을 때

- `infrastructure_error`는 결과 파일의 예외 유형으로 나눈다 (`docs/design.md` 8절 5번의 표).
  - 모델 출력(에이전트 빈 응답, 시뮬레이터 빈 응답, 형식 깨짐, 컨텍스트 초과): 그 시행을 실패로 센다. 실행은 버리지 않는다.
  - 구분 불가: 결과표가 거부한다. 멈추고 사용자와 함께 traceback을 읽어 분류표에 한 줄을 PR로 더한다.
- 전송 장애 `infrastructure_error`가 하나라도 있는 실행은 표에 쓰지 않는다. 시행을 골라 다시 돌리지 않고, **실행 전체를 새 이름으로 다시 돌린다** (이름 끝에 `_r2`, `_r3`).
- 두 번 다시 돌려도 남으면 그 시행은 실패로 세고 따로 보고한다.
- 중간에 끊긴 실행(Ctrl+C, 컴퓨터 꺼짐 등)도 버리고 새 이름으로 다시 돌린다. 이어서 돌리지 않는다 (`eval.run_tau2`가 기존 결과 폴더를 거부한다).
- 버린 실행도 이름, 이유, 비용을 실험 일지에 남긴다.

## 비용 확인 방법 (단계마다)

1. 요약: `PYTHONUTF8=1 uv run python -m eval.summarize external/tau2-bench/data/simulations/<이름>/results.json --condition <조건> --run-name <이름> --retry-log external/tau2-bench/data/simulations/<이름>.console.log`. "비용 (호출 기록, 기준)"이 기록의 기준이다 (절대 규칙 3).
2. 대조: 같은 요약의 메시지별 합산과 τ²-bench 기록값. "차이" 줄에서 차이가 끊긴 시행의 호출인지 단가 계산의 차이인지 본다. "경고" 줄이 있으면 사용자에게 알린다.
3. 사용자가 Console에서 사용량과 크레딧 잔액을 실행 전후로 읽어 준다.
4. 날짜, 명령, 토큰, 비용, 누적 비용을 `docs/experiment-log.md`에 적는다.

## 명령 형식

모든 명령은 저장소 루트에서 Git Bash로 실행한다. `<이름>`은 결과 폴더 이름이다. 콘솔 출력은 재시도 기록을 위해 결과 폴더 옆 파일에 저장한다.

```
PYTHONUTF8=1 uv run python -m eval.run_tau2 <우리 옵션> -- \
  --domain airline --task-split-name train --communicate-scorer substring \
  --agent-llm claude-haiku-5-5 --agent-llm-args '{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --user-llm <사용자 모델> --user-llm-args '<사용자 인자>' \
  --task-ids <과제 ID> --num-trials <N> --max-concurrency <C> --max-retries 0 --save-to <이름> \
  2>&1 | tee external/tau2-bench/data/simulations/<이름>.console.log
```

아래 표에서 `H` = `--user-llm claude-haiku-5-5 --user-llm-args '{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}'`, `S` = `--user-llm claude-sonnet-5-5 --user-llm-args '{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}'`.

## 단계

### 0단계: 실행 전 확인 (무료)

1. 작업 트리가 깨끗하고 측정 코드가 고정값과 같은지:
   `git status --short` (비어 있어야 한다), `PYTHONUTF8=1 uv run python -m eval.code_hash` (`726bdde5…`이어야 한다).
2. 키가 있는지와 LiteLLM 변수가 없는지 (값은 출력하지 않는다):
   `uv run python -c "import os; from dotenv import load_dotenv; load_dotenv(); print('key:', bool(os.getenv('ANTHROPIC_API_KEY')), '| LITELLM_MODIFY_PARAMS:', os.getenv('LITELLM_MODIFY_PARAMS') is not None)"`
   → `key: True | LITELLM_MODIFY_PARAMS: False`이어야 한다.
3. 단가표 대조 (사용자 결정 2026-12-21): `PYTHONUTF8=1 uv run python -m eval.prices`가 출력한 단가를 출처 주소의 공식 페이지와 나란히 놓고 비교한다. 모델 ID도 함께 확인한다. **하나라도 다르거나 페이지를 확인할 수 없으면 실행하지 않는다.** 단가표와 이 문서의 어림을 PR로 고치고, 병합한 뒤 0단계를 처음부터 다시 한다.
   이어서 LiteLLM이 모델을 알아보는지 확인한다: `uv run python -c "import litellm; print([m in litellm.model_cost for m in ('claude-haiku-5-5', 'claude-sonnet-5-5')])"` → `[True, True]`이어야 한다. LiteLLM은 시작할 때 가격표를 인터넷에서 받는데, 받지 못하면 이 이름을 몰라 모든 호출이 실패한다 (400으로 나타나고, 재시도 때문에 2분쯤 뒤에 보인다). `False`면 인터넷 연결을 확인하고 다시 한다.
4. 사용자가 Console(Settings > Limits)에서 아래 값을 읽어 준다.

   | 값 | Haiku 5.5 | Sonnet 5.5 |
   | --- | --- | --- |
   | 분당 요청 수 (RPM) | | |
   | 분당 입력 토큰 (ITPM) | | |
   | 분당 출력 토큰 (OTPM) | | |

   함께: 조직의 사용 등급(tier)과 월 사용 한도. 동시 실행 수 `C`는 이 값을 보고 정한다 (4단계 참고). 1-2단계는 `C=1`이다.
5. 아래 모든 명령을 `--dry-run`을 붙여 한 번씩 돌려, 실행 설정의 모델과 인자가 위 표와 같은지 확인한다 (`temperature`가 없어야 하고, 모든 모델 인자에 `num_retries` 16, `retry_strategy`, `max_tokens` 8192가 있고, `max_retries`가 0이어야 한다).

### 1단계: 연결 확인

| 명령 (`<우리 옵션>` / 사용자 / 과제 / 반복 / C / 이름) | 예상 | 3배 상한 |
| --- | --- | --- |
| `--condition A` / H / `0` / 1 / 1 / `d24_s1_A_connect` | $0.03 | $0.10 |
| `--builtin-agent` / H / `0` / 1 / 1 / `d24_s1_builtin_connect` | $0.03 | $0.10 |

확인할 것:
- 요청이 받아들여지는가 (400 없음, `infrastructure_error` 없음, 콘솔에 "Retry" 줄 없음).
- 요약의 느린 호출 수(생성 시간 30초 초과). 0이 아니면 호출 단위 재시도가 있었을 수 있으니 Console의 오류 기록과 함께 본다.
- 요약의 출력 상한에 걸린 호출 수. 0이 아니면 그 응답을 읽는다.
- 생성 속도: 메시지의 출력 토큰 ÷ `generation_time_seconds`. 초당 13.7토큰(8,192토큰 ÷ 600초)보다 충분히 빠른지 본다.
- 에이전트와 사용자 메시지의 `raw_data`에 추론 블록(`thinking_blocks`, `reasoning_content`)이 없는가.
- 요청에 `seed`와 `temperature`가 없는가: 실행 설정 파일의 모델 인자로 확인하고, 요청 본문은 0단계 이전의 로컬 가짜 서버 확인(위)을 근거로 한다.
- 요약에 "경고" 줄이 없고, 호출 기록의 합계와 메시지별 합산, τ²-bench 기록값이 맞는가 (끊긴 시행이 없으면 차이 $0).
- 실행 중 `eval.spend`가 늘어나는 비용을 보여 주는가.
- 실행 중 `results.json`이 시행이 끝날 때마다 갱신되는가 (실행 중 감시가 가능한지).
- 시뮬레이션 하나의 분당 호출 수와 호출당 평균 입력 토큰 (4단계의 `C`를 정하는 데 쓴다).

### 1단계 관찰: 추론 기본값 (측정에 쓰지 않음)

| 명령 | 예상 | 3배 상한 |
| --- | --- | --- |
| `--condition A --wiring-check` / 에이전트 인자 `'{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}'`(추론 기본값), 사용자 H / `0` / 1 / 1 / `wiring_d24_obs_thinking_default` | $0.05 | $0.15 |

기록할 것 (`docs/limitations.md`의 근거로 쓴다): 400이 나는가, 오류 없이 도는가, 응답 `raw_data`에 추론 블록이 오는가, 다음 호출에 그것이 빠지는가 (τ²-bench 변환 코드상 빠진다. 다음 호출에 쓰인 메시지 기록으로 확인한다).

### 1b단계: 도구 없는 호출 확인 (측정에 쓰지 않음)

| 명령 | 예상 | 3배 상한 |
| --- | --- | --- |
| `--condition E --wiring-gate block_writes --max-replans 0` / H / `11` / 1 / 1 / `wiring_d24_s1b_no_tools` | $0.03 | $0.10 |

과제 11은 개발 과제 중 정답 쓰기 호출이 `update_reservation_flights` 하나뿐인 과제다 (배선 확인용 과제를 고르는 데만 정답을 썼다). 모든 쓰기 호출을 막고 재계획 한도를 0으로 두면, 첫 차단 뒤 바로 도구 없는 호출(`tool_choice="none"`)이 나간다.

확인할 것: 실제 API가 `tool_choice="none"`을 받는가 (400 없음). 그 호출의 응답에 도구 호출이 있었는가. `raw_data.tool_call_guard`의 `no_tools_violation`과 떼어 낸 호출이 어떻게 기록되는가.

### 1단계 뒤: Console 청구액 대조 (사용자 결정 2026-12-21)

2단계로 가기 전에 우리 기록을 실제 청구액과 맞춰 본다. 대상은 위의 네 실행(연결 확인 2개, 추론 기본값 관찰, 1b단계)의 **합계**다. 실행 하나는 금액이 너무 작아 반올림만으로 10%를 넘을 수 있다.

1. 사용자가 1단계를 시작하기 전과 끝난 뒤에 Console의 비용을 읽어 준다. 가능하면 소수점 아래까지, 모델별 입력과 출력 토큰 수도 함께. 이 동안 같은 조직에서 다른 API 사용이 없어야 한다.
2. 우리 기록: `PYTHONUTF8=1 uv run python -m eval.spend d24_s1_A_connect d24_s1_builtin_connect wiring_d24_obs_thinking_default wiring_d24_s1b_no_tools`의 합계.
3. Console 값은 늦게 반영될 수 있다. 값이 더 변하지 않을 때 비교한다.
4. `|Console 증가분 - 우리 합계| ÷ Console 증가분`이 **10%를 넘으면 원인을 찾을 때까지 2단계로 가지 않는다.** 보는 순서: 반영 지연, 같은 조직의 다른 사용, 토큰 수 차이(실패했거나 기록되지 않은 호출), 단가 차이.
5. 10% 이하여도 두 값과 차이를 `docs/experiment-log.md`에 적는다.

### 2단계: 사용자 시뮬레이터 비교

| 명령 | 예상 | 3배 상한 |
| --- | --- | --- |
| `--condition A` / H / `0 1 3 4 5` / 1 / 1 / `d24_s2_A_userH` | $0.15 | $0.45 |
| `--condition A` / S / `0 1 3 4 5` / 1 / 1 / `d24_s2_A_userS` | $1.25 | $3.75 |

목적: Haiku 시뮬레이터가 쓸 만한지 확인한다. Sonnet은 한 달 예산을 넘으므로(반복 3회 기준 약 $144) 측정에 쓰지 않는다. 과제 5개로는 통과율을 비교할 수 없으므로 대화 기록을 사용자와 함께 읽는다: 시나리오에 없는 정보를 지어내는가, 역할을 벗어나는가, 정상적으로 대화를 끝내는가, 단계 수.

### 3단계: 변동 확인

| 명령 | 예상 | 3배 상한 |
| --- | --- | --- |
| `--condition A` / H / `0 1 3 4 5` / 3 / 1 / `d24_s3_A_repeat` | $0.45 | $1.35 |

`temperature`를 보내지 않으므로 시행이 결정적이지 않다. 같은 과제의 결과가 얼마나 갈리는지 보고 반복 수 k를 정한다 (기본 제안 3).

### 4단계: 개발 집합 기준선 (조건 A)

| 명령 | 예상 (k=3) | 3배 상한 |
| --- | --- | --- |
| `--condition A` / H / 개발 30개 / k / C / `d24_s4_A_dev` | $2.7 | $8.1 |

- 과제 ID: `PYTHONPATH="src;." uv run python -c "from eval.splits import dev_task_ids; print(' '.join(dev_task_ids()))"`의 출력을 `--task-ids`에 넣는다.
- 한 번에 돌린다. 중간에 끊기면 버리고 다시 돌린다 (위 "실행이 깨졌을 때").
- `C`: 1단계에서 잰 시뮬레이션 하나의 분당 요청 수 r과 분당 입력 토큰 t로 `C = min(RPM / r, ITPM / t)`의 절반 이하. 에이전트와 사용자 시뮬레이터가 모두 Haiku면 둘의 호출을 합쳐 센다.

### 5단계: 내장 에이전트 참고값

| 명령 | 예상 | 3배 상한 |
| --- | --- | --- |
| `--builtin-agent` / H / 개발 30개 / 1 / C / `d24_s5_builtin_dev` | $0.9 | $2.7 |

### 6단계: 조건 A 독립 반복 (잡음 바닥)

| 명령 | 예상 (k=3) | 3배 상한 |
| --- | --- | --- |
| `--condition A` / H / 개발 30개 / k / C / `d24_s6_A_dev_2` | $2.7 | $8.1 |

4단계와 설정이 같은 독립 실행이다. 결과표에서 A 대 A의 차이와 구간을 내서, 조건 간 차이가 이 잡음보다 큰지 본다. 예산이나 시간이 모자라면 다음 날로 미룬다.

## 합계

| | 예상 | 3배 상한 |
| --- | --- | --- |
| 0-6단계 (k=3) | 약 $8.3 | 약 $25 |

한 달 예산의 나머지(조건 B-E 개발 실행 약 $11, 최종 시험 약 $9, Haiku/Haiku 기준)와 합쳐도 100달러 안이다.
