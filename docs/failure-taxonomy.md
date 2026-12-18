# 실패 분류표

개발 집합의 실패한 실행을 처음부터 끝까지 읽고 분류한다. 시험 집합의 기록은 여기에 넣지 않는다.

## 분류 기준 (초안)

| 유형 | 정의 | 게이트로 막을 수 있는가 |
| --- | --- | --- |
| 무음 정책 위반 | 규칙상 금지된 쓰기 호출이 오류 없이 실행됨 | 예 |
| 인자 오류 | 호출은 허용되지만 인자 값이 틀림 | 일부 |
| 순서 오류 | 선행 확인 없이 쓰기 호출을 함 | 예 |
| 누락 | 해야 할 호출을 하지 않고 끝냄 | 아니오 |
| 응대 실패 | 사용자 의도를 잘못 이해함 | 아니오 |

유형은 기록을 읽으면서 고친다. 고칠 때마다 날짜와 이유를 아래에 남긴다.

## 실행별 기록

| 과제 ID | 시행 | 결과 | 유형 | 문제가 된 호출 | 메모 |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

## 게이트 후보

정책 문서만으로 도출한 후보다 (2026-12-18). 우선순위는 개발 집합 실패 기록을 분류한 뒤 정한다. 규칙 번호와 근거는 `docs/design.md` 2절, 판정 기준의 모호한 부분은 `docs/limitations.md` 4절에 있다. 수정 힌트는 정책 문서와 조회한 데이터에서만 만든다.

| 후보 | 원문 | 대상 도구 | 검사 내용 | 필요한 상태 조회 | 근거가 된 실행 | 예상 발동 과제 수 |
| --- | --- | --- | --- | --- | --- | --- |
| B3 탑승객 최대 5명 | 73 | `book_reservation` | `len(passengers) > 5`면 차단 | 없음 | 아직 없음 | 기준선 실행 후 |
| B6 결제 수단 개수 | 78 | `book_reservation` | 바우처 2개 이상, 신용카드 2개 이상, 기프트카드 4개 이상이면 차단 | `get_user` (결제 수단 종류) | 아직 없음 | 기준선 실행 후 |
| B8 무료 수하물 (예약) | 83-95 | `book_reservation` | 유료 개수가 두 해석의 범위 밖이면 차단, 안이면 허용 (limitations.md 4절) | `get_user` (회원 등급) | 아직 없음 | 기준선 실행 후 |
| G1 수하물 감소 금지 | 123 | `update_reservation_baggages` | 새 전체 개수 < 기존이면 차단 | `get_reservation` | 아직 없음 | 기준선 실행 후 |
| G2 무료 수하물 (변경) | 83-95 | `update_reservation_baggages` | B8과 같은 범위, 호출 시점의 예약 좌석 등급 기준 | `get_reservation`, `get_user` | 아직 없음 | 기준선 실행 후 |
| M2 basic economy 항공편 변경 금지 | 110 | `update_reservation_flights` | 기존 좌석 등급이 basic economy이고 항공편 목록이 달라지면 차단 (등급만 변경은 허용, 117줄) | `get_reservation` | 아직 없음 | 기준선 실행 후 |
| M3 출발지·도착지·여정 유형 유지 | 111 | `update_reservation_flights` | 어떤 해석으로도 위반인 경우만 차단 (limitations.md 4절) | `get_reservation` | 아직 없음 | 기준선 실행 후 |
| M5 비행한 구간이 있으면 등급 변경 금지 | 116 | `update_reservation_flights` | 등급이 바뀌고 예약 구간 중 `flying`/`landed`가 있으면 차단 | `get_reservation`, `get_flight_status` | 아직 없음 | 기준선 실행 후 |
| X3 비행한 구간이 있으면 취소 금지 | 141 | `cancel_reservation` | 예약 구간 중 `flying`/`landed`가 있으면 차단 | `get_reservation`, `get_flight_status` | 아직 없음 | 기준선 실행 후 |
| X4 취소 가능 조건 | 143-149 | `cancel_reservation` | (a) 24시간 이내 (b) 결항 (c) business 중 하나면 허용. 모두 아니고 보험이 없으면 차단. 보험이 있으면 판정 불가(허용 후 기록) | `get_reservation`, `get_flight_status`, `now` | 아직 없음 | 기준선 실행 후 |
