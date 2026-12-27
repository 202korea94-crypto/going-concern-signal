"""1단계 수집: 사업연도 하나의 감사의견을 상장사 전부에 대해 받는다.

    python src/collect/collect_audit.py --year 2024          # 계중불 변수 쪽 (약 2,700곳, 30분 안팎)
    python src/collect/collect_audit.py --year 2025          # 결과 쪽 (이듬해 비적정 여부)
    python src/collect/collect_audit.py --year 2024 --limit 20   # 시험으로 몇 곳만
    python src/collect/collect_audit.py --year 2019 --sample 40  # 시험: 전체에서 고르게 40곳

설계
- 대상: 고유번호 파일에서 종목코드가 있는 회사 중, KIND 상장폐지 목록상 그 사업연도가 시작되기 전(1월 1일 이전)에 이미 폐지된 회사는 뺀다
  (그해 사업보고서가 있을 수 없음 — 호출 수를 줄이려고. 빼지 않아도 '자료 없음(013)'이 올 뿐 결과는 같음)
- 응답은 data/raw/audit_opinion/<연도>/ 에 원본 저장 → 중간에 끊겨도 다시 돌리면 받은 것은 건너뜀
- 한도·키 오류(020 등)가 오면 바로 멈춘다 (계속 부르면 키가 막힐 수 있음)
- 결과 표: data/processed/audit_<연도>.csv — 한 줄 = 회사 × API 행. 행 위치로 연도(당기·전기·전전기)와 기준(별도·연결)을 붙인다
  (접수번호별로 나눈 뒤: 6행 = 새 양식 별도·연결 — 1-1 원문 확인 / 3행 = 예전 양식 단일)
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

from src.collect.check_sources import PROCESSED, RAW, STOP_STATUS, audit_opinion, corp_codes, load_key, read_kind  # noqa: E402

YEAR_POS = ("당기", "전기", "전전기")


def targets(corps: list[dict], year: int) -> tuple[list[dict], int]:
    """종목코드가 있는 회사 − 그해 1월 1일 전에 이미 폐지된 회사."""
    import pandas as pd
    listed = [c for c in corps if c["stock_code"]]
    kind = RAW / "kind_delisted.xls"
    if not kind.exists():
        return listed, 0
    df = read_kind(kind)
    df["code"] = df["종목코드"].astype(str).str.strip().str.zfill(6)
    gone = set(df.loc[pd.to_datetime(df["폐지일자"]) < pd.Timestamp(year, 1, 1), "code"])
    keep = [c for c in listed if c["stock_code"] not in gone]
    return keep, len(listed) - len(keep)


def rows_of(corp: dict, resp: dict) -> list[dict]:
    """API 행에 위치 정보를 붙인다. 한 응답에 보고서가 여러 개 섞여 올 수 있어 접수번호별로 먼저 나눈다.
    (1-2 에서 발견: 결산월이 12월이 아닌 회사(리츠 등)는 한 사업연도에 보고서가 여럿, 정정보고서도 원본과 함께 옴)
    보고서 안에서: 6행이면 (당기·전기·전전기) × (별도·연결), 3행이면 연도별 한 줄('단일', 기준 미확인)."""
    groups: dict[str, list[dict]] = {}
    for r in resp.get("list", []):
        groups.setdefault(r.get("rcept_no", ""), []).append(r)
    order = sorted(groups)                                   # 접수번호 = 접수일 + 일련번호 → 정렬하면 먼저 낸 보고서가 앞
    out = []
    for k, rno in enumerate(order):
        lst = groups[rno]
        for i, r in enumerate(lst):
            if len(lst) == 6:
                pos, basis = YEAR_POS[i // 2], ("별도", "연결")[i % 2]
            elif len(lst) == 3:
                pos, basis = YEAR_POS[i], "단일"
            else:
                pos, basis = "?", "?"
            out.append({"corp_code": corp["corp_code"], "corp_name": corp["corp_name"], "stock_code": corp["stock_code"],
                        "n_reports": len(order), "report_idx": k, "n_rows": len(lst), "pos": pos, "basis": basis,
                        "label": (r.get("bsns_year") or "").replace("\n", " ").strip(),
                        "rcept_no": rno, "stlm_dt": r.get("stlm_dt", ""), "adtor": r.get("adtor", ""),
                        "opinion": (r.get("adt_opinion") or "").strip(),
                        "emphs": (r.get("emphs_matter") or "").strip(), "kam": (r.get("core_adt_matter") or "").strip()})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--limit", type=int, default=0, help="시험용: 앞에서 몇 곳만")
    # 왜: 고유번호 순서 앞쪽은 옛 회사(합병된 스팩·외국 회사 등)가 몰려 있어 --limit 시험이 치우친다 (2019 시험 20곳 중 18곳 자료 없음)
    ap.add_argument("--sample", type=int, default=0, help="시험용: 전체에서 무작위로 몇 곳 (시드 0 고정)")
    ap.add_argument("--sleep", type=float, default=0.15)
    a = ap.parse_args(argv)
    stopped = False

    key = load_key()
    corps = corp_codes(key)
    todo, removed = targets(corps, a.year)
    if a.sample:
        import random
        todo = sorted(random.Random(0).sample(todo, min(a.sample, len(todo))), key=lambda c: c["corp_code"])
    if a.limit:
        todo = todo[: a.limit]
    print(f"{a.year} 사업연도 대상 {len(todo):,}곳 (종목코드 있는 회사 중 {a.year}년 전에 폐지된 {removed:,}곳 제외)")

    status, rows, t0, new = Counter(), [], time.time(), 0
    for i, c in enumerate(todo, 1):
        cached = (RAW / "audit_opinion" / str(a.year) / f"{c['corp_code']}.json").exists()
        try:
            r = audit_opinion(c["corp_code"], a.year, key)
        except RuntimeError as e:          # 네트워크 오류 한 건은 건너뛰고 다음 실행 때 다시 받음
            status["호출 실패"] += 1
            print(f"  {c['corp_name']}: {e}")
            continue
        new += not cached
        st = r.get("status")
        status[st] += 1
        if st in STOP_STATUS:
            print(f"\n중단: 상태 {st} {r.get('message', '')} — 한도 또는 키 문제. 내일 다시 돌리면 받은 것은 건너뜀")
            stopped = True
            break
        rows += rows_of(c, r)
        if i % 200 == 0:
            el = time.time() - t0
            print(f"  {i:,}/{len(todo):,} · 새로 받음 {new:,} · {el / 60:.1f}분", flush=True)

    import pandas as pd
    PROCESSED.mkdir(parents=True, exist_ok=True)
    out = PROCESSED / f"audit_{a.year}.csv"
    df = pd.DataFrame(rows)
    df.to_csv(out, index=False, encoding="utf-8-sig")           # utf-8-sig: 엑셀에서 열어도 한글이 안 깨짐
    print(f"\n상태: {dict(status)}  (000 정상 · 013 자료 없음)")
    if len(df):
        per = df.drop_duplicates(["corp_code", "rcept_no"])["n_rows"].value_counts().to_dict()
        multi = df.groupby("corp_code")["n_reports"].first()
        print(f"보고서별 행 수: {per}  (6 = 새 양식 별도·연결 / 3 = 예전 양식)")
        print(f"보고서가 2개 이상 온 회사: {int((multi > 1).sum())}곳 (결산월이 12월이 아니거나 정정보고서)")
    print(f"새로 부른 API {new:,}번 · 저장: {out}")
    # 한도·키 오류로 멈췄으면 0 이 아닌 값을 돌려준다: run_year.py 가 받다 만 자료로 다음 단계를 돌리지 않게 (2026-12-28)
    return 3 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
