"""P1 패널: staging(보고서 × 계정) → 회사 × 사업연도 × 표준계정 (매핑표 v1, 당기·전기).

    python src/panel/build_panel.py --year 2024     # data/processed/fs_staging_2024.csv → data/processed/panel_2024.csv

규칙 (매핑표 `src/panel/account_map_v1.csv`, 2026-12-22 결정)
- sum: 목록의 account_id 를 모두 더함 / first: 앞에서부터 처음 있는 것 하나 (묶음 표시와 순수 계정이 겹치지 않게)
- 같은 회사에 같은 account_id 줄이 여럿이면 표시 순서(ord)가 가장 앞인 줄 하나만 (상위 줄이 먼저 나옴 — 하위 내역을 두 번 세지 않게)
- 손익은 IS 가 있으면 IS, 없으면 CIS (단일 포괄손익계산서 회사가 대부분, P1 첫 실행: 영업이익 IS 7% · CIS 90%)
- 값이 없으면 0 이 아니라 빈 값. **총차입금**(단기 + 유동성장기 + 장기 + 사채, 리스·주식연계사채 제외)만 예외:
  차입 id 가 하나도 없고 재무상태표에 '차입금'·'사채' 이름 줄도 없으면 0 (무차입), 이름 줄이 있으면 빈 값 + borrow_status '미확인'
  — 못 찾은 차입을 0 으로 두면 차입이 많은 회사가 무차입으로 보인다
- 차입금 이름 보충 (2026-12-22 결정): 표준계정코드 미사용 줄 중 이름이 **정확히** NAME_FALLBACK 에 있는 줄은
  그 항목의 id 값이 없을 때만 채운다 → borrow_status '이름'. 첫 실행에서 미확인 217곳 중 99곳이 이런 줄이었다.
  '차입금'처럼 나뉘지 않은 이름은 borrowings_unsplit 으로 따로 둔다 (단기·장기 중 어디인지 모름)
- fs_amended: 재무제표 접수번호가 원본이 아님 (P1 결정 3: 표시하고 민감도 분석)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED  # noqa: E402

MAP = Path(__file__).with_name("account_map_v1.csv")
BORROW = ("st_borrowings", "current_ltd", "lt_borrowings", "bonds")
BORROW_NAME = r"차입금|사채"
NOT_BORROW_NAME = r"전환|신주인수권|교환|리스|사채할인|사채할증|상환할증|전환권|조정"
NO_STD_ID = "미사용"          # '-표준계정코드 미사용-'
NAME_FALLBACK = {             # 공백 뺀 이름 → 항목
    "단기차입금": "st_borrowings", "유동차입금": "st_borrowings", "단기사채": "st_borrowings",
    "유동성장기차입금": "current_ltd", "유동성사채": "current_ltd",
    "장기차입금": "lt_borrowings", "비유동차입금": "lt_borrowings",
    "사채": "bonds",
    "차입금": "borrowings_unsplit",
}


def load_map() -> pd.DataFrame:
    m = pd.read_csv(MAP, dtype=str).fillna("")
    m["ids"] = m.account_ids.str.split("|")
    m["sjs"] = m.sj.str.split("|")
    return m


def pick(lines: pd.DataFrame, rule: str, ids: list[str], col: str) -> float:
    """한 회사·한 재무제표의 줄들에서 표준계정 값 하나."""
    got = lines[lines.account_id.isin(ids)].drop_duplicates("account_id")   # 정렬돼 있음 → 첫 줄
    if got.empty:
        return float("nan")
    if rule == "first":
        got = got.set_index("account_id").reindex([i for i in ids if i in set(got.account_id)])
        return got[col].iloc[0]
    vals = got[col].dropna()
    return vals.sum() if len(vals) else float("nan")


CAPITAL_PARTS = ("dart_IssuedCapitalOfCommonStock", "dart_IssuedCapitalOfPreferredStock")
REVENUE_NAME = r"영업수익|매출액"


def fill_tag_gaps(g: pd.DataFrame, out: dict) -> None:
    """매핑표 id 로 못 찾은 두 경우만 보충 (매핑 v1.1, 2026-12-22 — 2023 위험 카드에서 알티캐스트 매출·자본금이 빈 값).
    - 자본금: ifrs-full_IssuedCapital 이 없으면 보통주자본금 + 우선주자본금 (2023 9곳 · 2024 8곳)
    - 매출: ifrs-full_Revenue 가 없고 ifrs-full_GrossProfit 줄의 이름이 '영업수익'·'매출액'이면 그 줄 (이름이 '매출총이익'이면 안 씀, 2023 24곳)"""
    bs = g[g.sj_div == "BS"]
    pl_sj = "IS" if (g.sj_div == "IS").any() else "CIS"
    pl = g[g.sj_div == pl_sj]
    for col in ("cur", "prev"):
        if pd.isna(out.get(f"issued_capital_{col}")):
            v = pd.to_numeric(bs[bs.account_id.isin(CAPITAL_PARTS)].drop_duplicates("account_id")[col], errors="coerce").dropna()
            if len(v):
                out[f"issued_capital_{col}"] = v.sum()
        if pd.isna(out.get(f"revenue_{col}")):
            r = pl[(pl.account_id == "ifrs-full_GrossProfit") & pl.account_nm.str.contains(REVENUE_NAME)
                   & ~pl.account_nm.str.contains("매출총이익")]
            v = pd.to_numeric(r[col], errors="coerce").dropna()
            if len(v):
                out[f"revenue_{col}"] = v.iloc[0]


def company_row(g: pd.DataFrame, m: pd.DataFrame) -> dict:
    g = g.assign(_ord=pd.to_numeric(g.ord, errors="coerce")).sort_values(["sj_div", "_ord"])
    out = {}
    for r in m.itertuples():
        sj = r.sjs
        if sj == ["IS", "CIS"]:                      # 손익: IS 우선
            sj = ["IS"] if (g.sj_div == "IS").any() else ["CIS"]
        lines = g[g.sj_div.isin(sj)]
        for col in ("cur", "prev"):
            out[f"{r.std}_{col}"] = pick(lines, r.rule, r.ids, col)
    fill_tag_gaps(g, out)
    bs = g[g.sj_div == "BS"]
    names = bs.account_nm.str.replace(" ", "", regex=False)
    has_name = (names.str.contains(BORROW_NAME) & ~names.str.contains(NOT_BORROW_NAME)).any()
    no_id = bs[bs.account_id.astype(str).str.contains(NO_STD_ID) & names.isin(NAME_FALLBACK)]
    no_id = no_id.assign(fb_std=names[no_id.index].map(NAME_FALLBACK)).drop_duplicates("fb_std")  # 항목마다 첫 줄
    for col in ("cur", "prev"):
        parts = [out[f"{b}_{col}"] for b in BORROW]
        by_name = 0
        out[f"borrowings_unsplit_{col}"] = float("nan")
        for r in no_id.itertuples():
            v = pd.to_numeric(getattr(r, col), errors="coerce")
            if pd.isna(v):
                continue
            if r.fb_std == "borrowings_unsplit":
                if not any(pd.notna(p) for p in parts):      # id 로 잡은 차입이 있으면 묶음은 겹칠 수 있어 안 씀
                    out[f"borrowings_unsplit_{col}"] = v
                    by_name += 1
            elif pd.isna(out[f"{r.fb_std}_{col}"]):
                out[f"{r.fb_std}_{col}"] = v
                by_name += 1
        parts = [out[f"{b}_{col}"] for b in BORROW] + [out[f"borrowings_unsplit_{col}"]]
        if any(pd.notna(p) for p in parts):
            out[f"total_borrowings_{col}"] = sum(p for p in parts if pd.notna(p))
            status = "이름" if by_name else "id"       # 이름 = 한 항목이라도 이름으로 보충
        elif has_name:
            out[f"total_borrowings_{col}"] = float("nan")
            status = "미확인"
        else:
            out[f"total_borrowings_{col}"] = 0.0
            status = "무차입"
        if col == "cur":
            out["borrow_status"] = status
    return out


def build(year: int) -> pd.DataFrame:
    st = pd.read_csv(PROCESSED / f"fs_staging_{year}.csv", dtype={"corp_code": str, "rcept_no": str, "ord": str})
    m = load_map()
    rows = []
    for code, g in st.groupby("corp_code"):
        rows.append({"corp_code": code, "year": year, "fs_rcept_no": g.rcept_no.iloc[0], **company_row(g, m)})
    p = pd.DataFrame(rows)
    fp = PROCESSED / f"filings_{year}.csv"
    if fp.exists() and len(p):
        orig = pd.read_csv(fp, dtype=str).set_index("corp_code").orig_rcept_no
        p["fs_amended"] = p.corp_code.map(orig).ne(p.fs_rcept_no) & p.corp_code.isin(orig.index)
    else:
        p["fs_amended"] = pd.NA
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    a = ap.parse_args(argv)
    p = build(a.year)
    out = PROCESSED / f"panel_{a.year}.csv"
    p.to_csv(out, index=False, encoding="utf-8-sig")
    m = load_map()
    print(f"{a.year}: 패널 {len(p):,}곳 · 정정본 숫자 {int(p.fs_amended.fillna(False).sum()):,}곳")
    print("표준계정별 값 있는 회사 비율 (당기):")
    for r in m.itertuples():
        print(f"  {p[f'{r.std}_cur'].notna().mean():6.1%}  {r.std:<26} {r.group}")
    print(f"  {p.total_borrowings_cur.notna().mean():6.1%}  total_borrowings           (계산)")
    print(f"차입 판정: {p.borrow_status.value_counts().to_dict()}")
    print(f"저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
