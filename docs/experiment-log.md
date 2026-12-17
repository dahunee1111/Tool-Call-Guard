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

-

**결정한 것과 이유**

-

**실패한 시도**

-

**오늘 병합한 코드 설명**

(한 단락)
