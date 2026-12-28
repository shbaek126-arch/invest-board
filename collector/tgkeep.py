"""지금 수집하는 텔레그램 채널의 글만 남기기 (2026-12-24 사용자 요청: 개인 채널 글과 주소 지우기).

channels.txt 에서 채널 줄을 지우거나 끄면, 이미 모아 둔 그 채널의 글도 다음 수집 때 모든 자료에서 빠져요.
- 텔레그램 주소(t.me)나 글 번호(tg:)가 목록에 없는 채널이면 빼요.
- 주소가 언론사 원문으로 바뀌어 채널을 알 수 없는 글은 출처 이름으로 알아봐요(GONE).
  지운 채널의 이름을 저장소에 다시 적지 않으려고 이름 대신 sha256 앞자리만 둬요.
- 쓰지 않기로 한 언론사도 GONE 에 이름 표시를 넣어요(2026-12-28). 구글·네이버 검색으로 섞여 들어오는 기사까지 빠져요.
"""
import hashlib
import re
from pathlib import Path

LIST = Path(__file__).resolve().parent / "channels.txt"
LINK = re.compile(r"(?:^tg:|^https?://(?:www\.)?(?:t|telegram)\.me/(?:s/)?)([A-Za-z0-9_]+)", re.I)
GONE = {
    "0ac3a8089e7d", "baec69670bd5", "d77f4c544226", "1c3e119130bc", "f6327ffba58e",
    "3fbc6b1f408f", "87ab8c44637c", "34cba5e41f8b", "21817423d49a",
    "af0d0b6b25b3", "0f1732fcfd4b", "9884f31e51bb", "7e18c8c7775d", "dd9210d0150d",
    "68c1c88b001c", "512d654c3536", "280f1ce2f7c7", "4fa434b8dae1", "2860948c307c",
    "a866c4497497", "acfd8c2c013f",
}


def name_hash(s):
    return hashlib.sha256(re.sub(r"\s", "", s or "").lower().encode()).hexdigest()[:12]


def channels():
    """지금 켜 둔 채널 아이디(소문자). 목록을 못 읽으면 예외가 나서, 글을 잘못 지우지 않아요."""
    rows = [x.split("|") for x in LIST.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    return {re.sub(r"^(@|https?://t\.me/(s/)?)", "", r[1].strip()).strip("/").lower() for r in rows if len(r) > 1}


def gone(name):
    """쓰지 않기로 한 출처의 이름인지"""
    return name_hash(name) in GONE


def clean_basis(o):
    """브리핑 기록의 근거 칸(basis)에서 쓰지 않기로 한 출처('웹:이름')를 지워요. 지운 개수를 돌려줘요."""
    if isinstance(o, list):
        return sum(clean_basis(x) for x in o)
    if not isinstance(o, dict):
        return 0
    n, b = 0, o.get("basis")
    if isinstance(b, list):
        left = [x for x in b if not (isinstance(x, str) and x.startswith("웹:") and gone(x[2:]))]
        n = len(b) - len(left)
        if n:
            o["basis"] = left
    return n + sum(clean_basis(v) for v in o.values())


def ok(it, on=None):
    """남길 글인지. 주소 칸 이름은 자료마다 달라요(url·u, source·s)."""
    on = channels() if on is None else on
    if gone(it.get("source") or it.get("s")):
        return False
    hits = [LINK.match(str(it.get(k) or "")) for k in ("id", "tg", "url", "u")]
    return all(m.group(1).lower() in on for m in hits if m)


def keep(items):
    on = channels()
    out = [it for it in items if ok(it, on)]
    for it in out:  # 남는 글이 지운 채널로 이어 둔 링크도 지워요
        m = LINK.match(str(it.get("link") or ""))
        if m and m.group(1).lower() not in on:
            it["link"] = ""
    return out
