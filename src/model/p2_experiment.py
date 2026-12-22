"""P2 예비 실험: 2023 평가행 안에서 회사 단위 교차검증 — M0 대 A 대 B (2024 는 봉인, 2026-12-22 원택 님 결정).

    python src/model/p2_experiment.py --year 2023          # reports/p2_<연도>_cv.md

설계 (결과를 보기 전에 고정)
- 학습: 전체 표본(계중불 기재 회사 포함), 관찰 중(Y 빈 값) 행은 뺌. 회사당 한 행이라 행 분할 = 회사 분할
- 5겹 층화 교차검증 × 5번 반복(시드 0~4) → 회사마다 '학습에 안 쓴 모델의 점수' 평균 (out-of-fold)
- 알고리즘 2개, 설정 고정(튜닝 안 함): 로지스틱(중앙값 채움 + 결측 표시 + 표준화, class_weight=balanced, C=1)
  · 그래디언트 부스팅(sklearn HistGradientBoosting, 학습률 0.05, 200회, 잎 최소 20)
- **주 지표: 미기재 집단 안 Recall@100** (로드맵 v2). 보조: Precision@100, PR-AUC, 무작위 기대 적중
- B 대 A 짝지은 비교: 같은 미기재 회사에서 상위 100 안에 든 양성 — McNemar(정확 검정) + 회사 단위 부트스트랩 1,000번 신뢰구간
- 판정은 '좋아짐 / 판단 보류' 둘 중 하나. 양성이 적으면(미기재 확정 사건 ≈ 16) 거의 보류일 것 — 그렇다고 그대로 쓴다
"""

from __future__ import annotations

import argparse
import sys
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED  # noqa: E402
from src.model.features import MAP as ACC, SPEC, build, columns  # noqa: E402

FEAT_GROUP = {x["name"]: x["group"] for x in SPEC["features"]}

K = 100
SEEDS = range(5)
TARGETS = {"y_confirmed": "확정만 (비적정 · 부실 폐지)", "y_any": "+ 폐지 사유 발생"}


def models() -> dict:
    return {
        "로지스틱": lambda: make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                                       LogisticRegression(C=1.0, class_weight="balanced", max_iter=2000)),
        "부스팅": lambda s: HistGradientBoostingClassifier(learning_rate=0.05, max_iter=200, min_samples_leaf=20, random_state=s),
    }


def oof(X: pd.DataFrame, y: np.ndarray, make, seeded: bool) -> np.ndarray:
    """5겹 × 5번 반복의 out-of-fold 점수 평균."""
    out = np.zeros(len(y))
    for s in SEEDS:
        for tr, te in StratifiedKFold(5, shuffle=True, random_state=s).split(X, y):
            m = make(s) if seeded else make()
            if X.shape[1] == 1:                     # M0: 계중불 표시 하나 → 점수 = 그 값 (같은 값끼리는 무작위 순서)
                out[te] += X.iloc[te, 0].fillna(0).to_numpy()
                continue
            m.fit(X.iloc[tr], y[tr])
            out[te] += m.predict_proba(X.iloc[te])[:, 1]
    return out / len(SEEDS)


def top_k_hits(score: np.ndarray, y: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    """상위 k 안에 든 행 표시. 같은 점수는 무작위로 순서를 정한다 (M0 처럼 점수가 같을 때 유리하게 세지 않으려고)."""
    order = np.lexsort((rng.random(len(score)), -score))
    hit = np.zeros(len(score), bool)
    hit[order[:k]] = True
    return hit


def metrics(score, y, rng) -> dict:
    hit = top_k_hits(score, y, K, rng)
    pos = y.sum()
    return {"양성": int(pos), "회사": len(y), "Recall@100": hit[y == 1].mean() if pos else np.nan,
            "Precision@100": y[hit].mean(), "PR-AUC": average_precision_score(y, score) if pos else np.nan,
            "무작위 기대 적중": pos * K / len(y), "적중": int(hit[y == 1].sum())}


def mcnemar_exact(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def compare(sa, sb, y, rng, n_boot=1000) -> dict:
    """B 대 A: 미기재 양성 중 상위 100 적중 — McNemar + 회사 단위 부트스트랩 (Recall 차이)."""
    ha, hb = top_k_hits(sa, y, K, rng)[y == 1], top_k_hits(sb, y, K, rng)[y == 1]
    only_b, only_a = int((hb & ~ha).sum()), int((ha & ~hb).sum())
    diffs = []
    n = len(y)
    for _ in range(n_boot):
        i = rng.integers(0, n, n)
        yy = y[i]
        if yy.sum() == 0:
            continue
        a_ = top_k_hits(sa[i], yy, K, rng)[yy == 1].mean()
        b_ = top_k_hits(sb[i], yy, K, rng)[yy == 1].mean()
        diffs.append(b_ - a_)
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    p = mcnemar_exact(only_b, only_a)
    verdict = "좋아짐" if lo > 0 and p < 0.05 else "판단 보류"
    return {"B만 적중": only_b, "A만 적중": only_a, "McNemar p": p, "Recall 차이 95% 구간": (lo, hi), "판정": verdict}


def group_of(col: str) -> str:
    """SHAP 을 묶음 단위로 (로드맵 v2: 양성이 적어 변수별 값은 흔들림)."""
    if col in ("fs_missing",) or col.startswith("missingindicator"):
        return "자료 상태"
    if col == "gc_flag":
        return "계중불 표시"
    if col.startswith("a_"):
        std = col[2:]
        g = dict(zip(ACC["std"], ACC["group"])).get(std, "규모" if std == "log_assets" else "기타")
        return f"원계정·{g}"
    return f"회계사·{FEAT_GROUP.get(col, '기타')}"


def shap_groups(d: pd.DataFrame, cols: list[str], y: np.ndarray) -> pd.Series:
    """부스팅 B 를 전체로 한 번 학습 → |SHAP| 평균을 묶음별로 더함 (설명용, 성능 숫자 아님)."""
    import shap
    m = models()["부스팅"](0).fit(d[cols], y)
    sv = shap.TreeExplainer(m).shap_values(d[cols])
    imp = pd.Series(np.abs(sv).mean(axis=0), index=cols)
    return imp.groupby(imp.index.map(group_of)).sum().sort_values(ascending=False)


def run(year: int) -> str:
    df = build(year)
    cols = columns(df)
    lines = [f"# P2 예비 실험 — {year} 평가행, 회사 단위 5겹 × 5번 교차검증 (변수 {SPEC['version']})", "",
             f"- 표본 {len(df):,}곳 (재무제표 없음 {int(df.fs_missing.sum())}). 2024 평가행은 봉인 — 이 실험에 쓰지 않음",
             f"- 주 지표: 미기재 집단 안 Recall@{K}. 같은 점수는 무작위 순서 — 미기재 집단에서 M0 는 모두 같은 점수라 무작위와 같다", ""]
    for tname, tlabel in TARGETS.items():
        d = df[df[tname].notna()].reset_index(drop=True)
        y = d[tname].astype(int).to_numpy()
        nogc = (d.gc != "예").to_numpy()
        lines += [f"## {tlabel} (`{tname}`) — 학습 {len(d):,}곳 · 양성 {y.sum()} · 미기재 {nogc.sum():,}곳 중 양성 {y[nogc].sum()}", "",
                  "| 실험 | 알고리즘 | Recall@100 | 적중 / 양성 | Precision@100 | PR-AUC | 무작위 기대 적중 |", "|---|---|---|---|---|---|---|"]
        scores = {}
        for mname, make in models().items():
            for ename in ("M0", "A", "B"):
                if ename == "M0" and mname == "부스팅":
                    continue
                s = oof(d[cols[ename]], y, make, seeded=(mname == "부스팅"))
                scores[(ename, mname)] = s
                m = metrics(s[nogc], y[nogc], np.random.default_rng(0))
                lines.append(f"| {ename} | {'—' if ename == 'M0' else mname} | {m['Recall@100']:.1%} | {m['적중']} / {m['양성']} | "
                             f"{m['Precision@100']:.1%} | {m['PR-AUC']:.3f} | {m['무작위 기대 적중']:.1f} |")
        lines += ["", "**B 대 A (미기재 집단, 상위 100)**", "", "| 알고리즘 | B만 적중 | A만 적중 | McNemar p | Recall 차이 95% 구간 | 판정 |", "|---|---|---|---|---|---|"]
        for mname in models():
            c = compare(scores[("A", mname)][nogc], scores[("B", mname)][nogc], y[nogc], np.random.default_rng(1))
            lo, hi = c["Recall 차이 95% 구간"]
            lines.append(f"| {mname} | {c['B만 적중']} | {c['A만 적중']} | {c['McNemar p']:.3f} | {lo:+.1%} ~ {hi:+.1%} | {c['판정']} |")
        g = shap_groups(d, cols["B"], y)
        lines += ["", "**SHAP 묶음별 기여 (부스팅 B, 전체 학습 1회 — 설명용)**", "", "| 묶음 | 평균 |SHAP| 합 | 비중 |", "|---|---|---|"]
        lines += [f"| {k} | {v:.3f} | {v / g.sum():.0%} |" for k, v in g.items()]
        lines.append("")
        df.loc[df[tname].notna(), f"score_B_boost_{tname}"] = scores[("B", "부스팅")]
    df.to_csv(PROCESSED / f"p2_scores_{year}.csv", index=False, encoding="utf-8-sig")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2023)
    a = ap.parse_args(argv)
    if a.year == 2024:
        print("2024 평가행은 최종 평가용으로 봉인 (2026-12-22 결정). P4 에서 한 번만")
        return 1
    text = run(a.year)
    out = ROOT / "reports" / f"p2_{a.year}_cv.md"
    out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
