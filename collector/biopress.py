"""🧬 바이오·제약 전문 언론사 기사 모으기 (2026-12-21)

collector/bio_feeds.txt 의 세계·국내 바이오 전문 매체(Endpoints, Fierce, STAT, BioSpace, 약업신문, 데일리팜 …) 기사를
docs/bio_news.json(data 브랜치)에 90일치 모아 두고, 바이오·의약 종목 리서치의 기초 자료로 써요.

  쓰는 곳
    - 🔭 종목 감시(watch.py): 종목 이름(q_ko·q_en)이 나오는 기사를 그 종목 뉴스에 더해요 → 보이토스 종합 점검·근거 확인 단계에도 들어가요
    - 🔬 딥리서치(watchresearch.py --dump): data.bio_press (종목 언급 기사 + 바이오 업종이면 업계 최근 기사)
    - 🏢 회사 프로필(company.py --ai-dump): todo[].bio_press (회사 이름이 나오는 기사)

  출처 원칙 (CLAUDE.md 필수 원칙 1)
    기사마다 as_of_timestamp(발행 시각) · max_age_hours · source_tier=TIER_2_PRESS · source_url(기사 주소)를 붙여요.
    한 매체 보도는 status=SINGLE_SOURCE 라서 확정 수취액·판결·구조적 추세로 올리지 않아요.

  python collector/biopress.py            모으고 docs/bio_news.json 저장 (watch.yml 에서 1시간마다)
  python collector/biopress.py --find 알테오젠 Alteogen    저장된 기사 중 이름이 나오는 기사 보기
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

import excerpt
import permits

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "bio_news.json"
FEEDS = ROOT / "collector" / "bio_feeds.txt"
KEEP_DAYS = 90
MAX_ITEMS = 5000
MAX_AGE_HOURS = KEEP_DAYS * 24   # 리서치 기초 자료로 쓰는 기한(이보다 오래된 기사는 버려요)
TIER = "TIER_2_PRESS"
UA = "Mozilla/5.0 (compatible; invest-board-biopress/1.0)"


def read_feeds(path=FEEDS):
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = [x.strip() for x in line.split("|")]
        if len(p) >= 4:
            out.append({"name": p[0], "url": p[1], "region": p[2], "domain": p[3]})
    return out


def google_url(domain, region):
    hl = "hl=ko&gl=KR&ceid=KR:ko" if region == "국내" else "hl=en-US&gl=US&ceid=US:en"
    return f"https://news.google.com/rss/search?q=site:{domain}+when:3d&{hl}"


def squash(s):
    return re.sub(r"\s+", " ", s or "").strip()


def clean_summary(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return squash(s)[:300]  # 이름을 찾을 때만 쓰고, 저장할 때는 excerpt.shorten 이 비워요


def parse(content, feed, now_iso):
    import feedparser  # noqa: PLC0415
    out = []
    g = "news.google.com" in feed["used"]
    for e in feedparser.parse(content).entries[:100]:
        t = e.get("published_parsed") or e.get("updated_parsed")
        if not t:
            continue  # 시각 없는 글은 근거로 못 써요
        title = squash(html.unescape(e.get("title", "")))
        if g:  # 구글 뉴스 제목 끝의 ' - 매체명' 떼기
            title = re.sub(r"\s+-\s+[^-]{2,40}$", "", title)
        title = excerpt.headline(title, feed["name"])
        url = e.get("link", "")
        if not title or not url:
            continue
        pub = datetime.fromtimestamp(calendar.timegm(t), timezone.utc).isoformat(timespec="seconds")
        if pub > now_iso:  # 발행 시각이 미래면(시간대 오류) 지금으로
            pub = now_iso
        key = re.sub(r"[^0-9a-z가-힣]", "", title.lower())[:60]
        out.append({
            "id": hashlib.md5((feed["name"] + key).encode()).hexdigest()[:12],
            "title": title, "summary": "" if g else clean_summary(e.get("summary", "")),
            "source": feed["name"], "region": feed["region"], "lang": "ko" if feed["region"] == "국내" else "en",
            "time": pub,
            # 출처 원칙 칸
            "as_of_timestamp": pub, "max_age_hours": MAX_AGE_HOURS, "source_tier": TIER, "source_url": url,
            "status": "SINGLE_SOURCE", "via": "google_news" if g else "rss",
        })
    return out


def fetch(feed, now_iso):
    """자체 RSS → 실패하거나 0건이면 구글 뉴스 site: 로 대신"""
    import requests  # noqa: PLC0415
    tries = [feed["url"]]
    if "news.google.com" not in feed["url"]:
        tries.append(google_url(feed["domain"], feed["region"]))
    err = None
    for u in tries:
        try:
            if "news.google.com" in u:
                time.sleep(1.5)  # 구글 뉴스는 몰아서 부르면 429
            r = requests.get(u, headers={"User-Agent": UA}, timeout=25)
            r.raise_for_status()
            items = parse(r.content, feed | {"used": u}, now_iso)
            if items:
                return items, u, None
            err = "기사 0건"
        except Exception as e:  # noqa: BLE001
            err = str(e)[:160]
    return [], None, err


def load(path=OUT):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}


def collect():
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec="seconds")
    old = load()
    items = {it["id"]: it for it in old.get("items") or []}
    prev = {s["source"]: s for s in old.get("sources") or []}
    status = []
    for f in read_feeds():
        if not permits.ok(f["domain"]):  # 허락 → 등록 → 수집 (permits.py)
            print("  허락받은 출처에 없어 건너뜀:", f["name"])
            continue
        got, used, err = fetch(f, now_iso)
        for it in got:
            items.setdefault(it["id"], it)
        p = prev.get(f["name"], {})
        status.append({"source": f["name"], "region": f["region"], "domain": f["domain"], "ok": bool(got), "count": len(got),
                       "via": ("google_news" if used and "news.google.com" in used else "rss") if used else None,
                       "okAt": now_iso if got else p.get("okAt"), "error": err if not got else None,
                       "fails": 0 if got else (p.get("fails", 0) + 1)})
        print(("OK  " if got else "FAIL"), f["name"], len(got), "" if got else err, flush=True)
    for it in items.values():  # 제목·출처·원문 링크와 이름 낱말만 남겨요 (2026-12-28)
        excerpt.shorten(it)
    cut = (now - timedelta(days=KEEP_DAYS)).isoformat()
    keep = sorted((i for i in items.values() if i["time"] >= cut), key=lambda i: i["time"], reverse=True)[:MAX_ITEMS]
    doc = {"updated": now_iso,
           "note": "바이오·제약 전문 언론사 기사(collector/bio_feeds.txt). 모두 TIER_2_PRESS·한 곳 보도(SINGLE_SOURCE): "
                   "확정 수취액·판결·구조적 추세의 근거로 단독 사용 금지, 공시(TIER_1)로 확인해서 써요.",
           "source_tier": TIER, "max_age_hours": MAX_AGE_HOURS, "sources": status, "items": keep}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"바이오 전문지 기사 {len(keep)}건 저장 ({sum(1 for s in status if s['ok'])}/{len(status)}곳 성공)")
    return doc


# ---------------------------------------------------------------- 다른 수집기에서 쓰는 도구
def name_rx(names):
    """한글 이름은 그대로, 영문 이름은 낱말 경계로(대소문자 무시). 두 글자 이하 이름은 잘못 걸려서 빼요."""
    pats = []
    for n in {squash(x) for x in names if x}:
        if len(n) < 3:
            continue
        e = re.escape(n).replace(r"\ ", r"\s*")
        pats.append(e if re.search(r"[가-힣]", n) else rf"(?<![A-Za-z]){e}(?![A-Za-z])")
    return re.compile("|".join(pats), re.I) if pats else None


def mentions(names, doc=None, days=KEEP_DAYS, limit=60):
    """이 이름들이 제목·요약에 나오는 바이오 전문지 기사(최근 순)"""
    rx = name_rx(names)
    if not rx:
        return []
    doc = doc if doc is not None else load()
    cut = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = [i for i in doc.get("items") or [] if i.get("time", "") >= cut and rx.search(excerpt.text(i))]
    return out[:limit]


def slim(i):
    return {k: i.get(k) for k in ("time", "source", "region", "title", "source_url", "as_of_timestamp", "max_age_hours", "source_tier", "status")}


def pack(names, doc=None, sector=None, days=KEEP_DAYS):
    """딥리서치·회사 프로필 덤프용 묶음. 바이오 업종이면 업계 최근 기사(이름 언급 없음)도 조금 붙여요."""
    doc = doc if doc is not None else load()
    if not doc.get("items"):
        return None
    hit = [slim(i) for i in mentions(names, doc, days)]
    p = {"note": "바이오·제약 전문 언론사(TIER_2_PRESS) 기사. 한 매체 보도는 SINGLE_SOURCE — 공시·IR(TIER_1)로 확인되기 전엔 확정으로 쓰지 않고, "
                 "금액·임상 결과·계약은 '보도 기준'으로 적어요. 출처에 넣을 땐 tier TIER_2_PRESS, url 은 source_url 그대로.",
         "outlets": [s["source"] for s in doc.get("sources") or []], "updated": doc.get("updated"), "mentions": hit}
    if sector == "바이오":
        p["industry_recent"] = [slim(i) for i in (doc.get("items") or [])[:25]]
    if not hit and "industry_recent" not in p:
        return None
    return p


def main():
    a = sys.argv[1:]
    if "--find" in a:
        names = a[a.index("--find") + 1:]
        for i in mentions(names):
            print(i["time"][:16], i["source"], "|", i["title"])
        return
    collect()


if __name__ == "__main__":
    main()
