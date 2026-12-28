"""커밋하지 않는 실행 원본에서 커밋할 것만 뽑는다 (모델 호출 없음). 원본이 있는 사용자 PC에서만 돈다.

    PYTHONUTF8=1 uv run python -m eval.raw_extracts            # 만든다
    PYTHONUTF8=1 uv run python -m eval.raw_extracts --check    # 커밋된 파일과 같은지만 본다

- results/checks/: 배선 확인 실행 4개의 요약. 돈이 든 실행이라 비용을 다시 계산할 수 있게 둔다. 측정 결과가 아니다
  (measurement가 false라 결과표가 거부한다).
- results/excerpts/: 화면에 보여 줄 개발 집합 시행 2개. 시행 전체와 그 시행의 판정 기록이다 (CLAUDE.md 절대 규칙 9의 예외).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from eval import call_log
from eval.curated import SIMULATIONS, WIRING, dumps
from eval.records import load_results, summarize_results
from eval.splits import REPO_ROOT, assert_dev_only

RAW = REPO_ROOT / SIMULATIONS
CHECKS_DIR = REPO_ROOT / "results" / "checks"
EXCERPTS_DIR = REPO_ROOT / "results" / "excerpts"

# (실행, 과제, 시행, 고른 이유)
EXCERPTS = (
    ("d25_focus_E", "20", 12, "이유와 고치는 법을 돌려받은 뒤 결제 수단을 고쳐 다시 예약하고 과제를 통과한 시행이다."),
    ("d25_focus_C", "14", 1, "막기만 하는 조건에서 이유를 모른 채 두 번 막히고 상담원에게 넘겨 실패한 시행이다."),
)


class ExtractError(Exception):
    pass


def wiring_summary(run: str, raw: Path = RAW) -> dict[str, Any]:
    """eval.summarize와 같은 요약. 저장할 때마다 달라지는 두 값(만든 시각, 그때의 커밋)만 뺀다."""
    from tool_call_guard.log import DecisionLog

    guard = raw / run / "tool_call_guard"
    settings = json.loads((guard / "run_settings.json").read_text(encoding="utf-8"))
    data = summarize_results(
        load_results(raw / run / "results.json"), run_name=run, condition=settings["condition"],
        source_path=raw / run / "results.json",
        retry_log=(raw / f"{run}.console.log").read_text(encoding="utf-8", errors="replace"),
        decisions=DecisionLog(guard / "decisions.jsonl").read(), run_settings=settings, allow_wiring=True,
        calls=call_log.read(guard / settings["call_log"]),
    ).to_dict()
    if data["measurement"] is not False:
        raise ExtractError(f"{run}: 배선 확인 실행이 아니다")
    del data["created_at"], data["our_commit"]
    return data


def sim_id(simulation: dict[str, Any]) -> str:
    """판정 기록과 잇는 키. simulations[].id가 아니라 에이전트 메시지의 raw_data에 있다."""
    found = {(m.get("raw_data") or {}).get("tool_call_guard", {}).get("sim_id")
             for m in simulation["messages"] if m["role"] == "assistant"} - {None}
    if len(found) != 1:
        raise ExtractError(f"시행의 sim_id가 하나가 아니다: {found}")
    return found.pop()


def excerpt(run: str, task: str, trial: int, reason: str, raw: Path = RAW) -> dict[str, Any]:
    assert_dev_only([task])
    content = (raw / run / "results.json").read_bytes()
    sha = hashlib.sha256(content).hexdigest()
    summary = json.loads((REPO_ROOT / "results" / "dev" / f"{run}.json").read_text(encoding="utf-8"))
    if sha != summary["source_sha256"]:
        raise ExtractError(f"{run}: 원본의 sha256이 요약의 source_sha256과 다르다")
    found = [(i, s) for i, s in enumerate(json.loads(content)["simulations"])
             if str(s["task_id"]) == task and s["trial"] == trial]
    if len(found) != 1:
        raise ExtractError(f"{run} 과제 {task} 시행 {trial}이 {len(found)}개다")
    ((index, simulation),) = found
    key = sim_id(simulation)
    lines = (raw / run / "tool_call_guard" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
    decisions = [d for d in map(json.loads, lines) if d["sim_id"] == key]
    return {
        "kind": "excerpt",
        "command": "PYTHONUTF8=1 uv run python -m eval.raw_extracts",
        "run": run, "task": task, "trial": trial, "reason": reason,
        "source": {"file": summary["source_file"], "sha256": sha, "pointer": f"/simulations/{index}"},
        "simulation": simulation,
        "decisions": decisions,
    }


def build() -> dict[Path, bytes]:
    out = {CHECKS_DIR / f"{r}.json": dumps(wiring_summary(r)) for r in WIRING}
    out |= {EXCERPTS_DIR / f"{r}_{t}_{n}.json": dumps(excerpt(r, t, n, why)) for r, t, n, why in EXCERPTS}
    return out


def raw_available() -> bool:
    return all((RAW / r / "results.json").exists() for r in (*WIRING, *(e[0] for e in EXCERPTS)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="실행 원본에서 배선 확인 요약과 발췌를 만든다 (모델 호출 없음)")
    parser.add_argument("--check", action="store_true", help="쓰지 않고 커밋된 파일과 같은지만 본다")
    args = parser.parse_args(argv)
    if not raw_available():
        parser.exit(1, f"실행 원본이 없다: {RAW}\n")
    different = 0
    for path, data in build().items():
        same = path.exists() and path.read_bytes() == data
        different += not same
        if not same and not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        print(f"{'같음' if same else '다름' if args.check else '씀'}  {path.relative_to(REPO_ROOT).as_posix()}  {len(data):,}바이트")
    return 1 if args.check and different else 0


if __name__ == "__main__":
    raise SystemExit(main())
