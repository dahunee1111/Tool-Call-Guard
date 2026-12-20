"""τ²-bench 메시지 자료형용 MessageAdapter (agents.graph). 그래프가 τ²-bench를 import하지 않도록 여기에 둔다.

각 함수가 하는 일은 분리 전 agents/graph.py에 있던 코드 그대로다.
"""

from __future__ import annotations

from typing import Any, Optional

from tau2.data_model.message import AssistantMessage, ToolMessage

from agents.graph import MessageAdapter


def check_reply(reply: Any) -> None:
    """모델 응답이 AssistantMessage가 아니면 TypeError (그래프가 LoopBugError로 감싼다)."""
    if not isinstance(reply, AssistantMessage):
        raise TypeError(f"모델 호출 함수가 AssistantMessage가 아닌 값을 돌려줬다: {type(reply).__name__}")


def tool_result(call_id: str, content: str) -> ToolMessage:
    """도구 결과 자리의 메시지. 실행되지 않았으므로 error=True다."""
    return ToolMessage(id=call_id, role="tool", content=content, requestor="assistant", error=True)


def without_tool_calls(reply: AssistantMessage, content: str) -> AssistantMessage:
    return reply.model_copy(update={"tool_calls": None, "content": content})


def finalize(reply: AssistantMessage, usage: Optional[dict], cost: Optional[float], guard_data: dict) -> AssistantMessage:
    return reply.model_copy(
        update={"usage": usage, "cost": cost, "raw_data": {**(reply.raw_data or {}), "tool_call_guard": guard_data}}
    )


TAU2_MESSAGES = MessageAdapter(
    check_reply=check_reply,
    tool_result=tool_result,
    without_tool_calls=without_tool_calls,
    finalize=finalize,
)
