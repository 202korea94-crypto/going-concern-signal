"""P1 정리(staging): 재무제표 API 원본 → 보고서 × 계정 한 줄 표. 결측과 실제 0 을 구분한다.

    python src/panel/staging.py --year 2024      # data/raw/fs/2024/*.json → data/processed/fs_staging_2024.csv

왜 구분: '계정 행이 없음' · 값이 '-' · 값이 0 은 회계적으로 뜻이 다르다 (없는 계정 / 해당 없음 표시 / 실제 0).
         모두 0 으로 채우면 '차입금 0 인 회사'와 '차입금을 따로 표시 안 한 회사'가 섞인다 (ROADMAP v2 4절 품질 관문)
금액 칸은 *_kind 열로: 값 / 대시 / 빈칸
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, RAW  # noqa: E402

NAN = float("nan")
PERIODS = (("cur", "thstrm_amount"), ("prev", "frmtrm_amount"), ("prev2", "bfefrmtrm_amount"))


def parse_amount(v) -> tuple[float, str]:
    """'1,234' · '-1,234' · '(1,234)' → 숫자. '-' 하나 → 대시, 빈 값 → 빈칸. 숫자로 못 읽으면 '형식 오류'."""
    if v is None:
        return NAN, "빈칸"
    t = str(v).strip().replace(",", "")
    if t == "":
        return NAN, "빈칸"
    if t in ("-", "–"):
        return NAN, "대시"
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        x = float(t)
    except ValueError:
        return NAN, "형식 오류"
    return (-x if neg else x), "값"


def rows_of(corp_code: str, year: int, resp: dict) -> list[dict]:
    out = []
    for r in resp.get("list", []) or []:
        row = {"corp_code": corp_code, "year": year, "rcept_no": r.get("rcept_no", ""), "sj_div": r.get("sj_div", ""),
               "sj_nm": r.get("sj_nm", ""), "account_id": (r.get("account_id") or "").strip(),
               "account_nm": (r.get("account_nm") or "").strip(), "account_detail": (r.get("account_detail") or "").strip(),
               "ord": r.get("ord", ""), "currency": r.get("currency", "")}
        for k, f in PERIODS:
            row[k], row[f"{k}_kind"] = parse_amount(r.get(f))
        out.append(row)
    return out


def build(year: int):
    import pandas as pd
    rows, status = [], {}
    for p in sorted((RAW / "fs" / str(year)).glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        status[p.stem] = d.get("status", "")
        if d.get("status") == "000":
            rows += rows_of(p.stem, year, d)
    cols = ["corp_code", "year", "rcept_no", "sj_div", "sj_nm", "account_id", "account_nm", "account_detail", "ord", "currency",
            "cur", "cur_kind", "prev", "prev_kind", "prev2", "prev2_kind"]
    return pd.DataFrame(rows, columns=cols), pd.Series(status, name="status", dtype=str)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    a = ap.parse_args(argv)
    df, st = build(a.year)
    out = PROCESSED / f"fs_staging_{a.year}.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    st.to_csv(PROCESSED / f"fs_status_{a.year}.csv", header=True, encoding="utf-8-sig")
    kinds = {k: df[f"{k}_kind"].value_counts().to_dict() for k, _ in PERIODS}
    print(f"응답 {len(st):,}곳 · 상태 {st.value_counts().to_dict()} · 행 {len(df):,} · 금액 칸 종류 {kinds}")
    print(f"저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
