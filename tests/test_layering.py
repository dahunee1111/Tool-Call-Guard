"""의존 방향 고정: 일반 계층은 항공 도메인과 τ²-bench를 import하지 않는다.

가드 라이브러리, 에이전트 루프, 프록시 본체, 서버는 어떤 도메인에도 붙는 부품이다. 도메인과 벤치마크에
묶인 조립은 항공 전용 모듈(tool_call_guard.airline, proxy.airline, proxy.airline_upstream)과
τ²-bench 연결 코드(agents.tau2_agent, agents.tau2_messages, agents.tau2_state)에 둔다.

두 가지로 검사한다.
- 정적: 파일의 모든 import 문(함수 안의 import 포함)을 문법 트리로 읽는다.
- 실행: 새 프로세스에서 import한 뒤 sys.modules에 올라온 모듈을 본다 (다른 모듈을 거친 간접 의존도 잡는다).
"""

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

GENERIC_MODULES = (
    "tool_call_guard.core",
    "tool_call_guard.feedback",
    "tool_call_guard.log",
    "tool_call_guard.service",
    "agents.graph",
    "proxy.proxy",
    "proxy.bridge",
    "server.api_models",
    "server.app",
    "server.auth",
    "server.config",
    "server.leaks",
    "server.report",
    "server.report_files",
    "server.report_models",
    "server.report_trials",
    "server.site",
    "server.snapshot_files",
    "server.store",
)


def forbidden(module: str) -> bool:
    """τ²-bench, 또는 이름의 어느 부분에 airline이 들어간 모듈."""
    parts = module.split(".")
    return parts[0] == "tau2" or any("airline" in p for p in parts)


def module_file(module: str) -> Path:
    return SRC.joinpath(*module.split(".")).with_suffix(".py")


def imported_names(path: Path) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: 상대 import는 쓰지 않는다"
            names.append(node.module or "")
            names += [f"{node.module}.{a.name}" for a in node.names]  # from tool_call_guard import airline 도 잡는다
    return names


@pytest.mark.parametrize("module", GENERIC_MODULES)
def test_generic_module_does_not_import_airline_or_tau2_statically(module):
    bad = [n for n in imported_names(module_file(module)) if forbidden(n)]
    assert bad == [], f"{module}가 {bad}를 import한다"


def test_generic_modules_do_not_load_airline_or_tau2_at_runtime():
    code = (
        "import json, sys; sys.path[:0] = [sys.argv[1]]\n"
        "import importlib\n"
        "out = {}\n"
        "for m in json.loads(sys.argv[2]):\n"
        "    before = set(sys.modules)\n"
        "    importlib.import_module(m)\n"
        "    out[m] = sorted(n for n in set(sys.modules) - before if n.split('.')[0] == 'tau2' or any('airline' in p for p in n.split('.')))\n"
        "print(json.dumps(out))\n"
    )
    # 모듈마다 새 프로세스에서 확인한다 (앞의 모듈이 올린 것에 가려지지 않게)
    for module in GENERIC_MODULES:
        out = subprocess.run([sys.executable, "-c", code, str(SRC), json.dumps([module])],
                             capture_output=True, text=True, check=True, cwd=ROOT)
        assert json.loads(out.stdout) == {module: []}, f"{module}를 import하면 {out.stdout.strip()}가 올라온다"


def test_forbidden_rule_itself():
    assert forbidden("tau2.data_model.message") and forbidden("tool_call_guard.airline.state")
    assert forbidden("proxy.airline") and forbidden("proxy.airline_upstream")
    assert not forbidden("tool_call_guard.core") and not forbidden("mcp.types") and not forbidden("tau2x")


def test_static_check_sees_imports_inside_functions(tmp_path):
    f = tmp_path / "m.py"
    f.write_text("def f():\n    from tool_call_guard.airline.state import X\n    import tau2\n", encoding="utf-8")
    assert [n for n in imported_names(f) if forbidden(n)] == ["tool_call_guard.airline.state", "tool_call_guard.airline.state.X", "tau2"]


def test_domain_assembly_lives_in_airline_modules():
    import proxy.airline
    import proxy.proxy

    assert hasattr(proxy.airline, "build_airline_proxy") and not hasattr(proxy.proxy, "build_airline_proxy")


# ---------------------------------------------------------------- 시연 (airline_demo)
# 시연은 프록시를 프로세스로 띄운다. 가드의 코드도, 모델을 부르는 코드도 import하지 않는다.
# τ²-bench는 upstream만, 아래 두 모듈만 쓴다 (에이전트, 사용자 시뮬레이터, 실행기를 쓰지 않는다)

DEMO_FORBIDDEN = {"server", "proxy", "tool_call_guard", "agents", "eval", "litellm", "anthropic", "openai", "dotenv"}
DEMO_TAU2 = {
    "tau2.domains.airline.environment", "tau2.domains.airline.environment.get_environment",
    "tau2.data_model.message", "tau2.data_model.message.ToolCall",
}


def demo_violations(path: Path) -> list[str]:
    allowed = DEMO_TAU2 if path.name == "upstream.py" else set()
    return [n for n in imported_names(path) if n.split(".")[0] in DEMO_FORBIDDEN or (n.split(".")[0] == "tau2" and n not in allowed)]


def test_demo_imports_neither_the_guard_nor_model_clients():
    files = sorted((SRC / "airline_demo").rglob("*.py"))
    assert {"upstream.py", "client.py", "calls.py", "__main__.py"} <= {f.name for f in files}
    assert {f.name: bad for f in files if (bad := demo_violations(f))} == {}


def test_demo_rule_itself(tmp_path):
    source = "def f():\n    import proxy.proxy\n    from tau2.data_model.message import ToolCall\n    from tau2.registry import registry\n    import mcp\n"
    for name, expected in (("upstream.py", ["proxy.proxy", "tau2.registry", "tau2.registry.registry"]),
                           ("client.py", ["proxy.proxy", "tau2.data_model.message", "tau2.data_model.message.ToolCall",
                                          "tau2.registry", "tau2.registry.registry"])):
        (tmp_path / name).write_text(source, encoding="utf-8")
        assert demo_violations(tmp_path / name) == expected


@pytest.mark.parametrize("modules, unwanted", [
    # upstream도 import하는 것만으로는 tau2를 올리지 않고 환경을 바꾸지 않는다 (올리는 것은 실행할 때다)
    (("airline_demo.upstream", "airline_demo.client", "airline_demo.__main__"), sorted(DEMO_FORBIDDEN | {"tau2"})),
    (("proxy.airline", "proxy.__main__", "server.app", "server.airline"), ["tau2", "dotenv", "litellm"]),
])
def test_importing_does_not_load_tau2_or_change_the_environment(modules, unwanted):
    code = ("import importlib, json, os, sys\nsys.path[:0] = [sys.argv[1]]\nbefore = dict(os.environ)\n"
            "for m in json.loads(sys.argv[2]): importlib.import_module(m)\n"
            "print(json.dumps([sorted({n.split('.')[0] for n in sys.modules} & set(json.loads(sys.argv[3]))), dict(os.environ) == before]))")
    out = subprocess.run([sys.executable, "-c", code, str(SRC), json.dumps(modules), json.dumps(unwanted)],
                         capture_output=True, text=True, check=True, cwd=ROOT)
    assert json.loads(out.stdout) == [[], True]
