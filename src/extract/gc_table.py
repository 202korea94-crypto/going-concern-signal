"""사업보고서 원문의 '회계감사인의 명칭 및 감사의견' 표에서 '계속기업 관련 중요한 불확실성' 열을 읽는다.

왜: API(accnutAdtorNmNdAdtOpinion)에는 이 열이 없다 (1-1 에서 발견). 새 양식에서는 계중불이 강조사항이 아니라
    이 열에 '해당'으로 표시되므로, 강조사항 글만 보면 계중불을 크게 놓칠 수 있다 (1-3: API 로 19곳 vs 금감원 84곳).
반환: [{'pos': '당기', 'kind': '감사보고서' 또는 '연결감사보고서', 'opinion', 'gc', 'emphs'}] — 표가 없거나 열이 없으면 빈 목록
"""

from __future__ import annotations

import re

CELL = re.compile(r"<(TD|TH|TE|TU)\b[^>]*>(.*?)</\1>", re.S | re.I)


def _text(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"&nbsp;|&#160;", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def audit_table(xml: str) -> list[list[str]]:
    """표 제목 뒤 첫 TABLE 의 행·칸 (칸 글자는 공백 정리)."""
    sec = xml.find("회계감사인의 감사의견 등", xml.find("회계감사인의 감사의견 등") + 1)   # 첫 번째는 목차
    i = xml.find("회계감사인의 명칭 및 감사의견", max(sec, 0))
    if i < 0:
        return _table_after_section(xml)
    j = xml.find("<TABLE", i)
    k = xml.find("</TABLE>", j)
    if j < 0 or k < 0:
        return []
    rows = re.findall(r"<TR\b[^>]*>(.*?)</TR>", xml[j:k], re.S | re.I)
    return [[_text(c[1]) for c in CELL.findall(r)] for r in rows]


def _table_after_section(xml: str) -> list[list[str]]:
    """'명칭 및 감사의견' 소제목이 없는 양식: 'V. (회계)감사인의 감사의견 등' 제목 뒤에서 머리줄에 '감사의견'이 있는 첫 표.
    왜: 2019~2021 보고서 다수는 '1. 감사인(공인회계사)의 감사의견 등', 2022~ 일부는 '가. 감사의견'·'가. 연결재무제표에 대한
    감사인의 감사의견' 처럼 소제목이 달라 표를 통째로 놓쳤다 (2026-12-31: 원본 표 없음 표본 25개 중 10개).
    제목 바로 뒤 첫 표가 감사의견 표가 아닌 보고서도 있어(기수만 적힌 표) 머리줄을 확인한다."""
    heads = list(re.finditer(r"<TITLE[^>]*>[^<]*감사인의\s*감사의견\s*등\s*</TITLE>", xml))
    if not heads:
        return []
    start = heads[-1].end()
    nxt = re.search(r"<TITLE[^>]*>\s*(VI|Ⅵ)\.", xml[start:])        # 다음 큰 장(VI.)에 들어가면 그만 찾는다
    end = start + nxt.start() if nxt else len(xml)
    for t in re.finditer(r"<TABLE\b.*?</TABLE>", xml[start:end], re.S | re.I):
        rows = re.findall(r"<TR\b[^>]*>(.*?)</TR>", t.group(0), re.S | re.I)
        cells = [[_text(c[1]) for c in CELL.findall(r)] for r in rows]
        if any(any(c.replace(" ", "").startswith("감사의견") for c in r) for r in cells[:3]):
            return cells
    return []


def gc_rows(xml: str, skipped: list | None = None) -> list[dict]:
    """표의 줄들. 계속기업 열이 없는 옛 양식(2023 사업연도 대부분)도 감사의견은 읽는다 → gc_col False, gc ''.
    (2026-12-22: 열이 없으면 빈 목록을 돌려줘서 2023 원본 579개 중 553개의 감사의견을 못 읽었고,
     원본 의견거절인 이브이파킹서비스가 적정 모집단에 들어왔다)
    skipped 에 목록을 넘기면, 필요한 칸이 없어 못 읽은 줄을 거기에 담는다 (2026-12-23: 2022 수집 중 칸이 모자란 줄에서
    IndexError 로 밤샘 수집 전체가 멈춤 → 줄만 건너뛰고, 버린 줄은 보고서별로 남겨 나중에 원문 대조)"""
    rows = audit_table(xml)
    # 머리글 = '감사의견' 칸이 있는 줄. 계속기업 열은 그 머리글에 있을 때만 인정 (2026-12-24: 예전엔 '계속기업' 글자가 있는 첫 줄을
    # 머리글로 봐서, 열 없는 양식에서 당기 줄의 강조사항 칸('계속기업 관련 중요한 불확실성')이 머리글로 잡혔다 → 당기 줄이 사라지고
    # 전기 줄이 당기 자리에 옴. 2021 계중불 회사의 t+1 원본 의견 11곳, 2022 회사 칸 불일치 다수가 이 때문)
    head = next((r for r in rows if any(c.replace(" ", "").startswith("감사의견") for c in r)
                 and not re.search(r"\((당기|전기|전전기)\)", (r[0] if r else "").replace(" ", ""))), None)
    if head is None:
        head = next((r for r in rows if any("계속기업" in c for c in r)), None)   # 감사의견 머리글이 없는 표 (옛 동작)
    if not head:
        return []
    gc_col = any("계속기업" in c for c in head)
    gi = next((i for i, c in enumerate(head) if "계속기업" in c), None)
    ki = next((i for i, c in enumerate(head) if c.replace(" ", "") == "구분"), None if not gc_col else 1)   # 옛 양식은 '구분' 칸이 없기도 함
    oi = next((i for i, c in enumerate(head) if c.startswith("감사의견")), 3)
    ei = next((i for i, c in enumerate(head) if c.startswith("강조사항")), None)
    out, pos = [], ""
    for r in rows[rows.index(head) + 1:]:
        if len(r) == len(head):                     # 사업연도 칸이 있는 줄
            m = re.search(r"\((당기|전기|전전기)\)", r[0].replace(" ", ""))
            pos = m.group(1) if m else r[0]
            cells = r
        elif len(r) == len(head) - 1:               # 사업연도 칸이 위 줄과 합쳐진 줄 (연결)
            cells = [pos] + r
        else:
            continue
        need = [i for i in (ki, oi, gi if gc_col else None, ei) if i is not None]
        if need and max(need) >= len(cells):
            if skipped is not None:
                skipped.append(r)
            continue
        out.append({"pos": pos, "kind": cells[ki] if ki is not None else "감사보고서", "opinion": cells[oi], "gc": cells[gi] if gc_col else "",
                    "gc_col": gc_col, "emphs": cells[ei] if ei is not None else ""})
    return out


NEG = {"", "-", "–", "x", "X", "n", "N", "부", "없음", "해당없음", "해당사항없음", "미해당", "비해당", "해당사항이없음", "해당사항없습니다",
       "지적사항없음", "무"}
POS = {"해당", "O", "o", "○", "●", "예", "여", "유", "있음", "존재", "해당함", "해당있음", "해당사항있음", "기재됨", "기재", "Y", "y"}
DISTRESS = ("계속기업", "불확실성", "손실", "유동부채", "결손", "자본잠식", "회생", "자금조달", "만기", "재무구조", "현금흐름", "차입금")
FOOTNOTE = re.compile(r"^\(?(주|\*)\s*\d*\)?\d*\)?$|참조$")


def gc_flag(cell: str) -> str:
    """'계속기업 관련 중요한 불확실성' 칸 → '예' / '아니오' / '?'(사람 확인).
    칸은 회사가 자유롭게 적는다 (1-3·1-4 에서 본 표기): '해당' · 'O' · '여' · '존재' · '기재됨' · 사유 서술('유동부채가 유동자산 초과…'),
    아니오 쪽은 '-' · '해당사항 없음'(따옴표·앞의 '-' 포함) · '지적사항없음'. 각주만 가리키는 칸('주1)', '(1-1) 참조')은 사람 확인."""
    t = re.sub(r"\s+", "", cell).strip("\"'“”‘’").lstrip("-–·")
    if t in NEG or t.startswith("해당사항없") or t.startswith("해당없"):
        return "아니오"
    if t in POS or any(w in t for w in DISTRESS) or t.startswith("해당(") or t.endswith("기재") or "에기재" in t:
        return "예"
    if FOOTNOTE.search(t):
        return "?"
    return "?"


def row_flag(cur: dict | None, rows: list[dict]) -> str:
    """당기 별도 줄 → 회사 칸 판정. 계속기업 열이 없는 양식이면 '열 없는 양식' (빈칸을 '아니오'로 읽지 않게)."""
    if cur is None:
        return "열 없는 양식" if not rows else "줄 없음"
    if cur.get("gc_col") is False:
        return "열 없는 양식"
    return gc_flag(cur["gc"])


YEAR_ORDER = ("당기", "전기", "전전기")


def current_row(rows: list[dict]) -> dict | None:
    """당기 별도(감사보고서) 줄. 사업연도 칸 표기가 제각각('(당기)', '제56기(2024년)', '(당) 기', '제25기')이라
    글자 대신 표 안의 순서로 정한다: 처음 나오는 사업연도 = 당기 (1-4 에서 40곳이 글자로는 안 잡혔음)."""
    if not rows:
        return None
    first = rows[0]["pos"]
    if first in ("전기", "전전기"):
        # 당기 줄을 못 읽고(칸 수가 달라 건너뜀) 전기 줄부터 남은 표 (2026-12-23, 2022 원문 74건·2023 원본 24건):
        # 처음 나오는 줄을 당기로 보면 전년도 의견·계중불 칸을 올해 것으로 읽는다 → 당기 줄 없음으로 둔다
        return None
    block = [r for r in rows if r["pos"] == first]
    hit = next((r for r in block if r["kind"].startswith("감사")), None)
    if hit is None and not any(r["kind"].startswith(("감사", "연결")) for r in block):
        # '구분' 칸이 없는 옛 양식(2026-12-22 발견: 칸 자리에 감사인 이름) → 사업연도의 첫 줄이 그 해 감사의견
        hit = block[0]
    return hit


# 감사인이 쓴 감사보고서의 계중불 문장 (2-1 에서 확인한 방식, 2-3 에서 다듬음)
# 계중불이 있으면 단정형 '…계속기업으로서의 존속능력에 유의적 의문을 제기할 만한 (중요한) 불확실성이 존재함을 나타냅니다/의미합니다'.
# 모든 감사보고서의 '감사인의 책임' 부분에 들어가는 조건형 '…존재한다고 결론을 내리는 경우'는 세지 않는다.
# 2-3: '같은 문장 안에 계속기업' 조건 추가 — 핵심감사사항의 '손상검토 가정의 추정에 불확실성이 존재함을 의미' 를 잘못 잡았음 (신흥에스이씨)
GC_SENTENCE = re.compile(r"불확실성이\s*존재함을\s*(나타|의미)")
CONDITIONAL = re.compile(r"경우|평가하고|결론을 내리")


def sentences_with(t: str, word: str = "계속기업", limit: int = 8, width: int = 400) -> list[str]:
    """'계속기업'이 들어간 문장들 — 판정 규칙을 바꿔도 다시 받지 않도록 원문 대신 저장한다."""
    out = []
    for s in re.split(r"(?<=다\.)\s*", t):
        if word in s and not CONDITIONAL.search(s):
            out.append(s.strip()[:width])
            if len(out) >= limit:
                break
    return out


# 2-4: v3 문장으로 찾은 다른 표현 (감사인마다 문장이 조금씩 다름)
GC_HEADING = re.compile(r"계속기업\s*관련\s*중요한\s*불확실성.{0,40}(주의를\s*기울여야|단락에\s*기술된)")   # 지엔코·로지스몬
# 2026-12-23 원문 대조에서 놓친 소제목형 (2022 에코바이브·인트로메딕·페이퍼코리아, 2023 세종메디칼):
# '계속기업 관련 중요한 불확실성 — 재무제표에 대한 주석 39에 설명하고 있는 바와 같이' / '주석 34는 계속기업 관련 중요한 불확실성에 대하여 기술하고 있습니다'
GC_HEADING_NOTE = re.compile(r"계속기업\s*관련\s*중요한\s*불확실성\s*(연결)?재무제표에\s*대한\s*주석\s*[\d.()\s]+(에서|에|은|는)?\s*(설명|기술)"
                             r"|주석\s*[\d.()]+\s*(은|는)\s*계속기업\s*관련\s*중요한\s*불확실성에\s*대하여\s*(기술|설명)")
GC_DOUBT = re.compile(r"존속능력에\s*(대하여|대해)?\s*(유의적|중대한)인?\s*의문을\s*(제기|초래)(합니다|하고\s*있습니다|하였습니다)")  # 노보믹스·로지스몬


def is_gc_sentence(s: str) -> bool:
    """단정형 계중불 문장인가. '…존재하는지 여부에 대하여 결론을 내립니다'(모든 보고서의 조건형)는 아님."""
    # 소제목형을 먼저 본다: 소제목 뒤 본문에 '의문을 제기할 수 있는 불확실성'이 이어지면 아래 제외 조건에 걸렸다 (2023 자이글)
    if GC_HEADING.search(s) or GC_HEADING_NOTE.search(s):
        return True
    if "여부에" in s or "할 수 있는" in s:
        return False
    return "계속기업" in s and (bool(GC_SENTENCE.search(s)) or bool(GC_DOUBT.search(s))) and not CONDITIONAL.search(s)


def audit_report_gc(text: str) -> dict:
    """첨부 감사보고서 하나 → {'kind': 별도/연결, 'gc': bool, 'snippet', 'sentences'}."""
    t = _text(text)
    head = t[:1500]
    kind = "연결" if re.search(r"연결\s*재무제표|연결감사보고서", head) else "별도"
    sents = sentences_with(t)
    hit = next((s for s in sents if is_gc_sentence(s)), "")
    return {"kind": kind, "gc": bool(hit), "snippet": hit, "sentences": sents}
