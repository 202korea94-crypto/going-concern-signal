"""원본 문서에서 감사의견 표를 못 찾은 보고서를 연도별로 몇 개 골라 원문 압축을 그대로 저장한다 (원인 확인용).

    python src/collect/save_sample_docs.py --years 2020 2021 2022 2023 --n 5

왜: collect_gc_table 은 원문 압축을 저장하지 않고 뽑은 줄만 남긴다. 2026-12-31 확인에서 원본 문서 중
'회계감사인의 명칭 및 감사의견' 표를 못 찾은 보고서가 연도마다 64~98개 나왔는데, 원문이 없어 원인을 볼 수 없었다.
저장 위치는 data/private/probe/ (저장소에 올리지 않음). 이미 받은 파일은 건너뛴다. 한도·키 오류면 멈추고 3 을 돌려준다.
"""
from __future__ import annotations

import argparse
import io
import json
import random
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, get, load_key  # noqa: E402

OUT = ROOT / "data" / "private" / "probe"
STOP_STATUS = {"020", "010", "011", "012", "901"}


def no_table_reports(year: int) -> list[dict]:
    """원본 다시 읽기 결과 중 표 줄도, 표 원본 칸도 없는 보고서."""
    p = PROCESSED / f"gc_table_{year}_orig.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            if not d.get("rows") and not d.get("table"):
                out.append({"corp_name": d["corp_name"], "rcept_no": d["rcept_no"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, nargs="+", required=True)
    ap.add_argument("--n", type=int, default=5, help="연도마다 고를 보고서 수")
    a = ap.parse_args(argv)
    key = load_key()
    OUT.mkdir(parents=True, exist_ok=True)
    saved = skipped = failed = 0
    for y in a.years:
        pool = no_table_reports(y)
        pick = random.Random(0).sample(pool, min(a.n, len(pool)))   # 같은 명령이면 같은 보고서를 고르게
        print(f"{y}: 표 없는 원본 {len(pool)}개 중 {len(pick)}개")
        for r in pick:
            path = OUT / f"{y}_{r['rcept_no']}.zip"
            if path.exists():
                skipped += 1
                continue
            try:
                data = get("document.xml", {"rcept_no": r["rcept_no"]}, key)
            except RuntimeError as e:
                failed += 1
                print(f"  {r['corp_name']}: {e}")
                continue
            if not zipfile.is_zipfile(io.BytesIO(data)):
                st = re.search(r'"status"\s*:\s*"(\d+)"|<status>(\d+)</status>', data[:300].decode("utf-8", "replace"))
                code = next((g for g in (st.groups() if st else ()) if g), "")
                if code in STOP_STATUS:
                    print(f"\n중단: 상태 {code} — 한도 또는 키 문제. 다시 돌리면 이어서 받음")
                    return 3
                failed += 1
                print(f"  {r['corp_name']}: 오류 {code or '?'}")
                continue
            path.write_bytes(data)
            saved += 1
            print(f"  {r['corp_name']} {r['rcept_no']} 저장")
    print(f"\n끝: 저장 {saved} · 이미 있음 {skipped} · 실패 {failed} → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
