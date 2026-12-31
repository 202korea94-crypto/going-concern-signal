"""원본 고르기·감사의견 표 읽기를 고친 뒤 여러 해를 한 번에 다시 받는다 (2026-12-31).

    python src/collect/redo_tables.py                 # 2019~2024
    python src/collect/redo_tables.py --years 2022    # 한 해만

연도마다 ① 공시검색 원본 다시 고르기(받아 둔 목록을 다시 읽음, 새 회사만 API) ② 감사의견 표를 못 읽은 보고서만 다시 받기
③ 원본 문서도 같은 방식으로 (새로 원본이 된 보고서는 여기서 받음). 2024 는 2023 평가행의 이듬해 의견에 쓰는 자료라 받기만 하고,
2024 평가행은 만들지 않는다 (최종 평가 전 봉인). 한 단계가 0 이 아닌 값으로 끝나면(한도 등) 거기서 멈춘다 — 같은 줄을 다시 돌리면 이어서.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, nargs="+", default=[2019, 2020, 2021, 2022, 2023, 2024])
    a = ap.parse_args(argv)
    for y in a.years:
        steps = [(f"{y} 원본 다시 고르기", ["src/collect/collect_filings.py", "--year", str(y)]),
                 (f"{y} 표 없는 보고서 다시 받기", ["src/collect/collect_gc_table.py", "--year", str(y), "--redo-no-table"]),
                 (f"{y} 원본 문서 다시 받기", ["src/collect/collect_gc_table.py", "--year", str(y), "--original", "--redo-no-table"])]
        for name, cmd in steps:
            print(f"\n===== {name} =====", flush=True)
            r = subprocess.run([sys.executable, *cmd], cwd=ROOT)
            if r.returncode != 0:
                print(f"\n{name} 에서 멈춤 (종료 코드 {r.returncode}). 같은 줄을 다시 돌리면 받은 것은 건너뜀")
                return r.returncode
    print("\n끝. 평가행은 따로 만든다 (2024 제외)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
