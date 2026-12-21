"""P1 보고: 재무제표 staging 의 account_id 출현 빈도 · 품질 관문(대차 일치) · 정정본 비율 · 선택적 누락.

    python src/panel/fs_report.py --year 2024
    → reports/fs_account_freq_<연도>.csv  (계정별 회사 수 — 표준계정 매핑표 v1 을 고를 재료, 집계값이라 저장소에 올림)
    → data/processed/fs_quality_<연도>.csv (회사별 관문 결과)

품질 관문 (ROADMAP v2 4절). 통과 못 한 회사는 패널에 넣지 않고 이유를 남긴다
- 대차 일치: 자산총계 = 부채총계 + 자본총계 (허용 오차: 자산의 0.1% 또는 1원 중 큰 것 — 단수 차이)
- 핵심 계정 결측: 세 총계 중 하나라도 없음
선택적 누락: 재무제표가 없는(013) 비율을 사건 회사 대 비사건 회사로 비교 (부실 회사일수록 빠질 수 있음)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED  # noqa: E402
from src.panel.staging import build  # noqa: E402

TOTALS = {"assets": "ifrs-full_Assets", "liabilities": "ifrs-full_Liabilities", "equity": "ifrs-full_Equity"}
NON_STANDARD = "-표준계정코드 미사용-"          # DART 가 회사 고유 계정에 붙이는 account_id (확인 전: 표기가 다를 수 있음)


def account_freq(df: pd.DataFrame) -> pd.DataFrame:
    """sj_div × account_id 별로 그 계정을 쓴 회사 수와 대표 계정명."""
    n = df.corp_code.nunique()
    g = df.groupby(["sj_div", "account_id"])
    out = pd.DataFrame({"companies": g.corp_code.nunique(),
                        "top_name": g.account_nm.agg(lambda s: s.value_counts().index[0]),
                        "n_names": g.account_nm.nunique()}).reset_index()
    out["share"] = (out.companies / n).round(4)
    return out.sort_values(["sj_div", "companies"], ascending=[True, False])


def balance_check(df: pd.DataFrame) -> pd.DataFrame:
    bs = df[df.sj_div == "BS"]
    piv = {k: bs[bs.account_id == v].drop_duplicates("corp_code").set_index("corp_code").cur for k, v in TOTALS.items()}
    q = pd.DataFrame(piv).reindex(df.corp_code.unique())
    diff = (q.assets - (q.liabilities + q.equity)).abs()
    tol = (q.assets.abs() * 0.001).clip(lower=1)
    q["gate"] = "통과"
    q.loc[diff > tol, "gate"] = "대차 불일치"
    q.loc[q[list(TOTALS)].isna().any(axis=1), "gate"] = "총계 결측"
    return q


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    a = ap.parse_args(argv)
    df, st = build(a.year)
    print(f"{a.year}: 응답 {len(st):,}곳 · 상태 {st.value_counts().to_dict()} · 재무제표 있는 회사 {df.corp_code.nunique():,} · 행 {len(df):,}")
    if df.empty:
        return 1

    # 정정본 비율: 응답 rcept_no 가 원본(공시검색)과 다른가
    fp = PROCESSED / f"filings_{a.year}.csv"
    if fp.exists():
        f = pd.read_csv(fp, dtype=str).set_index("corp_code").orig_rcept_no
        r = df.drop_duplicates("corp_code").set_index("corp_code").rcept_no
        known = r.index.isin(f.index)
        amend = (r[known] != f.reindex(r.index[known])).sum()
        print(f"재무제표 접수번호가 원본이 아닌 곳(정정본 숫자): {int(amend):,} / {int(known.sum()):,} · 원본 정보 없음 {int((~known).sum()):,}")
    else:
        print("원본 접수번호 파일 없음 — collect_filings.py 먼저")

    fr = account_freq(df)
    out = ROOT / "reports" / f"fs_account_freq_{a.year}.csv"
    fr.to_csv(out, index=False, encoding="utf-8-sig")
    ns = df.account_id.eq(NON_STANDARD)
    print(f"계정 종류 {len(fr):,} · 표준계정코드 미사용 행 {int(ns.sum()):,} ({ns.mean():.1%}) · 빈 account_id {int(df.account_id.eq('').sum()):,}")
    print(f"금액 칸(당기): {df.cur_kind.value_counts().to_dict()}")
    for sj in ("BS", "IS", "CIS", "CF"):
        top = fr[(fr.sj_div == sj) & (fr.account_id != NON_STANDARD)].head(12)
        print(f"\n[{sj}] 많이 쓰는 계정 (회사 비율)")
        for x in top.itertuples():
            print(f"  {x.share:6.1%}  {x.account_id:<55} {x.top_name}")

    q = balance_check(df)
    q.to_csv(PROCESSED / f"fs_quality_{a.year}.csv", encoding="utf-8-sig")
    print(f"\n품질 관문 (대차 일치): {q.gate.value_counts().to_dict()}")

    ev = PROCESSED / f"eval_rows_{a.year}.csv"
    if ev.exists():
        e = pd.read_csv(ev, dtype={"corp_code": str})
        e = e[~e.excluded & e.y_any.notna()]
        has = e.corp_code.isin(df.corp_code.unique())
        for y in (1.0, 0.0):
            m = e.y_any == y
            print(f"선택적 누락 — {'사건' if y else '비사건'} 회사 {int(m.sum()):,}곳 중 재무제표 없음 {int((m & ~has).sum())} ({(~has[m]).mean():.1%})")
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
