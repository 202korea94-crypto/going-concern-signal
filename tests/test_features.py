"""B 변수 산식 — 분모 0·빈칸, 부호, yaml 과 이름 일치."""
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.model.features import ACCOUNTS, b_features  # noqa: E402


def _panel(**kw):
    row = {f"{a}_{c}": float("nan") for a in ACCOUNTS for c in ("cur", "prev")}
    row.update({"total_borrowings_cur": float("nan"), "borrow_status": "id"})
    row.update(kw)
    return pd.DataFrame([row])


def test_equity_and_liquidity():
    f = b_features(_panel(issued_capital_cur=100, equity_cur=-20, current_liabilities_cur=50, current_assets_cur=40,
                          cash_cur=10, st_borrowings_cur=20, assets_cur=200)).iloc[0]
    assert f.equity_deficit_ratio == 1.2 and f.full_impairment == 1 and f.net_current_liab == 1
    assert f.cash_cover_st_debt == 0.5                       # 단기금융상품·유동성장기부채 빈칸은 0 으로 더함


def test_equity_decline_uses_prior_assets_not_equity():
    # 전기 자본이 음수여도 부호가 뒤집히지 않게 (2026-12-22 지적)
    f = b_features(_panel(equity_prev=-10, equity_cur=-30, assets_prev=100)).iloc[0]
    assert f.equity_decline == 0.2


def test_icr_and_missing():
    f = b_features(_panel(operating_income_cur=-5)).iloc[0]
    assert f.icr_below_1 == 1                                 # 영업손실은 이자가 없어도 1
    g = b_features(_panel(operating_income_cur=10, interest_paid_cur=-20)).iloc[0]
    assert g.icr_below_1 == 1                                 # |이자의 지급| 20 > 영업이익 10
    h = b_features(_panel()).iloc[0]
    assert math.isnan(h.icr_below_1) and math.isnan(h.cfo_to_current_liab) and math.isnan(h.net_current_liab)
