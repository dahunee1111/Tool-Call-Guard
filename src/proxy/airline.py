"""항공 도메인용 프록시 조립. 프록시 본체(proxy.proxy)는 도메인을 모른다 (tests/test_layering.py).

상태는 upstream의 읽기 도구로 읽는다 (서버와 같은 build_airline_service). upstream 결과 해석은 proxy.airline_upstream.
"""

from __future__ import annotations

from typing import Any, Iterable

from proxy.airline_upstream import AirlineUpstreamReader
from proxy.bridge import sync_caller
from proxy.proxy import GuardProxy, ProxyConfig, Recorder
from tool_call_guard.airline.service import build_airline_service
from tool_call_guard.service import ServiceConfig


def build_airline_proxy(
    upstream: Any,
    service_config: ServiceConfig,
    proxy_config: ProxyConfig,
    recorder: Recorder,
    *,
    gates: Iterable[Any] | None = None,
    our_commit: str | None = None,
) -> GuardProxy:
    """항공 upstream용 프록시. 상태는 upstream의 읽기 도구로 읽는다 (서버와 같은 build_airline_service)."""
    caller = sync_caller(AirlineUpstreamReader(upstream), read_timeout=proxy_config.read_timeout)
    service = build_airline_service(caller, service_config, gates=gates, our_commit=our_commit)
    return GuardProxy(upstream, service, proxy_config, recorder)
