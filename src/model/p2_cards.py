"""P2: 회사별 위험 카드 시험판 — 미기재 회사 중 위험 상위 10곳의 요인 조합을 회계사가 읽도록.

    python src/model/p2_cards.py --year 2023      # reports/p2_cards_<연도>.md (익명) + data/private/p2_cards_<연도>_실명.md

공개본은 회사 이름 대신 A사·B사 … 로 쓴다. 왜: 저장소가 공개라, 영업 중인 상장사를 '위험'으로 적은 판단이 실명으로 올라가면 안 됨.
- 이름 ↔ 기호 대응표: data/private/card_labels_<연도>.csv (git 이 무시하는 폴더). 이미 있는 기호는 유지, 새 회사는 다음 글자
- 회계사 판단이 채워진 공개본은 덮어쓰지 않는다 (손으로 쓴 검토 의견 보호)

왜: 변수별 SHAP 방향(p2_shap_review)은 조합을 평균 낸 것이라 '매입채무가 많으면 안전' 같은 해석이 나온다.
    회계사는 한 회사의 숫자를 같이 놓고 판단하므로, 회사 단위로 위험을 올린·내린 요인을 실제 값과 보여 준다 (로드맵 P5 위험 카드의 시험판).
- 순위: p2_experiment 의 out-of-fold 점수(부스팅 B, +폐지 사유 발생) — 그 회사를 학습에 안 쓴 모델의 점수
- 요인: 시드 0 의 5겹 중 그 회사가 검증 쪽이던 모델의 SHAP (같은 이유로 학습에 안 쓴 모델)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedKFold

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED  # noqa: E402
from src.model.features import build, columns  # noqa: E402
from src.model.p2_experiment import models  # noqa: E402

TARGET = "y_any"
TOP = 10
LABEL = {
    "cash": "현금", "st_deposits": "단기금융상품", "receivables": "매출채권", "inventories": "재고자산", "current_assets": "유동자산",
    "ppe": "유형자산", "intangibles": "무형자산", "noncurrent_assets": "비유동자산", "payables": "매입채무", "st_borrowings": "단기차입금",
    "current_ltd": "유동성장기부채", "lt_borrowings": "장기차입금", "bonds": "사채", "lease_liabilities": "리스부채",
    "current_liabilities": "유동부채", "noncurrent_liabilities": "비유동부채", "liabilities": "부채총계", "issued_capital": "자본금",
    "retained_earnings": "이익잉여금(결손금)", "equity": "자본총계", "equity_linked_current": "유동 주식연계사채",
    "equity_linked_noncurrent": "비유동 주식연계사채", "revenue": "매출액", "cost_of_sales": "매출원가", "sga": "판관비",
    "operating_income": "영업이익", "finance_costs": "금융원가", "pretax_income": "법인세차감전이익", "net_income": "당기순이익",
    "cfo": "영업활동 현금흐름", "cfi": "투자활동 현금흐름", "cff": "재무활동 현금흐름", "interest_paid": "이자의 지급",
}
B_LABEL = {
    "equity_deficit_ratio": "자본잠식률", "full_impairment": "완전자본잠식", "net_current_liab": "순유동부채",
    "cash_cover_st_debt": "현금 ÷ 단기 상환할 차입", "cfo_to_current_liab": "영업현금흐름 ÷ 유동부채", "icr_below_1": "이자보상배율 1 미만",
    "debt_to_assets": "총차입금 ÷ 자산", "borrow_unknown": "차입 미확인", "equity_linked_to_assets": "주식연계사채 ÷ 자산",
    "loss_and_cash_out": "영업적자 + 영업현금 유출", "accruals": "발생액 ÷ 자산", "receivables_to_sales": "매출채권 ÷ 매출",
    "equity_decline": "자본 감소 ÷ 전기 자산", "gc_flag": "계중불 표시", "fs_missing": "재무제표 없음", "a_log_assets": "회사 규모(log 자산)",
}
FLAGS = {"full_impairment", "net_current_liab", "borrow_unknown", "icr_below_1", "loss_and_cash_out", "gc_flag", "fs_missing"}


def label(c: str) -> str:
    if c in B_LABEL:
        return B_LABEL[c]
    return f"{LABEL.get(c[2:], c[2:])} ÷ 자산" if c.startswith("a_") else c


def show(c: str, v: float) -> str:
    if pd.isna(v):
        return "빈 값"
    if c in FLAGS:
        return "예" if v == 1 else "아니오"
    if c == "a_log_assets":
        return f"자산 {np.exp(v) / 1e8:,.0f}억"
    return f"{v:.1%}" if abs(v) < 100 else f"{v:,.1f}"


def fold_shap(d: pd.DataFrame, cols: list[str], y: np.ndarray) -> np.ndarray:
    import shap
    sv = np.zeros((len(d), len(cols)))
    for tr, te in StratifiedKFold(5, shuffle=True, random_state=0).split(d[cols], y):
        m = models()["부스팅"](0).fit(d[cols].iloc[tr], y[tr])
        sv[te] = shap.TreeExplainer(m).shap_values(d[cols].iloc[te])
    return sv


def outcome(r) -> str:
    parts = []
    if r.y_opinion == 1:
        parts.append(f"이듬해 감사의견 {r.op_next}")
    if r.y_delist_confirmed == 1:
        parts.append(f"상장폐지({r.delist_why})")
    if r.y_delist_event == 1:
        parts.append("폐지 사유 발생")
    return "**사건 있음** — " + " · ".join(parts) if parts else "사건 없음"


PRIVATE = ROOT / "data" / "private"


def card_labels(year: int, codes: list[str]) -> dict[str, str]:
    """corp_code → 'A사' 같은 기호. 대응표가 있으면 그대로 쓰고, 없는 회사만 다음 글자를 붙여 표에 더한다."""
    path = PRIVATE / f"card_labels_{year}.csv"
    t = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame(columns=["corp_code", "corp_name", "label"])
    lab = dict(zip(t.corp_code, t.label))
    used = set(lab.values())
    letters = (f"{chr(65 + k % 26)}{'' if k < 26 else k // 26}사" for k in range(26 * 10))
    for c in codes:
        if c not in lab:
            lab[c] = next(x for x in letters if x not in used)
            used.add(lab[c])
    return lab


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2023)
    a = ap.parse_args(argv)
    if a.year == 2024:
        print("2024 평가행은 봉인")
        return 1
    df = build(a.year)
    sc = pd.read_csv(PROCESSED / f"p2_scores_{a.year}.csv", dtype={"corp_code": str})[["corp_code", f"score_B_boost_{TARGET}"]]
    ev = pd.read_csv(PROCESSED / f"eval_rows_{a.year}.csv", dtype={"corp_code": str})
    p = pd.read_csv(PROCESSED / f"panel_{a.year}.csv", dtype={"corp_code": str})
    cols = columns(df)["B"]
    d = df[df[TARGET].notna()].reset_index(drop=True)
    y = d[TARGET].astype(int).to_numpy()
    sv = fold_shap(d, cols, y)
    d = d.merge(sc, on="corp_code", how="left").merge(
        ev[["corp_code", "op_next", "delist_why", "y_opinion", "y_delist_confirmed", "y_delist_event"]], on="corp_code", how="left")
    d["rank_all"] = d[f"score_B_boost_{TARGET}"].rank(ascending=False, method="first")
    nogc = d[d.gc != "예"].sort_values(f"score_B_boost_{TARGET}", ascending=False)
    nogc["rank"] = range(1, len(nogc) + 1)
    pidx = p.set_index("corp_code")
    hit = int(nogc.head(TOP)[TARGET].sum())
    top = nogc.head(TOP)
    lab = card_labels(a.year, list(top.corp_code))
    out = [f"# 위험 카드 시험판 — {a.year} 미기재 회사 위험 상위 {TOP}곳 (부스팅 B, +폐지 사유 발생)", "",
           f"- 미기재 {len(nogc):,}곳 중 사건 {int(nogc[TARGET].sum())}곳. 상위 {TOP}곳 중 사건 {hit}곳",
           "- 점수·요인 모두 그 회사를 학습에 안 쓴 모델에서 나옴. 요인 = SHAP (+ 위험을 올림 / - 내림)",
           "- 금액은 별도 재무제표 당기, 억 원. **판단할 것: 이 조합이면 위험하다고 볼 만한가 / 놓친 맥락은 없는가**", ""]
    names = {}
    for _, r in top.iterrows():
        i = d.index[d.corp_code == r.corp_code][0]
        s = pd.Series(sv[i], index=cols)
        up, down = s.sort_values(ascending=False).head(3), s.sort_values().head(2)
        money = ""
        if r.corp_code in pidx.index:
            q = pidx.loc[r.corp_code]
            g = lambda n: q.get(f"{n}_cur")
            fm = lambda v: "빈 값" if pd.isna(v) else f"{v / 1e8:,.0f}"
            money = (f"매출 {fm(g('revenue'))} · 영업이익 {fm(g('operating_income'))} · 당기순이익 {fm(g('net_income'))} · "
                     f"영업현금흐름 {fm(g('cfo'))} · 현금 {fm(g('cash'))} · 자본총계 {fm(g('equity'))} · 자본금 {fm(g('issued_capital'))}")
        names[lab[r.corp_code]] = r.corp_name
        out += [f"## {int(r['rank'])}. {lab[r.corp_code]} — {outcome(r)}", "",
                f"- 핵심 숫자(억): {money or '재무제표 없음'}",
                "- 위험을 올린 요인: " + " / ".join(f"{label(c)} {show(c, d.at[i, c])} ({v:+.2f})" for c, v in up.items()),
                "- 위험을 내린 요인: " + " / ".join(f"{label(c)} {show(c, d.at[i, c])} ({v:+.2f})" for c, v in down.items()),
                "- 회계사 판단: ", ""]
    text = "\n".join(out) + "\n"
    PRIVATE.mkdir(parents=True, exist_ok=True)
    # 이번 상위 10곳에 없는 회사도 예전 이름을 지우지 않는다 (2026-12-27: 재실행에서 빠진 F사·I사 이름이 빈칸이 됨)
    old = PRIVATE / f"card_labels_{a.year}.csv"
    known = dict(zip(*pd.read_csv(old, dtype=str).fillna("")[["label", "corp_name"]].T.values)) if old.exists() else {}
    pd.DataFrame([{"corp_code": c, "corp_name": names.get(l) or known.get(l, ""), "label": l} for c, l in lab.items()]) \
        .to_csv(PRIVATE / f"card_labels_{a.year}.csv", index=False, encoding="utf-8-sig")
    real = text
    for l, n in names.items():
        real = real.replace(f". {l} — ", f". {n} ({l}) — ")
    (PRIVATE / f"p2_cards_{a.year}_실명.md").write_text(real, encoding="utf-8")
    path = ROOT / "reports" / f"p2_cards_{a.year}.md"
    if path.exists() and any(l.startswith("- 회계사 판단: ") and l.strip() != "- 회계사 판단:"
                             for l in path.read_text(encoding="utf-8").splitlines()):
        print(f"공개본에 회계사 판단이 있어 덮어쓰지 않음: {path} (새 카드는 {PRIVATE} 실명본 참고)")
    else:
        path.write_text(text, encoding="utf-8")
        print(f"저장: {path}")
    print(text)
    print(f"실명본: {PRIVATE / f'p2_cards_{a.year}_실명.md'} (올리지 않음)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
