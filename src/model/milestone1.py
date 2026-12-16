"""1단계 마일스톤: 금감원 수치(2024 적정+계중불 84곳 중 27곳 32.1% vs 미기재 1.4%) 재현 — 2×2 표.

    python src/model/milestone1.py            # 변형 기준별로 표를 모두 출력, data/processed/milestone1.csv 저장

정의
- 모집단: 2024 사업연도 결산 보고서 중 가장 먼저 낸 것(정정 제외)의 **당기 별도 감사의견이 적정**인 회사
- 계중불: (a) API 강조사항에 '계속기업' (b) 원문 표 '계속기업 관련 중요한 불확실성' 칸이 '예' (c) 둘 중 하나
- 이듬해 부실 = 2025 사업연도 당기 별도 감사의견이 비적정(한정·부적정·의견거절) 이거나, 부실 사유로 상장폐지
  폐지 기간은 두 가지로 계산: '2025년 달력 연도' / '2024 보고서 접수일부터 1년' (금감원 정의는 기사로 알 수 없음)
- 금감원 기준을 모르는 것(스팩·리츠 포함 여부, 12월 결산만인지)은 변형으로 모두 계산해 가장 가까운 것을 기록한다 — 맞추려고 고르는 게 아니라 차이를 설명하려고
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import PROCESSED, RAW, read_kind  # noqa: E402
from src.extract.gc_table import current_row, gc_flag  # noqa: E402

# 부실과 무관한 폐지 (KIND 폐지사유 문구) — 이 회사들은 '부실' 로 세지 않는다
NOT_DISTRESS = re.compile(r"합병|이전상장|기업인수목적|스팩|신청에 의한|존속기간|완전자회사|유가증권시장 상장|코스닥시장 상장|증권거래소 상장"
                          r"|증권투자회사법|해산 사유 발생|상장예비심사|지정자문인")
ADEQ = re.compile(r"^적정")
# 1-5: 거래소 공시 제목으로 '폐지 사유 발생' 사건을 고른다 (해소·제외·우려 공시는 뺌)
NEG_EVENT = re.compile(r"해소|제외|우려|미진행|해제 \(상장적격성")
EVENT_NARROW = re.compile(r"상장폐지 ?사유 ?발생|형식적상장폐지|상장폐지 결정|상장폐지에 따른 정리매매 개시|상장폐지 기준 해당")
EVENT_BROAD = re.compile(EVENT_NARROW.pattern + r"|상장적격성 ?실질심사 ?(대상 ?결정|대상 ?\(사유발생\)|사유 ?발생)|실질심사사유발생")


def events(year: int) -> pd.DataFrame:
    """그해 거래소 공시 중 폐지 사유 발생 사건 — 회사별 첫 날짜 (좁은·넓은 기준)."""
    p = next(PROCESSED.glob(f"exchange_{year}-01-01_{year}-12-31.csv"), None)
    if p is None:
        return pd.DataFrame(columns=["narrow", "broad"])
    df = pd.read_csv(p, dtype=str).fillna("")
    t = df.report_nm.str.replace(r"\s+", " ", regex=True)
    df = df[~t.str.contains(NEG_EVENT)]
    t = df.report_nm.str.replace(r"\s+", " ", regex=True)
    df["d"] = pd.to_datetime(df.rcept_dt)
    nar = df[t.str.contains(EVENT_NARROW)].groupby("corp_code").d.min()
    bro = df[t.str.contains(EVENT_BROAD.pattern.replace("(", "(?:"))].groupby("corp_code").d.min()
    return pd.DataFrame({"narrow": nar, "broad": bro})


def first_report(year: int) -> pd.DataFrame:
    df = pd.read_csv(PROCESSED / f"audit_{year}.csv", dtype=str).fillna("")
    cur = df[(df.pos == "당기") & df.stlm_dt.str.startswith(str(year))]
    first = cur.sort_values("rcept_no").groupby("corp_code").rcept_no.first()
    cur = cur[cur.rcept_no == cur.corp_code.map(first)]
    return cur[cur.basis.isin(["별도", "단일"])].drop_duplicates("corp_code")


def gc_from_table(year: int) -> dict[str, str]:
    p = PROCESSED / f"gc_table_{year}_v2.jsonl"
    if not p.exists():
        p = PROCESSED / f"gc_table_{year}.jsonl"
    out = {}
    if p.exists():
        for l in p.read_text(encoding="utf-8").splitlines():
            if not l.strip():
                continue
            d = json.loads(l)
            cur = current_row(d["rows"])          # 저장된 칸 글자로 다시 판정 (규칙을 고쳐도 다시 받을 필요 없음)
            out[d["corp_code"]] = gc_flag(cur["gc"]) if cur else ("열 없는 양식" if not d["rows"] else "줄 없음")
    return out


def build() -> pd.DataFrame:
    a = first_report(2024)
    a = a[a.opinion.str.match(ADEQ)].copy()
    a["gc_api"] = a.emphs.str.replace(r"\s+", "", regex=True).str.contains("계속기업")
    tbl = gc_from_table(2024)
    a["gc_table"] = a.corp_code.map(tbl).fillna("미수집")
    # '?' 칸을 사람이 확인한 결과 (reports/gc_review_<연도>.csv) — 감사보고서 첨부의 계중불 문장으로 확인한 것만 '예'
    rv = ROOT / "reports" / "gc_review_2024.csv"
    if rv.exists():
        review = pd.read_csv(rv, dtype=str).set_index("corp_name").decision
        hit = a.gc_table.eq("?") & a.corp_name.isin(review.index)
        a.loc[hit, "gc_table"] = a.loc[hit, "corp_name"].map(review).replace({"예": "예(확인)"})
    a["rdate"] = pd.to_datetime(a.rcept_no.str[:8])

    b = first_report(2025).set_index("corp_code")
    a["op25"] = a.corp_code.map(b.opinion).fillna("")
    a["bad_opinion"] = (a.op25 != "") & ~a.op25.str.match(ADEQ)

    k = read_kind(RAW / "kind_delisted.xls")
    k["code"] = k["종목코드"].astype(str).str.strip().str.zfill(6)
    k["d"] = pd.to_datetime(k["폐지일자"])
    k = k.sort_values("d").drop_duplicates("code", keep="last").set_index("code")
    a["delist_d"] = a.stock_code.map(k.d)
    a["delist_why"] = a.stock_code.map(k["폐지사유"]).fillna("")
    a["distress_delist"] = a.delist_d.notna() & ~a.delist_why.str.contains(NOT_DISTRESS)
    a["other_delist"] = a.delist_d.notna() & ~a.distress_delist
    a["dl_cal"] = a.distress_delist & (a.delist_d.dt.year == 2025)
    a["dl_1y"] = a.distress_delist & (a.delist_d > a.rdate) & (a.delist_d <= a.rdate + pd.DateOffset(years=1))
    ev = events(2025)
    a["ev_narrow"] = a.corp_code.map(ev.get("narrow", pd.Series(dtype="datetime64[ns]"))).notna()
    a["ev_broad"] = a.corp_code.map(ev.get("broad", pd.Series(dtype="datetime64[ns]"))).notna()
    a["spac"] = a.corp_name.str.contains("기업인수목적|스팩")
    a["reit"] = a.corp_name.str.contains("리츠|부동산투자회사|위탁관리")
    a["dec"] = a.stlm_dt.str.endswith("12-31")
    return a


def two_by_two(a: pd.DataFrame, gc: pd.Series, bad: pd.Series) -> str:
    g1, g0 = a[gc], a[~gc]
    b1, b0 = int(bad[gc].sum()), int(bad[~gc].sum())
    r1 = b1 / len(g1) if len(g1) else float("nan")
    r0 = b0 / len(g0) if len(g0) else float("nan")
    return f"계중불 {len(g1):>3}곳 중 부실 {b1:>3} ({r1:6.1%}) | 미기재 {len(g0):>5,}곳 중 {b0:>3} ({r0:5.1%})"


def main() -> int:
    a = build()
    miss = (a.gc_table == "미수집").sum()
    print(f"모집단: 2024 별도 적정 {len(a):,}곳 · 원문 계중불 열 미수집 {miss:,}곳" + (" (수집 중이면 숫자가 바뀜)" if miss else ""))
    print(f"원문 칸 판정: {a.gc_table.value_counts().to_dict()}")
    print("금감원 발표: 계중불  84곳 중 부실  27 ( 32.1%) | 미기재  ?곳 중 ? ( 1.4%)\n")
    gcs = {"(a) API 강조사항": a.gc_api, "(b) 원문 칸 '예'": a.gc_table.isin(["예", "예(확인)"]), "(c) 둘 중 하나": a.gc_api | a.gc_table.isin(["예", "예(확인)"]),
           "(d) (c)+'?'도 예": a.gc_api | a.gc_table.isin(["예", "예(확인)", "?"])}
    bads = {"비적정 or 폐지(2025년)": a.bad_opinion | a.dl_cal, "비적정 or 폐지(접수 후 1년)": a.bad_opinion | a.dl_1y,
            "+ 2025 폐지사유발생(좁게)": a.bad_opinion | a.dl_cal | a.ev_narrow,
            "+ 2025 폐지사유발생(넓게)": a.bad_opinion | a.dl_cal | a.ev_broad}
    subsets = {"전체": a.index == a.index, "스팩·리츠 제외": ~(a.spac | a.reit), "스팩·리츠 제외 + 12월 결산": ~(a.spac | a.reit) & a.dec}
    rows = []
    for sn, sm in subsets.items():
        print(f"■ {sn}")
        s = a[sm]
        for gn, g in gcs.items():
            for bn, b in bads.items():
                line = two_by_two(s, g[sm], b[sm])
                print(f"  {gn:<14} × {bn:<22} {line}")
                rows.append({"subset": sn, "gc": gn, "bad": bn, "gc_n": int(g[sm].sum()), "gc_bad": int((g & b)[sm].sum()),
                             "non_n": int((~g)[sm].sum()), "non_bad": int((~g & b)[sm].sum())})
    pd.DataFrame(rows).to_csv(PROCESSED / "milestone1.csv", index=False, encoding="utf-8-sig")
    a.drop(columns=["rdate"]).to_csv(PROCESSED / "milestone1_companies.csv", index=False, encoding="utf-8-sig")
    print(f"\n부실과 무관한 폐지로 뺀 회사(부실로 세지 않음): {int(a.other_delist.sum())}곳 · 원문 칸 '?'(사람 확인): {int((a.gc_table == '?').sum())}곳")
    return 0


if __name__ == "__main__":
    sys.exit(main())
