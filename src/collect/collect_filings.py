"""P0 보완: 회사별 사업보고서 **원본** 접수번호·접수일 — 감사의견 API 가 정정본만 줄 때 평가일을 바로잡으려고.

    python src/collect/collect_filings.py --year 2024            # audit_<연도>.csv 의 회사 전부 (회사당 1번, 약 2,700번)
    python src/collect/collect_filings.py --year 2024 --limit 10

왜: P0 결과에서 12월 결산인데 '최초 보고서' 접수일이 2025-08 · 2026-06 처럼 늦은 회사가 324곳 (표본의 14%).
    감사의견 API 는 정정이 있으면 마지막 정정본만 주는 것으로 보인다 → 평가일이 늦어지고 그 뒤 정보가 섞인다.
방법: 공시검색(list.json)을 회사별로, 정기공시 사업보고서(A001), last_reprt_at=N(정정 전 원본까지 모두)으로 부른다.
     보고서명의 '(YYYY.MM)' 이 그 사업연도 결산월인 것 중 **가장 먼저 접수된 것** = 원본.
     원본 응답은 data/raw/filings/<연도>/<corp_code>.json → data/processed/filings_<연도>.csv
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, RAW, STOP_STATUS, get, load_key  # noqa: E402

PERIOD = re.compile(r"\((\d{4})\.(\d{2})\)")


def filings(corp_code: str, year: int, key: str, sleep: float) -> dict:
    path = RAW / "filings" / str(year) / f"{corp_code}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")) | {"_cached": True}
    # 12월 결산은 이듬해에, 6월 결산 등은 그해 안에 나온다. 정정은 그 뒤까지 → 그해 1월부터 넉넉히 3년
    d = json.loads(get("list.json", {"corp_code": corp_code, "bgn_de": f"{year}0101", "end_de": f"{year + 2}1231",
                                     "pblntf_detail_ty": "A001", "last_reprt_at": "N", "page_count": "100"}, key))
    if d.get("status") not in STOP_STATUS:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    time.sleep(sleep)
    return d


def original_of(items: list[dict], stlm_ym: str) -> dict | None:
    """그 결산월(YYYY.MM) 사업보고서 중 가장 먼저 접수된 것. 정정본은 이름 앞에 '[기재정정]' 등이 붙지만, 원본이 목록에 없을 수도 있어
    이름으로 거르지 않고 접수번호 순서로 고른다. 원본인지(is_amend)는 따로 남긴다."""
    # '사업보고서제출기한연장신고서 (2022.12)' 도 같은 정기공시 목록·같은 결산월로 나온다. 보고서가 아니라 늦게 내겠다는 신고라
    # 원본으로 고르면 평가일이 실제 공시보다 앞당겨지고 감사의견 표도 없다 (2026-12-31: 원본 표 없음 표본 25개 중 15개)
    same = [x for x in items if (m := PERIOD.search(x.get("report_nm", ""))) and f"{m.group(1)}.{m.group(2)}" == stlm_ym
            and "제출기한연장" not in x.get("report_nm", "")]
    if not same:
        return None
    first = min(same, key=lambda x: x["rcept_no"])
    return {"orig_rcept_no": first["rcept_no"], "orig_rcept_dt": first["rcept_dt"],
            "orig_is_amend": "정정" in first["report_nm"] or first["report_nm"].lstrip().startswith("["),
            "n_versions": len(same)}


def main(argv=None) -> int:
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.15)
    a = ap.parse_args(argv)
    stopped = False
    key = load_key()
    df = pd.read_csv(PROCESSED / f"audit_{a.year}.csv", dtype=str).fillna("")
    cur = df[(df.pos == "당기") & df.stlm_dt.str.startswith(str(a.year))].drop_duplicates("corp_code")
    if a.limit:
        cur = cur.head(a.limit)
    print(f"{a.year}: 공시검색 대상 {len(cur):,}곳")
    stat, rows, new = Counter(), [], 0
    for i, r in enumerate(cur.itertuples(), 1):
        try:
            d = filings(r.corp_code, a.year, key, a.sleep)
        except RuntimeError as e:
            stat["호출 실패"] += 1
            print(f"  {r.corp_name}: {e}")
            continue
        new += not d.get("_cached")
        st = d.get("status")
        stat[st] += 1
        if st in STOP_STATUS:
            print(f"\n중단: 상태 {st} {d.get('message', '')} — 한도 또는 키 문제. 다시 돌리면 받은 것은 건너뜀")
            stopped = True
            break
        o = original_of(d.get("list", []), r.stlm_dt[:7].replace("-", ".")) if st == "000" else None
        stat["원본 찾음" if o else "원본 못 찾음"] += 1
        rows.append({"corp_code": r.corp_code, "corp_name": r.corp_name, "api_rcept_no": r.rcept_no, **(o or {})})
        if i % 500 == 0:
            print(f"  {i:,}/{len(cur):,} · 새로 받음 {new:,}", flush=True)
    out = PROCESSED / f"filings_{a.year}.csv"
    res = pd.DataFrame(rows)
    res.to_csv(out, index=False, encoding="utf-8-sig")
    if len(res) and "orig_rcept_no" in res:
        diff = res.orig_rcept_no.notna() & (res.orig_rcept_no != res.api_rcept_no)
        print(f"감사의견 API 접수번호와 원본이 다른 곳 {int(diff.sum()):,}곳 · 원본을 못 찾은 곳 {int(res.orig_rcept_no.isna().sum()):,}곳")
    print(f"상태: {dict(stat)} · 새로 부른 API {new:,}번 · 저장: {out}")
    # 한도·키 오류로 멈췄으면 0 이 아닌 값을 돌려준다: run_year.py 가 받다 만 자료로 다음 단계를 돌리지 않게 (2026-12-28)
    return 3 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
