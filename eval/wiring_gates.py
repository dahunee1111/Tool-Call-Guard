"""배선 확인용 게이트 (9번 4단계). 측정용이 아니다.

정책에서 나온 게이트가 아니므로 게이트 라이브러리(`src/tool_call_guard/`)와 측정용 목록(`ALL_GATES`)에
넣지 않는다. 가드 서버와 MCP 프록시도 이 파일을 쓰지 않는다. `eval.run_tau2 --wiring-gate`로만 붙는다.

이 게이트를 쓴 실행은 표시가 남고(실행 설정 파일의 `wiring_check`, 실행 이름의 `wiring_` 접두사),
요약 코드가 측정 결과로 집계하지 않는다 (eval/records.py `check_run_identity`).
"""

from __future__ import annotations

from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateResult

WIRING_PREFIX = "wiring_"


class BlockAllWrites:
    """모든 쓰기 호출을 막는다. 재계획과 재계획 한도 경로를 실제 실행에서 타게 하기 위한 게이트다.

    상태를 읽지 않는다 (판정에 필요 없다). 읽기 호출은 등록기가 이 게이트에 넘기지 않는다.
    """

    gate_id = WIRING_PREFIX + "block_writes"
    version = 1
    tool_names = AIRLINE_WRITE_TOOLS
    rule_refs = ("wiring-check (not a policy rule)",)

    def check(self, call, state) -> GateResult:
        return GateResult.block(
            self.gate_id,
            self.rule_refs,
            reason="[Wiring check] A test gate blocks every write action in this run. This is not a policy rule.",
            hint="[Wiring check] Do not retry this action. Tell the user it cannot be completed right now.",
        )


# --wiring-gate 이름 → 게이트 클래스
WIRING_GATES = {"block_writes": BlockAllWrites}
