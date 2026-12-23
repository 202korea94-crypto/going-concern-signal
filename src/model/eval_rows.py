"""P0 (ROADMAP v2): 평가행 표 — 한 행 = 회사 × 평가 시점 t. 계중불은 정해진 순서로 한 번만 판정하고, 사건(Y)은 열로 나눈다.

    python src/model/eval_rows.py --year 2024     # 표 출력 + data/processed/eval_rows_2024.csv

정의 (ROADMAP v2 2절 '결정 사항')
- 평가일 eval_date = t년 사업보고서 **최초** 접수일 (정정보고서는 미래 정보라 쓰지 않음)
- 모집단 = 최초 보고서의 당기 별도(또는 단일) 감사의견이 적정. 제외 표시: 스팩 · 리츠 · 금융업 (행은 남기고 열로 표시)
- 계중불 판정 순서: ③ 감사보고서 첨부 문장 → ② 회사가 적은 칸(사람 확인 포함) → ① API 강조사항.
  어디서 정했는지를 gc_source 열에 남긴다. 회사 칸이 각주만 가리키고('?') 감사보고서 첨부도 없으면 '미확인' (미기재와 분리)
- 사건 Y (창 = 평가일 다음 날부터 12개월)
  y_opinion          t+1 최초 보고서의 당기 별도 감사의견이 비적정
  y_delist_confirmed 창 안에 부실 사유로 상장폐지 확정 (KIND)
  y_delist_event     창 안에 거래소 공시 '폐지 사유 발생'(좁게, 1-5 정의)
  y_any              셋 중 하나라도 1
  자료가 창 끝까지 없으면 0 이 아니라 빈 값(관찰 중) — censored 열로 표시
- milestone1.py(1단계 재현, 달력 연도 기준)는 그대로 둔다. 이 파일은 2단계 이후의 기본 정의
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, RAW, read_kind  # noqa: E402
from src.extract.gc_table import current_row, gc_flag, row_flag  # noqa: E402
from src.model.compare_sources import audit_source  # noqa: E402
from src.model.milestone1 import ADEQ, EVENT_NARROW, NEG_EVENT, NOT_DISTRESS, first_report  # noqa: E402

NAN = float("nan")
OPINION = re.compile(r"^(적정|한정|부적정|의견\s*거절)")      # 감사의견으로 읽을 수 있는 칸 (옛 기준, 비교용으로 남김)

# 감사의견 칸은 회사가 자유롭게 적는다 (2026-12-23, 2022·2023 사업연도에서 발견): '연결 : 적정 / 별도 : 적정' · '(연결)적정(별도)적정' ·
# '적 정' · 오타 '적장'·'작정'·'의겨거절' · 의견 문장 전체('…공정하게 표시하고 있습니다') · 감사인 이름 · '해당사항 없음'.
# 옛 기준(^적정)은 이런 칸을 '적정 아님'으로 봐서 ① t 모집단에서 빠지고 ② t+1 에서는 비적정(부실)로 셌다
# (2022 평가행: 미기재 쪽 t+1 비적정 44곳 중 적어도 15곳이 실제로는 적정). 2024 이후 칸은 정형화돼 영향 없음.
NONCLEAN = re.compile(r"의견\s*거절|의겨거절|거절|부적정|한정")
CLEAN = re.compile(r"적정|적장|작정|공정하게\s*표시하고|공정하게\s*표시하지\s*않은\s*사항\s*(이\s*)?(발견되지\s*아니함|없음)|^공정$")


def opinion_class(text: str) -> str:
    """감사의견 칸 → '적정' / '비적정' / '?'(읽을 수 없음 — 빈칸·감사인 이름·'해당사항 없음'·반기 검토 결론만 적힌 칸).
    비적정 낱말을 먼저 본다: 의견거절 문장에 '적정성' 같은 낱말이 섞여 나오기 때문."""
    t = re.sub(r"\s+", "", text or "")
    if not t:
        return "?"
    if NONCLEAN.search(t):
        return "?" if "검토" in t and "감사의견" not in t else "비적정"   # '반기검토의견거절' 처럼 연간 감사의견이 아닌 칸
    return "적정" if CLEAN.search(t) else "?"


# ---------- 판정 규칙 (데이터 없이 테스트할 수 있게 순수 함수로) ----------

def decide_gc(audit_sep: str, table: str, api: bool) -> tuple[str, str]:
    """계중불 (예 / 아니오 / 미확인)과 근거 출처.
    왜 이 순서인가: 2-3 에서 회사 칸은 '아니오'인데 감사보고서엔 계중불 문장이 있는 회사가 나왔다 (회사가 옮겨 적다 틀림).
    감사인이 직접 쓴 문장이 1순위, 회사 칸이 2순위. API 강조사항은 새 양식에서 계중불을 거의 안 담아서(1-3: 19곳) 마지막.
    회사 칸이 '?'(각주만 가리킴)인데 첨부도 없으면 API 의 '없음'을 믿지 않는다 — 2-1 에서 확인된 '?' 8곳이 모두 계중불이었음."""
    if audit_sep in ("예", "아니오"):
        return audit_sep, "감사보고서"
    if table in ("예", "예(확인)"):
        return "예", "회사 칸"
    if table == "아니오":
        return "아니오", "회사 칸"
    if api:
        return "예", "API 강조사항"
    if table == "?":
        return "미확인", "근거 없음"
    return "아니오", "API 강조사항"      # 열 없는 예전 양식·미수집: 계중불은 강조사항에 적혔던 시기


# 한국표준산업분류: 64 금융업 · 65 보험 및 연금업 · 66 금융 및 보험 관련 서비스업
FINANCE = re.compile(r"^6[456]")
HOLDING = re.compile(r"^64992")     # 지주회사 — 자회사 업종과 상관없이 이 코드 (2024: 55곳, 대부분 LG·SK·CJ 같은 비금융 지주)
# 2026-12-21 결정: 지주회사 코드 중 **금융지주만** 금융업으로 뺀다. 2024 의 금융지주 8곳은 이름에 '금융'이 있거나 신한지주
FIN_HOLDING = re.compile(r"금융|^신한지주$")


def is_financial(induty_code, corp_name: str = "") -> float:
    """1.0 / 0.0, 업종코드가 없으면 NaN (모르는 것을 '금융 아님'으로 두지 않는다).
    지주회사 코드(64992)는 금융지주일 때만 금융 — 일반 지주회사까지 빼면 금융업 제외의 목적(비율 뜻이 다른 회사 빼기)과 어긋남."""
    if not isinstance(induty_code, str) or not induty_code.strip():
        return NAN
    code = induty_code.strip()
    if HOLDING.match(code):
        return float(bool(FIN_HOLDING.search(corp_name or "")))
    return float(bool(FINANCE.match(code)))


def covered(ranges: list[tuple[date, date]], start: date, end: date) -> bool:
    """[start, end] 가 받은 자료 기간들의 합으로 빈틈없이 덮이는가 (거래소 공시는 기간별로 나눠 받음)."""
    cur = start
    for s, e in sorted(ranges):
        if s > cur:
            break
        if e >= cur:
            cur = e + timedelta(days=1)
        if cur > end:
            return True
    return cur > end


def any_of(*ys: float) -> float:
    """하나라도 1 이면 1, 아니고 하나라도 모름(NaN)이면 NaN, 모두 0 이면 0."""
    if any(y == 1 for y in ys):
        return 1.0
    if any(pd.isna(y) for y in ys):
        return NAN
    return 0.0


# ---------- 자료 읽기 ----------

def table_flags(year: int) -> dict[str, str]:
    """회사 칸 판정. v3 → v2 순서로 가장 최근 수집본을 쓴다 (milestone1 은 v2 고정이라 따로 둠)."""
    for name in (f"gc_table_{year}_v3.jsonl", f"gc_table_{year}_v2.jsonl", f"gc_table_{year}.jsonl"):
        p = PROCESSED / name
        if p.exists():
            break
    else:
        return {}
    out = {}
    for l in p.read_text(encoding="utf-8").splitlines():
        if l.strip():
            d = json.loads(l)
            cur = current_row(d["rows"])
            out[d["corp_code"]] = row_flag(cur, d["rows"])
    return out


def original_docs(year: int) -> pd.DataFrame:
    """P0 보완 2: 원본 보고서 문서에서 다시 읽은 회사 칸 · 감사보고서 판정 · 당기 별도 감사의견 (collect_gc_table --original)."""
    from src.extract.gc_table import is_gc_sentence
    p = PROCESSED / f"gc_table_{year}_orig.jsonl"
    rows = []
    if p.exists():
        for l in p.read_text(encoding="utf-8").splitlines():
            if not l.strip():
                continue
            d = json.loads(l)
            cur = current_row(d["rows"])
            sep = [x for x in d.get("audits", []) if x["kind"] == "별도"]
            rows.append({"corp_code": d["corp_code"], "rcept_no": d["rcept_no"],
                         "table": row_flag(cur, d["rows"]),
                         "audit": "첨부 없음" if not sep else ("예" if any(is_gc_sentence(t) for x in sep for t in x.get("sentences", [])) else "아니오"),
                         "opinion": re.sub(r"\s+", "", (cur or {}).get("opinion", ""))})   # '적 정' 같은 띄어쓰기
    return pd.DataFrame(rows, columns=["corp_code", "rcept_no", "table", "audit", "opinion"]).drop_duplicates("corp_code").set_index("corp_code")


TRANSFER = r"이전상장|유가증권시장\s*상장|코스닥시장\s*상장"


def exchange_events() -> tuple[pd.Series, list[tuple[date, date]]]:
    """받아 둔 거래소 공시 파일 전부 → 회사별 '폐지 사유 발생(좁게)' 날짜들과, 받은 기간 목록."""
    ranges, frames = [], []
    for p in PROCESSED.glob("exchange_*_*.csv"):
        m = re.match(r"exchange_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.csv", p.name)
        if not m:
            continue
        ranges.append((date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))))
        frames.append(pd.read_csv(p, dtype=str).fillna(""))
    if not frames:
        return pd.Series(dtype=object), ranges
    df = pd.concat(frames).drop_duplicates("rcept_no")
    t = df.report_nm.str.replace(r"\s+", " ", regex=True)
    df = df[t.str.contains(EVENT_NARROW) & ~t.str.contains(NEG_EVENT)]
    df["d"] = pd.to_datetime(df.rcept_dt).dt.date
    return df.groupby("corp_code").d.apply(sorted), ranges


def build(year: int) -> tuple[pd.DataFrame, dict]:
    miss = {}
    a = first_report(year)
    cls = a.opinion.map(opinion_class)
    miss["t 의견 칸을 읽을 수 없음(모집단 제외)"] = int(cls.eq("?").sum())
    miss["t 의견 칸 자유 기재를 적정으로 읽음"] = int((cls.eq("적정") & ~a.opinion.str.match(ADEQ)).sum())
    a = a[cls.eq("적정")].copy()
    a["eval_date"] = pd.to_datetime(a.rcept_no.str[:8]).dt.date
    # P0 보완: 감사의견 API 가 정정본만 준 회사는 공시검색으로 찾은 원본 접수일을 평가일로 (collect_filings.py)
    fp = PROCESSED / f"filings_{year}.csv"
    a["eval_from"] = "API"
    if fp.exists():
        f = pd.read_csv(fp, dtype=str).dropna(subset=["orig_rcept_no"]).set_index("corp_code")
        orig = a.corp_code.map(f.orig_rcept_no)
        use = orig.notna() & (orig < a.rcept_no)
        a.loc[use, "eval_date"] = pd.to_datetime(orig[use].str[:8]).dt.date
        a.loc[use, "eval_from"] = "원본(공시검색)"
        miss["원본 접수번호 못 찾음"] = int(orig.isna().sum())
    else:
        miss["원본 접수번호 못 찾음"] = len(a)
    # 원문 계중불 칸·감사보고서 문장은 아직 API 접수번호(정정본일 수 있음)의 문서에서 읽은 것 → 표시해 두고 따로 센다
    a["doc_from_amend"] = a.eval_from.ne("API")
    miss["평가일을 원본으로 바꾼 곳"] = int(a.doc_from_amend.sum())
    # 모집단(적정)도 원본 기준: API 의견은 정정본 것이라 '최초 의견거절 → 재감사 후 적정'인 회사가 적정으로 들어온다
    # (P0 보완 2: DMS · KC코트렐 · 큐에이드 · EDGC 의견거절, DH오토넥스 한정). 원본 문서 표에서 의견을 못 읽으면
    # 원본에 감사보고서 첨부도 없을 때 '평가일에 의견 확인 안 됨'으로 표시만 한다 (제일엠앤에스: 감사보고서 제출기한 연장)
    od0 = original_docs(year)
    moved = a.doc_from_amend & a.corp_code.isin(od0.index)
    op0 = a.corp_code.map(od0.opinion).fillna("")
    orig_bad = moved & op0.map(opinion_class).eq("비적정")
    miss["원본 의견이 비적정이라 모집단에서 뺀 곳"] = int(orig_bad.sum())
    a = a[~orig_bad].copy()
    op0 = op0[a.index]
    a["opinion_unverified"] = (a.doc_from_amend & a.corp_code.isin(od0.index) & op0.map(opinion_class).eq("?")
                               & a.corp_code.map(od0.audit).eq("첨부 없음"))
    miss["평가일에 감사의견 확인 안 됨(원본에 표·첨부 없음)"] = int(a.opinion_unverified.sum())
    a["eval_end"] = [d.replace(year=d.year + 1) if not (d.month == 2 and d.day == 29) else date(d.year + 1, 2, 28) for d in a.eval_date]

    # 제외 표시
    a["spac"] = a.corp_name.str.contains("기업인수목적|스팩")
    a["reit"] = a.corp_name.str.contains("리츠|부동산투자회사|위탁관리")
    a["dec"] = a.stlm_dt.str.endswith("12-31")
    cp = PROCESSED / "company.csv"
    comp = pd.read_csv(cp, dtype=str).set_index("corp_code") if cp.exists() else pd.DataFrame(columns=["induty_code"])
    a["induty_code"] = a.corp_code.map(comp.induty_code)
    a["financial"] = [is_financial(c, n) for c, n in zip(a.induty_code, a.corp_name)]
    a["holding"] = a.induty_code.fillna("").str.match(HOLDING)
    miss["업종코드 없음"] = int(a.financial.isna().sum())
    a["excluded"] = a.spac | a.reit | a.financial.eq(1.0)

    # 계중불: 세 근거 → 하나의 판정
    a["gc_api"] = a.emphs.str.replace(r"\s+", "", regex=True).str.contains("계속기업")
    tbl = table_flags(year)
    a["gc_table"] = a.corp_code.map(tbl).fillna("미수집")
    rv = ROOT / "reports" / f"gc_review_{year}.csv"
    if rv.exists():                                    # '?' 칸을 사람이 감사보고서로 확인한 결과
        review = pd.read_csv(rv, dtype=str).set_index("corp_name").decision
        hit = a.gc_table.eq("?") & a.corp_name.isin(review.index)
        a.loc[hit, "gc_table"] = a.loc[hit, "corp_name"].map(review).replace({"예": "예(확인)"})
    au = audit_source(year) if tbl else pd.DataFrame(columns=["audit_sep"])
    a["gc_audit"] = a.corp_code.map(au.audit_sep).fillna("미수집")
    od = original_docs(year)                           # 원본 문서로 다시 읽은 곳은 그 판정을 쓴다
    has = a.corp_code.isin(od.index) & a.doc_from_amend
    if has.any():
        a.loc[has, "gc_table"] = a.loc[has, "corp_code"].map(od.table)
        a.loc[has, "gc_audit"] = a.loc[has, "corp_code"].map(od.audit)
        a.loc[has, "doc_from_amend"] = False
    miss["문서가 아직 정정본"] = int(a.doc_from_amend.sum())
    dec = [decide_gc(s, t, g) for s, t, g in zip(a.gc_audit, a.gc_table, a.gc_api)]
    a["gc"] = [d[0] for d in dec]
    a["gc_source"] = [d[1] for d in dec]
    # 사람이 감사보고서 원문으로 확인한 결과가 마지막 판정 (2026-12-22: 인트로메딕 2023 — 강조사항 문단 안에
    # '계속기업 관련 중요한 불확실성' 소제목이 있어 문장 규칙으로는 아니오였지만 원문 대조로 예)
    if rv.exists():
        human = a.corp_name.map(review).fillna("")
        fix = human.isin(["예", "아니오"]) & human.ne(a.gc)
        miss["사람 확인으로 바뀐 판정"] = int(fix.sum())
        a.loc[fix, "gc"] = human[fix]
        a.loc[fix, "gc_source"] = "사람 확인"
    other = a.gc_table.isin(["예", "예(확인)"]) | a.gc_api
    a["gc_conflict"] = a.gc_audit.isin(["예", "아니오"]) & (a.gc_audit.eq("예") != other)   # 감사보고서와 회사 칸·API 가 다름
    miss["회사 칸 미수집"] = int(a.gc_table.eq("미수집").sum())
    miss["감사보고서 첨부 없음·미수집"] = int((~a.gc_audit.isin(["예", "아니오"])).sum())

    # Y1: t+1 최초 보고서 감사의견
    nxt = PROCESSED / f"audit_{year + 1}.csv"
    if nxt.exists():
        b = first_report(year + 1).set_index("corp_code")
        op = a.corp_code.map(b.opinion).fillna("")
        # t+1 도 '최초' 공시 의견: API 가 정정본(재감사 후 적정 등)을 줬거나 의견 칸이 비었으면 원본 문서 표의 의견으로 (P0 보완 2)
        a["op_from"] = "API"
        fp = PROCESSED / f"filings_{year + 1}.csv"
        if fp.exists():
            f = pd.read_csv(fp, dtype=str).dropna(subset=["orig_rcept_no"]).set_index("corp_code")
            amended = a.corp_code.map(f.orig_rcept_no).ne(a.corp_code.map(b.rcept_no)) & a.corp_code.isin(b.index) & a.corp_code.isin(f.index)
            od2 = original_docs(year + 1)
            # 원본 문서 표에서 의견을 못 읽은 곳('-'·빈칸, P0 보완 2 실행에서 약 90곳)은 덮어쓰지 않는다 — 모르는 것을 빈칸으로 만들지 않게
            doc_op = a.corp_code.map(od2.opinion).fillna("")
            doc_ok = doc_op.map(opinion_class).ne("?")
            use = a.corp_code.isin(od2.index) & (amended | op.eq("")) & doc_ok
            op = op.where(~use, doc_op)
            a.loc[use, "op_from"] = "원본 문서"
            a.loc[amended & ~use, "op_from"] = "API(정정본)"
            miss["t+1 의견이 정정본 그대로"] = int((amended & ~use).sum())
            miss["t+1 원본 문서에서 의견 못 읽음"] = int((a.corp_code.isin(od2.index) & (amended | op.eq("")) & ~doc_ok).sum())
        a["op_next"] = op
        oc = op.map(opinion_class)
        # 읽을 수 없는 칸은 부실로 세지 않고 '모름'(관찰 중과 같이 표본에서 뺌) — 옛 기준은 비적정으로 셌다
        a["y_opinion"] = [NAN if c == "?" else float(c == "비적정") for c in oc]
        miss["t+1 의견 칸을 읽을 수 없음(모름)"] = int((oc.eq("?") & op.ne("")).sum())
        miss["t+1 의견 칸 자유 기재를 적정으로 읽음"] = int((oc.eq("적정") & ~op.str.match(ADEQ)).sum())
    else:
        a["op_next"], a["op_from"], a["y_opinion"] = "", "", NAN
    miss["t+1 감사의견 없음"] = int(a.y_opinion.isna().sum())

    # Y2: 부실 폐지 확정 (KIND). KIND 파일의 마지막 폐지일을 '자료 끝'으로 본다 (가정: 받은 날 직전까지 빠짐없음)
    k = read_kind(RAW / "kind_delisted.xls")
    k["code"] = k["종목코드"].astype(str).str.strip().str.zfill(6)
    k["d"] = pd.to_datetime(k["폐지일자"]).dt.date
    kind_end = max(k.d)
    # 이전상장(코넥스→코스닥, 코스닥→유가증권)은 다른 시장으로 옮긴 것이라 폐지가 아니다 (2026-12-22 결정).
    # 지우지 않으면 회사별 '마지막 폐지'가 이전상장 줄로 덮여 진짜 폐지를 놓치거나, 평가일 전 폐지로 잘못 보인다
    k = k[~k["폐지사유"].astype(str).str.contains(TRANSFER)]
    k = k.sort_values("d").drop_duplicates("code", keep="last").set_index("code")
    dl_d = a.stock_code.map(k.d)
    why = a.stock_code.map(k["폐지사유"]).fillna("")
    distress = ~why.str.contains(NOT_DISTRESS)
    in_win = [isinstance(d, date) and s < d <= e for d, s, e in zip(dl_d, a.eval_date, a.eval_end)]
    a["delist_date"], a["delist_why"] = dl_d, why
    # 평가일에 이미 상장사가 아닌 회사는 모집단이 아니다 (2026-12-22 결정: 표본 제외. 2023 22곳 · 2024 18곳 중 이전상장 뺀 나머지)
    a["delisted_before_eval"] = [isinstance(d, date) and d <= s for d, s in zip(dl_d, a.eval_date)]
    a["excluded"] = a.excluded | a.delisted_before_eval
    miss["평가일 전 폐지(표본 제외)"] = int((a.delisted_before_eval & ~(a.spac | a.reit | a.financial.eq(1.0))).sum())
    a["y_delist_confirmed"] = [float(w and ds) if e <= kind_end else (1.0 if w and ds else NAN)
                               for w, ds, e in zip(in_win, distress, a.eval_end)]
    a["nondistress_delist"] = [w and not ds for w, ds in zip(in_win, distress)]

    # Y3: 폐지 사유 발생 (거래소 공시, 좁게)
    ev, ranges = exchange_events()
    ys = []
    for c, s, e in zip(a.corp_code, a.eval_date, a.eval_end):
        hit = any(s < d <= e for d in ev.get(c, []))
        ys.append(1.0 if hit else (0.0 if covered(ranges, s, e) else NAN))
    a["y_delist_event"] = ys
    miss["거래소 공시 기간 부족(관찰 중)"] = int(pd.isna(a.y_delist_event).sum())

    a["y_any"] = [any_of(*t) for t in zip(a.y_opinion, a.y_delist_confirmed, a.y_delist_event)]
    a["y_confirmed"] = [any_of(*t) for t in zip(a.y_opinion, a.y_delist_confirmed)]   # 1단계의 '확정만' 정의에 해당
    a["censored"] = a.y_any.isna()
    return a, miss


def pair(s: pd.DataFrame, y: str, gc_set: tuple[str, ...]) -> str:
    """같은 행·같은 정의의 두 숫자를 한 줄에 (비율을 다른 정의와 섞어 쓰지 않으려고)."""
    obs = s[s[y].notna()]
    g, n = obs[obs.gc.isin(gc_set)], obs[~obs.gc.isin(gc_set)]
    r = lambda x: f"{int(x[y].sum())}/{len(x)} ({x[y].mean():.1%})" if len(x) else "0/0"
    return f"계중불 {r(g):<18} | 미기재 {r(n):<20} | 관찰 중 제외 {len(s) - len(obs)}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    a_ = ap.parse_args(argv)
    a, miss = build(a_.year)
    s = a[~a.excluded]
    print(f"{a_.year} 별도 적정 {len(a):,}곳 → 제외 스팩 {int(a.spac.sum())} · 리츠 {int(a.reit.sum())} · 금융업 {int(a.financial.eq(1).sum())}"
          f" (그중 금융지주 {int((a.holding & a.financial.eq(1)).sum())}, 표본에 남긴 일반 지주회사 {int((a.holding & a.financial.eq(0)).sum())})"
          f" · 평가일 전 폐지 {miss['평가일 전 폐지(표본 제외)']} → 표본 {len(s):,}곳")
    print("빠진 것:", miss)
    print(f"\n계중불 판정 (표본): {s.gc.value_counts().to_dict()}")
    print(pd.crosstab(s.gc_source, s.gc).to_string())
    cf = s[s.gc_conflict]
    print(f"감사보고서와 회사 칸·API 가 다른 곳 {len(cf)}: {[(r.corp_name, r.gc_audit, r.gc_table) for r in cf.itertuples()][:30]}")
    print(f"미확인: {s[s.gc == '미확인'].corp_name.tolist()}")
    print(f"창 안의 비부실 폐지(부실로 세지 않음): {int(s.nondistress_delist.sum())}곳")

    print("\n■ 2×2 (같은 줄의 두 숫자만 한 쌍으로 쓸 것)")
    for yname, y in (("확정만 (비적정 or 부실 폐지)", "y_confirmed"), ("+ 폐지 사유 발생(좁게)", "y_any")):
        print(f"  {yname}")
        print(f"    미확인 빼고      {pair(s[s.gc != '미확인'], y, ('예',))}")
        print(f"    미확인 = 계중불  {pair(s, y, ('예', '미확인'))}")
        print(f"    미확인 = 미기재  {pair(s, y, ('예',))}")
    for c in ("y_opinion", "y_delist_confirmed", "y_delist_event"):
        print(f"  {c}: 1 = {int((s[c] == 1).sum())} · 0 = {int((s[c] == 0).sum())} · 관찰 중 {int(s[c].isna().sum())}")

    cols = ["corp_code", "corp_name", "stock_code", "rcept_no", "stlm_dt", "eval_date", "eval_from", "doc_from_amend", "eval_end",
            "opinion_unverified", "spac", "reit", "dec", "induty_code", "financial", "holding", "delisted_before_eval", "excluded",
            "gc", "gc_source", "gc_audit", "gc_table", "gc_api", "gc_conflict",
            "op_next", "op_from", "delist_date", "delist_why", "nondistress_delist",
            "y_opinion", "y_delist_confirmed", "y_delist_event", "y_confirmed", "y_any", "censored"]
    out = PROCESSED / f"eval_rows_{a_.year}.csv"
    a[cols].to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\n저장: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
