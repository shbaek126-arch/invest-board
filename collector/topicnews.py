"""뉴스 '분야' 네 곳(반도체·2차전지·전고체 배터리·수소) 기사를 따로 찾아 7일 동안 보관해요 (2026-12-23 사용자 요청)

왜: 보드 뉴스(news.json)는 '증시·코스피·경제' 같은 말로만 모으고, 건수 상한 때문에 투자 약 24시간·일반 약 10시간치만 남아요.
그래서 전고체·수소처럼 기사가 드문 분야는 비어 있었어요. 여기서는 분야 이름으로 구글 뉴스를 직접 검색해요.

  python collector/topicnews.py        collect.yml 에서 10분마다 부르지만, 1시간에 한 번만 검색하고 파일을 새로 써요

- docs/topic_news.json(data 브랜치). 화면은 news.json 과 합쳐 보고, 분야 브리핑(news_brief.py)도 함께 읽어요.
- 제목에 그 분야 낱말이 있는 기사만, OUTLETS 에 있는 언론사 것만 담아요. 빠진 곳은 skipped 에 수를 남겨요.
- 자료가 커지지 않게 요약은 담지 않고 분야마다 상한(cap)을 둬요. 상한에 닿으면 topics[].full 이 true 예요.
- 텔레그램 글과 시세 중계 제목(코스피 마감, 특징주, 히트맵 등)은 담지 않아요.
"""
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
OUT = ROOT / "docs" / "topic_news.json"
NEWS = ROOT / "docs" / "news.json"
KEEP_DAYS = 7
EVERY_MIN = 55      # 이보다 자주는 검색도 저장도 하지 않아요(구글 429 막힘·자료 재다운로드 줄이기)
UA = "Mozilla/5.0 (compatible; crypto-news-dashboard/1.0)"

# 화면(docs/index.html)·news_brief.py 의 TOPICS 와 분야 이름을 똑같이 맞춰요.
# rx: 제목에 꼭 있어야 하는 낱말(화면 낱말보다 좁음) / q: 구글 뉴스 검색어(제목 검색), 언어
_H = r"(?<!탄화)(?<!산화)(?<!황화)(?<!중)수소(?!폭탄|이온|수)"
TOPICS = {
    "반도체": dict(cap=700, rx=r"반도체|HBM|D램|DRAM|낸드|NAND|파운드리|TSMC|웨이퍼|팹리스|EUV|유리기판", q=[
        (["반도체", "HBM", "파운드리", "D램", "낸드", "팹리스", "유리기판"], "ko")]),
    "2차전지": dict(cap=500, rx=r"2차전지|이차전지|배터리|양극재|음극재|전해질|분리막|리튬|에코프로|LG에너지솔루션|LG엔솔|삼성SDI|SK온(?!스)|포스코퓨처엠|엘앤에프|에너지저장장치|(?<![A-Za-z])(?:ESS|LFP)(?![A-Za-z])", q=[
        (["배터리", "이차전지", "2차전지", "양극재", "음극재", "리튬", "LFP", "ESS"], "ko"),
        (["LG에너지솔루션", "LG엔솔", "삼성SDI", "SK온", "에코프로", "포스코퓨처엠", "엘앤에프"], "ko")]),
    "전고체 배터리": dict(cap=200, rx=r"전고체|고체 ?전해질|황화물계|황화 ?리튬|반고체|(?<![A-Za-z])ASSB(?![A-Za-z])|[Ss]olid[- ][Ss]tate [Bb]atter", q=[
        (["전고체", "고체전해질", "황화물계", "황화리튬", "반고체"], "ko"), (["solid-state battery", "solid-state batteries"], "en")]),
    "수소": dict(cap=300, rx=_H + r"|수전해|연료전지|퓨얼셀|플러그파워|[Hh]ydrogen|[Ff]uel [Cc]ell|[Ee]lectroly[sz]er", q=[
        (["수소", "수전해", "연료전지", "퓨얼셀", "플러그파워"], "ko"), (["hydrogen", "electrolyzer", "fuel cell"], "en")]),
}
# 산업 소식이 아니라 시세를 중계하는 제목
TAPE = re.compile(r"히트맵|코스피|코스닥|나스닥|증시|프리마켓|반도체주|주식 초고수|특징주|순매수|순매도|장중|개장|장 ?마감|마감시황|시황|급등주|목표가|[Ss]tock")

# 사실 보도 중심 언론사와 업계 전문지. 지역지·스포츠·연예·의견 위주 매체는 넣지 않아요(2026-12-04 사용자 기준)
OUTLETS = set("""
yna.co.kr news1.kr newsis.com yonhapnewstv.co.kr einfomax.co.kr mk.co.kr hankyung.com mt.co.kr sedaily.com edaily.co.kr fnnews.com
heraldcorp.com asiae.co.kr ajunews.com etoday.co.kr newspim.com biz.chosun.com chosun.com joongang.co.kr donga.com hankookilbo.com
seoul.co.kr segye.com kmib.co.kr munhwa.com khan.co.kr hani.co.kr nocutnews.co.kr asiatoday.co.kr kbs.co.kr imbc.com sbs.co.kr ytn.co.kr
jtbc.co.kr ichannela.com mbn.co.kr wowtv.co.kr newstomato.com bizwatch.co.kr thebell.co.kr businesspost.co.kr
etnews.com zdnet.co.kr dt.co.kr ddaily.co.kr digitaltoday.co.kr inews24.com bloter.net thelec.kr dongascience.com hellodd.com
electimes.com e2news.com energydaily.co.kr gasnews.com todayenergy.kr energy-news.co.kr ekn.kr h2news.kr industrynews.co.kr hydrogennews.co.kr dnews.co.kr theguru.co.kr
reuters.com bloomberg.com cnbc.com wsj.com ft.com apnews.com marketwatch.com nikkei.com techcrunch.com electrek.co electrive.com
insideevs.com energy-storage.news fuelcellsworks.com gasworld.com hydrogeninsight.com h2-view.com pv-magazine.com spglobal.com eetimes.com
""".split())


# 구글 뉴스가 영어나 주소로 적어 주는 국내 언론사 이름
NAMES = {"dt.co.kr": "디지털타임스", "dongascience.com": "동아사이언스", "biz.chosun.com": "조선비즈", "sedaily.com": "서울경제", "zdnet.co.kr": "ZDNet Korea"}


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def topics_of(title):
    """제목이 드는 분야들. 시세 중계 제목은 어느 분야도 아니에요."""
    if TAPE.search(title or ""):
        return []
    return [k for k, t in TOPICS.items() if re.search(t["rx"], title or "")]


def allowed(href):
    host = (urllib.parse.urlparse(href or "").hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in OUTLETS)


def tkey(title):
    return re.sub(r"[\W_]", "", title or "").lower()[:60]


def url_of(words, lang, days):
    q = "(" + " OR ".join(f'intitle:"{w}"' if " " in w or "-" in w else f"intitle:{w}" for w in words) + f") when:{days}d"
    loc = "hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "hl=en-US&gl=US&ceid=US:en"
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&{loc}"


def parse(content, skipped):
    """구글 뉴스 결과 → 기사 목록. 언론사는 결과에 적힌 원래 사이트 주소로 가려요."""
    import calendar  # noqa: PLC0415

    import feedparser  # noqa: PLC0415
    from collect import classify  # noqa: PLC0415
    out = []
    for e in feedparser.parse(content).entries[:100]:
        t, src, link = e.get("published_parsed"), e.get("source") or {}, e.get("link", "")
        name = re.sub(r"\s+", " ", src.get("title") or "").strip()
        title = re.sub(r"\s+", " ", html.unescape(e.get("title", ""))).strip()
        if name and title.endswith(" - " + name):
            title = title[: -len(name) - 3].strip()
        if not t or not title or not link.startswith("https://"):
            continue
        ks = topics_of(title)
        if not ks:
            continue
        if not allowed(src.get("href")):
            host = urllib.parse.urlparse(src.get("href") or "").hostname or "?"
            skipped[host] = skipped.get(host, 0) + 1
            continue
        name = next((v for d, v in NAMES.items() if (urllib.parse.urlparse(src["href"]).hostname or "").endswith(d)), name)
        out.append({"id": "rss:" + hashlib.md5(link.encode()).hexdigest()[:16], "time": iso(datetime.fromtimestamp(calendar.timegm(t), timezone.utc)),
                    "title": title, "source": name, "url": link, "market": classify({"title": title}, "경제"), "k": ks})
    return out


def from_board(items):
    """보드가 이미 모은 언론 기사 가운데 네 분야 기사(텔레그램 제외)."""
    out = []
    for i in items:
        if str(i.get("id", "")).startswith("tg:"):
            continue
        ks = topics_of(i.get("title"))
        if ks:
            out.append({"id": i["id"], "time": i["time"], "title": i["title"], "source": i["source"], "url": i["url"], "market": i["market"], "k": ks})
    return out


def merge(old, new, now):
    """7일 안의 기사만, 같은 제목은 하나만(먼저 담은 것), 분야마다 최신 cap 건까지. (기사, 분야별 상태)를 돌려줘요."""
    cut, soon = now - timedelta(days=KEEP_DAYS), now + timedelta(minutes=10)
    seen, ids, pool = set(), set(), []
    for i in [*old, *new]:
        t = datetime.fromisoformat(i["time"])
        k = tkey(i["title"])
        if not cut <= t <= soon or k in seen or i["id"] in ids:
            continue
        ks = topics_of(i["title"])  # 낱말 규칙이 바뀌면 지난 기사도 새 규칙으로
        if ks:
            seen.add(k)
            ids.add(i["id"])
            pool.append({**i, "k": ks})
    pool.sort(key=lambda i: datetime.fromisoformat(i["time"]), reverse=True)
    n, st, out = dict.fromkeys(TOPICS, 0), {}, []
    for i in pool:
        room = [k for k in i["k"] if n[k] < TOPICS[k]["cap"]]
        for k in i["k"]:
            n[k] += 1
        if room:
            out.append(i)
    for k, t in TOPICS.items():
        mine = [i for i in out if k in i["k"]]
        st[k] = {"count": len(mine), "oldest": mine[-1]["time"] if mine else None, "cap": t["cap"], "full": n[k] > t["cap"]}
    return out, st


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def due(d, now):
    try:
        return now - datetime.fromisoformat(d["updated"]) >= timedelta(minutes=EVERY_MIN)
    except Exception:  # noqa: BLE001
        return True


def main():
    import requests  # noqa: PLC0415
    now = datetime.now(timezone.utc)
    old = load(OUT)
    if not due(old, now):
        print("분야 뉴스: 아직 1시간이 안 돼서 건너뛰어요")
        return
    prev = {s["source"]: s for s in old.get("sources") or []}
    got, status, skipped, blocked = [], [], {}, False
    for k, t in TOPICS.items():
        for n, (words, lang) in enumerate(t["q"], 1):
            name = f"{k} 검색 {n}"
            p = prev.get(name, {})
            # 처음이거나 오래 못 받았으면 7일치를, 평소에는 하루치를 찾아요
            fresh = p.get("okAt") and now - datetime.fromisoformat(p["okAt"]) < timedelta(hours=20)
            try:
                if blocked:
                    raise RuntimeError("구글 뉴스가 잠깐 막음(429) — 다음 시간에 다시")
                time.sleep(1.5)
                r = requests.get(url_of(words, lang, 1 if fresh else KEEP_DAYS), headers={"User-Agent": UA}, timeout=25)
                blocked = r.status_code == 429
                r.raise_for_status()
                items = parse(r.content, skipped)
                got += items
                status.append({"source": name, "ok": True, "count": len(items), "okAt": iso(now)})
            except Exception as e:  # noqa: BLE001
                status.append({"source": name, "ok": False, "error": str(e)[:160], "okAt": p.get("okAt"), "fails": p.get("fails", 0) + 1})
    items, st = merge(old.get("items") or [], from_board(load(NEWS).get("items") or []) + got, now)
    OUT.write_text(json.dumps({
        "updated": iso(now), "keep_days": KEEP_DAYS,
        # 출처 네 칸: 기사마다 되풀이하지 않고 어느 칸을 보면 되는지 적어요
        "provenance": {"as_of_timestamp": "items[].time", "source_url": "items[].url", "max_age_hours": KEEP_DAYS * 24,
                       "source_tier": "TIER_2_PRESS", "status": "SINGLE_SOURCE"},
        "topics": st, "sources": status, "skipped": dict(sorted(skipped.items(), key=lambda x: -x[1])[:40]), "items": items,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for s in status:
        print("OK  " if s["ok"] else "FAIL", s["source"], s.get("count", s.get("error")))
    print("분야 뉴스", {k: v["count"] for k, v in st.items()}, f"{OUT.stat().st_size // 1024}KB", "뺀 언론사", list(skipped.items())[:15])


if __name__ == "__main__":
    main()
