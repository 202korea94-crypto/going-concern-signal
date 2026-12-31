"""P3 시간 순 비교: 과거 연도로 학습해 다음 해를 맞힌다 — M0 대 A 대 B (설계: ROADMAP §6 'P3 시간 순 비교 설계', 2026-12-31 고정).

    python src/model/p3_rolling.py          # reports/p3_rolling.md

- 평가 2021 ← 학습 2019·2020 / 평가 2022 ← 2019~2021 / 평가 2023 ← 2019~2022. 2024 평가행은 읽지 않는다 (봉인)
- 모델·변수·설정은 P2 와 같음 (p2_experiment 의 models · top_k_hits · mcnemar_exact 재사용). 튜닝 없음
- 주 Y = 확정만, 주 지표 = 세 해 합친 미기재 집단 Recall@100. B 대 A = 세 해 미기재 양성 짝지은 McNemar
  + 연도 안 회사 재추출 부트스트랩. 두 알고리즘 모두 '좋아짐'일 때만 효과가 있다고 쓴다
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.model.features import SPEC, build, columns  # noqa: E402
from src.model.p2_experiment import K, SEEDS, TARGETS, mcnemar_exact, models, top_k_hits  # noqa: E402

TEST_YEARS = [2021, 2022, 2023]
FIRST_YEAR = 2019
MAIN = "y_confirmed"


def load() -> pd.DataFrame:
    frames = []
    for y in range(FIRST_YEAR, max(TEST_YEARS) + 1):      # 2024 는 범위 밖 — 봉인
        d = build(y)
        d["year"] = y
        frames.append(d)
    return pd.concat(frames, ignore_index=True)


def fit_score(train: pd.DataFrame, test: pd.DataFrame, cols: list[str], target: str, mname: str) -> np.ndarray:
    """학습 연도 전체로 학습 → 평가 연도 점수. 부스팅은 시드 0~4 평균, M0 는 계중불 표시 그대로."""
    if cols == ["gc_flag"]:
        return test.gc_flag.fillna(0).to_numpy()
    y = train[target].astype(int).to_numpy()
    make = models()[mname]
    if mname == "부스팅":
        return np.mean([make(s).fit(train[cols], y).predict_proba(test[cols])[:, 1] for s in SEEDS], axis=0)
    return make().fit(train[cols], y).predict_proba(test[cols])[:, 1]


def boot_diff(parts: list[tuple[np.ndarray, np.ndarray, np.ndarray]], rng, n_boot=1000) -> tuple[float, float]:
    """연도마다 미기재 회사를 다시 뽑아 상위 100 을 다시 계산 → 세 해 합친 Recall 차이(B - A)의 95% 구간."""
    diffs = []
    for _ in range(n_boot):
        ha = hb = pos = 0
        for sa, sb, y in parts:
            i = rng.integers(0, len(y), len(y))
            yy = y[i]
            ha += top_k_hits(sa[i], yy, K, rng)[yy == 1].sum()
            hb += top_k_hits(sb[i], yy, K, rng)[yy == 1].sum()
            pos += yy.sum()
        if pos:
            diffs.append((hb - ha) / pos)
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return float(lo), float(hi)


def run() -> str:
    df = load()
    cols = columns(df)
    lines = [f"# P3 시간 순 비교 — 과거로 학습해 다음 해 평가 (변수 {SPEC['version']})", "",
             "- 설계: ROADMAP §6 'P3 시간 순 비교 설계' (2026-12-31, 결과 보기 전 고정). 2024 평가행은 봉인 — 쓰지 않음",
             "- 연도별 표본: " + " · ".join(f"{y} {int((df.year == y).sum()):,}곳" for y in range(FIRST_YEAR, max(TEST_YEARS) + 1)),
             f"- 주 Y = 확정만, 주 지표 = 미기재 집단 Recall@{K} (세 해 합침). 같은 점수는 무작위 순서", ""]
    for tname, tlabel in TARGETS.items():
        d = df[df[tname].notna()].reset_index(drop=True)
        lines += [f"## {tlabel} (`{tname}`){' — 주 Y' if tname == MAIN else ' — 보조'}", ""]
        scores: dict = {}
        info = []
        for ty in TEST_YEARS:
            tr, te = d[d.year < ty], d[d.year == ty].reset_index(drop=True)
            nogc = (te.gc != "예").to_numpy()
            y = te[tname].astype(int).to_numpy()
            info.append((ty, len(tr), int(tr[tname].sum()), int(nogc.sum()), int(y[nogc].sum())))
            for mname in models():
                for ename in ("M0", "A", "B"):
                    if ename == "M0" and mname == "부스팅":
                        continue
                    scores[(ty, ename, mname)] = (fit_score(tr, te, cols[ename], tname, mname)[nogc], y[nogc])
        lines += ["| 평가 연도 | 학습 행 | 학습 양성 | 평가 미기재 | 평가 미기재 양성 |", "|---|---|---|---|---|"]
        lines += [f"| {a} | {b:,} | {c} | {e:,} | {f} |" for a, b, c, e, f in info]
        lines += ["", "| 실험 | 알고리즘 | " + " | ".join(f"{t} 적중" for t in TEST_YEARS) + " | 합친 Recall@100 | 합친 Precision@100 | PR-AUC(연도 평균) | 무작위 기대 적중(합) |",
                  "|---|---|" + "---|" * (len(TEST_YEARS) + 4)]
        for mname in models():
            for ename in ("M0", "A", "B"):
                if ename == "M0" and mname == "부스팅":
                    continue
                hits, pos, top, aps, rnd = [], 0, 0, [], 0.0
                for ty in TEST_YEARS:
                    s, y = scores[(ty, ename, mname)]
                    h = top_k_hits(s, y, K, np.random.default_rng(0))
                    hits.append(int(h[y == 1].sum())); pos += int(y.sum()); top += int(h.sum())
                    aps.append(average_precision_score(y, s) if y.sum() else np.nan)
                    rnd += y.sum() * K / len(y)
                lines.append(f"| {ename} | {'—' if ename == 'M0' else mname} | " + " | ".join(f"{h} / {int(scores[(t, ename, mname)][1].sum())}" for h, t in zip(hits, TEST_YEARS))
                             + f" | {sum(hits) / pos:.1%} ({sum(hits)} / {pos}) | {sum(hits) / top:.1%} | {np.nanmean(aps):.3f} | {rnd:.1f} |")
        lines += ["", "**B 대 A (세 해 미기재 양성, 상위 100)**", "",
                  "| 알고리즘 | B만 적중 | A만 적중 | McNemar p | 합친 Recall 차이 95% 구간 | 판정 |", "|---|---|---|---|---|---|"]
        verdicts = []
        for mname in models():
            only_b = only_a = 0
            parts = []
            for ty in TEST_YEARS:
                sa, y = scores[(ty, "A", mname)]
                sb, _ = scores[(ty, "B", mname)]
                rng = np.random.default_rng(1)
                ha, hb = top_k_hits(sa, y, K, rng)[y == 1], top_k_hits(sb, y, K, rng)[y == 1]
                only_b += int((hb & ~ha).sum()); only_a += int((ha & ~hb).sum())
                parts.append((sa, sb, y))
            p = mcnemar_exact(only_b, only_a)
            lo, hi = boot_diff(parts, np.random.default_rng(2))
            v = "좋아짐" if lo > 0 and p < 0.05 else "판단 보류"
            verdicts.append(v)
            lines.append(f"| {mname} | {only_b} | {only_a} | {p:.3f} | {lo:+.1%} ~ {hi:+.1%} | {v} |")
        lines += ["", f"**결론 ({tlabel}):** " + ("두 알고리즘 모두 좋아짐 → 회계사 변수가 도움이 됐다고 쓸 수 있음"
                                                if all(v == "좋아짐" for v in verdicts) else "판단 보류 — 회계사 변수의 효과는 확인되지 않음"), ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    text = run()
    out = ROOT / "reports" / "p3_rolling.md"
    out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
