"""텔레그램 공개 채널 + RSS에서 뉴스를 모아 docs/news.json 에 저장합니다.

docs/index.html (투자 뉴스 보드)이 이 파일을 읽어 보여줍니다.
남의 글이라서 제목·출처·원문 링크만 남깁니다 (excerpt.py, 2026-12-28 사용자 결정).
분류는 받은 글 전체로 하고, 잘라 낸 부분에서는 종목·분야 낱말(kw)만 남깁니다.
GitHub Actions가 10분마다 실행합니다.
"""
import calendar
import hashlib
import html
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import feedparser
import requests
from bs4 import BeautifulSoup

import excerpt
import newsnoise
import permits
import tgkeep

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "news.json"
KEEP_HOURS = 72          # 화면에 보관할 기간
MAX_ITEMS = 2200         # 투자 뉴스(국내주식·미국주식·가상자산) 최대 건수
GENERAL_HOURS = 36       # 일반 뉴스(경제·정치·사회 등) 보관 기간
MAX_GENERAL = 1800
INVEST = ("국내주식", "미국주식", "가상자산")
LEGACY = {"코인": "가상자산", "국장": "국내주식", "미장": "미국주식"}
TITLES = {}
URL_ONLY = re.compile(r"^(https?://\S+)?$")
UA = "Mozilla/5.0 (compatible; crypto-news-dashboard/1.0)"


def read_rows(name):
    rows = []
    for line in (ROOT / "collector" / name).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 2:
                rows.append((parts[0], parts[1], LEGACY.get(parts[2], parts[2]) if len(parts) > 2 else "가상자산"))
    return rows


def get(url):
    r = requests.get(url, headers={"User-Agent": UA}, timeout=20)
    r.raise_for_status()
    return r


def squash(s):
    return re.sub(r"\s+", " ", s or "").strip()


def split_text(lines):
    """첫 줄 = 헤드라인, 나머지 = 요약"""
    lines = [squash(l) for l in lines if squash(l)]
    if not lines:
        return "", ""
    head = lines[0]
    rest = " ".join(lines[1:])
    if len(head) > 140:  # 한 덩어리 글이면 앞부분을 헤드라인으로
        rest, head = head[140:] + " " + rest, head[:140] + "…"
    return head, rest[:400]


# 업계·코인 매체와 포털 뉴스 가운데 topicnews.OUTLETS 에 없는 곳 (텔레그램 글이 옮겨 온 기사를 알아볼 때 써요)
PRESS_MORE = set("""
n.news.naver.com news.naver.com v.daum.net news.nate.com coinness.com coinreaders.com bloomingbit.io blockmedia.co.kr tokenpost.kr decenter.kr
digitalasset.works coindesk.com cointelegraph.com theblock.co decrypt.co blockworks.co dlnews.com bitcoinmagazine.com
fortunekorea.co.kr opinionnews.co.kr g-enews.com lcnews.co.kr jemin.com popcornnews.net fetv.co.kr bizwnews.com thebionews.net
mediapen.com moneystation.net seouleconews.com mining.com wallstreetcn.com udn.com finance.yahoo.com
""".split())


def press_link(links):
    """텔레그램 글이 옮겨 온 기사의 원문 주소. 기사 링크가 딱 하나일 때만 (여러 기사를 묶은 글은 어느 기사인지 정할 수 없어요)"""
    from topicnews import OUTLETS  # noqa: PLC0415
    hit = []
    for u in links:
        h = (urlsplit(u).hostname or "").lower()
        if u not in hit and any(h == d or h.endswith("." + d) for d in OUTLETS | PRESS_MORE):
            hit.append(u)
    return hit[0] if len(hit) == 1 else ""


def telegram(channel_id, name, market):
    channel_id = channel_id.lstrip("@").replace("https://t.me/", "").replace("s/", "").strip("/")
    soup = BeautifulSoup(get(f"https://t.me/s/{channel_id}").text, "html.parser")
    title = soup.select_one(".tgme_channel_info_header_title")
    TITLES[name] = squash(title.get_text()) if title else ""
    if not soup.select("div.tgme_widget_message[data-post]"):
        raise RuntimeError("공개 미리보기가 없음 (비공개 채널이거나 그룹방)")
    out, seen_titles = [], set()
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        body = msg.select_one(".tgme_widget_message_text")
        tm = msg.select_one("time[datetime]")
        if not body or not tm:
            continue
        for br in body.find_all("br"):
            br.replace_with("\n")
        lines = [l for l in body.get_text().split("\n") if not URL_ONLY.match(l.strip())]
        pv_title = msg.select_one(".link_preview_title")
        pv_desc = msg.select_one(".link_preview_description")
        if not any(squash(l) for l in lines) and pv_title:  # 링크만 올린 글은 기사 제목 사용
            lines = [pv_title.get_text(), pv_desc.get_text() if pv_desc else ""]
        head, summary = split_text(lines)
        if not head or head in seen_titles:
            continue
        seen_titles.add(head)
        pv = msg.select_one("a.tgme_widget_message_link_preview[href]")
        link = pv["href"] if pv else next((a["href"] for a in body.select("a[href^=http]")
                                            if "t.me" not in a["href"]), "")
        # 언론사 기사를 옮긴 글이면 제목을 누를 때 언론사 원문이 열리게 해요. 텔레그램 글 주소는 tg 칸에 남겨요.
        post = f"https://t.me/{msg['data-post']}"
        origin = press_link(([pv["href"]] if pv else []) + [a["href"] for a in body.select("a[href^=http]")])
        out.append({
            "id": "tg:" + msg["data-post"],
            "market": market, "source": name,
            "time": datetime.fromisoformat(tm["datetime"]).astimezone(timezone.utc).isoformat(),
            "title": head, "summary": summary,
            "url": origin or post, "link": origin or link, **({"tg": post} if origin else {}),
        })
    return out


def fix_future(when):
    """한국 시간을 GMT로 잘못 적은 피드(연합인포맥스 등) 보정"""
    if when > datetime.now(timezone.utc) + timedelta(minutes=10):
        when -= timedelta(hours=9)
    return when


NAIVE = re.compile(r"\s*\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?\s*")


def when_of(raw, parsed, site):
    """기사 시각. 국내 사이트가 시간대 없이 적은 '2026-12-28 09:43:00' 은 한국 시간이에요(그대로 두면 9시간 늦은 새 기사로 보여요)."""
    when = datetime.fromtimestamp(calendar.timegm(parsed), timezone.utc)
    if NAIVE.fullmatch(raw or "") and (urlsplit(site).hostname or "").endswith(".kr"):
        return when - timedelta(hours=9)
    return fix_future(when)


def rss(url, name, market):
    parsed = feedparser.parse(get(url).content)
    out = []
    for e in parsed.entries[:40]:
        t = e.get("published_parsed") or e.get("updated_parsed")
        if not t:
            continue
        link = e.get("link", "")
        title = squash(html.unescape(e.get("title", "")))
        if "Stock Price" in title or "Stock Analysis" in title or not title:
            continue
        if "news.google.com" in url:  # 구글 뉴스 경유: 끝의 " - 언론사명" 제거
            title = re.sub(r"\s+-\s+[^-]{2,40}$", "", title)
        summary = BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" ")
        out.append({
            "id": "rss:" + hashlib.md5(link.encode()).hexdigest()[:16],
            "market": market, "source": name,
            "time": when_of(e.get("published") or e.get("updated"), t, url).isoformat(),
            "title": title,
            "summary": squash(summary)[:400], "url": link, "link": "",
        })
    return out


CONTENT_RULES = {
    "가상자산": re.compile(r"비트코인|이더리움|가상자산|암호화폐|가상화폐|스테이블코인|알트코인|밈코인|(?<![가-힣])리플(?!레이|렛)|솔라나|도지코인|업비트|빗썸|코인베이스|바이낸스|디파이|(?<![A-Za-z])(BTC|ETH|XRP|SOL|USDT|USDC|DeFi|Bitcoin|Ethereum|crypto)(?![A-Za-z])", re.I),
    "국내주식": re.compile(r"코스피|코스닥|유가증권시장|외국인 순매(수|도)|기관 순매(수|도)|삼성전자|SK하이닉스|현대차|한국거래소|금감원|금융위"),
    "미국주식": re.compile(r"뉴욕증시|나스닥|다우존스|다우지수|S&P\s?500|월가|연준|\bFed\b|FOMC|엔비디아|테슬라|마이크로소프트|아마존|알파벳|Wall Street|Nasdaq", re.I),
}


BREAKING = re.compile(r"속보|\[긴급\]|긴급\s|단독|\bBREAKING\b|\bBreaking\b|^JUST IN|🚨")
BREAKING_GENERAL = re.compile(r"\[속보\]|\[긴급\]")
REALTY = re.compile(r"부동산|아파트|집값|분양|청약|전세|월세|재건축|재개발|주택|오피스텔|토지거래|공시가격|PF\b")


def classify(item, default):
    """출처 기본 분류 대신, 글 내용으로 분명히 판단되면 그 분류로.
    일반 뉴스(경제·정치·사회 등)도 코인·주식 이야기가 뚜렷하면 투자 분류로 옮긴다."""
    text = item["title"] + " " + item.get("summary", "")
    scores = {k: len(rx.findall(text)) for k, rx in CONTENT_RULES.items()}
    best = max(scores, key=scores.get)
    if default in INVEST:
        if scores[best] and scores[best] > scores.get(default, 0):
            return best
        return default
    need = 1 if default in ("경제", "부동산") else 2  # 정치·사회 기사는 두 번 이상 나와야 옮긴다
    if scores[best] >= need:
        return best
    if default == "경제" and REALTY.search(item["title"]):
        return "부동산"
    return default


def trim(it, base):
    """받은 글 전체로 분류한 다음 제목과 낱말만 남겨요. 그 뒤에는 다시 분류하지 않아요(글이 없어 분류가 바뀌니까)."""
    it["base"] = base
    it["market"] = classify(it, base)
    it["title"] = excerpt.headline(it["title"], it.get("source"))
    if it["id"].startswith("tg:") and len(it["title"]) > excerpt.TITLE_MAX:  # 첫 줄이 제목이 아니라 본문 문장이에요
        it["summary"] = it["title"] + " " + it["summary"]
        it["title"] = excerpt.clip(it["title"])
    return excerpt.shorten(it)


EMPTY = "받은 기사의 제목이 모두 비어 있음"
SLOW_HOSTS = ("coindesk.com",)   # 자주 부르면 막는 해외 사이트: 30분에 한 번만


def reason_of(e):
    """수집 실패 까닭 (src/news/newsSanitizer.ts FailureReason 과 같은 이름)"""
    code = getattr(getattr(e, "response", None), "status_code", 0)
    if code in (403, 429):
        return "HTTP_403_429"
    if code == 451:
        return "ROBOTS_OR_POLICY"
    if code in (404, 410):
        return "URL_EXPIRED"
    if code >= 500:
        return "HTTP_5XX"
    if isinstance(e, requests.Timeout):
        return "NETWORK_TIMEOUT"
    return "PARSE_EMPTY_TITLE" if str(e) == EMPTY else "UNKNOWN"


def cool_down(fails, resp):
    """429로 막혔을 때 쉬는 시간: 30분 → 1시간 → 2시간 (최대 2시간). 사이트가 기다릴 시간을 알려 주면 그만큼."""
    wait = 30 * 2 ** (min(fails, 3) - 1)
    try:
        ra = int(resp.headers.get("Retry-After", ""))
        wait = max(wait, min(ra // 60 + 1, 120))
    except (TypeError, ValueError):
        pass
    return timedelta(minutes=wait)


def main():
    old = {}
    prev = {}  # 지난 실행의 언론사별 상태 (마지막 성공 시각·연속 실패 횟수)
    if OUT.exists():
        try:
            j = json.loads(OUT.read_text(encoding="utf-8"))
            old = {it["id"]: it for it in j["items"]}
            prev = {s["source"]: s for s in j.get("sources", [])}
        except Exception:
            pass
    status = []
    for name, cid, market in read_rows("channels.txt"):
        if not permits.ok("tg:" + cid.lstrip("@")):  # 허락 → 등록 → 수집 (permits.py)
            print("  허락받은 출처에 없어 건너뜀:", name)
            continue
        try:
            items = telegram(cid, name, market)
            status.append({"source": name, "ok": True, "count": len(items), "title": TITLES.get(name, ""),
                           "okAt": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            for it in items:
                old[it["id"]] = trim(it, market)
        except Exception as e:
            p = prev.get(name, {})
            status.append({"source": name, "ok": False, "error": str(e)[:200], "title": TITLES.get(name, ""), "okAt": p.get("okAt"),
                           "fails": (p.get("fails", 0) if not p.get("ok", True) else 0) + 1})
    now0 = datetime.now(timezone.utc)
    for name, url, market in read_rows("feeds.txt"):
        if not permits.ok(permits.key(url)):
            print("  허락받은 출처에 없어 건너뜀:", name)
            continue
        p = prev.get(name, {})
        g = "news.google.com" in url
        # 구글 뉴스는 짧은 시간에 많이 부르면 429(너무 많은 요청)로 막는다.
        # 그래서 구글 뉴스 경유 언론사는 30분에 한 번 정도만 받고, 사이사이 쉬었다가 부른다.
        # 언론사마다 세 묶음 중 하나에 넣어, 10분마다 한 묶음씩 돌아가며 받는다 (마지막 성공이 35분 넘으면 바로 받음)
        # 해외 코인 매체(CoinDesk)도 GitHub 서버에서 자주 부르면 429로 막아서 같은 30분 간격으로 받는다.
        slow = g or any(h in url for h in SLOW_HOSTS)
        # 429(너무 자주 부름)로 막힌 곳은 막힘이 풀릴 때까지 쉬었다가 다시 부른다.
        # 막혀 있는데 10분마다 또 부르면 막힘이 계속 연장돼서 아예 못 받게 된다.
        if not p.get("ok", True) and p.get("retryAt"):
            try:
                if datetime.fromisoformat(p["retryAt"]) > now0:
                    status.append({**p, "skip": True})
                    continue
            except Exception:
                pass
        turn = (now0.hour * 6 + now0.minute // 10) % 3 == int(hashlib.md5(name.encode()).hexdigest(), 16) % 3
        if slow and p.get("okAt") and not turn:
            try:
                if datetime.fromisoformat(p["okAt"]) > now0 - timedelta(minutes=35):
                    status.append({"source": name, "ok": True, "count": p.get("count", 0), "okAt": p["okAt"], "skip": True})
                    continue
            except Exception:
                pass
        try:
            if slow:
                time.sleep(1.5)
            try:
                items = rss(url, name, market)
            except requests.HTTPError as e:
                if g and e.response is not None and e.response.status_code == 429:
                    time.sleep(8)
                    items = rss(url, name, market)
                else:
                    raise
            got = [trim(it, market) for it in items]
            if got and not any(it["title"] for it in got):
                raise ValueError(EMPTY)
            status.append({"source": name, "ok": True, "count": len(items), "okAt": now0.isoformat(timespec="seconds")})
            for it in got:
                old[it["id"]] = it
        except Exception as e:
            fails = (p.get("fails", 0) if not p.get("ok", True) else 0) + 1
            st = {"source": name, "ok": False, "error": str(e)[:200], "reason": reason_of(e), "okAt": p.get("okAt"), "fails": fails}
            resp = getattr(e, "response", None)
            if resp is not None and resp.status_code == 429:
                st["retryAt"] = (now0 + cool_down(fails, resp)).isoformat(timespec="seconds")
            status.append(st)

    for it in old.values():
        if "kw" not in it:  # 줄이기 전에 받은 기사도 같은 기준으로
            trim(it, it.get("base", it["market"]))
        else:  # 전에 남겨 둔 앞부분과 기자 이름표도 지워요 (2026-12-28)
            it["title"] = excerpt.headline(it["title"], it.get("source"))
            excerpt.shorten(it)
        newsnoise.fix_market(it)
        newsnoise.fix_kw(it)
        it["breaking"] = bool((BREAKING if it["market"] in INVEST else BREAKING_GENERAL).search(it["title"]))
    old = {k: it for k, it in old.items() if it["title"] and re.match(r"https?://", it.get("url") or "")}  # 제목이 없거나 열 수 없는 기사는 빼요
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=KEEP_HOURS)).isoformat()
    cut_g = (now - timedelta(hours=GENERAL_HOURS)).isoformat()
    newest = sorted((i for i in tgkeep.keep(old.values()) if not newsnoise.photo_only(i)), key=lambda i: i["time"], reverse=True)
    inv = [i for i in newest if i["market"] in INVEST and i["time"] >= cutoff][:MAX_ITEMS]
    gen = [i for i in newest if i["market"] not in INVEST and i["time"] >= cut_g][:MAX_GENERAL]
    items = sorted(inv + gen, key=lambda i: i["time"], reverse=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).isoformat(),
        "sources": status, "items": items,
    }, ensure_ascii=False, indent=0), encoding="utf-8")
    for s in status:
        print(("OK  " if s["ok"] else "FAIL"), s["source"], s.get("count", s.get("error")))
    print(f"총 {len(items)}건 저장")


if __name__ == "__main__":
    main()
