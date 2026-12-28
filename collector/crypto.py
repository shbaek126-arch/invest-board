"""🪙 가상자산 동향 -> docs/crypto.json

주식 탭처럼 가상자산 시장 전체 흐름을 한곳에서 본다. 모두 무료 공개 자료다.
1) 시장 흐름: CoinGecko(전체 시가총액·도미넌스·상위 코인 1일/7일/30일·분야별 흐름),
   DefiLlama(스테이블코인 공급·디파이 예치금), alternative.me(공포·탐욕),
   OKX(비트코인·이더리움 선물 펀딩비·미결제약정·롱숏 비율)
2) 국내 시장: 업비트(거래대금 상위, 김치 프리미엄, 유의 종목 지정·해제, 공지)
3) ETF 흐름: Farside Investors(미국 비트코인·이더리움·솔라나 현물 ETF 하루 순유입, 백만 달러),
   XRP 는 이미 모으는 docs/xrp.json(XRP Insights) 을 함께 보여 준다
4) 기업 보유: CoinGecko 상장사 비트코인·이더리움 보유
5) 뉴스 분류: 보드가 모으는 가상자산 뉴스(docs/news.json) + 구글 뉴스 검색을
   법안·규제 / ETF / 운영사 동향 / 이벤트 / 기관·기업 / 스테이블코인 / 거시 / 시장 흐름으로 나눈다
날마다 숫자·기사 수를 쌓아(400일) 앞 기간과 비교한다.
"""
import calendar
import hashlib
import html
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import requests

import excerpt
import permits
import tgkeep
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "crypto.json"
KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9,ko;q=0.8"}
KEEP_DAYS = 400
NEWS_DAYS = 30
NEWS_MAX = 6000
# 기사 나눠 담기 (2026-12-22 사용자 요청): 화면이 늘 받는 crypto.json 에는 최근 RECENT_DAYS 만,
# 그보다 앞선 30일치는 '30일'을 누를 때만 받는 crypto_news.json 에 둔다. 두 파일은 ARC_FROM~RECENT_DAYS 만큼 겹치고 화면이 id 로 합친다
RECENT_DAYS = 7.6
ARC_FROM = 7.0
ARC_MAX = 20000
ARC = ROOT / "docs" / "crypto_news.json"
STABLE = {"usdt", "usdc", "usde", "dai", "usds", "fdusd", "pyusd", "usd1", "rlusd", "tusd", "usdtb", "bsc-usd", "susds", "usdf", "buidl", "usyc", "gho", "frax"}
ERR = {}


# ---------------- 말로 풀어 쓰기 (2026-12-07 사용자 요청) ----------------
# 브리핑 문장은 '24시간 -1.1%·7일 -13.8%' 처럼 숫자만 늘어놓지 않고
# '24시간 동안 1.1% 내렸고, 7일 동안 13.8% 내렸어요' 처럼 기간·방향을 말로 풀어 쓴다.
# 부호가 의미인 값(김프·펀딩비)은 '+/-' 대신 '마이너스'로 써서 음성이 '하락'으로 잘못 읽지 않게 한다.

def jo(word, a, b):
    """받침 있으면 a, 없으면 b (숫자·영문 끝은 읽는 소리로)"""
    w = re.sub(r"[\s%).]+$", "", str(word))
    if not w:
        return b
    c = w[-1]
    if "가" <= c <= "힣":
        return a if (ord(c) - 0xAC00) % 28 else b
    if c.isdigit():
        return a if c in "013678" else b
    return a if c.upper() in "LMNR" else b


def num(v, d=1):
    t = f"{abs(v):,.{d}f}"
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    return t


def moved(v, d=1, end="고"):
    """+2.6 -> '2.6% 올랐고' / -1.1 -> '1.1% 내렸고' / 0 -> '거의 그대로였고'. end='어요' 면 문장 끝"""
    if v is None:
        return None
    if round(abs(v), d) == 0:
        return "거의 그대로였" + ("고" if end == "고" else "어요")
    return f"{num(v, d)}% {'올랐' if v > 0 else '내렸'}" + end


def signed(v, d=1, unit="%"):
    """부호가 뜻인 값: 0.8 -> '0.8%', -0.1 -> '마이너스 0.1%'"""
    if round(abs(v), d) == 0:
        return f"0{unit}"
    return ("마이너스 " if v < 0 else "") + num(v, d) + unit


def periods_say(pairs, d=1):
    """[('24시간', 2.8), ('7일', -19.2)] -> '24시간 동안 2.8% 올랐고, 7일 동안 19.2% 내렸어요.'"""
    P = [(n, v) for n, v in pairs if v is not None]
    if not P:
        return ""
    return ", ".join(f"{n} 동안 {moved(v, d, '어요' if i == len(P) - 1 else '고')}" for i, (n, v) in enumerate(P)) + "."


def flow_say(v, unit="백만 달러"):
    """ETF·자금: -5 -> '5백만 달러 순유출', +2 -> '2백만 달러 순유입'"""
    if round(v) == 0:
        return "들고 난 돈이 거의 없어요"
    if unit == "백만 달러" and abs(v) >= 100:  # 1,799백만 달러 -> 18억 달러 (듣기 쉽게)
        return f"{num(v / 100, 1 if abs(v) < 1000 else 0)}억 달러 {'순유입' if v > 0 else '순유출'}"
    return f"{abs(v):,.0f}{unit} {'순유입' if v > 0 else '순유출'}"


def log(*a):
    print(*a, flush=True)


def get(url, tries=3, **kw):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=kw.pop("headers", UA), timeout=kw.pop("timeout", (8, 25)), **kw)
            if r.status_code == 429:
                time.sleep(15 * (i + 1))
                continue
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (i + 1))
    raise last or RuntimeError("응답 없음 " + url)


def run(name, fn, default=None):
    try:
        v = fn()
        log("✓", name)
        return v
    except Exception as e:  # noqa: BLE001
        ERR[name] = str(e)[:160]
        log("✗", name, e)
        return default


def today():
    return datetime.now(KST).date().isoformat()


# ---------------- 1) 시장 흐름 ----------------
CG = "https://api.coingecko.com/api/v3"


def cg_global():
    g = get(f"{CG}/global").json()["data"]
    p = g.get("market_cap_percentage") or {}
    return {"mcap": g["total_market_cap"]["usd"], "vol": g["total_volume"]["usd"],
            "chg24": round(g.get("market_cap_change_percentage_24h_usd") or 0, 2),
            "btc_dom": round(p.get("btc", 0), 2), "eth_dom": round(p.get("eth", 0), 2),
            "stable_dom": round(sum(p.get(k, 0) for k in ("usdt", "usdc")), 2)}


def spark(v, n=42):
    """7일 시간별 가격 → 높이 0~99 정수 n개 (화면 작은 그래프용)"""
    v = [x for x in v if x is not None]
    if len(v) < 4:
        return []
    step = len(v) / n
    pts = [v[min(len(v) - 1, int(i * step))] for i in range(n)] + [v[-1]]
    lo, hi = min(pts), max(pts)
    return [round((x - lo) / ((hi - lo) or 1) * 99) for x in pts]


def cg_row(c):
    """CoinGecko coins/markets 한 줄 → 보드 모양 (상위 코인 표와 관심 코인 카드가 함께 써요)"""
    r = lambda k: None if c.get(k) is None else round(c[k], 2)  # noqa: E731
    return {"id": c["id"], "s": c["symbol"].upper(), "n": c["name"], "p": c["current_price"], "mc": c["market_cap"],
            "v": c["total_volume"], "r": c.get("market_cap_rank"),
            "d1": r("price_change_percentage_24h_in_currency"), "d7": r("price_change_percentage_7d_in_currency"),
            "d30": r("price_change_percentage_30d_in_currency"),
            "h1": r("price_change_percentage_1h_in_currency"), "ath": r("ath_change_percentage"),
            "sup": round(c["circulating_supply"] / c["max_supply"] * 100, 1) if c.get("max_supply") and c.get("circulating_supply") else None,
            "sp": spark(((c.get("sparkline_in_7d") or {}).get("price")) or [])}


def cg_coins():
    url = f"{CG}/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=60&page=1&sparkline=true&price_change_percentage=1h,24h,7d,30d"
    out = []
    for c in get(url).json():
        if c["symbol"].lower() in STABLE or c["id"] in ("tether", "usd-coin", "ethena-usde", "dai", "first-digital-usd") \
                or c["id"].startswith(("wrapped-", "staked-", "lido-", "weth", "coinbase-wrapped")) or "bridged" in c["id"]:
            continue
        out.append(cg_row(c))
    out.sort(key=lambda c: c["mc"] or 0, reverse=True)
    return out[:30]


def cg_sectors():
    rows = [c for c in get(f"{CG}/coins/categories").json() if c.get("market_cap") and c["market_cap"] > 3e8
            and c.get("market_cap_change_24h") is not None]
    skip = re.compile(r"Portfolio|Ecosystem|Holdings|Launchpad|Binance|Coinbase|Made in|Alleged|FTX|Proof of|Stablecoin|USD|EUR|Bridged|Wrapped|Index|Tokenized|Mineable|Exchange-based|Centralized|Decentralized Exchange Token", re.I)
    rows = [c for c in rows if not skip.search(c["name"])]
    rows.sort(key=lambda c: c["market_cap_change_24h"], reverse=True)
    pick = lambda c: {"n": c["name"], "c": round(c["market_cap_change_24h"], 2), "mc": c["market_cap"]}  # noqa: E731
    big = sorted(rows, key=lambda c: c["market_cap"], reverse=True)[:12]
    return {"up": [pick(c) for c in rows[:8]], "down": [pick(c) for c in rows[-8:][::-1]],
            "big": [pick(c) for c in sorted(big, key=lambda c: c["market_cap_change_24h"], reverse=True)]}


def cg_trending():
    j = get(f"{CG}/search/trending").json()
    out = []
    for c in (j.get("coins") or [])[:15]:
        it = c.get("item") or {}
        d = it.get("data") or {}
        ch = (d.get("price_change_percentage_24h") or {}).get("usd")
        out.append({"s": (it.get("symbol") or "").upper(), "n": it.get("name"), "r": it.get("market_cap_rank"),
                    "c": round(ch, 2) if ch is not None else None})
    return out


def fear_greed():
    data = get("https://api.alternative.me/fng/?limit=400&format=json").json()["data"]
    return sorted([datetime.fromtimestamp(int(x["timestamp"]), timezone.utc).date().isoformat(), int(x["value"]),
                   x.get("value_classification", "")] for x in data)


def stablecoins():
    out = []
    for r in get("https://stablecoins.llama.fi/stablecoincharts/all").json():
        v = (r.get("totalCirculatingUSD") or {}).get("peggedUSD")
        if v:
            out.append([datetime.fromtimestamp(int(r["date"]), timezone.utc).date().isoformat(), round(v / 1e9, 2)])
    return out[-KEEP_DAYS:]


def defi_tvl():
    out = [[datetime.fromtimestamp(int(r["date"]), timezone.utc).date().isoformat(), round(r["tvl"] / 1e9, 2)]
           for r in get("https://api.llama.fi/v2/historicalChainTvl").json()]
    return out[-KEEP_DAYS:]


def okx_one(c):
    """코인 하나의 OKX 무기한 선물: 펀딩비·미결제약정·롱숏 비율. 못 받은 칸은 비워 둬요"""
    inst = f"{c}-USDT-SWAP"
    d = {}
    try:
        f = get(f"https://www.okx.com/api/v5/public/funding-rate?instId={inst}").json()["data"][0]
        d["fund"] = round(float(f["fundingRate"]) * 100, 4)  # 8시간 %
        d["fund_y"] = round(float(f["fundingRate"]) * 3 * 365 * 100, 1)
    except Exception as e:  # noqa: BLE001
        log("  펀딩비", c, e)
    try:
        o = get(f"https://www.okx.com/api/v5/public/open-interest?instType=SWAP&instId={inst}").json()["data"][0]
        d["oi"] = float(o.get("oiUsd") or 0) or None
    except Exception as e:  # noqa: BLE001
        log("  미결제약정", c, e)
    try:
        rows = get(f"https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio?ccy={c}&period=1D").json()["data"]
        d["ls"] = [[datetime.fromtimestamp(int(t) / 1000, timezone.utc).date().isoformat(), round(float(v), 2)] for t, v in rows[:60]][::-1]
    except Exception as e:  # noqa: BLE001
        log("  롱숏", c, e)
    return d


def okx_deriv():
    out = {}
    for c in ("BTC", "ETH", "XRP", "SOL"):
        d = okx_one(c)
        out[c] = d
        time.sleep(0.5)
    if not any(out.values()):
        raise RuntimeError("OKX 응답 없음")
    return out


def btc_network():
    """비트코인 네트워크 (mempool.space): 해시레이트(채굴 힘) 3달, 난이도 조정 예상, 수수료"""
    out = {}
    h = get("https://mempool.space/api/v1/mining/hashrate/3m").json()
    out["hash"] = [[datetime.fromtimestamp(x["timestamp"], timezone.utc).date().isoformat(), round(x["avgHashrate"] / 1e18, 1)]
                   for x in h.get("hashrates", [])]  # EH/s
    out["diff_now"] = h.get("currentDifficulty")
    try:
        d = get("https://mempool.space/api/v1/difficulty-adjustment").json()
        out["adj"] = {"chg": round(d.get("difficultyChange", 0), 2), "prog": round(d.get("progressPercent", 0), 1),
                      "left": d.get("remainingBlocks"), "eta": d.get("estimatedRetargetDate"), "prev": round(d.get("previousRetarget", 0), 2)}
    except Exception as e:  # noqa: BLE001
        log("  난이도", e)
    try:
        f = get("https://mempool.space/api/v1/fees/recommended").json()
        out["fee"] = {"fast": f.get("fastestFee"), "hour": f.get("hourFee"), "min": f.get("minimumFee")}
    except Exception as e:  # noqa: BLE001
        log("  수수료", e)
    try:
        m = get("https://mempool.space/api/mempool").json()
        out["mempool"] = {"n": m.get("count"), "vmb": round((m.get("vsize") or 0) / 1e6, 1)}
    except Exception as e:  # noqa: BLE001
        log("  대기 거래", e)
    return out


def dvol():
    """옵션 시장이 예상하는 30일 변동성 (Deribit DVOL, 연 %) — 클수록 큰 흔들림을 예상"""
    out = {}
    end = int(time.time() * 1000)
    start = end - 200 * 86400 * 1000
    for c in ("BTC", "ETH"):
        j = get(f"https://www.deribit.com/api/v2/public/get_volatility_index_data?currency={c}&start_timestamp={start}&end_timestamp={end}&resolution=1D").json()
        rows = (j.get("result") or {}).get("data") or []
        out[c] = [[datetime.fromtimestamp(r[0] / 1000, timezone.utc).date().isoformat(), round(r[4], 1)] for r in rows]
        time.sleep(0.5)
    return out


def cb_premium():
    """코인베이스 프리미엄: 미국 코인베이스(달러) 가격이 해외 거래소(OKX, 테더) 보다 비싼 정도 — 미국 쪽 매수 힘"""
    cb = float(get("https://api.exchange.coinbase.com/products/BTC-USD/ticker").json()["price"])
    ok = float(get("https://www.okx.com/api/v5/market/ticker?instId=BTC-USDT").json()["data"][0]["last"])
    try:
        usdt = float(get("https://www.okx.com/api/v5/market/ticker?instId=USDT-USD").json()["data"][0]["last"])
    except Exception:  # noqa: BLE001
        usdt = 1.0
    return {"cb": cb, "okx": ok, "pct": round((cb / (ok * usdt) - 1) * 100, 3)}


def stable_kinds():
    j = get("https://stablecoins.llama.fi/stablecoins?includePrices=true").json()
    out = []
    for a in j.get("peggedAssets", []):
        now = (a.get("circulating") or {}).get("peggedUSD")
        if not now or now < 5e8:
            continue
        w = (a.get("circulatingPrevWeek") or {}).get("peggedUSD")
        m = (a.get("circulatingPrevMonth") or {}).get("peggedUSD")
        out.append({"s": a.get("symbol"), "n": a.get("name"), "v": round(now / 1e8), "w": round((now - w) / 1e8, 1) if w else None,
                    "m": round((now - m) / 1e8, 1) if m else None, "peg": a.get("price")})
    out.sort(key=lambda x: x["v"], reverse=True)
    return out[:12]


def defi_more():
    """DefiLlama: 탈중앙 거래소(DEX) 거래량, 체인별 예치금"""
    out = {}
    d = get("https://api.llama.fi/overview/dexs?excludeTotalDataChart=false&excludeTotalDataChartBreakdown=true&dataType=dailyVolume").json()
    out["dex"] = {"d1": d.get("total24h"), "d7": d.get("total7d"), "c1": d.get("change_1d"), "c7": d.get("change_7dover7d") or d.get("change_7d"),
                  "ser": [[datetime.fromtimestamp(int(t), timezone.utc).date().isoformat(), round(v / 1e8)] for t, v in (d.get("totalDataChart") or [])][-180:],
                  "top": [{"n": p.get("displayName") or p.get("name"), "v": p.get("total24h"), "c": p.get("change_1d")}
                          for p in sorted(d.get("protocols") or [], key=lambda p: p.get("total24h") or 0, reverse=True)[:8]]}
    ch = get("https://api.llama.fi/v2/chains").json()
    out["chains"] = [{"n": c.get("name"), "v": round((c.get("tvl") or 0) / 1e8)} for c in sorted(ch, key=lambda c: c.get("tvl") or 0, reverse=True)[:10]]
    return out


def _f(x):
    try:
        return float(re.sub(r"[^0-9.\-]", "", x))
    except ValueError:
        return None


def bitbo():
    """bitbo.io 비트코인 보유처: 갈래별 합계, ETF별·나라별 보유량 (공시 기준)"""
    soup = BeautifulSoup(get("https://bitbo.io/treasuries/", timeout=(10, 40)).text, "html.parser")
    rows_of = lambda t: [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])] for tr in t.find_all("tr")]  # noqa: E731
    cats, etfs, govs = [], [], []
    for t in soup.find_all("table"):
        R = rows_of(t)
        if not R or len(R) < 2:
            continue
        head = " | ".join(R[0]).lower()
        if head.startswith("category"):
            cats = [{"n": r[0], "btc": _f(r[1]), "pct": _f(r[3]) if len(r) > 3 else None} for r in R[1:] if len(r) >= 2]
        elif "symbol" in head and any(re.search(r"iShares|Trust|ETF|Fund", r[0]) for r in R[1:4]) and not etfs:
            bi = next(i for i, h in enumerate(R[0]) if "# of BTC" in h)
            etfs = [{"n": r[0], "s": r[2].split(":")[0] if len(r) > 2 else "", "btc": _f(r[bi])} for r in R[1:] if len(r) > bi]
        elif "symbol" not in head and R[1] and R[1][0] in ("USA", "China", "United States") and not govs:
            bi = next(i for i, h in enumerate(R[0]) if "# of BTC" in h)
            govs = [{"n": r[0], "btc": _f(r[bi])} for r in R[1:] if len(r) > bi]
    if not (cats or etfs):
        raise RuntimeError("표를 못 찾음")
    return {"cats": cats, "etfs": [e for e in etfs if e["btc"]][:30], "govs": [g for g in govs if g["btc"]][:12]}


def bithumb():
    j = get("https://api.bithumb.com/public/ticker/ALL_KRW").json()["data"]
    tot = sum(float(v.get("acc_trade_value_24H") or 0) for k, v in j.items() if isinstance(v, dict))
    return {"total": round(tot / 1e8)}


# ---------------- 2) 국내 시장 (업비트) ----------------
def upbit(old_kr):
    mk = get("https://api.upbit.com/v1/market/all?isDetails=true").json()
    krw = {m["market"]: m for m in mk if m["market"].startswith("KRW-")}
    tick = []
    names = list(krw)
    for i in range(0, len(names), 100):
        tick += get("https://api.upbit.com/v1/ticker?markets=" + ",".join(names[i:i + 100])).json()
        time.sleep(0.3)
    tick.sort(key=lambda t: t["acc_trade_price_24h"], reverse=True)
    total = sum(t["acc_trade_price_24h"] for t in tick)
    top = [{"m": t["market"][4:], "n": krw[t["market"]]["korean_name"], "p": t["trade_price"],
            "c": round(t["signed_change_rate"] * 100, 2), "v": round(t["acc_trade_price_24h"] / 1e8)} for t in tick[:15]]
    up = sorted(tick, key=lambda t: t["signed_change_rate"], reverse=True)
    mv = lambda L: [{"m": t["market"][4:], "n": krw[t["market"]]["korean_name"], "c": round(t["signed_change_rate"] * 100, 2),  # noqa: E731
                     "v": round(t["acc_trade_price_24h"] / 1e8)} for t in L if t["acc_trade_price_24h"] > 3e8][:6]
    # 유의 종목(투자 유의) · 주의(가격 급변 등)
    warn, caut = [], []
    for m in krw.values():
        ev = m.get("market_event") or {}
        if ev.get("warning") or m.get("market_warning") == "CAUTION":
            warn.append(m["market"][4:])
        c = ev.get("caution") or {}
        if any(c.values()):
            caut.append([m["market"][4:], [k for k, v in c.items() if v]])
    nm = {m["market"][4:]: m["korean_name"] for m in krw.values()}
    events = list((old_kr or {}).get("events", []))
    old_w = set((old_kr or {}).get("warn", [])) if old_kr else set(warn)
    old_set = set((old_kr or {}).get("all", [])) if old_kr and old_kr.get("all") else set(nm)
    d = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    for s in sorted(set(warn) - old_w):
        events.insert(0, [d, "유의 지정", s, nm.get(s, s)])
    for s in sorted(old_w - set(warn)):
        events.insert(0, [d, "유의 해제", s, nm.get(s, s)])
    if len(old_set - set(nm)) > 10 or len(set(nm) - old_set) > 10:  # 한꺼번에 많이 바뀌면 자료 오류로 보고 비교하지 않음
        old_set = set(nm)
    for s in sorted(set(nm) - old_set):
        events.insert(0, [d, "원화 마켓 신규", s, nm.get(s, s)])
    for s in sorted(old_set - set(nm)):
        events.insert(0, [d, "원화 마켓 종료", s, s])
    px = {t["market"][4:]: [t["trade_price"], round(t["signed_change_rate"] * 100, 2), round(t["acc_trade_price_24h"] / 1e8)] for t in tick}
    return {"top": top, "up": mv(up), "down": mv(up[::-1]), "total": round(total / 1e8), "n": len(tick), "px": px,
            "warn": sorted(warn), "warn_n": {s: nm.get(s, s) for s in warn}, "caution": caut[:40],
            "events": events[:80], "all": sorted(nm), "names": nm}


def kimchi():
    up = get("https://api.upbit.com/v1/ticker?markets=KRW-BTC,KRW-USDT,KRW-ETH").json()
    p = {t["market"]: t["trade_price"] for t in up}
    cb = float(get("https://api.exchange.coinbase.com/products/BTC-USD/ticker").json()["price"])
    return {"btc_krw": p["KRW-BTC"], "usdt_krw": p["KRW-USDT"], "btc_usd": cb,
            "kimp": round((p["KRW-BTC"] / (cb * p["KRW-USDT"]) - 1) * 100, 2)}


def upbit_notices(old):
    j = get("https://api-manager.upbit.com/api/v1/announcements?os=web&page=1&per_page=30&category=all").json()
    rows = (j.get("data") or {}).get("notices") or (j.get("data") or {}).get("list") or []
    seen = {n["id"]: n for n in old or []}
    for n in rows:
        nid = n.get("id")
        if not nid:
            continue
        seen[nid] = {"id": nid, "t": n.get("title", ""), "c": n.get("category", ""),
                     "d": (n.get("first_listed_at") or n.get("listed_at") or n.get("created_at") or "")[:16].replace("T", " ")}
    return sorted(seen.values(), key=lambda n: n["d"], reverse=True)[:60]


# ---------------- 3) ETF 흐름 (Farside) ----------------
FARSIDE = {"BTC": "https://farside.co.uk/bitcoin-etf-flow-all-data/",
           "ETH": "https://farside.co.uk/ethereum-etf-flow-all-data/",
           "SOL": "https://farside.co.uk/sol/"}


def _num(s):
    s = s.strip().replace(",", "")
    if s in ("", "-"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    try:
        v = float(s.strip("()"))
    except ValueError:
        return None
    return -v if neg else v


def farside(url):
    soup = BeautifulSoup(get(url, timeout=(10, 40)).text, "html.parser")
    t = soup.select_one("table.etf") or soup.find("table")
    if not t:
        raise RuntimeError("표 없음")
    rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])] for tr in t.find_all("tr")]
    tick = None
    for r in rows:
        if len(r) > 2 and sum(bool(re.fullmatch(r"[A-Z]{2,6}", x)) for x in r[1:]) >= 2:
            tick = r
            break
    if not tick:
        raise RuntimeError("종목 줄 없음")
    out = []
    for r in rows:
        if not r or not re.fullmatch(r"\d{1,2} \w{3} \d{4}", r[0]):
            continue
        vals = [_num(x) for x in r[1:]]
        funds = {tick[i + 1]: v for i, v in enumerate(vals[:-1]) if i + 1 < len(tick) and tick[i + 1] and tick[i + 1] != "Total" and v is not None}
        if not funds:  # 아직 발표 전 (모두 '-')
            continue
        d = datetime.strptime(r[0], "%d %b %Y").date().isoformat()
        out.append([d, vals[-1], {k: v for k, v in funds.items() if v}])
    if not out:
        raise RuntimeError("날짜 줄 없음")
    cum = {}
    for r in out:
        for k, v in r[2].items():
            cum[k] = round(cum.get(k, 0) + v, 1)
    return {"rows": out[-KEEP_DAYS:], "cum": cum, "since": out[0][0], "funds": [x for x in tick[1:] if x and x != "Total"], "src": "Farside Investors", "unit": "백만 달러"}


def etf_all(old):
    out = {}
    for k, u in FARSIDE.items():
        try:
            out[k] = farside(u)
            log("  ETF", k, len(out[k]["rows"]), out[k]["rows"][-1][:2])
        except Exception as e:  # noqa: BLE001
            ERR["etf_" + k] = str(e)[:160]
            log("  ETF 실패", k, e)
            if (old or {}).get(k):
                out[k] = old[k]
                out[k]["stale"] = True
        time.sleep(2)
    try:  # XRP: 이미 모으는 xrp.json (XRP Insights)
        x = json.loads((ROOT / "docs" / "xrp.json").read_text(encoding="utf-8")).get("etf") or {}
        rows = [[r[0], round(r[4] / 1e6, 1) if r[4] is not None else None, {}] for r in x.get("totals", []) if r[4] is not None]
        if rows:
            F = x.get("funds") or {}
            byd = {}
            for tk, L in F.items():
                for r in L:
                    if r[2] is not None:
                        byd.setdefault(r[0], {})[tk] = round(r[2] / 1e6, 2)
            rows = [[d, v, byd.get(d, {})] for d, v, _ in rows]
            hold = {tk: {"x": L[-1][1], "usd": L[-1][4], "iss": L[-1][6], "d": L[-1][0]} for tk, L in F.items() if L}
            out["XRP"] = {"rows": rows[-KEEP_DAYS:], "funds": sorted(F), "src": "XRP Insights", "unit": "백만 달러", "hold": hold}
    except Exception as e:  # noqa: BLE001
        log("  XRP ETF", e)
    if not out:
        raise RuntimeError("ETF 자료 없음")
    return out


# ---------------- 4) 기업 보유 ----------------
def treasury():
    out = {}
    for coin in ("bitcoin", "ethereum"):
        j = get(f"{CG}/companies/public_treasury/{coin}").json()
        cs = j.get("companies") or []
        out[coin] = {"total": j.get("total_holdings"), "value": j.get("total_value_usd"),
                     "pct": j.get("market_cap_dominance"),
                     "top": [{"n": c.get("name"), "s": c.get("symbol"), "cty": c.get("country"), "h": c.get("total_holdings"),
                              "v": c.get("total_current_value_usd"), "pct": c.get("percentage_of_total_supply")} for c in cs[:15]]}
        time.sleep(3)
    return out


# ---------------- 5) 뉴스 분류 ----------------
KINDS = [  # (이름, 정규식) — 기사 하나가 여러 갈래에 들 수 있다
    ("법안·규제", r"법안|법률|입법|국회|의회|상원|하원|규제|감독|금융위|금감원|금융당국|당국|정무위|기재부|과세|세금|가이드라인|인가|라이선스|면허|제재|소송|판결|법원|검찰|수사|"
                 r"\bSEC\b|\bCFTC\b|\bOCC\b|\bFinCEN\b|\bIRS\b|\bMiCA\b|\bESMA\b|\bFSA\b|\bFCA\b|\bMAS\b|\bSFC\b|\bVARA\b|증권거래위원회|"
                 r"GENIUS|CLARITY|디지털자산기본법|가상자산이용자보호법|이용자보호법|특금법|\bbill\b|legislat|regulat|senate|congress|lawmaker|"
                 r"lawsuit|court|ruling|\bban(s|ned)?\b|licen[cs]e|tax(es|ation)?\b|sanction|enforcement|compliance|policy|framework|Atkins|앳킨스|"
                 r"executive order|행정명령|white house|백악관"),
    ("ETF", r"\bETFs?\b|\bETPs?\b|상장지수|현물 ?ETF|ETF 신청|ETF 승인|S-1|19b-4"),
    ("스테이블코인", r"스테이블 ?코인|stablecoin|\bUSDT\b|\bUSDC\b|테더|Tether|서클|Circle|RLUSD|원화 ?코인|원화 스테이블|PYUSD|USD1\b"),
    ("기관·기업", r"스트래티지|Strategy|MicroStrategy|세일러|Saylor|메타플래닛|Metaplanet|비트마인|BitMine|트레저리|treasury|DAT\b|기업 보유|"
                r"블랙록|BlackRock|피델리티|Fidelity|JP ?모건|JPMorgan|골드만|Goldman|모건스탠리|Morgan Stanley|뱅크오브아메리카|Bank of America|"
                r"Citi|씨티|Visa|비자|Mastercard|마스터카드|PayPal|페이팔|Stripe|스트라이프|테슬라|Tesla|국부펀드|연기금|pension|sovereign|institutional|기관 투자"),
    ("해킹·사고", r"해킹|해커|hack|exploit|탈취|도난|stolen|drain|사고|오류|장애|outage|중단|halt|러그|rug ?pull|사기|scam|fraud|보안 경고|취약점|vulnerab|피싱|phishing|자금 세탁|launder"),
    ("상장·상장폐지", r"신규 상장|상장 ?(예정|확정|공지)|상장폐지|상폐|거래지원|거래 지원|유의 ?종목|투자유의|원화 마켓|마켓 추가|lists?\b|listing|delist|에어드랍|airdrop"),
    ("업그레이드·일정", r"업그레이드|하드포크|메인넷|테스트넷|upgrade|hard ?fork|mainnet|testnet|언락|unlock|토큰 소각|burn|반감기|halving|"
                    r"예정|앞두고|다음 주|일정|발표 예정|scheduled|next week|week ahead|deadline|마감|\d{1,2}/\d{1,2} ?(전|까지|부터|재개|시행|종료)"),
    ("거시", r"연준|\bFed\b|FOMC|파월|Powell|금리|rate (cut|hike)|CPI|물가|인플레|inflation|관세|tariff|달러 ?인덱스|DXY|국채|treasury yield|고용|jobs report|payroll|"
            r"엔 ?캐리|BOJ|일본은행|경기 ?침체|recession|유동성|liquidity"),
    ("고래·온체인", r"고래|whale|온체인|on-?chain|거래소 (유입|유출|순유입|순유출)|exchange (in|out)flow|지갑|wallet|채굴|miner|해시레이트|hashrate|"
                 r"장기 보유자|long-term holder|realized|MVRV|SOPR|미결제약정|open interest|펀딩비|funding rate|청산|liquidat"),
]
KIND_RX = [(n, re.compile(r, re.I)) for n, r in KINDS]
MKT_RX = re.compile(r"비트코인|이더리움|리플|솔라나|도지|코인|가상자산|암호화폐|BTC|ETH|XRP|SOL|bitcoin|ether|crypto|altcoin|알트|가격|시세|급등|급락|반등|"
                    r"하락|상승|신고가|저점|돌파|붕괴|rally|surge|plunge|drop|slump|price|soar|tumble", re.I)

NATIONS = [
    ("한국", r"한국|국내|금융위|금감원|국회|정무위|기재부|국세청|디지털자산기본법|이용자보호법|특금법|원화|업비트|빗썸|코인원|코빗|고팍스|두나무|\bKorea|Seoul|서울"),
    ("미국", r"미국|美|(^|\s)미 |\bSEC\b|\bCFTC\b|\bOCC\b|\bIRS\b|FinCEN|GENIUS|CLARITY|상원|하원|의회|백악관|트럼프|Trump|\bU\.?S\.?\b|United States|America|Senate|Congress|White House|Washington|뉴욕|New York|Texas|텍사스|앳킨스|Atkins"),
    ("EU·유럽", r"유럽|\bEU\b|MiCA|ESMA|ECB|Europe|독일|프랑스|Germany|France"),
    ("영국", r"영국|英|\bUK\b|Britain|British|\bFCA\b|London|런던"),
    ("일본", r"일본|日|Japan|\bFSA\b|도쿄|Tokyo"),
    ("홍콩·중국", r"홍콩|중국|中|Hong Kong|China|Chinese|\bSFC\b|\bPBOC\b|인민은행"),
    ("싱가포르", r"싱가포르|Singapore|\bMAS\b"),
    ("중동", r"두바이|아랍에미리트|UAE|Dubai|Abu Dhabi|\bVARA\b|사우디|Saudi|바레인|Bahrain|카타르|Qatar"),
]
NAT_RX = [(n, re.compile(r, re.I)) for n, r in NATIONS]

# 운영사(거래소·발행사·재단·기업) — (이름, 종류, 정규식)
OPS = [
    ("업비트·두나무", "국내 거래소", r"업비트|Upbit|두나무|Dunamu"), ("빗썸", "국내 거래소", r"빗썸|Bithumb"), ("코인원", "국내 거래소", r"코인원|Coinone"),
    ("코빗", "국내 거래소", r"코빗|Korbit"), ("고팍스", "국내 거래소", r"고팍스|GOPAX"),
    ("바이낸스", "해외 거래소", r"바이낸스|Binance"), ("코인베이스", "해외 거래소", r"코인베이스|Coinbase"), ("OKX", "해외 거래소", r"\bOKX\b|오케이엑스"),
    ("바이비트", "해외 거래소", r"바이비트|Bybit"), ("크라켄", "해외 거래소", r"크라켄|Kraken"), ("로빈후드", "해외 거래소", r"로빈후드|Robinhood"),
    ("제미니", "해외 거래소", r"제미니|Gemini"), ("비트겟", "해외 거래소", r"비트겟|Bitget"), ("하이퍼리퀴드", "해외 거래소", r"하이퍼리퀴드|Hyperliquid"),
    ("크립토닷컴", "해외 거래소", r"크립토닷컴|Crypto\.com"), ("불리시", "해외 거래소", r"불리시|Bullish"), ("HTX", "해외 거래소", r"\bHTX\b|후오비|Huobi"),
    ("CME", "해외 거래소", r"\bCME\b"), ("폴리마켓", "해외 거래소", r"폴리마켓|Polymarket|칼시|Kalshi"),
    ("테더", "발행사·재단", r"테더|Tether"), ("서클", "발행사·재단", r"서클|Circle\b"), ("리플", "발행사·재단", r"(?<![가-힣])리플(?!레이|렛)|Ripple"),
    ("이더리움 재단", "발행사·재단", r"이더리움 재단|Ethereum Foundation|비탈릭|Vitalik"), ("솔라나 재단", "발행사·재단", r"솔라나 재단|Solana Foundation"),
    ("월드리버티(WLFI)", "발행사·재단", r"월드 ?리버티|World Liberty|WLFI"), ("팍소스", "발행사·재단", r"팍소스|Paxos"), ("에테나", "발행사·재단", r"에테나|Ethena"),
    ("스트래티지", "보유 기업", r"스트래티지|\bStrategy\b|MicroStrategy|세일러|Saylor"), ("메타플래닛", "보유 기업", r"메타플래닛|Metaplanet"),
    ("비트마인", "보유 기업", r"비트마인|BitMine"), ("테슬라", "보유 기업", r"테슬라|Tesla"), ("트럼프 미디어", "보유 기업", r"트럼프 미디어|Trump Media"),
    ("블랙록", "자산운용", r"블랙록|BlackRock|IBIT\b|ETHA\b"), ("피델리티", "자산운용", r"피델리티|Fidelity|FBTC\b"), ("그레이스케일", "자산운용", r"그레이스케일|Grayscale|GBTC\b"),
    ("비트와이즈", "자산운용", r"비트와이즈|Bitwise"), ("반에크", "자산운용", r"반에크|VanEck"), ("아크인베스트", "자산운용", r"아크 ?인베스트|ARK Invest|캐시 ?우드|Cathie Wood"),
]
OPS_RX = [(n, k, re.compile(r, re.I)) for n, k, r in OPS]
LAWS = [  # 법안 이름 (가나다 아님, 보이는 순서)
    ("디지털자산기본법", r"디지털자산 ?기본법|디지털자산법"), ("가상자산이용자보호법", r"가상자산 ?이용자 ?보호법|이용자보호법|2단계 입법"),
    ("원화 스테이블코인", r"원화 ?스테이블|원화 ?코인|원화 기반 스테이블"), ("가상자산 과세", r"(가상자산|코인|암호화폐) ?(과세|세금)|과세 유예"),
    ("법인 계좌·현물 ETF(한국)", r"법인 ?계좌|법인 투자|국내 (현물 )?ETF|비트코인 ETF 국내|현물 ETF 도입"),
    ("CLARITY 법(시장구조)", r"CLARITY|클래리티|market structure|시장 ?구조 ?법"), ("GENIUS 법(스테이블코인)", r"GENIUS|지니어스"),
    ("반CBDC 법", r"Anti-?CBDC|반 ?CBDC"), ("비트코인 전략 비축", r"전략 ?비축|strategic (bitcoin )?reserve|BITCOIN Act|비트코인 비축"),
    ("미 SEC 규칙", r"\bSEC\b.{0,30}(rule|exemption|guidance|규칙|면제|지침)|innovation exemption|혁신 면제"),
    ("MiCA(유럽)", r"MiCA"), ("토큰증권(STO)", r"토큰 ?증권|\bSTO\b|tokeni[sz]ed securities"),
    ("거래소 대주주 지분 제한", r"대주주 지분|지분 제한|소유 분산"), ("세금 보고(CARF 등)", r"CARF|1099-DA|세금 보고|tax reporting"),
]
LAW_RX = [(n, re.compile(r, re.I)) for n, r in LAWS]
CORE = [("BTC", "비트코인", r"비트코인|\bBTC\b|bitcoin|IBIT\b|FBTC\b|GBTC\b|사토시|Satoshi"),
        ("ETH", "이더리움", r"이더리움|\bETH\b|ethereum|\bether\b|ETHA\b|비탈릭|Vitalik"),
        ("XRP", "XRP", r"\bXRP\b|(?<![가-힣])리플(?!레이|렛)|Ripple|RLUSD|XRPL"),
        ("SOL", "솔라나", r"솔라나|\bSOL\b|solana")]
CORE_RX = [(k, re.compile(r, re.I)) for k, _, r in CORE]
# 화면 '코인 고르기'에서 사용자가 아무 코인이나 더할 수 있게, 핵심 4코인 밖의 코인도 기사 제목에서 꼬리표를 단다.
# 업비트 원화 코인(한글 이름·기호) + CoinGecko 상위 코인(영문 이름). 흔한 낱말과 겹치는 기호·이름은 뺀다.
# 여기 없는 코인(해외 코인 등)은 화면 cyRx 가 제목에서 직접 찾는다
TAG_SKIP_SYM = {"ETF", "SEC", "USD", "CEO", "CFO", "API", "NFT", "DAO", "IPO", "CPI", "GDP", "FED", "FOMC", "KRW", "EUR", "JPY",
                "AI", "ONE", "ALL", "NOT", "NEW", "BIG", "TOP", "HOT", "MOVE", "META", "OPEN", "GAS", "DEEP", "TRUMP", "HUNT",
                "CHZ2", "BOUNTY", "ZRO", "IQ", "UP", "OM", "ATH", "KITE", "SAFE", "SIGN", "LAYER", "WAVES", "STORJ", "PUNDIX", "SUN"}
TAG_SKIP_NAME = {"Near", "Gram", "Sign", "Safe", "Layer", "Move", "Open", "Hunt", "Kite", "Sun", "Deep", "Story", "Flow", "World",
                 "체인", "코인", "토큰", "사이버", "웨이브", "스토리", "메타", "오픈", "플로우", "에너지", "무브", "레이어", "사인", "세이프",
                 "썬", "트럼프", "헌트", "엘프", "아이", "파이", "디지털", "그래프", "비트", "골드", "실버", "월드", "스카이", "베이스", "카이토"}


def coin_rx(sym, ko="", en=""):
    """기사 제목에서 코인 하나를 찾는 정규식 (없으면 None). 기호는 대문자 그대로·3글자 이상, 한글 이름은 앞에 한글이 붙지 않을 때만"""
    parts = []
    if len(sym) >= 3 and sym not in TAG_SKIP_SYM and re.fullmatch(r"[0-9A-Z]+", sym):
        parts.append(r"(?<![0-9A-Za-z])" + re.escape(sym) + r"(?![0-9A-Za-z])")
    if ko and len(ko) >= 2 and ko not in TAG_SKIP_NAME and re.search("[가-힣]", ko):
        parts.append(r"(?<![가-힣])" + re.escape(ko))
    if en and len(en) >= 4 and en not in TAG_SKIP_NAME and en.upper() != sym:
        parts.append(r"(?<![0-9A-Za-z])" + re.escape(en) + r"(?![0-9A-Za-z])")
    return re.compile("|".join(parts)) if parts else None


def picks():
    """보드에서 고른 관심 코인(모든 아이디를 합친 것, 아이디는 없음): [{id, s, n}]. 기사 검색과 꼬리표에 써요. 모으는 일은 coinpool.py"""
    try:
        L = json.loads((ROOT / "docs" / "coin_list.json").read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError):
        return []
    return [x for x in L if x.get("s") and x["s"] not in {k for k, _, _ in CORE}]


def coin_tags(kr, coins):
    """[(기호, 한글 이름, 정규식)] — 핵심 4코인은 원래 넓은 규칙, 나머지는 coin_rx"""
    core_s = {k for k, _, _ in CORE}
    names = dict((kr or {}).get("names") or {})
    en = {c["s"]: c["n"] for c in coins or [] if c.get("s") and c.get("n")}
    for c in picks():
        en.setdefault(c["s"], c.get("en") or c.get("n") or "")
    out = [(k, nm, rx) for (k, nm, _), (_, rx) in zip(CORE, CORE_RX)]
    for s in sorted(set(names) | set(en)):
        if s in core_s:
            continue
        rx = coin_rx(s, names.get(s, ""), en.get(s, ""))
        if rx:
            out.append((s, names.get(s) or en.get(s) or s, rx))
    return out

Q_KO = ["가상자산 법안", "디지털자산기본법", "스테이블코인 법안", "가상자산 금융위", "가상자산 거래소 제재", "비트코인 ETF 순유입",
        "코인 상장폐지 유의종목", "가상자산 해킹", "업비트 빗썸", "비트코인 매입 기업", "가상자산 과세"]
Q_EN = ["crypto bill Senate", "CLARITY Act crypto", "SEC crypto rule", "stablecoin regulation", "bitcoin ETF flows",
        "ethereum ETF flows", "crypto exchange news", "crypto hack exploit", "bitcoin treasury company buys", "crypto regulation Europe Asia"]
CRYPTO_RX = re.compile(r"비트코인|이더리움|가상자산|암호화폐|코인|디지털자산|스테이블|블록체인|토큰|(?<![가-힣])리플(?!레이|렛)|솔라나|bitcoin|crypto|ether|stablecoin|"
                       r"blockchain|token|BTC|ETH|XRP|\bSOL\b|DeFi|디파이|NFT|web3|웹3|거래소|ETF", re.I)


def google(q, lang):
    hl = "hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "hl=en-US&gl=US&ceid=US:en"
    url = "https://news.google.com/rss/search?q=" + requests.utils.quote(q + " when:3d") + "&" + hl
    r = get(url, tries=2)
    out = []
    for e in feedparser.parse(r.content).entries[:40]:
        t = e.get("published_parsed")
        if not t:
            continue
        title = html.unescape(e.get("title", ""))
        src = ""
        m = re.search(r"\s+-\s+([^-]{2,40})$", title)
        if m:
            src, title = m.group(1).strip(), title[:m.start()].strip()
        out.append({"title": title, "url": e.get("link", ""), "source": src or "구글 뉴스",
                    "time": datetime.fromtimestamp(calendar.timegm(t), timezone.utc).isoformat()})
    return out


def norm_key(title):
    t = re.sub(r"^\s*[\[【(]|[\]】)]\s*$", "", title)
    return re.sub(r"[^0-9a-z가-힣]", "", t.lower())[:50]


CLASS_RX = [rx for _, rx in KIND_RX + NAT_RX + LAW_RX] + [rx for _, _, rx in OPS_RX] + [MKT_RX]


def classify(text):
    k = [n for n, rx in KIND_RX if rx.search(text)]
    if not k and MKT_RX.search(text):
        k = ["시장 흐름"]
    elif MKT_RX.search(text) and re.search(r"급등|급락|반등|폭락|폭등|신고가|저점|돌파|붕괴|\d+% ?(상승|하락|급등|급락)|rally|surge|plunge|slump|soar|tumble|rebound|record high|lowest", text, re.I):
        k.append("시장 흐름")
    nat = [n for n, rx in NAT_RX if rx.search(text)] if "법안·규제" in k else []
    ops = [n for n, _, rx in OPS_RX if rx.search(text)]
    laws = [n for n, rx in LAW_RX if rx.search(text)]
    if laws and "법안·규제" not in k:
        k.insert(0, "법안·규제")
        nat = [n for n, rx in NAT_RX if rx.search(text)]
    if ops:
        k.append("운영사 동향")
    return k, nat, ops, laws


def pick_queries():
    """관심 코인마다 기사 검색 하나 (한글 이름이 있으면 한글로). 흔한 낱말과 겹치는 이름은 '코인'·'crypto' 를 붙여 좁혀요"""
    return [f'"{c["n"]}" 코인' if re.search("[가-힣]", c.get("n") or "") else f'"{c.get("n") or c["s"]}" crypto' for c in picks()]


def collect_news(old, tags=None):
    old = tgkeep.keep(old)  # 수집 목록에서 뺀 텔레그램 채널의 글은 남기지 않아요
    items = {i["id"]: i for i in old}
    keys = {norm_key(i["title"]) for i in old}
    got = fails = 0
    mine = {c["s"] for c in picks()}
    prx = [rx for k, _, rx in tags or [] if k in mine]

    def add(r):
        nonlocal got
        title = excerpt.headline(r["title"], r.get("source"))
        title = re.sub(r"^\[(.+)\]$", r"\1", title)
        if not title or tgkeep.gone(r.get("source")) or not (CRYPTO_RX.search(title + " " + r.get("summary", "")[:200] + " " + " ".join(r.get("kw") or [])) or any(x.search(title) for x in prx)):
            return
        key = norm_key(title)
        if not key or key in keys:
            return
        keys.add(key)
        iid = hashlib.md5(key.encode()).hexdigest()[:12]
        items[iid] = {"id": iid, "title": title, "url": r.get("url", ""), "source": r.get("source", ""), "time": r["time"],
                      **({"kw": r["kw"][:3]} if r.get("kw") and len(title) < 25 else {})}
        got += 1

    try:
        news = json.loads((ROOT / "docs" / "news.json").read_text(encoding="utf-8")).get("items", [])
        for n in tgkeep.keep(news):
            if n.get("market") == "가상자산":
                add({"title": n["title"], "url": n.get("url") or n.get("link", ""), "source": n.get("source", ""),
                     "time": n["time"], "summary": n.get("summary", ""), "kw": n.get("kw")})
    except Exception as e:  # noqa: BLE001
        log("  news.json", e)
    Q = Q_KO + Q_EN + pick_queries()
    for q in Q:
        try:
            for r in google(q, "ko" if re.search("[가-힣]", q) else "en"):
                add(r)
        except Exception:  # noqa: BLE001
            fails += 1
        time.sleep(1.2)
    log("  뉴스 새로", got, "검색 실패", fails)
    if fails > len(Q) // 2:
        ERR["news_google"] = f"구글 뉴스 검색 {fails}개 실패"
    now = datetime.now(timezone.utc)
    cut = (now - timedelta(days=NEWS_DAYS)).isoformat()
    cut_mkt = (now - timedelta(days=4)).isoformat()
    L = []
    for it in sorted(items.values(), key=lambda i: i["time"], reverse=True):
        if it["time"] < cut or it["time"] > (now + timedelta(hours=1)).isoformat():
            continue
        # 남의 글은 남기지 않는다 (2026-12-28). 전에 남긴 앞부분은 짧은 제목일 때만 분류 낱말로 바꾸고 지운다
        s = it.pop("sum", "")
        if s and len(it["title"]) < 25 and not permits.no_kw(it.get("url")):
            it["kw"] = list(dict.fromkeys(excerpt.words(s, it["title"], CLASS_RX + [rx for _, _, rx in tags or []]) + (it.get("kw") or [])))
        # 제목으로 나눈다 (받은 글은 여러 소식을 묶은 것이 많아 엉뚱한 갈래가 붙음). 제목이 아주 짧을 때만 남긴 낱말을 더한다
        txt = " ".join([it["title"], *(it.get("kw") or [])])
        it["k"], it["nat"], it["ops"], it["law"] = classify(txt)
        it["coin"] = [k for k, _, rx in tags or [(k, "", rx) for k, rx in CORE_RX] if rx.search(txt)]
        if not it["k"]:
            continue
        if it["k"] == ["시장 흐름"] and it["time"] < cut_mkt:  # 단순 시세 기사는 4일만
            continue
        L.append(it)
    return L


def load_archive():
    """지난 기사 파일 (아직 없으면 빈 목록)"""
    return json.loads(ARC.read_text(encoding="utf-8"))["news"] if ARC.exists() else []


def split_news(news, arc, now=None, force=False):
    """(최근 기사, 새 지난 기사 목록 또는 None). 최근에서 빠질 기사가 지난 파일에 없을 때만 다시 써서 저장을 줄인다"""
    now = now or datetime.now(timezone.utc)
    day = lambda n: (now - timedelta(days=n)).isoformat()  # noqa: E731
    recent = [x for x in news if x["time"] >= day(RECENT_DAYS)][:NEWS_MAX]
    keep, have = {x["id"] for x in recent}, {x["id"] for x in arc}
    old_ok = lambda x: x["time"] >= day(NEWS_DAYS) and x["k"] != ["시장 흐름"]  # noqa: E731
    if not force and arc and all(x["id"] in have for x in news if x["id"] not in keep and old_ok(x)):
        return recent, None
    # 단순 시세 기사는 여기서도 4일만 보관하는 규칙을 지킨다. 요약은 화면에 쓰지 않아 뺀다
    A = {x["id"]: {k: v for k, v in x.items() if k != "sum" and v != []} for x in [*arc, *news]
         if old_ok(x) and (x["time"] < day(ARC_FROM) or x["id"] not in keep)}
    return recent, sorted(A.values(), key=lambda x: x["time"], reverse=True)[:ARC_MAX]


# ---------------- 요약 ----------------
def pct(a, b):
    return None if not a or not b else round((b / a - 1) * 100, 2)


def ago(series, days):
    """[[날짜, 값], ...] 에서 days 일 전(또는 그 전 가장 가까운) 값"""
    if not series:
        return None
    d = (datetime.fromisoformat(series[-1][0]) - timedelta(days=days)).date().isoformat()
    prev = [r for r in series if r[0] <= d]
    return prev[-1][1] if prev else None


def etf_sum(e, n):
    rows = [r for r in e["rows"] if r[1] is not None]
    return round(sum(r[1] for r in rows[-n:]), 1) if rows else None


# ---------------- 긴 기간(3개월·6개월·1년) 비교 (2026-12-22 사용자 요청) ----------------
LONG = [("3개월", 90), ("6개월", 180), ("1년", 365)]
PX_URL = "https://www.okx.com/api/v5/market/candles"
PX_AGE = 6  # 시간


def px_daily():
    """핵심 4코인의 하루 종가(UTC, USDT) 약 400일. 하나라도 못 받으면 실패로 두고 지난 값을 쓴다"""
    out = {}
    for c, _, _ in CORE:
        rows, after = {}, ""
        for _ in range(2):
            d = get(f"{PX_URL}?instId={c}-USDT&bar=1Dutc&limit=300{after}").json().get("data") or []
            for r in d:
                rows[datetime.fromtimestamp(int(r[0]) / 1000, timezone.utc).date().isoformat()] = float(r[4])
            if len(d) < 300:
                break
            after = f"&after={d[-1][0]}"
            time.sleep(0.2)
        if not rows:
            raise RuntimeError(f"{c} 일봉 없음")
        out[c] = [[k, rows[k]] for k in sorted(rows)][-KEEP_DAYS:]
    return {"as_of_timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), "max_age_hours": PX_AGE,
            "source_tier": "aggregator_api", "source_url": PX_URL, "rows": out}


def since(series, days, slack=5):
    """days 일 전 값. 기록이 거기까지 없거나 slack 일 넘게 비었으면 None(추정하지 않음)"""
    if not series:
        return None
    d = datetime.fromisoformat(series[-1][0]) - timedelta(days=days)
    prev = [r for r in series if r[0] <= d.date().isoformat()]
    return prev[-1][1] if prev and (d - datetime.fromisoformat(prev[-1][0])).days <= slack else None


def etf_since(e, days, slack=7):
    """days 일 동안의 ETF 순유입 합(백만 달러). 기록이 그보다 늦게 시작하면 None"""
    rows = [r for r in (e or {}).get("rows") or [] if r[1] is not None]
    if not rows:
        return None
    d = datetime.fromisoformat(rows[-1][0]) - timedelta(days=days)
    if datetime.fromisoformat(rows[0][0]) > d + timedelta(days=slack):
        return None
    return round(sum(r[1] for r in rows if r[0] > d.date().isoformat()), 1)


def long_periods(o):
    """기간마다 4코인 등락·ETF·스테이블코인·공포탐욕과, 화면·음성이 함께 쓰는 문장"""
    P = o.get("px") or {}
    st, fg = o.get("stable") or [], [[r[0], r[1]] for r in o.get("fng") or []]
    out = {}
    for p, n in LONG:
        px = {}
        for k, _, _ in CORE:
            s = (P.get("rows") or {}).get(k) or []
            px[k] = pct(since(s, n), s[-1][1]) if s else None
        etf = {k: etf_since((o.get("etf") or {}).get(k), n) for k, _, _ in CORE}
        s0, f0 = since(st, n), since(fg, n)
        ds = round((st[-1][1] - s0) * 10) if s0 is not None else None
        T = []
        have = [(nm, px[k]) for k, nm, _ in CORE if px[k] is not None]
        if have:
            T.append(", ".join(f"{nm}{jo(nm, '은', '는')} {moved(v, 1, '어요' if i == len(have) - 1 else '고')}" for i, (nm, v) in enumerate(have)) + ".")
        for nm in [nm for k, nm, _ in CORE if px[k] is None]:
            T.append(f"{nm} 가격은 {p} 전 기록이 없어 비교하지 못했어요.")
        for k, nm, _ in CORE:
            if etf[k] is not None:
                T.append(f"{nm} ETF는 {flow_say(etf[k])}" + ("." if round(etf[k]) == 0 else "이에요."))
        gone = [nm for k, nm, _ in CORE if etf[k] is None]
        if gone:
            T.append(f"{'·'.join(gone)} ETF는 {p}치 기록이 없어 뺐어요.")
        if ds is not None:
            T.append("스테이블코인 공급은 거의 그대로예요." if ds == 0 else f"스테이블코인 공급은 {abs(ds):,}억 달러 {'늘었어요' if ds > 0 else '줄었어요'}.")
        if f0 is not None:
            T.append(f"공포·탐욕 지수는 {f0}에서 {fg[-1][1]}{jo(fg[-1][1], '으로', '로')} 바뀌었어요." if f0 != fg[-1][1] else f"공포·탐욕 지수는 {f0}{jo(f0, '으로', '로')} 그때와 같아요.")
        out[p] = {"days": n, "px": px, "etf": etf, "stable": ds, "fng": [f0, fg[-1][1]] if f0 is not None else None, "text": " ".join(T)}
    return {**{k: P.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")}, "periods": out}


def core(o, who=None):
    """핵심 4코인(비트코인·이더리움·XRP·솔라나): 수집한 모든 자료를 코인별로 모아 한눈에.
    who=[(기호, 이름)] 을 주면 그 코인들로 (coinpool.py 의 관심 코인 카드)"""
    coins = {c["s"]: c for c in o.get("coins") or []}
    kr = (o.get("kr") or {}).get("px") or {}
    fx = (o.get("kimchi") or {}).get("usdt_krw")
    E, D, dv = o.get("etf") or {}, o.get("deriv") or {}, o.get("dvol") or {}
    cut = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    cut7 = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    N = o.get("news") or []
    out = []
    for k, nm in who or [(k, nm) for k, nm, _ in CORE]:
        c = coins.get(k) or {}
        u = kr.get(k)
        x = {"s": k, "n": nm, "p": c.get("p"), "h1": c.get("h1"), "d1": c.get("d1"), "d7": c.get("d7"), "d30": c.get("d30"),
             "mc": c.get("mc"), "r": c.get("r"), "ath": c.get("ath"), "sp": c.get("sp"), "v": c.get("v")}
        if u:
            x["krw"], x["krw_c"], x["krw_v"] = u[0], u[1], u[2]
            if fx and c.get("p"):
                x["kimp"] = round((u[0] / (c["p"] * fx) - 1) * 100, 2)
        e = E.get(k)
        if e:
            rows = [r for r in e["rows"] if r[1] is not None]
            if rows:
                x["etf"] = {"d": rows[-1][0], "d1": rows[-1][1], "d5": round(sum(r[1] for r in rows[-5:]), 1),
                            "d20": round(sum(r[1] for r in rows[-20:]), 1)}
        d = D.get(k) or {}
        x["fund_y"], x["oi"] = d.get("fund_y"), d.get("oi")
        if d.get("ls"):
            x["ls"] = d["ls"][-1][1]
        if dv.get(k):
            x["dvol"] = dv[k][-1][1]
        n1 = [n for n in N if k in n.get("coin", []) and n["time"] >= cut]
        n7 = [n for n in N if k in n.get("coin", []) and n["time"] >= cut7]
        x["news1"], x["news7"] = len(n1), len(n7)
        x["kinds"] = dict(Counter(t for n in n7 for t in n["k"] if t != "시장 흐름").most_common(4))
        x["heads"] = [{"t": n["title"], "u": n.get("url", ""), "k": [t for t in n["k"] if t != "시장 흐름"][:2]}
                      for n in sorted(n1 or n7, key=lambda n: (n["k"] == ["시장 흐름"], -len(n["k"])))[:3]]
        # 한 줄 정리 (말로 풀어 쓴 문장들)
        L = []
        if x["p"] is not None:
            pp = x["p"]
            ps = f"{pp:,.0f}" if pp >= 100 else f"{pp:,.2f}" if pp >= 1 else f"{pp:.4f}"
            L.append(f"{nm}{jo(nm, '은', '는')} {ps}달러예요.")
            L.append(periods_say([("24시간", x.get("d1")), ("7일", x.get("d7"))]))
        if x.get("kimp") is not None:
            L.append(f"김치 프리미엄은 {signed(x['kimp'])}예요.")
        if x.get("etf"):
            e5 = x["etf"]["d5"]
            L.append(f"ETF는 5일 동안 {flow_say(e5)}" + ("." if round(e5) == 0 else "이에요."))
        if x.get("fund_y") is not None:
            L.append(f"펀딩비는 연 {signed(x['fund_y'], 0)}예요.")
        L.append(f"뉴스 기사는 24시간 동안 {x['news1']}건이 확인됐어요.")
        x["line"] = " ".join(t for t in L if t)
        out.append(x)
    return out


def summary(o):
    L, sig = [], []  # sig: (방향 +1/-1/0, 이름, 설명)
    g, coins = o.get("global") or {}, o.get("coins") or []
    btc = next((c for c in coins if c["s"] == "BTC"), None)
    eth = next((c for c in coins if c["s"] == "ETH"), None)
    if g:
        L.append(f"전체 가상자산 시가총액은 {g['mcap'] / 1e12:.2f}조 달러이고, 24시간 동안 {moved(g['chg24'], 1, '어요')}. "
                 f"비트코인 도미넌스, 그러니까 전체에서 비트코인이 차지하는 비중은 {g['btc_dom']:.1f}%예요.")
    if btc:
        L.append(f"비트코인은 {btc['p']:,.0f}달러예요. " + periods_say([("24시간", btc.get("d1")), ("7일", btc.get("d7")), ("30일", btc.get("d30"))])
                 + (f" 지금 가격은 최고가보다 {abs(btc['ath']):.0f}% 낮아요." if btc.get("ath") is not None and btc["ath"] < -0.5 else ""))
        sig.append((1 if (btc["d7"] or 0) > 3 else -1 if (btc["d7"] or 0) < -3 else 0, "비트코인 7일 흐름", f"{btc['d7']:+.1f}%"))
    if btc and eth and btc.get("d7") is not None and eth.get("d7") is not None:
        alts = [c for c in coins[:20] if c["s"] not in ("BTC",) and c.get("d7") is not None]
        beat = sum(1 for c in alts if c["d7"] > btc["d7"])
        L.append(f"상위 20개 코인 중 {beat}개가 7일 동안 비트코인보다 더 올랐어요(덜 내렸어요)." + (" 알트코인 쪽으로 돈이 도는 모습이에요." if beat >= len(alts) * 0.6 else " 비트코인 쪽이 더 강해요." if beat <= len(alts) * 0.4 else ""))
    for x in o.get("core") or []:
        if x["s"] != "BTC":
            L.append(x["line"])
    fg = o.get("fng") or []
    if fg:
        v, lb = fg[-1][1], fg[-1][2]
        w = ago([[r[0], r[1]] for r in fg], 7)
        lbk = {"Extreme Fear": "극단적 공포", "Fear": "공포", "Neutral": "중립", "Greed": "탐욕", "Extreme Greed": "극단적 탐욕"}.get(lb, lb)
        L.append(f"공포·탐욕 지수는 {v}{jo(v, '으로', '로')} '{lbk}' 구간이에요." + (f" 1주 전에는 {w}{jo(w, '이었어요', '였어요')}." if w is not None else ""))
        sig.append((1 if v <= 25 else -1 if v >= 75 else 0, "공포·탐욕", f"{v} {lbk}" + (" (역발상: 공포가 클 때 바닥이 나온 적이 많음)" if v <= 25 else " (과열 주의)" if v >= 75 else "")))
    st = o.get("stable") or []
    if st:
        m30 = ago(st, 30)
        ch = round(st[-1][1] - m30, 1) if m30 else None
        L.append(f"스테이블코인 공급은 {st[-1][1] * 10:,.0f}억 달러예요."
                 + ("" if ch is None else f" 30일 동안 {abs(ch * 10):,.0f}억 달러 {'늘었어요' if ch > 0 else '줄었어요'}." if round(ch * 10) else " 30일 동안 거의 그대로예요."))
        if ch is not None:
            sig.append((1 if ch > 1 else -1 if ch < -1 else 0, "스테이블코인 30일", f"{ch * 10:+,.0f}억 달러 ({'대기 자금 늘어남' if ch > 0 else '대기 자금 줄어듦'})"))
    E = o.get("etf") or {}
    for k in ("BTC", "ETH"):
        if E.get(k):
            rows = [r for r in E[k]["rows"] if r[1] is not None]
            if not rows:
                continue
            s5, s20 = etf_sum(E[k], 5), etf_sum(E[k], 20)
            streak = 0
            for r in reversed(rows):
                if not r[1]:
                    continue
                sg = 1 if r[1] > 0 else -1
                if streak == 0 or (streak > 0) == (sg > 0):
                    streak += sg
                else:
                    break
            nm = {"BTC": "비트코인", "ETH": "이더리움"}[k]
            dd = rows[-1][0]
            L.append(f"미국 {nm} 현물 ETF는 {int(dd[5:7])}월 {int(dd[8:10])}일 하루 동안 {flow_say(rows[-1][1])}이에요. "
                     f"최근 5거래일 동안은 {flow_say(s5)}, 20거래일 동안은 {flow_say(s20)}이에요."
                     + (f" {abs(streak)}일 연속 순{'유입' if streak > 0 else '유출'}이 이어지고 있어요." if abs(streak) >= 2 else ""))
            sig.append((1 if s5 > 0 else -1 if s5 < 0 else 0, f"{nm} ETF 5일", f"{s5:+,.0f}백만 달러"))
    D = o.get("deriv") or {}
    b = D.get("BTC") or {}
    if b.get("fund_y") is not None:
        L.append(f"비트코인 선물 펀딩비는 연으로 환산하면 {signed(b['fund_y'])}예요." + (" 롱, 그러니까 상승 베팅이 과열이에요." if b["fund_y"] > 25 else " 숏, 그러니까 하락 베팅이 더 많아요." if b["fund_y"] < 0 else ""))
        sig.append((-1 if b["fund_y"] > 25 else 1 if b["fund_y"] < 0 else 0, "펀딩비", f"연 {b['fund_y']:+.1f}%"))
    k = o.get("kimchi") or {}
    if k.get("kimp") is not None:
        L.append(f"김치 프리미엄은 {signed(k['kimp'], 2)}예요. 업비트 비트코인 값은 {k['btc_krw']:,.0f}원이에요.")
        sig.append((-1 if k["kimp"] > 5 else 0, "김치 프리미엄", f"{k['kimp']:+.2f}%" + (" (국내 과열)" if k["kimp"] > 5 else "")))
    cbp = o.get("cbp") or {}
    if cbp.get("pct") is not None:
        L.append(f"코인베이스 프리미엄은 {signed(cbp['pct'], 2)}예요." + (" 미국 투자자 매수가 강해요." if cbp["pct"] > 0.05 else " 미국 쪽 매수가 약해요." if cbp["pct"] < -0.05 else ""))
        sig.append((1 if cbp["pct"] > 0.05 else -1 if cbp["pct"] < -0.05 else 0, "코인베이스 프리미엄", f"{cbp['pct']:+.2f}%"))
    dv = (o.get("dvol") or {}).get("BTC") or []
    if dv:
        m = ago(dv, 30)
        L.append(f"비트코인 옵션 변동성(DVOL)은 {dv[-1][1]:.0f}{jo(f'{dv[-1][1]:.0f}', '이에요', '예요')}." + (f" 한 달 전에는 {m:.0f}{jo(f'{m:.0f}', '이었어요', '였어요')}." if m else "") + (" 큰 흔들림을 예상하고 있어요." if dv[-1][1] >= 60 else ""))
    hs = (o.get("net") or {}).get("hash") or []
    if len(hs) > 30:
        ch = pct(ago(hs, 30), hs[-1][1])
        if ch is not None:
            L.append(f"비트코인 해시레이트(채굴 힘)는 {hs[-1][1]:,.0f} 엑사해시예요. 30일 동안 {moved(ch, 1, '어요')}." + (" 채굴자 이탈 신호예요." if ch < -5 else ""))
            sig.append((-1 if ch < -5 else 1 if ch > 5 else 0, "해시레이트 30일", f"{ch:+.1f}%"))
    N = o.get("news") or []
    cut = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    day = [x for x in N if x["time"] >= cut]
    c = Counter(k for x in day for k in x["k"])
    if day:
        L.append("최근 24시간 동안 확인된 기사는 " + ", ".join(f"{k} {v}건" for k, v in c.most_common(6)) + " 순으로 많았어요.")
        laws = Counter(l for x in day for l in x["law"])
        if laws:
            L.append("법안 쪽에서는 " + ", ".join(f"{k} {v}건" for k, v in laws.most_common(3)) + "이 화제였어요.")
        ops = Counter(l for x in day for l in x["ops"])
        if ops:
            L.append("기사에 많이 나온 운영사는 " + ", ".join(f"{k} {v}건" for k, v in ops.most_common(4)) + "이에요.")
    sc = sum(s[0] for s in sig)
    level = "우호적" if sc >= 2 else "경계" if sc <= -2 else "중립"
    return {"lines": L, "signals": sig, "level": level, "score": sc}


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        old = {}
    o = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    o["global"] = run("global", cg_global, old.get("global"))
    time.sleep(3)
    o["coins"] = run("coins", cg_coins, old.get("coins"))
    time.sleep(3)
    o["sectors"] = run("sectors", cg_sectors, old.get("sectors"))
    time.sleep(3)
    hr = datetime.now(timezone.utc).hour
    o["treasury"] = old.get("treasury")  # 하루 몇 번
    if not o["treasury"] or hr % 6 == 0 or old.get("treasury_at", "")[:10] != o["updated"][:10]:
        t = run("treasury", treasury, None)
        if t:
            o["treasury"], o["treasury_at"] = t, o["updated"]
        else:
            o["treasury_at"] = old.get("treasury_at", "")
    else:
        o["treasury_at"] = old.get("treasury_at", "")
    o["trending"] = run("trending", cg_trending, old.get("trending"))
    o["fng"] = run("fng", fear_greed, old.get("fng"))
    o["net"] = run("btc_network", btc_network, old.get("net"))
    o["dvol"] = run("dvol", dvol, old.get("dvol"))
    o["cbp"] = run("cb_premium", cb_premium, old.get("cbp"))
    o["stables"] = run("stable_kinds", stable_kinds, old.get("stables"))
    o["defi"] = run("defi_more", defi_more, old.get("defi"))
    o["bithumb"] = run("bithumb", bithumb, old.get("bithumb"))
    if not old.get("bitbo") or hr % 4 == 0 or (old.get("bitbo_at") or "")[:10] != o["updated"][:10]:
        b = run("bitbo", bitbo, None)
        o["bitbo"], o["bitbo_at"] = (b, o["updated"]) if b else (old.get("bitbo"), old.get("bitbo_at"))
    else:
        o["bitbo"], o["bitbo_at"] = old.get("bitbo"), old.get("bitbo_at")
    o["stable"] = run("stable", stablecoins, old.get("stable"))
    o["tvl"] = run("tvl", defi_tvl, old.get("tvl"))
    o["deriv"] = run("deriv", okx_deriv, old.get("deriv"))
    o["kimchi"] = run("kimchi", kimchi, old.get("kimchi"))
    o["kr"] = run("upbit", lambda: upbit(old.get("kr")), old.get("kr"))
    # 업비트 공지 API 는 GitHub Actions 에서 403(차단)이라 쓰지 않는다. 유의 종목·원화 마켓 변화는 upbit() 가 30분마다 비교해 잡는다
    o["etf"] = run("etf", lambda: etf_all(old.get("etf")), old.get("etf"))
    tags = coin_tags(o.get("kr"), o.get("coins"))
    o["coin_tags"] = {k: nm for k, nm, _ in tags}  # 화면이 '이 코인은 수집기가 꼬리표를 단다'를 알 수 있게
    o["news"] = run("news", lambda: collect_news(old.get("news") or [], tags), old.get("news") or [])
    everything = o["news"]
    try:
        saved = load_archive()
        arc = tgkeep.keep(saved)
        o["news"], new_arc = split_news(everything, arc, force=not ARC.exists() or len(arc) < len(saved))
        if new_arc is not None:
            ARC.write_text(json.dumps({"updated": o["updated"], "news": new_arc}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            log("지난 기사", len(new_arc), "건", round(ARC.stat().st_size / 1024), "KB")
        o["news_from"] = min((x["time"] for x in [*o["news"], *(arc if new_arc is None else new_arc)]), default=None)
    except Exception as e:  # noqa: BLE001  지난 기사 파일이 깨졌으면 덮어쓰지 않고, 최근 파일에 모두 남겨 둔다
        ERR["news_archive"] = str(e)[:160]
        o["news_from"] = old.get("news_from")
    # 날마다 쌓기 (도미넌스·시가총액·김프처럼 과거값을 주지 않는 것 + 기사 수)
    days = old.get("days") or {}
    d = today()
    rec = days.get(d, {})
    g = o.get("global") or {}
    btc = next((c for c in o.get("coins") or [] if c["s"] == "BTC"), None)
    eth = next((c for c in o.get("coins") or [] if c["s"] == "ETH"), None)
    rec.update({k: v for k, v in {"mcap": round(g["mcap"] / 1e9, 1) if g else None, "dom": g.get("btc_dom"),
                                   "btc": btc and btc["p"], "eth": eth and eth["p"],
                                   "kimp": (o.get("kimchi") or {}).get("kimp"),
                                   "fund": ((o.get("deriv") or {}).get("BTC") or {}).get("fund_y"),
                                   "oi": ((o.get("deriv") or {}).get("BTC") or {}).get("oi"),
                                   "cbp": (o.get("cbp") or {}).get("pct"),
                                   "upv": (o.get("kr") or {}).get("total"), "bhv": (o.get("bithumb") or {}).get("total"),
                                   "etfb": sum(e["btc"] or 0 for e in ((o.get("bitbo") or {}).get("etfs") or [])) or None}.items() if v is not None})
    kst_day = lambda t: datetime.fromisoformat(t).astimezone(KST).date().isoformat()  # noqa: E731
    for dd in {kst_day(x["time"]) for x in o["news"]}:
        cnt = Counter(k for x in o["news"] if kst_day(x["time"]) == dd for k in x["k"])
        if cnt and (dd >= (datetime.now(KST) - timedelta(days=3)).date().isoformat() or "news" not in days.get(dd, {})):
            days.setdefault(dd, {})["news"] = dict(cnt)
    days[d] = {**days.get(d, {}), **rec}
    keep = (datetime.now(KST) - timedelta(days=KEEP_DAYS)).date().isoformat()
    o["days"] = {k: v for k, v in sorted(days.items()) if k >= keep}
    o["px"] = run("px_daily", px_daily, old.get("px"))
    o["long"] = run("long", lambda: long_periods(o), None)
    o["core"] = run("core", lambda: core(o), [])
    o["summary"] = summary(o)
    o["errors"] = ERR
    o["sources"] = {"비트코인 네트워크": "mempool.space", "옵션 변동성": "Deribit DVOL", "보유처(ETF·나라)": "bitbo.io", "DEX·체인": "DefiLlama", "빗썸": "빗썸 공개 API", "시장": "CoinGecko", "스테이블코인·디파이": "DefiLlama", "공포·탐욕": "alternative.me", "파생·긴 기간 가격": "OKX",
                    "국내": "업비트", "ETF": "Farside Investors · XRP Insights", "기업 보유": "CoinGecko", "뉴스": "보드 수집 뉴스 + 구글 뉴스"}
    OUT.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log("저장", round(OUT.stat().st_size / 1024), "KB, 실패:", ERR or "없음")


if __name__ == "__main__":
    main()
