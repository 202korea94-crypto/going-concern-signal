"""2-3: 계중불 판별 근거 세 가지를 맞대어 본다 — 어디서 서로 어긋나나.

    python src/model/compare_sources.py      # 표 출력 + data/processed/gc_sources_2024.csv

근거
  ① API 강조사항에 '계속기업'
  ② 회사가 사업보고서 표에 적은 '계속기업 관련 중요한 불확실성' 칸 (gc_flag + 사람 확인 reports/gc_review_2024.csv)
  ③ 감사인이 쓴 감사보고서(첨부) 별도 보고서의 단정형 계중불 문장
대상: 2024 별도 적정 (milestone1 과 같은 모집단)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED  # noqa: E402
from src.extract.gc_table import is_gc_sentence  # noqa: E402
from src.model.milestone1 import build  # noqa: E402


def _sentence_at(snippet: str) -> str:
    """v2 저장본(맞은 곳 앞 250자 + 뒤 30자)에서 맞은 문장만 잘라 낸다."""
    import re
    m = re.search(r"불확실성이\s*존재함을\s*(나타|의미)", snippet)
    if not m:
        return ""
    start = snippet.rfind("다.", 0, m.start())
    return snippet[start + 2 if start >= 0 else 0: m.end()]


def audit_source(year: int) -> pd.DataFrame:
    rows = []
    # v3 가 v2 만큼 다 받아졌을 때만 v3 (시험으로 몇 곳만 받은 v3 를 쓰지 않게)
    v2, v3 = (PROCESSED / f"gc_table_{year}_{v}.jsonl" for v in ("v2", "v3"))
    count = lambda q: sum(1 for l in q.read_text(encoding="utf-8").splitlines() if l.strip()) if q.exists() else 0
    p = v3 if count(v3) >= count(v2) else v2
    for l in p.read_text(encoding="utf-8").splitlines():
        if not l.strip():
            continue
        d = json.loads(l)
        for x in d.get("audits", []):          # 저장된 문장으로 다시 판정 (v2 는 snippet 하나뿐이라 그 문장만)
            sents = x.get("sentences") or ([_sentence_at(x["snippet"])] if x.get("snippet") else [])
            x["gc"] = any(is_gc_sentence(s) for s in sents)
        sep = [x for x in d.get("audits", []) if x["kind"] == "별도"]
        con = [x for x in d.get("audits", []) if x["kind"] == "연결"]
        rows.append({"corp_code": d["corp_code"],
                     "audit_sep": "첨부 없음" if not sep else ("예" if any(x["gc"] for x in sep) else "아니오"),
                     "audit_con": "없음" if not con else ("예" if any(x["gc"] for x in con) else "아니오"),
                     "audit_snip": next((x["snippet"] for x in sep if x["gc"]), "")})
    return pd.DataFrame(rows).drop_duplicates("corp_code").set_index("corp_code")


def main() -> int:
    a = build()
    au = audit_source(2024)
    a["audit_sep"] = a.corp_code.map(au.audit_sep).fillna("미수집")
    a["audit_con"] = a.corp_code.map(au.audit_con).fillna("미수집")
    a["src1"] = a.gc_api.map({True: "예", False: "아니오"})
    a["src2"] = a.gc_table.replace({"예(확인)": "예"})
    print(f"대상: 2024 별도 적정 {len(a):,}곳 (스팩·리츠 포함)\n")
    print("③ 감사보고서(별도) :", a.audit_sep.value_counts().to_dict())
    print("\n② 회사 칸 × ③ 감사보고서")
    print(pd.crosstab(a.src2, a.audit_sep, margins=True).to_string())
    print("\n① API × ③ 감사보고서")
    print(pd.crosstab(a.src1, a.audit_sep, margins=True).to_string())
    has3 = a.audit_sep.isin(["예", "아니오"])
    y3 = a.audit_sep.eq("예")
    any12 = a.gc_api | a.src2.eq("예")
    print(f"\n③ 이 있는 {has3.sum():,}곳 기준: ③ 예 {int(y3.sum())}곳 · (①또는②) 예 {int((any12 & has3).sum())}곳 · 둘 다 예 {int((y3 & any12).sum())}곳")
    miss = a[has3 & y3 & ~any12]
    extra = a[has3 & ~y3 & any12]
    print(f"  ③ 은 예인데 ①·② 가 놓친 곳 {len(miss)}: {miss.corp_name.tolist()[:20]}")
    print(f"  ①·② 는 예인데 ③ 이 아니오인 곳 {len(extra)}: {[(r.corp_name, r.src2) for r in extra.itertuples()][:20]}")
    print(f"\n첨부 없는 회사 중 (①또는②) 예: {int((any12 & a.audit_sep.eq('첨부 없음')).sum())}곳 / {int(a.audit_sep.eq('첨부 없음').sum())}곳")
    a[["corp_code", "corp_name", "stock_code", "rcept_no", "src1", "src2", "audit_sep", "audit_con",
       "bad_opinion", "dl_cal", "ev_narrow", "spac", "reit"]].to_csv(PROCESSED / "gc_sources_2024.csv", index=False, encoding="utf-8-sig")
    return 0


if __name__ == "__main__":
    sys.exit(main())
