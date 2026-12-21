"""infrastructure_error 시행의 원인 분류 (docs/design.md 8절 "오류로 끝난 시행과 재시도" 5번, 사용자 결정 2026-12-21).

원칙: 시작한 시행은 모두 분모에 들어가고, 성공이 아니면 실패다. 예외는 전송 장애뿐이고, 그때는 실행 전체를
새 이름으로 다시 돌린다.

τ²-bench는 재시도가 다 실패하면 원인과 상관없이 infrastructure_error로 기록하고, 결과 파일의 info에
error_type, error, error_traceback을 남긴다. 이 값으로 나눈다 (콘솔 문장으로 나누지 않는다).
전송 장애는 일시적인 것(시간 초과, 연결 끊김, 429, 5xx)만이다. 같은 입력을 다시 보내도 똑같이 실패하는 오류는 전송 장애가 아니다.
LiteLLM은 원인을 모르는 오류를 모두 APIConnectionError로 묶는다. 그래서 이 유형은 메시지까지 보고 나눈다.
표에 없는 것은 UNKNOWN이다. 결과표가 그 실행을 거부하고, 사람이 traceback을 읽어 이 표에 한 줄을 PR로 더한다.
"""

from __future__ import annotations

TRANSPORT = "transport"
AGENT_EMPTY = "agent_empty"
USER_EMPTY = "user_empty"
AGENT_MALFORMED = "agent_malformed"
USER_MALFORMED = "user_malformed"
AGENT_CONTEXT = "agent_context_exceeded"
USER_CONTEXT = "user_context_exceeded"
UNKNOWN = "unknown"

# 모델 출력 실패: 그 시행을 실패로 센다 (실행은 버리지 않는다).
# 컨텍스트 초과도 여기에 넣는다: 대화가 모델의 입력 한도를 넘게 길어진 결과이고, 다시 보내도 똑같이 실패한다.
CONTEXT_EXCEEDED = (AGENT_CONTEXT, USER_CONTEXT)
MODEL_OUTPUT = (AGENT_EMPTY, USER_EMPTY, AGENT_MALFORMED, USER_MALFORMED, *CONTEXT_EXCEEDED)
ALL_CLASSES = (TRANSPORT, *MODEL_OUTPUT, UNKNOWN)

# 이름만으로 전송 장애인 예외 (가짜 서버로 확인, 2026-12-21, LiteLLM 1.81.11의 Anthropic 경로).
TRANSPORT_ERROR_TYPES = frozenset({
    "Timeout",  # 시간 초과, 408, 504
    "RateLimitError",  # 429
    "InternalServerError",  # 500, 529, 연결 끊김, 연결 거부
    "BadGatewayError",  # 502
    "ServiceUnavailableError",  # 503
})

# 메시지까지 봐야 하는 예외. LiteLLM은 다른 유형으로 나누지 못한 오류를 모두 이 예외로 바꾼다. Ollama 경로에서는 시간 초과,
# 연결 끊김, 400 컨텍스트 초과, 404 모델 없음, 500, 깨진 JSON이 모두 이 이름이다. 아래 문구가 없으면 UNKNOWN이다.
AMBIGUOUS_ERROR_TYPE = "APIConnectionError"
TRANSIENT_MARKERS = (
    "timed out",
    "server disconnected",
    "connection reset",
    "connection refused",
    "cannot connect to host",
    "all connection attempts failed",
    # Windows의 연결 오류 문장은 시스템 언어로 나오므로 번호로 가린다 (중단, 재설정, 시간 초과, 거부).
    "winerror 10053",
    "winerror 10054",
    "winerror 10060",
    "winerror 10061",
)

# 컨텍스트 초과. Anthropic의 400 "prompt is too long"은 LiteLLM이 전용 예외로 바꾼다. Ollama는 위의 APIConnectionError다.
CONTEXT_ERROR_TYPE = "ContextWindowExceededError"
CONTEXT_MARKERS = ("exceeds the available context size",)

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


def _first_line(error: str | None) -> str:
    """메시지의 첫 줄 (소문자). LiteLLM은 둘째 줄부터 traceback을 붙이기도 해서, 전체를 보면 코드 문장이 문구에 걸릴 수 있다."""
    return (error or "").strip().partition("\n")[0].lower()


def classify(error_type: str | None, error: str | None, traceback: str | None = None) -> str:
    """infrastructure_error 시행 하나의 원인."""
    if error_type in TRANSPORT_ERROR_TYPES:
        return TRANSPORT
    first = _first_line(error)
    ambiguous = error_type == AMBIGUOUS_ERROR_TYPE
    if error_type == CONTEXT_ERROR_TYPE or (ambiguous and any(m in first for m in CONTEXT_MARKERS)):
        side = _side(traceback)
        return UNKNOWN if side is None else AGENT_CONTEXT if side == "agent" else USER_CONTEXT
    if ambiguous:
        return TRANSPORT if any(m in first for m in TRANSIENT_MARKERS) else UNKNOWN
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
