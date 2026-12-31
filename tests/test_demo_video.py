"""시연 영상(docs/demo/)이 함께 커밋한 기록, 영상에 넣는 글(web/tests/video/text.json), 시연의 코드와 맞는지 본다.

영상을 다시 찍지 않고, ffmpeg도 쓰지 않는다. MP4의 상자를 직접 읽는다. 다시 찍는 명령은 web/에서 npm run video다.
"""

import hashlib
import json
import re
import struct

from airline_demo.calls import CALLS
from eval.splits import REPO_ROOT
from proxy.proxy import REJECTED_TEXT
from tool_call_guard.airline.gates import ALL_GATES
from tool_call_guard.feedback import BLOCKED_TEXT

NAME = "tool-call-guard-demo"
DEMO = REPO_ROOT / "docs" / "demo"
VIDEO = (DEMO / f"{NAME}.mp4").read_bytes()
RECORD = json.loads((DEMO / f"{NAME}.json").read_text(encoding="utf-8"))
TEXT = json.loads((REPO_ROOT / "web" / "tests" / "video" / "text.json").read_text(encoding="utf-8"))
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
CAPTIONS = [caption["text"] for caption in RECORD["captions"]]
OUTPUT = [row["line"] for row in RECORD["output"]]


def boxes(data: bytes, start: int = 0, end: int | None = None):
    """MP4의 상자를 차례로 준다: (이름, 내용의 시작, 끝)."""
    end = len(data) if end is None else end
    at = start
    while at + 8 <= end:
        size, name = struct.unpack(">I4s", data[at : at + 8])
        head = 8
        if size == 1:
            (size,) = struct.unpack(">Q", data[at + 8 : at + 16])
            head = 16
        elif size == 0:
            size = end - at
        assert size >= head and at + size <= end, (name, at, size)
        yield name.decode("latin-1"), at + head, at + size
        at += size


def inside(data: bytes, path: str, start: int = 0, end: int | None = None) -> list[tuple[int, int]]:
    """path(예: "moov/trak/tkhd")에 있는 상자들의 내용 구간."""
    first, _, rest = path.partition("/")
    found = [(a, b) for name, a, b in boxes(data, start, end) if name == first]
    return found if not rest else [span for a, b in found for span in inside(data, rest, a, b)]


def pattern(template: str) -> re.Pattern[str]:
    """{이름} 자리에 숫자가 들어간 문장과만 맞는 식. 이름이 같은 자리가 두 번 나오지 않는다고 본다."""
    return re.compile("".join(f"(?P<{part[1:-1]}>[0-9]+)" if part.startswith("{") else re.escape(part) for part in re.split(r"(\{\w+\})", template)))


def plain_endings(text: str) -> list[str]:
    """web/tests/support/tone.ts와 같은 규칙: "다"로 끝나는데 "니다"로 끝나지 않는 문장의 마지막 낱말."""
    return [word for word in re.findall(r"""[가-힣]*다(?=[.!?]|["')]?\s*(?:\n|$))""", text) if not word.endswith("니다")]


def test_record_is_about_this_file():
    assert RECORD["video"] == f"{NAME}.mp4"
    assert RECORD["bytes"] == len(VIDEO)
    assert RECORD["sha256"] == hashlib.sha256(VIDEO).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{40}", RECORD["commit"]) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", RECORD["recorded_at"])


def test_video_is_one_h264_track_of_the_recorded_size_and_length():
    top = [name for name, _, _ in boxes(VIDEO)]
    assert top[0] == "ftyp" and top.index("moov") < top.index("mdat")  # 다 받기 전에 틀 수 있다
    [(a, _)] = inside(VIDEO, "moov/mvhd")
    assert VIDEO[a] == 0
    timescale, duration = struct.unpack(">II", VIDEO[a + 12 : a + 20])
    assert abs(duration / timescale - RECORD["seconds"]) < 0.2
    assert 60 < RECORD["seconds"] < 180

    [(a, _)] = inside(VIDEO, "moov/trak/tkhd")  # 트랙이 하나다. 소리가 없다
    assert VIDEO[a] == 0
    width, height = struct.unpack(">II", VIDEO[a + 76 : a + 84])
    assert (width >> 16, height >> 16) == (RECORD["width"], RECORD["height"]) == (1920, 1080)
    [(a, _)] = inside(VIDEO, "moov/trak/mdia/hdlr")
    assert VIDEO[a + 8 : a + 12] == b"vide"
    [(a, _)] = inside(VIDEO, "moov/trak/mdia/minf/stbl/stsd")
    assert struct.unpack(">I", VIDEO[a + 4 : a + 8]) == (1,) and VIDEO[a + 12 : a + 16] == b"avc1"
    # 색 규격이 적혀 있다 (BT.709, 좁은 범위). 적지 않으면 재생기마다 색이 조금씩 달라진다
    (size,) = struct.unpack(">I", VIDEO[a + 8 : a + 12])
    [(c, _)] = [(x, y) for name, x, y in boxes(VIDEO, a + 8 + 8 + 78, a + 8 + size) if name == "colr"]
    assert VIDEO[c : c + 4] == b"nclx" and struct.unpack(">HHH", VIDEO[c + 4 : c + 10]) == (1, 1, 1) and VIDEO[c + 10] >> 7 == 0


def test_poster_is_a_frame_of_the_same_size():
    head = (DEMO / f"{NAME}.png").read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR"
    assert struct.unpack(">II", head[16:24]) == (RECORD["width"], RECORD["height"])


def test_captions_are_the_ones_in_text_json_in_order():
    templates = list(TEXT["captions"].values())
    assert len(CAPTIONS) == len(templates) > 10
    for caption, template in zip(CAPTIONS, templates, strict=True):
        assert pattern(template).fullmatch(caption), (caption, template)
    assert [caption["at"] for caption in RECORD["captions"]] == sorted(caption["at"] for caption in RECORD["captions"])
    assert RECORD["captions"][-1]["at"] < RECORD["seconds"]


def test_numbers_in_the_captions_are_what_the_code_says():
    said = {name: pattern(template).fullmatch(caption) for (name, template), caption in zip(TEXT["captions"].items(), CAPTIONS, strict=True)}
    assert int(said["flow"]["gates"]) == len(ALL_GATES)
    assert int(said["run"]["calls"]) == len(CALLS)
    assert int(said["decided"]["decided"]) + int(said["decided"]["asked"]) == len(CALLS)
    assert pattern(TEXT["labels"]["call"]).fullmatch(f"{CALLS[0].number}번")


def test_text_is_polite_and_has_no_number_outside_the_slots():
    sentences = [*TEXT["captions"].values(), TEXT["title"]["title"], *TEXT["title"]["items"], TEXT["end"]["title"], *TEXT["end"]["items"]]  # 끝의 주소 줄은 문장이 아니다
    assert plain_endings("막는다. 막습니다.") == ["막는다"]
    assert plain_endings("\n".join(sentences)) == []
    assert sum(sentence.count("니다") for sentence in sentences) > 20
    # 세는 숫자는 자리에만 있다. 남는 숫자는 호출의 이름(1번-5번)뿐이다
    names = {f"{call.number}번" for call in CALLS}
    for sentence in sentences:
        assert set(re.findall(r"[0-9]+[가-힣]?", re.sub(r"\{\w+\}", "", sentence))) <= names, sentence
    stage = (REPO_ROOT / "web" / "tests" / "video" / "stage.html").read_text(encoding="utf-8")
    body = re.sub(r"<[^>]+>", " ", stage[stage.index("<body>") : stage.index("<script>")])
    assert re.findall(r"[0-9]", body) == [] and plain_endings(body) == []


def test_output_is_the_demo_in_order():
    assert RECORD["command"] == "python -m airline_demo --db guard.sqlite3"
    heads = [line for line in OUTPUT if re.match(r"[0-9]번 ", line)]
    calls = {call.number: call for call in CALLS}
    assert [int(head[0]) for head in heads] == [1, 2, 5, 3, 4]  # 3번과 4번은 운영자가 정한 뒤에 답이 온다
    for head in heads:
        call = calls[int(head[0])]
        assert head.startswith(f"{call.number}번 {call.tool} {call.target}: "), head
    done = {int(head[0]): head.endswith(": 실행됨") for head in heads}
    assert done == {1: True, 2: False, 3: True, 4: False, 5: False}
    assert OUTPUT[OUTPUT.index(heads[1]) + 1].strip() == BLOCKED_TEXT
    assert OUTPUT[OUTPUT.index(heads[4]) + 1].strip() == REJECTED_TEXT
    assert OUTPUT[-4:] == [
        "예약 M20IZO: 등급 business, 상태 없음 (취소되지 않음)",
        "예약 NQNU5R: 등급 business, 상태 없음 (취소되지 않음)",
        "예약 Z7GOZK: 등급 basic_economy, 상태 cancelled",
        "예약 DF89BM: 등급 basic_economy, 상태 없음 (취소되지 않음)",
    ]


def test_readme_shows_the_poster_and_says_the_real_length():
    site = json.loads((REPO_ROOT / "web" / "package.json").read_text(encoding="utf-8"))["homepage"]  # GitHub의 파일 화면은 이 크기의 영상을 틀지 못한다
    assert f'<a href="{site}demo/{NAME}.mp4"><img src="docs/demo/{NAME}.png"' in README
    minutes, seconds = divmod(round(RECORD["seconds"]), 60)
    assert f"길이는 {minutes}분 {seconds}초" in README
