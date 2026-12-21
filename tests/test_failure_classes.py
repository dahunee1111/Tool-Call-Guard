"""infrastructure_error 원인 분류 (eval/failure_classes.py, docs/design.md 8절 5번)."""

import pytest

from eval import failure_classes as fc

# τ²-bench가 info.error_traceback에 남기는 모양 (경로는 줄였다)
AGENT_TB = (
    'File ".../tau2/orchestrator/orchestrator.py", line 879, in step\n'
    'File ".../src/agents/tau2_agent.py", line 160, in generate_next_message\n'
    'File ".../tau2/utils/llm_utils.py", line 744, in _generate_once\n'
)
BUILTIN_TB = AGENT_TB.replace("src/agents/tau2_agent.py", "tau2/agent/llm_agent.py")
USER_TB = (
    'File ".../tau2/orchestrator/orchestrator.py", line 855, in step\n'
    'File ".../tau2/user/user_simulator.py", line 300, in generate_next_message\n'
    'File ".../tau2/utils/llm_utils.py", line 744, in _generate_once\n'
)
WINDOWS_USER_TB = USER_TB.replace("/", "\\")


@pytest.mark.parametrize("error_type", sorted(fc.TRANSPORT_ERROR_TYPES))
def test_transport_errors(error_type):
    assert fc.classify(error_type, "litellm.X: whatever") == fc.TRANSPORT


OLLAMA = "litellm.APIConnectionError: Ollama_chatException - "


@pytest.mark.parametrize("error", [
    OLLAMA + "litellm.Timeout: Connection timed out after 120.0 seconds.",
    OLLAMA + "Server disconnected without sending a response.",
    OLLAMA + "[WinError 10061] 대상 컴퓨터에서 연결을 거부했으므로 연결하지 못했습니다",
])
def test_api_connection_error_is_transport_only_with_a_transient_message(error):
    assert fc.classify("APIConnectionError", error, AGENT_TB) == fc.TRANSPORT


@pytest.mark.parametrize("error", [
    OLLAMA + '{"error":"model \'q\' not found"}',
    OLLAMA + '{"error":"runner"}',
    "litellm.APIConnectionError: AnthropicException - Unable to get json response - Expecting value",
    # 둘째 줄부터는 traceback이다. 거기에 있는 문구로 판정하지 않는다.
    "litellm.APIConnectionError: Expecting value: line 1\nTraceback ...\n  raise Timeout('Connection timed out')",
    "",
    None,
])
def test_other_api_connection_errors_are_unknown(error):
    assert fc.classify("APIConnectionError", error, AGENT_TB) == fc.UNKNOWN


@pytest.mark.parametrize("error_type, error", [
    ("APIConnectionError", OLLAMA + '{"error":"request (24576 tokens) exceeds the available context size (24576 tokens), try increasing it"}'),
    ("ContextWindowExceededError", "litellm.ContextWindowExceededError: litellm.BadRequestError: AnthropicError - prompt is too long"),
])
def test_context_exceeded_is_a_model_output_failure_by_side(error_type, error):
    assert fc.classify(error_type, error, AGENT_TB) == fc.AGENT_CONTEXT
    assert fc.classify(error_type, error, BUILTIN_TB) == fc.AGENT_CONTEXT
    assert fc.classify(error_type, error, USER_TB) == fc.USER_CONTEXT
    assert fc.classify(error_type, error, WINDOWS_USER_TB) == fc.USER_CONTEXT
    assert fc.classify(error_type, error, None) == fc.UNKNOWN  # 쪽을 알 수 없다
    assert set(fc.CONTEXT_EXCEEDED) <= set(fc.MODEL_OUTPUT)


def test_empty_replies_by_side():
    agent = "AssistantMessage must have either content or tool_calls. Got AssistantMessage\nis_final_chunk: True"
    user = "UserMessage must have either content or tool_calls. Got UserMessage"
    assert fc.classify("ValueError", agent) == fc.AGENT_EMPTY
    assert fc.classify("ValueError", user) == fc.USER_EMPTY


@pytest.mark.parametrize("error_type, error", [
    ("JSONDecodeError", "Expecting value: line 1 column 1 (char 0)"),
    ("ValidationError", "1 validation error for ToolCall\narguments\n  Input should be a valid dictionary"),
])
def test_malformed_replies_by_side(error_type, error):
    assert fc.classify(error_type, error, AGENT_TB) == fc.AGENT_MALFORMED
    assert fc.classify(error_type, error, BUILTIN_TB) == fc.AGENT_MALFORMED
    assert fc.classify(error_type, error, USER_TB) == fc.USER_MALFORMED
    assert fc.classify(error_type, error, WINDOWS_USER_TB) == fc.USER_MALFORMED


@pytest.mark.parametrize("error_type, error, tb", [
    ("JSONDecodeError", "Expecting value", None),  # 쪽을 알 수 없다
    ("JSONDecodeError", "Expecting value", AGENT_TB + USER_TB),  # 둘 다 보인다
    ("ValidationError", "1 validation error for SimulationRun", AGENT_TB),  # 도구 인자 검증이 아니다
    ("ValueError", "some other value error", AGENT_TB),
    ("BadRequestError", "litellm.BadRequestError: 400", AGENT_TB),  # 400은 설정 문제. 멈추고 사람이 본다
    ("APIError", "litellm.APIError", None),  # 범용 예외는 전송 장애로 단정하지 않는다
    (None, None, None),
])
def test_everything_else_is_unknown(error_type, error, tb):
    assert fc.classify(error_type, error, tb) == fc.UNKNOWN


def test_model_output_classes_and_transport_are_disjoint():
    assert fc.TRANSPORT not in fc.MODEL_OUTPUT and fc.UNKNOWN not in fc.MODEL_OUTPUT
    assert set(fc.ALL_CLASSES) == {fc.TRANSPORT, fc.UNKNOWN, *fc.MODEL_OUTPUT}
