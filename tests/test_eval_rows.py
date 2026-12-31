"""P0 평가행 표: 계중불 판정 순서 · 사건 열 · 관찰 중 처리를 가짜 자료로 확인 (API·실데이터 없이)."""
import json
import math
from datetime import date

import pandas as pd
import pytest

from src.model import compare_sources, eval_rows, milestone1
from src.model.eval_rows import any_of, covered, decide_gc, is_financial


# ---------- 판정 규칙 ----------

def test_audit_report_wins_over_company_cell():
    assert decide_gc("예", "아니오", False) == ("예", "감사보고서")        # 회사 칸 오기재 (2-3 발견 1)
    assert decide_gc("아니오", "예", True) == ("아니오", "감사보고서")      # 우양 같은 반대 방향


def test_fallback_order_company_cell_then_api():
    assert decide_gc("첨부 없음", "예(확인)", False) == ("예", "회사 칸")
    assert decide_gc("첨부 없음", "아니오", True) == ("아니오", "회사 칸")
    assert decide_gc("미수집", "열 없는 양식", True) == ("예", "API 강조사항")
    assert decide_gc("미수집", "열 없는 양식", False) == ("아니오", "API 강조사항")


def test_footnote_only_without_attachment_is_unknown_not_no():
    assert decide_gc("첨부 없음", "?", False) == ("미확인", "근거 없음")
    assert decide_gc("첨부 없음", "?", True) == ("예", "API 강조사항")


def test_financial_by_ksic_and_unknown_stays_unknown():
    assert is_financial("64110") == 1.0 and is_financial("651") == 1.0 and is_financial("66199") == 1.0
    assert is_financial("264") == 0.0          # 앞자리만 본다 — 중간의 64 는 금융 아님
    assert math.isnan(is_financial("")) and math.isnan(is_financial(None))


def test_holding_code_only_financial_holdings_are_financial():
    assert is_financial("64992", "KB금융") == 1.0 and is_financial("64992", "신한지주") == 1.0
    assert is_financial("64992", "LG") == 0.0 and is_financial("64992", "세아제강지주") == 0.0


def test_covered_needs_no_gap():
    q = [(date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), date(2026, 6, 30))]
    assert covered(q, date(2025, 3, 20), date(2026, 3, 20))
    assert not covered(q, date(2025, 3, 20), date(2026, 7, 1))
    assert not covered(q[:1], date(2025, 3, 20), date(2026, 3, 20))
    assert not covered([], date(2025, 3, 20), date(2026, 3, 20))


def test_any_of_unknown_is_not_zero():
    assert any_of(0.0, 1.0, float("nan")) == 1.0
    assert math.isnan(any_of(0.0, float("nan")))
    assert any_of(0.0, 0.0) == 0.0


# ---------- 가짜 자료로 전체 실행 ----------

def _audit_rows(year, rows):
    return [{"corp_code": c, "corp_name": n, "stock_code": s, "pos": "당기", "basis": "별도", "rcept_no": f"{rd}000001",
             "stlm_dt": f"{year}-12-31", "opinion": op, "emphs": em} for c, n, s, rd, op, em in rows]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    proc, raw = tmp_path / "processed", tmp_path / "raw"
    proc.mkdir(), raw.mkdir(), (tmp_path / "reports").mkdir()
    for m in (eval_rows, milestone1, compare_sources):
        monkeypatch.setattr(m, "PROCESSED", proc)
    monkeypatch.setattr(eval_rows, "RAW", raw)
    monkeypatch.setattr(eval_rows, "ROOT", tmp_path)
    corps = [  # 코드, 이름, 종목코드, 2024 접수일, 의견, 강조사항
        ("A", "가회사", "000001", "20250320", "적정", "-"),         # 감사보고서 계중불, 회사 칸 아니오 → 예. 이듬해 의견거절
        ("B", "나회사", "000002", "20250320", "적정", "-"),         # 계중불 아님, 사건 없음
        ("C", "다회사", "000003", "20250320", "적정", "-"),         # 각주만 + 첨부 없음 → 미확인. 폐지 사유 발생
        ("D", "라은행", "000004", "20250320", "적정", "-"),         # 금융업 → 제외
        ("E", "마회사", "000005", "20250320", "적정", "-"),         # 부실 폐지 확정 (t+1 보고서 없음)
        ("F", "바회사", "000006", "20250320", "한정", "-"),         # 모집단 아님
        ("G", "사회사", "000007", "20250320", "적정", "-"),         # 평가일 전에 이미 폐지(완전자회사 편입) → 표본 제외
    ]
    pd.DataFrame(_audit_rows(2024, corps)).to_csv(proc / "audit_2024.csv", index=False)
    nxt = [("A", "가회사", "000001", "20260320", "의견거절", ""), ("B", "나회사", "000002", "20260320", "적정", ""),
           ("C", "다회사", "000003", "20260320", "적정", ""), ("D", "라은행", "000004", "20260320", "적정", ""),
           ("G", "사회사", "000007", "20260320", "적정", "")]
    pd.DataFrame(_audit_rows(2025, nxt)).to_csv(proc / "audit_2025.csv", index=False)
    tbl = {"A": "해당사항 없음", "B": "-", "C": "주1)", "D": "-", "E": "-", "G": "-"}
    aud = {"A": [{"kind": "별도", "sentences": ["…계속기업으로서의 존속능력에 유의적 의문을 제기할 만한 중요한 불확실성이 존재함을 나타냅니다."], "snippet": ""}],
           "B": [{"kind": "별도", "sentences": [], "snippet": ""}], "C": [], "D": [{"kind": "별도", "sentences": [], "snippet": ""}],
           "E": [{"kind": "별도", "sentences": [], "snippet": ""}], "G": [{"kind": "별도", "sentences": [], "snippet": ""}]}
    with open(proc / "gc_table_2024_v3.jsonl", "w", encoding="utf-8") as f:
        for c, cell in tbl.items():
            f.write(json.dumps({"corp_code": c, "rcept_no": "x", "rows": [{"pos": "당기", "kind": "감사보고서", "gc": cell}],
                                "audits": aud[c]}, ensure_ascii=False) + "\n")
    pd.DataFrame({"corp_code": list("ABCDEG"), "induty_code": ["264", "264", "", "64110", "264", "264"]}).to_csv(proc / "company.csv", index=False)
    pd.DataFrame({"rcept_no": ["1", "2"], "corp_code": ["C", "B"], "rcept_dt": ["20250801", "20250801"],
                  "report_nm": ["주권매매거래정지(상장폐지 사유 발생)", "상장폐지 사유 발생 해소"]}).to_csv(proc / "exchange_2025-01-01_2025-12-31.csv", index=False)
    pd.DataFrame({"rcept_no": ["3"], "corp_code": ["B"], "rcept_dt": ["20260105"], "report_nm": ["기타"]}).to_csv(
        proc / "exchange_2026-01-01_2026-06-30.csv", index=False)
    html = ("<html><head><meta http-equiv=Content-Type content='text/html; charset=utf-8'></head><body><table><tr><th>종목코드</th><th>폐지일자</th><th>폐지사유</th></tr>"
            "<tr><td>000005</td><td>2025-10-01</td><td>감사의견 거절</td></tr>"
            "<tr><td>000002</td><td>2025-06-01</td><td>유가증권시장 상장</td></tr>"           # 이전상장 → 폐지 아님
            "<tr><td>000007</td><td>2025-02-01</td><td>타법인의 완전자회사로 편입</td></tr>"
            "<tr><td>009999</td><td>2026-12-01</td><td>신청에 의한 상장폐지</td></tr></table></body></html>")
    (raw / "kind_delisted.xls").write_text(html, encoding="utf-8")
    return proc


def test_build_end_to_end(fake):
    a, miss = eval_rows.build(2024)
    r = a.set_index("corp_code")
    assert "F" not in r.index                                         # 적정만
    assert (r.loc["A", "gc"], r.loc["A", "gc_source"], bool(r.loc["A", "gc_conflict"])) == ("예", "감사보고서", True)   # 회사 칸과 다름
    assert r.loc["A", "y_opinion"] == 1 and r.loc["A", "y_any"] == 1
    assert (r.loc["B", "gc"], r.loc["B", "y_any"]) == ("아니오", 0)     # '해소' 공시는 사건 아님
    assert r.loc["C", "gc"] == "미확인" and r.loc["C", "y_delist_event"] == 1
    assert bool(r.loc["D", "excluded"]) and not bool(r.loc["B", "excluded"])
    assert math.isnan(r.loc["C", "financial"]) and miss["업종코드 없음"] == 1
    assert r.loc["E", "y_delist_confirmed"] == 1 and math.isnan(r.loc["E", "y_opinion"]) and r.loc["E", "y_any"] == 1
    assert miss["t+1 감사의견 없음"] == 1 and miss["거래소 공시 기간 부족(관찰 중)"] == 0
    assert pd.isna(r.loc["B", "delist_date"]) and not bool(r.loc["B", "nondistress_delist"])     # 이전상장 무시
    assert bool(r.loc["G", "delisted_before_eval"]) and bool(r.loc["G", "excluded"]) and miss["평가일 전 폐지(표본 제외)"] == 1


def test_missing_exchange_period_means_censored(fake):
    (fake / "exchange_2026-01-01_2026-06-30.csv").unlink()            # 창(2025-03-20 ~ 2026-03-20)을 다 못 덮음
    a, miss = eval_rows.build(2024)
    r = a.set_index("corp_code")
    assert math.isnan(r.loc["B", "y_delist_event"]) and bool(r.loc["B", "censored"])
    assert r.loc["C", "y_delist_event"] == 1 and not bool(r.loc["C", "censored"])   # 사건이 이미 보이면 1
    assert miss["거래소 공시 기간 부족(관찰 중)"] == 5


def test_original_filing_is_earliest_of_same_period():
    from src.collect.collect_filings import original_of
    items = [{"rcept_no": "20250814000001", "rcept_dt": "20250814", "report_nm": "[기재정정]사업보고서 (2024.12)"},
             {"rcept_no": "20250320000009", "rcept_dt": "20250320", "report_nm": "사업보고서 (2024.12)"},
             {"rcept_no": "20240320000001", "rcept_dt": "20240320", "report_nm": "사업보고서 (2023.12)"}]
    o = original_of(items, "2024.12")
    assert o["orig_rcept_no"] == "20250320000009" and not o["orig_is_amend"] and o["n_versions"] == 2
    assert original_of(items, "2022.12") is None


def test_eval_date_moves_to_original_filing(fake):
    pd.DataFrame({"corp_code": ["B"], "orig_rcept_no": ["20250310000001"]}).to_csv(fake / "filings_2024.csv", index=False)
    a, miss = eval_rows.build(2024)
    r = a.set_index("corp_code")
    assert r.loc["B", "eval_date"] == date(2025, 3, 10) and r.loc["B", "eval_from"] == "원본(공시검색)"
    assert r.loc["B", "eval_end"] == date(2026, 3, 10) and bool(r.loc["B", "doc_from_amend"])
    assert r.loc["A", "eval_from"] == "API" and miss["원본 접수번호 못 찾음"] == 5


def test_original_document_overrides_amended_judgment_and_next_opinion(fake):
    # B: 평가일을 원본으로 옮긴 회사 → 원본 문서엔 계중불 문장이 있음
    pd.DataFrame({"corp_code": ["B"], "orig_rcept_no": ["20250310000001"]}).to_csv(fake / "filings_2024.csv", index=False)
    gc = "…계속기업으로서의 존속능력에 유의적 의문을 제기할 만한 중요한 불확실성이 존재함을 나타냅니다."
    with open(fake / "gc_table_2024_orig.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"corp_code": "B", "rcept_no": "20250310000001", "rows": [{"pos": "당기", "kind": "감사보고서", "gc": "-", "opinion": "적정"}],
                            "audits": [{"kind": "별도", "sentences": [gc]}]}, ensure_ascii=False) + "\n")
    # 2025: A 는 API 가 재감사 후 정정본(의견거절 → ?)을 줬다고 치고, 원본 문서 의견은 '한정' / C 는 API 의견 빈칸 → 원본 문서 '적정'
    pd.DataFrame({"corp_code": ["A", "C", "B"], "orig_rcept_no": ["20260301000001", "20260320000001", "20260301000002"]}).to_csv(fake / "filings_2025.csv", index=False)
    au = pd.read_csv(fake / "audit_2025.csv", dtype=str)
    au.loc[au.corp_code == "C", "opinion"] = ""
    au.to_csv(fake / "audit_2025.csv", index=False)
    with open(fake / "gc_table_2025_orig.jsonl", "w", encoding="utf-8") as f:
        for c, rno, op in (("A", "20260301000001", "한정"), ("C", "20260320000001", "적정"), ("B", "20260301000002", "-")):
            f.write(json.dumps({"corp_code": c, "rcept_no": rno, "rows": [{"pos": "당기", "kind": "감사보고서", "gc": "-", "opinion": op}],
                                "audits": []}, ensure_ascii=False) + "\n")
    a, miss = eval_rows.build(2024)
    r = a.set_index("corp_code")
    assert (r.loc["B", "gc"], r.loc["B", "gc_source"], bool(r.loc["B", "doc_from_amend"])) == ("예", "감사보고서", False)
    assert (r.loc["A", "op_next"], r.loc["A", "op_from"], r.loc["A", "y_opinion"]) == ("한정", "원본 문서", 1.0)
    assert (r.loc["C", "op_next"], r.loc["C", "op_from"], r.loc["C", "y_opinion"]) == ("적정", "원본 문서", 0.0)
    assert miss["문서가 아직 정정본"] == 0
    assert (r.loc["B", "op_next"], r.loc["B", "op_from"]) == ("적정", "API(정정본)")   # 원본 칸 '-' 는 덮어쓰지 않음
    assert miss["t+1 원본 문서에서 의견 못 읽음"] == 1


def test_population_uses_original_opinion(fake):
    # B: API(정정본)는 적정인데 원본 문서는 의견거절 → 모집단에서 뺌 / E: 원본에 표·첨부 없음 → 의견 확인 안 됨 표시
    pd.DataFrame({"corp_code": ["B", "E"], "orig_rcept_no": ["20250310000001", "20250310000002"]}).to_csv(fake / "filings_2024.csv", index=False)
    with open(fake / "gc_table_2024_orig.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"corp_code": "B", "rcept_no": "20250310000001", "rows": [{"pos": "당기", "kind": "감사보고서", "gc": "-", "opinion": "의견거절"}],
                            "audits": [{"kind": "별도", "sentences": []}]}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"corp_code": "E", "rcept_no": "20250310000002", "rows": [], "audits": []}, ensure_ascii=False) + "\n")
    a, miss = eval_rows.build(2024)
    r = a.set_index("corp_code")
    assert "B" not in r.index and miss["원본 의견이 비적정이라 모집단에서 뺀 곳"] == 1
    assert bool(r.loc["E", "opinion_unverified"]) and not bool(r.loc["A", "opinion_unverified"])


def test_opinion_class_free_text():
    # 2022·2023 사업연도 감사의견 칸의 자유 기재 (옛 기준 ^적정 은 모두 '비적정'으로 셌다)
    from src.model.eval_rows import opinion_class as c
    for t in ["적정", "연결 : 적정\n별도 : 적정", "(연결)적정\n(별도)적정", "적  정", "적장", "작정", "의견적정",
              "[적정]\n한국채택국제회계기준에 따라 중요성의 관점에서 공정하게 표시하고 있음", "공정"]:
        assert c(t) == "적정", t
    for t in ["의견거절", "의겨거절", "거절", "한정(*)", "부적정", "감사범위제한으로인한한정",
              "(별도)의견거절 … 거래의정당성, 취득금액및손상차손금액의적정성등에대하여 …"]:
        assert c(t) == "비적정", t
    for t in ["", "해당사항없음", "이촌회계법인", "(*1)", "예외사항없음", "(*1,*2)\n반기검토의견거절",
              "한국채택국제회계기준에 위배되어\n작성되었다는 점이 발견되지 아니함"]:
        assert c(t) == "?", t


def test_original_filing_skips_deadline_extension_notice():
    # 2026-12-31: '사업보고서제출기한연장신고서' 가 원본으로 골라져 평가일이 앞당겨지고 감사의견 표도 없었다
    from src.collect.collect_filings import original_of
    items = [{"rcept_no": "20230331000100", "rcept_dt": "20230331", "report_nm": "사업보고서제출기한연장신고서 (2022.12)"},
             {"rcept_no": "20230407000200", "rcept_dt": "20230407", "report_nm": "사업보고서 (2022.12)"}]
    o = original_of(items, "2022.12")
    assert o["orig_rcept_no"] == "20230407000200" and o["n_versions"] == 1
    assert original_of(items[:1], "2022.12") is None
