"""호출 기록이 실행을 바꾸지 않는지 보는 시나리오 (tests/test_e2e_call_log.py가 하위 프로세스로 실행한다).

tests/e2e_tau2_cases.py와 달리 generate를 바꾸지 않는다. 실제 τ²-bench와 실제 LiteLLM이 이 파일의 가짜 모델 서버(127.0.0.1)를
부른다. 그래야 LiteLLM의 콜백이 실제로 불린다. 인터넷과 모델 API는 쓰지 않는다.

같은 과제 2개를 세 번 돌린다: 기록 없음(off), 기록 있음(on), 기록이 매번 예외를 냄(broken).
가짜 모델은 요청만 보고 답하므로 실행마다 같은 답을 한다. 둘째 대화의 에이전트는 빈 응답을 내서 시행이 끊긴다.

사용법: python -m tests.e2e_call_log_cases <임시 DATA_DIR>
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TASKS = ("0", "1")  # 개발(train) 집합 과제
SECRET_KEY = "sk-secret-test-key"
# 접두어를 붙인다: 가격표를 인터넷에서 받지 않으면 LiteLLM은 "claude-haiku-5-5"만으로는 Anthropic 모델인지 알지 못한다.
MODEL = "anthropic/claude-haiku-5-5"


class FakeModel:
    def __init__(self):
        self.requests: list[dict] = []
        self.conversations = 0

    def reply(self, body: dict) -> dict:
        self.requests.append(body)
        n = len(body["messages"])
        if "<scenario>" in json.dumps(body["system"]):
            if n > 1:
                content = [{"type": "text", "text": "###STOP###"}]
            else:
                self.conversations += 1
                content = [{"type": "text", "text": "Hello." if self.conversations == 1 else "Please answer nothing."}]
        elif "Please answer nothing." in json.dumps(body["messages"]):
            content = []
        elif "tool_result" in json.dumps(body["messages"][-1]):
            content = [{"type": "text", "text": "I can help with that."}]
        else:
            content = [{"type": "tool_use", "id": "toolu_1", "name": "get_user_details", "input": {"user_id": "nobody"}}]
        return {
            "id": f"msg_{len(self.requests)}", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": content,
            "stop_reason": "end_turn", "usage": {"input_tokens": 1000 + n, "output_tokens": 50},
        }


def serve(model_box: list) -> int:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps(model_box[0].reply(body)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_port


def main(data_dir: Path) -> None:
    import tau2.runner.batch as tau2_batch
    import tau2.utils.utils as tau2_utils

    import eval.run_tau2 as run_module
    from eval import call_log

    tau2_utils.DATA_DIR = data_dir
    tau2_batch.DATA_DIR = data_dir
    run_module.our_commit = lambda: ("abc123", False)
    box: list = [None]
    llm_args = json.dumps({
        **run_module.REQUIRED_LLM_ARGS, "thinking": {"type": "disabled"}, "api_base": f"http://127.0.0.1:{serve(box)}",
    })
    real_install, real_write = call_log.install, call_log._write

    def broken(record):
        raise RuntimeError("기록 실패")

    report = {}
    for mode in ("off", "on", "broken"):  # off가 먼저다: 콜백은 한 번 등록하면 프로세스 끝까지 남는다
        call_log.install = (lambda path: None) if mode == "off" else real_install
        call_log._write = broken if mode == "broken" else real_write
        box[0] = FakeModel()
        code = run_module.main([
            "--condition", "A", "--",
            "--domain", "airline", "--task-split-name", "train", "--communicate-scorer", "substring",
            "--agent-llm", MODEL, "--user-llm", MODEL, "--agent-llm-args", llm_args, "--user-llm-args", llm_args,
            "--task-ids", *TASKS, "--num-trials", "1", "--max-concurrency", "1", "--max-retries", "0", "--save-to", mode,
        ])
        if mode == "on":  # 성공 콜백은 다른 스레드에서 늦게 불린다. 기록 방식을 바꾸기 전에 기다린다
            wait_for_lines(data_dir / "simulations" / mode / "tool_call_guard" / call_log.FILE_NAME, len(box[0].requests))
        report[mode] = {"exit_code": code, "requests": box[0].requests}
    (data_dir / "report.json").write_text(json.dumps(report), encoding="utf-8")


def wait_for_lines(path: Path, n: int, seconds: float = 10.0) -> None:
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end and path.read_text(encoding="utf-8").count("\n") < n:
        time.sleep(0.05)


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(repo), str(repo / "src")]
    main(Path(sys.argv[1]))
