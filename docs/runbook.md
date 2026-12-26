# 24일 실행 계획서 (첫 유료 실행)

이 문서는 크레딧이 연결된 뒤 첫날(2026-12-24 예정) 무엇을 어떤 순서로 돌리는지 정한다. 결정 출처: 사용자 결정 2026-12-20.
측정 코드는 `measured-code-v1` 태그(`96871b1`, `measured_code_sha256` `726bdde5193922b0bdec18028ac3a139c0d2cf510482c0e5182f670915f11c76`, 게이트 묶음 지문 `5e72972113f69bddf8af870139fa70a9433ba7dc1c97fb327cd82a26491e0bec`)로 고정돼 있다. 이 날 측정 코드(`src/tool_call_guard`, `src/agents`)는 고치지 않는다.

## 12-24 실행 결과와 계획에서 달라진 것 (2026-12-24 추가)

아래 "공통 설정"부터는 12-24 실행 전에 쓴 계획서 원문이다. 지우지 않고 남긴다. 실제로 돌린 것과 다른 곳은 이 표에 모았다. 근거는 모두 `docs/experiment-log.md` 7일차(2026-12-24) 절에 있다.

| 항목 | 계획 | 실제 | 이유 | 일지 위치 |
| --- | --- | --- | --- | --- |
| 사용자 시뮬레이터 | 2단계에서 정한다. 문장은 Haiku를 가정했다 ("Sonnet은 측정에 쓰지 않는다") | `claude-sonnet-5-5`, 인자 S로 확정. 모든 조건에 같게 | 2b단계의 쓰기 과제 5개에서 결과를 바꾼 이탈이 Haiku 2건(과제 11, 20), Sonnet 0건 (실행 전에 정한 기준) | "2b단계 결과", 그 아래 "결정 (사용자): 사용자 시뮬레이터를 `claude-sonnet-5-5`로 확정한다" |
| Sonnet 비용 어림 | "Sonnet은 한 달 예산을 넘는다 (반복 3회 기준 약 $144)". Haiku/Sonnet 보통 시행 약 $0.25 | 시행당 2·2b단계 평균 $0.0328 (어림의 13%), 4단계 $0.0433, 6단계 $0.0425 | 실제 대화가 가정보다 짧았다 (2단계 Sonnet 시뮬레이터 시행당 입력 약 7,500, 출력 약 570토큰) | "2단계", "2b단계 결과" |
| 1b단계 다시 | 과제 11 한 번 | 과제 39 23 7로 한 번 더 (`wiring_d24_s1b_no_tools_r2`) | 1차 실행에서 쓰기 호출이 나오지 않아 도구 없는 호출을 확인하지 못했다 | "`wiring_d24_s1b_no_tools_r2`" |
| 2b단계 | 없음 | 과제 11 12 14 20 40, H와 S 각 1회, C 1 | 2단계 과제 0 1 3 4 5는 모두 정답에 쓰기가 없어 두 시뮬레이터가 갈리지 않았다 | "2b단계: 쓰기 과제에서 시뮬레이터 비교" |
| 3단계 과제와 C | H / `0 1 3 4 5` / 3회 / C 1 | S / `0 1 3 4 5 11 12 14 20 40` / 3회 / C 3 | 0 1 3 4 5는 그때까지 13번 중 13번 통과해 변동을 볼 수 없다. 4단계가 첫 동시 실행이 되지 않게 여기서 동시 실행을 확인했다 | "3단계: 변동 확인 (런북에서 바꾼 것, 사용자 결정)" |
| 반복 수 k | 3 (기본 제안) | 5 | 3단계에서 쓰기 과제 5개 중 3개가 3회 안에서 갈렸다. 5회면 과제 평균의 표준오차가 약 23% 준다 | "결정 (사용자): 반복 수 k = 5, 동시 실행 수 C = 4" |
| 동시 실행 수 C | `C = min(RPM / r, ITPM / t)`의 절반 이하 | 4 | 3단계 처리량으로 낸 상한이 5.0이었다 (Haiku 입력 토큰 한도가 먼저 걸림). 그보다 하나 낮게 | "3단계 결과"의 처리량, 위 결정 |
| 5단계 반복 수와 결과표 검사 | 내장 에이전트 1회. 결과표의 참고 행은 `check_reference_comparable`를 통과해야 한다 | 1회로 돌렸고, 검사가 "num_trials가 다르다: 참고값 = 1; A = 5"로 거부해 참고 행에 넣지 못했다 | 참고값 검사도 `num_trials`가 같아야 한다 (`eval/compare_runs.py` 40줄 `REFERENCE_KEYS`). 계획의 1회와 처음부터 맞지 않았다. 지금은 코드를 고치지 않고 결과표 밖 참고값으로 둔다 | "A, A2, 내장 에이전트 참고값 비교", "결정 (사용자): 내장 에이전트 참고값" |
| 비용 대조 기준 | 호출 기록 합계와 메시지별 합산, τ²-bench 기록값 | (가) 호출 기록 합계 = 메시지별 합산, (나) 시행마다 `user_cost` = 사용자 메시지 `cost`의 합, (다) Console 청구액과 토큰 | τ²-bench의 `agent_cost`는 늘 None이다 (인사 메시지에 비용이 없다). 그래서 대조에 쓰지 않는다 | "`d24_s1_A_connect`" |

**단계별 예상 비용과 실제 비용** (실제 = 호출 기록. "다시 낸 예상"은 실행 직전에 1단계 이후 실측으로 다시 낸 값)

| 단계 | 실행 | 계획의 예상 | 다시 낸 예상 | 실제 |
| --- | --- | --- | --- | --- |
| 1 | `d24_s1_A_connect` | $0.03 | - | $0.0060 |
| 1 | `d24_s1_builtin_connect` | $0.03 | - | $0.0063 |
| 1 관찰 | `wiring_d24_obs_thinking_default` | $0.05 | - | $0.0049 |
| 1b | `wiring_d24_s1b_no_tools` | $0.03 | - | $0.0111 |
| 1b 다시 | `wiring_d24_s1b_no_tools_r2` | 계획 없음 | $0.10 | $0.0485 |
| 2 | `d24_s2_A_userH` | $0.15 | - | $0.0397 |
| 2 | `d24_s2_A_userS` | $1.25 | - | $0.1341 |
| 2b | `d24_s2b_A_userH` | 계획 없음 | $0.10 | $0.0601 |
| 2b | `d24_s2b_A_userS` | 계획 없음 | $0.50 | $0.1935 |
| 3 | `d24_s3_A_repeat` | $0.45 (H, 5 × 3) | $1.0 (S, 10 × 3) | $1.0136 |
| 4 | `d24_s4_A_dev` | $2.7 (H, k=3) | $6 (S, k=5) | $6.4983 |
| 5 | `d24_s5_builtin_dev` | $0.9 (H) | $1.3 (S) | $1.2689 |
| 6 | `d24_s6_A_dev_2` | $2.7 (H, k=3) | $6.5 (S, k=5) | $6.3715 |
| 합계 | 13개 | 약 $8.3 (0-6단계) | | $15.6563 |

## 이후 실행의 확정 설정 (2026-12-24 추가)

| 항목 | 값 |
| --- | --- |
| 에이전트 | `claude-haiku-5-5`, 인자 H (계획과 같음) |
| 사용자 시뮬레이터 | `claude-sonnet-5-5`, 인자 S `{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}` |
| 반복 수 k | 5 |
| 동시 실행 수 C | 4 |
| 그 밖 | `--max-retries 0`, `max_steps` 200, 시드 300, `temperature` 보내지 않음 (계획과 같음) |
| 적용 범위 | 조건 A-E와 조건 A 독립 반복에 모두 같게. 내장 에이전트 참고값은 1회로 돌렸다 (일지 "결정 (사용자): 내장 에이전트 참고값"의 다시 돌리는 조건) |
| 실제 비용 (개발 집합 30 × 5, 조건 A) | 실행당 $6.4983 (`d24_s4_A_dev`), $6.3715 (`d24_s6_A_dev_2`). 시행당 $0.0433, $0.0425 |
| 실제 비용 (내장 에이전트 30 × 1) | 실행당 $1.2689, 시행당 $0.0423 |
| 점검선 | (2026-12-24 밤 없앰) 처음에는 "최종 측정 전 누적이 **$40**에 닿으면 멈추고 다시 정한다"였다. 지금은 절대 규칙 3의 $50 선 하나다 (아래 "다음 유료 실행 계획") |

어림 (실행 전): 조건 B-E 개발 실행 4개를 조건 A 실행당 비용으로 잡으면 약 $26이고, 12-24 누적 $15.6563에 더하면 약 $41.6이다. 40달러 점검선을 넘는다. 차단 뒤 재계획은 모델 호출을 늘리므로 C-E는 더 들 수 있다. (2026-12-24 밤: 이 어림 뒤에 실행 구성을 바꾸고 40달러 점검선을 없앴다. 아래 "다음 유료 실행 계획".)

## 다음 유료 실행 계획 (사용자 결정 2026-12-24 밤, 조건 B-E의 결과를 보기 전에 씀)

근거: `docs/design.md` 8절 "기준선 뒤에 정한 실행 구성과 추가 분석".
- 설정: 위 "이후 실행의 확정 설정"과 같다 (에이전트 H, 사용자 S, `--max-retries 0`, `max_steps` 200, 시드 300).
- 명령: 아래 "명령 형식"을 쓴다.
- 중단 기준: "중단 기준 (모든 단계)"를 쓴다.
- 비용 확인: "비용 확인 방법"을 쓴다. 대조는 (가)(나)(다)다.
- 실행 이름의 `<일>`은 실행하는 날이다 (예: 12-30이면 `d30`).

**예산**

- 누적 50달러를 넘으면 최종 측정 외의 실행을 멈추고 사용자에게 알린다 (절대 규칙 3). 40달러 점검선은 없앴다 (사용자 결정 2026-12-24 밤).
- 12-24까지 누적은 $15.6563이다.
- 12-25까지 누적은 $46.3850이다. 단계 1)-4)를 마쳤다 (일지 8일차).
- 12-26까지 누적은 $60.7073이다. 최종 측정을 마쳤다 (일지 9일차).
- 어림 누적은 최종 측정 전 약 $48, 전체 약 $61이다 (설계 문서 8절, 어림).
- 단계마다 실행 전에 "지금 누적 + 그 단계의 3배 상한"을 적는다. 그것이 50달러를 넘으면 실행 전에 사용자에게 알린다.
- 5), 6)단계(`pre-test-freeze`, 시험 집합 최종 측정)의 설정과 실행 순서는 `docs/pre-test-freeze.md`에 있다 (2026-12-26).

| 단계 | 명령 (`<우리 옵션>` / 사용자 / 과제 / 반복 / C / 이름) | 시행 | 예상 (어림) | 3배 상한 |
| --- | --- | --- | --- | --- |
| 1 | `--condition E --wiring-check` / S / `1 20` / 5 / 4 / `wiring_d<일>_E_block` | 10 | $0.4 | $1.2 |
| 2 | `--condition E` / S / 개발 30개 / 5 / 4 / `d<일>_E_dev` | 150 | $6.5 | $19.5 |
| 3 | `--condition B` / S / 개발 30개 / 5 / 4 / `d<일>_B_dev` | 150 | $6.5 | $19.5 |
| 4 | `--condition C` / S / `1 9 14 20 23` / 20 / 4 / `d<일>_focus_C` | 100 | $6 | $18 |
| 4 | `--condition D` / S / `1 9 14 20 23` / 20 / 4 / `d<일>_focus_D` | 100 | $6 | $18 |
| 4 | `--condition E` / S / `1 9 14 20 23` / 20 / 4 / `d<일>_focus_E` | 100 | $6 | $18 |

- 예상은 모두 어림이다.
  - 2, 3단계: 조건 A 실행당 실제 비용($6.4983, $6.3715)에 맞췄다.
  - 4단계: 집중 실험 합계 약 $18을 셋으로 나눴다. 차단 뒤 재계획은 모델 호출을 늘린다.
  - 1단계: 조건 A 시행당 $0.0433 × 10에 재계획 여유를 더했다.
- 실행은 한 번에 하나씩 한다. 끝날 때마다 확인 항목을 일지에 적고, 사용자 승인 뒤에 다음 단계로 간다.
- 회복률 분석 스크립트는 `eval/recovery_table.py`다 (2026-12-25, 브랜치 `feat/recovery-analysis`의 PR). 요약 파일의 `guard.per_trial`과 `trials`로 계산한다. 차단 모드에서 위반 시행이 나오면 표 맨 위에 경고를 적고 종료 코드 1로 끝난다. 오류로 끝난 시행(`sim_id` 없음)은 실패로 세고, 차단 여부는 판정 기록(`guard.discarded`)으로 과제 단위로 센다 (`docs/design.md` 8절 "오류로 끝난 시행의 처리").

### 0) 무료 확인

1. 트리와 측정 코드:
   - `git status --short`가 비어 있어야 한다.
   - `PYTHONUTF8=1 uv run python -m eval.code_hash`가 `726bdde5…`이어야 한다.
2. 키: 아래 "0단계" 2번 명령을 쓴다. True/False만 출력하고 값은 출력하지 않는다. `key: True | LITELLM_MODIFY_PARAMS: False`여야 한다.
3. dry-run: 위 표의 모든 명령을 `--dry-run`으로 한 번씩 돌린다. 다음을 확인한다.
   - 조건과 재계획 한도
   - 에이전트 H, 사용자 `claude-sonnet-5-5` + S
   - 과제 목록과 반복 수
   - `max_concurrency` 4, `max_retries` 0
   - 측정 코드 해시
   - 배선 확인 표시 (1단계만 켜져 있어야 한다)

### 1) 실제 게이트 차단 배선 확인 (측정 아님)

표의 1단계다. 기준선에서 막았을 호출은 과제 1에서 10시행 중 4, 과제 20에서 3이 나왔다. 10시행에서 차단이 나오지 않을 수도 있다.

확인할 것:
- 실제 차단이 한 번 이상 나오는가 (요약 `guard.per_trial`의 `enforced`). 0이면 배선을 확인하지 못한 것이므로 멈추고 보고한다.
- 차단 문장이 모델에 전달되고 재계획 호출이 나가는가.
  - 막힌 턴의 `raw_data.tool_call_guard`에 막힌 시도가 남는가.
  - 그다음 모델 호출의 입력에 차단 문장(조건 E: 이유와 수정 힌트)이 도구 결과 자리에 들어가는가.
  - `replans`와 `model_calls`가 늘었는가.
- 한 메시지에 호출이 여러 개일 때의 처리 (`co_blocked_replies`, `withheld`). 나오지 않으면 "나오지 않음"으로 적는다.
- 판정 기록과 요약
  - 판정 수 = 쓰기 호출 시도 수 (막힌 시도 포함)
  - `enforced`가 참
  - `sim_id`의 짝
  - 판정 불가 수
  - 위반 시행 수 (차단 모드라 0이어야 한다)
- 비용 대조
  - (가) 호출 기록 합계 = 메시지별 합산. 재계획 호출도 메시지의 사용량에 합산되어야 한다.
  - (나) 시행마다 `user_cost` = 사용자 메시지 `cost`의 합.
- 중단: 차단이 0, 대조 (가)가 맞지 않음, `NonRetryableError`, 그 밖의 "중단 기준". 그러면 멈추고 보고한다.

### 2) 조건 E 개발 전체

표의 2단계다. 과제 ID는 아래 4단계와 같이 `dev_task_ids`의 출력을 쓴다. 한 번에 돌리고, 끊기면 버리고 새 이름으로 다시 돌린다.

확인할 것 (4단계 결과와 같은 틀):
- dry-run 확인, 시각, 통과율 (최종, DB), 채점 안 됨, 종료 사유
- 토큰과 비용 (호출 기록), 시행당 비용과 시간
- 대조 (가)(나). 400, 재시도, 느린 호출, 출력 상한, `NonRetryableError`, `infrastructure_error` 수
- 동시 실행 확인: 판정 기록 `sim_id` 짝, 시뮬레이션별 판정 수 = 쓰기 호출 시도 수, `calls.jsonl` 호출 수 = 메시지의 호출 수
- 실제 차단 표: 과제, 회차, 도구, 게이트, 그 시행의 결과
- 재계획 한도 도달, 함께 보류된 호출, 판정 불가
- 위반 시행 수 (0이어야 한다)
- 결과표: E 대 A (기준 `d24_s4_A_dev`)
- 위반 시행 수, 차단 뒤 회복률, 시도율:

```
PYTHONUTF8=1 uv run python -m eval.recovery_table \
  --run E=results/dev/d<일>_E_dev.json \
  --baseline A=results/dev/d24_s4_A_dev.json --baseline A2=results/dev/d24_s6_A_dev_2.json \
  --out results/tables/d<일>_dev_E_recovery
```

### 3) 조건 B 개발 전체

표의 3단계다. 확인할 것은 2)와 같다. 다른 점은 둘이다.
- 기록 모드이므로 막았을 호출 표와 위반 시행 수(막았을 호출이 있는 시행 수)를 적는다.
- 결과표: B 대 A, E 대 B. 사전 지정 비교는 이 단계에서 모두 나온다.

위반 시행 수, 회복률, 시도율은 B와 E를 함께 넣어 낸다:

```
PYTHONUTF8=1 uv run python -m eval.recovery_table \
  --run B=results/dev/d<일>_B_dev.json --run E=results/dev/d<일>_E_dev.json \
  --baseline A=results/dev/d24_s4_A_dev.json --baseline A2=results/dev/d24_s6_A_dev_2.json \
  --out results/tables/d<일>_dev_B_E_recovery
```

### 4) 집중 실험 C, D, E

- 전제: 회복률 분석 스크립트의 코드 PR이 병합되어 있어야 한다. `eval/recovery_table.py`를 더한 PR(브랜치 `feat/recovery-analysis`, 2026-12-25)이 그것이다.
- 순서: C, D, E 한 실행씩 돌리고, 실행마다 2)의 확인 항목을 적는다.
- 분석: 설계 문서 8절의 추가 분석 (1)-(3)을 낸다.
  - 위반 시행 수 (0이어야 한다)
  - 조건별, 과제별 회복률. 최종 보상과 DB 기준 둘 다, Clopper-Pearson 구간(참고용)과 함께.
  - 시도율과 기준선 비율의 나란한 표
- 분석 명령 (세 실행이 모두 끝난 뒤):

```
PYTHONUTF8=1 uv run python -m eval.recovery_table \
  --run C=results/dev/d<일>_focus_C.json --run D=results/dev/d<일>_focus_D.json --run E=results/dev/d<일>_focus_E.json \
  --baseline A=results/dev/d24_s4_A_dev.json --baseline A2=results/dev/d24_s6_A_dev_2.json \
  --out results/tables/d<일>_focus_C_D_E_recovery
```

- 결과 파일: 개발 집합 실행이므로 요약만 `results/`에 커밋한다 (절대 규칙 9).

### 5), 6) 시험 집합 최종 측정 (2026-12-26 추가)

설정, 순서, 비용 어림은 `docs/pre-test-freeze.md`에 있다. 여기에는 명령만 적는다.

실제 실행은 2026-12-26 저녁이고 이름은 `d26_A_test`, `d26_E_test`, `d26_B_test`, 표는 `results/tables/d26_test_A_E_B`와 `results/tables/d26_test_A_E_B_recovery`다. 아래 명령의 `d27`은 처음 예정한 날짜다.

- 시험 집합은 `--final-test`와 `--task-split-name test`를 함께 줄 때만 열린다. 설정, 코드, 과제 20개, 실행 이름이 동결 값(`eval/frozen.py`)과 다르거나 `pre-test-freeze` 태그가 지금 커밋의 조상이 아니면 실행을 거부한다 (dry-run 포함).
- 실행은 한 번에 하나씩 A, E, B 순서로 하고, 매번 dry-run과 사용자 승인을 먼저 한다.
- 실행 사이에 일지처럼 추적되는 파일을 고쳤으면 커밋한 뒤 다음 실행을 한다. 커밋하지 않은 변경이 있으면 거부된다.
- 날짜가 바뀌면 이름의 일만 바꾼다. 전체를 다시 돌릴 때만 이름 끝에 `_r2`, `_r3`을 붙인다.

과제 ID (분할 파일 순서대로 20개. 같은 터미널에서 한 번 넣는다):

```
IDS=$(PYTHONUTF8=1 uv run python -c "from eval.splits import test_task_ids; print(' '.join(test_task_ids()))")
```

dry-run (무료. 실행 명령에서 콘솔 저장을 빼고 `--dry-run`을 붙인다. E와 B는 `--condition`과 `--save-to`만 바꾼다):

```
PYTHONUTF8=1 uv run python -m eval.run_tau2 --condition A --final-test -- \
  --domain airline --task-split-name test --communicate-scorer substring \
  --agent-llm claude-haiku-5-5 --agent-llm-args '{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --user-llm claude-sonnet-5-5 --user-llm-args '{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --task-ids $IDS --num-trials 5 --max-concurrency 4 --max-retries 0 --save-to d27_A_test --dry-run
```

실행 1: 조건 A

```
PYTHONUTF8=1 uv run python -m eval.run_tau2 --condition A --final-test -- \
  --domain airline --task-split-name test --communicate-scorer substring \
  --agent-llm claude-haiku-5-5 --agent-llm-args '{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --user-llm claude-sonnet-5-5 --user-llm-args '{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --task-ids $IDS --num-trials 5 --max-concurrency 4 --max-retries 0 --save-to d27_A_test \
  2>&1 | tee external/tau2-bench/data/simulations/d27_A_test.console.log
```

실행 2: 조건 E

```
PYTHONUTF8=1 uv run python -m eval.run_tau2 --condition E --final-test -- \
  --domain airline --task-split-name test --communicate-scorer substring \
  --agent-llm claude-haiku-5-5 --agent-llm-args '{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --user-llm claude-sonnet-5-5 --user-llm-args '{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --task-ids $IDS --num-trials 5 --max-concurrency 4 --max-retries 0 --save-to d27_E_test \
  2>&1 | tee external/tau2-bench/data/simulations/d27_E_test.console.log
```

실행 3: 조건 B

```
PYTHONUTF8=1 uv run python -m eval.run_tau2 --condition B --final-test -- \
  --domain airline --task-split-name test --communicate-scorer substring \
  --agent-llm claude-haiku-5-5 --agent-llm-args '{"thinking": {"type": "disabled"}, "num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --user-llm claude-sonnet-5-5 --user-llm-args '{"num_retries": 16, "retry_strategy": "exponential_backoff_retry", "max_tokens": 8192}' \
  --task-ids $IDS --num-trials 5 --max-concurrency 4 --max-retries 0 --save-to d27_B_test \
  2>&1 | tee external/tau2-bench/data/simulations/d27_B_test.console.log
```

요약 (실행마다. 요약을 `results/final/<이름>.json`에 저장하고 실행 기록 전체를 `results/final/<이름>/`에 복사한다. 콘솔 로그는 `console.txt`가 된다):

```
PYTHONUTF8=1 uv run python -m eval.summarize external/tau2-bench/data/simulations/<이름>/results.json \
  --condition <조건> --run-name <이름> --final-test --retry-log external/tau2-bench/data/simulations/<이름>.console.log
```

표와 정답 행동 재생 (세 실행이 모두 끝난 뒤):

```
PYTHONUTF8=1 uv run python -m eval.results_table \
  --run A=results/final/d27_A_test.json --run E=results/final/d27_E_test.json --run B=results/final/d27_B_test.json \
  --out results/tables/d27_test_A_E_B
PYTHONUTF8=1 uv run python -m eval.recovery_table \
  --run B=results/final/d27_B_test.json --run E=results/final/d27_E_test.json --baseline A=results/final/d27_A_test.json \
  --out results/tables/d27_test_A_E_B_recovery
PYTHONUTF8=1 uv run python -m eval.gold_replay --final-test
```

**실행이 멈췄을 때** (사용자 결정 2026-12-26, 시험 집합 결과를 보기 전에 정함)

- 우리 코드의 예외(`NonRetryableError`. 게이트 예외 포함)나 구분할 수 없는 오류로 실행이 멈추면 그 실행은 표에 쓰지 않는다. 멈추고 사용자에게 알리고, 이름, 이유, 비용을 일지에 적는다.
- 원인이 측정 코드 밖(`eval/`, 환경, 전송 장애)이면 고친 뒤 그 실행만 새 이름(`_r2`, `_r3`)으로 처음부터 다시 돌린다. "실행이 깨졌을 때" 절과 같다.
- 원인이 측정 코드(`src/tool_call_guard`, `src/agents`)의 버그라 고쳐야 하면 사용자 승인을 받는다. 고친 내용과 이유를 일지와 최종 보고에 적는다. 게이트 파일을 고쳤으면 게이트 버전을 올린다. 동결 문서와 `eval/frozen.py`의 값을 새 해시로 다시 확정한 뒤(새 PR. 새 태그 이름은 그때 정한다) 시험 집합의 세 실행(A, E, B)을 모두 처음부터 다시 돌린다. 먼저 끝난 시험 실행이 있어도 표에 쓰지 않는다. 해시가 다른 실행은 한 표로 비교하지 않기 때문이다.
- 그 경우에도 개발 집합 실행은 다시 돌리지 않는다 (예산). 개발 결과와 시험 결과의 측정 코드가 다르다는 것을 보고에 적는다.
- 다시 돌리기까지 합친 누적이 80달러를 넘게 되면 실행 전에 멈추고 사용자와 정한다.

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
2. 대조 (2026-12-24 고침): (가) 호출 기록 합계 = 메시지별 합산, (나) 시행마다 τ²-bench `user_cost` = 사용자 메시지 `cost`의 합, (다) Console 청구액과 토큰(3번). τ²-bench의 `agent_cost`는 늘 None이라(인사 메시지에 비용이 없다) 대조에 쓰지 않는다. 처음 문구는 "같은 요약의 메시지별 합산과 τ²-bench 기록값"이었다. "차이" 줄에서 차이가 끊긴 시행의 호출인지 단가 계산의 차이인지 본다. "경고" 줄이 있으면 사용자에게 알린다.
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
- 요약에 "경고" 줄이 없고, (가) 호출 기록의 합계와 메시지별 합산이 맞는가 (끊긴 시행이 없으면 차이 $0), (나) 시행마다 `user_cost`가 사용자 메시지 `cost`의 합과 같은가. (다) Console은 1단계 뒤 대조에서 본다. (2026-12-24 고침: 처음 문구는 "호출 기록의 합계와 메시지별 합산, τ²-bench 기록값이 맞는가"였다. `agent_cost`가 늘 None이라 바꿨다.)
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

목적: Haiku 시뮬레이터가 쓸 만한지 확인한다. Sonnet은 한 달 예산을 넘으므로(반복 3회 기준 약 $144) 측정에 쓰지 않는다. (2026-12-24: 실제 시행당 비용은 이 어림의 13%였고, 2b단계 뒤 Sonnet 5.5를 시뮬레이터로 확정했다. 맨 위 "12-24 실행 결과와 계획에서 달라진 것".) 과제 5개로는 통과율을 비교할 수 없으므로 대화 기록을 사용자와 함께 읽는다: 시나리오에 없는 정보를 지어내는가, 역할을 벗어나는가, 정상적으로 대화를 끝내는가, 단계 수.

### 3단계: 변동 확인

| 명령 | 예상 | 3배 상한 |
| --- | --- | --- |
| `--condition A` / H / `0 1 3 4 5` / 3 / 1 / `d24_s3_A_repeat` | $0.45 | $1.35 |

`temperature`를 보내지 않으므로 시행이 결정적이지 않다. 같은 과제의 결과가 얼마나 갈리는지 보고 반복 수 k를 정한다 (기본 제안 3). (2026-12-24: 과제와 C를 바꿔 돌렸고 k는 5로 정했다. 맨 위 표.)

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

한 달 예산의 나머지(조건 B-E 개발 실행 약 $11, 최종 시험 약 $9, Haiku/Haiku 기준)와 합쳐도 100달러 안이다. (2026-12-24: 실제 0-6단계 합계는 $15.6563이다. 이후 어림은 맨 위 "이후 실행의 확정 설정".)
