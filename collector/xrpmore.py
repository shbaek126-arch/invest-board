"""XRP 추적 보완 자료 (xrp.py 가 부름, AI·열쇠 없음) -> docs/xrp.json 의 more

1) supply  XRP 원장: 전체 발행량(수수료로 태운 만큼 줄어듦)·에스크로·유통량           하루 한 번
2) unlock  XRP 원장: 리플 에스크로가 언제 얼마나 풀리는지(FinishAfter)               하루 한 번
3) rlusd   RLUSD 전체 발행량(CoinGecko) · 그중 XRP 원장 위에 있는 양(발행 지갑 원장)
4) deriv   OKX XRP 무기한 선물: 펀딩비·미결제약정·롱숏 계정 비율                    수집할 때마다
5) rel     비트코인·이더리움과 견줄 일봉(crypto.json 의 OKX 일봉)

못 받은 묶음은 지난 값을 그대로 두되 기준 시각을 새로 고치지 않고 missing 에 적어요(추정해서 채우지 않음).
"""
import json
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (compatible; invest-board/1.0)"}
RIPPLE_EPOCH = 946684800
RLUSD_ISSUER = "rMxCKbEDwqr76QuheSUMdEGf4B9xJ8m5De"
RLUSD_CUR = "524C555344000000000000000000000000000000"
LEDGER_DOC = "https://xrpl.org/docs/references/http-websocket-apis/public-api-methods/"
OKX = "https://www.okx.com/api/v5/"
KEEP = 400
NAMES = {"supply": "XRP 발행량·유통량", "unlock": "에스크로 풀림 일정", "rlusd": "RLUSD 발행량", "deriv": "XRP 선물(OKX)", "rel": "비트코인·이더리움 비교"}


def iso(ts=None):
    return (datetime.fromtimestamp(ts, timezone.utc) if ts else datetime.now(timezone.utc)).isoformat(timespec="seconds")


def meta(as_of, hours, tier, url):
    return {"as_of_timestamp": as_of, "max_age_hours": hours, "source_tier": tier, "source_url": url}


def get(url):
    r = requests.get(url, headers=UA, timeout=25)
    r.raise_for_status()
    return r.json()


# ---------------- XRP 원장 ----------------
def total_coins(rpc, seq="validated"):
    """(전체 발행량 XRP, 원장 마감 시각). 못 읽으면 None"""
    try:
        led = rpc("ledger", {"ledger_index": seq})["ledger"]
        return int(led["total_coins"]) / 1e6, led["close_time"] + RIPPLE_EPOCH
    except Exception:
        return None


def escrows(rpc, acct, ledger="validated"):
    """이 지갑이 걸어 둔 XRP 에스크로 [(풀리는 시각 또는 None, XRP)]. 한 쪽이라도 못 읽으면 None(일부만 더해 적게 보이지 않게)"""
    out, marker = [], None
    for _ in range(50):
        p = {"account": acct, "type": "escrow", "limit": 400, "ledger_index": ledger}
        if marker:
            p["marker"] = marker
        j = rpc("account_objects", p)
        if j and j.get("error") == "actNotFound":
            return out
        if not j or j.get("error"):
            return None
        for o in j.get("account_objects", []):
            if o.get("Account", acct) == acct and isinstance(o.get("Amount"), str):  # 남이 이 지갑 앞으로 건 것과 토큰 에스크로는 뺌
                fa = o.get("FinishAfter")
                out.append((fa + RIPPLE_EPOCH if fa else None, int(o["Amount"]) / 1e6))
        marker = j.get("marker")
        if not marker:
            return out
    return None


def unlock_rows(objs):
    """[(시각, XRP)] -> [[한국 날짜, XRP]] 날짜순. 시각이 없는 것(조건부)은 ''"""
    g = defaultdict(float)
    for ts, amt in objs:
        g[datetime.fromtimestamp(ts, KST).strftime("%Y-%m-%d") if ts else ""] += amt
    return [[d, round(v)] for d, v in sorted(g.items())]


def rlusd_ledger(rpc, seq="validated"):
    j = rpc("gateway_balances", {"account": RLUSD_ISSUER, "ledger_index": seq})
    try:
        v = (j.get("obligations") or {})[RLUSD_CUR]
        return round(float(v))
    except Exception:
        return None


def ledger_daily(cache, rpc, rip, pool_map, now=None):
    """하루 한 번. 묶음마다 따로 성공을 적어서, 못 받은 것만 다음 수집(30분 뒤)에 다시 받아요. cache 를 고치고 못 받은 이름을 돌려줘요."""
    today = (now or datetime.now(KST)).strftime("%Y-%m-%d")
    m, miss = cache.setdefault("more", {}), []
    coins, rl = m.setdefault("coins", {}), m.setdefault("rlusd", {})
    if today not in coins:
        t = total_coins(rpc)
        if t:
            coins[today], m["coins_at"] = round(t[0], 1), iso(t[1])
        else:
            miss.append("supply")
    if (m.get("unlock") or {}).get("d") != today:
        try:
            per = pool_map(lambda a: escrows(rpc, a), rip())
        except Exception as e:  # noqa: BLE001
            print("[실패] 에스크로 지갑 목록", e)
            per = []
        if per and all(x is not None for x in per):
            m["unlock"] = {"d": today, "at": iso(), "rows": unlock_rows([o for x in per for o in x])}
            day = cache.get("days", {}).get(today)
            if day and day.get("escrow") is None:  # 잔고 기록 때 에스크로만 못 읽었으면 여기서 채움
                day["escrow"] = round(sum(v for _, v in m["unlock"]["rows"]))
        else:
            miss.append("unlock")
    if today not in rl:
        v = rlusd_ledger(rpc)
        if v is None:
            miss.append("rlusd")
        else:
            rl[today], m["rlusd_at"] = v, iso()
    for k in ("coins", "rlusd"):
        m[k] = {d: m[k][d] for d in sorted(m[k])[-KEEP:]}
    return miss


def backfill(cache, rpc, rip, ledger_seq, pool_map, budget=480, esc_weeks=14):
    """지난 기록이 있는 날(1주 간격)의 발행량·에스크로·RLUSD 를 거꾸로 채워요. 시간이 다 되면 멈추고 다음 수집에서 이어서 해요."""
    m, days = cache.setdefault("more", {}), cache.get("days", {})
    if m.get("backfilled"):
        return
    end, coins, rl, tries = time.time() + budget, m.setdefault("coins", {}), m.setdefault("rlusd", {}), m.setdefault("tries", {})
    today = datetime.now(KST).strftime("%Y-%m-%d")
    lo_esc = (datetime.now(KST) - timedelta(weeks=esc_weeks)).strftime("%Y-%m-%d")

    def left():
        return [d for d in sorted(days, reverse=True) if d < today and tries.get(d, 0) < 3
                and (d not in coins or (d >= lo_esc and (days[d].get("escrow") is None or d not in rl)))]
    accts = None
    for d in left():
        if time.time() > end:
            print("지난 원장 채우기: 시간이 다 되어 다음에 이어서")
            return
        tries[d] = tries.get(d, 0) + 1
        seq = ledger_seq(datetime.fromisoformat(d + "T23:59:00+09:00").timestamp())
        if not seq:
            continue
        if d not in coins:
            t = total_coins(rpc, seq)
            if t:
                coins[d] = round(t[0], 1)
        if d >= lo_esc:
            if days[d].get("escrow") is None:
                accts = accts or rip()
                per = pool_map(lambda a, s=seq: escrows(rpc, a, s), accts)
                if per and all(x is not None for x in per):
                    days[d]["escrow"] = round(sum(o[1] for x in per for o in x))
            if d not in rl:
                v = rlusd_ledger(rpc, seq)
                if v is not None:
                    rl[d] = v
        print("  지난 원장", d, coins.get(d), days[d].get("escrow"), rl.get(d))
    if not left():
        m["backfilled"] = today
        m.pop("tries", None)


# ---------------- 공개 API ----------------
def rlusd_total():
    j = get("https://api.coingecko.com/api/v3/coins/ripple-usd/market_chart?vs_currency=usd&days=365&interval=daily")
    px, mc = j["prices"], j["market_caps"]
    out = {}
    for (t, p), (_, c) in zip(px, mc):
        if p and c:
            out[datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%d")] = round(c / p)
    if not out:
        raise RuntimeError("RLUSD 발행량이 비어 있음")
    return sorted([d, v] for d, v in out.items()), iso(px[-1][0] / 1000)


def fund_daily(rows, old=None):
    """8시간마다 붙는 펀딩비 -> [[UTC 날짜, 하루 합계 %]]. 하루치가 다 들어온 날만 새로 적어요(정산 간격은 자료에서 읽음)."""
    ts = sorted((int(r["fundingTime"]) // 1000, float(r.get("realizedRate") or r["fundingRate"])) for r in rows)
    if len(ts) < 2:
        return old or []
    step = min(b[0] - a[0] for a, b in zip(ts, ts[1:]) if b[0] > a[0])
    g = defaultdict(list)
    for t, r in ts:
        g[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")].append(r)
    out = dict(old or [])
    out.update({d: round(sum(v) * 100, 5) for d, v in g.items() if len(v) >= round(86400 / step)})
    return sorted([d, v] for d, v in out.items())[-KEEP:]


def okx_rows(j, old=None, col=1, digits=2):
    """OKX 하루 통계(홍콩 0시 기준) -> [[날짜, 값]]. 지난 기록과 합쳐요."""
    out = dict(old or [])
    for r in j["data"]:
        out[datetime.fromtimestamp(int(r[0]) / 1000 + 8 * 3600, timezone.utc).strftime("%Y-%m-%d")] = round(float(r[col]), digits)
    return sorted([d, v] for d, v in out.items())[-KEEP:]


def deriv(old=None):
    old = old or {}
    now = get(OKX + "public/funding-rate?instId=XRP-USDT-SWAP")["data"][0]
    hist = get(OKX + "public/funding-rate-history?instId=XRP-USDT-SWAP&limit=100")["data"]
    oi = get(OKX + "rubik/stat/contracts/open-interest-volume?ccy=XRP&period=1D")
    ls = get(OKX + "rubik/stat/contracts/long-short-account-ratio?ccy=XRP&period=1D")
    step = (int(now["nextFundingTime"]) - int(now["fundingTime"])) / 1000 if now.get("nextFundingTime") else 28800
    rate = float(now["fundingRate"])
    return {"rate": round(rate * 100, 5), "year": round(rate * 100 * 86400 / (step or 28800) * 365, 1),
            "fund": fund_daily(hist, old.get("fund")), "oi": okx_rows(oi, old.get("oi"), digits=0), "ls": okx_rows(ls, old.get("ls")),
            **meta(iso(), 3, "aggregator_api", OKX + "public/funding-rate?instId=XRP-USDT-SWAP")}


def rel(crypto):
    P = crypto["px"]
    R = {k: dict(P["rows"][k]) for k in ("XRP", "BTC", "ETH")}
    ds = sorted(set(R["XRP"]) & set(R["BTC"]) & set(R["ETH"]))[-KEEP:]
    if not ds:
        raise RuntimeError("비교할 일봉이 없음")
    return {"rows": [[d, R["XRP"][d], R["BTC"][d], R["ETH"][d]] for d in ds], **{k: P[k] for k in ("as_of_timestamp", "source_tier", "source_url")}, "max_age_hours": 6}


def build(cache, old, crypto_file, miss):
    """화면용 묶음. miss: 원장에서 못 받은 이름들"""
    m, out, missing = cache.get("more") or {}, {}, set(miss)
    days = cache.get("days", {})
    coins = m.get("coins") or {}
    if coins:
        d = max(coins)
        esc = max((k for k, v in days.items() if v.get("escrow")), default=None)
        out["supply"] = {"d": d, "total": coins[d], "escrow": days[esc]["escrow"] if esc else None, "escrow_d": esc,
                         "rows": [[k, coins[k]] for k in sorted(coins)], **meta(m.get("coins_at"), 26, "primary_filing_onchain", LEDGER_DOC + "ledger-methods/ledger")}
    if m.get("unlock"):
        out["unlock"] = {"rows": m["unlock"]["rows"], **meta(m["unlock"]["at"], 26, "primary_filing_onchain", LEDGER_DOC + "account-methods/account_objects")}
    o = old.get("rlusd") or {}
    try:
        rows, at = rlusd_total()
    except Exception as e:  # noqa: BLE001
        print("[실패] RLUSD", e)
        rows, at = o.get("rows"), o.get("as_of_timestamp")
        missing.add("rlusd")
    if rows:
        out["rlusd"] = {"rows": rows, "xrpl": [[k, v] for k, v in sorted((m.get("rlusd") or {}).items())], "xrpl_at": m.get("rlusd_at"),
                        "xrpl_url": LEDGER_DOC + "account-methods/gateway_balances", **meta(at, 26, "aggregator_api", "https://www.coingecko.com/en/coins/ripple-usd")}
    for k, fn in (("deriv", lambda: deriv(old.get("deriv"))), ("rel", lambda: rel(json.loads(crypto_file.read_text(encoding="utf-8"))))):
        try:
            out[k] = fn()
        except Exception as e:  # noqa: BLE001
            print("[실패]", NAMES[k], e)
            missing.add(k)
            if old.get(k):
                out[k] = old[k]
    out["missing"] = [NAMES[k] for k in NAMES if k in missing]
    return out


# ---------------- 같은 소식 묶기 ----------------
_STOP = set("xrp ripple 리플 엑스알피 the a an of to in on for and as is at with by its from 단독 속보 종합 시세 기자 뉴스".split())


def _tok(t):
    w = re.findall(r"[a-z]+|\d[\d.,]*|[가-힣]+", re.sub(r"\[[^\]]*\]", " ", t.lower()))
    return {x.rstrip(".,") for x in w if x not in _STOP and (len(x) > 1 or x.isdigit())}


def group_news(items, hours=72):
    """여러 언론이 같은 소식을 쓴 기사를 한 묶음으로(g = 가장 먼저 나온 기사 id). 숫자가 서로 다르면 다른 소식으로 봐요."""
    seen = []  # (시각, 낱말, 숫자, 묶음 id)
    for it in sorted(items, key=lambda i: i["time"]):
        it.pop("g", None)
        t, w = datetime.fromisoformat(it["time"]).timestamp(), _tok(it["title"])
        num = {x for x in w if x[0].isdigit()}
        seen = [s for s in seen if t - s[0] <= hours * 3600]
        best, gid = 0, None
        for _, w2, n2, g2 in seen:
            if num and n2 and not (num & n2):
                continue
            both = len(w & w2)
            if both >= 3 and both / len(w | w2) > best:
                best, gid = both / len(w | w2), g2
        if best >= 0.5:
            it["g"] = gid
        seen.append((t, w, num, it.get("g") or it["id"]))
    return items
