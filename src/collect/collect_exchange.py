"""1-5 수집: 거래소 공시(DART 공시검색 pblntf_ty=I) 목록 — '상장폐지 사유 발생', '상장적격성 실질심사' 같은 사건의 날짜를 얻으려고.

    python src/collect/collect_exchange.py --start 2025-01-01 --end 2025-12-31     # 약 9만 건, 900번 호출
    python src/collect/collect_exchange.py --start 2025-01-01 --end 2025-12-31 --max-calls 300   # 나눠 받기

왜: 1-4 에서 계중불 쪽 부실이 금감원보다 적었다(14 vs 27). 폐지는 실질심사·개선기간 때문에 1년 넘게 걸리므로,
    금감원은 폐지 '확정'이 아니라 폐지 '사유 발생'을 셌을 수 있다 → 사유 발생일이 필요.
    KIND 에서 손으로 받는 대신 API 로 받아 다시 돌릴 수 있게 함.
설계: 공시검색은 회사를 정하지 않으면 기간이 3개월까지 → 분기로 나눠 페이지(100건)마다 data/raw/exchange_list/ 에 저장, 있으면 건너뜀
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, RAW, STOP_STATUS, get, load_key  # noqa: E402

OUT = RAW / "exchange_list"


def quarters(start: date, end: date):
    s = start
    while s <= end:
        e = min(date(s.year + (s.month + 2) // 12, (s.month + 2) % 12 + 1, 1) - timedelta(days=1), end)
        yield s, e
        s = e + timedelta(days=1)


def page(bgn: date, end: date, n: int, key: str) -> dict:
    path = OUT / f"{bgn:%Y%m%d}_{end:%Y%m%d}_p{n:04d}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")) | {"_cached": True}
    d = json.loads(get("list.json", {"bgn_de": f"{bgn:%Y%m%d}", "end_de": f"{end:%Y%m%d}", "pblntf_ty": "I",
                                     "page_count": "100", "page_no": str(n)}, key))
    if d.get("status") == "000":
        OUT.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    time.sleep(0.15)
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--max-calls", type=int, default=0, help="이번 실행에서 새로 부를 최대 횟수 (0 = 끝까지)")
    a = ap.parse_args(argv)
    key = load_key()
    calls, rows, complete = 0, [], True
    for bgn, end in quarters(date.fromisoformat(a.start), date.fromisoformat(a.end)):
        n, total = 1, None
        while total is None or n <= total:
            if a.max_calls and calls >= a.max_calls and not (OUT / f"{bgn:%Y%m%d}_{end:%Y%m%d}_p{n:04d}.json").exists():
                complete = False
                break
            d = page(bgn, end, n, key)
            calls += not d.get("_cached")
            if d.get("status") in STOP_STATUS:
                print(f"중단: 상태 {d.get('status')} {d.get('message', '')}")
                return 1
            if d.get("status") != "000":
                print(f"{bgn}~{end} p{n}: 상태 {d.get('status')} {d.get('message', '')}")
                break
            total = int(d.get("total_page", 1))
            rows += d.get("list", [])
            n += 1
        print(f"{bgn} ~ {end}: {n - 1}/{total} 페이지", flush=True)
        if not complete:
            break
    print(f"새로 부른 API {calls}번 · {'완료' if complete else '중간 (다시 돌리면 이어서)'}")
    if complete:
        import pandas as pd
        df = pd.DataFrame(rows).drop_duplicates("rcept_no")
        out = PROCESSED / f"exchange_{a.start}_{a.end}.csv"
        df.to_csv(out, index=False, encoding="utf-8-sig")
        print(f"공시 {len(df):,}건 저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
