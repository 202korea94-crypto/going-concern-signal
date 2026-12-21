"""P2 준비: 한 사업연도의 평가행을 만드는 데 필요한 수집 → 패널 → 평가행을 순서대로 실행.

    python src/collect/run_year.py --year 2023          # 전부 (처음이면 3시간 안팎, OpenDART 약 9천 번 호출)
    python src/collect/run_year.py --year 2023 --from 4 # 4단계부터 다시 (중간에 끊겼을 때)

왜 한 파일로: 단계마다 앞 단계 결과를 읽는다 (예: 원본 문서 수집은 공시검색 결과가 있어야 함). 순서를 틀리면 조용히 빈 결과가 나온다.
각 단계 스크립트는 이미 받은 응답을 data/raw 에 두고 건너뛰므로, 끊겨도 다시 돌리면 이어서 받는다.
한 단계가 실패하면 거기서 멈춘다 (뒤 단계가 빈 입력으로 도는 것을 막으려고).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def steps(y: int) -> list[tuple[str, list[str]]]:
    return [
        (f"{y} 감사의견", ["src/collect/collect_audit.py", "--year", str(y)]),
        ("업종코드 (새 회사만)", ["src/collect/collect_company.py", "--year", str(y)]),
        (f"{y} 공시검색 (원본 접수번호)", ["src/collect/collect_filings.py", "--year", str(y)]),
        (f"{y} 감사보고서 원문 (계중불 문장)", ["src/collect/collect_gc_table.py", "--year", str(y)]),
        (f"{y} 원본 문서 다시 읽기", ["src/collect/collect_gc_table.py", "--year", str(y), "--original"]),
        (f"{y + 1} 거래소 공시 (폐지 사유 발생)", ["src/collect/collect_exchange.py", "--start", f"{y + 1}-01-01", "--end", f"{y + 1}-12-31"]),
        # 2023 재무제표는 2024 회사 목록으로 받았었다 → 2024 에 상폐된 회사(= 사건 회사)가 빠져 있다. 빠진 곳만 더 받는다
        (f"{y} 재무제표 (빠진 회사만)", ["src/collect/collect_fs.py", "--year", str(y)]),
        (f"{y} staging", ["src/panel/staging.py", "--year", str(y)]),
        (f"{y} 패널", ["src/panel/build_panel.py", "--year", str(y)]),
        (f"{y} 평가행", ["src/model/eval_rows.py", "--year", str(y)]),
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--from", dest="start", type=int, default=1, help="몇 번째 단계부터 (1부터)")
    a = ap.parse_args(argv)
    todo = steps(a.year)
    for i, (name, cmd) in enumerate(todo, 1):
        if i < a.start:
            continue
        print(f"\n===== [{i}/{len(todo)}] {name} =====", flush=True)
        r = subprocess.run([sys.executable, *cmd], cwd=ROOT)
        if r.returncode != 0:
            print(f"\n[{i}] {name} 에서 멈춤 (종료 코드 {r.returncode}). 고친 뒤: python src/collect/run_year.py --year {a.year} --from {i}")
            return r.returncode
    print(f"\n끝: data/processed/eval_rows_{a.year}.csv · panel_{a.year}.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
