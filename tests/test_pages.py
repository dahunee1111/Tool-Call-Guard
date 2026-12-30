"""pages 워크플로의 규칙 (docs/design-site.md 결정 16의 (다), 결정 19). PR에서는 돌지 않으므로 파일을 읽어 본다."""

import re

import pytest
import yaml

from eval.splits import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pages():
    return load("pages.yml")


def actions(workflow: dict) -> set[str]:
    return {step["uses"] for job in workflow["jobs"].values() for step in job["steps"] if "uses" in step}


def test_runs_on_main_only_and_one_at_a_time(pages):
    assert pages[True] == {"push": {"branches": ["main"]}, "workflow_dispatch": None}  # YAML 1.1은 on을 True로 읽는다
    assert pages["jobs"]["build"]["if"] == "github.ref == 'refs/heads/main'"
    assert pages["concurrency"] == {"group": "pages", "cancel-in-progress": False}


def test_build_compares_the_snapshot_and_the_result_before_uploading(pages):
    steps = pages["jobs"]["build"]["steps"]
    done = [line.strip() for step in steps for line in step.get("run", step.get("uses", "")).splitlines()]
    order = ["npm run snapshot -- --check", 'npm run snapshot -- --commit "$GITHUB_SHA"', "npm run build", "npm run test:dist"]
    at = [done.index(line) for line in order]
    [upload] = [i for i, line in enumerate(done) if line.startswith("actions/upload-pages-artifact@")]
    assert at == sorted(at) and at[-1] < upload
    assert not any("continue-on-error" in step or "if" in step for step in steps)


def test_what_was_deployed_is_verified(pages):
    assert list(pages["jobs"]) == ["build", "deploy", "verify"]
    deploy, verify = pages["jobs"]["deploy"], pages["jobs"]["verify"]
    assert deploy["needs"] == "build" and verify["needs"] == "deploy" and "if" not in verify
    assert deploy["outputs"] == {"page_url": "${{ steps.deployment.outputs.page_url }}"}
    last = verify["steps"][-1]
    assert last["env"] == {"PAGE_URL": "${{ needs.deploy.outputs.page_url }}"}
    assert last["run"] == 'node web/scripts/check-site.mjs "$PAGE_URL" "$GITHUB_SHA"' and "continue-on-error" not in last
    assert (REPO_ROOT / "web" / "scripts" / "check-site.mjs").is_file()


def test_permissions_and_actions(pages):
    assert pages["permissions"] == {"contents": "read"} == pages["jobs"]["verify"]["permissions"]
    assert "permissions" not in pages["jobs"]["build"]
    assert pages["jobs"]["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}
    assert all(re.fullmatch(r"[\w-]+/[\w-]+@[0-9a-f]{40}", name) for name in actions(pages))
    only_here = {name.split("@")[0] for name in actions(pages) - actions(load("web.yml"))}
    assert only_here == {"actions/upload-pages-artifact", "actions/deploy-pages"}  # 나머지는 web과 같은 커밋이다
