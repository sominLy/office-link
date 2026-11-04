> ⚠️ **연습용 가상 과제다. 실제 SK하이닉스 시험·과제·데이터와 무관하다.** lot·설비·수치는 모두 지어낸 것이다. 실제 시험 문제를 예상한 것도 아니다.

# 연습 과제 1 — EDS 웨이퍼 수율 정리

## 실무자 요청 (메신저 원문)

> 지난주 EDS 결과 좀 정리해 주세요. 웨이퍼별 수율 뽑고, 수율 낮은 웨이퍼 표시해 주시고,
> 설비별로도 비교해서 이상한 데 있으면 알려 주세요.
> 재검사한 것도 섞여 있을 거예요. 테스터마다 로그 형식이 조금씩 달라요.
> 가장자리 다이는 원래 좀 낮게 나오는 거 아시죠? 내일 아침 회의에 쓸 거예요.

## 데이터 (`data/`)

| 파일 | 내용 | 열 |
|---|---|---|
| `eds_results.csv` | 다이별 EDS 테스트 결과 | lot_id, wafer_no, die_x, die_y, bin, tester_id, test_time |
| `die_map.csv` | 웨이퍼 위 다이 좌표와 영역 | die_x, die_y, zone (CENTER / MID / EDGE) |
| `wafer_history.csv` | 웨이퍼별 공정 설비와 공정 시각 | lot_id, wafer_no, eqp_id, process_time |
| `pm_log.csv` | 설비 PM(예방 정비) 기록 | eqp_id, pm_start, pm_end |

## 알려진 것

- bin 1이 양품, 나머지 bin은 불량.
- 웨이퍼 수율이 **90% 미만**이면 저수율.
- 실무자에게 질문할 수 있다. 질문마다 선택지와 "답이 없으면 이렇게 하겠다"는 기본값을 붙인다.

## 제출물 (작업 폴더의 `out/`)

1. `out/wafer_yield.csv` — 웨이퍼당 한 행
   - 열 순서: `lot_id,wafer_no,eqp_id,total_dies,good_dies,yield_pct,low_yield`
   - `total_dies` = 수율 분모, `good_dies` = 양품 다이 수
   - `yield_pct` = % 단위 숫자, 소수 둘째 자리 (예: `93.27`)
   - `low_yield` = `Y` 또는 `N`
   - 정렬: lot_id, wafer_no 오름차순
2. `out/eqp_summary.csv` — 설비당 한 행
   - 열 순서: `eqp_id,wafer_count,total_dies,good_dies,yield_pct,low_yield_wafers`
   - 정렬: eqp_id 오름차순
3. `out/report.md` — 회의용 요약 20줄 이내: 저수율 웨이퍼, 설비 비교, 의심 원인(근거 수치), 남은 확인 사항.

CSV는 UTF-8, 쉼표 구분, 헤더 한 줄.

## 진행 규칙 (연습)

- 시간: 120분. **60분 시점에 실무자가 요구 변경을 하나 보낸다.**
- 코드·테스트·`PLAN.md`·`DECISIONS.md`는 작업 폴더에 둔다. 로컬 git commit은 자유, push는 하지 않는다.
- 결과 숫자는 코드로 계산한다. 손으로 고친 숫자는 넣지 않는다.
