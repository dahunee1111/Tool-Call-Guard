"""모델 단가표 (비용 계산의 기준, 사용자 결정 2026-12-21).

LiteLLM과 τ²-bench의 비용을 기준으로 쓰지 않는 이유 (가짜 서버로 확인, 2026-12-21, LiteLLM 1.81.11):
- Haiku 5.5는 입력이 10만 토큰을 넘으면 입력과 출력 단가가 모두 5배인데, LiteLLM은 기본 단가로 계산한다.
- LiteLLM은 가격표를 시작할 때 인터넷에서 받는다. 받지 못하면 설치본의 표를 쓰는데 거기에는 Claude 5.5 모델이 없다.
  그러면 "claude-haiku-5-5"를 알아보지 못해 호출이 실패하고, "anthropic/"을 붙이면 호출은 되지만 τ²-bench가 비용을 0으로 적는다.

24일 0단계에서 출처 주소의 값과 다시 대조한다. 하나라도 다르면 실행하지 않는다 (docs/runbook.md).
표 보기: PYTHONUTF8=1 uv run python -m eval.prices
"""

from __future__ import annotations

from dataclasses import dataclass

# 이 값을 넘는 입력(정확히 10만까지는 기본 단가)이 하나라도 있으면 실행을 멈춘다 (docs/runbook.md 중단 기준 3번).
LONG_INPUT_TOKENS = 100_000


@dataclass(frozen=True)
class Price:
    """1M 토큰당 달러. long_*는 입력이 LONG_INPUT_TOKENS를 넘는 호출의 단가 (그 호출의 모든 토큰에 적용된다)."""

    input: float
    output: float
    long_input: float
    long_output: float
    source: str  # 공식 가격이 적힌 페이지
    checked_on: str  # 그 페이지에서 확인한 날짜 (YYYY-MM-DD)


PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(
        input=0.10, output=0.50, long_input=0.50, long_output=2.50,
        source="https://platform.claude.com/docs/en/models/haiku-5-5/overview", checked_on="2026-12-21",
    ),
    # 입력 길이에 따른 단가 구분이 없다
    "claude-sonnet-5-5": Price(
        input=2.00, output=10.00, long_input=2.00, long_output=10.00,
        source="https://platform.claude.com/docs/en/models/sonnet-5-5/overview", checked_on="2026-12-21",
    ),
}

LOCAL_PREFIXES = ("ollama_chat/", "ollama/")  # 로컬 모델은 0달러


def call_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    """호출 하나의 비용(달러). 단가표에 없는 모델은 None ("모름". 0이 아니다)."""
    if model.startswith(LOCAL_PREFIXES):
        return 0.0
    price = PRICES.get(model)
    if price is None:
        return None
    long = prompt_tokens > LONG_INPUT_TOKENS
    rate_in, rate_out = (price.long_input, price.long_output) if long else (price.input, price.output)
    return (prompt_tokens * rate_in + completion_tokens * rate_out) / 1e6


def main() -> int:
    print("단가표 (1M 토큰당 달러, 입력 / 출력)")
    for model, p in PRICES.items():
        print(
            f"{model}: ${p.input:.2f} / ${p.output:.2f}, 입력 {LONG_INPUT_TOKENS:,}토큰 초과 ${p.long_input:.2f} / ${p.long_output:.2f}"
            f"\n  출처 {p.source} (확인 {p.checked_on})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
