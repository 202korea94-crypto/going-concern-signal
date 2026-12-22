"""P2: SHAP 회계적 타당성 검토표 초안 — 모델이 본 방향 대 회계적으로 예상한 방향.

    python src/model/p2_shap_review.py --year 2023     # reports/p2_shap_review_<연도>.md

- 부스팅 B 를 전체로 한 번 학습(설명용, 성능 숫자 아님) → 변수별 평균 |SHAP| 상위 15개
- 모델 방향 = 변수 값과 SHAP 값의 상관 (+ : 값이 클수록 위험 쪽, - : 클수록 안전 쪽). |상관| < 0.2 는 '뚜렷하지 않음'
- 예상 방향은 결과를 보기 전에 적어 둔 것(EXPECT). 어긋난 변수는 검토 대상 — 고치는 건 학습·검증 데이터에서만 (로드맵 v2 3절)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.model.features import build, columns  # noqa: E402
from src.model.p2_experiment import TARGETS, group_of, models  # noqa: E402

TOP = 15
# 값이 클수록 위험이 커질 것으로 예상하면 +, 작아질 것으로 예상하면 -, 판단 어려우면 ?
# (현금흐름표의 유출은 음수로 공시 → '이자의 지급'은 유출이 클수록 값이 작아짐)
EXPECT = {
    "a_net_income": "-", "a_pretax_income": "-", "a_operating_income": "-", "a_retained_earnings": "-", "a_equity": "-",
    "a_cash": "-", "a_cfo": "-", "a_revenue": "-", "a_current_assets": "-",
    "a_finance_costs": "+", "a_current_liabilities": "+", "a_liabilities": "+", "a_cff": "+", "a_st_borrowings": "+",
    "a_issued_capital": "+", "a_interest_paid": "-", "a_receivables": "+", "a_intangibles": "+",
    "a_payables": "?", "a_cfi": "?", "a_lease_liabilities": "?", "a_noncurrent_liabilities": "?", "a_inventories": "?",
    "a_log_assets": "-", "gc_flag": "+", "fs_missing": "+",
    "equity_deficit_ratio": "+", "full_impairment": "+", "net_current_liab": "+", "cash_cover_st_debt": "-",
    "cfo_to_current_liab": "-", "icr_below_1": "+", "debt_to_assets": "+", "borrow_unknown": "?",
    "equity_linked_to_assets": "+", "loss_and_cash_out": "+", "accruals": "?", "receivables_to_sales": "+", "equity_decline": "+",
}


def review(d: pd.DataFrame, cols: list[str], y: np.ndarray) -> pd.DataFrame:
    import shap
    m = models()["부스팅"](0).fit(d[cols], y)
    sv = shap.TreeExplainer(m).shap_values(d[cols])
    imp = pd.Series(np.abs(sv).mean(axis=0), index=cols).sort_values(ascending=False)
    rows = []
    for rank, c in enumerate(imp.index[:TOP], 1):
        x = d[c].to_numpy(float)
        ok = ~np.isnan(x)
        r = np.corrcoef(x[ok], sv[ok, cols.index(c)])[0, 1] if ok.sum() > 2 and np.std(x[ok]) > 0 else np.nan
        got = "뚜렷하지 않음" if np.isnan(r) or abs(r) < 0.2 else ("+" if r > 0 else "-")
        exp = EXPECT.get(c, "?")
        match = "—" if exp == "?" or got == "뚜렷하지 않음" else ("일치" if exp == got else "**어긋남**")
        rows.append({"순위": rank, "변수": c, "묶음": group_of(c), "평균 |SHAP|": round(imp[c], 3),
                     "모델 방향": f"{got} ({r:+.2f})" if not np.isnan(r) else got, "회계 예상": exp, "일치": match, "검토 의견": ""})
    return pd.DataFrame(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2023)
    a = ap.parse_args(argv)
    if a.year == 2024:
        print("2024 평가행은 봉인")
        return 1
    df = build(a.year)
    cols = columns(df)["B"]
    text = [f"# SHAP 회계적 타당성 검토표 — {a.year} (부스팅 B, 설명용)", "",
            "모델 방향: + 값이 클수록 위험 쪽 / - 클수록 안전 쪽 (값과 SHAP 의 상관). 회계 예상은 결과 전에 적은 것", ""]
    for t, label in TARGETS.items():
        d = df[df[t].notna()].reset_index(drop=True)
        y = d[t].astype(int).to_numpy()
        fs = d.fs_missing.to_numpy() == 1
        text += [f"## {label} — 양성 {y.sum()}", "",
                 f"- 선택적 누락: 재무제표 없음 비율 양성 {fs[y == 1].sum()}/{y.sum()} ({fs[y == 1].mean():.1%}) · "
                 f"음성 {fs[y == 0].sum()}/{(y == 0).sum()} ({fs[y == 0].mean():.1%})", "",
                 review(d, cols, y).to_markdown(index=False), ""]
    out = ROOT / "reports" / f"p2_shap_review_{a.year}.md"
    out.write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
