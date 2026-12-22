"""P2: 패널 + 평가행 → 모델 입력 표 (실험 A · B 의 변수).

    python src/model/features.py --year 2023     # data/processed/features_2023.csv

- A(원계정): 표준계정 34개를 **자산총계로 나눈 값**(회사 크기 효과를 빼려고) + log(자산총계) + 계중불 표시
- B: A + 회계사 설계 변수 (`features.yaml`, B-v1, 2026-12-22 승인)
- A·B 공통: 재무제표 없음 표시 · 계정별 결측 표시 — 자료 상태는 '회계사 판단'이 아니라 B 에만 넣으면 B 가 부풀려짐
- 분모가 0 이거나 빈칸이면 빈 값 (0 으로 채우지 않음). 채우기는 모델 쪽에서 (로지스틱: 중앙값 + 결측 표시, 부스팅: 빈 값 그대로)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED  # noqa: E402

SPEC = yaml.safe_load(Path(__file__).with_name("features.yaml").read_text(encoding="utf-8"))
MAP = pd.read_csv(ROOT / "src" / "panel" / "account_map_v1.csv", dtype=str)
ACCOUNTS = MAP["std"].tolist()


def div(a, b):
    a, b = pd.to_numeric(a, errors="coerce"), pd.to_numeric(b, errors="coerce")
    return (a / b.where(b != 0)).astype(float)


def flag(cond, *need):
    """조건 → 1/0. 계산에 필요한 값이 하나라도 빈칸이면 빈 값."""
    out = cond.astype(float)
    for n in need:
        out = out.where(pd.to_numeric(n, errors="coerce").notna())
    return out


def nz(*cols):
    """여러 항목의 합. 빈칸은 0 (하위 항목이 없는 것 = 그 차입이 없음). 모두 빈칸이면 빈 값."""
    df = pd.concat([pd.to_numeric(c, errors="coerce") for c in cols], axis=1)
    return df.sum(axis=1, min_count=1)


def b_features(p: pd.DataFrame) -> pd.DataFrame:
    c = lambda n: pd.to_numeric(p[f"{n}_cur"], errors="coerce")
    v = lambda n: pd.to_numeric(p[f"{n}_prev"], errors="coerce")
    st_debt = nz(p.st_borrowings_cur, p.current_ltd_cur, p.equity_linked_current_cur)
    f = pd.DataFrame(index=p.index)
    f["equity_deficit_ratio"] = div(c("issued_capital") - c("equity"), c("issued_capital"))
    f["full_impairment"] = flag(c("equity") < 0, c("equity"))
    f["net_current_liab"] = flag(c("current_liabilities") > c("current_assets"), c("current_liabilities"), c("current_assets"))
    f["cash_cover_st_debt"] = div(nz(p.cash_cur, p.st_deposits_cur), st_debt)
    f["cfo_to_current_liab"] = div(c("cfo"), c("current_liabilities"))
    oi, ip = c("operating_income"), c("interest_paid").abs()
    icr = div(oi, ip)
    f["icr_below_1"] = np.where(oi.isna(), np.nan, np.where(oi <= 0, 1.0, np.where(icr.isna(), 0.0, (icr < 1).astype(float))))
    f["debt_to_assets"] = div(pd.to_numeric(p.total_borrowings_cur, errors="coerce"), c("assets"))
    f["borrow_unknown"] = (p.borrow_status == "미확인").astype(float)
    f["equity_linked_to_assets"] = div(nz(p.equity_linked_current_cur, p.equity_linked_noncurrent_cur).fillna(0), c("assets"))
    f["loss_and_cash_out"] = flag((c("operating_income") < 0) & (c("cfo") < 0), c("operating_income"), c("cfo"))
    f["accruals"] = div(c("net_income") - c("cfo"), c("assets"))
    f["receivables_to_sales"] = div(c("receivables"), c("revenue"))
    f["equity_decline"] = div(v("equity") - c("equity"), v("assets"))
    names = [x["name"] for x in SPEC["features"]]
    assert list(f.columns) == names, "features.yaml 과 함수 이름이 다름"
    return f


def a_features(p: pd.DataFrame) -> pd.DataFrame:
    assets = pd.to_numeric(p.assets_cur, errors="coerce")
    f = pd.DataFrame(index=p.index)
    for n in ACCOUNTS:
        if n != "assets":
            f[f"a_{n}"] = div(p[f"{n}_cur"], assets)
    f["a_log_assets"] = np.log(assets.where(assets > 0))
    return f


def build(year: int) -> pd.DataFrame:
    ev = pd.read_csv(PROCESSED / f"eval_rows_{year}.csv", dtype={"corp_code": str, "stock_code": str})
    ev = ev[~ev.excluded.astype(str).eq("True")].copy()
    p = pd.read_csv(PROCESSED / f"panel_{year}.csv", dtype={"corp_code": str})
    a, b = a_features(p), b_features(p)
    feat = pd.concat([p[["corp_code"]], a, b], axis=1)
    df = ev[["corp_code", "corp_name", "gc", "y_confirmed", "y_any"]].merge(feat, on="corp_code", how="left")
    df["fs_missing"] = df.a_log_assets.isna().astype(float)
    df["gc_flag"] = (df.gc == "예").astype(float)
    return df


def columns(df: pd.DataFrame) -> dict[str, list[str]]:
    """실험별 입력 열."""
    a = ["gc_flag", "fs_missing"] + [c for c in df.columns if c.startswith("a_")]
    b = a + [x["name"] for x in SPEC["features"]]
    return {"M0": ["gc_flag"], "A": a, "B": b}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    a = ap.parse_args(argv)
    df = build(a.year)
    out = PROCESSED / f"features_{a.year}.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"{a.year}: {len(df):,}행 · 재무제표 없음 {int(df.fs_missing.sum())} · 변수 {SPEC['version']}")
    print("B 변수 값 있는 비율:")
    for x in SPEC["features"]:
        print(f"  {df[x['name']].notna().mean():6.1%}  {x['name']}")
    print(f"저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
