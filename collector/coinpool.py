"""⭐ 내가 관심있는 코인 -> docs/coin_pool.json (카드), docs/coin_px.json (일봉), docs/coin_index.json (검색 목록)

2026-12-27 사용자 요청: 아이디마다 관심 코인을 8종까지 넣고 빼고, 넣은 코인은 주기적으로 계속 모은다.
어느 코인을 모을지는 docs/coin_list.json (모든 아이디의 목록을 합친 것). 누가 골랐는지는 워커 KV 에만 있고 여기에는 없다.

  python collector/coinpool.py                  crypto.yml 이 30분마다 (crypto.py 다음에)
  COIN_LIST='[{"id":"dogecoin","s":"DOGE","n":"도지코인"}]' python collector/coinpool.py
                                                coin_req.yml 이 목록이 바뀐 직후에

- 시세·등락: CoinGecko 한 번에. 업비트·김프·ETF·기사: 방금 모은 crypto.json 에서. 선물: OKX.
- 기호가 같은 다른 코인이 많아서, 업비트·OKX 값은 CoinGecko 값과 견주어 맞을 때만 쓴다(same).
- 못 받은 값은 추정하지 않는다. 시세를 못 받으면 지난 값과 지난 시각을 그대로 두고 errors 에 적는다.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

import crypto as C

D = C.ROOT / "docs"
BASE = [("bitcoin", "BTC", "비트코인"), ("ethereum", "ETH", "이더리움"), ("ripple", "XRP", "XRP"), ("solana", "SOL", "솔라나")]
ALWAYS = [*BASE, ("stellar", "XLM", "스텔라루멘")]   # 아무도 고르지 않아도 늘 모으는 코인(코인 추적_1종의 견주기 표 처음 목록, 2026-12-28). 워커 COIN_ALWAYS 와 같게
MAX = 40        # 모두 합친 코인 수 (워커 COIN_ALL_MAX 와 같게)
PX_AGE = 6      # 일봉을 다시 받는 간격(시간)
IDX_AGE = 24    # 검색 목록을 다시 받는 간격(시간)
IDX_PAGES = 4   # 시가총액 순 250개씩
GAP = 0.25      # 기호가 같은 다른 코인인지 가르는 값 차이
ID_RX = re.compile(r"[a-z0-9][a-z0-9._\-]{0,79}")
OKX = "https://www.okx.com/api/v5"


def load(name, default):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(name, j):
    (D / name).write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def old_h(t):
    """t 가 몇 시간 전인지 (없으면 아주 오래전)"""
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(t)).total_seconds() / 3600
    except (TypeError, ValueError):
        return 1e9


def clean(rows):
    """목록 정리: 늘 모으는 코인(ALWAYS)은 꼭 넣고(고른 적 없는 아이디의 처음 목록), 모양이 틀린 것과 겹친 것은 뺀다"""
    out = {i: {"id": i, "s": s, "n": n} for i, s, n in ALWAYS}
    for x in rows or []:
        if not isinstance(x, dict) or not ID_RX.fullmatch(str(x.get("id") or "")):
            continue
        s = re.sub(r"[^0-9A-Za-z._$\-]", "", str(x.get("s") or ""))[:15].upper()
        n = re.sub(r"[<>\"'\\\\]", "", str(x.get("n") or "")).strip()[:40]
        if s and x["id"] not in out:
            out[x["id"]] = {"id": x["id"], "s": s, "n": n or s}
    return list(out.values())[:MAX]


def same(a, b):
    """두 값(달러)이 같은 코인의 값으로 볼 만한지"""
    return bool(a and b and abs(a / b - 1) <= GAP)


def markets(ids):
    q = "&".join([f"{C.CG}/coins/markets?vs_currency=usd&ids={','.join(ids)}", "per_page=100", "sparkline=true", "price_change_percentage=1h,24h,7d,30d"])
    return {c["id"]: C.cg_row(c) for c in C.get(q).json()}


def upbit_now(L, cr):
    """김프가 어긋나지 않게 업비트 원화 값도 시세와 같은 때에 다시 받아요. {"kr":…, "kimchi":…} 를 새 값으로 바꾼 crypto.json 사본"""
    kr = cr.get("kr") or {}
    S = [c["s"] for c in L if c["s"] in (kr.get("names") or {})]
    T = C.get("https://api.upbit.com/v1/ticker?markets=" + ",".join(f"KRW-{s}" for s in dict.fromkeys([*S, "USDT"])), tries=2).json()
    px = {t["market"][4:]: [t["trade_price"], round(t["signed_change_rate"] * 100, 2), round(t["acc_trade_price_24h"] / 1e8)] for t in T}
    return {**cr, "kr": {**kr, "px": {**(kr.get("px") or {}), **px}}, "kimchi": {**(cr.get("kimchi") or {}), "usdt_krw": px["USDT"][0]}}


def okx_last(kind):
    """OKX 에 있는 USDT 상품의 지금 값. {기호: 달러}"""
    end = "-USDT" if kind == "SPOT" else "-USDT-SWAP"
    return {t["instId"][:-len(end)]: float(t["last"] or 0) for t in C.get(f"{OKX}/market/tickers?instType={kind}").json()["data"] if t["instId"].endswith(end)}


def okx_px(s):
    rows, after = {}, ""
    for _ in range(2):
        d = C.get(f"{C.PX_URL}?instId={s}-USDT&bar=1Dutc&limit=300{after}").json().get("data") or []
        for r in d:
            rows[datetime.fromtimestamp(int(r[0]) / 1000, timezone.utc).date().isoformat()] = [float(r[4]), round(float(r[7]))]
        if len(d) < 300:
            break
        after = f"&after={d[-1][0]}"
        time.sleep(0.2)
    return [[k, *rows[k]] for k in sorted(rows)][-C.KEEP_DAYS:]


def cg_px(i):
    j = C.get(f"{C.CG}/coins/{i}/market_chart?vs_currency=usd&days=365&interval=daily").json()
    vol = {t: v for t, v in j.get("total_volumes") or []}
    rows = {}
    for t, p in j.get("prices") or []:
        rows[datetime.fromtimestamp(t / 1000, timezone.utc).date().isoformat()] = [float(f"{p:.6g}"), round(vol.get(t) or 0)]
    return [[k, *rows[k]] for k in sorted(rows)]


def daily(x, spot, old):
    """일봉. OKX 에 같은 코인이 있으면 OKX, 없으면 CoinGecko. 6시간마다 새로, 못 받으면 지난 것을 그대로"""
    if old and old_h(old.get("as_of_timestamp")) < PX_AGE:
        return old
    try:
        s = x["s"]
        if same(spot.get(s), x["p"]):
            src, url, rows = "OKX", f"{C.PX_URL}?instId={s}-USDT&bar=1Dutc", okx_px(s)
        else:
            time.sleep(3)
            src, url, rows = "CoinGecko", f"{C.CG}/coins/{x['id']}/market_chart", cg_px(x["id"])
        if not rows:
            raise RuntimeError("일봉이 비었어요")
        return {"src": src, "as_of_timestamp": iso(), "max_age_hours": PX_AGE * 2, "source_tier": "aggregator_api", "source_url": url, "rows": rows}
    except Exception as e:  # noqa: BLE001
        C.ERR["px_" + x["id"]] = str(e)[:160]
        return old


def item(c, row, cr, deriv, px):
    """코인 하나의 카드. row 는 CoinGecko 값, cr 는 crypto.json"""
    s, n = c["s"], c["n"]
    fx = (cr.get("kimchi") or {}).get("usdt_krw")
    kr = cr.get("kr") or {}
    u = (kr.get("px") or {}).get(s)
    up = bool(u and fx and same(u[0] / fx, row["p"]))
    base = {i: k for i, k, _ in BASE}.get(c["id"])
    tagged = up or not u  # 업비트의 같은 기호가 다른 코인이면 그 코인의 기사 꼬리표를 빌려 쓰지 않아요
    rx = next((r for k, r in C.CORE_RX if k == base), None) or C.coin_rx(s if tagged else "", n if re.search("[가-힣]", n) else "", row.get("n") or "")
    news = [{**x, "coin": [s]} for x in cr.get("news") or [] if (tagged and s in x.get("coin", [])) or (rx and rx.search(x["title"]))]
    x = C.core({"coins": [{**row, "s": s}], "kr": {"px": {s: u} if up else {}}, "kimchi": cr.get("kimchi"),
                "etf": {s: (cr.get("etf") or {}).get(base)} if base else {}, "deriv": {s: deriv or {}},
                "dvol": {s: (cr.get("dvol") or {}).get(base)} if base else {}, "news": news}, [(s, n)])[0]
    P = [r[:2] for r in (px or {}).get("rows") or []]
    for k, d in (("d90", 90), ("d180", 180), ("d365", 365)):
        x[k] = C.pct(C.since(P, d), P[-1][1]) if P else None
    x.update(id=c["id"], en=row.get("n"), up=up, warn=up and s in (kr.get("warn") or []))
    return x


def build(L, cr, old, oldpx):
    """관심 코인 카드와 일봉. 시세를 못 받은 코인은 지난 카드와 지난 시각을 그대로 둬요"""
    oi, op = old.get("items") or {}, oldpx.get("items") or {}
    rows = C.run("markets", lambda: markets([c["id"] for c in L]), {})
    spot = C.run("okx_spot", lambda: okx_last("SPOT"), {})
    swap = C.run("okx_swap", lambda: okx_last("SWAP"), {})
    cr = C.run("upbit_now", lambda: upbit_now(L, cr), cr)
    I, PX = {}, {}
    for c in L:
        i, row = c["id"], rows.get(c["id"])
        if not row or row["p"] is None:
            if rows:
                C.ERR["none_" + i] = "CoinGecko 에 지금 값이 없어요"
            if i in oi:
                I[i] = oi[i]
            if i in op:
                PX[i] = op[i]
            continue
        c = {**c, "s": row["s"]}
        px = daily({**c, "p": row["p"]}, spot, op.get(i))
        if px:
            PX[i] = px
        d = None
        if same(swap.get(c["s"]), row["p"]):
            d = ((cr.get("deriv") or {}).get(c["s"]) or None) if i in {b[0] for b in BASE} else None
            if not d:
                d = C.okx_one(c["s"])
                time.sleep(0.4)
        I[i] = {**item(c, row, cr, d, px), "as_of_timestamp": iso(), "max_age_hours": 2, "source_tier": "aggregator_api",
                "source_url": f"https://www.coingecko.com/ko/coins/{i}"}
    return I, PX


def index(cr, old):
    """검색 목록: 시가총액 순 약 1000개 [CoinGecko id, 기호, 영문 이름, 한글 이름, 순위]. 하루 한 번.
    한글 이름은 업비트 것. 기호가 같으면 값이 맞는 코인에만 붙인다"""
    if old.get("rows") and old_h(old.get("updated")) < IDX_AGE:
        return None
    kr, fx = cr.get("kr") or {}, (cr.get("kimchi") or {}).get("usdt_krw")
    names, kpx, R = kr.get("names") or {}, kr.get("px") or {}, []
    for p in range(1, IDX_PAGES + 1):
        for c in C.get(f"{C.CG}/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=250&page={p}").json():
            s = c["symbol"].upper()
            ko = names.get(s, "") if s in kpx and fx and same(kpx[s][0] / fx, c["current_price"]) else ""
            R.append([c["id"], s, c["name"], ko, c.get("market_cap_rank")])
        time.sleep(8)
    # 순위 밖의 업비트 원화 코인도 찾을 수 있게: 기호로 물어보고 값이 맞는 것만 더해요
    miss = sorted(set(names) - {r[1] for r in R if r[3]})
    if miss and fx:
        try:
            have = {r[0] for r in R}
            for c in C.get(f"{C.CG}/coins/markets?vs_currency=usd&per_page=250&include_tokens=all&symbols={','.join(miss[:50]).lower()}").json():
                s = c["symbol"].upper()
                if s in miss and c["id"] not in have and s in kpx and same(kpx[s][0] / fx, c["current_price"]):
                    R.append([c["id"], s, c["name"], names[s], c.get("market_cap_rank")])
                    miss.remove(s)
        except Exception as e:  # noqa: BLE001
            C.ERR["index_upbit"] = str(e)[:160]
    if len(R) < 200:
        raise RuntimeError(f"검색 목록이 너무 짧아요({len(R)}개)")
    return {"updated": iso(), "max_age_hours": IDX_AGE * 2, "source_tier": "aggregator_api", "source_url": "https://www.coingecko.com/ko", "rows": R}


def main():
    cr = load("crypto.json", {})
    req = (os.environ.get("COIN_LIST") or "").strip()
    if req:
        L = clean(json.loads(req))
        save("coin_list.json", {"updated": iso(), "items": L})
    else:
        L = clean(load("coin_list.json", {}).get("items"))
        if not (D / "coin_list.json").exists():
            save("coin_list.json", {"updated": iso(), "items": L})
        idx = C.run("index", lambda: index(cr, load("coin_index.json", {})), None)
        if idx:
            save("coin_index.json", idx)
    I, PX = build(L, cr, load("coin_pool.json", {}), load("coin_px.json", {}))
    if not I:
        raise SystemExit("관심 코인 자료를 하나도 못 받았어요")
    now = iso()
    save("coin_pool.json", {"updated": now, "news_as_of": cr.get("updated"), "items": I, "errors": C.ERR})
    save("coin_px.json", {"updated": now, "items": PX})
    print("관심 코인", len(I), "/", len(L), "일봉", len(PX), "오류", C.ERR or "없음")


if __name__ == "__main__":
    main()
