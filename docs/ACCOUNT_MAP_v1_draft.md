# 표준계정 매핑표 v1 — 초안 (2026-12-22, 결정 5가지 확정 · account_id 확인 전)

**상태: 초안.** 실제 데이터(계정 빈도)를 보기 전에 회계 기준으로 먼저 고른 목록이다. account_id 는 IFRS·DART 택사노미 이름을 **기억으로 적은 후보**라서, `fs_report.py` 결과의 출현 빈도로 하나씩 확인한다. 
목적: M2 비율(유동비율 · 부채비율 · 자본잠식 · 현금/단기차입 · 이자보상 · 영업현금흐름)과 M3 증감을 계산할 최소 계정. 하위 계정은 넣지 않는다 (ROADMAP v2: 30~40개).

## 재무상태표 (BS) — 23개

| # | 표준계정 | 후보 account_id | 쓰는 곳 | 메모 |
|---|---|---|---|---|
| 1 | 현금및현금성자산 | ifrs-full_CashAndCashEquivalents | 현금/단기차입, 현금 증감 | |
| 2 | 단기금융상품 | dart_ShortTermDepositsNotClassifiedAsCashEquivalents | 유동성 보조 | id 불확실 |
| 3 | 매출채권 | ifrs-full_CurrentTradeReceivables · dart_ShortTermTradeReceivable | 매출 대비 채권 증가 | 회사마다 '매출채권 및 기타채권'으로 묶음 → 합산 기준 정해야 함 |
| 4 | 재고자산 | ifrs-full_Inventories | 재고 증가 | |
| 5 | 유동자산 | ifrs-full_CurrentAssets | 유동비율 | |
| 6 | 유형자산 | ifrs-full_PropertyPlantAndEquipment | 자산 구성 | |
| 7 | 무형자산 | ifrs-full_IntangibleAssetsOtherThanGoodwill | 개발비 자산화 의심 | |
| 8 | 비유동자산 | ifrs-full_NoncurrentAssets | | |
| 9 | 자산총계 | ifrs-full_Assets | 품질 관문, 분모 | |
| 10 | 매입채무 | ifrs-full_TradeAndOtherCurrentPayablesToTradeSuppliers · dart_ShortTermTradePayables | 지급 지연 | 매출채권과 같은 묶음 문제 |
| 11 | 단기차입금 | ifrs-full_ShorttermBorrowings | 현금/단기차입 | 결측 많을 것 (미확인 항목) |
| 12 | 유동성장기부채 | ifrs-full_CurrentPortionOfLongtermBorrowings | 현금/단기차입 | 유동성사채를 따로 쓰는 회사 있음 → 합산 |
| 13 | 유동 전환사채 등 | (회사 고유 계정 많음) | 만기 압박 | **코스닥 부실의 단골** — 계정명 규칙으로 잡을지 결정 필요 |
| 14 | 유동부채 | ifrs-full_CurrentLiabilities | 유동비율 | |
| 15 | 장기차입금 | ifrs-full_LongtermBorrowings | 총차입금 | |
| 16 | 사채 | ifrs-full_BondsIssued | 총차입금 | |
| 17 | 리스부채 | ifrs-full_LeaseLiabilities (유동·비유동) | 총차입금? | 차입금에 넣을지 결정 필요 |
| 18 | 비유동부채 | ifrs-full_NoncurrentLiabilities | | |
| 19 | 부채총계 | ifrs-full_Liabilities | 품질 관문, 부채비율 | |
| 20 | 자본금 | ifrs-full_IssuedCapital | 자본잠식률 | |
| 21 | 이익잉여금(결손금) | ifrs-full_RetainedEarnings | 결손 누적 | |
| 22 | 자본총계 | ifrs-full_Equity | 품질 관문, 부채비율, 완전자본잠식 | |
| 23 | 총차입금 (계산) | 11 + 12 + 13 + 15 + 16 (+17?) | 차입 의존도 | 사람이 합산 규칙 확정 |

## 손익계산서 (IS · CIS) — 8개

| # | 표준계정 | 후보 account_id | 쓰는 곳 | 메모 |
|---|---|---|---|---|
| 24 | 매출액 | ifrs-full_Revenue | 매출 증감, 분모 | |
| 25 | 매출원가 | ifrs-full_CostOfSales | 매출총이익률 | 성격별 표시 회사는 없음 |
| 26 | 판매비와관리비 | dart_TotalSellingGeneralAdministrativeExpenses | | |
| 27 | 영업이익(손실) | dart_OperatingIncomeLoss | 영업손실 여부, 연속 적자, 이자보상 | IFRS 표준 요소가 아니라 DART 확장 |
| 28 | 금융원가 | ifrs-full_FinanceCosts | 이자보상 (대용) | **이자비용을 따로 표시하는 회사가 적음** → 금융원가로 대신할지 결정 필요 |
| 29 | 법인세비용차감전순이익 | ifrs-full_ProfitLossBeforeTax | | |
| 30 | 당기순이익(손실) | ifrs-full_ProfitLoss | 순손실, 결손 | |
| 31 | 지배주주 귀속 순이익 | ifrs-full_ProfitLossAttributableToOwnersOfParent | — | **별도재무제표에는 보통 없음 → 빼는 쪽 추천** |

- 단일 포괄손익계산서 회사는 손익 계정이 IS 가 아니라 CIS 에 있다 → 매핑은 IS·CIS 둘 다에서 찾는다

## 현금흐름표 (CF) — 4개

| # | 표준계정 | 후보 account_id | 쓰는 곳 |
|---|---|---|---|
| 32 | 영업활동현금흐름 | ifrs-full_CashFlowsFromUsedInOperatingActivities | 영업현금 음수, 발생액 |
| 33 | 투자활동현금흐름 | ifrs-full_CashFlowsFromUsedInInvestingActivities | |
| 34 | 재무활동현금흐름 | ifrs-full_CashFlowsFromUsedInFinancingActivities | 외부 자금 의존 |
| 35 | 이자의 지급 | ifrs-full_InterestPaidClassifiedAsOperatingActivities · …AsFinancingActivities | 이자보상(현금 기준) | 영업·재무 어느 쪽에 분류했는지 회사마다 다름 → 합산 |

## 결정 (2026-12-22, 원택 님 — Claude 추천대로)

1. **이자보상배율**: 이자 = 현금흐름표 '이자의 지급'(영업·재무 합산), 없으면 금융원가로 대체 + 출처 열. 이유: 금융원가엔 외환·파생 손실이 섞임, 이자 지급은 K-IFRS 1007 별도 공시라 표시율이 높을 것 (확인 전)
2. **전환사채(#13)**: 원계정(A)에 넣지 않고 **회계사 설계 변수(B)** — 계정명 '전환사채' 포함 규칙으로 유동 전환사채 금액. 이유: 계정명이 제각각이라 A 에선 결측이 많고, '코스닥 부실의 전환사채'는 회계사 지식이라 A 대 B 질문에 맞음
3. **리스부채(#17)**: 총차입금에서 **뺌**, 별도 계정으로 보관. 이유: 부실 신호는 금융 차입·사채 만기 압박, 리스부채는 IFRS 16 이후 업종 효과가 섞임 (포함 버전은 민감도 분석으로)
4. **묶음 표시('매출채권 및 기타채권')**: 같은 계정으로 봄, 단 회사별 연도 간 같은 표시인지 검사. 이유: 순수 매출채권만 쓰면 결측이 큼, 증감률은 같은 회사 안의 일관성이 중요
5. **#31 지배주주 순이익**: **뺌**. 이유: 별도재무제표엔 비지배지분이 없어 당기순이익과 같음

→ 표준계정 34개 (#31 제외). 총차입금(#23) = 단기차입금 + 유동성장기부채 + 장기차입금 + 사채 (리스·전환사채 제외, 전환사채는 B 변수로)

## 다음 (실행 결과가 나오면)

- 각 후보 account_id 의 실제 출현 회사 비율을 옆에 채움 → 50% 미만이면 다른 id · 계정명 규칙 추가
- 원택 님 승인 → `src/panel/account_map_v1.csv` 로 고정 (바꾸면 v2, 이전 평가는 무효 — ROADMAP v2 3절)
