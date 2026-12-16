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
        return []
    j = xml.find("<TABLE", i)
    k = xml.find("</TABLE>", j)
    if j < 0 or k < 0:
        return []
    rows = re.findall(r"<TR\b[^>]*>(.*?)</TR>", xml[j:k], re.S | re.I)
    return [[_text(c[1]) for c in CELL.findall(r)] for r in rows]


def gc_rows(xml: str) -> list[dict]:
    rows = audit_table(xml)
    head = next((r for r in rows if any("계속기업" in c for c in r)), None)
    if not head:
        return []
    gi = next(i for i, c in enumerate(head) if "계속기업" in c)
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
        out.append({"pos": pos, "kind": cells[1], "opinion": cells[oi], "gc": cells[gi],
                    "emphs": cells[ei] if ei is not None else ""})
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


YEAR_ORDER = ("당기", "전기", "전전기")


def current_row(rows: list[dict]) -> dict | None:
    """당기 별도(감사보고서) 줄. 사업연도 칸 표기가 제각각('(당기)', '제56기(2024년)', '(당) 기', '제25기')이라
    글자 대신 표 안의 순서로 정한다: 처음 나오는 사업연도 = 당기 (1-4 에서 40곳이 글자로는 안 잡혔음)."""
    if not rows:
        return None
    first = rows[0]["pos"]
    block = [r for r in rows if r["pos"] == first]
    return next((r for r in block if r["kind"].startswith("감사")), None)
