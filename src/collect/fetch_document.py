"""공시 원문 받기 — 감사의견 API 의 '같은 해 두 줄'이 연결·별도 중 무엇인지 원문 표와 대조하려고.

    python src/collect/fetch_document.py 20250321001914            # 접수번호 → data/raw/documents/<접수번호>.zip
    python src/collect/fetch_document.py 20250321001914 --show 감사의견   # 원문에서 단어 주변을 보여 줌

원문은 OpenDART '공시서류원본파일'(document.xml) — 압축 안에 보고서 본문(XML 비슷한 형식)이 들어 있다.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.collect.check_sources import RAW, get, load_key  # noqa: E402


def document(rcept_no: str, key: str | None = None) -> dict[str, str]:
    """압축 안의 파일 이름 → 본문 글자. 한 번 받으면 저장본을 읽는다."""
    path = RAW / "documents" / f"{rcept_no}.zip"
    if not path.exists():
        data = get("document.xml", {"rcept_no": rcept_no}, key or load_key())
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise SystemExit("원문 대신 오류 응답을 받았습니다: " + data[:300].decode("utf-8", "replace"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    out = {}
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            raw = z.read(name)
            m = re.search(rb'encoding="([\w-]+)"', raw[:200])
            enc = m.group(1).decode() if m else "utf-8"
            out[name] = raw.decode("cp949" if enc.lower() in ("euc-kr", "euckr") else enc, errors="replace")
    return out


def plain(xml: str) -> str:
    """태그를 지우고 공백을 정리 — 표의 칸은 ' | ' 로 남긴다 (표 구조를 눈으로 따라가려고)."""
    t = re.sub(r"</(TD|TE|TU|TH)>", " | ", xml, flags=re.I)
    t = re.sub(r"</TR>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"&nbsp;|&#160;", " ", t)
    return re.sub(r"[ \t]+", " ", t)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rcept_no")
    ap.add_argument("--show", default="", help="이 단어 주변을 보여 줌")
    ap.add_argument("--width", type=int, default=1500)
    ap.add_argument("--max", type=int, default=3, help="보여 줄 위치 수")
    a = ap.parse_args(argv)
    files = document(a.rcept_no)
    print("압축 안 파일:", {k: len(v) for k, v in files.items()})
    if a.show:
        for name, xml in files.items():
            t = plain(xml)
            for m in list(re.finditer(re.escape(a.show), t))[: a.max]:
                print(f"\n===== {name} @{m.start()}\n{t[max(0, m.start() - 200): m.start() + a.width]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
