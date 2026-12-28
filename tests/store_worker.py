"""저장소 테스트의 둘째 프로세스. python -m tests.store_worker <일> <DB 파일> [인자...]

준비되면 "ready"를 쓰고, 표준 입력으로 시작 시각(time.time의 초)을 받으면 그때 시작한다. 결과는 JSON 한 줄이다.
"""

import json
import sys
import time

import server.store
from server.store import ApprovalStateError, Store
from tests.service_helpers import CALLS, checked


def wait_long():
    """이 프로세스가 쓰기 차례를 기다리는 시간을 5초에서 120초로 늘린다. 저장소를 열기 전에 부른다.

    SQLite는 쓰려는 프로세스를 줄 세우지 않는다. 상대가 쉬지 않고 쓰고 디스크가 느리면 5초 안에 차례가 오지 않을 수 있다.
    여기서 보는 것은 기다리는 시간이 아니라, 겹쳐 써도 기록이 맞는지다.
    """
    server.store.BUSY_TIMEOUT_MS = 120_000


def wait_until(moment):
    while time.time() < moment:
        pass


def write(start, path, label, count):
    outcomes = [checked(kind) for kind in ("block", "unknown", "error", "approval")]
    wait_long()
    store = Store(path)
    wait_until(start())
    seqs, slowest = [], 0.0
    for i in range(int(count)):
        call, ctx, out, cfg = outcomes[i % len(outcomes)]
        began = time.perf_counter()
        saved = store.record_call(call, ctx, out, cfg, executor="caller", approval_timeout=3600)
        slowest = max(slowest, time.perf_counter() - began)
        seqs.append(saved.seq)
        while i == 0 and len(store.list_activity(200)) < 2:  # 상대의 첫 기록을 본 뒤에 이어 쓴다: 둘이 반드시 겹친다
            assert time.perf_counter() - began < 30, "다른 프로세스가 쓰지 않는다"
        if saved.approval_id and i % 8 == 3:  # 읽은 뒤 쓰는 일도 섞는다
            store.decide_approval(saved.approval_id, approve=True, by=label)
    store.close()
    return {"seqs": seqs, "slowest": slowest}


def decide(start, path, action, *ids):
    """항목마다 정해진 순간에 승인하거나 만료시킨다. 다른 프로세스가 같은 순간에 반대쪽을 한다."""
    wait_long()
    store = Store(path)
    begin, won, slowest = start(), [], 0.0
    for i, approval_id in enumerate(ids):
        wait_until(begin + i * 0.01)
        began = time.perf_counter()
        try:
            if action == "approve":
                store.decide_approval(approval_id, approve=True, by="worker")
            else:
                store.expire_approval(approval_id)
            won.append(approval_id)
        except ApprovalStateError:
            pass
        slowest = max(slowest, time.perf_counter() - began)
    store.close()
    return {"won": won, "slowest": slowest}


def create(start, *paths):
    """새 파일을 다른 프로세스와 같은 순간에 연다."""
    begin = start()
    for i, path in enumerate(paths):
        wait_until(begin + i * 0.05)
        store = Store(path)
        store.record_call(*checked("block"), executor="caller")
        store.close()
    return {"opened": len(paths)}


def hold(start, path):
    """쓰기 트랜잭션을 연 채로 멈춘다. 둘째 줄을 받으면 되돌린다."""
    store = Store(path)
    start()
    try:
        with store._write():
            store._conn.execute("DELETE FROM events")
            print("holding", flush=True)
            sys.stdin.readline()
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    store.close()
    return {}


def main():
    job, *args = sys.argv[1:]
    assert CALLS  # 상태 자료를 미리 읽어 둔다

    def start():
        print("ready", flush=True)
        return float(sys.stdin.readline())

    print(json.dumps({"write": write, "decide": decide, "create": create, "hold": hold}[job](start, *args)), flush=True)


if __name__ == "__main__":
    main()
