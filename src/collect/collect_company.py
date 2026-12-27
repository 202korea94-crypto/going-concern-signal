"""P0 수집: OpenDART 기업개황(company.json) — 업종코드(induty_code)로 금융업을 표본에서 빼려고.

    python src/collect/collect_company.py --year 2024            # audit_2024.csv 의 회사 전부 (약 2,700번 호출, 10분 안팎)
    python src/collect/collect_company.py --year 2024 --limit 10 # 시험

왜: 은행·증권·보험은 부채비율·유동비율의 뜻이 달라 재무위험 점수가 같은 잣대로 안 맞는다 (ROADMAP v2 결정: 금융업 제외).
    회사 이름으로는 금융업을 가를 수 없어 업종코드가 필요하다.
주의: 기업개황은 **지금** 상태를 준다 (업종이 바뀐 회사는 과거 연도와 다를 수 있음). 2024 한 해에는 영향이 작다고 보지만,
     2019~2022 로 넓힐 때(P3) 다시 확인할 것.
설계: 응답 원본을 data/raw/company/<corp_code>.json 에 저장 (있으면 건너뜀) → data/processed/company.csv
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, RAW, STOP_STATUS, get, load_key  # noqa: E402

OUT = RAW / "company"
FIELDS = ("corp_code", "corp_name", "stock_code", "corp_cls", "induty_code", "est_dt", "acc_mt")


def company(corp_code: str, key: str, sleep: float) -> dict:
    path = OUT / f"{corp_code}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")) | {"_cached": True}
    d = json.loads(get("company.json", {"corp_code": corp_code}, key))
    if d.get("status") not in STOP_STATUS:              # 한도·키 오류는 저장하지 않음 (다음에 다시 받게)
        OUT.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    time.sleep(sleep)
    return d


def all_cached() -> list[dict]:
    """data/raw/company 에 저장된 정상 응답 전부 → company.csv 의 줄."""
    rows = []
    for path in sorted(OUT.glob("*.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        if d.get("status") == "000":
            rows.append({k: (d.get(k) or "").strip() for k in FIELDS})
    return rows


def main(argv=None) -> int:
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024, help="audit_<연도>.csv 에 있는 회사를 대상으로")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.15)
    ap.add_argument("--rebuild", action="store_true", help="API 를 부르지 않고 저장된 응답으로 company.csv 만 다시 만듦")
    a = ap.parse_args(argv)
    stopped = False
    if a.rebuild:
        rows = all_cached()
        pd.DataFrame(rows, columns=list(FIELDS)).to_csv(PROCESSED / "company.csv", index=False, encoding="utf-8-sig")
        print(f"company.csv 다시 만듦: {len(rows):,}곳")
        return 0
    key = load_key()
    codes = pd.read_csv(PROCESSED / f"audit_{a.year}.csv", dtype=str).corp_code.dropna().unique().tolist()
    if a.limit:
        codes = codes[: a.limit]
    print(f"기업개황 대상 {len(codes):,}곳")
    stat, rows, new = Counter(), [], 0
    for i, c in enumerate(codes, 1):
        try:
            d = company(c, key, a.sleep)
        except RuntimeError as e:          # 네트워크 오류 한 건은 건너뛰고 다음 실행 때 다시 받음
            stat["호출 실패"] += 1
            print(f"  {c}: {e}")
            continue
        new += not d.get("_cached")
        st = d.get("status")
        stat[st] += 1
        if st in STOP_STATUS:
            print(f"\n중단: 상태 {st} {d.get('message', '')} — 한도 또는 키 문제. 다시 돌리면 받은 것은 건너뜀")
            stopped = True
            break
        if st == "000":
            rows.append({k: (d.get(k) or "").strip() for k in FIELDS})
        if i % 500 == 0:
            print(f"  {i:,}/{len(codes):,} · 새로 받음 {new:,}", flush=True)
    # company.csv 는 이번 연도 대상만이 아니라 지금까지 받은 회사 전부로 만든다.
    # (2026-12-22: --year 2023 실행이 2024 회사를 지워 2024 평가행에 '업종코드 없음' 132곳이 생겼다)
    rows = all_cached()
    out = PROCESSED / "company.csv"
    pd.DataFrame(rows, columns=list(FIELDS)).to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\n상태: {dict(stat)} · 새로 부른 API {new:,}번 · company.csv {len(rows):,}곳(받은 회사 전부) · 업종코드 빈 곳 {sum(1 for r in rows if not r['induty_code'])}곳 · 저장: {out}")
    # 한도·키 오류로 멈췄으면 0 이 아닌 값을 돌려준다: run_year.py 가 받다 만 자료로 다음 단계를 돌리지 않게 (2026-12-28)
    return 3 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
