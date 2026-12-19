"""게이트 공용 상수.

인자 형식이 이상해 판정 불가로 둘 때의 이유는 MALFORMED_ARGUMENTS로 시작한다. 정답 행동 재생 검사
(eval/gold_replay.py)가 이 접두어로 "게이트가 정답 인자를 잘못 읽었다"를 찾는다.
"""

MALFORMED_ARGUMENTS = "malformed arguments"


def malformed(detail: str) -> str:
    return f"{MALFORMED_ARGUMENTS}: {detail}"
