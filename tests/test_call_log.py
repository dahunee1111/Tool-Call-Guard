"""모델 호출 기록과 비용 (eval/call_log.py, eval/prices.py, eval/spend.py)."""

import json
from datetime import date
from types import SimpleNamespace as NS

import pytest

from eval import call_log, prices, spend

HAIKU = "claude-haiku-5-5"


def rec(role="agent", p=1000, c=100, cost=0.01, error=None):
    if error:
        p = c = cost = None
    return {"model": HAIKU, "role": role, "prompt_tokens": p, "completion_tokens": c, "cost_usd": cost, "seconds": 1.0, "error_type": error}


# ------------------------------------------------ 단가표


def test_every_price_has_a_source_a_date_and_positive_rates():
    assert set(prices.PRICES) == {"claude-haiku-5-5", "claude-sonnet-5-5"}  # 24일에 쓸 수 있는 모델
    for p in prices.PRICES.values():
        assert p.source.startswith("https://platform.claude.com/docs/")
        date.fromisoformat(p.checked_on)
        assert 0 < p.input <= p.long_input and 0 < p.output <= p.long_output


def test_long_input_uses_the_long_rate_for_every_token_of_the_call():
    assert prices.call_cost(HAIKU, 100_000, 1000) == pytest.approx(0.0105)  # 정확히 10만까지는 기본 단가
    assert prices.call_cost(HAIKU, 150_000, 1000) == pytest.approx(0.0775)
    assert prices.call_cost("claude-sonnet-5-5", 150_000, 1000) == pytest.approx(0.31)


def test_unknown_model_cost_is_unknown_not_zero_and_local_models_are_free():
    assert prices.call_cost("claude-something", 10, 10) is None
    assert prices.call_cost("ollama_chat/qwen3:4b", 10, 10) == 0.0


# ------------------------------------------------ 기록 한 줄


def kwargs(system="<policy>x</policy>", model=HAIKU, provider="anthropic", **extra):
    return {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": "SECRET TEXT"}],
            "litellm_params": {"custom_llm_provider": provider}, "api_key": "SECRET KEY", "headers": {"x": "SECRET HEADER"}, **extra}


def test_roles_are_told_apart_by_the_real_tau2_prompts():
    from tau2.agent.llm_agent import SYSTEM_PROMPT as AGENT_PROMPT
    from tau2.user.user_simulator import SYSTEM_PROMPT as USER_PROMPT

    agent = AGENT_PROMPT.format(agent_instruction="i", domain_policy="p")
    user = USER_PROMPT.format(global_user_sim_guidelines_with_persona="g", instructions="i")
    assert call_log.role_of([{"role": "system", "content": agent}]) == "agent"
    assert call_log.role_of([{"role": "system", "content": [{"type": "text", "text": user}]}]) == "user"
    for messages in (None, [], [{"role": "user", "content": user}], [{"role": "system", "content": "x"}], [{"role": "system", "content": agent + user}]):
        assert call_log.role_of(messages) == "unknown"


def test_records_hold_only_the_allowed_fields_and_no_content():
    ok = call_log.success_record(kwargs(), NS(usage=NS(prompt_tokens=1000, completion_tokens=100)), 1.23456)
    assert ok == {"model": HAIKU, "role": "agent", "prompt_tokens": 1000, "completion_tokens": 100,
                  "cost_usd": pytest.approx(0.00015), "seconds": 1.235, "error_type": None}
    bad = call_log.failure_record(kwargs(system="<scenario>", exception=ValueError("SECRET ERROR TEXT")), 2)
    assert (bad["role"], bad["error_type"], bad["cost_usd"], bad["prompt_tokens"]) == ("user", "ValueError", None, None)
    assert tuple(ok) == tuple(bad) == call_log.FIELDS
    assert "SECRET" not in json.dumps([ok, bad])


def test_model_name_keeps_the_provider_prefix_used_in_the_run_arguments():
    usage = NS(usage=NS(prompt_tokens=1, completion_tokens=1))
    r = call_log.success_record(kwargs(model="qwen3:4b", provider="ollama_chat"), usage, 0)
    assert (r["model"], r["cost_usd"]) == ("ollama_chat/qwen3:4b", 0.0)


def test_cache_tokens_make_the_cost_unknown():
    usage = NS(prompt_tokens=1000, completion_tokens=1, cache_read_input_tokens=500)
    assert call_log.success_record(kwargs(), NS(usage=usage), 0)["cost_usd"] is None


def test_an_error_inside_the_callback_is_swallowed_and_reported_by_type_only(monkeypatch, capsys):
    def broken(record):
        raise RuntimeError("SECRET")

    monkeypatch.setattr(call_log, "_write", broken)
    now = __import__("datetime").datetime.now()
    call_log._on_success(kwargs(), NS(usage=NS(prompt_tokens=1, completion_tokens=1)), now, now)
    call_log._on_success({}, None, now, now)  # 응답 모양이 예상과 달라도
    call_log._on_failure(kwargs(exception=ValueError()), None, now, now)
    err = capsys.readouterr().err
    assert err.count("[호출 기록 실패]") == 3 and "SECRET" not in err


def test_fields_outside_the_allow_list_are_never_written(tmp_path, monkeypatch):
    path = tmp_path / "calls.jsonl"
    monkeypatch.setattr(call_log, "_path", path)
    call_log._write({**rec(), "content": "SECRET"})
    assert "SECRET" not in path.read_text(encoding="utf-8") and len(call_log.read(path)) == 1


# ------------------------------------------------ 읽기와 합계


def test_read_skips_a_half_written_last_line_but_refuses_broken_ones(tmp_path):
    path = tmp_path / "calls.jsonl"
    line = json.dumps(rec())
    path.write_text(line + "\n" + line[:20], encoding="utf-8")
    assert len(call_log.read(path)) == 1
    path.write_text(line[:20] + "\n" + line + "\n", encoding="utf-8")
    with pytest.raises(call_log.CallLogError, match="1번째"):
        call_log.read(path)
    path.write_text(json.dumps({**rec(), "content": "x"}) + "\n", encoding="utf-8")
    with pytest.raises(call_log.CallLogError, match="항목"):
        call_log.read(path)


def test_spend_adds_known_costs_and_counts_what_is_unknown():
    s = call_log.spend([rec(), rec("user", p=100_001, cost=0.05), rec(cost=None), rec(error="Timeout"), rec(error="Timeout")])
    assert s["cost_usd"] == pytest.approx(0.06) and s["cost_by_role"]["user"] == pytest.approx(0.05)
    assert (s["calls"], s["failed_calls"], s["unknown_cost_calls"], s["long_input_calls"], s["max_prompt_tokens"]) == (3, 2, 1, 1, 100_001)
    assert s["errors"] == {"Timeout": 2}
    assert call_log.spend([])["max_prompt_tokens"] == 0


@pytest.mark.parametrize("records, code", [
    ([rec()], 0), ([], 0), ([rec(error="Timeout")], 0), ([rec(p=100_000)], 0), ([rec(p=100_001)], 3), ([rec(cost=None)], 3),
])
def test_spend_command_tells_when_to_stop(tmp_path, monkeypatch, capsys, records, code):
    monkeypatch.setattr(spend, "resolve", lambda t: tmp_path / t)
    (tmp_path / "r1").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    assert spend.main(["r1"]) == code
    out = capsys.readouterr().out
    assert "호출당 최대 입력" in out and "100,000토큰을 넘은 호출" in out and ("멈춘다" in out) == (code == 3)


def test_spend_command_totals_several_runs_and_finds_them_by_name(tmp_path, capsys):
    assert spend.resolve("d24_x").parts[-3:] == ("d24_x", "tool_call_guard", "calls.jsonl")
    paths = []
    for n in ("a", "b"):
        paths.append(tmp_path / n)
        paths[-1].write_text(json.dumps(rec()) + "\n", encoding="utf-8")
    assert spend.main([str(p) for p in paths]) == 0
    assert "합계: $0.0200" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        spend.main([str(tmp_path / "없음")])


# ------------------------------------------------ 대조


def reconcile(records, messages, *, message_cost=0.02, infra=0):
    return call_log.reconcile(records, messages, message_cost=message_cost, tau2_cost=None, n_infra_trials=infra)


def test_calls_only_in_the_log_are_the_cost_of_cut_off_trials():
    kept = [("agent", 1000, 100), ("agent", 1000, 100)]
    c = reconcile([rec(), rec(), rec(), rec("user", cost=0.03), rec(error="Timeout")], kept, infra=1)
    assert (c["lost_calls"], c["missing_calls"], c["warnings"]) == (2, 0, [])  # 같은 토큰 수라도 수만큼만 짝짓는다
    assert c["lost_cost"] == pytest.approx(0.04) and c["difference"] == pytest.approx(0.04)
    assert c["price_difference"] == pytest.approx(0)


def test_price_difference_is_separated_from_lost_calls():
    c = reconcile([rec(cost=0.05)], [("agent", 1000, 100)], message_cost=0.01)
    assert (c["lost_calls"], c["lost_cost"]) == (0, 0) and c["price_difference"] == pytest.approx(0.04)


@pytest.mark.parametrize("records, messages, match", [
    ([], [("agent", 1000, 100)], "호출 기록에 없다"),
    ([rec()], [], "끊긴 시행이 없는데"),
    ([rec(cost=None)], [("agent", 1000, 100)], "비용을 모르는"),
    ([rec("unknown")], [], "역할"),
])
def test_unexplained_differences_are_warned(records, messages, match):
    assert any(match in w for w in reconcile(records, messages)["warnings"])
