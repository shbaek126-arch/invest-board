"""🛢️ 원자재·산업: 원자재값의 추세를 재고, 그 원자재를 많이 쓰는 산업의 움직임과 엮어 읽어요 -> docs/commodities.json (AI·열쇠 없음, 2026-12-27 사용자 요청)

  python collector/commodities.py            값 받아서 계산
  python collector/commodities.py --check    docs/data/commodity_guide.json(읽는 법)·docs/commodity_ai.json(보이토스 풀이) 점검
  python collector/commodities.py --dump 파일 풀이를 다시 쓸 때 볼 자료 묶음

연결 회사(2026-12-28 사용자 요청)  생산·소비, 하는 일, 값이 오를 때 손익 방향, 매출처는 보고서를 읽고 docs/data/commodity_firms.json 에 손으로 적어요.
        매출·이익과 주가는 여기서 하루 한 번 받아 commodities.json 의 firms 에 넣어요(국내 네이버 증권, 미국 회사 프로필 자료). 증권사 전망(E)은 넣지 않아요.

값      네이버 증권 시장지표 목록(뉴욕·시카고·런던 거래소 종가). 날마다 data/commodity_hist.json 에 쌓아요.
지난값  런던 금속은 네이버가 날짜별 값을 열어 둬요(guide 의 hist: prices). 뉴욕·시카고 선물은 2026-12-27 확인 때 로그인해야 보여서
        받지 않고(hist: list), 1년이 쌓일 때까지 추세만 대신하는 값(px: 상장지수펀드 또는 FRED)으로 재요. 화면에 무엇으로 쟀는지 꼭 적어요.
산업    실물 = 한국 품목별 수출 증가율(trade.json), 기대 = 관련 테마 주가(theme_perf.json).
한계    한국 수출과 테마 주가는 세계 수요 전체가 아니라 한국에서 보이는 창이에요. 화면에도 늘 적어요.
못 받은 원자재는 지난 값과 지난 날짜를 그대로 두고 errors 에 적어요. 새 값인 척하지 않아요.
"""
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = DOCS / "commodities.json"
HIST = ROOT / "data" / "commodity_hist.json"
GUIDE = DOCS / "data" / "commodity_guide.json"
AI = DOCS / "commodity_ai.json"
FIRMS = DOCS / "data" / "commodity_firms.json"
FIRM_HOURS = 20                      # 회사 숫자는 하루 한 번이면 넉넉해요
ROLES = ("생산", "소비", "생산·소비", "유통·운반")
RISE = ("gain", "loss", "mixed", "small", "unk")      # 값이 오를 때: 이익 쪽·부담 쪽·엇갈림·영향 작음·확인 안 됨
BASIS = ("보고서", "해석")            # 회사가 보고서에 적은 방향인지, 보이토스가 사업 구조로 읽은 것인지
KST = timezone(timedelta(hours=9))
KEEP_DAYS = 900
FULL_PAGES, DAILY_PAGES = 10, 1      # 한 쪽에 60거래일. 처음에만 길게 받아요
ENOUGH = 300                         # 이만큼 쌓였으면 최근 것만 받아 이어 붙여요
SPANS = {"1w": 7, "1m": 30, "3m": 91, "6m": 182, "1y": 365}
SLACK = {"1w": 5, "1m": 7, "3m": 10, "6m": 14, "1y": 14}    # 그날 값이 없을 때 앞으로 거슬러 볼 날 수
BAND = {"1m": 3.0, "3m": 5.0}        # 이보다 덜 움직이면 '제자리'
WIDE = {"gas": 2.0}                  # 원래 크게 흔들리는 원자재는 선을 넓게
LATE_DAYS = 10
TRADE_BAND = 5.0                     # 수출 3개월 평균 증가율: +5% 이상 늘어남, -5% 이하 줄어듦
REL_BAND = 5.0                       # 테마가 코스피보다 5%p 넘게 다르면 강함·약함
SAME_MIN = 10
LIST_URL = "https://stock.naver.com/api/securityService/marketindex/{}"
PX_URL = {"us": "https://m.stock.naver.com/worldstock/etf/{}/total", "fred": "https://fred.stlouisfed.org/series/{}"}
PAGE = "https://stock.naver.com/marketindex/{}/{}"
TREND = ("오름세", "쉬어 감", "반등 시도", "내림세", "옆걸음", "기록 부족")
MODES = ("demand", "cost", "money")
EFFECTS = ("cost", "pass", "sell", "none")
KINDS = ("사실", "해석")
TIERS = ("TIER_1_OFFICIAL", "TIER_2_PRESS", "TIER_2_RESEARCH")
READS = ("본문", "보드 자료")

# (값 방향, 산업 실물 방향) -> 이름, 뜻
READING = {
    ("up", "up"): ("수요와 함께 오름", "값과 쓰는 산업이 함께 늘고 있어요. 실제로 많이 써서 오르는 쪽에 가까운 모습이에요."),
    ("up", "down"): ("값이 산업보다 앞섬", "쓰는 산업은 줄었는데 값만 올랐어요. 공급 문제나 투자 자금 때문인지 확인할 자리예요. 산업에는 원가 부담이 겹쳐요."),
    ("up", "mixed"): ("값만 오름", "값은 올랐지만 쓰는 산업의 방향은 뚜렷하지 않아요. 공급 쪽 이유가 있는지 확인할 자리예요."),
    ("down", "up"): ("산업은 느는데 값은 내림", "쓰는 산업은 늘었는데 값은 내렸어요. 수요가 꺾였다기보다 투자 자금, 달러, 남는 공급이 값을 누른 것인지 확인할 자리예요."),
    ("down", "down"): ("함께 식음", "값과 쓰는 산업이 함께 줄고 있어요. 경기가 식는 쪽의 모습이에요."),
    ("down", "mixed"): ("값만 내림", "값은 내렸지만 쓰는 산업의 방향은 뚜렷하지 않아요. 공급이 늘어난 것인지 확인할 자리예요."),
    ("flat", "up"): ("산업이 먼저 늘어남", "쓰는 산업은 늘었는데 값은 제자리예요. 재고와 공급이 넉넉한지, 값이 뒤따르는지 지켜볼 자리예요."),
    ("flat", "down"): ("산업이 먼저 식음", "쓰는 산업은 줄었는데 값은 아직 버티고 있어요. 값이 뒤따라 내려가는지 지켜볼 자리예요."),
    ("flat", "mixed"): ("뚜렷한 방향 없음", "값도 산업도 한쪽으로 기울지 않았어요."),
}
COST = {"up": ("원가 부담 커짐", "사서 쓰는 산업의 원가가 늘어나는 쪽이에요. 제품값에 넘길 수 있는 회사인지가 갈림길이에요."),
        "down": ("원가 부담 줄어듦", "사서 쓰는 산업의 원가가 가벼워지는 쪽이에요. 경기가 식어 내린 것이면 제품도 덜 팔릴 수 있어요."),
        "flat": ("원가 변화 작음", "최근 석 달 동안 원가를 크게 바꿀 만한 움직임이 없었어요.")}
MONEY = {"up": ("돈이 몰리는 중", "산업이 아니라 금리·달러·불안이 값을 움직여요. 산업 금속과 반대로 가는지 함께 봐요."),
         "down": ("돈이 빠지는 중", "산업이 아니라 금리·달러가 값을 움직여요. 금리와 달러가 오른 때인지 함께 봐요."),
         "flat": ("돈의 방향 뚜렷하지 않음", "산업이 아니라 금리·달러·불안이 값을 움직여요. 최근 석 달은 크게 기울지 않았어요.")}


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if d is None else d


def fnum(v):
    try:
        x = float(str(v).replace(",", ""))
        return x if x == x else None
    except (TypeError, ValueError):
        return None


def src(at, hours, tier, url, resolved=True):
    return {"as_of_timestamp": at, "max_age_hours": hours, "source_tier": tier if resolved else "PENDING_SOURCE", "source_url": url, "resolved": resolved}


def back(rows, d0, days, slack):
    """d0 에서 달력으로 days 일 앞의 값. 그날이 쉬는 날이면 slack 일까지만 거슬러 봐요. 없으면 None(메우지 않음)."""
    want = date.fromisoformat(d0) - timedelta(days=days)
    lo, hi = (want - timedelta(days=slack)).isoformat(), want.isoformat()
    got = [r for r in rows if lo <= r[0] <= hi]
    return got[-1] if got else None


def merge(old, new, today):
    m = {d: v for d, v in old or []}
    m.update({d: v for d, v in new if v and v > 0})
    lo = (date.fromisoformat(today) - timedelta(days=KEEP_DAYS)).isoformat()
    return [[d, m[d]] for d in sorted(m) if lo <= d <= today]


def side(v, band):
    return None if v is None else "up" if v >= band else "down" if v <= -band else "flat"


def trend_of(chg, wide=1.0):
    """1개월·3개월 변화로 정한 추세 이름과 석 달 방향."""
    m, q = side(chg.get("1m"), BAND["1m"] * wide), side(chg.get("3m"), BAND["3m"] * wide)
    if m is None or q is None:
        return "기록 부족", None
    if q == "up":
        return ("쉬어 감" if m == "down" else "오름세"), q
    if q == "down":
        return ("반등 시도" if m == "up" else "내림세"), q
    return "옆걸음", q


def monthly(rows, least=5):
    m = {}
    for d, v in rows:
        m.setdefault(d[:7], []).append(v)
    return {k: sum(v) / len(v) for k, v in m.items() if len(v) >= least}


def clean(rows):
    """하루에 40% 넘게 뛴 자리(주식 나누기·합치기)가 있으면 그 뒤 값만 써요. 이어 붙여 셈하지 않아요."""
    cut = max([k for k in range(1, len(rows)) if not .6 < rows[k][1] / rows[k - 1][1] < 1.67], default=0)
    return rows[cut:]


def weekly(rows, n=110):
    w = {}
    for d, v in rows:
        w[date.fromisoformat(d).isocalendar()[:2]] = [d, v]
    return [w[k] for k in sorted(w)][-n:]


def price(g, rows, today):
    """한 원자재의 값·변화·위치·추세."""
    if not rows:
        return None
    d0, v0 = rows[-1]
    chg = {}
    for k, n in SPANS.items():
        b = back(rows, d0, n, SLACK[k])
        chg[k] = round((v0 / b[1] - 1) * 100, 1) if b else None
    lo_day = (date.fromisoformat(d0) - timedelta(days=365)).isoformat()
    yr = [r for r in rows if r[0] >= lo_day]
    full = chg["1y"] is not None
    hi, lo = max(yr, key=lambda r: r[1]), min(yr, key=lambda r: r[1])
    t, q = trend_of(chg, WIDE.get(g["id"], 1.0))
    out = {"v": v0, "date": d0, "chg": chg, "trend": t, "dir": q, "n": len(rows), "since": rows[0][0],
           "late": (date.fromisoformat(today) - date.fromisoformat(d0)).days > LATE_DAYS,
           "hi": {"d": hi[0], "v": hi[1], "from": round((v0 / hi[1] - 1) * 100, 1)}, "lo": {"d": lo[0], "v": lo[1], "from": round((v0 / lo[1] - 1) * 100, 1)},
           "pos": round((v0 - lo[1]) / (hi[1] - lo[1]) * 100) if full and hi[1] > lo[1] else None, "full_year": full,
           "week": weekly(rows)}
    return out


def trade_sig(x, linked):
    """수출 품목 하나. 석유제품·철강처럼 원자재값이 오르면 금액이 저절로 느는 품목은 판정에서 빼요(linked)."""
    y3 = x.get("yoy3")
    return {"name": x["name"], "ym": x.get("last_ym"), "yoy": x.get("yoy"), "yoy3": y3, "streak": x.get("streak"),
            "dir": side(y3, TRADE_BAND), "linked": x["name"] in linked}


def theme_sig(name, no, perf):
    r = (perf["themes"].get(str(no)) or {}).get("r")
    if not r:
        return None
    P = perf["periods"]
    at = lambda k: r[P.index(k)] if k in P else None  # noqa: E731
    ks = ((perf.get("bench") or {}).get("KOSPI") or [])
    k3 = ks[P.index("3개월")] if "3개월" in P and len(ks) == len(P) else None
    rel = None if at("3개월") is None or k3 is None else round(at("3개월") - k3, 1)
    return {"name": name, "m1": at("1개월"), "m3": at("3개월"), "y1": at("1년"), "rel3": rel,
            "side": None if rel is None else "strong" if rel >= REL_BAND else "weak" if rel <= -REL_BAND else "same"}


def industry_dir(uses):
    """쓰는 산업의 실물 방향: 판정에 쓰는 품목 가운데 늘어난 것과 줄어든 것을 세요."""
    seen = {}
    for u in uses:
        for t in u["trade"]:
            if not t["linked"] and t["dir"]:
                seen[t["name"]] = t["dir"]
    if not seen:
        return None, 0, 0, 0
    up, dn = sum(v == "up" for v in seen.values()), sum(v == "down" for v in seen.values())
    return ("up" if up > dn and up * 2 >= len(seen) else "down" if dn > up and dn * 2 >= len(seen) else "mixed"), up, dn, len(seen)


def together(rows, sers, least=5):
    """값과 수출이 1년 전보다 늘었나 줄었나가 같은 쪽이었던 달 수(석 달 평균으로 비교). 최근 12달까지."""
    p = monthly(rows, least)
    if not sers:
        return None
    e = {}
    for ser in sers:
        for ym, v, *_ in ser:
            if v is not None:
                e.setdefault(ym, []).append(v)
    e = {k: sum(v) for k, v in e.items() if len(v) == len(sers)}

    def yoy3(m, ym):
        y, mo = map(int, ym.split("-"))
        def key(i):
            n = y * 12 + mo - 1 - i
            return f"{n // 12}-{n % 12 + 1:02d}"
        a, b = [m.get(key(i)) for i in range(3)], [m.get(key(i + 12)) for i in range(3)]
        return None if None in a or None in b else sum(a) / sum(b) - 1
    out = []
    for ym in sorted(e)[-12:]:
        a, b = yoy3(p, ym), yoy3(e, ym)
        if a is not None and b is not None:
            out.append([ym, round(a * 100, 1), round(b * 100, 1)])
    if not out:
        return {"n": 0, "same": 0, "enough": False, "rows": []}
    return {"n": len(out), "same": sum((a > 0) == (b > 0) for _, a, b in out), "enough": len(out) >= SAME_MIN, "rows": out}


def pair(rows, sers, names, n=25, least=5):
    """그림용: 달마다 값 평균과 수출액(관련 품목 합). 함께 있는 첫 석 달 평균을 100 으로 맞춰요."""
    p = monthly(rows, least)
    e = {}
    for ser in sers:
        for ym, v, *_ in ser:
            if v is not None:
                e.setdefault(ym, []).append(v)
    e = {k: sum(v) for k, v in e.items() if len(v) == len(sers)}
    ks = sorted(set(p) & set(e))[-n:]
    if len(ks) < 6:
        return None
    a, b = sum(p[k] for k in ks[:3]) / 3, sum(e[k] for k in ks[:3]) / 3
    return {"names": names, "m": ks, "price": [round(p[k] / a * 100, 1) for k in ks], "trade": [round(e[k] / b * 100, 1) for k in ks]}


def uses_of(g, trade, themes, perf, linked):
    out = []
    for u in g["uses"]:
        ts = [trade_sig(trade[n], linked) for n in u.get("trade") or [] if n in trade]
        th = [theme_sig(n, themes[n], perf) for n in u.get("themes") or [] if n in themes]
        out.append({"name": u["name"], "share": u.get("share"), "effect": u["effect"], "trade": ts, "themes": [t for t in th if t]})
    return out


def reading(g, p, uses):
    if not p or p["dir"] is None:
        return {"tag": "값 기록 부족", "text": "석 달 전 값이 아직 없어 엮어 읽지 않아요.", "ind": None, "resolved": False}
    ind, up, dn, n = industry_dir(uses)
    if g["mode"] != "demand":
        tag, text = (COST if g["mode"] == "cost" else MONEY)[p["dir"]]
    elif ind is None:
        return {"tag": "견줄 산업 자료 부족", "text": "이 원자재를 쓰는 산업의 실물 숫자를 아직 잇지 못했어요.", "ind": None, "resolved": False}
    else:
        tag, text = READING[(p["dir"], ind)]
    return {"tag": tag, "text": text, "ind": ind, "up": up, "down": dn, "n": n, "resolved": True}


def pct(v):
    return f"{abs(v):.1f}".rstrip("0").rstrip(".") + "%"


def move(v):
    return "거의 그대로예요" if abs(v) < 0.5 else f"{pct(v)} {'올랐어요' if v > 0 else '내렸어요'}"


def gun(w):
    """받침이 있으면 '은', 없으면 '는'."""
    c = re.sub(r"\(.*?\)", "", w).strip()[-1]
    return w + ("은" if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else "는")


def summary(items):
    """맨 위 한눈에 보기. 규칙으로만 만들어요."""
    S = []
    for grp in dict.fromkeys(i["group"] for i in items):
        L = [i for i in items if i["group"] == grp and i.get("price") and i["price"]["dir"]]
        if not L:
            continue
        up, dn = [i for i in L if i["price"]["dir"] == "up"], [i for i in L if i["price"]["dir"] == "down"]
        x = max(L, key=lambda i: abs(i["price"]["chg"]["3m"]))
        if len(L) < 2:
            S.append({"group": grp, "text": f"{gun(grp)} 석 달 값을 잴 수 있는 것이 {x['name']} 하나예요. 석 달 새 {move(x['price']['chg']['3m'])}."})
            continue
        how = f"{len(L)}개 모두 올랐어요" if len(up) == len(L) else f"{len(L)}개 모두 내렸어요" if len(dn) == len(L) else f"{len(L)}개 가운데 {len(up)}개가 오르고 {len(dn)}개가 내렸어요" if up and dn else f"{len(L)}개 가운데 {len(up or dn)}개가 {'올랐어요' if up else '내렸어요'}" if up or dn else "뚜렷하게 움직인 것이 없어요"
        S.append({"group": grp, "text": f"{gun(grp)} 석 달 동안 {how}. 가장 크게 움직인 것은 {x['name']}이고, 석 달 새 {move(x['price']['chg']['3m'])}."})
    return S


def macro(hist, cards):
    """원자재를 함께 움직이는 큰 배경: 달러, 미국 금리, 구리와 금의 비율, 한국 수출."""
    by = {}
    for mk in (cards.get("markets") or {}).values() if isinstance(cards.get("markets"), dict) else []:
        for c in mk if isinstance(mk, list) else []:
            if isinstance(c, dict):
                by[c.get("id")] = c
    for c in (cards.get("cards") or {}).values() if isinstance(cards.get("cards"), dict) else cards.get("cards") or []:
        if isinstance(c, dict):
            by[c.get("id")] = c
    T = {"dollar": ("달러 인덱스", "%", 2.0, "원자재는 달러로 사고팔아서, 달러가 비싸지면 값이 눌리는 때가 많아요."),
         "us10y": ("미국 10년 금리", "%p", 0.2, "금리가 오르면 이자가 없는 금·은과 돈을 빌려 짓는 건설에 부담이 돼요."),
         "cugold": ("구리와 금의 값 비율", "%", 5.0, "경기를 타는 구리가 금보다 강하면 오르고, 불안이 커지면 내려요."),
         "export": ("한국 수출 증가율", "%p", 5.0, "세계 공장이 얼마나 도는지를 먼저 보여 주는 숫자로 자주 쓰여요. 반도체값이 오른 몫도 들어 있어요.")}
    out = []
    for k, (name, unit, band, why) in T.items():
        rows, c = hist.get(k) or [], by.get(k) or {}
        if not rows or not c.get("source_url"):
            out.append({"id": k, "name": name, "why": why, **src(None, None, "PENDING_SOURCE", None, False)})
            continue
        d0, v0 = rows[-1]
        b = back(rows, d0, 91, 32 if k == "export" else 10)
        ch = None if not b else round(v0 - b[1], 2) if unit == "%p" else round((v0 / b[1] - 1) * 100, 1)
        out.append({"id": k, "name": name, "why": why, "v": round(v0, 3), "date": d0, "chg3": ch, "unit": unit, "dir": side(ch, band),
                    **{f: c.get(f) for f in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")}, "resolved": True})
    return out


def flip(items, trade):
    """거꾸로 보기: 산업(수출 품목)마다 어떤 원자재를 쓰고 지금 어느 쪽인지."""
    m = {}
    for i in items:
        for u in i["uses"]:
            for t in u["trade"]:
                x = m.setdefault(t["name"], {"name": t["name"], "yoy3": t["yoy3"], "dir": t["dir"], "linked": t["linked"], "ym": t["ym"], "mats": {}})
                x["mats"].setdefault(i["id"], {"id": i["id"], "name": i["name"], "trend": (i.get("price") or {}).get("trend", "기록 부족"), "effect": u["effect"], "dir": (i.get("price") or {}).get("dir")})
    out = [{**x, "mats": list(x["mats"].values())} for x in m.values()]
    return sorted(out, key=lambda x: -len(x["mats"]))


def build(guide, hist, old, now, docs, prices, snaps, proxy=None):
    """docs: trade·themes·perf·ihist·cards. prices(g)->[(날짜, 값)], snaps: {code: {...}}."""
    today = now.date().isoformat()
    linked = set(guide["linked"])
    trade = {x["name"]: x for x in docs["trade"].get("items") or []}
    themes = {t["name"]: t["no"] for gr in docs["themes"].get("groups") or [] for t in gr.get("themes") or []}
    perf = docs["perf"] if docs["perf"].get("themes") else {"themes": {}, "periods": []}
    items, errors, nh = [], {}, {}
    prev = {i["id"]: i for i in (old or {}).get("items") or []}
    for g in guide["items"]:
        i, code = g["id"], g["code"]
        have = hist.get(i) or []
        got, err = [], None
        try:
            got = [] if g.get("hist") == "list" else prices(g, FULL_PAGES if len(have) < ENOUGH else DAILY_PAGES)
        except Exception as ex:  # noqa: BLE001
            err = str(ex)[:120]
        s = snaps.get(code)
        if s:
            got = [*got, (s["d"], s["v"])]
        if not got:
            errors[i] = err or "값을 받지 못했어요"
        rows = nh[i] = merge(have, got, today)
        p, x, line = price(g, rows, today), g.get("px"), rows
        if x and p and p["chg"]["1y"] is None:   # 1년치가 쌓이기 전에는 추세만 대신하는 값으로 재요
            pk, pr, perr = f"px:{i}", [], None
            try:
                pr = proxy(x) if proxy else []
            except Exception as ex:  # noqa: BLE001
                perr = str(ex)[:120]
            line2 = nh[pk] = merge(hist.get(pk), pr, today)
            q = price(g, clean(line2), today)
            if q and q["dir"]:
                line, url = clean(line2), PX_URL[x["kind"]].format(x["code"].split(".")[0])
                p = {**q, "v": p["v"], "date": p["date"], "basis": {"name": x["name"], "date": q["date"], "v": q["v"], **src(q["date"] + "T00:00:00+09:00", 24 * 100 if x["monthly"] else 240, "aggregator_api", url)}}
                p["late"] = (date.fromisoformat(today) - date.fromisoformat(q["date"])).days > (100 if x["monthly"] else LATE_DAYS)
            if not pr:
                errors[i] = "추세를 재는 값을 받지 못했어요" + (f"({perr})" if perr else "")
        least = 1 if p and p.get("basis") and x["monthly"] else 5
        uses = uses_of(g, trade, themes, perf, linked)
        tn = list(dict.fromkeys(t["name"] for u in uses for t in u["trade"] if not t["linked"]))[:1]   # 대표 품목 하나. 여럿을 더하면 큰 품목(자동차)이 다 가려요
        sers = [trade[n]["ser"] for n in tn if trade[n].get("ser")]
        alt = snaps.get(g.get("alt") or "")
        r = reading(g, p, uses)
        ok_at = now.isoformat(timespec="seconds") if got else (prev.get(i) or {}).get("ok_at")
        items.append({"id": i, "name": g["name"], "group": g["group"], "unit": g["unit"], "mode": g["mode"], "price": p, "uses": uses, "read": r,
                      "pair": pair(line, sers, tn, least=least) if sers and g["mode"] == "demand" else None,
                      "same": together(line, sers, least) if sers and g["mode"] == "demand" else None,
                      "alt": {"name": alt["name"], "v": alt["v"], "unit": alt["unit"], "date": alt["d"], **src(alt["d"] + "T00:00:00+09:00", 120, "aggregator_api", PAGE.format(g["cat"], g["alt"]))} if alt else None,
                      "ok_at": ok_at, **(src(p["date"] + "T00:00:00+09:00", 120, "aggregator_api", PAGE.format(g["cat"], code)) if p else src(None, None, "PENDING_SOURCE", PAGE.format(g["cat"], code), False))})
    P, ks = perf["periods"], (perf.get("bench") or {}).get("KOSPI") or []
    k3 = {k: ks[P.index(n)] for k, n in (("m1", "1개월"), ("m3", "3개월"), ("y1", "1년")) if n in P and len(ks) == len(P)}
    base = {"trade": src(docs["trade"].get("updated"), 960, "primary_filing", "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c", bool(trade)),
            "theme": src(docs["perf"].get("updated"), 96, "aggregator_api", "https://finance.naver.com/sise/theme.naver", bool(perf["themes"]))}
    return {"updated": now.isoformat(timespec="seconds"),
            "scope": "한국 수출과 국내 테마 주가로 본 산업 모습이에요. 원자재값은 세계 수요로 정해지니, 세계 수요 전체를 보여 주는 숫자는 아니에요.",
            "note": f"추세는 1개월 {BAND['1m']:.0f}%, 3개월 {BAND['3m']:.0f}% 넘게 움직였는지로 정해요. 천연가스는 원래 크게 흔들려서 두 배로 잡아요. 보드가 정한 선이고 앞날을 맞히는 숫자가 아니에요.",
            "kospi": k3, "base": base, "summary": summary(items), "macro": macro(docs["ihist"], docs["cards"]), "items": items, "by_industry": flip(items, trade), "errors": errors}, nh


def quarter_yoy(rows):
    """분기 평균값이 1년 전 같은 분기보다 몇 % 달라졌는지 {"2026.09": 12.3}. 석 달이 다 있는 분기만 세요."""
    q = {}
    for d, v in rows:
        y, m = int(d[:4]), int(d[5:7])
        q.setdefault((y, (m + 2) // 3 * 3), {}).setdefault(m, []).append(v)
    avg = {k: sum(sum(v) / len(v) for v in ms.values()) / 3 for k, ms in q.items() if len(ms) == 3}
    return {f"{y}.{m:02d}": round((v / avg[(y - 1, m)] - 1) * 100, 1) for (y, m), v in sorted(avg.items()) if avg.get((y - 1, m))}


def same_weeks(a, b, n=52, least=40):
    """두 값이 같은 쪽으로 움직인 주의 수 [같은 쪽, 견준 주]. 기록이 모자라면 None."""
    A, B = ({date.fromisoformat(d).isocalendar()[:2]: v for d, v in r} for r in (a, b))
    ks = sorted(set(A) & set(B))[-(n + 1):]
    mv = [((A[k] - A[j]), (B[k] - B[j])) for j, k in zip(ks, ks[1:]) if A[k] != A[j] and B[k] != B[j]]
    return [sum((x > 0) == (y > 0) for x, y in mv), len(mv)] if len(mv) >= least else None


def fin_rows(j, last):
    """네이버 재무 응답 -> [[분기, 매출, 영업이익, 순이익]] (억원). 증권사 전망 칸은 빼요."""
    f = j.get("financeInfo") or {}
    cols = {r["title"]: r.get("columns") or {} for r in f.get("rowList") or []}
    sales = next((k for k in ("매출액", "영업수익", "순영업수익") if k in cols), None)
    out = []
    for t in f.get("trTitleList") or []:
        if t.get("isConsensus") == "Y":
            continue
        v = [fnum((cols.get(k) or {}).get(t["key"], {}).get("value")) for k in (sales, "영업이익", "당기순이익")]
        if v[0] is not None:
            out.append([f"{t['key'][:4]}.{t['key'][4:6]}", *v])
    return sorted(out)[-last:]


def firm_of(k, meta, mats, lines, now, get_json, chart, prof):
    """회사 하나의 매출·이익과 주가. 못 받은 칸은 비워요."""
    mk, code = k.split(":")
    out = {"cur": "억원" if mk == "kr" else "백만달러"}
    if mk == "kr":
        base = f"https://m.stock.naver.com/api/stock/{code}/finance/"
        out["y"], out["q"] = fin_rows(get_json(base + "annual"), 2), fin_rows(get_json(base + "quarter"), 5)
        url, tier = f"https://m.stock.naver.com/domestic/stock/{code}/finance/quarter", "aggregator_api"
    else:
        x = prof.get(k) or {}
        out["y"], out["q"] = [[*r, None] for r in (x.get("fin_y") or [])[-2:]], [[*r, None] for r in (x.get("fin_q") or [])[-5:]]
        url, tier = ((x.get("src") or {}).get("main") or {}).get("u"), "primary_filing"
    if not out["y"] and not out["q"]:
        raise RuntimeError("실적 없음")
    rows = [r for r in chart(k, meta) if r[0] < now.date().isoformat()]     # 오늘 값에는 저녁 거래가 섞일 수 있어 어제까지만 봐요
    if rows:
        b = back(rows, rows[-1][0], SPANS["3m"], SLACK["3m"])
        out.update(px_d=rows[-1][0], m3=round((rows[-1][1] / b[1] - 1) * 100, 1) if b else None)
        out["co"] = {m: w for m in mats if (w := same_weeks(rows, lines.get(m) or []))}
    y, m = map(int, (out["q"] or out["y"])[-1][0].split("."))
    end = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat()
    return {**out, "prof": k in prof, "at": now.isoformat(timespec="seconds"), **src(end + "T00:00:00+09:00", 24 * 175, tier, url, bool(url))}


def firms_of(F, old, now, lines, get_json, chart, prof):
    """연결 회사의 숫자. 하루 안에 받은 것은 다시 쓰고, 못 받으면 지난 숫자와 지난 날짜를 그대로 둬요."""
    mats = {}
    for i, x in (F.get("items") or {}).items():
        for ln in x["links"]:
            mats.setdefault(ln["firm"], []).append(i)
    old = old or {}

    def one(k):
        o = old.get(k)
        if o and _ts(o.get("at")) and now - _ts(o["at"]) < timedelta(hours=FIRM_HOURS):
            return o, None
        try:
            return firm_of(k, F["firms"][k], mats[k], lines, now, get_json, chart, prof), None
        except Exception:  # noqa: BLE001
            return o, k
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(one, mats))
    return {k: o for k, (o, _) in zip(mats, got) if o}, [b for _, b in got if b]


def snapshot(cats, get):
    """네이버 시장지표 목록의 지금 값 {코드: {d, v, name, unit}}. 실패한 묶음은 건너뛰어요."""
    out, bad = {}, []
    for c in cats:
        try:
            rows = get(LIST_URL.format(c)).json()
            rows = rows if isinstance(rows, list) else rows.get("result") or rows.get("items") or []
            for r in rows:
                v, d = fnum(r.get("closePrice")), str(r.get("localTradedAt") or "")[:10]
                if v and re.fullmatch(r"\d{4}-\d\d-\d\d", d):
                    out[r["reutersCode"]] = {"d": d, "v": v, "name": r.get("name"), "unit": r.get("unit")}
        except Exception as ex:  # noqa: BLE001
            bad.append(f"{c}: {str(ex)[:80]}")
    return out, bad


# ── 점검 ─────────────────────────────────────────────
def _texts(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            if k not in ("sources", "url", "source_url"):
                yield from _texts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _texts(v)


def _ts(s):
    try:
        t = datetime.fromisoformat(str(s))
        return t if t.tzinfo else None
    except ValueError:
        return None


def check_guide(G):
    from boardcheck import DIRECT  # noqa: PLC0415
    P, ids = [], set()
    for g in G.get("items") or []:
        k = g.get("id")
        if k in ids:
            P.append(f"{k}: 이름표가 겹쳐요")
        ids.add(k)
        for f in ("name", "group", "code", "cat", "unit", "mode", "uses", "share_basis", "supply", "up", "down", "watch", "sources"):
            if not g.get(f):
                P.append(f"{k}: {f} 칸이 비었어요")
        if g.get("mode") not in MODES:
            P.append(f"{k}: mode 는 {MODES} 중 하나")
        for u in g.get("uses") or []:
            if not u.get("name") or not u.get("how") or u.get("effect") not in EFFECTS:
                P.append(f"{k}: 쓰는 산업 '{u.get('name')}' 의 설명·effect 확인")
        for s in g.get("sources") or []:
            if not str(s.get("url", "")).startswith("https://") or s.get("source_tier") not in TIERS or not s.get("outlet") or not s.get("date"):
                P.append(f"{k}: 출처 확인 {s.get('title')}")
    for x in G.get("planned") or []:
        if x.get("source_tier") != "PENDING_SOURCE" or x.get("resolved") is not False or not x.get("why"):
            P.append(f"준비 중 {x.get('name')}: PENDING_SOURCE·resolved·why 확인")
    P += [f"권유로 읽힐 수 있는 말: …{DIRECT.search(t).group(0)}…" for t in _texts(G) if DIRECT.search(t)]
    return P


def check_firms(F, G):
    """연결 회사 파일: 모든 원자재에 회사가 있고, 칸이 다 찼고, 근거 보고서가 달렸는지."""
    from boardcheck import DIRECT  # noqa: PLC0415
    P, firms, its = [], F.get("firms") or {}, F.get("items") or {}
    if not _ts(F.get("updated")):
        P.append("연결 회사: updated 확인")
    P += [f"연결 회사: {g['name']} 이 빠졌어요" for g in G["items"] if g["id"] not in its]
    used = set()
    for k, f in firms.items():
        if not re.fullmatch(r"kr:\d{6}|us:[A-Z.]+", k) or any(not f.get(x) for x in ("name", "biz", "cust", "src")):
            P.append(f"연결 회사 {k}: 이름·사업·매출처·출처 칸 확인")
        for s in f.get("src") or []:
            if not str(s.get("url", "")).startswith("https://") or s.get("source_tier") not in TIERS or s.get("read") not in READS or not s.get("title") or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(s.get("date"))):
                P.append(f"연결 회사 {k}: 출처의 주소·등급·읽음·제목·날짜 확인")
    for i, x in its.items():
        n = x.get("insight") or {}
        if any(not n.get(f) for f in ("mean", "so", "flow", "judge")) or len(n.get("flow") or []) < 2 or any(not w.get("when") or not w.get("then") for w in n.get("flow") or []):
            P.append(f"연결 회사 {i}: insight 의 mean·so·flow(둘 이상)·judge 확인")
        if len(x.get("links") or []) < 2:
            P.append(f"연결 회사 {i}: 회사가 두 곳이 안 돼요")
        seen = set()
        for ln in x.get("links") or []:
            k = ln.get("firm")
            used.add(k)
            if k not in firms or k in seen:
                P.append(f"연결 회사 {i}: {k} 이(가) 명단에 없거나 두 번 나와요")
            seen.add(k)
            if ln.get("role") not in ROLES or ln.get("rise") not in RISE or ln.get("basis") not in BASIS or any(not ln.get(f) for f in ("does", "size", "why", "fall", "check")):
                P.append(f"연결 회사 {i}·{k}: role·rise·basis·does·size·why·fall·check 확인")
        for g in x.get("gaps") or []:
            if g.get("resolved") is not False or not g.get("text"):
                P.append(f"연결 회사 {i}: gaps 는 text 와 resolved: false")
    P += [f"연결 회사 {k}: 어느 원자재에도 이어지지 않아요" for k in firms if k not in used]
    P += [f"권유로 읽힐 수 있는 말: …{DIRECT.search(t).group(0)}…" for t in _texts(F) if DIRECT.search(t)]
    return P


def check_ai(A, G, prev=None):
    from boardcheck import DIRECT  # noqa: PLC0415
    P, known = [], {g["id"] for g in G["items"]}
    if not _ts(A.get("updated")):
        P.append("updated 확인")
    for k, x in (A.get("items") or {}).items():
        bad = lambda m, k=k: P.append(f"{k}: {m}")  # noqa: E731
        if k not in known:
            bad("읽는 법에 없는 원자재예요")
        for f in ("updated_at", "data_cutoff", "headline", "why", "link", "paths", "gaps", "sources", "history", "say"):
            if not x.get(f):
                bad(f"{f} 칸이 비었어요")
        if not _ts(x.get("updated_at")):
            bad("updated_at 확인")
        S, used = x.get("sources") or {}, set()
        for i, s in S.items():
            if s.get("source_tier") not in TIERS or s.get("read") not in READS or not str(s.get("url", "")).startswith("https://") or not s.get("outlet") or not re.fullmatch(r"\d{4}(-\d{2}){0,2}", str(s.get("date"))):
                bad(f"출처 {i} 의 등급·읽음·주소·매체·날짜 확인")
        for w in [*(x.get("why") or []), *(x.get("link") or [])]:
            if w.get("kind") not in KINDS or not w.get("text"):
                bad("why·link 는 kind(사실·해석)와 text 가 있어야 해요")
            if not w.get("src") or [i for i in w["src"] if i not in S]:
                bad(f"근거 출처 확인: {str(w.get('text'))[:30]}")
            used.update(w.get("src") or [])
        if any(not p.get("when") or not p.get("then") for p in x.get("paths") or []) or len(x.get("paths") or []) < 2:
            bad("paths 는 when·then 이 있는 두 갈래 이상이어야 해요")
        for g in x.get("gaps") or []:
            if g.get("resolved") is not False or not g.get("text"):
                bad("gaps 는 text 와 resolved: false 가 있어야 해요")
        for i in sorted(set(S) - used):
            bad(f"출처 {i} 를 아무 데서도 쓰지 않아요")
        for s in x.get("say") or []:
            if re.search(r"[():：%]|PENDING|resolved", s):
                bad(f"음성 문장에 괄호·콜론·기호·내부 낱말: {s[:40]}")
        h = x.get("history") or [{}]
        if h[-1].get("headline") != x.get("headline") or not _ts(h[-1].get("at")):
            bad("history 마지막 줄이 지금 headline 과 달라요")
        o = ((prev or {}).get("items") or {}).get(k, {}).get("history") or []
        if h[:len(o)] != o:
            bad("지난 history 줄을 고치거나 지웠어요(뒤에만 더해요)")
        P += [f"{k}: 권유로 읽힐 수 있는 말: …{DIRECT.search(t).group(0)}…" for t in _texts(x) if DIRECT.search(t)]
    P += [f"{k}: 원자재가 통째로 빠졌어요" for k in ((prev or {}).get("items") or {}) if k not in (A.get("items") or {})]
    return P


def head(path):
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{path}"], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else {}


HOW = ("docs/commodity_ai.json 의 items 를 다시 써요. 본문을 연 출처만 쓰고, 왜 움직였는지(why)와 산업과의 이음(link)을 사실·해석으로 나눠요. "
       "한 매체의 전망을 확정된 일로 적지 않고, paths 는 '…하면 …할 수 있어요'처럼 조건으로만 써요. 확인하지 못한 것은 gaps 에 적어요. "
       "사고팔라는 말은 쓰지 않아요. history 는 뒤에만 더하고, 다 쓰면 updated 를 고친 뒤 --check.")


def dump(path):
    D, A = load(OUT), load(AI)
    Path(path).write_text(json.dumps({"how": HOW, "macro": D.get("macro"), "kospi": D.get("kospi"),
                                      "items": [{k: v for k, v in i.items() if k != "pair"} | {"price": {k: v for k, v in (i.get("price") or {}).items() if k != "week"}, "prev": (A.get("items") or {}).get(i["id"])} for i in D.get("items") or []]},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print("묶음을 만들었어요 →", path)


def main():
    from fredcache import get_csv  # noqa: PLC0415
    from indicators import get, naver_prices, naver_rows  # noqa: PLC0415  (requests 가 있어야 하는 부분은 여기서만)
    now = datetime.now(KST)
    G, hist = load(GUIDE), load(HIST)
    ih = load(ROOT / "data" / "indicators_hist.json")
    if not hist.get("copper") and ih.get("cugold") and ih.get("gold"):   # 처음 한 번: 투자지표가 쌓아 둔 값으로 채워요
        au = dict(ih["gold"])
        hist["copper"] = [[d, round(v * au[d] / 1000, 4)] for d, v in ih["cugold"] if d in au]
    for k in ("gold", "wti"):
        hist[k] = hist.get(k) or ih.get(k) or []
    snaps, bad = snapshot(sorted({g["cat"] for g in G["items"]}), get)
    down = []

    def prices(g, pages):
        if len(down) >= 3:   # 세 번 이어서 못 받으면 나머지는 기다리지 않아요
            raise RuntimeError("네이버 과거 값 응답 없음")
        got = naver_prices(g["cat"], g["code"], pages=pages)
        down[:] = [] if got else [*down, g["id"]]
        if not got:
            raise RuntimeError("네이버 과거 값 없음")
        return got

    def proxy(x):
        start = now - timedelta(days=KEEP_DAYS)
        if x["kind"] == "us":
            r = get(f"https://api.stock.naver.com/chart/foreign/item/{x['code']}/day?startDateTime={start:%Y%m%d}0000&endDateTime={now:%Y%m%d}2359")
            return naver_rows(r.json())
        if not os.environ.get("FRED_API_KEY"):
            raise RuntimeError("FRED 열쇠 없음")
        rows = [ln.split(",") for ln in get_csv(x["code"], f"{start:%Y-%m-%d}", timeout=(5, 12), direct=False).splitlines()[1:]]
        return [(d, fnum(v)) for d, v in rows if fnum(v)]
    docs = {"trade": load(DOCS / "trade.json"), "themes": load(DOCS / "themes.json"), "perf": load(DOCS / "theme_perf.json"), "ihist": ih, "cards": load(DOCS / "indicators.json")}
    D, nh = build(G, hist, load(OUT), now, docs, prices, snaps, proxy)
    if bad:
        D["errors"]["list"] = " / ".join(bad)
    lines = {g["id"]: nh.get(g["id"]) or [] for g in G["items"]}     # 1년치가 안 쌓인 원자재는 대신 재는 값으로 견줘요
    lines = {i: r if len(r) >= ENOUGH else clean(nh.get(f"px:{i}") or r) for i, r in lines.items()}
    for i in D["items"]:
        i["qy"] = dict(list(quarter_yoy(lines[i["id"]]).items())[-6:])
    F, old = load(FIRMS), load(OUT)
    prof = {f"{x['mk']}:{x['code']}": x for x in load(DOCS / "profile.json").get("items") or []}

    def chart(k, meta):
        kind, code = ("domestic", k[3:]) if k.startswith("kr:") else ("foreign", meta.get("nv") or k[3:])
        try:
            return naver_rows(get(f"https://api.stock.naver.com/chart/{kind}/item/{code}/day?startDateTime={now - timedelta(days=400):%Y%m%d}0000&endDateTime={now:%Y%m%d}2359").json())
        except Exception:  # noqa: BLE001  (주가를 못 받아도 실적은 보여요)
            return []
    D["firms"], D["firms_bad"] = firms_of(F, old.get("firms"), now, lines, lambda u: get(u).json(), chart, prof)
    HIST.parent.mkdir(exist_ok=True)
    HIST.write_text(json.dumps(nh, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    OUT.write_text(json.dumps(D, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"원자재 {len(D['items'])}개, 추세를 잰 것 {sum(bool(i['price'] and i['price']['dir']) for i in D['items'])}개, 못 받은 것 {list(D['errors'])}, 연결 회사 {len(D['firms'])}곳, 이번에 못 받은 회사 {D['firms_bad']}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        G = load(GUIDE)
        probs = check_guide(G) + check_firms(load(FIRMS), G) + check_ai(load(AI), G, head("docs/commodity_ai.json"))
        print("\n".join("✗ " + p for p in probs) if probs else "commodity_guide.json·commodity_firms.json·commodity_ai.json 문제 없음")
        sys.exit(1 if probs else 0)
    elif "--dump" in sys.argv:
        dump(sys.argv[sys.argv.index("--dump") + 1])
    else:
        main()
