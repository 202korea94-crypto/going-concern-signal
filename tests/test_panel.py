"""P1 staging · 품질 관문을 가짜 응답으로 확인 (API 없이)."""
import json
import math

import pandas as pd

from src.panel import fs_report, staging
from src.panel.staging import parse_amount


def test_parse_amount_keeps_dash_blank_zero_apart():
    assert parse_amount("1,234") == (1234.0, "값") and parse_amount("-1,234") == (-1234.0, "값")
    assert parse_amount("(500)") == (-500.0, "값") and parse_amount("0") == (0.0, "값")
    for v, k in (("-", "대시"), ("", "빈칸"), (None, "빈칸"), ("abc", "형식 오류")):
        x, kind = parse_amount(v)
        assert math.isnan(x) and kind == k


def _resp(assets, liab, eq, extra=()):
    items = [{"rcept_no": "20250320000001", "sj_div": "BS", "account_id": i, "account_nm": n, "thstrm_amount": v}
             for i, n, v in (("ifrs-full_Assets", "자산총계", assets), ("ifrs-full_Liabilities", "부채총계", liab),
                             ("ifrs-full_Equity", "자본총계", eq), *extra)]
    return {"status": "000", "list": items}


def test_build_and_balance_gate(tmp_path, monkeypatch):
    raw = tmp_path / "raw" / "fs" / "2024"
    raw.mkdir(parents=True)
    monkeypatch.setattr(staging, "RAW", tmp_path / "raw")
    (raw / "A.json").write_text(json.dumps(_resp("1,000", "600", "400", [("dart_ShortTermBorrowings", "단기차입금", "-")])), encoding="utf-8")
    (raw / "B.json").write_text(json.dumps(_resp("1,000", "600", "300")), encoding="utf-8")       # 100 차이
    (raw / "C.json").write_text(json.dumps(_resp("1,000", "", "400")), encoding="utf-8")          # 부채총계 빈칸
    (raw / "D.json").write_text(json.dumps({"status": "013", "message": "조회된 데이타가 없습니다."}), encoding="utf-8")
    df, st = staging.build(2024)
    assert st.to_dict() == {"A": "000", "B": "000", "C": "000", "D": "013"}
    assert df[df.account_id == "dart_ShortTermBorrowings"].cur_kind.tolist() == ["대시"]   # 0 으로 채우지 않음
    q = fs_report.balance_check(df)
    assert q.gate.to_dict() == {"A": "통과", "B": "대차 불일치", "C": "총계 결측"}
    fr = fs_report.account_freq(df)
    assert fr[fr.account_id == "ifrs-full_Assets"].companies.item() == 3


def test_panel_rules(tmp_path, monkeypatch):
    from src.panel import build_panel
    proc = tmp_path
    monkeypatch.setattr(build_panel, "PROCESSED", proc)
    rows = [  # corp, sj, id, name, ord, cur
        ("A", "BS", "ifrs-full_ShorttermBorrowings", "단기차입금", "1", 100.0),
        ("A", "BS", "ifrs-full_ShorttermBorrowings", "단기차입금(하위)", "2", 40.0),        # 같은 id 하위 줄 → 안 셈
        ("A", "BS", "ifrs-full_TradeAndOtherCurrentReceivables", "매출채권및기타채권", "3", 50.0),
        ("A", "BS", "ifrs-full_CurrentTradeReceivables", "매출채권", "4", 30.0),          # first → 묶음 하나만
        ("A", "IS", "dart_OperatingIncomeLoss", "영업이익", "1", -5.0),
        ("A", "CIS", "dart_OperatingIncomeLoss", "영업이익", "1", 999.0),                 # IS 가 있으면 CIS 무시
        ("B", "BS", "ifrs-full_Assets", "자산총계", "1", 10.0),                            # 차입 이름 없음 → 무차입 0
        ("B", "CIS", "dart_OperatingIncomeLoss", "영업이익", "1", 7.0),
        ("C", "BS", "-표준계정코드 미사용-", "사채및차입금", "1", 80.0),                    # 이름만 있음 → 미확인
        ("D", "BS", "-표준계정코드 미사용-", "전환사채", "1", 80.0),                       # 전환사채는 차입 이름으로 안 봄
        ("E", "BS", "-표준계정코드 미사용-", "단기 차입금", "1", 30.0),                    # 정확한 이름 → 이름 보충
        ("E", "BS", "-표준계정코드 미사용-", "장기차입금", "2", 20.0),
        ("F", "BS", "ifrs-full_ShorttermBorrowings", "단기차입금", "1", 10.0),
        ("F", "BS", "-표준계정코드 미사용-", "단기차입금", "2", 99.0),                     # id 값이 있으면 이름 줄은 안 씀
        ("F", "BS", "-표준계정코드 미사용-", "차입금", "3", 50.0),                         # id 차입이 있으면 묶음 '차입금' 안 씀
        ("G", "BS", "-표준계정코드 미사용-", "차입금", "1", 70.0),                         # 묶음만 있음 → unsplit
    ]
    pd.DataFrame([{"corp_code": c, "year": 2024, "rcept_no": "20250320000001", "sj_div": s, "account_id": i, "account_nm": n,
                   "ord": o, "cur": v, "prev": float("nan")} for c, s, i, n, o, v in rows]).to_csv(proc / "fs_staging_2024.csv", index=False)
    p = build_panel.build(2024).set_index("corp_code")
    assert p.loc["A", "st_borrowings_cur"] == 100 and p.loc["A", "total_borrowings_cur"] == 100
    assert p.loc["A", "receivables_cur"] == 50 and p.loc["A", "operating_income_cur"] == -5
    assert p.loc["B", "operating_income_cur"] == 7 and p.loc["B", "borrow_status"] == "무차입" and p.loc["B", "total_borrowings_cur"] == 0
    assert p.loc["C", "borrow_status"] == "미확인" and math.isnan(p.loc["C", "total_borrowings_cur"])
    assert p.loc["D", "borrow_status"] == "무차입"
    assert p.loc["E", "borrow_status"] == "이름" and p.loc["E", "total_borrowings_cur"] == 50
    assert p.loc["F", "borrow_status"] == "id" and p.loc["F", "total_borrowings_cur"] == 10
    assert p.loc["G", "borrow_status"] == "이름" and p.loc["G", "borrowings_unsplit_cur"] == 70 and p.loc["G", "total_borrowings_cur"] == 70


def test_tag_gap_fill(tmp_path, monkeypatch):
    from src.panel import build_panel
    monkeypatch.setattr(build_panel, "PROCESSED", tmp_path)
    rows = [("H", "BS", "dart_IssuedCapitalOfCommonStock", "보통주자본금", "1", 100.0),
            ("H", "BS", "dart_IssuedCapitalOfPreferredStock", "우선주자본금", "2", 20.0),
            ("H", "CIS", "ifrs-full_GrossProfit", "영업수익(매출액)", "1", 500.0),
            ("I", "BS", "ifrs-full_IssuedCapital", "자본금", "1", 50.0),
            ("I", "BS", "dart_IssuedCapitalOfCommonStock", "보통주자본금", "2", 50.0),       # 상위 줄이 있으면 안 더함
            ("I", "CIS", "ifrs-full_GrossProfit", "매출총이익", "1", 30.0)]                 # 매출총이익은 매출 아님
    pd.DataFrame([{"corp_code": c, "year": 2024, "rcept_no": "20250320000001", "sj_div": s, "account_id": i, "account_nm": n,
                   "ord": o, "cur": v, "prev": float("nan")} for c, s, i, n, o, v in rows]).to_csv(tmp_path / "fs_staging_2024.csv", index=False)
    p = build_panel.build(2024).set_index("corp_code")
    assert p.loc["H", "issued_capital_cur"] == 120 and p.loc["H", "revenue_cur"] == 500
    assert p.loc["I", "issued_capital_cur"] == 50 and math.isnan(p.loc["I", "revenue_cur"])
