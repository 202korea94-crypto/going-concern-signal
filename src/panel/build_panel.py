"""P1 패널: staging(보고서 × 계정) → 회사 × 사업연도 × 표준계정 (매핑표 v1, 당기·전기).

    python src/panel/build_panel.py --year 2024     # data/processed/fs_staging_2024.csv → data/processed/panel_2024.csv

규칙 (매핑표 `src/panel/account_map_v1.csv`, 2026-12-22 원택 님 결정)
- sum: 목록의 account_id 를 모두 더함 / first: 앞에서부터 처음 있는 것 하나 (묶음 표시와 순수 계정이 겹치지 않게)
- 같은 회사에 같은 account_id 줄이 여럿이면 표시 순서(ord)가 가장 앞인 줄 하나만 (상위 줄이 먼저 나옴 — 하위 내역을 두 번 세지 않게)
- 손익은 IS 가 있으면 IS, 없으면 CIS (단일 포괄손익계산서 회사가 대부분, P1 첫 실행: 영업이익 IS 7% · CIS 90%)
- 값이 없으면 0 이 아니라 빈 값. **총차입금**(단기 + 유동성장기 + 장기 + 사채, 리스·주식연계사채 제외)만 예외:
  차입 id 가 하나도 없고 재무상태표에 '차입금'·'사채' 이름 줄도 없으면 0 (무차입), 이름 줄이 있으면 빈 값 + borrow_status '미확인'
  — 못 찾은 차입을 0 으로 두면 차입이 많은 회사가 무차입으로 보인다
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
    bs = g[g.sj_div == "BS"]
    names = bs.account_nm.str.replace(" ", "", regex=False)
    has_name = (names.str.contains(BORROW_NAME) & ~names.str.contains(NOT_BORROW_NAME)).any()
    for col in ("cur", "prev"):
        parts = [out[f"{b}_{col}"] for b in BORROW]
        if any(pd.notna(p) for p in parts):
            out[f"total_borrowings_{col}"] = sum(p for p in parts if pd.notna(p))
            status = "id"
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
