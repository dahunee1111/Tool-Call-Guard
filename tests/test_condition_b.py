"""조건 B (프롬프트 강화) 테스트.

- 덧붙인 글의 출처: 인용문이 policy.md와 글자 단위로 같고, 게이트 rule_refs와 고정 목록(EXTRA_LINES)을 빠짐없이 덮는다.
- 우리가 쓴 말은 소개 한 줄과 도구 이름 제목뿐이다.
- 만들어진 글 전체가 스냅숏 파일(tests/snapshots/condition_b_addendum.txt)과 같다. 글이 바뀌면 diff에 보인다.
- 조건 A와 다른 것은 시스템 프롬프트 끝의 덧붙인 글 하나뿐이다.
"""

import dataclasses
import json
from pathlib import Path

import pytest
from tau2.agent.llm_agent import AGENT_INSTRUCTION, SYSTEM_PROMPT
from tau2.data_model.message import AssistantMessage, UserMessage
from tau2.data_model.message import ToolCall as Tau2ToolCall
from tau2.domains.airline.utils import AIRLINE_POLICY_PATH
from tau2.registry import registry as tau2_registry

import agents.tau2_agent as agent_module
from agents.graph import CONDITIONS
from agents.policy_reminders import (
    CLOSE_TAG,
    EXTRA_LINES,
    INTRO,
    OPEN_TAG,
    addendum_sha256,
    build_addendum,
    reminder_lines,
    tool_heading,
)
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.airline.state import AIRLINE_WRITE_TOOLS
from tool_call_guard.core import GateRegistry, StateFailurePolicy

SNAPSHOT = Path(__file__).parent / "snapshots" / "condition_b_addendum.txt"
POLICY_TEXT = Path(AIRLINE_POLICY_PATH).read_text(encoding="utf-8")
POLICY_LINES = POLICY_TEXT.split("\n")
ADDENDUM = build_addendum(POLICY_TEXT)


def groups(addendum: str) -> dict[str, list[str]]:
    """덧붙인 글을 도구 제목별 줄 목록으로 나눈다."""
    out, current = {}, None
    for line in addendum.split("\n"):
        if line.startswith("### "):
            current = line[4:]
            out[current] = []
        elif current is not None and line not in ("", CLOSE_TAG):
            out[current].append(line)
    return out


# ------------------------------------------------ 글의 출처와 모양


def test_snapshot_file_is_the_generated_text():
    # Windows 체크아웃은 CRLF일 수 있으므로 줄바꿈만 맞춘다. 그 밖에는 글자 단위로 같아야 한다 (줄 끝 공백 포함).
    assert SNAPSHOT.read_bytes().decode("utf-8").replace("\r\n", "\n") == ADDENDUM + "\n"


def test_agent_receives_exactly_policy_md():
    env = tau2_registry.get_env_constructor("airline")()
    assert env.get_policy() == POLICY_TEXT  # 줄 번호가 policy.md와 맞는다


def test_every_quoted_line_is_the_policy_line_character_for_character():
    lines = reminder_lines()
    for tool, quoted in groups(ADDENDUM).items():
        assert quoted == [POLICY_LINES[n - 1] for n in lines[tool]], tool


def test_quoted_lines_are_exactly_gate_rule_refs_plus_the_fixed_extra_lines():
    lines = reminder_lines()
    for gate in ALL_GATES:
        refs = {int(r.split(":")[1]) for r in gate.rule_refs}
        for tool in gate.tool_names:
            assert refs <= set(lines[tool]), (gate.gate_id, tool)
    for tool, numbers in lines.items():
        from_gates = {int(r.split(":")[1]) for g in ALL_GATES if tool in g.tool_names for r in g.rule_refs}
        from_extra = {n for n, tools in EXTRA_LINES.items() if tool in tools}
        assert set(numbers) == from_gates | from_extra, tool


def test_extra_lines_are_fixed():
    # 사용자 결정 (2026-12-19). 결과를 본 뒤에는 바꾸지 않는다. 바꾸면 이 테스트가 실패한다.
    assert EXTRA_LINES == {
        42: ("cancel_reservation", "update_reservation_flights"),
        43: ("cancel_reservation", "update_reservation_flights"),
        113: ("update_reservation_flights",),
        149: ("cancel_reservation",),
    }


def test_the_only_words_we_wrote_are_the_intro_and_tool_headings():
    policy_lines = set(POLICY_LINES)
    ours = [line for line in ADDENDUM.split("\n") if line not in policy_lines]
    headings = [tool_heading(t) for t in reminder_lines()]
    assert ours == [OPEN_TAG, INTRO, *headings, CLOSE_TAG]


def test_groups_in_policy_order_and_lines_in_policy_order():
    lines = reminder_lines()
    assert list(lines) == ["book_reservation", "update_reservation_flights", "update_reservation_baggages", "cancel_reservation"]
    assert all(numbers == sorted(numbers) for numbers in lines.values())
    assert set(lines) <= AIRLINE_WRITE_TOOLS


def test_text_grows_automatically_with_gates():
    class NewGate:
        gate_id, version = "new", 1
        tool_names = frozenset({"book_reservation"})
        rule_refs = ("policy.md:80",)

    grown = build_addendum(POLICY_TEXT, gates=(*ALL_GATES, NewGate()))
    assert POLICY_LINES[79] in groups(grown)["book_reservation"] and POLICY_LINES[79] not in ADDENDUM


@pytest.mark.parametrize("bad", ["policy.md:0", "policy.md:99999", "other.md:10", "policy.md:x"])
def test_rule_refs_that_do_not_point_to_a_policy_line_are_errors(bad):
    class BadGate:
        gate_id, version = "bad", 1
        tool_names = frozenset({"book_reservation"})
        rule_refs = (bad,)

    with pytest.raises(ValueError):
        build_addendum(POLICY_TEXT, gates=(BadGate(),))


# ------------------------------------------------ 조건 A와 다른 것은 프롬프트 하나뿐


def test_condition_b_spec_is_condition_a_plus_the_prompt_flag():
    assert CONDITIONS["B"] == dataclasses.replace(CONDITIONS["A"], name="B", prompt_addendum=True)
    assert all(not spec.prompt_addendum for name, spec in CONDITIONS.items() if name != "B")


@pytest.fixture
def env():
    return tau2_registry.get_env_constructor("airline")()


def make_agent(env, tmp_path, condition):
    reg = GateRegistry(AIRLINE_WRITE_TOOLS, on_state_unavailable=StateFailurePolicy.RAISE)
    for g in ALL_GATES:
        reg.register(g)
    settings = agent_module.RunSettings(run_name="run", condition=condition, registry=reg,
                                        decision_log_path=tmp_path / condition / "d.jsonl", our_commit="abc")
    (tmp_path / condition).mkdir()
    return agent_module.GuardedLangGraphAgent(env.get_tools(), env.get_policy(), "fake/model", {"temperature": 0},
                                              task_id="0", settings=settings)


def test_b_system_prompt_is_a_system_prompt_plus_the_addendum_after_policy(env, tmp_path):
    a, b = make_agent(env, tmp_path, "A").system_prompt, make_agent(env, tmp_path, "B").system_prompt
    assert a == SYSTEM_PROMPT.format(domain_policy=env.get_policy(), agent_instruction=AGENT_INSTRUCTION)
    assert b == a + "\n" + ADDENDUM
    assert a.endswith("</policy>") and b.index("</policy>") < b.index(OPEN_TAG)


class Recording:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


def reply(*calls, content=None):
    return AssistantMessage(role="assistant", content=content, tool_calls=list(calls) or None,
                            usage={"prompt_tokens": 1, "completion_tokens": 1}, cost=0.0, raw_data={})


def run_two_turns(env, tmp_path, monkeypatch, condition):
    agent = make_agent(env, tmp_path, condition)
    # X4가 막을 취소(기록 모드라 실행으로 넘어간다)와 글 응답
    fake = Recording(reply(Tau2ToolCall(id="c1", name="cancel_reservation", arguments={"reservation_id": "VAAOXJ"})),
                     reply(content="Done."))
    monkeypatch.setattr(agent_module, "generate", fake)
    state = agent.get_init_state()
    out1, state = agent.generate_next_message(UserMessage(role="user", content="cancel VAAOXJ"), state)
    out2, state = agent.generate_next_message(UserMessage(role="user", content="thanks"), state)
    records = [json.loads(line) for line in (tmp_path / condition / "d.jsonl").read_text(encoding="utf-8").splitlines()]
    return agent, fake.calls, [out1, out2], records


def norm(message):
    """시각을 빼고, 우리가 raw_data에 남긴 조건 이름과 sim_id를 뺀다 (조건마다 당연히 다른 값)."""
    d = message.model_dump(exclude={"timestamp"})
    guard = (d.get("raw_data") or {}).get("tool_call_guard")
    if guard is not None:
        d["raw_data"]["tool_call_guard"] = {k: v for k, v in guard.items() if k not in ("condition", "sim_id")}
    return d


def test_everything_but_the_system_prompt_is_the_same_as_condition_a(env, tmp_path, monkeypatch):
    agent_a, calls_a, outs_a, recs_a = run_two_turns(env, tmp_path, monkeypatch, "A")
    agent_b, calls_b, outs_b, recs_b = run_two_turns(env, tmp_path, monkeypatch, "B")

    # 모델에 보낸 것: 도구 스키마, tool_choice, 모델 인자, 시스템 메시지 밖의 메시지가 모두 같다
    assert len(calls_a) == len(calls_b) == 2
    for ca, cb in zip(calls_a, calls_b):
        # 도구 객체는 환경마다 새로 만들어지므로 스키마로 비교한다
        assert {k: v for k, v in ca.items() if k not in ("messages", "tools")} == {k: v for k, v in cb.items() if k not in ("messages", "tools")}
        assert [t.openai_schema for t in ca["tools"]] == [t.openai_schema for t in cb["tools"]]
        assert len(ca["tools"]) == 14
        sa, *rest_a = ca["messages"]
        sb, *rest_b = cb["messages"]
        assert sb.content == sa.content + "\n" + ADDENDUM
        assert [norm(m) for m in rest_a] == [norm(m) for m in rest_b]

    # 그래프와 판정: 같은 측정용 그래프, 같은 모드(기록), 같은 게이트 묶음, 판정 기록은 조건 이름과 시각, ID만 다르다
    assert agent_a.condition.mode is agent_b.condition.mode
    assert agent_a.settings.registry.fingerprint() == agent_b.settings.registry.fingerprint()
    drop = {"condition", "recorded_at", "sim_id"}
    assert [{k: v for k, v in r.items() if k not in drop} for r in recs_a] == \
           [{k: v for k, v in r.items() if k not in drop} for r in recs_b]
    assert recs_a[0]["would_block"] is True and recs_a[0]["enforced"] is False  # 기록 모드: 막지 않는다

    # 넘긴 메시지: raw_data의 조건 이름과 sim_id만 다르다
    assert [norm(m) for m in outs_a] == [norm(m) for m in outs_b]


def test_run_settings_record_the_addendum_hash_only_for_b():
    from eval.run_tau2 import build_registry, parse_tau2_args, run_settings

    argv = ["--domain", "airline", "--task-split-name", "train", "--communicate-scorer", "substring",
            "--agent-llm", "x", "--user-llm", "y", "--save-to", "s", "--task-ids", "0"]
    for cond, expected in (("A", None), ("B", addendum_sha256(ADDENDUM)), ("E", None)):
        s = run_settings(condition=cond, max_replans=3, tau2_argv=argv, args=parse_tau2_args(argv), registry=build_registry())
        assert s["prompt_addendum_sha256"] == expected and s["mode"] == ("record" if cond in "AB" else "enforce")
