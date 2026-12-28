"""프록시가 upstream이 뜨기를 기다리는 시간 (upstream_start_timeout)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from proxy.config import ProxyConfigError, load_settings

ROOT = Path(__file__).resolve().parents[1]
# 뜨기만 하고 답하지 않는 upstream. 표준 입력이 닫혀도 끝나지 않는다. 0.1초마다 파일에 시각을 적는다
SILENT = "import sys, time\nwhile True:\n    open(sys.argv[1], 'w').write(str(time.time()))\n    time.sleep(0.1)"


def write_config(tmp_path, **extra):
    config = tmp_path / "proxy.json"
    config.write_text(json.dumps({"run_name": "d", "db_path": str(tmp_path / "g.sqlite3"), "upstream": {"command": "x"}, **extra}), encoding="utf-8")
    return config


def test_silent_upstream_is_ended_and_the_proxy_says_so(tmp_path):
    beat = tmp_path / "beat"
    config = write_config(tmp_path, upstream_start_timeout=2, upstream={"command": sys.executable, "args": ["-c", SILENT, str(beat)]})
    began = time.perf_counter()
    done = subprocess.run([sys.executable, "-m", "proxy", "--config", str(config)], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"}, cwd=ROOT, stdin=subprocess.DEVNULL, timeout=60)
    took = time.perf_counter() - began
    print(f"제한 2초: 끝나기까지 {took:.1f}초")
    [line] = done.stderr.splitlines()
    assert done.returncode == 1 and done.stdout == ""
    assert line.startswith("프록시를 시작하지 못했다: ") and "2초" in line and sys.executable in line
    last = beat.read_text()  # 떠 있었다
    time.sleep(1)
    assert last and beat.read_text() == last  # 이제 없다


def test_range_and_default(tmp_path):
    assert load_settings(write_config(tmp_path)).upstream_start_timeout == 30
    for good in (1, 2.5, 300):
        assert load_settings(write_config(tmp_path, upstream_start_timeout=good)).upstream_start_timeout == good
    for bad in (0, 0.5, 301, -1, True, "30", None, float("nan")):
        with pytest.raises(ProxyConfigError, match="upstream_start_timeout"):
            load_settings(write_config(tmp_path, upstream_start_timeout=bad))
