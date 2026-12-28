"""가드 서버의 키 확인. 키는 둘이다: 판정을 요청하는 agent 키와, 기록을 보고 승인하는 operator 키.

둘로 나눈 이유는 에이전트가 자기 호출을 스스로 승인하지 못하게 하는 것이다 (docs/design-site.md 결정 10 보충).
키는 환경 변수로만 받는다. 서버는 원문을 들고 있지 않고 SHA-256 다이제스트로 비교한다.
키가 설정돼 있지 않으면 그 키가 필요한 엔드포인트는 늘 막힌다. 키 없이 여는 모드는 없다.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any, Callable, Literal, Mapping, Sequence

from fastapi import APIRouter, HTTPException, Request, Response, Security
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from pydantic import BaseModel

Role = Literal["agent", "operator"]
KEY_VARIABLES: dict[Role, str] = {"agent": "TCG_AGENT_KEY", "operator": "TCG_OPERATOR_KEY"}
MIN_KEY_LENGTH = 32

UNAUTHORIZED = "a valid API key is required"  # 키가 없는 것과 틀린 것을 가르지 않는다
FORBIDDEN = "this API key is not allowed here"


class KeyConfigError(ValueError):
    """환경 변수의 키가 규칙에 맞지 않는다. 글에는 변수 이름과 이유만 쓴다."""


class ErrorOut(BaseModel):
    detail: str


def _digest(key: bytes) -> bytes:
    return hashlib.sha256(key).digest()


def _checked(name: str, key: str) -> bytes:
    if not key:
        raise KeyConfigError(f"{name}: 비어 있다")
    if not re.fullmatch(r"[\x21-\x7e]+", key):
        raise KeyConfigError(f"{name}: 눈에 보이는 ASCII 글자만 쓸 수 있다 (공백, 줄바꿈, 한글은 안 된다)")
    if len(key) < MIN_KEY_LENGTH:
        raise KeyConfigError(f"{name}: {MIN_KEY_LENGTH}자보다 짧다")
    return _digest(key.encode("ascii"))


class Keys:
    """설정된 키의 다이제스트. repr과 str에는 설정됐는지만 나온다."""

    __slots__ = ("_digests",)

    def __init__(self, agent: str | None = None, operator: str | None = None) -> None:
        given: dict[Role, str | None] = {"agent": agent, "operator": operator}
        self._digests = {role: _checked(KEY_VARIABLES[role], key) for role, key in given.items() if key is not None}
        if len(set(self._digests.values())) != len(self._digests):
            raise KeyConfigError(f"{', '.join(KEY_VARIABLES.values())}: 두 키가 같다")

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Keys:
        return cls(**{role: environ.get(name) for role, name in KEY_VARIABLES.items()})

    def __repr__(self) -> str:
        return f"Keys(agent={self.has('agent')}, operator={self.has('operator')})"

    def has(self, role: Role) -> bool:
        return role in self._digests

    def missing(self) -> list[str]:
        """설정되지 않은 환경 변수의 이름."""
        return [name for role, name in KEY_VARIABLES.items() if not self.has(role)]

    def role_of(self, key: bytes) -> Role | None:
        sent = _digest(key)
        # 하나가 맞아도 나머지를 비교한다 (걸리는 시간으로 어느 키인지 드러나지 않게)
        matched = [role for role, digest in self._digests.items() if hmac.compare_digest(digest, sent)]
        return matched[0] if matched else None

    def require(self, headers: Sequence[str], allowed: Sequence[Role]) -> None:
        """Authorization 헤더를 확인한다. 맞지 않으면 401, 맞지만 허용된 종류가 아니면 403."""
        key = _bearer_key(headers)
        role = self.role_of(key) if key else None
        if role is None:
            raise HTTPException(401, UNAUTHORIZED, headers={"WWW-Authenticate": "Bearer"})
        if role not in allowed:
            raise HTTPException(403, FORBIDDEN)


def _bearer_key(headers: Sequence[str]) -> bytes | None:
    if len(headers) != 1:  # 헤더가 둘이면 어느 쪽을 믿을지 정하지 않고 거부한다
        return None
    scheme, _, key = headers[0].partition(" ")
    # Starlette는 헤더를 latin-1로 읽는다. 받은 바이트로 되돌려 비교하므로 ASCII가 아닌 글자도 오류가 나지 않는다
    return key.strip(" ").encode("latin-1") if scheme.lower() == "bearer" else None


def keyed_router(keys: Keys, *allowed: Role) -> APIRouter:
    """이 라우터의 엔드포인트는 allowed의 키가 있어야 한다.

    의존성(Depends)으로 확인하면 FastAPI가 본문의 JSON을 먼저 읽어, 깨진 JSON에는 키가 없어도 422가 나간다.
    그래서 라우트의 처리기를 감싸 본문을 읽기 전에 확인한다. Security는 OpenAPI에 적기 위한 것이고 막지 않는다.
    """

    class KeyedRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Any]:
            handle = super().get_route_handler()

            async def check_key_first(request: Request) -> Response:
                keys.require(request.headers.getlist("authorization"), allowed)
                return await handle(request)

            return check_key_first

    return APIRouter(
        route_class=KeyedRoute,
        dependencies=[Security(HTTPBearer(auto_error=False, description=f"환경 변수 {', '.join(KEY_VARIABLES.values())}의 키"))],
        responses={401: {"model": ErrorOut, "description": "키가 없거나 맞지 않다"},
                   403: {"model": ErrorOut, "description": "이 엔드포인트에 허용된 종류의 키가 아니다"}},
    )
