# going-concern-signal — 계속기업 불확실성 단락은 얼마나 경고 역할을 하나

> 🚧 **진행 중 (로드맵 v2 P0 — 1단계 금감원 수치 재현 완료)** — 계획은 `docs/ROADMAP.md`(v2), 기록은 `docs/LOG.md`. 32.1%·1.4%는 금감원 발표값입니다.

감사보고서에 **계속기업 관련 중요한 불확실성 단락(계중불)**이 붙은 상장사가 이듬해 상장폐지되거나 비적정 의견을 받는 비율을 직접 계산하고,
재무비율을 더해 감사인이 위험평가에 쓸 수 있는 조기경보 점수를 만든다. (예측이 아니라 **신호의 크기를 잰다**)

- 질문: 적정 의견인데 계중불이 붙은 회사는 이듬해 얼마나 자주 무너지나? 재무비율을 더하면 더 잘 가려내나?
- 첫 마일스톤 (2027년 1월): 금감원 발표 "2024년 계중불 84곳 중 27곳(32.1%) vs 미기재 1.4%" 재현
- 사전 예측 커밋 (2027년 2월 말): 결과를 보기 전에 위험 점수 상위 목록을 커밋해 날짜를 고정 → 2027년 3월 감사보고서로 채점
- 원칙: 계중불 판별은 규칙 · 외부 API AI · 로컬 AI 를 수작업 정답 100건으로 비교 / 근거 없는 숫자 없음 / 민감정보·원본 데이터는 저장소 밖

## 진행 단계

| 단계 | 내용 | 상태 |
|---|---|---|
| 0 | 데이터 소스 확인 (`src/collect/check_sources.py`) — 결과는 `docs/LOG.md` | 완료 (2026-12-16) |
| 1 | 2024 사업연도 수집 → 계중불 표시 → 금감원 수치 재현 | 완료 (2026-12-16) — 같은 정의(폐지 사유 발생 포함)에서 계중불 79곳 중 25곳(31.6%) · 미기재 2.0%. 금감원은 84곳 중 27곳(32.1%) · 미기재 1.4%. 두 비율을 한 정의로 동시에 맞추지는 못함 (`docs/LOG.md` 1-5) |
| 2 | 2019~2025 확장, 원문 100건 수작업 검증, 판별 방법 3가지 비교 | 진행 중 — 로드맵 v2 P0: 평가행 표 `src/model/eval_rows.py` (계중불 판정 순서·근거 열, 사건 열 분리, 금융업 제외) |
| 3 | 사전 예측 커밋 | |
| 4 | 재무변수 결합, 로지스틱 회귀, 사전 예측 채점 | |

## 시작하기

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env      # .env 에 DART_API_KEY 입력 (채팅·커밋에 올리지 않기)
python src/collect/check_sources.py --sample 100
```

## 폴더

```
data/raw        API 원본 응답 (저장소에 안 올림)
data/processed  가공 결과 (저장소에 안 올림)
src/collect     수집     src/extract  계중불 판별     src/model  모델
notebooks       분석 노트   reports     결과 표·그림
```

## 데이터 출처와 받은 조건

| 자료 | 받는 법 | 받은 날 · 조건 |
|---|---|---|
| 감사의견 | OpenDART `accnutAdtorNmNdAdtOpinion` (사업보고서 11011) | 스크립트가 받음, 원본 JSON 은 `data/raw/audit_opinion/<연도>/` |
| 업종코드 (금융업 제외) | OpenDART `company.json` (기업개황, **현재** 상태) | `src/collect/collect_company.py` 가 받음, 원본은 `data/raw/company/` |
| 고유번호 | OpenDART `corpCode.xml` | 스크립트가 받음 (`data/raw/corpCode.zip`) |
| 상장폐지 | KIND > 투자유의사항 > 기타사항 > 상장폐지현황 → 엑셀 | 2026-12-16, 폐지일 1999-01-04 ~ 2026-12-09, 1,807건 → `data/raw/kind_delisted.xls` |

