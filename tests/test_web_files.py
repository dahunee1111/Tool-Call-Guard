"""web/의 글 파일은 어디에서 받아도 LF다. CRLF로 받은 소스로 빌드하면 묶음의 바이트가 CI의 것과 달라진다 (docs/design-site.md, PR 16)."""

import subprocess

from eval.splits import REPO_ROOT


def test_tracked_text_files_under_web_have_no_cr():
    out = subprocess.run(["git", "ls-files", "-z", "web"], cwd=REPO_ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    bodies = {name: (REPO_ROOT / name).read_bytes() for name in out.split("\0") if name}
    texts = {name: body for name, body in bodies.items() if b"\0" not in body}  # NUL이 있으면 글이 아니다 (git과 같은 기준)
    assert {"web/index.html", "web/package.json", "web/src/main.tsx", "web/src/styles/tokens.css", "web/openapi.json"} <= set(texts)
    assert [name for name, body in texts.items() if b"\r" in body] == []
