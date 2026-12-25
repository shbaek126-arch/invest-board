"""기사·텔레그램 글을 짧게만 남기는 도구 (2026-12-24 사용자 결정, 저작권 점검 뒤).

저장소와 자료 파일은 누구나 볼 수 있어요. 그래서 남의 글은 제목·짧은 앞부분·원문 링크만 남겨요.
- clip : 앞부분 60자까지만. 제목을 되풀이하면 비워요.
- words: 잘려 나간 글에 있던 분야·종목 이름·분위기 낱말만 (kw 칸). 문장은 남기지 않아요.
         낱말 통계(산업 흐름·분위기)와 관심 종목·분야 찾기가 전과 같은 기준으로 이어지게 하려는 거예요.
"""
import json
import re
from pathlib import Path

import newsnoise

DOCS = Path(__file__).resolve().parent.parent / "docs"
LIMIT = 60        # 앞부분 글자 수
TITLE_MAX = 100   # 텔레그램 글은 제목이 따로 없어 첫 줄을 제목으로 써요. 그 첫 줄의 한도
WORD_MAX = 20     # 이보다 길게 걸린 것은 낱말이 아니라 문장이라서 담지 않아요
KW_MAX = 30
NOTICE = re.compile(r"<?\s*저작권자.{0,40}(?:무단|금지).*$", re.S)


def key(s):
    return re.sub(r"[\W_]", "", s or "").lower()


def clip(text, title="", limit=LIMIT):
    """앞부분 limit 자까지 (낱말 가운데서 자르지 않아요). 이미 짧은 글은 그대로 둬요."""
    s = re.sub(r"\s+", " ", NOTICE.sub("", text or "")).strip()
    t = key(title)
    if t and key(s).startswith(t[:40]):  # 구글 뉴스처럼 제목을 되풀이하는 요약
        return ""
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
    """낱말을 찾을 때 쓰는 글: 제목 + 앞부분 + 남긴 낱말"""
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
    """기사 한 건을 짧게. 두 번 돌려도 결과가 같아요."""
    title, full = it.get("title") or "", it.get("summary") or ""
    if len(full) <= LIMIT and "kw" in it:
        return it
    short = clip(full, title)
    kw = words(full, title + " " + short, board_rx() if rxs is None else rxs, title)
    it["summary"] = short
    it["kw"] = kw + [w for w in it.get("kw") or [] if w not in kw]
    return it
