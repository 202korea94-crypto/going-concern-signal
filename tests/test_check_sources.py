"""check_sources 의 파싱·요약을 가짜 응답으로 확인 (API·키 없이)."""
import io
import zipfile

from src.collect.check_sources import parse_corp_codes, snippet, summarize_audit

XML = """<?xml version="1.0" encoding="UTF-8"?><result>
<list><corp_code>00000001</corp_code><corp_name>가나다</corp_name><stock_code>123456</stock_code><modify_date>20240101</modify_date></list>
<list><corp_code>00000002</corp_code><corp_name>비상장</corp_name><stock_code> </stock_code><modify_date>20240101</modify_date></list>
</result>"""


def test_parse_corp_codes_strips_blank_stock_code():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", XML)
    corps = parse_corp_codes(buf.getvalue())
    assert [c["stock_code"] for c in corps] == ["123456", ""]      # 공백만 있는 종목코드 = 비상장


def test_summarize_finds_keyword_and_counts_fields():
    res = {
        "00000001": {"status": "000", "list": [
            {"bsns_year": "제10기(당기)", "adt_opinion": "적정", "emphs_matter": "계속기업 관련 중요한 불확실성", "core_adt_matter": "-"},
            {"bsns_year": "제9기(전기)", "adt_opinion": "적정", "emphs_matter": "-"}]},
        "00000002": {"status": "013", "message": "조회된 데이타가 없습니다."},
    }
    s = summarize_audit(res, {"00000001": "가나다"})
    assert s["status"] == {"000": 1, "013": 1}
    assert s["field_filled"]["emphs_matter"] == 1 and s["field_filled"]["core_adt_matter"] == 0   # '-' 는 빈 칸으로 셈
    assert len(s["keyword_hits"]) == 1 and s["keyword_hits"][0]["row_year"] == "제10기(당기)"


def test_snippet_is_around_keyword():
    assert "계속기업" in snippet("가" * 200 + "계속기업" + "나" * 200)
