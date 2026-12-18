"""테스트용 실행 설정 파일 내용. 요약 코드는 모든 실행에 실행 설정 파일을 요구한다.

fixtures/smoke_qwen3-4b_train_0_1.json(12-17 연결 확인)은 eval.run_tau2가 생기기 전의 실행이라 실행 설정
파일이 없다. 테스트에서는 그 실행이 eval.run_tau2 --builtin-agent로 실행됐다고 치고 이 내용을 준다.
"""

from eval.tau2_version import TAU2_COMMIT


def builtin_settings(**overrides) -> dict:
    base = {
        "run_name": "smoke", "agent": "llm_agent", "condition": "tau2_llm_agent", "wiring_check": False,
        "wiring_gates": [], "gates": [], "gate_set_fingerprint": None, "tau2_commit": TAU2_COMMIT,
    }
    return {**base, **overrides}
