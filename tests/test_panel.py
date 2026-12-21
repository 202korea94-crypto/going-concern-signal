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
