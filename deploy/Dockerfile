# 가드 서버와 빌드한 웹을 한 이미지에 넣는다. 빌드 문맥은 저장소의 맨 위 폴더다 (deploy/compose.yaml).
# 기본 이미지는 2026-12-30에 고정했다. 올릴 때는 태그와 digest를 함께 바꾼다.
# 빌드 문맥에서는 필요한 경로만 하나씩 적어 가져온다. 폴더 전체를 가져오면 맨 위의 .env가 들어갈 수 있다.

FROM ghcr.io/astral-sh/uv:0.13.17@sha256:8378047194bd6f361220fb1a9af9cebb3f348ae967f2c7d5997d47fc3dd64fe9 AS uv

# ---- τ²-bench의 고정 커밋. 필요한 파일만 받는다 (전부 받으면 1.4GB다)
FROM node:26.15.1-bookworm@sha256:46b1474ea201f33d5e7e48161021d9951de265d886ec0e638ebfb430ac3e84be AS tau2
WORKDIR /tau2
COPY eval/tau2_version.py /tmp/tau2_version.py
RUN set -eu; \
    commit=$(sed -n 's/^TAU2_COMMIT = "\([0-9a-f]\{40\}\)"\r\{0,1\}$/\1/p' /tmp/tau2_version.py); \
    test -n "$commit" || { echo "eval/tau2_version.py에서 TAU2_COMMIT을 읽지 못했다"; exit 1; }; \
    git init -q .; \
    git remote add origin https://github.com/sierra-research/tau2-bench; \
    git sparse-checkout set --no-cone /LICENSE /README.md /pyproject.toml /src/tau2/ /data/tau2/domains/airline/; \
    git fetch -q --depth 1 --filter=blob:none origin "$commit"; \
    git -c advice.detachedHead=false checkout -q FETCH_HEAD; \
    test "$(git rev-parse HEAD)" = "$commit"; \
    rm -rf .git

# ---- 웹. 주소를 주지 않으므로 같은 출처의 서버를 부른다
FROM node:26.15.1-bookworm@sha256:46b1474ea201f33d5e7e48161021d9951de265d886ec0e638ebfb430ac3e84be AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/vite.config.ts web/tsconfig.json web/tsconfig.node.json ./
COPY web/scripts/live.mjs scripts/
COPY web/src/ src/
# vite.config.ts가 ../licenses/tau2-bench.txt를 읽어 사이트에 낸다
COPY licenses/tau2-bench.txt /licenses/
# 시연 영상과 대표 그림도 ../docs/demo/에서 읽어 사이트에 낸다
COPY docs/demo/tool-call-guard-demo.mp4 docs/demo/tool-call-guard-demo.png /docs/demo/
RUN npm run build:live

# ---- 파이썬 환경. 마지막 이미지와 같은 자리(/app)에 만든다. 가상 환경에 절대 경로가 적히기 때문이다
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS python
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
COPY --from=tau2 /tau2 external/tau2-bench
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
WORKDIR /app
COPY --from=python /app/.venv .venv
COPY --from=tau2 /tau2 external/tau2-bench
COPY --from=web /web/dist-live site
COPY deploy/server.json deploy/server.json
COPY results/ results/
COPY src/ src/
# 화면과 /v1/config에 쓰는 커밋. 이미지에는 .git이 없다
ARG TCG_COMMIT=""
LABEL org.opencontainers.image.revision=$TCG_COMMIT
ENV TCG_COMMIT=$TCG_COMMIT \
    PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/src \
    PYTHONUTF8=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp
USER 10001:10001
CMD ["python", "-m", "server", "--config", "deploy/server.json"]
