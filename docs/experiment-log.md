# 실험 일지

하루에 한 항목. 그날 한 일, 결정한 것과 이유, 실패한 시도, 그리고 그날 병합한 코드가 무엇을 왜 하는지 한 단락으로 적는다.

## 비용 누적

| 날짜 | 명령 | 과제 수 × 반복 | 모델 | 비용(USD) | 누적(USD) |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

한도: 100달러. 50달러는 최종 측정용으로 남긴다.

---

## 0일차 (2026-12-17, 준비)

**한 일**

- 환경 확인: git 2.56.1, uv 0.13.17.
- git 레포 초기화, GitHub(`dahunee1111/Tool-Call-Guard`)에 첫 커밋 push. 레포 이름의 대소문자가 바뀌어 원격 URL을 새 주소로 고쳤다.
- `external/tau2-bench`에 τ²-bench 클론 (커밋 `c93a161`), `uv sync` 성공 (Python 3.12.16, Windows에서 문제없음 → WSL 불필요).
- `tau2 run --domain airline --benchmark none --num-tasks 2 --num-trials 1 --dry-run`으로 실행 계획 출력 확인. API 호출 없음, 비용 0.

**결정한 것과 이유**

- 공식 분할을 쓴다: train 30 = 개발 집합, test 20 = 시험 집합. 다른 연구와 같은 기준으로 비교할 수 있어서다 (사용자 결정). CLAUDE.md, README.md, plan-summary.md를 고쳤다.
- 개발 실행에는 항상 `--task-split-name train`을 붙인다. 기본값 `base`는 시험 과제를 포함한다.
- 소통 채점(`gpt-5.5`)은 보상에 곱해진다. 개발 집합 30개 모두 해당하고, 판정 모델을 실제로 부르는 과제는 5개. `--communicate-scorer substring`으로 LLM 없이 채점할 수 있다. 어느 채점기를 쓸지는 아직 정하지 않았다 (design.md 2절).
- 사용자에게는 한국어로 답한다 (CLAUDE.md에 추가).
- 5번 작업: design.md "환경 이해" 절에 도구 14개의 읽기/쓰기 구분과 쓰기 규칙 표를 원문 줄 번호와 함께 정리했다.
- 계획 변경 (사용자 결정): 에이전트 루프는 LangGraph로 직접 구현, 가드 서버(FastAPI)와 MCP 프록시를 핵심 범위로, 비교 조건은 A-E 다섯 개(자기점검 제외), 실행 기록 뷰어는 종료 후 선택 작업.
- 조건 A = 우리 LangGraph 루프에서 게이트만 끈 것. τ²-bench 내장 에이전트는 루프 검증용 참고값으로 개발 집합에서 한 번만 돌린다. 모든 조건이 같은 루프를 써야 차이가 게이트와 프롬프트에서만 나온다.
- 중간에 멈춘 시행은 원자료에 "채점 안 됨"으로 두고, 집계에서는 최종 점수와 DB 점수 모두 실패로 센다. 조건별 중간 종료 수를 따로 보고한다.
- 비용은 메시지별 사용량 합산. 유료 첫 실행 때 τ²-bench 기록값과 대조한다.
- 결과 파일: 개발 실행은 요약만, 최종 측정은 전체 기록을 `results/`에 커밋한다.

- Ollama 0.40.23 설치 (winget이 없어 ollama.com 공식 설치 파일 사용, 서명 확인: Ollama Inc.). 로컬 모델 `qwen3:4b-instruct-2507-q4_K_M` (2.5GB, 도구 호출 지원) 다운로드. GPU: RTX 3060 Ti 8GB.
- limitations.md 4절: train 정답 행동으로 수하물 합산 여부와 왕복 경로 확인 방법을 관찰했다. 둘 다 train으로 확정되지 않아 "어떤 해석으로도 위반일 때만 차단"으로 설계했다.

**로컬 모델 컨텍스트 길이**

| 항목 | 값 | 확인 방법 |
| --- | --- | --- |
| Ollama 기본 적용값 | **4,096** | 옵션 없이 호출 후 `ollama ps`의 CONTEXT |
| 에이전트 시작 입력 (시스템 프롬프트 + 도구 14개 정의 + 사용자 한 문장) | **4,842 토큰** | LiteLLM으로 실제 호출, `usage.prompt_tokens` (Qwen 토크나이저) |
| 32,768 설정 시 | 7.9GB, CPU 19% / GPU 81% (VRAM 초과) | `ollama ps` |
| 24,576 설정 시 | 6.3GB, GPU 100% | `ollama ps` |
| 16,384 설정 시 | 5.1GB, GPU 100% | `ollama ps` |
| **채택값** | **24,576** | 대화에 약 19,700 토큰이 남는 가장 큰 값 중 GPU에 다 올라가는 값 |

- 기본값 4,096으로 돌리면 시작 입력부터 잘린다. 실행 명령에 반드시 `num_ctx`를 넣는다.
- 설정 방법: `--agent-llm-args`와 `--user-llm-args`에 `"num_ctx": 24576`. LiteLLM이 Ollama 옵션으로 넘기는 것을 `ollama ps`로 확인했다. 에이전트와 사용자 시뮬레이터 값을 같게 둔다 (다르면 Ollama가 모델을 매번 다시 올린다).
- 대화가 24,576을 넘으면 Ollama가 오류 없이 입력 일부(시스템 프롬프트 포함 가능)를 잘라 낼 수 있다. 실행 후 호출별 입력 토큰 수를 확인해 한도에 닿은 호출이 있는지 본다.

**로컬 연결 점검 실행 (6번 작업)**

명령 (`external/tau2-bench`에서):

```
PYTHONUTF8=1 uv run tau2 run --domain airline --benchmark none --task-split-name train \
  --num-tasks 2 --num-trials 1 --communicate-scorer substring \
  --agent-llm ollama_chat/qwen3:4b-instruct-2507-q4_K_M --agent-llm-args '{"temperature": 0.0, "num_ctx": 24576}' \
  --user-llm  ollama_chat/qwen3:4b-instruct-2507-q4_K_M --user-llm-args  '{"temperature": 0.0, "num_ctx": 24576}' \
  --max-concurrency 1 --save-to local_smoke_qwen3-4b
```

| 과제 | 종료 | 메시지 | 보상 | DB | 소통 | 에이전트 호출 / 입력 / 출력 토큰 | 사용자 호출 / 입력 / 출력 토큰 | 최대 입력 토큰 | 시간 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 사용자 종료 | 10 | 1.0 | 1.0 | 1.0 | 4 / 20,647 / 292 | 4 / 3,676 / 246 | 5,313 | 16.7초 |
| 1 | 최대 단계(200) | 201 | 0.0 | 없음 | 없음 | 100 / 1,345,150 / 5,915 | 97 / 842,298 / 9,400 | 21,645 | 288.7초 |

- 비용: 0달러 (로컬 모델). 누적 비용 변화 없음.
- 두 과제 모두 train(ID 0, 1). 전체 5분 14초.
- 과제 0: 에이전트가 상담원 연결로 끝냈고, 이 과제의 정답 행동이 비어 있어 통과로 채점됐다.
- 과제 1: 조회 3번 뒤 에이전트와 사용자 시뮬레이터가 같은 문장을 반복하다 200단계에 걸렸다. 4B 모델의 한계로 보며, 연결 점검이 목적이라 그대로 둔다.
- 최대 입력 21,645 토큰은 한도 24,576의 88%다. 이번에는 넘지 않았지만 반복이 길어지면 넘을 수 있다.

**실패한 시도**

- 첫 실행이 4초 만에 `UnicodeEncodeError: 'cp949'`로 실패했다. Windows 기본 인코딩으로 결과 파일에 `—`를 쓰다 난 오류다. 모델 호출 전이었다. 빈 `results.json`을 지우고 `PYTHONUTF8=1`(파이썬 UTF-8 모드)로 다시 돌려 해결했다. τ²-bench 코드는 고치지 않았다. **Windows에서는 모든 실행에 `PYTHONUTF8=1`이 필요하다.**

**실행 기록에서 알게 된 점 (7번 작업에 반영할 것)**

- 시간 내 끝나지 않은 시행(`max_steps` 등)은 `reward_info`에 0점만 있고 `reward_breakdown`(DB, 소통)이 비어 있다. 기록 코드는 이 경우를 "채점 안 됨"으로 따로 표시해야 한다. DB 점수를 0으로 채우면 DB 점수만의 결과가 왜곡된다.
- 토큰과 비용은 메시지마다 `usage`(`prompt_tokens`, `completion_tokens`)와 `cost`로 남는다. 시행 단위 `agent_cost`와 `agent_usage`는 이번 실행에서 비어 있었다(`user_cost`는 0.0). 합계는 메시지 단위에서 직접 더해야 한다.
- 결과 파일에는 실행한 과제의 정의(`tasks`)가 통째로 들어 있다. 시험 집합 실행 기록 파일을 열면 시험 과제 정의를 보게 되므로, 최종 측정 전에는 열지 않는다.

**오늘 병합한 코드 설명**

코드 없음. 문서 골격과 설정만 커밋했다.

## 1일차 (2026-12-18)

**한 일**

- τ²-bench가 어떤 예외를 `infrastructure_error`로 분류하는지 코드로 확인했다: `NonRetryableError`를 뺀 모든 예외가 시행째 최대 3번 재시도되고, 끝내 실패하면 `infrastructure_error`가 된다. 오케스트레이터는 에이전트 예외를 잡지 않는다. 재시도 기록은 결과 파일에 남지 않는다. 오류 시행 규칙과 함께 design.md 측정 절에 적었다.
- 시험 집합 동결 절차(`pre-test-freeze` 태그)를 CLAUDE.md에 적었다.
- 7번 작업: 프로젝트 뼈대(`pyproject.toml`), 분할 로더(`eval/splits.py`), 실행 기록 요약(`eval/records.py`, `eval/summarize.py`)과 테스트 22개.
- 0일차 로컬 실행을 요약해 `results/dev/2026-12-17_local_smoke_qwen3-4b.json`에 저장했다. (같은 날 4단계 검토 반영으로 `results/checks/`로 옮겼다. 연결 확인 실행이지 측정이 아니다.)

**결정한 것과 이유**

- 오류 시행은 실패로 계산하고 종료 사유별 수를 보고한다. 우리 코드의 예외는 `NonRetryableError`로 감싼다 (버그가 API 장애로 보이지 않게). 최종 측정에서 API 장애로 끝난 시행만 같은 시드로 재실행하고 두 결과를 다 보고한다.
- 결과 파일은 τ²-bench의 `Results.load()`로 읽는다. 형식이 바뀌면 조용히 틀리지 않고 검증 오류가 난다.
- 시험 집합 ID 함수는 21일차, 동결 태그 뒤에 추가한다.
- 의존성 버전을 τ²-bench `uv.lock`에 고정했다. 처음 `uv sync`에서 litellm 1.82.6, pydantic 2.14.4가 깔렸는데 τ²-bench가 검증한 버전은 1.81.11, 2.13.5였다.
- `Results.load()`는 인코딩을 지정하지 않고 파일을 연다. 어제 파일은 전부 ASCII라 문제가 없었지만, ASCII 밖의 문자가 있는 파일을 UTF-8 모드 없이 읽으면 Windows에서 잘못 읽힐 수 있어 그 경우 읽기를 거부하게 했다.

**실패한 시도**

- 없음.

**오늘 병합한 코드 설명**

`eval/splits.py`는 τ²-bench의 공식 분할 파일에서 과제 ID만 읽는다. 개발 실행용 ID를 돌려주는 `dev_task_ids()`는 시험 집합 ID가 하나라도 섞이면 `TestSetLeakError`를 던진다. 시험 집합 ID를 돌려주는 함수는 아직 없다. `eval/records.py`는 τ²-bench 결과 파일을 `Results.load()`로 읽어 시행마다 최종 점수, DB 점수, 소통 점수, 종료 사유, 역할별 토큰과 비용(메시지별 합산), τ²-bench가 기록한 비용(대조용), 컨텍스트 한도 근접 여부를 뽑는다. 중간에 멈춘 시행은 점수를 0이 아니라 None("채점 안 됨")으로 둔다. 요약 전에 채점기가 substring인지, 모든 과제가 개발 집합인지 확인하고, 아니면 아무것도 저장하지 않는다. 집계는 전체 시행을 분모로 하고 채점 안 된 시행을 실패로 센다. `eval/summarize.py`는 이 둘을 묶은 명령이다. 테스트는 어제 실행의 원본 결과 파일을 그대로 자료로 쓴다.

### 9번 4단계: 로컬 모델 배선 확인 (2026-12-18)

> **배선 확인용이다. 측정 결과가 아니다.** 아래 숫자는 결과표에 쓰지 않는다. 목적은 우리 에이전트가 실제 τ²-bench 실행기에서 기록을 제대로 남기는지 보는 것이다.

공통 설정: 에이전트와 사용자 시뮬레이터 모두 `ollama_chat/qwen3:4b-instruct-2507-q4_K_M`, `{"temperature": 0.0, "num_ctx": 24576}`, `--max-steps 60` (사용자 지시, 기본값 200에서 낮춤), 반복 1회, `--max-concurrency 1`, `PYTHONUTF8=1`. 비용 0 (로컬).

명령 형식:

```
PYTHONUTF8=1 uv run python -m eval.run_tau2 --condition <A|E> [--wiring-gate block_writes] [--max-replans N] -- \
  --domain airline --task-split-name train --communicate-scorer substring \
  --agent-llm <모델> --agent-llm-args '{"temperature": 0.0, "num_ctx": 24576}' \
  --user-llm <모델> --user-llm-args '{"temperature": 0.0, "num_ctx": 24576}' \
  --task-ids <과제> --num-trials 1 --max-concurrency 1 --max-steps 60 --save-to <실행 이름>
```

| 실행 이름 | 조건 | 과제 | 게이트 | R | 종료 | 한 호출 최대 입력 (에이전트 / 사용자) | 판정 기록 | 쓴 곳 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `local_A_qwen3-4b_wiring` | A | 0, 1 | 없음 | 3 | user_stop, max_steps | (요약 못 함) | 파일 없음 | 실패한 시도 (아래) |
| `local_A_qwen3-4b_wiring_v2` | A | 0, 1 | 없음 | 3 | user_stop, max_steps | 7,994 (33%) / 3,043 (12%) | 0줄 (빈 파일) | 형식, sim_id, 빈 판정 기록 |
| `wiring_E_qwen3-4b_task28` | E | 28 | `wiring_block_writes` | 3 | user_stop | 5,853 (24%) / 1,401 (6%) | 0줄 | 실패한 시도 (아래) |
| `wiring_E_qwen3-4b_task40` | E | 40 | `wiring_block_writes` | 3 | user_stop | 5,504 (22%) / 960 (4%) | 1줄 | 차단 → 재계획 |
| `wiring_E_qwen3-4b_task40_R0` | E | 40 | `wiring_block_writes` | 0 | user_stop | 5,685 (23%) / 1,084 (4%) | 1줄 | 재계획 한도 경로 |

비율은 `num_ctx` 24,576 대비. 모든 실행이 한도에서 멀어(최대 33%) 입력이 잘렸을 가능성은 없다. 0일차 실행의 21,645(88%)는 200단계를 다 쓴 과제 1에서 나왔다. 이번에는 60단계로 끊었다.

**확인한 것**

- 토큰과 비용 형식: 우리 에이전트 메시지의 `usage`는 내장 에이전트와 같은 키(`prompt_tokens`, `completion_tokens`), `cost`는 실수. `raw_data`는 LiteLLM 원본 키를 모두 유지하고 `tool_call_guard`만 더한다. 시행 단위 `agent_cost`는 내장 에이전트처럼 비어 있다 (메시지별 합산으로 구한다, 규칙 3).
- 한 턴에 모델을 두 번 부르면(차단 → 재계획) 메시지의 `usage`와 `cost`는 두 호출의 합이다 (R0 실행: 5,486 + 5,565 = 11,051). 호출별 값은 `raw_data.tool_call_guard.model_calls`에 있다. `raw_data.usage`는 LiteLLM 원본이라 마지막 호출의 값만 담는다.
- `results.json`에 `raw_data`가 남는다. 시뮬레이션마다 `sim_id`가 하나이고, 판정 기록의 `sim_id`와 같다.
- 판정 기록의 `gate_set_fingerprint`가 실행 설정 파일의 값과 같다.
- 재계획 한도 경로: R=0 실행에서 첫 차단 뒤 바로 도구 없는 호출로 갔다 (`replan_limit_hit: true`, `model_calls`의 두 번째가 `use_tools: false`). 모델은 이 호출에서 도구를 부르지 않고 글로 답했다. 그래서 `no_tools_violation: false`, 떼어 낸 호출 없음, 고정 문장 사용 없음. LiteLLM이 Ollama 요청에서 `tool_choice`를 빼므로 "none"은 전달되지 않았지만, 이번에는 모델이 스스로 도구를 부르지 않았다. 위반이 났을 때의 기록은 실제 실행기 테스트(`tests/test_e2e_tau2_runner.py`)로만 확인했다.
- `replans`는 "차단 뒤 다시 부른 횟수"다. R=0에서도 1이다 (도구 없는 호출도 차단 뒤의 재호출이다).
- 요약 코드: `wiring_` 실행을 측정으로 요약하면 거부된다. `--wiring-check`를 주면 "배선 확인용" 표시와 함께 화면에만 출력하고 저장하지 않는다.

**결정한 것과 이유**

- 실행을 시작할 때 빈 `decisions.jsonl`을 만든다. 첫 실행에서 쓰기 호출이 한 번도 없어 파일이 생기지 않았고, 요약 코드가 "판정 기록이 없다"로 거부했다. 빈 파일이면 "쓰기 호출이 없었다", 파일이 없으면 "빠졌다"로 구분된다.
- 우리 에이전트 메시지의 `usage`는 턴 합산이라, 요약의 호출 수와 한 호출의 최대 입력 길이를 `raw_data`의 호출별 기록으로 센다. 합산값으로 세면 재계획이 있는 턴의 입력 길이가 부풀려져 컨텍스트 한도 근접을 잘못 표시한다.
- 재계획 한도 경로를 타게 하려고 `--max-replans 0`으로 한 번 더 돌렸다. 배선 확인 게이트의 힌트("Do not retry")를 모델이 따라 R=3에서는 다시 시도하지 않았기 때문이다. R은 실행 설정 파일에 남는다.

**실패한 시도**

- `local_A_qwen3-4b_wiring`: 두 과제 모두 쓰기 호출이 없어 판정 기록 파일이 생기지 않았고 요약이 거부됐다. 위의 빈 파일 결정으로 고치고 `_v2`로 다시 돌렸다. 결과 폴더는 지우지 않았다.
- `wiring_E_qwen3-4b_task28`: 모델이 취소가 안 된다고 판단해 쓰기 호출을 하지 않아 게이트가 돌지 않았다. 개발 집합에서 쓰기가 정답에 들어 있는 과제 40(승객 이름 변경)으로 바꿨다. 과제를 고를 때 개발 과제의 기대 행동 목록을 봤다 (시험 집합은 보지 않았다).

**요약 파일**

- 이 실행들의 요약 파일은 없다. 숫자는 이 일지에만 있고 결과표에 쓰지 않는다.
- 처음에는 `local_A_qwen3-4b_wiring_v2`의 요약을 `results/dev/2026-12-18_local_A_qwen3-4b_wiring.json`에 저장했다. 게이트 없이 돈 조건 A라 요약 코드가 `measurement: true`로 분류했고, 메모만으로는 나중에 결과표에 섞이는 것을 막지 못한다 (PR #6 검토). 그 파일은 지웠다. 이 실행은 `--wiring-check`가 생기기 전에 돌아 실행 설정 파일에 `wiring_check: false`로 남아 있지만, 실행 설정 파일을 손으로 고쳐 요약을 다시 만들지 않는다.
- 조건 E 실행들은 배선 확인 게이트를 붙인 실행이라 요약 코드가 저장을 거부한다.

**검토 반영 (PR #6, 같은 날)**

- 요약 파일의 `tau2_commit`이 우리 커밋(`b5f08c0`)으로 잘못 들어가 있었다. τ²-bench의 `get_commit_hash()`는 현재 작업 폴더에서 `git rev-parse HEAD`를 부르는데(`tau2/utils/utils.py` 88줄), 이제 저장소 루트에서 실행하므로 결과 파일의 `info.git_commit`에 우리 커밋이 들어간다. 0일차 요약은 `external/tau2-bench`에서 실행해 맞았다.
  - 고정 커밋은 `eval/tau2_version.py`의 `TAU2_COMMIT` 한 곳에 둔다.
  - 우리 에이전트 실행: 요약의 `tau2_commit`은 실행 설정 파일의 값을 쓴다(실행 스크립트가 `external/tau2-bench`에서 읽은 값). 고정 커밋과 다르면 실행도 요약도 거부한다.
  - 내장 에이전트 실행: `info.git_commit`이 고정 커밋과 같을 때만 그 값을 쓰고, 아니면 `null`(확인 못 함)로 둔다. 근본적인 방법은 검토 반영 PR 설명의 제안을 본다.
- 실행 스크립트에 `--wiring-check`를 추가했다. 게이트를 붙이지 않고도 배선 확인 실행으로 표시한다 (`wiring_check: true`, 실행 이름은 `wiring_`로 시작). `--wiring-gate`는 이것을 포함한다. 앞으로 게이트 없는 로컬 확인 실행도 이것으로 표시한다.
- `results/dev/`에는 측정 실행의 요약만 둔다. 연결·배선 확인 요약은 `results/checks/`에 둔다 (`results/README.md`).

### 내장 에이전트 실행 경로 정리 (2026-12-18)

**결정한 것과 이유**

- 내장 에이전트도 `eval.run_tau2 --builtin-agent`로 실행한다. 결과 파일의 `info.git_commit`은 실행한 폴더의 커밋이라 τ²-bench 버전을 믿을 수 없고, 실행 설정 파일이 있어야 버전과 설정을 확인할 수 있다. 같은 인자 검사(규칙 6, 7, 시험 과제 거부, 커밋하지 않은 변경, UTF-8)도 받는다.
- 요약 코드는 이제 모든 실행에 실행 설정 파일을 요구한다. PR #6에서 넣은 내장 에이전트용 임시 처리(`info.git_commit`이 고정 커밋일 때만 믿기)는 지웠다.
- `external/tau2-bench`의 추적되는 파일에 변경이 있으면 실행을 거부한다 (`--dry-run` 예외). "τ²-bench 원본은 수정하지 않는다"는 규칙을 코드로 확인한다. τ²-bench가 쓰는 결과 파일처럼 추적되지 않는 파일은 보지 않는다.
- 12-17 로컬 연결 확인 실행(`results/checks/`)은 실행 설정 파일이 없어서 이제 요약 코드로 다시 요약할 수 없다. 연결 확인 기록이라 다시 요약할 일은 없다. 테스트에서는 그 결과 파일에 테스트용 실행 설정 내용을 붙여 쓴다(`tests/run_settings_helpers.py`).

### 1일차 나머지: 가드 서버, MCP 프록시, 모르는 도구 (2026-12-18)

**병합** (괄호는 PR 시점의 `uv run pytest` 결과)

- PR #8 가드 서버 뼈대: 판정 서비스, FastAPI, SQLite, 승인 대기열, 기록 출처 분리 (237 passed).
- PR #9 MCP 프록시 뼈대: 동기 게이트와 비동기 MCP 연결, 항공 upstream 해석, 기록 커밋 기준 수정 (267 passed).
- PR #10 모르는 도구 차단(`on_unknown_tool`), 항공 도구 목록과 τ²-bench 대조, CI (279 passed).

비용: 0달러 (모델 호출 없음).

## 2일차 (2026-12-19)

**병합**

| PR | 내용 | 테스트 |
| --- | --- | --- |
| #11 | 정답 행동 재생 검사, CI push는 main만, 게이트 1차 묶음 결정 문서화 | 286 passed |
| #12 | G1 `baggage_no_removal` (policy.md 123줄) | 304 passed |
| #13 | X3 `cancel_no_flown_segment` (141줄) | 326 passed |
| #14 | M2 `basic_economy_no_flight_change` (110, 117줄) | 354 passed |
| #15 | M5 `no_cabin_change_after_flown` (116줄), CLAUDE.md 게이트 버전 규칙 | 377 passed |
| #16 | X4 `cancel_eligibility` (143-147줄) | 414 passed |
| #17 | 측정 코드 해시(`measured_code_sha256`)와 실행 비교 검사 | 406 passed (#16 병합 전 브랜치) |
| #18 | 비교 검사 항목 추가(`max_steps`, `max_replans`, `seed`, `num_trials`, 과제 목록)와 참고값용 느슨한 검사 | 477 passed |
| #19 | B6 `payment_method_limits` (78줄), CLAUDE.md "24일 기준선 전 측정 코드 확정" 규칙 | 505 passed |
| #20 | B3 `passenger_limit` (73줄), B6 중복 ID 판정 수정 | 528 passed |

**결정한 것과 이유**

- 첫 측정 실행 뒤에는 게이트 파일을 고치면 판정 로직이 같아도 게이트 버전을 올린다 (PR #15, CLAUDE.md).
- 게이트 코드 잠금 파일은 만들지 않고, 측정 코드 해시를 실행 설정에 기록해 해시가 다른 실행을 비교에서 거부한다. 이유(사용자): 잠금 파일은 사람이 우회할 수 있고, 해시는 사람이 할 일이 없고 우회할 길도 없다.
- 해시 범위는 `src/tool_call_guard`와 `src/agents`의 `.py` 파일이다 (서버와 프록시는 뺀다). 경로를 정렬하고 줄바꿈을 LF로 맞춘다. Windows와 Linux에서 같은 값이 나오는지 CI로 확인한다.
- B6 중복 ID: 같은 수단을 한 번만 세서 한도를 넘으면 차단, 항목마다 세어도 넘지 않으면 허용, 항목마다 셀 때만 넘으면 판정 불가.
- 순서: B6, B3, 그다음 조건 B. PR 하나씩.

**실패한 시도**

- B6 테스트에서 "항목마다 세기" 고장을 넣었는데 아무 테스트도 실패하지 않았다. 사전 키가 ID 중복을 이미 없애서 고장이 동작을 바꾸지 않았다. `Counter` 자체를 바꾸는 고장으로 다시 해서 2개가 실패했다.
- X4 병합 뒤 실제 MCP stdio 테스트가 실패했다. 테스트가 VAAOXJ를 취소했는데, X4가 이를 맞게 막았다. 테스트 예약을 4WQ150(비즈니스)으로 바꿨다.
- X3 등록 테스트가 취소 게이트가 하나뿐이라고 가정하고 있었다. 집합 비교로 바꿨다.

비용: 0달러.

## 3일차 (2026-12-20)

**병합**

| PR | 내용 | 테스트 |
| --- | --- | --- |
| #21 | 일반 계층(`core`, `feedback`, `log`, `service`, `agents.graph`, 프록시, 서버)을 항공 도메인과 τ²-bench에서 분리. 동작 변경 없음 | 560 passed |
| #22 | 조건 B: 시스템 프롬프트 끝(`</policy>` 뒤)에 정책 원문 인용 (`src/agents/policy_reminders.py`) | 576 passed |

**측정 코드 확정**

- main `96871b1`에 태그 `measured-code-v1`을 달아 push했다.
- `measured_code_sha256` `726bdde5193922b0bdec18028ac3a139c0d2cf510482c0e5182f670915f11c76`.
- 게이트 묶음 지문 `5e72972113f69bddf8af870139fa70a9433ba7dc1c97fb327cd82a26491e0bec`.
- 게이트 7개, 모두 버전 1.

**확인한 것**

- PR #21 전후 비교: 7개 시나리오의 판정 기록과 넘긴 메시지가 바이트 단위로 같았다 (222,744바이트). 오류 경로 표 19개도 전후 모두 통과했다.
- 정답 행동 재생: 개발 집합 30개 과제, 게이트를 거친 쓰기 호출 26개, 막았을 호출 0건, 판정 불가 2건 (X4 보험, 과제 7과 39).
- τ²-bench `env.get_policy()`는 `policy.md`와 글자 단위로 같다 (7,676자). 조건 B 인용의 줄 번호가 맞는다.

**결정한 것과 이유 (사용자)**

- 조건 B 문구(소개 한 줄, 도구 제목, `<policy_reminders>`)와 42-43줄을 취소와 항공편 변경 묶음 둘 다에 두는 것을 승인했다.
- main에 직접 push하지 않는다. 문서 한 줄도 브랜치와 PR로 올린다. 이 결정 전에 문서만 바꾼 `bcefa6c`(limitations 10절 한 줄)가 main에 직접 올라갔다. 해시가 그대로인 것을 확인해 되돌리지 않았다.
- 추론(thinking)을 끈다: 에이전트와 Haiku 사용자 시뮬레이터 모두 `{"thinking": {"type": "disabled"}}`. 이유는 `docs/limitations.md` 11절.
- 결과표와 통계: 최종 통과율 대표, DB 통과율 병기. 과제 안에서 먼저 평균. 과제 단위 쌍체 부트스트랩 10,000번, 백분위 95%, 시드 고정. 과제별 승/무/패. pass^k는 보조 열.
- 비교의 사전 지정: 대표 E 대 A, 보조 B 대 A와 E 대 B, 나머지는 탐색적. 조건 A 독립 반복으로 잡음 바닥을 잰다.
- `infrastructure_error`가 있는 실행은 표에 쓰지 않고 실행 전체를 새 이름으로 다시 돌린다.
- 24일 계획: 에이전트 Haiku 5.5, 시뮬레이터 후보 Haiku 5.5와 Sonnet 5.5. Sonnet은 한 달 예산을 넘으므로, 비교의 목적은 Haiku 시뮬레이터가 쓸 만한지 확인하는 것이다.

**모델 호출 없이 확인한 것**

- `--agent-llm-args`를 생략하면 τ²-bench가 `temperature: 0.0`을 보낸다. 모델 인자를 명시하면 빠진다 (dry-run).
- LiteLLM 1.81.11 가격표에 `claude-haiku-5-5`($0.10 / $0.50 per 1M)와 `claude-sonnet-5-5`($2 / $10)가 있다.
- τ²-bench `generate()`를 로컬 가짜 서버로 보내 요청 본문을 받았다 (헤더는 저장하지 않음).
  - `thinking: {"type": "disabled"}`가 그대로 들어간다.
  - `temperature`와 `seed`는 없다.
  - 이전 assistant 메시지에는 `tool_use` 블록만 있다.
  - LiteLLM이 `max_tokens: 128000`을 넣는다.
- LiteLLM은 `LITELLM_MODIFY_PARAMS`가 설정돼 있으면 첫 도구 호출 다음부터 `thinking` 인자를 뺀다 (`disabled`도). τ²-bench는 이 값을 설정하지 않는다 (`litellm.drop_params = True`만 설정한다).

**실패한 시도**

- PR #21 전후 해시 비교를 처음에 `git stash`로 했는데, 추적되지 않는 새 파일이 남아 잘못된 값이 나왔다. `git archive main`으로 다시 계산했다.
- 일회용 스크립트가 `PYTHONPATH="src;."` 없이 import에 실패했다.
- 가짜 서버로 요청 본문을 받을 때, 처음에는 도구 정의 없이 보내 LiteLLM이 거부했다 ("tool calling without `tools=`"). 항공 도구를 넣어 다시 했다.

비용: 0달러.

## 4일차 (2026-12-21)

**올린 PR (병합 대기)**

| PR | 내용 | 테스트 |
| --- | --- | --- |
| #23 | CLAUDE.md: 문서 한 줄도 브랜치와 PR로 올린다 | 576 passed |
| #24 | `docs/runbook.md`, design.md 비교의 사전 지정과 통계 방법, limitations.md 11절 | 576 passed |
| #25 | `eval/results_table.py` 결과표와 통계 코드 (가짜 자료로 테스트) | 595 passed |

측정 코드 해시는 그대로다 (`726bdde5…`). 비용: 0달러.
