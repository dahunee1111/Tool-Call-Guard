# 다른 곳에서 온 것의 출처와 라이선스

이 저장소의 코드와 문서, 측정 결과는 [LICENSE](LICENSE)의 MIT 라이선스로 공개합니다. 다른 사람이 만든 것이 들어 있는 곳과 그 라이선스를 여기에 적습니다.

## τ²-bench

Sierra Research가 만든 벤치마크입니다. 원본은 <https://github.com/sierra-research/tau2-bench>이고 MIT 라이선스입니다. 라이선스 전문은 [licenses/tau2-bench.txt](licenses/tau2-bench.txt)에 있습니다. 측정에 쓴 커밋(`c93a1616fa14a7a9fb1a4ff61bb426ba116b4199`)의 `LICENSE` 파일 그대로입니다.

이 저장소는 τ²-bench의 코드를 담지 않습니다. 측정과 테스트는 그 커밋을 받아서 고치지 않고 씁니다. 다만 τ²-bench는 실행 기록에 항공 도메인의 정책 문서와 과제 정의를 함께 적고, 기록 속 도구 호출의 결과는 τ²-bench의 항공 데이터입니다. 그래서 아래 파일에 τ²-bench의 내용이 들어 있습니다.

| 들어 있는 것 | 파일 |
| --- | --- |
| 정책 문서 전문과 과제 정의 | `results/final/d26_A_test/results.json`<br>`results/final/d26_B_test/results.json`<br>`results/final/d26_E_test/results.json`<br>`tests/fixtures/smoke_qwen3-4b_train_0_1.json` |
| 정책 문서 전문 | `results/excerpts/d25_focus_C_14_1.json`<br>`results/excerpts/d25_focus_E_20_12.json` |
| 정책 문서에서 인용한 문장 | 게이트의 코드(`src/tool_call_guard/airline/`), `results/curated/gates_ko.json`, `tests/snapshots/condition_b_addendum.txt`, `docs/`의 일부 문서 |
| 도구 호출의 인자와 결과 | `results/`의 실행 기록과, 그것으로 만든 사이트의 실행 기록 화면. 시연 영상(`docs/demo/`)과 사이트의 개요 화면에 올린 같은 영상에도 시연에서 부른 도구의 인자와 결과(예약 번호, 사용자 ID, 항공편)가 보입니다 |

## 사이트의 묶음에 든 패키지

`web/`을 빌드하면 아래 패키지의 코드나 글꼴이 사이트의 묶음에 들어갑니다. 빌드는 묶음에 실제로 든 패키지의 라이선스 파일을 사이트의 `licenses/` 폴더에 함께 냅니다. 버전은 `web/package-lock.json`에 있습니다.

| 패키지 | 라이선스 | 사이트에 내는 파일 |
| --- | --- | --- |
| react | MIT | `licenses/react.txt` |
| react-dom | MIT | `licenses/react-dom.txt` |
| scheduler | MIT | `licenses/scheduler.txt` |
| react-router | MIT | `licenses/react-router.txt` |
| lucide-react | ISC (Feather에서 온 기호는 MIT) | `licenses/lucide-react.txt` |
| @fontsource/noto-sans-kr | OFL-1.1 | `licenses/noto-sans-kr.txt` |
| @fontsource/black-han-sans | OFL-1.1 | `licenses/black-han-sans.txt` |
| @fontsource/ibm-plex-mono | OFL-1.1 | `licenses/ibm-plex-mono.txt` |
| rolldown | MIT | `licenses/rolldown.txt` |
| vite | MIT | `licenses/vite.txt` |

rolldown과 vite는 빌드 도구입니다. 묶음을 만들면서 짧은 도우미 코드를 넣기 때문에 함께 적습니다. vite의 도우미는 Docker로 띄우는 사이트의 묶음에만 들어가고 공개 사이트의 묶음에는 들어가지 않습니다. 그래서 `licenses/vite.txt`도 Docker로 띄우는 사이트에만 있습니다.

사이트의 실행 기록에는 τ²-bench의 항공 데이터가 들어 있어서, τ²-bench의 라이선스도 `licenses/tau2-bench.txt`로 함께 냅니다.

## 파이썬 패키지와 Docker 이미지

이 저장소는 파이썬 패키지를 담지 않습니다. `uv sync`가 `uv.lock`에 적힌 버전을 받아 설치합니다. `deploy/Dockerfile`로 이미지를 만들면 그 패키지들과 τ²-bench가 이미지에 들어가고, 각자의 라이선스를 따릅니다. 이 저장소는 만든 이미지를 배포하지 않습니다.
