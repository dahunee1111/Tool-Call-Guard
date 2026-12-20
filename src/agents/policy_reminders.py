"""조건 B (프롬프트 강화): 시스템 프롬프트 끝(</policy> 뒤)에 붙이는 정책 원문 인용.

조건 A의 시스템 프롬프트에는 이미 정책 전체가 있다. 조건 B는 새 정보를 주지 않고, 게이트가 검사하는 규칙과
같은 정책 문장을 쓰기 호출 도구별로 묶어 한 번 더 보여 준다 (docs/limitations.md 10절).

만드는 법 (사용자 결정 2026-12-19)
- 인용하는 줄: ALL_GATES의 rule_refs가 가리키는 줄 + EXTRA_LINES (아래 고정 목록).
  게이트가 늘면 인용도 자동으로 늘어난다.
- 도구별로 묶는다. 묶음 순서는 그 도구에 붙은 게이트의 rule_refs 중 가장 앞 줄의 순서(정책에 나온 순서),
  묶음 안은 줄 번호 순서다.
- 각 줄은 정책 원문 그대로다 (줄 끝 공백까지). 우리가 쓴 말은 INTRO 한 줄과 도구 이름 제목뿐이다.
- 결과를 보고 다듬지 않는다. 만들어진 글 전체는 tests/snapshots/condition_b_addendum.txt에 있다.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

from tool_call_guard.airline.gates import ALL_GATES

OPEN_TAG = "<policy_reminders>"
CLOSE_TAG = "</policy_reminders>"
# 우리가 쓴 말 1: 맨 위 소개 한 줄
INTRO = "Before making any of the tool calls below, make sure the call follows these rules, quoted from the policy above."


def tool_heading(tool_name: str) -> str:
    """우리가 쓴 말 2: 도구 이름 제목."""
    return f"### {tool_name}"


# rule_refs 밖에서 더하는 줄. 지금 정하고, 결과를 본 뒤에는 바꾸지 않는다 (사용자 결정 2026-12-19).
EXTRA_LINES: dict[int, tuple[str, ...]] = {
    # 42-43: 항공편 상태의 정의 (delayed, on time은 이륙 전, flying은 이륙 후 착륙 전).
    # 비행한 구간(flying, landed) 판정(gates/segments.py)의 근거이고, 그 판정을 쓰는 게이트는
    # X3(cancel_reservation)과 M5(update_reservation_flights)다. 그래서 두 묶음에 모두 넣는다.
    42: ("cancel_reservation", "update_reservation_flights"),
    43: ("cancel_reservation", "update_reservation_flights"),
    # 113: 항공편 변경 규칙 끝의 "The API does not check these for the agent, ..."
    113: ("update_reservation_flights",),
    # 149: 취소 규칙 끝의 "The API does not check that cancellation rules are met, ..."
    149: ("cancel_reservation",),
}


def _line_number(rule_ref: str) -> int:
    path, _, number = rule_ref.partition(":")
    if path != "policy.md" or not number.isdigit():
        raise ValueError(f"policy.md의 한 줄을 가리키는 rule_ref가 아니다: {rule_ref!r}")
    return int(number)


def reminder_lines(gates: Iterable = ALL_GATES) -> dict[str, list[int]]:
    """도구 이름 -> 인용할 줄 번호 (줄 번호 순서). 묶음 순서는 게이트 rule_refs의 가장 앞 줄 순서."""
    gate_lines: dict[str, set[int]] = {}
    for gate in gates:
        for tool in gate.tool_names:
            gate_lines.setdefault(tool, set()).update(_line_number(r) for r in gate.rule_refs)
    order = sorted(gate_lines, key=lambda tool: (min(gate_lines[tool]), tool))
    out = {}
    for tool in order:
        extra = {n for n, tools in EXTRA_LINES.items() if tool in tools}
        out[tool] = sorted(gate_lines[tool] | extra)
    return out


def build_addendum(policy_text: str, gates: Iterable = ALL_GATES) -> str:
    """시스템 프롬프트 끝에 붙일 글. policy_text는 에이전트가 받은 정책(policy.md와 글자 단위로 같다)."""
    lines = policy_text.split("\n")
    parts = [OPEN_TAG, INTRO]
    for tool, numbers in reminder_lines(gates).items():
        parts.append("")
        parts.append(tool_heading(tool))
        for n in numbers:
            if not 1 <= n <= len(lines) or not lines[n - 1].strip():
                raise ValueError(f"policy.md {n}줄이 없거나 비어 있다")
            parts.append(lines[n - 1])
    parts.append(CLOSE_TAG)
    return "\n".join(parts)


def addendum_sha256(addendum: str) -> str:
    return hashlib.sha256(addendum.encode("utf-8")).hexdigest()
