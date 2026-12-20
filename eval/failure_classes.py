"""infrastructure_error 시행의 원인 분류 (docs/design.md 8절 "오류로 끝난 시행과 재시도" 5번, 사용자 결정 2026-12-21).

원칙: 시작한 시행은 모두 분모에 들어가고, 성공이 아니면 실패다. 예외는 전송 장애뿐이고, 그때는 실행 전체를
새 이름으로 다시 돌린다.

τ²-bench는 재시도가 다 실패하면 원인과 상관없이 infrastructure_error로 기록하고, 결과 파일의 info에
error_type, error, error_traceback을 남긴다. 이 값으로 나눈다 (콘솔 문장으로 나누지 않는다).
표에 없는 것은 UNKNOWN이다. 결과표가 그 실행을 거부하고, 사람이 traceback을 읽어 이 표에 한 줄을 PR로 더한다.
"""

from __future__ import annotations

TRANSPORT = "transport"
AGENT_EMPTY = "agent_empty"
USER_EMPTY = "user_empty"
AGENT_MALFORMED = "agent_malformed"
USER_MALFORMED = "user_malformed"
UNKNOWN = "unknown"

# 모델 출력 실패: 그 시행을 실패로 센다 (실행은 버리지 않는다).
MODEL_OUTPUT = (AGENT_EMPTY, USER_EMPTY, AGENT_MALFORMED, USER_MALFORMED)
ALL_CLASSES = (TRANSPORT, *MODEL_OUTPUT, UNKNOWN)

# LiteLLM이 전송 장애에 내는 예외 (가짜 서버로 확인, 2026-12-21: 429 RateLimitError, 500과 529 InternalServerError,
# 시간 초과 Timeout, Ollama 시간 초과 APIConnectionError).
TRANSPORT_ERROR_TYPES = frozenset({
    "Timeout",
    "APIConnectionError",
    "RateLimitError",
    "InternalServerError",
    "ServiceUnavailableError",
    "BadGatewayError",
})

# τ²-bench data_model/message.py:285-289 (오케스트레이터 validate()의 빈 응답 검사)
AGENT_EMPTY_PREFIX = "AssistantMessage must have either content or tool_calls"
USER_EMPTY_PREFIX = "UserMessage must have either content or tool_calls"

# 형식이 깨진 도구 인자: llm_utils.py의 json.loads(JSONDecodeError)나 ToolCall 검증(ValidationError)
MALFORMED_ERROR_TYPES = frozenset({"JSONDecodeError", "ValidationError"})

# traceback에서 어느 쪽의 모델 호출인지 가리는 파일 (τ²-bench 고정 커밋 기준)
USER_FRAMES = ("tau2/user/", "tau2\\user\\")
AGENT_FRAMES = ("tau2/agent/", "tau2\\agent\\", "agents/tau2_agent.py", "agents\\tau2_agent.py")


def _side(traceback: str | None) -> str | None:
    tb = traceback or ""
    user = any(f in tb for f in USER_FRAMES)
    agent = any(f in tb for f in AGENT_FRAMES)
    if user == agent:  # 둘 다 있거나 둘 다 없으면 가릴 수 없다
        return None
    return "user" if user else "agent"


def classify(error_type: str | None, error: str | None, traceback: str | None = None) -> str:
    """infrastructure_error 시행 하나의 원인."""
    if error_type in TRANSPORT_ERROR_TYPES:
        return TRANSPORT
    message = (error or "").lstrip()
    if error_type == "ValueError" and message.startswith(AGENT_EMPTY_PREFIX):
        return AGENT_EMPTY
    if error_type == "ValueError" and message.startswith(USER_EMPTY_PREFIX):
        return USER_EMPTY
    if error_type in MALFORMED_ERROR_TYPES and (error_type == "JSONDecodeError" or "ToolCall" in message):
        side = _side(traceback)
        if side is not None:
            return AGENT_MALFORMED if side == "agent" else USER_MALFORMED
    return UNKNOWN
