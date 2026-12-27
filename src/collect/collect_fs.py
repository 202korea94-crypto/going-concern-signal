"""P1 수집: OpenDART 단일회사 전체 재무제표 (fnlttSinglAcntAll) — 사업보고서(11011), **별도(OFS)**.

    python src/collect/collect_fs.py --year 2024            # 회사당 1번 (약 2,700번)
    python src/collect/collect_fs.py --year 2023 --corps-from 2024
    python src/collect/collect_fs.py --year 2024 --limit 10

왜 이 API: 회사·연도별로 구조화돼 있고 account_id(XBRL 요소)가 붙어 있고, 한 번에 당기·전기·전전기 금액이 온다 (ROADMAP v2 5절).
주의 (확인 전): 감사의견 API 처럼 정정이 있으면 **정정본 숫자**를 줄 수 있다 → 응답의 rcept_no 를 원본(filings_<연도>.csv)과 비교해 표시하고,
     얼마나 되는지 먼저 센다. 원본 숫자가 꼭 필요하면 원본 XBRL 로 좁게 보완 (P1 결과를 보고 정함)
설계: 응답 원본을 data/raw/fs/<연도>/<corp_code>.json 에 그대로 저장 (있으면 건너뜀). 파싱은 src/panel/staging.py 가 따로 한다
     — 파싱 규칙을 고쳐도 다시 받지 않게 (1-4 · 2-3 교훈)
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


def fs(corp_code: str, year: int, key: str, sleep: float, fs_div: str = "OFS") -> dict:
    path = RAW / "fs" / str(year) / f"{corp_code}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")) | {"_cached": True}
    d = json.loads(get("fnlttSinglAcntAll.json", {"corp_code": corp_code, "bsns_year": str(year),
                                                  "reprt_code": "11011", "fs_div": fs_div}, key))
    if d.get("status") not in STOP_STATUS:          # 한도·키 오류는 저장하지 않음 (다음에 다시 받게)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    time.sleep(sleep)
    return d


def main(argv=None) -> int:
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--corps-from", type=int, default=0, help="회사 목록을 이 연도의 audit_<연도>.csv 에서 (기본: --year 와 같음)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.15)
    a = ap.parse_args(argv)
    stopped = False
    key = load_key()
    src = PROCESSED / f"audit_{a.corps_from or a.year}.csv"
    codes = pd.read_csv(src, dtype=str).corp_code.dropna().unique().tolist()
    if a.limit:
        codes = codes[: a.limit]
    print(f"{a.year} 재무제표(별도) 대상 {len(codes):,}곳 (회사 목록: {src.name})")
    stat, new = Counter(), 0
    for i, c in enumerate(codes, 1):
        try:
            d = fs(c, a.year, key, a.sleep)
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
        if i % 500 == 0:
            print(f"  {i:,}/{len(codes):,} · 새로 받음 {new:,} · {dict(stat)}", flush=True)
    print(f"\n상태: {dict(stat)}  (000 정상 · 013 자료 없음) · 새로 부른 API {new:,}번 · 원본: {RAW / 'fs' / str(a.year)}")
    # 한도·키 오류로 멈췄으면 0 이 아닌 값을 돌려준다: run_year.py 가 받다 만 자료로 다음 단계를 돌리지 않게 (2026-12-28)
    return 3 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
