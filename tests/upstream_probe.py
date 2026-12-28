"""시연 upstream을 실제 프로세스로 띄우되, .env를 읽으려는 것과 밖으로 연결하려는 것을 적는다 (test_airline_demo.py용).

    python -m tests.upstream_probe <결과 JSON> <가짜 .env>

실제 .env는 읽히지 않는다: dotenv가 파일을 찾으면 가짜 .env를 준다. 연결은 시도하는 순간에 적고 막는다.
"""

import json
import os
import sys
import traceback
from pathlib import Path

import dotenv
import dotenv.main

seen = {"dotenv": [], "network": []}
out, fake_env = Path(sys.argv[1]), sys.argv[2]
load = dotenv.load_dotenv


def recorded_load(*args, **kwargs):
    before = dict(os.environ)
    switch = before.get("PYTHON_DOTENV_DISABLED")
    returned = load(*args, **kwargs)
    seen["dotenv"].append({
        "caller": sys._getframe(1).f_globals.get("__name__"), "switch": switch, "returned": returned,
        "added": sorted(set(os.environ) - set(before)),
    })
    return returned


def watch(event, args):
    if event not in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto"):
        return
    stack = traceback.extract_stack()
    # Windows의 이벤트 루프는 자기 자신과 통하는 소켓 쌍을 루프백 연결로 만든다. 밖으로 나가는 연결이 아니다
    if any(f.name in ("socketpair", "_fallback_socketpair") and Path(f.filename).name == "socket.py" for f in stack):
        return
    seen["network"].append([event, repr(args[1:] if event in ("socket.connect", "socket.sendto") else args)])
    raise OSError("테스트가 막은 연결")


dotenv.main.find_dotenv = lambda *args, **kwargs: fake_env
dotenv.load_dotenv = recorded_load
sys.addaudithook(watch)

if __name__ == "__main__":
    from airline_demo import upstream

    try:
        upstream.main()
    finally:
        seen["litellm_loaded"] = "litellm" in sys.modules
        out.write_text(json.dumps(seen), encoding="utf-8")
