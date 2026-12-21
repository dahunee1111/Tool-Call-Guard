"""모델 호출 기록: LiteLLM 콜백으로 호출마다 한 줄을 남긴다 (사용자 결정 2026-12-21).

왜: 결과 파일은 infrastructure_error로 끝난 시행의 메시지를 남기지 않는다. 그 시행이 쓴 토큰과 비용이 메시지별 합산에서
빠진다. 이 기록은 시행이 어떻게 끝나든 남고, 실행 중에도 볼 수 있다 (eval.spend).

지키는 것:
- 기록만 한다. LiteLLM의 성공, 실패 콜백만 쓰고 요청과 응답을 바꾸지 않는다.
- 콜백 안의 오류는 실행을 깨지 않는다. 여기서 잡아 유형만 stderr에 적는다. 빠진 기록은 요약이 메시지와 맞춰 찾아낸다.
- FIELDS에 있는 값만 남긴다. 메시지 내용, 헤더, 키, 오류 문장은 남기지 않는다. 역할을 가리려고 시스템 프롬프트의
  태그를 메모리에서 볼 뿐 저장하지 않는다.

한계:
- 실패한 호출은 토큰 수를 받지 못해 비용을 모른다 (cost_usd가 null). 0으로 치지 않고 수를 따로 센다.
- 호출 단위 재시도(num_retries)는 시도마다 남지 않는다. 재시도를 다 쓴 호출만 실패 한 줄로 남는다.
- 시행 번호가 없다. 끊긴 시행의 비용은 실행 단위로만 알 수 있다 (reconcile).
"""

from __future__ import annotations

import json
import sys
import threading
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping

from eval.prices import LONG_INPUT_TOKENS, call_cost

FILE_NAME = "calls.jsonl"
FIELDS = ("model", "role", "prompt_tokens", "completion_tokens", "cost_usd", "seconds", "error_type")
AGENT, USER, UNKNOWN_ROLE = "agent", "user", "unknown"

_path: Path | None = None
_lock = threading.Lock()  # LiteLLM은 성공 콜백을 여러 스레드에서 부른다


class CallLogError(Exception):
    """호출 기록을 읽을 수 없다."""


# ---------------------------------------------------------------- 쓰기


def install(path: Path) -> None:
    """이 프로세스의 모델 호출을 path에 기록한다. tau2를 import한 뒤에 부른다 (tau2가 콜백 목록을 비운다).

    해제하지 않는다: 성공 콜백은 다른 스레드에서 늦게 불릴 수 있어, 실행 끝에 해제하면 마지막 호출이 빠진다.
    프로세스가 끝날 때 LiteLLM의 스레드가 남은 콜백을 마친다. 다시 부르면 기록할 곳만 바뀐다.
    """
    global _path
    import litellm

    path.touch()  # 호출이 없던 실행(빈 파일)과 파일이 빠진 경우를 구분한다
    _path = path
    for callbacks, fn in ((litellm.success_callback, _on_success), (litellm.failure_callback, _on_failure)):
        if fn not in callbacks:
            callbacks.append(fn)


def _on_success(kwargs, response, start_time, end_time) -> None:
    _safely(lambda: _write(success_record(kwargs, response, (end_time - start_time).total_seconds())))


def _on_failure(kwargs, response, start_time, end_time) -> None:
    _safely(lambda: _write(failure_record(kwargs, (end_time - start_time).total_seconds())))


def _safely(fn) -> None:
    try:
        fn()
    except Exception as e:  # 기록 실패가 모델 호출에 번지지 않게 한다. 문장에는 내용이 섞일 수 있어 유형만 적는다
        print(f"[호출 기록 실패] {type(e).__name__}", file=sys.stderr)


def _write(record: Mapping[str, Any]) -> None:
    if _path is None:
        return
    line = json.dumps({k: record[k] for k in FIELDS}, ensure_ascii=False) + "\n"
    with _lock, _path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line)


def role_of(messages: Any) -> str:
    """시스템 프롬프트의 고정 태그로 역할을 가린다 (τ²-bench: 시뮬레이터 <scenario>, 에이전트 <policy>). 못 가리면 unknown."""
    first = messages[0] if messages else {}
    content = first.get("content") if first.get("role") == "system" else None
    if isinstance(content, list):
        content = "".join(p.get("text") or "" for p in content if isinstance(p, dict))
    text = content or ""
    user = "<scenario>" in text
    agent = "<policy>" in text
    if user == agent:
        return UNKNOWN_ROLE
    return USER if user else AGENT


def _model(kwargs: Mapping[str, Any]) -> str:
    """실행 인자에 쓴 이름. LiteLLM은 콜백에 공급자 접두어를 뺀 이름을 준다."""
    model = str(kwargs.get("model"))
    provider = (kwargs.get("litellm_params") or {}).get("custom_llm_provider") or kwargs.get("custom_llm_provider")
    return model if provider in (None, "anthropic") or model.startswith(f"{provider}/") else f"{provider}/{model}"


def _has_cache_tokens(usage: Any) -> bool:
    return any(getattr(usage, k, None) for k in ("cache_creation_input_tokens", "cache_read_input_tokens"))


def success_record(kwargs: Mapping[str, Any], response: Any, seconds: float) -> dict[str, Any]:
    model, usage = _model(kwargs), response.usage
    prompt, completion = int(usage.prompt_tokens), int(usage.completion_tokens)
    # 프롬프트 캐시는 쓰지 않는다. 캐시 토큰이 보이면 단가가 달라 계산할 수 없으므로 "모름"으로 둔다.
    cost = None if _has_cache_tokens(usage) else call_cost(model, prompt, completion)
    return {
        "model": model, "role": role_of(kwargs.get("messages")), "prompt_tokens": prompt, "completion_tokens": completion,
        "cost_usd": cost, "seconds": round(seconds, 3), "error_type": None,
    }


def failure_record(kwargs: Mapping[str, Any], seconds: float) -> dict[str, Any]:
    return {
        "model": _model(kwargs), "role": role_of(kwargs.get("messages")), "prompt_tokens": None, "completion_tokens": None,
        "cost_usd": None, "seconds": round(seconds, 3), "error_type": type(kwargs.get("exception")).__name__,
    }


# ---------------------------------------------------------------- 읽기와 합계


def read(path: Path) -> list[dict[str, Any]]:
    """실행 중에 읽어도 된다. 아직 다 쓰이지 않은 마지막 줄(줄바꿈 없음)은 건너뛴다."""
    lines = path.read_text(encoding="utf-8").split("\n")[:-1]
    out = []
    for i, line in enumerate(lines, 1):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as e:
            raise CallLogError(f"{path} {i}번째 줄을 읽을 수 없다") from e
        if not isinstance(record, dict) or set(record) != set(FIELDS):
            raise CallLogError(f"{path} {i}번째 줄의 항목이 다르다")
        out.append(record)
    return out


def spend(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """합계. cost_usd는 비용을 아는 호출만 더한 값이고, 모르는 호출은 수로 따로 센다."""
    records = list(records)
    done = [r for r in records if r["error_type"] is None]
    return {
        "calls": len(done),
        "cost_usd": sum(r["cost_usd"] or 0.0 for r in done),
        "cost_by_role": {role: sum(r["cost_usd"] or 0.0 for r in done if r["role"] == role) for role in (AGENT, USER, UNKNOWN_ROLE)},
        "unknown_cost_calls": sum(r["cost_usd"] is None for r in done),
        "unknown_role_calls": sum(r["role"] == UNKNOWN_ROLE for r in records),
        "max_prompt_tokens": max((r["prompt_tokens"] for r in done), default=0),
        "long_input_calls": sum(r["prompt_tokens"] > LONG_INPUT_TOKENS for r in done),
        "failed_calls": len(records) - len(done),
        "errors": dict(sorted(Counter(r["error_type"] for r in records if r["error_type"]).items())),
    }


# ---------------------------------------------------------------- 결과 파일과 대조


def reconcile(
    records: list[Mapping[str, Any]],
    message_calls: list[tuple[str, int, int]],
    *,
    message_cost: float,
    tau2_cost: float | None,
    n_infra_trials: int,
) -> dict[str, Any]:
    """호출 기록의 합계(기준)를 메시지별 합산, τ²-bench 기록값과 대조하고 차이의 원인을 나눈다.

    message_calls: 결과 파일에 남은 호출 (역할, 입력 토큰, 출력 토큰). 같은 값끼리 하나씩 짝을 짓는다.
    - lost_*: 기록에만 있는 호출. 끊긴 시행(infrastructure_error)의 호출이다. 끊긴 시행이 없는데 있으면 경고한다.
    - missing_calls: 메시지에만 있는 호출. 기록이 빠졌다는 뜻이고, 합계가 실제보다 적으므로 경고한다.
    - price_difference: 짝지은 호출에서 우리 단가표와 메시지 비용의 차이.
    """
    total = spend(records)
    left = Counter(message_calls)
    lost = []
    for r in records:
        if r["error_type"] is not None:
            continue
        key = (r["role"], r["prompt_tokens"], r["completion_tokens"])
        if left[key] > 0:
            left[key] -= 1
        else:
            lost.append(r)
    missing = sum(left.values())
    lost_cost = sum(r["cost_usd"] or 0.0 for r in lost)
    warnings = []
    if missing:
        warnings.append(f"메시지에 있는 호출 {missing}개가 호출 기록에 없다. 합계가 실제보다 적다.")
    if lost and not n_infra_trials:
        warnings.append(f"끊긴 시행이 없는데 메시지에 없는 호출이 {len(lost)}개 있다. 원인을 찾는다.")
    if total["unknown_cost_calls"]:
        warnings.append(f"비용을 모르는 호출이 {total['unknown_cost_calls']}개 있다 (단가표에 없는 모델이거나 캐시 토큰). 합계가 실제보다 적다.")
    if total["unknown_role_calls"]:
        warnings.append(f"역할을 가리지 못한 호출이 {total['unknown_role_calls']}개 있다.")
    return {
        "log": total,
        "message_cost": message_cost,
        "tau2_cost": tau2_cost,
        "difference": total["cost_usd"] - message_cost,
        "lost_calls": len(lost),
        "lost_cost": lost_cost,
        "n_infra_trials": n_infra_trials,
        "missing_calls": missing,
        "price_difference": total["cost_usd"] - lost_cost - message_cost,
        "warnings": warnings,
    }
