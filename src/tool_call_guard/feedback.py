"""차단 판정을 에이전트가 보는 문장으로 바꾼다 (조건 C, D, E).

같은 종합 판정에서 보여 주는 양만 다르다. 문장은 영어로 쓴다 (정책 문서와 도구 설명이 영어).
조건 C는 게이트 이름도 보여 주지 않는다. 이름이 차단 이유를 드러내기 때문이다.
"""

from __future__ import annotations

from enum import Enum

from tool_call_guard.core import Decision

BLOCKED_TEXT = "This tool call was blocked by a policy check and was not executed."


class FeedbackLevel(str, Enum):
    BLOCK_ONLY = "block_only"  # 조건 C
    WITH_REASON = "with_reason"  # 조건 D
    WITH_HINT = "with_hint"  # 조건 E


def render_block(decision: Decision, level: FeedbackLevel) -> str:
    if not decision.blocked:
        raise ValueError("차단되지 않은 판정에는 차단 문장을 만들지 않는다")
    lines = [BLOCKED_TEXT]
    if level is FeedbackLevel.BLOCK_ONLY:
        return lines[0]
    for result in decision.blocking_results:
        lines.append(f"- Reason: {result.reason}")
        if level is FeedbackLevel.WITH_HINT:
            lines.append(f"  How to fix: {result.hint}")
    return "\n".join(lines)
