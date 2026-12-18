"""이 프로젝트가 고정한 τ²-bench 버전. 커밋 해시는 이 파일 한 곳에만 둔다.

`external/tau2-bench`의 커밋이다 (docs/design.md 1절). 실행 스크립트는 이 버전이 아니면 실행을 거부하고,
요약 코드는 이 버전이 아닌 실행을 요약하지 않는다.

결과 파일의 `info.git_commit`은 믿지 않는다. τ²-bench의 `get_commit_hash()`가 **현재 작업 폴더**에서
`git rev-parse HEAD`를 부르기 때문에(tau2/utils/utils.py 88줄), 저장소 루트에서 실행하면 우리 커밋이 들어간다.
"""

TAU2_COMMIT = "c93a1616fa14a7a9fb1a4ff61bb426ba116b4199"
