"""📐 투자지표: 시장별 핵심 지표를 모아 '지금 어느 방향인지'와 해석을 docs/indicators.json 에 저장합니다.

  python collector/indicators.py

기초 자료 (모두 무료·키 없음)
  - 미국 연준 경제자료 FRED (금리·물가·고용·달러·유가·VIX·하이일드·연준 자산·원/달러 과거값)
  - 네이버 증권 (코스피 일봉, 원/달러·한국 10년 금리·필라델피아 반도체 현재가 = docs/market/idx.json)
  - 이 보드가 이미 모으는 자료: docs/flows.json(외국인 매매·예탁금·신용융자), docs/trade.json(수출)
  - 코인베이스·업비트(비트코인 일봉, 김치 프리미엄), alternative.me(공포·탐욕), CoinGecko(도미넌스),
    DefiLlama(스테이블코인 발행액), Hyperliquid·OKX(펀딩비)

출처마다 실패해도 나머지는 계속 만들고, 날마다 값을 data/indicators_hist.json 에 쌓아서
과거값을 주지 않는 출처(도미넌스 등)도 시간이 지나면 1달·3달 변화를 계산할 수 있어요.
해석 글은 indicators_guide.py 에 있어요.
"""
import csv
import io
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from indicators_guide import GUIDE, ROUTINE  # noqa: E402
from indicators_guide_more import GUIDE_MORE, ROUTINE_MORE  # noqa: E402
from indicators_levels import level_of, levels  # noqa: E402
import gaugewatch  # noqa: E402
from fredcache import get_csv as fred_csv  # noqa: E402

GUIDE = {**GUIDE, **GUIDE_MORE}
GUIDE = {k: {**g, "levels": levels(k)} for k, g in GUIDE.items()}
ROUTINE = {k: v + ([ROUTINE_MORE[k]] if k in ROUTINE_MORE else []) for k, v in ROUTINE.items()}

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = DOCS / "indicators.json"
HIST = ROOT / "data" / "indicators_hist.json"
KST = timezone(timedelta(hours=9))
H = {"User-Agent": "Mozilla/5.0 (invest-board indicators)", "Referer": "https://m.stock.naver.com/"}
KEEP_DAYS = 800


def log(*a):
    print(*a, flush=True)


def get(url, **kw):
    """두 번까지 시도. 응답이 없는 출처 하나 때문에 전체가 오래 멈추지 않게 짧게 기다려요."""
    last = None
    for i in range(2):
        try:
            r = requests.get(url, headers=H, timeout=(6, 15), **kw)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            if getattr(getattr(e, "response", None), "status_code", 0) in (400, 401, 403, 404, 451):
                break
            time.sleep(1.5)
    raise last


def fnum(x):
    try:
        v = float(str(x).replace(",", ""))
        return v if v == v else None
    except (TypeError, ValueError):
        return None


# ───────────────────────── 출처별로 받기 ─────────────────────────
FRED_DOWN = []


def fred_cached(sid, days=10):
    """뉴스 수집 작업이 틈틈이 받아 둔 FRED 값(data/fred_cache.json, collector/fredcache.py). 10일 넘으면 안 씀."""
    try:
        c = json.loads((ROOT / "data" / "fred_cache.json").read_text(encoding="utf-8")).get(sid) or {}
        if datetime.fromisoformat(c["t"]) > datetime.now(timezone.utc) - timedelta(days=days) and c.get("rows"):
            log(f"  {sid}: FRED 대신 받아 둔 값 ({c['t'][:16]} 받음)")
            return [tuple(x) for x in c["rows"]]
    except Exception:
        pass
    return None


def fred(sid, years=3):
    """FRED 는 GitHub 서버(실행마다 IP 가 다름)에서 가끔 응답이 안 와요. 시리즈마다 짧게 세 번까지 시도하고,
    서로 다른 시리즈가 두 번 연달아 안 되면 이번 실행에선 FRED 를 건너뛰고 쌓아 둔 값을 써요.
    (예전에는 첫 실패 한 번에 전부 건너뛰어서 실업수당 청구·하이일드 스프레드가 한 번도 안 채워졌어요.)"""
    if len(FRED_DOWN) >= 2:
        cached = fred_cached(sid)
        if cached:
            return cached
        raise RuntimeError("FRED 응답 없음 (이번 실행은 건너뜀)")
    start = (date.today() - timedelta(days=365 * years)).isoformat()
    last = None
    for i in range(3):
        try:
            text = fred_csv(sid, start, timeout=(5, 12))   # 워커(/fred) 먼저, 안 되면 FRED 바로
            break
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    else:
        FRED_DOWN.append(sid)
        cached = fred_cached(sid)
        if cached:
            return cached
        raise last
    FRED_DOWN.clear()
    rows = list(csv.reader(io.StringIO(text)))
    out = []
    for row in rows[1:]:
        if len(row) >= 2 and fnum(row[1]) is not None:
            out.append((row[0], fnum(row[1])))
    if not out:
        raise ValueError(f"FRED {sid} 빈 자료")
    return out


def naver_rows(rows):
    """네이버 차트·가격 응답에서 (날짜, 종가)를 찾아요 (응답 모양이 주소마다 달라서 넓게 읽음)."""
    if isinstance(rows, dict):
        for k in ("priceInfos", "result", "prices", "items", "datas"):
            if isinstance(rows.get(k), list):
                rows = rows[k]
                break
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        d = r.get("localDate") or r.get("localTradedAt") or r.get("tradeDate") or r.get("bizdate") or r.get("date")
        v = fnum(r.get("closePrice") or r.get("tradePrice") or r.get("close"))
        if d and v is not None:
            d = str(d).replace("-", "")[:8]
            out.append((f"{d[:4]}-{d[4:6]}-{d[6:8]}", v))
    return sorted(out)


def naver_chart(paths, days=760):
    end = datetime.now(KST)
    s, e = (end - timedelta(days=days)).strftime("%Y%m%d"), end.strftime("%Y%m%d")
    for p in paths:
        url = f"https://api.stock.naver.com/chart/{p}/day?startDateTime={s}0000&endDateTime={e}2359"
        try:
            got = naver_rows(get(url).json())
            if len(got) > 20:
                return got
        except Exception as ex:  # noqa: BLE001
            log("  네이버 차트 실패", p, ex)
    return []


def naver_prices(category, code, pages=6):
    """네이버 시장지표(환율·금리) 날짜별 가격. 실패하면 빈 목록 (그때는 쌓아 둔 값과 FRED 로 대신)."""
    out = {}
    for base in ("https://api.stock.naver.com/marketindex/{c}/{k}/prices?page={p}&pageSize=60",
                 "https://m.stock.naver.com/front-api/marketIndex/prices?category={c}&reutersCode={k}&page={p}&pageSize=60"):
        try:
            for p in range(1, pages + 1):
                got = naver_rows(get(base.format(c=category, k=code, p=p)).json())
                if not got:
                    break
                out.update(dict(got))
            if len(out) > 20:
                return sorted(out.items())
        except Exception as ex:  # noqa: BLE001
            log("  네이버 가격 실패", category, code, ex)
    return sorted(out.items())


def idx_now(name):
    """docs/market/idx.json (10분마다 갱신)의 현재값 → [(한국 날짜, 값)]"""
    try:
        rows = json.loads((DOCS / "market" / "idx.json").read_text(encoding="utf-8"))["rows"]
        for r in rows:
            if r[0] == name and r[3] is not None:
                t = r[6] if len(r) > 6 and r[6] else datetime.now(KST).isoformat()
                d = datetime.fromisoformat(t).date().isoformat()
                return [(d, float(r[3]))]
    except Exception as ex:  # noqa: BLE001
        log("  idx.json 읽기 실패", name, ex)
    return []


def read_doc(name):
    try:
        return json.loads((DOCS / name).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def ymd(s):
    s = str(s)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def foreign_20d(col=2):
    """투자자별 순매수 20일 누적 (col 1 개인, 2 외국인, 3 기관, 4 연기금)"""
    inv = (read_doc("flows.json").get("investors") or {}).get("KOSPI") or []
    rows = sorted((ymd(r[0]), r[col]) for r in inv if len(r) > col and r[col] is not None)
    out = []
    for i in range(19, len(rows)):
        out.append((rows[i][0], float(sum(v for _, v in rows[i - 19:i + 1]))))
    return out


def deposit_col(col):
    dep = read_doc("flows.json").get("deposit") or []
    return [(ymd(r[0]), float(r[col])) for r in dep if len(r) > col and r[col] is not None]


def month_end(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def export_yoy():
    ms = read_doc("trade.json").get("months") or []
    return [(month_end(m["ym"]), float(m["exp_yoy"])) for m in ms if m.get("exp_yoy") is not None]


def semi_yoy():
    for it in read_doc("trade.json").get("items") or []:
        if it.get("name") == "반도체":
            return [(month_end(s[0]), float(s[2])) for s in it.get("ser") or [] if len(s) > 2 and s[2] is not None]
    return []


def bls(sid):
    """미 노동부 공개 API(키 없음, 하루 25번 제한). 월별 값 [(YYYY-MM-01, 값)]"""
    y = date.today().year
    r = requests.post("https://api.bls.gov/publicAPI/v1/timeseries/data/",
                      json={"seriesid": [sid], "startyear": str(y - 3), "endyear": str(y)},
                      headers={"Content-Type": "application/json", "User-Agent": H["User-Agent"]}, timeout=(6, 20))
    r.raise_for_status()
    js = r.json()
    rows = ((js.get("Results") or {}).get("series") or [{}])[0].get("data") or []
    out = [(f"{x['year']}-{x['period'][1:]}-01", float(x["value"])) for x in rows
           if str(x.get("period", "")).startswith("M") and x["period"] != "M13" and fnum(x.get("value")) is not None]
    if not out:
        raise ValueError(f"BLS {sid} 빈 자료: {js.get('message')}")
    return sorted(out)


def monthly_src(fred_id, bls_id, key, hist):
    """월별 지표: 12시간 안에 받았으면 쌓아 둔 값, 아니면 FRED → 안 되면 미 노동부(BLS)."""
    meta = hist.get("_fetched") or {}
    last = meta.get(key)
    if last and hist.get("_raw_" + key) and datetime.fromisoformat(last) > datetime.now(timezone.utc) - timedelta(hours=12):
        return [tuple(x) for x in hist["_raw_" + key]]
    try:
        s = fred(fred_id, years=4)
        note_from(hist, key)
    except Exception as ex:  # noqa: BLE001
        log("  FRED 대신 미 노동부", bls_id, str(ex)[:80])
        s = bls(bls_id)
        note_from(hist, key, f"https://data.bls.gov/timeseries/{bls_id}", FIL)
    hist["_raw_" + key] = [[d, v] for d, v in s]
    meta[key] = datetime.now(timezone.utc).isoformat()
    hist["_fetched"] = meta
    return s


def trade_bal():
    ms = read_doc("trade.json").get("months") or []
    return [(month_end(m["ym"]), float(m["bal"])) for m in ms if m.get("bal") is not None]


def region_yoy(name):
    for r in read_doc("trade.json").get("regions") or []:
        if r.get("name") == name:
            return [(month_end(x[0]), float(x[2])) for x in r.get("ser") or [] if len(x) > 2 and x[2] is not None]
    return []


def ratio(a, b, mul=1.0):
    """같은 날짜끼리 a/b"""
    bb = dict(b)
    return sorted((d, round(v / bb[d] * mul, 6)) for d, v in a if bb.get(d))


def usdjpy(usdkrw):
    jpy = naver_prices("exchange", "FX_JPYKRW") + idx_now("원/엔(100엔) 환율")
    return ratio(usdkrw, [(d, v / 100) for d, v in jpy])


_CG = {}


def cg_global():
    if "g" not in _CG:
        _CG["g"] = get("https://api.coingecko.com/api/v3/global").json()["data"]
    return _CG["g"]


def total_cap():
    return [(datetime.now(timezone.utc).date().isoformat(), float(cg_global()["total_market_cap"]["usd"]))]


def upbit_volume():
    mk = [m["market"] for m in get("https://api.upbit.com/v1/market/all").json() if m["market"].startswith("KRW-")]
    tot = 0.0
    for i in range(0, len(mk), 100):
        for t in get("https://api.upbit.com/v1/ticker?markets=" + ",".join(mk[i:i + 100])).json():
            tot += float(t.get("acc_trade_price_24h") or 0)
    return [(datetime.now(KST).date().isoformat(), tot)] if tot else []


def cpi_yoy(hist):
    s = monthly_src("CPIAUCSL", "CUUR0000SA0", "cpi", hist)
    by = dict(s)
    out = []
    for d, v in s:
        prev = by.get(f"{int(d[:4]) - 1}{d[4:]}")
        if prev:
            out.append((d, round((v / prev - 1) * 100, 2)))
    return out


def claims_4w():
    s = fred("ICSA")
    return [(s[i][0], sum(v for _, v in s[i - 3:i + 1]) / 4) for i in range(3, len(s))]


def us2y():
    return naver_prices("bond", "US2YT=RR") + idx_now("미국 국채 2년 금리")


def us10y():
    return naver_prices("bond", "US10YT=RR") + idx_now("미국 국채 10년 금리")


def curve():
    ten = dict(us10y())
    return sorted((d, round(ten[d] - v, 3)) for d, v in us2y() if d in ten)


def nyfed_effr():
    """뉴욕 연준 실효 연방기금금리(EFFR, 기준금리 범위 안에서 실제로 거래되는 금리). 키 없음."""
    end = date.today()
    js = get(f"https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate={(end - timedelta(days=500)).isoformat()}&endDate={end.isoformat()}").json()
    out = [(r["effectiveDate"], float(r["percentRate"])) for r in js.get("refRates") or [] if r.get("percentRate") is not None]
    if not out:
        raise ValueError("뉴욕 연준 EFFR 빈 자료")
    return sorted(out)


def nyfed_soma():
    """뉴욕 연준 보유 증권(SOMA) 합계, 백만 달러 단위로 (연준 총자산의 대부분이라 유동성 흐름을 대신 보여 줘요)."""
    js = get("https://markets.newyorkfed.org/api/soma/summary.json").json()
    rows = (js.get("soma") or {}).get("summary") or []
    out = [(r["asOfDate"], float(r["total"]) / 1e6) for r in rows if fnum(r.get("total")) is not None]
    if not out:
        raise ValueError("뉴욕 연준 SOMA 빈 자료")
    return sorted(out)[-120:]


def policy_gap(hist):
    """2년 금리 - 연준 기준금리(상단). 기준금리는 FRED, 안 되면 쌓아 둔 값."""
    try:
        ff = nyfed_effr()
        hist["_fedtarget"] = [[d, v] for d, v in ff[-500:]]
    except Exception as ex:  # noqa: BLE001
        log("  뉴욕 연준 EFFR 실패", str(ex)[:80])
        ff = [tuple(x) for x in hist.get("_fedtarget") or []]
        if not ff:
            raise
    two, ff = sorted(us2y()), dict(ff)
    out, last = [], None
    for d, v in two:
        last = ff.get(d, last)
        if last is not None:
            out.append((d, round(v - last, 3)))
    return out


def coinbase_daily(product="BTC-USD", days=420):
    out = {}
    end = datetime.now(timezone.utc)
    while days > 0:
        n = min(days, 300)
        start = end - timedelta(days=n)
        url = (f"https://api.exchange.coinbase.com/products/{product}/candles?granularity=86400"
               f"&start={start.strftime('%Y-%m-%dT%H:%M:%SZ')}&end={end.strftime('%Y-%m-%dT%H:%M:%SZ')}")
        for r in get(url).json():
            out[datetime.fromtimestamp(r[0], timezone.utc).date().isoformat()] = float(r[4])
        end, days = start, days - n
    return sorted(out.items())


def upbit_daily(market="KRW-BTC", count=200):
    rows = get(f"https://api.upbit.com/v1/candles/days?market={market}&count={count}").json()
    return sorted((r["candle_date_time_kst"][:10], float(r["trade_price"])) for r in rows)


def upbit_now(markets):
    """업비트 원화 현재가 {마켓: 가격} (카드 아래 한 줄로 보여 줘요)"""
    try:
        rows = get("https://api.upbit.com/v1/ticker?markets=" + ",".join(markets)).json()
        return {r["market"]: float(r["trade_price"]) for r in rows}
    except Exception as ex:  # noqa: BLE001
        log("  업비트 현재가 실패", ex)
        return {}


def kimchi(fx_series):
    up, cb = dict(upbit_daily()), dict(coinbase_daily(days=220))
    fx = sorted(fx_series)
    out, j, last = [], 0, None
    for d in sorted(up):
        while j < len(fx) and fx[j][0] <= d:
            last = fx[j][1]
            j += 1
        if d in cb and last:
            out.append((d, round((up[d] / (cb[d] * last) - 1) * 100, 2)))
    return out


def fear_greed():
    data = get("https://api.alternative.me/fng/?limit=500&format=json").json()["data"]
    return sorted((datetime.fromtimestamp(int(x["timestamp"]), timezone.utc).date().isoformat(), float(x["value"])) for x in data)


def dominance():
    g = cg_global()
    return [(datetime.now(timezone.utc).date().isoformat(), round(float(g["market_cap_percentage"]["btc"]), 2))]


def stablecoins():
    rows = get("https://stablecoins.llama.fi/stablecoincharts/all").json()
    out = []
    for r in rows:
        v = ((r.get("totalCirculatingUSD") or {}).get("peggedUSD"))
        if v:
            out.append((datetime.fromtimestamp(int(r["date"]), timezone.utc).date().isoformat(), float(v)))
    return out[-800:]


def funding(hist):
    """BTC 무기한 선물 펀딩비 → 하루 평균을 1년 환산(%)."""
    day = {}
    try:
        start = int((time.time() - 60 * 86400) * 1000)
        for _ in range(4):
            r = requests.post("https://api.hyperliquid.xyz/info", json={"type": "fundingHistory", "coin": "BTC", "startTime": start},
                              headers={"Content-Type": "application/json"}, timeout=(6, 15))
            r.raise_for_status()
            got = r.json()
            if not got:
                break
            for x in got:  # 1시간마다
                d = datetime.fromtimestamp(x["time"] / 1000, timezone.utc).date().isoformat()
                day.setdefault(d, []).append(float(x["fundingRate"]) * 24 * 365 * 100)
            start = got[-1]["time"] + 1
            if len(got) < 400:
                break
    except Exception as ex:  # noqa: BLE001
        log("  Hyperliquid 펀딩비 실패, OKX 로", ex)
    if day:
        note_from(hist, "funding")
    else:
        rows = get("https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=100").json()["data"]
        for x in rows:  # 8시간마다
            d = datetime.fromtimestamp(int(x["fundingTime"]) / 1000, timezone.utc).date().isoformat()
            day.setdefault(d, []).append(float(x["realizedRate"] or x["fundingRate"]) * 3 * 365 * 100)
        note_from(hist, "funding", _OKX)
    return sorted((d, round(sum(v) / len(v), 2)) for d, v in day.items())


# ───────────────────────── 지표 정의 ─────────────────────────
# chg: diff(값 차이) | pct(% 변화) / th: '의미 있는 움직임'으로 보는 크기(basis 기간 기준)
# good: 지표가 오를 때 그 시장에 +1 좋음, -1 부담, 0 방향만으로 판단 안 함
# zones: [(이 값 미만이면, 이름, 판단)] 판단 None 이면 방향으로 판단 / ma: 200일 평균선과의 거리로 구간 판단
COIN_MA_ZONES = [(-30, "평균선 크게 아래(과매도)", -1), (0, "평균선 아래", -1), (50, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]
SPECS = [
    dict(id="usdkrw", mkt="kr", name="원/달러 환율", unit="won", chg="pct", th=1.5, basis="m", good=-1,
         src="네이버 증권(현재) · FRED DEXKOUS(과거)", freq="매일",
         zones=[]),
    dict(id="foreign", mkt="kr", name="외국인 순매수 (코스피, 20일 누적)", unit="eok", chg="eok", th=15000, basis="m", good=1,
         src="다음 금융 투자자별 매매", freq="매일 (장 마감 뒤)",
         zones=[(-20000, "대규모 순매도", -1), (0, "순매도 우위", -1), (20000, "순매수 우위", 1), (1e12, "대규모 순매수", 1)]),
    dict(id="kr10y", mkt="kr", name="한국 국채 10년 금리", unit="pct", chg="diff", th=0.15, basis="m", good=-1,
         src="네이버 증권(현재) · FRED/OECD(월 과거)", freq="매일", zones=[]),
    dict(id="deposit", mkt="kr", name="고객 예탁금 (대기 자금)", unit="eok", chg="pct", th=5, basis="m", good=1,
         src="네이버 증권 증시자금 동향", freq="매일 (하루 늦게)", zones=[]),
    dict(id="credit", mkt="kr", name="신용융자 잔고 (빚투)", unit="eok", chg="pct", th=5, basis="m", good=-1,
         src="네이버 증권 증시자금 동향", freq="매일 (하루 늦게)", zones=[]),
    dict(id="export", monthly=True, mkt="kr", name="한국 수출 증가율 (1년 전 대비)", unit="pct1", chg="diff", th=4, basis="q", good=1,
         src="산업통상부 수출입 동향", freq="매월 1일",
         zones=[(-5, "뚜렷한 감소", -1), (0, "소폭 감소", -1), (10, "증가", 1), (1e9, "강한 증가", 1)]),
    dict(id="semi", monthly=True, mkt="kr", name="반도체 수출 증가율", unit="pct1", chg="diff", th=8, basis="q", good=1,
         src="산업통상부 수출입 동향", freq="매월 1일",
         zones=[(-10, "뚜렷한 감소", -1), (0, "소폭 감소", -1), (20, "증가", 1), (1e9, "강한 증가", 1)]),
    dict(id="sox", mkt="kr", name="필라델피아 반도체 지수", unit="pt", chg="pct", th=5, basis="m", good=1, ma=True,
         src="네이버 증권", freq="매일 (미국 장 마감 뒤)",
         zones=[(-10, "평균선 크게 아래", -1), (0, "평균선 아래", -1), (25, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]),
    dict(id="kospi", mkt="kr", name="코스피 추세 (200일 평균선)", unit="pt", chg="pct", th=3, basis="m", good=1, ma=True,
         src="네이버 증권 일봉", freq="매일",
         zones=[(-15, "평균선 크게 아래(과매도)", -1), (0, "평균선 아래", -1), (15, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]),

    dict(id="kosdaq", mkt="kr", name="코스닥 추세 (200일 평균선)", unit="pt", chg="pct", th=4, basis="m", good=1, ma=True,
         src="네이버 증권 일봉", freq="매일",
         zones=[(-20, "평균선 크게 아래(과매도)", -1), (0, "평균선 아래", -1), (20, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]),
    dict(id="pension", mkt="kr", name="연기금 순매수 (코스피, 20일 누적)", unit="eok", chg="eok", th=5000, basis="m", good=1,
         src="다음 금융 투자자별 매매", freq="매일 (장 마감 뒤)",
         zones=[(0, "순매도 (오른 만큼 덜어 냄)", 0), (1e12, "순매수 (하락 받침)", 1)]),
    dict(id="kr3y", mkt="kr", name="한국 국채 3년 금리", unit="pct", chg="diff", th=0.15, basis="m", good=-1,
         src="네이버 증권", freq="매일", zones=[]),
    dict(id="bal", monthly=True, mkt="kr", name="무역수지 (한 달)", unit="eokusd", chg="diff", th=30, basis="q", good=1,
         src="산업통상부 수출입 동향", freq="매월 1일",
         zones=[(0, "적자", -1), (1e12, "흑자", 1)]),
    dict(id="china", monthly=True, mkt="kr", name="대중국 수출 증가율 (한국→중국)", unit="pct1", chg="diff", th=8, basis="q", good=1,
         src="산업통상부 수출입 동향", freq="매월 1일",
         zones=[(-5, "뚜렷한 감소", -1), (0, "소폭 감소", -1), (10, "증가", 1), (1e9, "강한 증가", 1)]),

    dict(id="us10y", mkt="us", name="미국 10년 국채 금리", unit="pct", chg="diff", th=0.2, basis="m", good=-1,
         src="네이버 증권", freq="매일",
         zones=[(3.5, "낮음", None), (4.5, "보통", None), (5, "부담", -1), (99, "큰 부담", -1)]),
    dict(id="curve", mkt="us", name="장단기 금리차 (10년-2년)", unit="pp", chg="diff", th=0.15, basis="m", good=0,
         src="네이버 증권 (10년-2년 계산)", freq="매일",
         zones=[(0, "역전 (경기 둔화 경고)", -1), (0.5, "정상화 초입 (조심)", 0), (99, "정상", 1)]),
    dict(id="policy", mkt="us", name="기준금리 대비 2년 금리", unit="pp", chg="diff", th=0.15, basis="m", good=-1,
         src="네이버 증권 2년 금리 · 뉴욕 연준 실효 기준금리", freq="매일",
         zones=[(-0.75, "큰 폭 인하 기대", None), (-0.1, "인하 기대", None), (0.1, "동결 기대", None), (99, "인상 걱정", -1)]),
    dict(id="cpi", monthly=True, mkt="us", name="미국 소비자물가 상승률", unit="pct", chg="diff", th=0.2, basis="q", good=-1,
         src="미 노동부 (FRED·BLS)", freq="매월 중순",
         zones=[(2.5, "안정", 1), (3.5, "다소 높음", 0), (99, "높음", -1)]),
    dict(id="unrate", monthly=True, mkt="us", name="미국 실업률", unit="pct", chg="diff", th=0.2, basis="q", good=-1, sahm=True,
         src="미 노동부 (FRED·BLS)", freq="매월 첫 금요일", zones=[]),
    dict(id="claims", mkt="us", name="신규 실업수당 청구 (4주 평균)", unit="people", chg="pct", th=8, basis="m", good=-1,
         src="FRED ICSA (미 노동부)", freq="매주 목요일",
         zones=[(250000, "낮음 (고용 탄탄)", None), (300000, "보통", None), (1e12, "높음 (해고 증가)", -1)]),
    dict(id="vix", mkt="us", name="VIX 공포지수", unit="idx", chg="diff", th=3, basis="m", good=-1,
         src="네이버 증권 (CBOE)", freq="매일",
         zones=[(15, "안심 (방심 주의)", 1), (20, "보통", None), (30, "불안", -1), (999, "공포 (역발상 관심)", -1)]),
    dict(id="hy", mkt="us", name="하이일드 스프레드 (부도 걱정)", unit="pp0", chg="diff", th=0.3, basis="m", good=-1,
         src="FRED BAMLH0A0HYM2 (ICE BofA)", freq="매일",
         zones=[(3.5, "안정", 1), (5, "주의", None), (99, "위험", -1)]),
    dict(id="dollar", mkt="us", name="달러 인덱스", unit="idx", chg="pct", th=1.5, basis="m", good=-1,
         src="네이버 증권", freq="매일", zones=[]),
    dict(id="wti", mkt="us", name="WTI 유가", unit="usd", chg="pct", th=10, basis="m", good=-1,
         src="네이버 증권 (뉴욕 선물)", freq="매일", zones=[]),
    dict(id="sp500", mkt="us", name="S&P 500 추세 (200일 평균선)", unit="pt", chg="pct", th=3, basis="m", good=1, ma=True,
         src="네이버 증권", freq="매일",
         zones=[(-10, "평균선 크게 아래", -1), (0, "평균선 아래", -1), (10, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]),

    dict(id="ndx", mkt="us", name="나스닥 100 추세 (200일 평균선)", unit="pt", chg="pct", th=4, basis="m", good=1, ma=True,
         src="네이버 증권", freq="매일",
         zones=[(-10, "평균선 크게 아래", -1), (0, "평균선 아래", -1), (15, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]),
    dict(id="gold", mkt="us", name="국제 금 가격", unit="usd", chg="pct", th=5, basis="m", good=0,
         src="네이버 증권 (뉴욕 선물)", freq="매일", zones=[]),
    dict(id="cugold", mkt="us", name="구리/금 비율 (경기 기대)", unit="idx4", chg="pct", th=5, basis="m", good=1,
         src="네이버 증권 구리·금 (계산)", freq="매일", zones=[]),
    dict(id="usdjpy", mkt="us", name="달러/엔 (엔 캐리)", unit="yen", chg="pct", th=2.5, basis="m", good=1,
         src="네이버 증권 원/달러·원/엔 (계산)", freq="매일", zones=[]),

    # 2026-12-15 사용자 요청: 가상자산 맨 앞에 비트코인·이더리움·XRP·솔라나 가격 (종합 점수에는 안 셈 — 비트코인 추세와 겹쳐서)
    dict(id="px_btc", mkt="coin", name="비트코인 (BTC)", unit="usd", chg="pct", th=10, basis="m", good=1, ma=True, nosum=True, upbit="KRW-BTC",
         src="코인베이스 일봉 · 업비트 현재가", freq="매일", zones=COIN_MA_ZONES),
    dict(id="px_eth", mkt="coin", name="이더리움 (ETH)", unit="usd", chg="pct", th=12, basis="m", good=1, ma=True, nosum=True, upbit="KRW-ETH",
         src="코인베이스 일봉 · 업비트 현재가", freq="매일", zones=COIN_MA_ZONES),
    dict(id="px_xrp", mkt="coin", name="XRP (리플)", unit="usd", chg="pct", th=15, basis="m", good=1, ma=True, nosum=True, upbit="KRW-XRP",
         src="코인베이스 일봉 · 업비트 현재가", freq="매일", zones=COIN_MA_ZONES),
    dict(id="px_sol", mkt="coin", name="솔라나 (SOL)", unit="usd", chg="pct", th=15, basis="m", good=1, ma=True, nosum=True, upbit="KRW-SOL",
         src="코인베이스 일봉 · 업비트 현재가", freq="매일", zones=COIN_MA_ZONES),
    dict(id="btc", mkt="coin", name="비트코인 추세 (200일 평균선)", unit="usd", chg="pct", th=10, basis="m", good=1, ma=True,
         src="코인베이스 일봉", freq="매일",
         zones=[(-30, "평균선 크게 아래(과매도)", -1), (0, "평균선 아래", -1), (50, "평균선 위", 1), (1e9, "평균선보다 크게 위(과열)", 0)]),
    dict(id="ethbtc", mkt="coin", name="이더리움/비트코인 비율 (알트 강도)", unit="idx4", chg="pct", th=8, basis="m", good=0,
         src="코인베이스 일봉 (계산)", freq="매일", zones=[]),
    dict(id="tcap", mkt="coin", name="코인 전체 시가총액", unit="usdtn", chg="pct", th=10, basis="m", good=1,
         src="CoinGecko", freq="매일 (이 보드가 쌓는 기록)", zones=[]),
    dict(id="upvol", mkt="coin", name="업비트 거래대금 (24시간)", unit="krw", chg="pct", th=30, basis="m", good=0,
         src="업비트 (원화 시장 전체)", freq="매일 (이 보드가 쌓는 기록)", zones=[]),
    dict(id="kimp", mkt="coin", name="김치 프리미엄 (비트코인)", unit="pct", chg="diff", th=1.5, basis="m", good=0,
         src="업비트 · 코인베이스 · 원/달러", freq="매일",
         zones=[(-0.5, "역프리미엄 (국내 공포)", 0), (3, "보통", 1), (5, "다소 높음", 0), (99, "과열", -1)]),
    dict(id="fng", mkt="coin", name="공포·탐욕 지수", unit="idx0", chg="diff", th=15, basis="m", good=0,
         src="alternative.me", freq="매일",
         zones=[(25, "극단적 공포 (역발상 관심)", 0), (45, "공포", 0), (55, "중립", 0), (75, "탐욕", 1), (101, "극단적 탐욕 (과열)", -1)]),
    dict(id="dom", mkt="coin", name="비트코인 도미넌스", unit="pct", chg="diff", th=2, basis="m", good=0,
         src="CoinGecko", freq="매일 (이 보드가 쌓는 기록)", zones=[]),
    dict(id="stable", mkt="coin", name="스테이블코인 시가총액", unit="bn", chg="pct", th=3, basis="m", good=1,
         src="DefiLlama", freq="매일", zones=[]),
    dict(id="funding", mkt="coin", name="펀딩비 (비트코인 선물, 1년 환산)", unit="pct", chg="diff", th=5, basis="m", good=0,
         src="Hyperliquid (안 되면 OKX)", freq="매일",
         zones=[(0, "마이너스 (비관 과다)", 0), (15, "보통", 1), (30, "높음", 0), (999, "과열 (청산 위험)", -1)]),
    dict(id="fedbs", mkt="coin", name="연준 보유 증권 (달러 유동성)", unit="tn", chg="pct", th=1, basis="m", good=1,
         src="뉴욕 연준 SOMA", freq="매주", zones=[]),
]
MKTS = [("kr", "국내주식"), ("us", "미국주식"), ("coin", "가상자산")]

# ───────────────────────── 출처 네 칸 (CLAUDE.md 필수 원칙 1, 2026-12-22 사용자 요청) ─────────────────────────
# 지표 id: (max_age_hours, 수집기가 실제로 읽는 주소들). 계산한 지표는 재료 주소를 모두 적고 첫 번째를 source_url 로 써요.
# max_age_hours 는 값의 날짜 0시부터 세요. 매일 지표는 주말·연휴, 매주·매월 지표는 다음 발표까지 걸리는 날을 넣었어요.
FIL, API = "primary_filing", "aggregator_api"
_NV, _FR, _CB, _UP = "https://api.stock.naver.com/", "https://fred.stlouisfed.org/series/", "https://api.exchange.coinbase.com/products/", "https://api.upbit.com/v1/"
_MI, _DEP = _NV + "marketindex/", "https://stock.naver.com/api/domestic/market/trendDeposit/chart"
_DAUM, _TRADE = "https://finance.daum.net/api/investor/KOSPI/days?page=1&perPage=260&details=true", "https://www.motir.go.kr/"
_EFFR, _SOMA = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json", "https://markets.newyorkfed.org/api/soma/summary.json"
_CGK, _HL, _OKX = "https://api.coingecko.com/api/v3/global", "https://api.hyperliquid.xyz/info", "https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=100"
DAY, LATE, COIN = 120, 168, 48
SOURCE = {
    "usdkrw": (DAY, [_MI + "exchange/FX_USDKRW"]), "foreign": (DAY, [_DAUM]), "pension": (DAY, [_DAUM]),
    "kr10y": (DAY, [_MI + "bond/KR10YT=RR"]), "kr3y": (DAY, [_MI + "bond/KR3YT=RR/prices?page=1&pageSize=60"]),
    "deposit": (LATE, [_DEP]), "credit": (LATE, [_DEP]),
    "export": (960, [_TRADE]), "semi": (960, [_TRADE]), "bal": (960, [_TRADE]), "china": (960, [_TRADE]),
    "sox": (DAY, [_NV + "index/.SOX/basic"]), "vix": (DAY, [_NV + "index/.VIX/basic"]), "sp500": (DAY, [_NV + "index/.INX/basic"]), "ndx": (DAY, [_NV + "index/.NDX/basic"]),
    "kospi": (DAY, [_NV + "chart/domestic/index/KOSPI/day"]), "kosdaq": (DAY, [_NV + "chart/domestic/index/KOSDAQ/day"]),
    "us10y": (DAY, [_MI + "bond/US10YT=RR"]), "curve": (DAY, [_MI + "bond/US10YT=RR", _MI + "bond/US2YT=RR"]), "policy": (DAY, [_MI + "bond/US2YT=RR", _EFFR]),
    "cpi": (1900, [_FR + "CPIAUCSL"]), "unrate": (1900, [_FR + "UNRATE"]), "claims": (312, [_FR + "ICSA"]), "hy": (LATE, [_FR + "BAMLH0A0HYM2"]),
    "dollar": (DAY, [_MI + "exchange/.DXY"]), "wti": (DAY, [_MI + "energy/CLcv1"]), "gold": (DAY, [_MI + "metals/GCcv1"]),
    "cugold": (DAY, [_MI + "metals/HGcv1", _MI + "metals/GCcv1"]), "usdjpy": (DAY, [_MI + "exchange/FX_USDKRW", _MI + "exchange/FX_JPYKRW"]),
    "px_btc": (COIN, [_CB + "BTC-USD/candles?granularity=86400"]), "px_eth": (COIN, [_CB + "ETH-USD/candles?granularity=86400"]),
    "px_xrp": (COIN, [_CB + "XRP-USD/candles?granularity=86400"]), "px_sol": (COIN, [_CB + "SOL-USD/candles?granularity=86400"]),
    "btc": (COIN, [_CB + "BTC-USD/candles?granularity=86400"]), "ethbtc": (COIN, [_CB + "ETH-USD/candles?granularity=86400", _CB + "BTC-USD/candles?granularity=86400"]),
    "tcap": (COIN, [_CGK]), "dom": (COIN, [_CGK]), "upvol": (COIN, [_UP + "ticker?markets=KRW-BTC", _UP + "market/all"]),  # 원화 시장 모든 종목의 ticker 를 더한 값(첫 주소는 그중 하나)
   
    "kimp": (COIN, [_UP + "candles/days?market=KRW-BTC", _CB + "BTC-USD/candles?granularity=86400", _MI + "exchange/FX_USDKRW"]),
    "fng": (COIN, ["https://api.alternative.me/fng/?limit=500&format=json"]), "stable": (COIN, ["https://stablecoins.llama.fi/stablecoincharts/all"]),
    "funding": (COIN, [_HL]), "fedbs": (240, [_SOMA]),
}
OFFICIAL = {"export", "semi", "bal", "china", "fedbs"}  # 발표 기관 자료를 바로 읽는 것. 나머지(중계·집계·거래소 시세)는 aggregator_api


def source_cols(i, last_d, hist):
    """카드에 붙는 출처 네 칸. 값이 없으면 채우지 않고 PENDING_SOURCE. 값의 시각은 모르므로 그 날짜의 0시로 적어요(실제보다 새것처럼 보이지 않게)."""
    age, urls = SOURCE[i]
    alt = (hist.get("_from") or {}).get(i)  # 예비 출처로 받았으면 그 주소
    urls = [alt["url"]] if alt else urls
    if i in ("export", "semi", "bal", "china"):  # 그 달의 보도자료 원문
        u = next((m.get("url") for m in read_doc("trade.json").get("months") or [] if last_d and m.get("ym") == last_d[:7]), None)
        urls = [u] if u else urls
    out = {"as_of_timestamp": f"{last_d}T00:00:00+09:00" if last_d else None, "max_age_hours": age,
           "source_tier": alt["tier"] if alt else FIL if i in OFFICIAL else API, "source_url": urls[0]}
    if len(urls) > 1:
        out["source_urls"] = urls
    if not last_d:
        out.update(status="PENDING_SOURCE", resolved=False)
    return out


def note_from(hist, i, url=None, tier=API):
    """예비 출처로 받은 지표를 적어 둬요. url 이 없으면 원래 출처로 돌아온 것."""
    f = hist.setdefault("_from", {})
    if url:
        f[i] = {"url": url, "tier": tier}
    else:
        f.pop(i, None)


def fetch_all(hist):
    """지표 id → [(날짜, 값)] (새로 받은 값 + 쌓아 둔 값)"""
    got, err = {}, {}

    def run(i, *fns):
        """출처 여러 개를 따로따로 받아 합쳐요 (하나가 실패해도 나머지는 씀)."""
        s, bad, t0 = [], [], time.time()
        for fn in fns:
            try:
                s += fn() or []
            except Exception as ex:  # noqa: BLE001
                bad.append(str(ex)[:120])
        if s:
            got[i] = s
        if bad and not s:
            err[i] = " / ".join(bad)
        log(f"  {i}: {len(s)}개 {time.time() - t0:.0f}초" + (f" (실패 {len(bad)}: {bad[0]})" if bad else ""))

    run("usdkrw", lambda: fred("DEXKOUS"), lambda: naver_prices("exchange", "FX_USDKRW"), lambda: idx_now("원/달러 환율"))
    run("foreign", foreign_20d)
    run("kr10y", lambda: fred("IRLTLT01KRM156N", years=3), lambda: naver_prices("bond", "KR10YT=RR"), lambda: idx_now("한국 국채 10년 금리"))
    run("deposit", lambda: deposit_col(1))
    run("credit", lambda: deposit_col(3))
    run("export", export_yoy)
    run("semi", semi_yoy)
    run("sox", lambda: naver_chart(["foreign/index/.SOX", "foreign/index/SOX"]), lambda: idx_now("필라델피아 반도체"))
    run("kospi", lambda: naver_chart(["domestic/index/KOSPI"]), lambda: idx_now("코스피"))
    run("kosdaq", lambda: naver_chart(["domestic/index/KOSDAQ"]), lambda: idx_now("코스닥"))
    run("pension", lambda: foreign_20d(4))
    run("kr3y", lambda: naver_prices("bond", "KR3YT=RR"))
    run("bal", trade_bal)
    run("china", lambda: region_yoy("중국"))
    run("us10y", us10y)
    run("curve", curve)
    run("policy", lambda: policy_gap(hist))
    run("cpi", lambda: cpi_yoy(hist))
    run("unrate", lambda: monthly_src("UNRATE", "LNS14000000", "unrate", hist))
    run("vix", lambda: naver_chart(["foreign/index/.VIX"]), lambda: idx_now("VIX 공포지수"))
    run("dollar", lambda: naver_prices("exchange", ".DXY"), lambda: idx_now("달러 인덱스"))
    run("wti", lambda: naver_prices("energy", "CLcv1"), lambda: idx_now("WTI 유가"))
    run("sp500", lambda: naver_chart(["foreign/index/.INX"]), lambda: idx_now("S&P 500"))
    run("ndx", lambda: naver_chart(["foreign/index/.NDX"]), lambda: idx_now("나스닥 100"))
    gold = merge(hist.get("gold"), naver_prices("metals", "GCcv1") + idx_now("국제 금"))
    run("gold", lambda: gold)
    run("cugold", lambda: ratio(naver_prices("metals", "HGcv1") + idx_now("구리"), gold, 1000))
    run("usdjpy", lambda: usdjpy(merge(hist.get("usdkrw"), got.get("usdkrw"))))
    # 아래는 FRED 에만 있어요 (안 되면 쌓아 둔 값으로 보여 줘요)
    run("claims", claims_4w)
    run("hy", lambda: fred("BAMLH0A0HYM2"))
    btc, eth = [], []
    run("btc", lambda: btc.extend(coinbase_daily()) or btc)
    run("px_btc", lambda: btc)
    run("px_eth", lambda: eth.extend(coinbase_daily("ETH-USD")) or eth)
    run("px_xrp", lambda: coinbase_daily("XRP-USD"))
    run("px_sol", lambda: coinbase_daily("SOL-USD"))
    run("ethbtc", lambda: ratio(eth, btc))
    fx_all = merge(hist.get("usdkrw"), got.get("usdkrw"))
    run("kimp", lambda: kimchi(fx_all))
    run("fng", fear_greed)
    run("dom", dominance)
    run("tcap", total_cap)
    run("upvol", upbit_volume)
    run("stable", stablecoins)
    run("funding", lambda: funding(hist))
    run("fedbs", nyfed_soma)
    if len(FRED_DOWN) >= 2:
        log("  FRED 응답 없음:", ", ".join(FRED_DOWN), " — 이번 실행은 FRED 건너뜀")
    return got, err


def merge(old, new):
    m = {d: v for d, v in (old or [])}
    for d, v in new or []:
        m[d] = v
    cut = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    return sorted((d, v) for d, v in m.items() if d >= cut and v is not None)


# ───────────────────────── 계산 ─────────────────────────
def at(ser, d):
    """d 날짜(포함) 이전의 마지막 값"""
    best = None
    for x, v in ser:
        if x <= d:
            best = (x, v)
        else:
            break
    return best


def change(sp, ser, days):
    last_d, last_v = ser[-1]
    target = (date.fromisoformat(last_d) - timedelta(days=days)).isoformat()
    p = at(ser, target)
    if not p or p[0] == last_d or p[0] < (date.fromisoformat(target) - timedelta(days=max(10, days // 2))).isoformat():
        return None
    if sp["chg"] == "pct":
        return round((last_v / p[1] - 1) * 100, 2) if p[1] else None
    return round(last_v - p[1], 4)


def change_obs(sp, ser, k):
    if len(ser) <= k:
        return None
    a, b = ser[-1][1], ser[-1 - k][1]
    if sp["chg"] == "pct":
        return round((a / b - 1) * 100, 2) if b else None
    return round(a - b, 4)


def ma200(ser):
    px = [v for _, v in ser][-200:]
    return sum(px) / len(px) if len(px) >= 150 else None


def sahm(ser):
    """실업률 3개월 평균 - 지난 12개월 중 3개월 평균의 최저"""
    v = [x for _, x in ser]
    if len(v) < 15:
        return None
    avg = [sum(v[i - 2:i + 1]) / 3 for i in range(2, len(v))]
    return round(avg[-1] - min(avg[-13:-1]), 2)


def fmt(unit, v, sign=False):
    if v is None:
        return "-"
    sg = "+" if sign and v > 0 else ""
    if unit == "won":
        return f"{sg}{v:,.1f}원"
    if unit == "pct":
        return f"{sg}{v:.2f}%"
    if unit == "pct1":
        return f"{sg}{v:.1f}%"
    if unit in ("pp", "pp0"):
        return f"{sg}{v:.2f}%p"
    if unit == "eok":
        return f"{sg}{v / 10000:,.2f}조원" if abs(v) >= 10000 else f"{sg}{v:,.0f}억원"
    if unit == "pt":
        return f"{sg}{v:,.2f}"
    if unit == "usd":
        return f"{sg}${v:,.2f}" if abs(v) < 1000 else f"{sg}${v:,.0f}"
    if unit == "people":
        return f"{sg}{v / 10000:,.1f}만 명"
    if unit == "idx":
        return f"{sg}{v:,.2f}"
    if unit == "idx0":
        return f"{sg}{v:,.0f}"
    if unit == "bn":
        return f"{sg}{v / 1e8:,.0f}억 달러"
    if unit == "eokusd":
        return f"{sg}{v:,.1f}억 달러"
    if unit == "idx4":
        return f"{sg}{v:,.4f}"
    if unit == "yen":
        return f"{sg}{v:,.2f}엔"
    if unit == "usdtn":
        return f"{sg}{v / 1e12:,.2f}조 달러"
    if unit == "krw":
        return f"{sg}{v / 1e12:,.2f}조원"
    if unit == "tn":  # 백만 달러 단위
        return f"{sg}{v / 1e6:,.2f}조 달러"
    return f"{sg}{v}"


def fmt_chg(sp, c):
    if c is None:
        return None
    if sp["chg"] == "pct":
        return f"{'+' if c > 0 else ''}{c:.1f}%"
    u = sp["unit"]
    if u == "pct1":
        return f"{'+' if c > 0 else ''}{c:.1f}%p"
    if u in ("pct", "pp", "pp0"):
        return f"{'+' if c > 0 else ''}{c:.2f}%p"
    return fmt(u, c, sign=True)


def sample(ser, days=400, n=160):
    cut = (date.fromisoformat(ser[-1][0]) - timedelta(days=days)).isoformat()
    s = [x for x in ser if x[0] >= cut]
    if len(s) > n:
        step = len(s) / n
        s = [s[int(i * step)] for i in range(n - 1)] + [s[-1]]
    return [[d, round(v, 4)] for d, v in s]


def build(sp, ser):
    g = GUIDE[sp["id"]]
    last_d, last_v = ser[-1]
    # 날짜 수는 인사이트(horizons.py HZ)와 같게: 31일로 두면 주말을 건너 다른 날과 견줘 같은 코스피가 화면마다 달랐다(2026-12-24)
    if sp.get("monthly"):  # 달마다 나오는 지표는 1·3·12번째 앞 발표와 비교
        ch = {"w": None, **{k: change_obs(sp, ser, n) for k, n in (("m", 1), ("q", 3), ("y", 12))}}
    else:
        ch = {k: change(sp, ser, n) for k, n in (("w", 7), ("m", 30), ("q", 91), ("y", 365))}
    basis = ch.get(sp["basis"])
    th = sp["th"]
    if basis is None:
        dirn, fast = "flat", False
    else:
        dirn = "up" if basis >= th else "down" if basis <= -th else "flat"
        fast = abs(basis) >= th * 2
    yr = [v for d, v in ser if d >= (date.fromisoformat(last_d) - timedelta(days=365)).isoformat()]
    pos = round((last_v - min(yr)) / (max(yr) - min(yr)) * 100) if len(yr) > 5 and max(yr) > min(yr) else None
    extra, zval = [], last_v
    if sp.get("ma"):
        m = ma200(ser)
        if m:
            gap = (last_v / m - 1) * 100
            zval = gap
            extra.append(f"200일 평균 {fmt(sp['unit'], m)} · 평균선 대비 {gap:+.1f}%")
        else:
            zval = None
    if sp.get("sahm"):
        s = sahm(ser)
        if s is not None:
            extra.append(f"삼의 법칙 값 {s:+.2f}%p (0.5%p 넘으면 침체 신호)")
            if s >= 0.5:
                zval = "sahm"
    lv = level_of(sp["id"], last_v if zval == "sahm" else zval, pos, (date.fromisoformat(last_d) - date.fromisoformat(ser[0][0])).days)
    zone, ztone = None, None
    if zval == "sahm":
        zone, ztone = "침체 신호 (삼의 법칙)", -1
    elif zval is not None:
        for up, lb, t in sp["zones"]:
            if zval < up:
                zone, ztone = lb, t
                break
    dtone = sp["good"] * (1 if dirn == "up" else -1 if dirn == "down" else 0)
    tone = ztone if ztone is not None else dtone
    word = {"up": "빠르게 오르는 중" if fast else "오르는 중", "down": "빠르게 내리는 중" if fast else "내리는 중", "flat": "큰 변화 없음"}[dirn]
    per = "1달" if sp["basis"] == "m" else "3달"
    if basis is None:
        now = f"아직 비교할 기록이 부족해요(모으는 중). 지금 값 {fmt(sp['unit'], last_v)}."
    else:
        now = f"{per} 새 {fmt_chg(sp, basis)} → {word}."
        if pos is not None:
            now += f" 1년 범위에서 {'아래쪽' if pos < 25 else '위쪽' if pos > 75 else '가운데'}({pos}%) 위치."
        if zone:
            now += f" 지금 구간: {zone}."
    if dirn == "up":
        nxt = {"more": g["up_more"], "turn": g["up_turn"]}
    elif dirn == "down":
        nxt = {"more": g["down_more"], "turn": g["down_turn"]}
    else:
        nxt = {"up": g["down_turn"] if (ch.get("q") or 0) < 0 else g["up_more"],
               "down": g["up_turn"] if (ch.get("q") or 0) > 0 else g["down_more"]}
    return {
        "id": sp["id"], "mkt": sp["mkt"], "name": sp["name"], "unit": sp["unit"],
        "value": last_v, "vtxt": fmt(sp["unit"], last_v), "date": last_d,
        "chg": {k: fmt_chg(sp, v) for k, v in ch.items()}, "chgv": ch,
        "dir": dirn, "fast": fast, "pos": pos, "lv": lv, "zone": zone, "tone": tone, "now": now, "extra": extra,
        "next": nxt, "src": sp["src"], "freq": sp["freq"], "n": len(ser), "since": ser[0][0],
        "ser": sample(ser), "hi": fmt(sp["unit"], max(v for _, v in sample(ser))), "lo": fmt(sp["unit"], min(v for _, v in sample(ser))), "guide": g,
    }


def summary(cards, watch):
    out = {}
    for m, label in MKTS:
        cs = [c for c in cards if c["mkt"] == m]
        pos = [c["name"] for c in cs if c["tone"] == 1]
        neg = [c["name"] for c in cs if c["tone"] == -1]
        sc = len(pos) - len(neg)
        lv = "준비 중" if not cs else "우호적" if sc >= 3 else "경계" if sc <= -3 else "엇갈림"
        # 무엇을 볼지 모르는 말로 끝내지 않아요. 지표 이름과 선은 gaugewatch.py 가 붙여요(2026-12-27 사용자 요청)
        txt = gaugewatch.text(lv, len(pos), len(neg), [x for x in watch["items"] if x["mkt"] == m]) if cs else "지표를 처음 모으고 있어요."
        out[m] = {"label": label, "level": lv, "score": sc, "pos": pos, "neg": neg, "n": len(cs), "text": txt}
    return out


def main():
    try:
        hist = json.loads(HIST.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        hist = {}
    got, err = fetch_all(hist)
    cards = []
    krw = upbit_now([sp["upbit"] for sp in SPECS if sp.get("upbit")])
    for sp in SPECS:
        ser = merge(hist.get(sp["id"]), got.get(sp["id"]))
        if ser:
            hist[sp["id"]] = [[d, v] for d, v in ser]
            try:
                c = {**build(sp, ser), **source_cols(sp["id"], ser[-1][0], hist)}
                if krw.get(sp.get("upbit")):
                    v = krw[sp["upbit"]]
                    c["extra"].insert(0, f"업비트 원화 {v:,.0f}원" if v >= 100 else f"업비트 원화 {v:,.2f}원")
                if sp.get("nosum"):
                    c["nosum"] = True
                cards.append(c)
            except Exception as ex:  # noqa: BLE001
                log("계산 실패", sp["id"], ex)
                err[sp["id"]] = f"계산 실패: {ex}"[:120]
        else:
            cards.append({"id": sp["id"], "mkt": sp["mkt"], "name": sp["name"], "missing": True,
                          "src": sp["src"], "freq": sp["freq"], "guide": GUIDE[sp["id"]], "err": err.get(sp["id"]), **source_cols(sp["id"], None, hist)})
    HIST.parent.mkdir(exist_ok=True)
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    watch = gaugewatch.measure(cards, hist, read_doc("indicators.json").get("watch"), datetime.now(KST))
    out = {"updated": datetime.now(timezone.utc).isoformat(), "markets": [m for m, _ in MKTS], "mkt_label": dict(MKTS),
           "summary": summary([c for c in cards if not c.get("missing") and not c.get("nosum")], watch), "watch": watch, "routine": ROUTINE, "cards": cards, "errors": err}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"투자지표 {sum(1 for c in cards if not c.get('missing'))}/{len(cards)}개 저장, 실패 {len(err)}")


if __name__ == "__main__":
    main()
