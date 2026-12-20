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
