"""0단계: 데이터 소스 확인 — 1월 마일스톤 전에 세 가지 '모르는 것'을 작게 확인한다.

    python src/collect/check_sources.py --sample 100            # 무작위 상장사 100곳의 2024 감사의견
    python src/collect/check_sources.py --name 회사명 --name 회사명  # 계중불로 알려진 회사를 직접 지정
    python src/collect/check_sources.py --skip-audit             # 고유번호·KIND 파일만 확인 (API 호출 1번)

확인하는 것 (계획 문서의 '직접 확인하지 못한 것')
1. 고유번호 파일: 상장폐지된 회사도 남아 있나 → KIND 상장폐지 목록의 종목코드가 고유번호 파일에서 몇 % 찾아지나
2. 감사의견 API: 강조사항(emphs_matter)·특기사항(adt_reprt_spcmnt_matter)에 계중불 문장이 실제로 들어 있나, 빈 칸은 얼마나 되나
3. KIND 상장폐지 목록: 어떤 열이 있나 (특히 폐지 사유)

설계
- API 응답은 data/raw 에 원본 그대로 저장 → 다시 돌리면 저장본을 읽고 API 를 다시 부르지 않음 (호출 한도 아끼기)
- 키는 .env 의 DART_API_KEY 에서만 읽고, 오류 메시지에 주소·키를 넣지 않음
- 불확실: 감사의견 API 이름(accnutAdtorNmNdAdtOpinion)과 응답 필드는 오픈소스 라이브러리 문서로만 확인함 → 이 스크립트가 처음 확인함
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
BASE = "https://opendart.fss.or.kr/api"
AUDIT_FIELDS = ("adt_opinion", "emphs_matter", "adt_reprt_spcmnt_matter", "core_adt_matter")
KEYWORD = "계속기업"
STOP_STATUS = {"020", "010", "011", "012", "901"}   # 한도 초과·키 문제 — 계속 부르면 안 됨


# ---------- API ----------

def load_key() -> str:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:            # dotenv 가 없어도 환경변수로 넣었으면 동작
        pass
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        raise SystemExit("DART 인증키가 없습니다 — .env 파일에 DART_API_KEY=... 를 넣으세요 (.env.example 참고)")
    return key


def get(endpoint: str, params: dict, key: str) -> bytes:
    """주소·키는 오류 메시지에 넣지 않는다 (터미널 기록·채팅에 키가 남지 않게)."""
    url = f"{BASE}/{endpoint}?" + urllib.parse.urlencode({"crtfc_key": key, **params})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{endpoint} 호출 실패: HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"{endpoint} 호출 실패: {type(e).__name__}") from None


# ---------- 1. 고유번호 파일 ----------

def parse_corp_codes(zip_bytes: bytes) -> list[dict]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        root = ET.fromstring(z.read(z.namelist()[0]))
    return [{k: (item.findtext(k) or "").strip() for k in ("corp_code", "corp_name", "stock_code", "modify_date")}
            for item in root.iter("list")]


def corp_codes(key: str | None) -> list[dict]:
    path = RAW / "corpCode.zip"
    if not path.exists():
        if key is None:
            raise SystemExit("고유번호 파일이 없습니다 — 키를 넣고 다시 돌리세요")
        data = get("corpCode.xml", {}, key)
        if not zipfile.is_zipfile(io.BytesIO(data)):      # 오류면 압축이 아니라 상태 메시지가 온다
            raise SystemExit("고유번호 파일 대신 오류 응답을 받았습니다: " + data[:300].decode("utf-8", "replace"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    corps = parse_corp_codes(path.read_bytes())
    PROCESSED.mkdir(parents=True, exist_ok=True)
    with open(PROCESSED / "corp_list.json", "w", encoding="utf-8") as f:
        json.dump(corps, f, ensure_ascii=False)
    return corps


# ---------- 2. 감사의견 API ----------

def audit_opinion(corp_code: str, year: int, key: str) -> dict:
    path = RAW / "audit_opinion" / str(year) / f"{corp_code}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    data = json.loads(get("accnutAdtorNmNdAdtOpinion.json",
                          {"corp_code": corp_code, "bsns_year": str(year), "reprt_code": "11011"}, key))
    if data.get("status") not in STOP_STATUS:          # 한도·키 오류는 저장하지 않음 (다음에 다시 받게)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    time.sleep(0.2)                                     # 서버에 부담 주지 않게
    return data


def snippet(text: str, word: str = KEYWORD, width: int = 60) -> str:
    i = text.find(word)
    return re.sub(r"\s+", " ", text[max(0, i - width): i + len(word) + width])


def summarize_audit(results: dict[str, dict], names: dict[str, str]) -> dict:
    status = Counter(r.get("status") for r in results.values())
    ok = {c: r for c, r in results.items() if r.get("status") == "000"}
    filled = Counter()
    rows_per = Counter()
    hits = []
    for c, r in ok.items():
        rows = r.get("list", [])
        rows_per[len(rows)] += 1
        for f in AUDIT_FIELDS:
            if any((row.get(f) or "").strip() not in ("", "-") for row in rows):
                filled[f] += 1
        for row in rows:
            for f in ("emphs_matter", "adt_reprt_spcmnt_matter", "core_adt_matter"):
                t = row.get(f) or ""
                if KEYWORD in t:
                    hits.append({"corp_code": c, "corp_name": names.get(c, ""), "field": f, "row_year": row.get("bsns_year", ""),
                                 "opinion": row.get("adt_opinion", ""), "snippet": snippet(t)})
    return {"status": dict(status), "ok": len(ok), "rows_per_response": dict(rows_per),
            "field_filled": {f: filled[f] for f in AUDIT_FIELDS}, "keyword_hits": hits,
            "fields_seen": sorted({k for r in ok.values() for row in r.get("list", []) for k in row})}


# ---------- 3. KIND 상장폐지 목록 ----------

def read_kind(path: Path):
    """KIND 파일은 확장자만 xls 이고 내용은 HTML. 인코딩은 파일 안의 선언(charset=EUC-KR)을 따른다.
    (처음엔 utf-8 부터 시도했는데, 오류 없이 깨진 글자로 읽혀 열 이름을 못 찾았다 — 0단계에서 겪음)
    종목코드는 문자로 읽는다: 숫자로 읽으면 앞자리 0 이 사라진다."""
    import pandas as pd
    raw = path.read_bytes()
    m = re.search(rb"charset=([\w-]+)", raw[:2000], re.I)
    enc = m.group(1).decode() if m else "cp949"
    enc = "cp949" if enc.lower() in ("euc-kr", "euckr", "ks_c_5601-1987") else enc   # cp949 가 euc-kr 을 포함
    tables = pd.read_html(io.StringIO(raw.decode(enc, errors="replace")), converters={"종목코드": str})
    if not tables:
        raise SystemExit(f"{path.name} 를 표로 읽지 못했습니다")
    return tables[0]


def check_kind(corps: list[dict]) -> dict | None:
    files = sorted(RAW.glob("kind_delisted*"))
    if not files:
        print("\n[3] KIND 파일 없음 — KIND(kind.krx.co.kr) > 투자유의사항 > 기타사항 > 상장폐지현황에서 엑셀로 받아"
              f"\n    {RAW / 'kind_delisted.xls'} 로 저장한 뒤 다시 돌리세요 (받은 날짜·조건은 README 에 기록)")
        return None
    path = files[0]
    df = read_kind(path)
    code_col = next((c for c in df.columns if "코드" in str(c)), None)
    listed_codes = {c["stock_code"] for c in corps if c["stock_code"]}
    found = None
    if code_col is not None:
        codes = df[code_col].astype(str).str.extract(r"(\d+)")[0].dropna().str.zfill(6)
        found = {"kind_codes": int(codes.nunique()), "in_corp_file": int(codes.isin(listed_codes).sum())}
    return {"file": path.name, "rows": len(df), "columns": [str(c) for c in df.columns], "code_column": str(code_col),
            "match": found, "head": df.head(3).astype(str).to_dict("records")}


# ---------- 실행 ----------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024, help="사업연도 (기본 2024 — 금감원 재현 대상)")
    ap.add_argument("--sample", type=int, default=100, help="무작위로 볼 상장사 수")
    ap.add_argument("--name", action="append", default=[], help="직접 볼 회사 이름 (여러 번 가능)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--skip-audit", action="store_true", help="감사의견 API 는 부르지 않음")
    a = ap.parse_args(argv)

    key = load_key()
    corps = corp_codes(key)
    listed = [c for c in corps if c["stock_code"]]
    print(f"[1] 고유번호 파일: 전체 {len(corps):,}곳 · 종목코드 있는 곳 {len(listed):,}곳")
    summary = {"corp_total": len(corps), "corp_with_stock_code": len(listed)}

    if not a.skip_audit:
        by_name = {c["corp_name"]: c for c in listed}
        chosen = [by_name[n] for n in a.name if n in by_name]
        missing = [n for n in a.name if n not in by_name]
        if missing:
            print(f"    이름으로 못 찾은 회사 (정확한 공시 이름이 필요): {missing}")
        chosen += random.Random(a.seed).sample(listed, min(a.sample, len(listed)))
        results = {}
        for i, c in enumerate(chosen, 1):
            try:
                results[c["corp_code"]] = r = audit_opinion(c["corp_code"], a.year, key)
            except RuntimeError as e:
                print(f"    {c['corp_name']}: {e}")
                continue
            if r.get("status") in STOP_STATUS:
                print(f"    중단: 상태 {r.get('status')} {r.get('message', '')} (한도 또는 키 문제)")
                break
            if i % 20 == 0:
                print(f"    {i}/{len(chosen)}", flush=True)
        names = {c["corp_code"]: c["corp_name"] for c in chosen}
        s = summarize_audit(results, names)
        summary["audit"] = s
        print(f"\n[2] 감사의견 API ({a.year} 사업연도, {len(results)}곳 호출)")
        print(f"    상태: {s['status']}  (000 정상 · 013 자료 없음)")
        print(f"    응답 한 건의 행 수: {s['rows_per_response']}  (당기·전기 등이 함께 오는지)")
        print(f"    받은 필드: {s['fields_seen']}")
        print("    필드가 채워진 회사 수: " + " · ".join(f"{k} {v}/{s['ok']}" for k, v in s["field_filled"].items()))
        print(f"    '{KEYWORD}'이 들어간 행: {len(s['keyword_hits'])}건")
        for h in s["keyword_hits"][:15]:
            print(f"      - {h['corp_name']} [{h['row_year']}] {h['field']} · 의견 {h['opinion']}: …{h['snippet']}…")

    k = check_kind(corps)
    if k:
        summary["kind"] = k
        print(f"\n[3] KIND 파일 {k['file']}: {k['rows']}행 · 열 {k['columns']}")
        if k["match"]:
            m = k["match"]
            print(f"    폐지 종목코드 {m['kind_codes']}개 중 고유번호 파일에서 찾은 것 {m['in_corp_file']}개"
                  " → 많이 찾아지면 폐지 회사도 고유번호 파일에 남아 있다는 뜻")
        else:
            print("    종목코드 열을 찾지 못함 — 열 이름을 보고 코드를 고쳐야 함")

    PROCESSED.mkdir(parents=True, exist_ok=True)
    (PROCESSED / "source_check.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n요약 저장: {PROCESSED / 'source_check.json'} (저장소에 안 올라감)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
