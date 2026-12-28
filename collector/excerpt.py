"""기사·텔레그램 글에서 제목·출처·원문 링크만 남기는 도구 (2026-12-28 사용자 결정, 앞부분 60자도 남기지 않아요).

저장소와 자료 파일은 누구나 볼 수 있어요. 그래서 남의 글은 한 문장도 옮기지 않아요.
- shorten : 받은 글을 비우고 낱말(kw)만 남겨요. 전에 남겨 둔 앞부분도 지워요.
- headline: [멕시코=홍길동 특파원] 같은 기자 이름표를 떼고, 출처 이름뿐인 제목은 비워요.
- clip    : 텔레그램 글의 긴 첫 줄을 제목으로 쓸 때만 줄여요.
- words   : 지운 글에 있던 분야·종목 이름·분위기 낱말만 (kw 칸). 문장은 남기지 않아요.
         낱말 통계(산업 흐름·분위기)와 관심 종목·분야 찾기가 전과 같은 기준으로 이어지게 하려는 거예요.
"""
import json
import re
from pathlib import Path

import newsnoise
import permits

DOCS = Path(__file__).resolve().parent.parent / "docs"
TITLE_MAX = 100   # 텔레그램 글은 제목이 따로 없어 첫 줄을 제목으로 써요. 이보다 길면 제목이 아니라 본문 문장이에요
TITLE_CUT = 60    # 그런 첫 줄은 여기까지만
WORD_MAX = 20     # 이보다 길게 걸린 것은 낱말이 아니라 문장이라서 담지 않아요
KW_MAX = 30
NOTICE = re.compile(r"<?\s*저작권자.{0,40}(?:무단|금지).*$", re.S)

DROP = ("byline", "leadExcerpt", "summaryBullets", "telegramMirrorText", "sum")   # 저장하기 전에 지우는 칸 (src/news/newsSanitizer.ts 와 같게)
# 제목 다듬기: src/news/newsSanitizer.ts cleanHeadline 과 같은 규칙. 두 쪽 모두 tests/news_titles.json 으로 확인해요
BRACKETS = (re.compile(r"[\[(【][^\[\]()【】]{0,25}(?:특파원|기자|통신원)[\])】]"),
            re.compile(r"[\[(【](?:[가-힣·\s]{1,12}=\s*)?(?:뉴스1|연합뉴스|뉴시스|이데일리|블록미디어|매일경제|한국경제|매경|한경|동아일보|경향신문)[\])】]"))
BYLINE = re.compile(r"^[가-힣]{2,4}\s*(?:특파원|기자|통신원)\s*(?:[=:|/]\s*|$)")
BULLET = re.compile(r"^(?:[•▪▶]\s*|❇\ufe0f?\s*|[-*]\s+)+")


def squash(s):
    return re.sub(r"\s+", " ", s or "").strip()


def headline(title, source=""):
    """기자 이름표와 앞 기호를 뗀 제목. 남는 것이 없거나 출처 이름뿐이면 빈 글"""
    raw = squash(title)
    s = BULLET.sub("", raw)
    for rx in BRACKETS:
        s = rx.sub(" ", s)
    s = squash(BYLINE.sub("", squash(s)))
    k = re.sub(r"[^a-z0-9가-힣]", "", s.lower())
    if not k or (source and k == re.sub(r"[^a-z0-9가-힣]", "", source.lower())):
        return ""
    if raw.startswith("- ") and re.fullmatch(r"[^-]{2,40}", s) and s.count(" ") < 2:  # 제목이 비면 구글 뉴스가 '- 매체명'만 돌려줘요
        return ""
    return s


def clip(text, limit=TITLE_CUT):
    """앞에서 limit 자까지 (낱말 가운데서 자르지 않아요). 이미 짧은 글은 그대로 둬요."""
    s = re.sub(r"\s+", " ", NOTICE.sub("", text or "")).strip()
    if len(s) <= limit:
        return s
    cut = s[:limit - 1]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp >= limit * 0.6 else cut).rstrip(" ,.·…") + "…"


def words(full, kept, rxs, title=""):
    """full 에는 있고 kept 에는 없는 낱말을 나온 순서대로.
    분야 낱말(TOPIC_IDS)은 '조선일보'·'해운대'처럼 글자만 겹치는 말을 지운 글에서 찾아요. 낱말만 남기면 앞뒤를 다시 볼 수 없으니까요."""
    got = {}
    pairs = [((full or ""), (kept or "").lower()), (newsnoise.clean(full, title), newsnoise.clean(kept, title).lower())]
    for rx in rxs:
        src, low = pairs[id(rx) in TOPIC_IDS]
        for m in rx.finditer(src):
            w = re.sub(r"\s+", " ", m.group(0)).strip()
            if 2 <= len(w) <= WORD_MAX and w.lower() not in low and w.lower() not in got:
                got[w.lower()] = (m.start(), w)
    return [w for _, w in sorted(got.values())][:KW_MAX]


def text(it):
    """낱말을 찾을 때 쓰는 글: 제목 + 남긴 낱말 (저장하기 전이면 받은 글도)"""
    return " · ".join(x for x in (it.get("title"), it.get("summary"), " · ".join(it.get("kw") or [])) if x)


def watch_names():
    try:
        L = json.loads((DOCS / "watch_list.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    L = L if isinstance(L, list) else next((v for v in L.values() if isinstance(v, list)), [])
    return sorted({n for i in L for n in [i.get("name"), *(i.get("q_ko") or []), *(i.get("q_en") or [])] if n and len(n) >= 2})


_RX = None
TOPIC_IDS = set()   # 산업·뉴스 분야 낱말 규칙(종목 이름·분위기 낱말은 빼고)


def board_rx():
    """보드가 뉴스에서 찾는 낱말 전부: 산업·분위기·종목 이름·뉴스 분야·감시 종목"""
    global _RX
    if _RX is None:
        import insights  # noqa: PLC0415
        import news_brief  # noqa: PLC0415
        topic = [rx for _, rx in insights.SECTOR_RX] + list(news_brief.TOPIC_RX.values())
        TOPIC_IDS.update(map(id, topic))
        _RX = topic + [insights.POS, insights.NEG] + [e[3] for e in insights.entities()] + [re.compile(re.escape(n), re.I) for n in watch_names()]
    return _RX


def shorten(it, rxs=None):
    """기사 한 건에서 글을 비우고 낱말만 남겨요. 두 번 돌려도 결과가 같아요."""
    title, full = it.get("title") or "", it.get("summary") or ""
    if full or "kw" not in it:
        kw = words(full, title, board_rx() if rxs is None else rxs, title)
        it["kw"] = kw + [w for w in it.get("kw") or [] if w not in kw]
    it["summary"] = ""
    for k in DROP:
        it.pop(k, None)
    if permits.no_kw(it.get("url") or it.get("source_url")):  # 낱말도 남기지 않기로 한 곳
        it["kw"] = []
    return it
