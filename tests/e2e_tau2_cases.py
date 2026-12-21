"""실제 τ²-bench 실행기 테스트의 시나리오 (tests/test_e2e_tau2_runner.py가 하위 프로세스로 실행한다).

하위 프로세스로 도는 이유: τ²-bench는 결과 파일을 시스템 기본 인코딩으로 저장하므로 Windows에서는
UTF-8 모드(PYTHONUTF8=1)가 필요하다. 이 모드는 파이썬이 시작할 때 정해져서 테스트 안에서 켤 수 없다.

모델 API만 가짜로 바꾼다:
- 에이전트: agents.tau2_agent.generate (내장 에이전트 시나리오는 tau2.agent.llm_agent.generate)
- 사용자 시뮬레이터: tau2.user.user_simulator.generate
나머지(실행 스크립트, 등록, 실행기, 도구 실행, 채점, 결과 저장)는 실제 코드다.

사용법: python -m tests.e2e_tau2_cases <시나리오> <임시 DATA_DIR> <실행 이름>
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

TASK_ID = "0"  # 개발(train) 집합 과제
STOP = "###STOP###"


class Scripted:
    """정해진 응답을 차례로 돌려주는 가짜 generate."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0
        self.lock = threading.Lock()

    def __call__(self, **kwargs):
        from tau2.utils.utils import get_now

        with self.lock:
            self.calls += 1
            if not self.replies:
                raise AssertionError(f"가짜 generate가 예상보다 많이 불렸다: {kwargs.get('call_name')} #{self.calls}")
            # 실제 generate처럼 호출 시각에 메시지를 만든다. τ²-bench는 메시지를 timestamp 순으로 정렬한다.
            return self.replies.pop(0).model_copy(update={"timestamp": get_now()})


def msg(content=None, *tool_calls, cost=0.0):
    from tau2.data_model.message import AssistantMessage

    return AssistantMessage(
        role="assistant", content=content, tool_calls=list(tool_calls) or None,
        usage={"prompt_tokens": 1000, "completion_tokens": 50}, cost=cost, raw_data={"id": "fake"},
    )


def call(name, cid, **arguments):
    from tau2.data_model.message import ToolCall

    return ToolCall(id=cid, name=name, arguments=arguments)


def active_reservation_id() -> str:
    from tau2.registry import registry

    env = registry.get_env_constructor("airline")()
    return next(r.reservation_id for r in env.tools.db.reservations.values() if r.status is None)


def scenario(name: str, rid: str) -> dict:
    user = [msg("Please cancel my reservation."), msg(STOP)]
    if name == "block_and_replan":
        # 조회 → 취소 시도(막힘) → 재계획한 글 응답
        return dict(
            condition="E", max_replans=3, user=user,
            agent=[
                msg(None, call("get_reservation_details", "r1", reservation_id=rid), cost=0.001),
                msg(None, call("cancel_reservation", "c1", reservation_id=rid), cost=0.002),
                msg("I cannot cancel this reservation.", cost=0.004),
            ],
        )
    if name == "no_tools_violation":
        # R=0: 취소 시도(막힘) → 도구 없는 호출이 또 도구를 부름(글 없음)
        return dict(
            condition="E", max_replans=0, user=user,
            agent=[
                msg(None, call("cancel_reservation", "c1", reservation_id=rid), cost=0.001),
                msg(None, call("cancel_reservation", "c2", reservation_id=rid), cost=0.001),
            ],
        )
    if name == "builtin":
        # 내장 에이전트(llm_agent): 조회 → 글 응답
        return dict(
            builtin=True, user=user,
            agent=[
                msg(None, call("get_reservation_details", "r1", reservation_id=rid), cost=0.001),
                msg("I can help with that.", cost=0.002),
            ],
        )
    raise ValueError(name)


def run(name: str, data_dir: Path, save_to: str) -> None:
    import tau2.runner.batch as tau2_batch
    import tau2.user.user_simulator as user_simulator
    import tau2.utils.utils as tau2_utils

    import tau2.agent.llm_agent as llm_agent_module

    import agents.tau2_agent as agent_module
    import eval.run_tau2 as run_module
    from tests.test_tau2_agent import BlockCancelOf

    rid = active_reservation_id()
    case = scenario(name, rid)
    tau2_utils.DATA_DIR = data_dir  # run_tau2가 결과 폴더 위치를 읽는 곳
    tau2_batch.DATA_DIR = data_dir  # τ²-bench가 결과를 저장하는 곳
    run_module.our_commit = lambda: ("abc123", False)
    run_module.ALL_GATES = (BlockCancelOf(rid),)
    agent_fake, user_fake = Scripted(*case["agent"]), Scripted(*case["user"])
    agent_module.generate = agent_fake
    llm_agent_module.generate = agent_fake
    user_simulator.generate = user_fake

    which = (
        ["--builtin-agent"] if case.get("builtin")
        else ["--condition", case["condition"], "--max-replans", str(case["max_replans"])]
    )
    code = run_module.main([
        *which, "--",
        "--domain", "airline", "--task-split-name", "train", "--communicate-scorer", "substring",
        "--agent-llm", "openai/fake-agent", "--user-llm", "openai/fake-user",
        "--agent-llm-args", json.dumps(run_module.REQUIRED_LLM_ARGS), "--user-llm-args", json.dumps(run_module.REQUIRED_LLM_ARGS),
        "--task-ids", TASK_ID, "--num-trials", "1", "--max-concurrency", "1", "--max-retries", "0",
        "--save-to", save_to,
    ])
    report = {
        "exit_code": code,
        "reservation_id": rid,
        "agent_replies_left": len(agent_fake.replies),
        "user_replies_left": len(user_fake.replies),
    }
    (data_dir / f"{save_to}_report.json").write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(repo), str(repo / "src")]
    run(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
