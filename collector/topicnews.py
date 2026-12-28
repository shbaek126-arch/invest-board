"""뉴스 '분야' 네 곳(반도체·2차전지·전고체 배터리·수소) 기사를 따로 찾아 7일 동안 보관해요 (2026-12-23 사용자 요청)

왜: 보드 뉴스(news.json)는 '증시·코스피·경제' 같은 말로만 모으고, 건수 상한 때문에 투자 약 24시간·일반 약 10시간치만 남아요.
그래서 전고체·수소처럼 기사가 드문 분야는 비어 있었어요. 여기서는 분야 이름으로 구글 뉴스를 직접 검색해요.

  python collector/topicnews.py        collect.yml 에서 10분마다 부르지만, 1시간에 한 번만 검색하고 파일을 새로 써요

- docs/topic_news.json(data 브랜치). 화면은 news.json 과 합쳐 보고, 분야 브리핑(news_brief.py)도 함께 읽어요.
- 제목에 그 분야 낱말이 있는 기사만, OUTLETS 에 있는 언론사 것만 담아요. 빠진 곳은 skipped 에 수를 남겨요.
- 자료가 커지지 않게 요약은 담지 않고 분야마다 상한(cap)을 둬요. 상한에 닿으면 topics[].full 이 true 예요.
- collector/topic_press.txt 의 업계 전문 매체(가스신문·월간수소경제·디일렉 …)는 16개 분야 모두 8시간마다 따로 찾아요.
- docs/industry_news.json: 산업이 커지는지 멈췄는지 살펴볼 때 쓰는 90일치 기사 목록(화면은 읽지 않아요). 지난 기사는 조금씩 거슬러 채워요(backfill).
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
import excerpt  # noqa: E402
import news_brief  # noqa: E402  화면과 같은 분야 낱말
import newsnoise  # noqa: E402
import permits  # noqa: E402
import tgkeep  # noqa: E402

OUT = ROOT / "docs" / "topic_news.json"
NEWS = ROOT / "docs" / "news.json"
LONG = ROOT / "docs" / "industry_news.json"
PRESS = ROOT / "collector" / "topic_press.txt"
KEEP_DAYS = 7
LONG_DAYS = 90
PRESS_HOURS = 8      # 전문 매체는 이 간격으로
EXTRA_MAX = 6        # 한 번에 더 부르는 검색 수(전문 매체 + 지난 기사 채우기). 많이 부르면 구글이 보드 뉴스까지 막아요
EVERY_MIN = 55      # 이보다 자주는 검색도 저장도 하지 않아요(구글 429 막힘·자료 재다운로드 줄이기)
UA = "Mozilla/5.0 (compatible; crypto-news-dashboard/1.0)"

# 화면(docs/index.html)·news_brief.py 의 TOPICS 와 분야 이름을 똑같이 맞춰요.
# ko·en: 전문 매체에서 찾을 때 쓰는 낱말. 사이트 4개와 합쳐 10개를 넘기면 구글이 기간 조건을 무시해서 5개까지만
# rx: 제목에 꼭 있어야 하는 낱말(화면 낱말보다 좁음) / q: 구글 뉴스 검색어(제목 검색), 언어
_H = r"(?<!탄화)(?<!산화)(?<!황화)(?<!중)수소(?!폭탄|이온|수)"
TOPICS = {
    "반도체": dict(cap=500, rx=r"반도체|HBM|D램|DRAM|낸드|NAND|파운드리|TSMC|웨이퍼|팹리스|EUV|유리기판|[Ss]emiconductor|[Cc]hipmaker",
                ko=["반도체", "HBM", "파운드리", "D램", "낸드"], en=["semiconductor", "HBM", "DRAM", "TSMC", "chipmaker"], q=[
        (["반도체", "HBM", "파운드리", "D램", "낸드", "팹리스", "유리기판"], "ko")]),
    "2차전지": dict(cap=400, rx=r"2차전지|이차전지|배터리|양극재|음극재|전해질|분리막|리튬|에코프로|LG에너지솔루션|LG엔솔|삼성SDI|SK온(?!스)|포스코퓨처엠|엘앤에프|에너지저장장치|(?<![A-Za-z])(?:ESS|LFP)(?![A-Za-z])|[Ll]ithium|[Bb]atter(?:y|ies)",
                 ko=["배터리", "이차전지", "2차전지", "양극재", "리튬"], en=["battery", "batteries", "lithium"], q=[
        (["배터리", "이차전지", "2차전지", "양극재", "음극재", "리튬", "LFP", "ESS"], "ko"),
        (["LG에너지솔루션", "LG엔솔", "삼성SDI", "SK온", "에코프로", "포스코퓨처엠", "엘앤에프"], "ko")]),
    "전고체 배터리": dict(cap=200, rx=r"전고체|고체 ?전해질|황화물계|황화 ?리튬|반고체|(?<![A-Za-z])ASSB(?![A-Za-z])|[Ss]olid[- ][Ss]tate [Bb]atter", q=[
        (["전고체", "고체전해질", "황화물계", "황화리튬", "반고체"], "ko"), (["solid-state battery", "solid-state batteries"], "en")]),
    "수소": dict(cap=300, rx=_H + r"|수전해|연료전지|퓨얼셀|플러그파워|[Hh]ydrogen|[Ff]uel [Cc]ell|[Ee]lectroly[sz]er", q=[
        (["수소", "수전해", "연료전지", "퓨얼셀", "플러그파워"], "ko"), (["hydrogen", "electrolyzer", "fuel cell"], "en")]),
}
DEEP = tuple(TOPICS)     # 이름으로 직접 찾는 네 분야. 나머지 분야는 전문 매체 기사만 담아요
for _n, _s, _r in news_brief.TOPICS:
    if _n not in TOPICS:
        TOPICS[_n] = dict(cap=80, rx=news_brief.TOPIC_RX[_n].pattern, q=[])
LONG_CAP = {k: 800 if k in DEEP else 200 for k in TOPICS}
# 산업 소식이 아니라 시세를 중계하는 제목
TAPE = re.compile(r"히트맵|코스피|코스닥|나스닥|증시|프리마켓|반도체주|주식 초고수|특징주|순매수|순매도|장중|개장|장 ?마감|마감시황|시황|급등주|목표가|[Ss]tock")

# 사실 보도 중심 언론사와 업계 전문지. 지역지·스포츠·연예·의견 위주 매체는 넣지 않아요(2026-12-04 사용자 기준)
OUTLETS = set("""
yna.co.kr news1.kr newsis.com yonhapnewstv.co.kr einfomax.co.kr mk.co.kr hankyung.com mt.co.kr sedaily.com edaily.co.kr fnnews.com
heraldcorp.com asiae.co.kr ajunews.com etoday.co.kr newspim.com biz.chosun.com chosun.com joongang.co.kr donga.com hankookilbo.com
seoul.co.kr segye.com kmib.co.kr munhwa.com khan.co.kr hani.co.kr nocutnews.co.kr asiatoday.co.kr kbs.co.kr imbc.com sbs.co.kr ytn.co.kr
jtbc.co.kr ichannela.com mbn.co.kr wowtv.co.kr newstomato.com bizwatch.co.kr thebell.co.kr businesspost.co.kr
etnews.com zdnet.co.kr dt.co.kr ddaily.co.kr inews24.com bloter.net thelec.kr dongascience.com hellodd.com
electimes.com e2news.com energydaily.co.kr gasnews.com todayenergy.kr energy-news.co.kr ekn.kr h2news.kr industrynews.co.kr hydrogennews.co.kr dnews.co.kr theguru.co.kr
reuters.com bloomberg.com cnbc.com wsj.com ft.com apnews.com marketwatch.com nikkei.com techcrunch.com electrek.co electrive.com
insideevs.com energy-storage.news fuelcellsworks.com gasworld.com hydrogeninsight.com h2-view.com pv-magazine.com spglobal.com eetimes.com
""".split())


# 구글 뉴스가 영어나 주소로 적어 주는 국내 언론사 이름
NAMES = {"dt.co.kr": "디지털타임스", "dongascience.com": "동아사이언스", "biz.chosun.com": "조선비즈", "sedaily.com": "서울경제", "zdnet.co.kr": "ZDNet Korea"}


def iso(d):
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def topics_of(title, only=None):
    """제목이 드는 분야들. 시세 중계 제목은 어느 분야도 아니에요."""
    if TAPE.search(title or ""):
        return []
    s = newsnoise.clean(title, title)
    return [k for k in (only or TOPICS) if re.search(TOPICS[k]["rx"], s)]


def read_press(path=PRESS):
    """[(분야, 언어, [도메인])]"""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        p = [x.strip() for x in line.split("#")[0].split("|")]
        if len(p) == 3:
            out.append((p[0], p[1], p[2].split()))
    return out


SITES = {d for _, _, ds in read_press() for d in ds}


def allowed(href):
    host = (urllib.parse.urlparse(href or "").hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in OUTLETS | SITES) and permits.ok(host)  # 허락 → 등록 → 수집


def tkey(title):
    return re.sub(r"[\W_]", "", title or "").lower()[:60]


def url_of(words, lang, when, sites=()):
    """when: 'when:1d' 또는 'after:2026-11-01 before:2026-11-08'"""
    q = " ".join(x for x in (
        "(" + " OR ".join(f"site:{d}" for d in sites) + ")" if sites else "",
        "(" + " OR ".join(f'intitle:"{w}"' if " " in w or "-" in w else f"intitle:{w}" for w in words) + ")" if words else "", when) if x)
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
        title = excerpt.headline(title, name)
        if not t or not title or not link.startswith("https://"):
            continue
        host = (urllib.parse.urlparse(src.get("href") or "").hostname or "").lower()
        press = any(host == d or host.endswith("." + d) for d in SITES)  # 업계 전문 매체
        ks = topics_of(title, None if press else DEEP)
        if not ks:
            continue
        if not allowed(src.get("href")):
            host = host or "?"
            skipped[host] = skipped.get(host, 0) + 1
            continue
        name = next((v for d, v in NAMES.items() if (urllib.parse.urlparse(src["href"]).hostname or "").endswith(d)), name)
        out.append({"id": "rss:" + hashlib.md5(link.encode()).hexdigest()[:16], "time": iso(datetime.fromtimestamp(calendar.timegm(t), timezone.utc)),
                    "title": title, "source": name, "url": link, "market": classify({"title": title}, "경제"), "k": ks, **({"p": 1} if press else {})})
    return out


def from_board(items):
    """보드가 이미 모은 언론 기사 가운데 네 분야 기사(텔레그램 제외)."""
    out = []
    for i in items:
        if str(i.get("id", "")).startswith("tg:"):
            continue
        ks = topics_of(i.get("title"), DEEP)
        if ks:
            out.append({"id": i["id"], "time": i["time"], "title": i["title"], "source": i["source"], "url": i["url"], "market": i["market"], "k": ks})
    return out


def press_of(i):
    return i.get("p") == 1


def merge(old, new, now, days=KEEP_DAYS, caps=None):
    """days 일 안의 기사만, 같은 제목은 하나만(먼저 담은 것), 분야마다 최신 cap 건까지. (기사, 분야별 상태)를 돌려줘요."""
    caps = caps or {k: t["cap"] for k, t in TOPICS.items()}
    cut, soon = now - timedelta(days=days), now + timedelta(minutes=10)
    seen, ids, pool = set(), set(), []
    for i in [*old, *new]:
        t = datetime.fromisoformat(i["time"])
        k = tkey(i["title"])
        if not cut <= t <= soon or k in seen or i["id"] in ids or tgkeep.gone(i.get("source")):
            continue
        ks = topics_of(i["title"], None if press_of(i) else DEEP)  # 낱말 규칙이 바뀌면 지난 기사도 새 규칙으로
        if ks:
            seen.add(k)
            ids.add(i["id"])
            pool.append({**i, "k": ks})
    pool.sort(key=lambda i: datetime.fromisoformat(i["time"]), reverse=True)
    n, st, out = dict.fromkeys(TOPICS, 0), {}, []
    for i in pool:
        room = [k for k in i["k"] if n[k] < caps[k]]
        for k in i["k"]:
            n[k] += 1
        if room:
            out.append(i)
    for k in TOPICS:
        mine = [i for i in out if k in i["k"]]
        st[k] = {"count": len(mine), "oldest": mine[-1]["time"] if mine else None, "cap": caps[k], "full": n[k] > caps[k]}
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


def words_of(k):
    """네 분야는 제목 낱말까지 넣어 찾고, 나머지는 전문 매체의 최근 기사를 받아 제목으로 가려요."""
    t = TOPICS[k]
    return {**{w: ws for ws, w in reversed(t["q"])}, **{w: t[w] for w in ("ko", "en") if w in t}}


def extra_jobs(prev, done, now):
    """이번에 더 부를 검색: 8시간이 지난 전문 매체(오래된 것부터) → 남는 자리로 지난 기사 거슬러 채우기."""
    jobs, press = [], read_press()
    for n, (k, lang, sites) in enumerate(press, 1):
        name = f"{k} 전문 매체 {n}"
        p = prev.get(name, {})
        try:
            last = datetime.fromisoformat(p["okAt"])
        except (KeyError, TypeError, ValueError):
            last = None
        if last is None or now - last >= timedelta(hours=PRESS_HOURS) - timedelta(minutes=10):
            when = "when:2d" if last and now - last < timedelta(days=1) else f"when:{KEEP_DAYS}d"
            jobs.append((last or datetime.min.replace(tzinfo=timezone.utc), n, dict(name=name, k=k, lang=lang, sites=sites, when=when)))
    out = [j for _, _, j in sorted(jobs, key=lambda x: x[:2])][:EXTRA_MAX]
    # 지난 기사: 기사가 많은 세 분야 국내 매체는 한 주씩, 나머지는 30일씩. 한 번 채운 기간은 다시 부르지 않아요
    fill = []
    for k, lang, sites in press:
        step = 7 if k in ("수소", "2차전지", "반도체") and lang == "ko" else 30
        day0 = datetime(2026, 12, 24, tzinfo=timezone.utc)  # 이 날보다 앞은 거슬러 채우고, 뒤는 매일 모인 것으로
        for w in range((LONG_DAYS + step - 1) // step):
            b = day0 - timedelta(days=step * w)
            a = b - timedelta(days=step)
            key = f"{k}|{sites[0]}|{a:%Y-%m-%d}"
            if key not in done and b > now - timedelta(days=LONG_DAYS):
                fill.append((k not in DEEP, w, dict(name=None, key=key, k=k, lang=lang, sites=sites, when=f"after:{a:%Y-%m-%d} before:{b:%Y-%m-%d}")))
    fill.sort(key=lambda x: x[:2])
    return out + [j for _, _, j in fill][:EXTRA_MAX - len(out)], len(fill)


def head(now, days):
    """출처 네 칸: 기사마다 되풀이하지 않고 어느 칸을 보면 되는지 적어요."""
    return {"updated": iso(now), "keep_days": days,
            "provenance": {"as_of_timestamp": "items[].time", "source_url": "items[].url", "max_age_hours": days * 24,
                           "source_tier": "TIER_2_PRESS", "status": "SINGLE_SOURCE"}}


def save(path, d):
    path.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    import requests  # noqa: PLC0415
    now = datetime.now(timezone.utc)
    old, long = load(OUT), load(LONG)
    if not due(old, now):
        print("분야 뉴스: 아직 1시간이 안 돼서 건너뛰어요")
        return
    prev = {s["source"]: s for s in old.get("sources") or []}
    done = set(long.get("backfill") or [])
    jobs = []
    for k in DEEP:
        for n, (words, lang) in enumerate(TOPICS[k]["q"], 1):
            name = f"{k} 검색 {n}"
            ok = prev.get(name, {}).get("okAt")
            # 처음이거나 오래 못 받았으면 7일치를, 평소에는 하루치를 찾아요
            fresh = ok and now - datetime.fromisoformat(ok) < timedelta(hours=20)
            jobs.append(dict(name=name, words=words, lang=lang, when=f"when:{1 if fresh else KEEP_DAYS}d"))
    jobs.sort(key=lambda j: prev.get(j["name"], {}).get("okAt") or "")  # 막혀서 못 받은 검색을 다음에는 먼저
    more, left = extra_jobs(prev, done, now)
    got, past, status, skipped, blocked = [], [], {}, {}, False
    for j in jobs + more:
        p = prev.get(j["name"], {})
        words = j.get("words") or words_of(j["k"]).get(j["lang"]) or []
        try:
            if blocked:
                raise RuntimeError("구글 뉴스가 잠깐 막음(429) — 다음 시간에 다시")
            time.sleep(2)
            r = requests.get(url_of(words, j["lang"], j["when"], j.get("sites") or ()), headers={"User-Agent": UA}, timeout=25)
            blocked = r.status_code == 429
            r.raise_for_status()
            items = parse(r.content, skipped)
            if j["name"]:
                got += items
                status[j["name"]] = {"source": j["name"], "ok": True, "count": len(items), "okAt": iso(now)}
            else:
                past += items
                done.add(j["key"])
        except Exception as e:  # noqa: BLE001
            if j["name"]:
                status[j["name"]] = {"source": j["name"], "ok": False, "error": str(e)[:160], "okAt": p.get("okAt"), "fails": p.get("fails", 0) + 1}
    names = {f"{k} 전문 매체 {n}" for n, (k, _, _) in enumerate(read_press(), 1)}
    status = {**{n: s for n, s in prev.items() if n in names}, **status}  # 이번에 부르지 않은 전문 매체는 지난 상태 그대로
    fresh = from_board(load(NEWS).get("items") or []) + got
    items, st = merge(old.get("items") or [], fresh + past, now)
    save(OUT, {**head(now, KEEP_DAYS), "topics": st, "sources": list(status.values()),
               "skipped": dict(sorted(skipped.items(), key=lambda x: -x[1])[:40]), "items": items})
    # 90일 목록: 지난 기사를 채웠거나 8시간이 지났을 때만 새로 써요
    if past or not long or now - datetime.fromisoformat(long["updated"]) >= timedelta(hours=PRESS_HOURS):
        li, ls = merge(long.get("items") or [], items + past, now, LONG_DAYS, LONG_CAP)
        save(LONG, {**head(now, LONG_DAYS), "backfill_left": max(0, left - sum(1 for j in more if j.get("key") in done)),
                    "note": "기사 제목 목록이에요. 건수는 검색 방식과 상한에 따라 달라지니 산업이 커지는지의 근거로 쓰지 않아요. 본문은 url 로 확인해요.",
                    "topics": ls, "backfill": sorted(done), "items": li})
        print("90일 목록", {k: v["count"] for k, v in ls.items()}, f"{LONG.stat().st_size // 1024}KB, 거슬러 채울 검색 {left}개 남아 있었어요")
    for s in status.values():
        print("OK  " if s["ok"] else "FAIL", s["source"], s.get("count", s.get("error")))
    print("분야 뉴스", {k: v["count"] for k, v in st.items()}, f"{OUT.stat().st_size // 1024}KB", "뺀 언론사", list(skipped.items())[:15])


if __name__ == "__main__":
    main()
