"""web/openapi.json이 지금 서버의 문서와 같은지 본다. 웹의 API 타입을 이 파일에서 만든다."""

import json
import os
import subprocess
import sys

from eval.splits import REPO_ROOT
from server.openapi import OUT, document


def test_the_committed_document_matches():
    """다르면 서버의 응답 모양이 바뀐 것이다. `python -m server.openapi`로 다시 쓰고, web에서 `npm run types`를 한다."""
    assert OUT.read_bytes() == document()
    assert "web/openapi.json -text" in (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()


def test_format_and_paths():
    raw = document()
    assert raw.endswith(b"}\n") and b"\r" not in raw and b"\\u" not in raw
    api = json.loads(raw)
    assert raw == (json.dumps(api, ensure_ascii=False, indent=2) + "\n").encode()
    assert {"/health", "/v1/check", "/v1/approvals", "/v1/activity", "/v1/report/meta", "/v1/report/runs/{run}/trials/{task}/{trial}"} <= api["paths"].keys()
    assert {"MetaOut", "OverviewOut", "ResultsOut", "GatesOut", "LimitsOut", "RunsOut", "TrialOut"} <= api["components"]["schemas"].keys()


def test_command_needs_no_benchmark_data_or_keys(tmp_path):
    """다른 프로세스와 작업 폴더, 키가 있는 환경에서도 같은 바이트다."""
    out = tmp_path / "openapi.json"
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src"), "PYTHONUTF8": "1", "TAU2_DATA_DIR": str(tmp_path / "none"),
           "TCG_AGENT_KEY": "a" * 40, "TCG_OPERATOR_KEY": "b" * 40}
    done = subprocess.run([sys.executable, "-m", "server.openapi", "--out", str(out)], capture_output=True, text=True, encoding="utf-8",
                          env=env, cwd=tmp_path, stdin=subprocess.DEVNULL, timeout=120)
    assert (done.returncode, done.stderr) == (0, "") and out.read_bytes() == OUT.read_bytes()
    assert [p.name for p in tmp_path.iterdir()] == ["openapi.json"]
