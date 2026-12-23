"""신용·정책·실적 세 화면이 쓰는 공식 자료 -> docs/feeds.json (AI·열쇠 없음, 2026-12-24 사용자 선택 '준비 중 자료 먼저 잇기')

  us_treasury  미국 국채 입찰 결과   미국 재무부 Fiscal Data
  tariff       관세 공식 문서 목록   미국 연방관보(Federal Register). 세율은 옮기지 않고 제목·날짜·주소만
  tsmc_rev     TSMC 월간 매출       대만증권거래소 공개 자료

한 곳을 못 받으면 지난 값과 지난 날짜를 그대로 두고 errors 에 적어요. 새 값인 척하지 않아요.
  python collector/feeds.py
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parent.parent / "docs" / "feeds.json"
KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (invest-board feeds)", "Accept": "application/json"}
TRE = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
TRE_PAGE = "https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data"
FR = "https://www.federalregister.gov/api/v1/documents.json"
TWSE = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TERMS = (2, 5, 10, 30)
BACK = 6            # 견줄 지난 입찰 수
MIN_BACK = 3        # 이보다 적으면 평균을 말하지 않는다
FR_DAYS = 180
FR_MAX = 8
FR_RX = re.compile(r"\btariffs?\b|\bdut(?:y|ies)\b|adjusting imports|section (?:232|301)\b|imports? of .+ into the united states|product exclusion", re.I)
FR_SKIP = re.compile(r"\bsugar\b", re.I)   # 해마다 나오는 설탕 물량 배정
FR_BY = re.compile(r"(Practices of )(?:the )?([A-Z][\w ]+?)(?= Relating)")   # 나라 이름만 다른 같은 문서
KIND = [("과잉생산 301조", r"structural excess capacity"), ("반도체", r"semiconductor|integrated circuit"), ("철강·알루미늄·구리", r"steel|alumin|copper"), ("자동차", r"motor vehicle|automobile|truck"),
        ("의약품", r"pharmaceutical"), ("폴리실리콘", r"polysilicon"), ("목재", r"timber|lumber|wood"), ("무인기", r"unmanned aircraft"),
        ("한국", r"\bkorea"), ("중국", r"china|chinese"), ("일본", r"japan"), ("캐나다", r"canad"), ("유럽", r"european"), ("상호관세", r"reciprocal")]


def num(v):
    try:
        x = float(str(v).replace(",", ""))
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def src(at, hours, url):
    return {"as_of_timestamp": at, "max_age_hours": hours, "source_tier": "primary_filing", "source_url": url, "resolved": True}


def md(d):
    return f"{int(d[5:7])}월 {int(d[8:10])}일"


def years(r):
    """만기 햇수. 다시 여는 입찰(9-Year 10-Month)은 처음 만기(10-Year)로 센다"""
    t = r.get("original_security_term")
    t = t if t and t != "null" else r.get("security_term") or ""
    m = re.fullmatch(r"(\d+)-Year(?: (\d+)-Month)?", t)
    return None if not m else int(m[1]) + (1 if int(m[2] or 0) >= 9 else 0)


def treasury(rows, today):
    """이자가 정해진 보통 국채(물가연동·변동금리 제외)의 만기별 마지막 입찰"""
    L = [r for r in rows if r.get("security_type") in ("Note", "Bond") and r.get("inflation_index_security") != "Yes" and r.get("floating_rate") != "Yes"]
    out = []
    for y in TERMS:
        T = sorted((r for r in L if years(r) == y and num(r.get("bid_to_cover_ratio")) and str(r.get("auction_date"))[:10] <= today), key=lambda r: r["auction_date"], reverse=True)
        if not T:
            continue
        r, prev = T[0], [num(x["bid_to_cover_ratio"]) for x in T[1:1 + BACK]]
        d, b, hy = r["auction_date"][:10], num(r["bid_to_cover_ratio"]), num(r.get("high_yield"))
        sub = [f"{md(d)}(미국 날짜) 입찰"] + ([f"낙찰 금리 {hy:.3f}%"] if hy else [])
        if len(prev) >= MIN_BACK:
            sub.append(f"앞선 {len(prev)}번 평균 {sum(prev) / len(prev):.2f}배")
        out.append({"id": f"ust{y}", "n": f"미국 국채 {y}년물 입찰 응찰률", "v": f"{b:.2f}배", "value": b, "period": d, "sub": " · ".join(sub), **src(f"{d}T13:00:00-05:00", 24 * 45, TRE_PAGE)})
    if not out:
        raise ValueError("입찰 결과가 있는 국채가 없음")
    return out


def tariff(docs, now):
    seen, out, same = set(), [], {}
    for x in sorted(docs, key=lambda x: x.get("publication_date") or "", reverse=True):
        t, n, d = str(x.get("title") or "").strip(), x.get("document_number"), x.get("publication_date")
        if not d or n in seen or not FR_RX.search(t) or FR_SKIP.search(t) or not str(x.get("html_url")).startswith("https://www.federalregister.gov/"):
            continue
        seen.add(n)
        c = FR_BY.search(t)
        key = (d, FR_BY.sub(r"\1", t))
        if c and key in same:   # 나라마다 한 장씩 나온 문서는 한 줄로 묶는다. 한국 것이 있으면 그 원문을 잇는다
            y = same[key]
            y["count"] += 1
            kr = c[2] == "Korea"
            if kr:
                y.update(id=f"fr{n}", v=t, source_url=x["html_url"], korea=True)
            continue
        k = [a for a, rx in KIND if re.search(rx, t, re.I)]
        eff = x.get("effective_on")
        out.append({"id": f"fr{n}", "n": "미국 관세 공식 문서" + (f" ({'·'.join(k[:2])})" if k else ""), "v": t, "en": True, "period": d,
                    "sub": f"{md(d)} 관보 게재" + (f" · 시행일 {eff}" if eff else " · 시행일과 세율은 원문에서 확인"), **src(f"{d}T00:00:00-05:00", 24 * (FR_DAYS + 5), x["html_url"])})
        if c:
            same[key] = out[-1]
            out[-1].update(count=1, korea=c[2] == "Korea")
    for y in out:
        n, kr = y.pop("count", 1), y.pop("korea", False)
        if n > 1:
            y["sub"] = f"{'한국을 포함해 ' if kr else ''}{n}개 나라·지역에 같은 문서 · " + y["sub"]
    return out[:FR_MAX]   # 0건도 받은 결과다


def tsmc(rows):
    r = next(x for x in rows if x.get("公司代號") == "2330")
    ym, cur, pm, py = str(r["資料年月"]), *(num(r[f"營業收入-{k}"]) for k in ("當月營收", "上月營收", "去年當月營收"))
    y, m = int(ym[:-2]) + 1911, int(ym[-2:])
    if not (cur and pm and py) or not 1 <= m <= 12:
        raise ValueError("매출 칸이 비었음")
    yoy, mom = (cur / py - 1) * 100, (cur / pm - 1) * 100
    if abs(yoy - (num(r.get("營業收入-去年同月增減(%)")) or yoy)) > 0.1:   # 칸이 밀렸거나 단위가 바뀐 것
        raise ValueError("증감률이 매출과 맞지 않음")
    s = str(r["出表日期"])
    at = f"{int(s[:-4]) + 1911}-{s[-4:-2]}-{s[-2:]}"
    pct = lambda v: f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v):.1f}%"  # noqa: E731
    return [{"id": "tsmc", "n": f"TSMC {m}월 매출", "v": f"{cur * 1000 / 1e8:,.0f}억 대만달러", "value": cur, "period": f"{y}-{m:02d}",
             "sub": f"1년 전보다 {pct(yoy)} · 앞 달보다 {pct(mom)}", **src(f"{at}T00:00:00+08:00", 24 * 45, TWSE)}]


def get(url, params=None):
    r = requests.get(url, params=params, headers=UA, timeout=(10, 40))
    r.raise_for_status()
    return r.json()


def fetch_treasury(today):
    # 화면에 보일 것은 최근 입찰뿐이지만 20·30년물까지 앞선 여섯 번과 견주려면 1년치가 필요
    back = (date.fromisoformat(today) - timedelta(days=400)).isoformat()
    rows, page = [], 1
    while page <= 5:
        j = get(TRE, {"filter": f"auction_date:gte:{back},security_type:in:(Note,Bond)", "sort": "-auction_date", "page[size]": 200, "page[number]": page})
        rows += j["data"]
        if page >= int((j.get("meta") or {}).get("total-pages") or 1):
            break
        page += 1
    return treasury(rows, today)


def fetch_tariff(now):
    base = {"per_page": 100, "order": "newest", "conditions[publication_date][gte]": (now - timedelta(days=FR_DAYS)).date().isoformat(),
            "fields[]": ["title", "html_url", "publication_date", "document_number", "effective_on"]}
    docs = get(FR, {**base, "conditions[term]": "tariff duties", "conditions[type][]": "PRESDOCU"}).get("results") or []
    docs += get(FR, {**base, "conditions[agencies][]": "trade-representative-office-of-united-states"}).get("results") or []
    return tariff(docs, now)


def build(old, now, fetch=None):
    today = (now - timedelta(hours=14)).date().isoformat()   # 뉴욕 날짜
    fetch = fetch or {"us_treasury": lambda: fetch_treasury(today), "tariff": lambda: fetch_tariff(now), "tsmc_rev": lambda: tsmc(get(TWSE))}
    out = {"updated": now.isoformat(timespec="seconds"), "items": dict(old.get("items") or {}), "ok_at": dict(old.get("ok_at") or {}), "errors": {}}
    for k, f in fetch.items():
        try:
            out["items"][k] = f()
            out["ok_at"][k] = out["updated"]
        except Exception as e:  # noqa: BLE001
            out["errors"][k] = type(e).__name__
            print("[실패]", k, type(e).__name__, str(e)[:160])
    return out


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    d = build(old, datetime.now(KST))
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print({k: [(x["n"], x["v"][:60], x["sub"]) for x in v] for k, v in d["items"].items()}, "실패", d["errors"])


if __name__ == "__main__":
    main()
