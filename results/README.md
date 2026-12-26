# results

| 폴더 | 무엇 | 결과표에 쓰는가 |
| --- | --- | --- |
| `dev/` | 개발 집합 측정 실행의 요약 (`eval.summarize`가 저장). 측정 실행의 요약만 둔다. | 예 (개발 집합 결과) |
| `checks/` | 연결·배선 확인 실행의 요약. 로컬 모델 등으로 실행 형식을 확인한 것이다. | 아니오 |
| `final/` (2026-12-26) | 최종 측정 세 실행(`d26_A_test`, `d26_E_test`, `d26_B_test`)의 요약(`<이름>.json`)과 실행 기록 전체(`<이름>/`, 콘솔 로그는 `console.txt`). `eval.summarize --final-test`가 저장한다 (CLAUDE.md 절대 규칙 9). | 예 |

배선 확인 실행(`eval.run_tau2 --wiring-check` 또는 `--wiring-gate`)은 요약 코드가 측정으로 요약하지 않고 저장하지도 않는다. 그 기록은 `docs/experiment-log.md`에 적는다.

2026-12-26 전에 만든 표(`tables/d24_*`, `tables/d25_*`)에는 '과제 분할' 줄이 없다. 지금 코드로 다시 만들면 그 줄 하나(.json은 `provenance.split`)만 늘고 숫자는 같다.
