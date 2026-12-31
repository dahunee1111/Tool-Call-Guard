"""README: 결과 절(server.readme), 링크와 그림, 말투. 커밋된 결과 파일만 읽고 모델을 부르지 않는다."""

import re
import struct

import pytest

from eval.splits import REPO_ROOT
from server.airline import airline_gate_infos
from server.readme import END, START, ReadmeError, interval, main, section, signed, split_readme
from server.readme import count as shown_count
from server.report import build_report
from server.report_models import GatesOut, Interval, Num, OverviewOut, ResultsOut

README = REPO_ROOT / "README.md"
SHOTS = REPO_ROOT / "docs" / "screenshots"
TEXT = README.read_bytes().decode("utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def report():
    return build_report(REPO_ROOT / "results", airline_gate_infos())


# ---------------------------------------------------------------- 결과 절


def test_section_is_what_the_responses_say(report, capsys):
    assert split_readme(TEXT)[1] == section(report.overview, report.results, report.gates)
    main(["--check"])
    assert "같다" in capsys.readouterr().out


def num(value):
    return Num.model_validate({"value": value, "unit": "ratio", "source": {"file": "results/x.json", "pointer": "/x"}})


def test_formats():
    assert [signed(num(v)) for v in (0.0133, -0.04, 0.1, 0, -0.0004, 0.0004)] == ["+1.3", "-4.0", "+10.0", "+0.0", "+0.0", "+0.0"]
    assert [shown_count(num(v)) for v in (0, 999, 20335, 1234567)] == ["0", "999", "20,335", "1,234,567"]
    assert interval(Interval(low=num(-0.0267), high=num(0.0533), confidence=num(0.95))) == "95% 구간 [-2.7, +5.3]"


def main_test(overview):
    return next(c for c in overview["main_comparisons"] if c["split"] == "test" and c["compare"] == "E" and c["baseline"] == "A")


def covered(overview, condition):
    return next(r for r in overview["covered_violations"] if r["condition"] == condition)


# 이름: (응답을 고치는 함수(개요, 결과, 게이트), 다시 써야 한다고 말할 문장의 일부)
BROKEN = {
    "시험의 구간이 0보다 크다": (lambda o, r, g: main_test(o)["interval"]["low"].update(value=0.01), "0을 포함"),
    "시험의 구간이 0보다 작다": (lambda o, r, g: main_test(o)["interval"]["high"].update(value=-0.01), "0을 포함"),
    "구간의 끝이 0이다": (lambda o, r, g: main_test(o)["interval"]["low"].update(value=0), "0을 포함"),
    "E에서 위반이 실행됐다": (lambda o, r, g: covered(o, "E")["violation_trials"].update(value=1), "켜면 0개"),
    "A에서 위반이 없다": (lambda o, r, g: covered(o, "A")["violation_trials"].update(value=0), "켜면 0개"),
    "A와 E의 시행 수가 다르다": (lambda o, r, g: covered(o, "E")["n_trials"].update(value=149), "켜면 0개"),
    "잘못 막은 것이 있다": (lambda o, r, g: g["precision"]["correct"].update(value=95), "모두 위반이 맞았습니다"),
    "막은 수가 합계와 다르다": (lambda o, r, g: g["totals"]["would_block"].update(value=97), "모두 위반이 맞았습니다"),
    "정답을 막았다": (lambda o, r, g: g["gold_replay"]["blocked"].update(value=1), "잘못 막은 것은 0개"),
    "추론을 켰다": (lambda o, r, g: r["measurement"]["agent_thinking"].update(value="enabled"), "추론 끔"),
    "반복이 5번이 아니다": (lambda o, r, g: r["measurement"]["num_trials"].update(value=4), "5번 모두 통과"),
    "회복의 순서가 다르다": (lambda o, r, g: r["recovery"].reverse(), "막기만 하면"),
    "회복의 반복 수가 다르다": (lambda o, r, g: r["recovery"][1]["trials_per_task"].update(value=19), "집중 실험"),
    "표의 두 값이 다른 실행의 것이다": (lambda o, r, g: r["splits"][0]["covered_violations"][0].update(run="다른 실행"), "같은 실행"),
}


@pytest.mark.parametrize("change, sentence", BROKEN.values(), ids=BROKEN)
def test_section_is_not_made_when_a_sentence_would_be_false(report, change, sentence):
    parts = [part.model_dump(mode="json") for part in (report.overview, report.results, report.gates)]
    models = (OverviewOut, ResultsOut, GatesOut)
    same = [model.model_validate(part) for model, part in zip(models, parts)]
    assert section(*same) == section(report.overview, report.results, report.gates)
    change(*parts)
    with pytest.raises(ReadmeError, match="다시 써야 한다") as error:
        section(*(model.model_validate(part) for model, part in zip(models, parts)))
    assert sentence in str(error.value)


def test_section_needs_one_final_comparison_per_split(report):
    """응답의 모델은 final만 받으므로, 만들어진 뒤의 값을 바꿔 넣는다."""
    comparisons = report.overview.main_comparisons
    [test] = [c for c in comparisons if (c.split, c.compare, c.baseline) == ("test", "E", "A")]
    db = test.model_copy(update={"metric": "db"})
    others = [c for c in comparisons if c is not test]
    for changed, reason in (([*others, db], "지표"), ([*comparisons, test], "둘 이상"), ([*comparisons, db], "둘 이상"), (others, "없다")):
        with pytest.raises(ReadmeError, match=reason):
            section(report.overview.model_copy(update={"main_comparisons": changed}), report.results, report.gates)


# ---------------------------------------------------------------- 명령


def test_write_replaces_only_the_section_and_keeps_line_endings(tmp_path):
    path = tmp_path / "README.md"
    before, _, after = split_readme(TEXT)
    for newline in ("\n", "\r\n"):
        good, old = ((before + middle + after).replace("\n", newline).encode() for middle in (split_readme(TEXT)[1], "옛 글\n"))
        path.write_bytes(good)
        main(["--check", "--readme", str(path)])
        path.write_bytes(old)
        with pytest.raises(SystemExit, match="옛 글"):
            main(["--check", "--readme", str(path)])
        assert path.read_bytes() == old
        main(["--write", "--readme", str(path)])
        assert path.read_bytes() == good


@pytest.mark.parametrize("text", [
    "# 제목\n",
    f"{START}\n글\n",
    f"글\n{END}\n",
    f"{END}\n글\n{START}\n",
    f"{START}\n{START}\n글\n{END}\n",
    f"> {START}\n글\n{END}\n",
], ids=["없음", "시작만", "끝만", "순서가 바뀜", "시작이 둘", "줄의 일부"])
def test_broken_marks_change_nothing(tmp_path, text):
    path = tmp_path / "README.md"
    path.write_bytes(text.encode())
    for command in ("--write", "--check"):
        with pytest.raises(SystemExit, match="표시 줄"):
            main([command, "--readme", str(path)])
    assert path.read_bytes() == text.encode()


def test_missing_results_change_nothing(tmp_path):
    path = tmp_path / "README.md"
    path.write_bytes(TEXT.encode())
    with pytest.raises(SystemExit, match="README 실패"):
        main(["--write", "--readme", str(path), "--results", str(tmp_path / "없음")])
    assert path.read_bytes() == TEXT.encode()


# ---------------------------------------------------------------- 링크, 그림, 말투

PROSE = re.sub(r"^[ \t]*```.*?^[ \t]*```[ \t]*$|<!--.*?-->", "", TEXT, flags=re.M | re.S)
IMAGES = re.findall(r'<img [^>]*src="([^"]+)"', PROSE)


def test_relative_links_and_images_exist():
    links = [target for target in re.findall(r"\]\(([^)\s]+)\)", PROSE) if not target.startswith("https://")]
    assert len(links) > 10 and len(IMAGES) == 5
    assert [target for target in links + IMAGES if not (REPO_ROOT / target.split("#")[0]).exists()] == []


def test_the_heading_that_web_readme_links_to_is_there():
    [anchor] = re.findall(r"\(\.\./README\.md#([^)]+)\)", (REPO_ROOT / "web" / "README.md").read_text(encoding="utf-8"))
    assert anchor in {h.lower().replace(" ", "-") for h in re.findall(r"^## (.+)$", PROSE, flags=re.M)}


def test_the_heading_that_the_site_links_to_is_there():
    """제목을 바꾸면 사이트의 "직접 띄우는 순서 보기"가 엉뚱한 곳을 연다."""
    [anchor] = re.findall(r'"https://github\.com/[\w-]+/[\w-]+#([^"]+)"', (REPO_ROOT / "web" / "src" / "repository.ts").read_text(encoding="utf-8"))
    assert anchor == "docker-compose로-띄우기" and "## docker compose로 띄우기" in PROSE.split("\n")


def test_screenshots_are_the_ones_the_readme_shows():
    files = {f"docs/screenshots/{path.name}" for path in SHOTS.iterdir()}
    assert files == {src for src in IMAGES if src.startswith("docs/screenshots/")} and len(files) == 3
    for name in files:
        head = (REPO_ROOT / name).read_bytes()[:24]
        assert head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR", name
        width, height = struct.unpack(">II", head[16:24])
        assert 0 < width <= 1280 * 2 and height > 0, name


def plain_endings(text: str) -> list[str]:
    """web/tests/support/tone.ts와 같은 규칙: "다"로 끝나는데 "니다"로 끝나지 않는 문장의 마지막 낱말."""
    return [word for word in re.findall(r"""[가-힣]*다(?=[.!?]|["')]?\s*(?:\n|$))""", text) if not word.endswith("니다")]


def test_sentences_are_polite():
    assert plain_endings("막는다. 막습니다. 다른 것\n(적었다)\n") == ["막는다", "적었다"]
    assert len(re.findall(r"니다\.", PROSE)) > 50
    assert plain_endings(PROSE) == []
