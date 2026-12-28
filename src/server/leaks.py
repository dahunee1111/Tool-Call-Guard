"""공개할 JSON에 경로, 사용자 이름, 키, 환경 변수의 값이 섞였는지 본다 (docs/design-site.md "구현하며 정한 것 (PR 7)").

바이트가 아니라 JSON을 풀어서 나온 글자열(값과 키)을 본다. 바이트에서는 쌍점 뒤의 줄바꿈("that's:\\n")이 드라이브 경로로 보인다.
아는 모양만 찾는다. 걸린 값은 결과에 적지 않는다.
"""

from __future__ import annotations

import getpass
import json
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 규칙의 이름 → 무늬. 앞에 글자나 숫자가 오면 드라이브 경로가 아니다 (https:/). 상대 경로(results/tmp/)는 /tmp/가 아니다
PATHS = {
    "드라이브 경로": r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]",
    "Users 폴더": r"[\\/]Users[\\/]",
    "/home/": r"/home/",
    "시스템 폴더의 절대 경로": r"(?<![A-Za-z0-9_.\-/\\])/(?:root|tmp|mnt|var|etc|opt|usr|private)/",
    "AppData": r"AppData",
    "site-packages": r"site-packages",
    ".venv": r"\.venv",
    "file://": r"(?i:file)://",
}
# "risk-..." 같은 낱말의 뒷부분을 sk-로 보지 않는다
KEYS = {
    "Anthropic 키": r"sk-ant-[A-Za-z0-9_\-]+",
    "sk- 키": r"(?<![A-Za-z0-9])sk-(?!ant-)[A-Za-z0-9_\-]{20,}",
    "Google 키": r"AIza[A-Za-z0-9_\-]{20,}",
    "JWT": r"eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+",
    "GitHub 토큰": r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}",
}
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|^TCG_", re.IGNORECASE)
MIN_SECRET = 8  # 이보다 짧은 환경 변수의 값은 흔한 글과 겹친다
SHOWN = 6  # 키는 앞의 이만큼만 적는다
HIDDEN = "(걸린 글자열)"


@dataclass(frozen=True)
class Machine:
    """이 컴퓨터에서 온 것. 코드에 적지 않고 실행할 때 읽는다."""

    home: str
    users: frozenset[str]
    environ: Mapping[str, str]

    @classmethod
    def read(cls) -> Machine:
        users = set()
        for name in (getpass.getuser, os.getlogin):  # 둘 다 없는 환경(컨테이너, CI)이 있다
            try:
                users.add(name())
            except (OSError, KeyError, ImportError):
                pass
        return cls(home=str(Path.home()), users=frozenset(users - {""}), environ=dict(os.environ))


class LeakRules:
    def __init__(self, machine: Machine):
        self._patterns = {name: re.compile(p) for name, p in PATHS.items()}
        self._keys = {name: re.compile(p) for name, p in KEYS.items()}
        # 구분자를 하나로 맞춘 글에서 찾는다. 역슬래시가 겹으로 적힌 것(글 안의 JSON)도 같은 규칙으로 잡힌다.
        # Windows의 경로는 대소문자를 가리지 않는다
        self._places = {}
        home = _one_separator(machine.home).rstrip("/")
        if "/" in home:  # 홈이 드라이브나 파일 시스템의 맨 위면 모든 경로가 걸린다
            self._places["홈 폴더의 경로"] = re.compile(re.escape(home) + r"(?![A-Za-z0-9_\-])", re.IGNORECASE)
        if machine.users:
            # 낱말로 찾지 않는다. 계정 이름이 대화의 흔한 낱말과 같을 수 있다. 경로의 한 조각일 때만 본다
            names = "|".join(re.escape(u) for u in sorted(machine.users))
            self._places["경로 안의 사용자 이름"] = re.compile(rf"/(?:{names})(?:/|$)", re.IGNORECASE)
        self._secrets = {name: value.strip() for name, value in sorted(machine.environ.items())
                         if SECRET_NAME.search(name) and len(value.strip()) >= MIN_SECRET}

    def broken_by(self, text: str) -> list[str]:
        """걸린 규칙의 이름. 키는 앞 6자, 환경 변수는 이름만 붙인다."""
        found = [name for name, p in self._patterns.items() if p.search(text)]
        one = _one_separator(text)
        found += [name for name, p in self._places.items() if p.search(one)]
        found += [f"{name} ({hit.group()[:SHOWN]}…)" for name, p in self._keys.items() if (hit := p.search(text))]
        return found + [f"환경 변수 {name}의 값" for name, value in self._secrets.items() if value in text]


def _one_separator(text: str) -> str:
    return re.sub(r"[\\/]+", "/", text)


def _texts(node: Any, rules: LeakRules, at: str = "") -> Iterator[tuple[str, str]]:
    """(JSON 안의 위치, 글자열). 값과 키를 모두 준다. 걸린 키는 위치에도 적지 않는다."""
    if isinstance(node, str):
        yield at, node
    elif isinstance(node, dict):
        for key, child in node.items():
            here = f"{at}/{HIDDEN if rules.broken_by(key) else key.replace('~', '~0').replace('/', '~1')}"
            yield f"{here} (키)", key
            yield from _texts(child, rules, here)
    elif isinstance(node, list):
        for i, child in enumerate(node):
            yield from _texts(child, rules, f"{at}/{i}")


def find_leaks(files: Mapping[str, bytes], machine: Machine) -> list[str]:
    """걸린 것마다 한 줄: 응답의 경로, JSON 안의 위치, 규칙의 이름."""
    rules = LeakRules(machine)
    out = []
    for path, body in files.items():
        broken = rules.broken_by(path)
        shown = HIDDEN if broken else path
        out += [f"{shown}: 파일 이름: {rule}" for rule in broken]
        out += [f"{shown}: {at or '/'}: {rule}" for at, text in _texts(json.loads(body), rules) for rule in rules.broken_by(text)]
    return out
