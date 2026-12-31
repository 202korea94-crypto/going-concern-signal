"""사업보고서 '감사의견' 표 읽기 — 계속기업 열이 있는 새 양식과 없는 옛 양식."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.extract.gc_table import current_row, gc_rows, row_flag  # noqa: E402


def _doc(head: list[str], rows: list[list[str]]) -> str:
    tr = lambda cells, tag="TD": "<TR>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</TR>"
    return ("<P>회계감사인의 감사의견 등</P><P>회계감사인의 감사의견 등</P><P>회계감사인의 명칭 및 감사의견</P><TABLE>"
            + tr(head, "TH") + "".join(tr(r) for r in rows) + "</TABLE>")


def test_new_form_reads_gc_column():
    xml = _doc(["사업연도", "구분", "감사인", "감사의견", "계속기업 관련 중요한 불확실성", "강조사항"],
               [["제10기(당기)", "감사보고서", "가회계법인", "적정", "해당", "-"]])
    rows = gc_rows(xml)
    assert rows[0]["opinion"] == "적정" and rows[0]["gc_col"] and row_flag(current_row(rows), rows) == "예"


def test_old_form_still_reads_opinion():
    # 2023 사업연도 대부분: 계속기업 열이 없음 → 의견은 읽고, 회사 칸은 '아니오'가 아니라 '열 없는 양식'
    xml = _doc(["사업연도", "구분", "감사인", "감사의견", "강조사항 등"],
               [["제10기(당기)", "감사보고서", "가회계법인", "의견거절", "-"]])
    rows = gc_rows(xml)
    cur = current_row(rows)
    assert cur["opinion"] == "의견거절" and cur["gc_col"] is False and row_flag(cur, rows) == "열 없는 양식"


def test_no_table():
    assert gc_rows("<P>표 없음</P>") == [] and row_flag(None, []) == "열 없는 양식"


def test_old_form_without_kind_column():
    # 구분 칸 없이 사업연도 · 감사인 · 감사의견 (2023 이브이파킹서비스 원본 모양)
    xml = _doc(["사업연도", "감사인", "감사의견", "강조사항 등"],
               [["제5기(당기)", "가회계법인", "의견거절", "-"], ["제4기(전기)", "가회계법인", "적정", "-"]])
    rows = gc_rows(xml)
    cur = current_row(rows)
    assert cur["opinion"] == "의견거절" and cur["kind"] == "감사보고서"
    # 이미 저장된 옛 결과(kind 자리에 감사인 이름)도 첫 줄을 당기로
    old = [{"pos": "당기", "kind": "가회계법인", "opinion": "의견거절", "gc": "", "gc_col": False},
           {"pos": "전기", "kind": "가회계법인", "opinion": "적정", "gc": "", "gc_col": False}]
    assert current_row(old)["opinion"] == "의견거절"


def test_short_row_is_skipped_and_kept():
    # 칸이 모자란 표: 예전엔 cells[ki] 에서 IndexError 로 수집 전체가 멈췄다 (2022 수집). 이제 줄만 건너뛰고 건너뛴 줄을 돌려준다
    xml = ("<P>회계감사인의 감사의견 등</P><P>회계감사인의 감사의견 등</P><P>회계감사인의 명칭 및 감사의견</P>"
           "<TABLE><TR><TD>계속기업 관련 중요한 불확실성</TD><TD>x</TD></TR>"
           "<TR><TD>제1기(당기)</TD><TD>-</TD></TR><TR><TD>해당</TD></TR></TABLE>")
    skipped = []
    assert gc_rows(xml, skipped) == []
    assert skipped == [["제1기(당기)", "-"], ["해당"]]
    assert gc_rows(xml) == []          # 목록을 안 넘겨도 멈추지 않음


def test_current_row_not_prior_year():
    # 당기 줄이 빠지고 전기 줄부터 남은 표: 전기 줄을 당기로 읽지 않는다 (2022 페이퍼코리아 등)
    rows = [{"pos": "전기", "kind": "신우회계법인", "opinion": "적정", "gc": "계속기업 관련 중요한 불확실성"}]
    assert current_row(rows) is None


def test_decode_mislabelled_euckr():
    # 머리에 utf-8 이라고 적혔지만 실제로는 EUC-KR 인 옛 문서 (2021 원문 1,725개)
    from src.collect.collect_gc_table import _decode
    raw = '<?xml version="1.0" encoding="utf-8"?><P>계속기업 관련 중요한 불확실성</P>'.encode("cp949")
    assert "계속기업" in _decode(raw)
    ok = '<?xml version="1.0" encoding="utf-8"?><P>계속기업</P>'.encode("utf-8")
    assert _decode(ok).endswith("<P>계속기업</P>")


def test_header_not_taken_from_emphasis_cell():
    # 계속기업 열 없는 옛 양식에서 당기 줄 강조사항 칸에 '계속기업 관련 중요한 불확실성' → 그 줄을 머리글로 잡지 않는다
    xml = ("<P>회계감사인의 감사의견 등</P><P>회계감사인의 감사의견 등</P><P>회계감사인의 명칭 및 감사의견</P>"
           "<TABLE><TR><TD>사업연도</TD><TD>감사인</TD><TD>감사의견</TD><TD>강조사항 등</TD></TR>"
           "<TR><TD>제5기(당기)</TD><TD>가회계법인</TD><TD>의견거절</TD><TD>계속기업 관련 중요한 불확실성</TD></TR>"
           "<TR><TD>제4기(전기)</TD><TD>가회계법인</TD><TD>적정</TD><TD>-</TD></TR></TABLE>")
    rows = gc_rows(xml)
    assert rows[0]["pos"] == "당기" and rows[0]["opinion"] == "의견거절" and rows[0]["gc_col"] is False
    assert "계속기업" in rows[0]["emphs"]


def test_old_heading_without_name_subtitle():
    # 2019~2021 양식: '명칭 및 감사의견' 소제목 없이 'V. 감사인의 감사의견 등' 아래 표. 첫 표가 감사의견 표가 아니어도 건너뛴다
    tr = lambda cells, tag="TD": "<TR>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</TR>"
    xml = ("<TITLE>V. 감사인의 감사의견 등</TITLE><P>1. 감 사 인(공인회계사)의 감사의견 등</P>"
           "<TABLE>" + tr(["제 10 기", "제 9 기"]) + "</TABLE>"
           "<TABLE>" + tr(["사업연도", "감사인", "감사의견", "강조사항 등"], "TH")
           + tr(["제10기(당기)", "가회계법인", "의견거절", "-"]) + "</TABLE>"
           "<TITLE>VI. 이사회 등 회사의 기관에 관한 사항</TITLE><TABLE>" + tr(["감사의견", "x"]) + "</TABLE>")
    cur = current_row(gc_rows(xml))
    assert cur["opinion"] == "의견거절"


def test_old_heading_no_audit_table_stays_empty():
    xml = "<TITLE>V. 감사인의 감사의견 등</TITLE><P>표 없음</P><TITLE>VI. 다음 장</TITLE><TABLE><TR><TD>감사의견</TD></TR></TABLE>"
    assert gc_rows(xml) == []
