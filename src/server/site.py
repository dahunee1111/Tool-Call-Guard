"""빌드한 웹을 키 없이 내준다. 설정에 site_dir이 있을 때만 쓴다.

앱의 경로가 하나도 맞지 않을 때만 불린다 (라우터의 default). Mount("/")로 붙이면 모든 요청이 먼저 맞아서,
있는 경로에 다른 메서드로 온 요청(405와 Allow 헤더)의 답이 달라진다.
파일을 읽고 내주는 일은 Starlette의 StaticFiles가 한다. 여기서는 받지 않을 이름과 헤더만 정한다.
"""

from __future__ import annotations

import os
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"}
# 파이썬은 Windows에서 레지스트리의 형식을 쓴다. .js가 text/plain이면 nosniff 때문에 브라우저가 실행하지 않는다
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png", ".mp4": "video/mp4", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}
# Windows에서 다른 컴퓨터(\\host), 다른 드라이브(C:), 숨은 스트림(a.html::$DATA)을 뜻하는 글자와 NUL.
# 경로를 푸는 것만으로 밖에 연결할 수 있어 풀기 전에 거절한다. 빌드한 파일의 이름에는 없다
REFUSED = "\\:\0"


class SiteFiles(StaticFiles):
    methods = ("GET", "HEAD")

    def __init__(self, directory: Path, not_http: ASGIApp) -> None:
        super().__init__(directory=directory, html=True)
        self._not_http = not_http

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._not_http(scope, receive, send)
            return
        await super().__call__(scope, receive, send)

    def get_path(self, scope: Scope) -> str:
        if any(c in scope["path"] for c in REFUSED):
            raise HTTPException(status_code=404)
        return super().get_path(scope)

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        try:
            return super().lookup_path(path)
        except (OSError, ValueError):  # 파일 이름이 될 수 없는 글자, 장치 이름(nul), 읽을 권한이 없음
            return "", None

    def file_response(self, full_path, stat_result: os.stat_result, scope: Scope, status_code: int = 200) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        suffix = os.path.splitext(full_path)[1].lower()
        response.headers.update(HEADERS)
        if "content-type" in response.headers and suffix in TYPES:  # 304에는 없다
            response.headers["Content-Type"] = TYPES[suffix]
        if suffix == ".html":
            response.headers["Cache-Control"] = "no-cache"  # 다시 빌드한 뒤 옛 index.html을 쓰지 않게 한다
        return response
