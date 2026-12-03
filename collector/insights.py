"""뉴스 흐름 인사이트 (무료, 키워드 통계 기반) -> docs/insights.json

분류(국내주식/미국주식/가상자산)마다:
  - 뉴스량: 최근 6시간 vs 그 전 18시간의 시간당 평균
  - 분위기: 긍정/부정 단어가 들어간 기사 비율
  - 많이 언급된 종목: 종목·코인 이름이 나온 기사 수 (최근 24시간)
  - 떠오르는 키워드: 최근 6시간에 평소보다 많이 나온 단어
  - 주요 헤드라인: 속보·많이 언급된 종목 위주 최신 기사
"""
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
CATS = ["국내주식", "미국주식", "가상자산"]

POS = re.compile(r"상승|급등|강세|반등|돌파|신고가|최고치|사상 최고|순매수|호재|유입|랠리|훈풍|흑자|상향|기대감|회복|"
                 r"\b(surge[sd]?|soar(s|ed)?|rall(y|ies|ied)|gain(s|ed)?|jump(s|ed)?|record high|inflows?|bullish|rebound(s|ed)?)\b", re.I)
NEG = re.compile(r"하락|급락|약세|폭락|하회|우려|순매도|청산|유출|악재|적자|하향|경고|불안|위기|해킹|소송|제재|"
                 r"\b(fall(s|en)?|fell|drop(s|ped)?|slump(s|ed)?|plunge[sd]?|selloff|sell-off|outflows?|bearish|tumble[sd]?|slide[sd]?|hack(ed)?|lawsuit)\b", re.I)
STOP = set("""속보 단독 긴급 기자 뉴스 오늘 내일 어제 지난 이번 관련 대한 위해 통해 대해 따르면 밝혔다 했다 있다 없다 것으로 것이 하는 했다고 있는
이날 전날 현지시간 오전 오후 이상 이하 가운데 가능성 전망 예상 분석 발표 보도 확인 진행 시장 투자 투자자 기업 회사 정부 미국 한국 중국 일본
국내 해외 규모 시간 일시 오늘의 주간 이번주 게시판 종목 증시 주가 주식 코인 가상자산 암호화폐 지수 거래 매수 매도 속보 사진 영상 공시 단독
포인트 달러 억원 조원 만원 퍼센트 기준 대비 전년 전일 최근 현재 올해 내년 작년 주요 일부 계속 다시 사실 모든 가장 매우 이후 이전 동안 함께
the and for with that this from are was were has have its will been after over into amid says said new more than about as at by of on to in is a an""".split())
SUFFIX = re.compile(r"(으로서|으로써|에서는|에서도|으로는|이라는|라는|에게|에서|으로|까지|부터|보다|처럼|이며|이고|하고|에는|에도|와의|과의|은|는|이|가|을|를|의|에|도|로|와|과|만|며)$")
TOKEN = re.compile(r"[가-힣]{2,10}|[A-Za-z][A-Za-z0-9&\-]{2,14}")


def load(name):
    try:
        return json.loads((DOCS / name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def kpat(name):
    """한글 이름은 짧으면 앞뒤가 한글이 아닐 때만, 1글자 이름은 제외"""
    if len(name) < 2:
        return None
    if re.fullmatch(r"[A-Za-z0-9 .&-]+", name):
        return r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])" if len(name) >= 3 else None
    if len(name) <= 2:
        return r"(?<![가-힣])" + re.escape(name) + r"(?![가-힣])"
    return re.escape(name)


def entities():
    """(분류, 표시이름, 키, [정규식 조각들])"""
    ents = []
    kr = load("market/kr.json").get("rows", [])[:400]
    for code, name, *_ in kr:
        if re.search(r"우[A-C]?$|\(.*\)$", name):  # 우선주 제외
            continue
        p = kpat(name)
        if p:
            ents.append(("국내주식", name, "kr:" + code, [p]))
    krnames = {n for _, n, *_ in kr}
    us = load("market/us.json").get("rows", [])[:400]
    for rc, sym, name, *_ in us:
        base = re.sub(r"\s*(ADR|클래스\s*\w|보통주)$", "", name)
        if base in krnames or base in {"나스닥", "가스", "뉴욕"}:
            continue
        pats = [p for p in [kpat(re.sub(r"\s*(ADR|클래스\s*\w|보통주)$", "", name))] if p]
        if len(sym) >= 3 and sym.isupper():
            pats.append(r"(?<![A-Za-z0-9])" + re.escape(sym) + r"(?![A-Za-z0-9])")
        if pats:
            ents.append(("미국주식", name, "us:" + rc, pats))
    for market, kname, ename in load("market/coins.json").get("rows", []):
        sym = market[4:]
        pats = [p for p in [kpat(kname)] if p]
        if len(sym) >= 3:
            pats.append(r"(?<![A-Za-z0-9])" + re.escape(sym) + r"(?![A-Za-z0-9])")
        if len(ename) >= 5:
            pats.append(r"(?i:" + re.escape(ename) + r")")
        if pats:
            ents.append(("가상자산", kname, "coin:" + market, pats))
    return [(c, n, k, re.compile("|".join(p))) for c, n, k, p in ents]


def tokens(text):
    out = set()
    for t in TOKEN.findall(text):
        t = SUFFIX.sub("", t) if re.match(r"[가-힣]", t) else t
        if len(t) >= 2 and t.lower() not in STOP and t not in STOP and not t.isdigit() and not POS.fullmatch(t) and not NEG.fullmatch(t):
            out.add(t)
    return out


def main():
    news = load("news.json").get("items", [])
    now = datetime.now(timezone.utc)
    t6, t24 = now - timedelta(hours=6), now - timedelta(hours=24)
    ents = entities()
    ent_names = {n for _, n, _, _ in ents}
    result = {"updated": now.isoformat(), "cats": {}}
    for cat in CATS:
        items = [i for i in news if i.get("market") == cat and datetime.fromisoformat(i["time"]) >= t24]
        recent = [i for i in items if datetime.fromisoformat(i["time"]) >= t6]
        older = [i for i in items if datetime.fromisoformat(i["time"]) < t6]
        # 분위기
        pos = neg = 0
        for i in recent:
            text = i["title"] + " " + i.get("summary", "")
            p, n = bool(POS.search(text)), bool(NEG.search(text))
            pos += p and not n
            neg += n and not p
        # 종목 언급
        mention = Counter()
        mention_recent = Counter()
        keys = {}
        for i in items:
            text = i["title"] + " " + i.get("summary", "")
            seen = set()
            for ecat, name, key, rx in ents:
                if ecat != cat or name in seen or not rx.search(text):
                    continue
                seen.add(name)
                mention[name] += 1
                keys[name] = (key, ecat)
                if datetime.fromisoformat(i["time"]) >= t6:
                    mention_recent[name] += 1
        top = [{"name": n, "key": keys[n][0], "kind": keys[n][1], "count": c, "recent": mention_recent[n]}
               for n, c in mention.most_common(10)]
        # 떠오르는 키워드
        rc, oc = Counter(), Counter()
        for i in recent:
            rc.update(tokens(i["title"]))
        for i in older:
            oc.update(tokens(i["title"]))
        rising = []
        for w, c in rc.most_common(200):
            if c < 2 or w in ent_names:
                continue
            base = (oc[w] / 18.0) * 6.0  # 같은 6시간 길이로 환산한 평소 수준
            score = (c + 1) / (base + 1)
            if score >= 1.5:
                rising.append({"word": w, "count": c, "score": round(score, 1)})
        rising.sort(key=lambda x: (-x["score"] * x["count"]))
        # 주요 헤드라인
        topnames = [t["name"] for t in top[:3]]
        cand = sorted(recent, key=lambda i: i["time"], reverse=True)
        cand.sort(key=lambda i: (not i.get("breaking"), not any(n in i["title"] for n in topnames)))
        seen_t, headlines = set(), []
        for i in cand:
            k = i["title"][:30]
            if k in seen_t:
                continue
            seen_t.add(k)
            headlines.append({"title": i["title"], "url": i.get("url", ""), "source": i["source"], "time": i["time"], "breaking": bool(i.get("breaking"))})
            if len(headlines) >= 5:
                break
        result["cats"][cat] = {
            "count6": len(recent),
            "rate_prev": round(len(older) / 18.0 * 6.0, 1),
            "pos": pos, "neg": neg, "neutral": len(recent) - pos - neg,
            "top": top, "rising": rising[:12], "headlines": headlines,
        }
        print(cat, len(recent), "pos", pos, "neg", neg, "top", [t["name"] for t in top[:5]], "rising", [r["word"] for r in rising[:6]])
    (DOCS / "insights.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
