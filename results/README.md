# results

| 폴더 | 무엇 | 결과표에 쓰는가 |
| --- | --- | --- |
| `dev/` | 개발 집합 측정 실행의 요약 (`eval.summarize`가 저장). 측정 실행의 요약만 둔다. | 예 (개발 집합 결과) |
| `checks/` | 연결·배선 확인 실행의 요약. 로컬 모델로 실행 형식을 확인한 것 1개와 유료 배선 확인 4개(`wiring_*.json`)다. | 아니오 |
| `final/` (2026-12-26) | 최종 측정 세 실행(`d26_A_test`, `d26_E_test`, `d26_B_test`)의 요약(`<이름>.json`)과 실행 기록 전체(`<이름>/`, 콘솔 로그는 `console.txt`). `eval.summarize --final-test`가 저장한다 (CLAUDE.md 절대 규칙 9). | 예 |
| `curated/` (2026-12-28) | 화면과 API가 읽는 숫자와 글 13개 (`runs.json`은 2026-12-29에 더했다). `kind`가 `computed`면 결과 파일에서 계산한 것, `transcribed`면 문서에서 옮겨 적은 것이다. `eval.curated`가 만든다. | 아니오 (표에서 나온 것이다) |
| `excerpts/` (2026-12-28) | 화면에 보여 줄 개발 집합 시행 2개의 전체 기록과 판정 기록. `eval.raw_extracts`가 만든다 (CLAUDE.md 절대 규칙 9의 예외). | 아니오 |

배선 확인 실행(`eval.run_tau2 --wiring-check` 또는 `--wiring-gate`)은 `eval.summarize`가 측정으로 요약하지 않고 저장하지도 않는다. 유료였던 4개는 비용을 다시 계산할 수 있게 `eval.raw_extracts`가 요약을 `checks/`에 따로 만든다. `measurement`가 false라 결과표가 거부한다. 만든 시각(`created_at`)과 만들 때의 커밋(`our_commit`)은 넣지 않는다. 기록은 `docs/experiment-log.md`에 있다.

`curated/`는 손으로 고치지 않는다. 입력 문서(`docs/failure-taxonomy.md`, `docs/limitations.md`, `docs/pre-test-freeze.md`, `docs/design-reference/screens/`)나 입력이 되는 결과 파일을 고쳤으면 `PYTHONUTF8=1 uv run python -m eval.curated`로 다시 만든다. 옮겨 적은 글은 `eval/curated_text.py`에 있다.

`snapshot.sha256` (2026-12-29)은 보고용 API의 응답을 파일로 내보낸 것(스냅숏)의 sha256 목록이다. 스냅숏 자체는 커밋하지 않는다. 결과 파일을 고쳐 응답이 달라졌으면 `PYTHONPATH=src uv run python -m server.snapshot --write-list`로 다시 쓴다.

2026-12-26 전에 만든 표(`tables/d24_*`, `tables/d25_*`)에는 '과제 분할' 줄이 없다. 지금 코드로 다시 만들면 그 줄 하나(.json은 `provenance.split`)만 늘고 숫자는 같다.
