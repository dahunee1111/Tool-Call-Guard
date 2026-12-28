"""보고용 API에 넣어 줄 항공 게이트 목록. 일반 모듈(server.app, server.report)은 이 파일을 import하지 않는다."""

from __future__ import annotations

from server.report import GateInfo
from tool_call_guard.airline.gates import ALL_GATES

POLICY_PREFIX = "policy.md:"


def airline_gate_infos() -> tuple[GateInfo, ...]:
    return tuple(GateInfo(gate_id=g.gate_id, version=g.version, tools=tuple(sorted(g.tool_names)),
                          policy_lines=tuple(int(ref.removeprefix(POLICY_PREFIX)) for ref in g.rule_refs)) for g in ALL_GATES)
