"""1-3 수집: 사업보고서 원문에서 '계속기업 관련 중요한 불확실성' 열을 읽어 저장한다 (API 에 없는 열).

    python src/collect/collect_gc_table.py --year 2024            # audit_2024.csv 의 회사 전부 (약 2,600곳, 1시간 안팎) → gc_table_2024_v2.jsonl
    python src/collect/collect_gc_table.py --year 2024 --limit 10

설계
- 대상: audit_<연도>.csv 에서 그 사업연도 결산 보고서 중 가장 먼저 낸 것 (정정보고서는 미래 정보라 제외)
- 원문 압축(보고서 하나 약 2~3MB)은 저장하지 않고, 감사의견 표에서 뽑은 줄만 data/processed/gc_table_<연도>.jsonl 에 한 줄씩 쌓는다
  → 끊겨도 다시 돌리면 이미 뽑은 접수번호는 건너뜀
- 표에서 당기뿐 아니라 전기·전전기 줄도 함께 저장 (나중에 '전기 계중불' 변수로 씀)
- 한도·키 오류면 멈춤
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, get, load_key  # noqa: E402
from src.extract.gc_table import audit_report_gc, audit_table, gc_flag, gc_rows  # noqa: E402


def target_reports(year: int):
    import pandas as pd
    df = pd.read_csv(PROCESSED / f"audit_{year}.csv", dtype=str).fillna("")
    cur = df[(df.pos == "당기") & df.stlm_dt.str.startswith(str(year))]
    return cur.sort_values("rcept_no").groupby("corp_code").first().reset_index()[["corp_code", "corp_name", "stock_code", "rcept_no", "stlm_dt"]]


def original_targets(year: int, todo):
    """원본 접수번호로 바꿔 받을 보고서. 왜: 감사의견 API 는 정정이 있으면 정정본만 준다 (P0 보완 1: 2024 에 644곳).
    정정본의 계중불 칸·감사보고서·감사의견은 원본 공시 뒤에 바뀐 것일 수 있어 평가일 기준 정보가 아니다.
    API 당기 감사의견이 빈 회사(P0: 2025 에 30곳)는 원본이 같아도 원문 표의 의견 칸을 읽으려고 함께 받는다."""
    import pandas as pd
    f = pd.read_csv(PROCESSED / f"filings_{year}.csv", dtype=str).dropna(subset=["orig_rcept_no"]).set_index("corp_code")
    df = pd.read_csv(PROCESSED / f"audit_{year}.csv", dtype=str).fillna("")
    cur = df[(df.pos == "당기") & df.basis.isin(["별도", "단일"]) & df.stlm_dt.str.startswith(str(year))]
    blank = set(cur.groupby("corp_code").opinion.apply(lambda x: (x == "").all()).loc[lambda x: x].index)
    t = todo.copy()
    orig = t.corp_code.map(f.orig_rcept_no)
    pick = orig.notna() & ((orig != t.rcept_no) | t.corp_code.isin(blank))
    t = t[pick].copy()
    t["api_rcept_no"], t["rcept_no"] = t.rcept_no, orig[pick]
    print(f"원본으로 받을 보고서 {len(t):,}개 (정정본 대신 원본 {int((orig[pick] != t.api_rcept_no).sum()):,} · API 의견 빈칸 {int(t.corp_code.isin(blank).sum()):,})")
    return t


def _decode(raw: bytes) -> str:
    m = re.search(rb'encoding="([\w-]+)"', raw[:200])
    enc = m.group(1).decode() if m else "utf-8"
    enc = "cp949" if enc.lower() in ("euc-kr", "euckr") else enc
    # 2026-12-24: 2021 이전 문서 상당수는 머리에 utf-8 이라고 적혀 있지만 실제로는 EUC-KR(cp949) → 깨진 글자로 읽혀
    # 2021 원문 2,447개 중 1,725개에서 '계속기업' 문장을 하나도 못 찾았다. 선언대로 엄격하게 읽어 보고, 실패하면 cp949 로
    for e in dict.fromkeys([enc, "cp949"]):
        try:
            return raw.decode(e)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode(enc, errors="replace")


def split_zip(data: bytes) -> tuple[str, list[str]]:
    """(본문, 첨부들). 본문이 가장 크고 나머지는 대개 감사보고서·연결감사보고서 첨부."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(z.namelist(), key=lambda n: -z.getinfo(n).file_size)
        return _decode(z.read(names[0])), [_decode(z.read(n)) for n in names[1:]]


def main_xml(data: bytes) -> str:
    return split_zip(data)[0]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.15)
    ap.add_argument("--redo", action="store_true",
                    help="이미 받은 것도 다시 받음 — 기존 파일은 .bak 으로 옮김 (2026-12-22: 옛 양식 감사의견을 못 읽던 문제를 고친 뒤)")
    ap.add_argument("--redo-empty", action="store_true",
                    help="첨부 감사보고서는 있는데 '계속기업' 문장이 하나도 없는 보고서만 다시 받음 (인코딩 수정 뒤, 2026-12-24). 기존 파일은 .empty.bak 로 복사")
    ap.add_argument("--redo-no-table", action="store_true",
                    help="감사의견 표를 하나도 못 읽은 보고서만 다시 받음 (제목 양식 수정 뒤, 2026-12-31). 기존 파일은 .notable.bak 로 복사")
    ap.add_argument("--original", action="store_true",
                    help="P0 보완 2: 감사의견 API 가 정정본을 준 회사 + API 당기 의견이 빈 회사만, 원본 보고서로 다시 받기 → gc_table_<연도>_orig.jsonl")
    a = ap.parse_args(argv)
    stopped = False
    key = load_key()
    todo = target_reports(a.year)
    # v2 (2-2): 감사보고서 첨부의 계중불 판정 추가 / v3 (2-3): '계속기업' 문장 자체를 저장 → 규칙을 고쳐도 다시 받지 않음
    out = PROCESSED / f"gc_table_{a.year}_v3.jsonl"
    if a.original:
        todo, out = original_targets(a.year, todo), PROCESSED / f"gc_table_{a.year}_orig.jsonl"
    if a.redo and out.exists():
        out.replace(out.with_suffix(".jsonl.bak"))
        print(f"기존 파일 → {out.with_suffix('.jsonl.bak').name}")
    if a.redo_empty and out.exists():
        # 모든 감사보고서에는 감사인의 책임 문단에 '계속기업' 문장이 있다 → 하나도 없으면 글자가 깨진 것으로 보고 다시 받는다
        lines = [l for l in out.read_text(encoding="utf-8").splitlines() if l.strip()]
        keep = [l for l in lines if not ((d := json.loads(l))["audits"] and not any(x["sentences"] for x in d["audits"]))]
        out.with_suffix(".jsonl.empty.bak").write_text("\n".join(lines) + "\n", encoding="utf-8")
        out.write_text("".join(l + "\n" for l in keep), encoding="utf-8")
        print(f"문장 0개 보고서 {len(lines) - len(keep):,}개를 다시 받음 (원래 파일 → {out.with_suffix('.jsonl.empty.bak').name})")
    if a.redo_no_table and out.exists():
        lines = [l for l in out.read_text(encoding="utf-8").splitlines() if l.strip()]
        keep = [l for l in lines if (d := json.loads(l))["rows"] or d.get("table")]
        out.with_suffix(".jsonl.notable.bak").write_text("\n".join(lines) + "\n", encoding="utf-8")
        out.write_text("".join(l + "\n" for l in keep), encoding="utf-8")
        print(f"표 없는 보고서 {len(lines) - len(keep):,}개를 다시 받음 (원래 파일 → {out.with_suffix('.jsonl.notable.bak').name})")
    done = {json.loads(l)["rcept_no"] for l in out.read_text(encoding="utf-8").splitlines() if l.strip()} if out.exists() else set()
    todo = todo[~todo.rcept_no.isin(done)]
    if a.limit:
        todo = todo.head(a.limit)
    err_path = out.with_name(out.stem + "_errors.jsonl")
    print(f"{a.year}: 원문을 받을 보고서 {len(todo):,}개 (이미 뽑은 것 {len(done):,}개 건너뜀)")
    stat, t0 = Counter(), time.time()
    with open(out, "a", encoding="utf-8") as f:
        for i, r in enumerate(todo.itertuples(), 1):
            try:
                data = get("document.xml", {"rcept_no": r.rcept_no}, key)
            except RuntimeError as e:
                stat["호출 실패"] += 1
                print(f"  {r.corp_name}: {e}")
                continue
            if not zipfile.is_zipfile(io.BytesIO(data)):
                msg = data[:300].decode("utf-8", "replace")
                st = re.search(r'"status"\s*:\s*"(\d+)"|<status>(\d+)</status>', msg)
                code = next((g for g in (st.groups() if st else ()) if g), "")
                if code in ("020", "010", "011", "012", "901"):
                    print(f"\n중단: 상태 {code} — 한도 또는 키 문제. 다시 돌리면 이어서 받음")
                    stopped = True
                    break
                stat[f"오류 {code or '?'}"] += 1
                continue
            # 보고서 하나의 형식 문제로 전체 수집이 멈추지 않게: 읽기 오류는 따로 남기고 다음 보고서로 (jsonl 에 안 써서 다음 실행 때 다시 시도)
            try:
                body, attachments = split_zip(data)
                skipped: list = []
                rows = gc_rows(body, skipped)
                audits = [audit_report_gc(x) for x in attachments]
            except Exception as e:  # noqa: BLE001 — 형식이 제각각인 원문이라 종류를 미리 알 수 없음
                stat["읽기 오류"] += 1
                with open(err_path, "a", encoding="utf-8") as ef:
                    ef.write(json.dumps({"corp_code": r.corp_code, "corp_name": r.corp_name, "rcept_no": r.rcept_no,
                                         "error": type(e).__name__}, ensure_ascii=False) + "\n")
                print(f"  {r.corp_name} {r.rcept_no}: 읽기 오류 {type(e).__name__} → {err_path.name} 에 기록")
                continue
            if skipped:
                stat["칸 부족 줄 있음"] += 1
            for x in rows:
                x["flag"] = gc_flag(x["gc"]) if x.get("gc_col", True) else "열 없는 양식"
            cur = [x for x in rows if x["pos"] == "당기" and x["kind"].startswith("감사")]
            stat["표 없음" if not rows else f"당기 별도 {cur[0]['flag'] if cur else '줄 없음'}"] += 1
            sep = [x for x in audits if x["kind"] == "별도"]
            stat["감사보고서 첨부 없음" if not audits else f"첨부 별도 계중불 {'예' if any(x['gc'] for x in sep) else '아니오'}"] += 1
            f.write(json.dumps({"corp_code": r.corp_code, "corp_name": r.corp_name, "stock_code": r.stock_code,
                                "rcept_no": r.rcept_no, "stlm_dt": r.stlm_dt, "rows": rows, "audits": audits,
                                "skipped_rows": skipped,
                                # 표 원본 칸도 남긴다: 읽는 규칙을 고쳐도 API 를 다시 부르지 않고 다시 읽을 수 있게 (2026-12-24)
                                "table": audit_table(body)}, ensure_ascii=False) + "\n")
            f.flush()
            time.sleep(a.sleep)
            if i % 100 == 0:
                print(f"  {i:,}/{len(todo):,} · {(time.time() - t0) / 60:.1f}분 · {dict(stat)}", flush=True)
    stat.setdefault("읽기 오류", 0)
    stat.setdefault("칸 부족 줄 있음", 0)
    print(f"\n결과: {dict(stat)}\n저장: {out}" + (f" · 읽기 오류 목록: {err_path}" if stat["읽기 오류"] else ""))
    # 한도·키 오류로 멈췄으면 0 이 아닌 값을 돌려준다: run_year.py 가 받다 만 자료로 다음 단계를 돌리지 않게 (2026-12-28)
    return 3 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
