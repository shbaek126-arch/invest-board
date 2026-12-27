"""🧿 코인 추적_1종: 코인 하나를 오래 지켜볼 때 필요한 시장온도·걸림돌·계속/중단 판정 (2026-12-27 사용자 요청, AI 없음)

읽는 자료: coin_pool.json·coin_px.json(고른 코인), crypto.json(비트코인 등 4코인·업비트 유의 종목·코인 기사), xrp.json(XRP 의 ETF·원장)
쓰는 자료: docs/coin_track.json (data 브랜치). 누가 어떤 코인을 고르는지는 적지 않아요. 코인 정보만 있어요.

  python3 collector/cointrack.py            판정해서 docs/coin_track.json 저장 (crypto.yml·coin_req.yml)
  python3 collector/cointrack.py --check    보이토스 판단(docs/coin_track_ai.json, main 에 직접 커밋) 형식 확인

규칙
- 시장온도(0~100)는 보드가 정한 자예요: 기간 안 가격 자리 / 오르내린 폭 / 비트코인 대비 / 거래대금 변화의 평균. 뜨겁다고 좋다는 뜻이 아니에요.
- 못 받은 값은 추정하지 않고 빼요. 1년 온도는 1년 치 기록이 있어야 나와요. 기사는 '확인할 것'으로만 쓰고 판정에는 넣지 않아요.
- 판정(verdict): keep 추적 계속 / check 계속하되 점검 / stop 중단 검토 / hold 판단 보류. 추적할지의 판단이고 사고팔라는 뜻이 아니에요.
"""
import json
import re
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
D = ROOT / "docs"
OUT, AI = D / "coin_track.json", D / "coin_track_ai.json"
KST = timezone(timedelta(hours=9))
CORE = {"bitcoin": ("BTC", "비트코인"), "ethereum": ("ETH", "이더리움"), "ripple": ("XRP", "XRP"), "solana": ("SOL", "솔라나")}
OKX = "https://www.okx.com/api/v5/market/candles"
# 기간: 이름, 날 수, 등락 자(%), 비트코인 대비 자(%p), 거래대금을 견줄 (최근 날 수, 그 앞 날 수)
SPAN = {"w": ("주간", 7, 15, 10, (7, 28)), "m": ("월간", 30, 40, 25, (30, 90)), "y": ("연간", 365, 100, 60, (90, 270))}
BAND = [(20, "얼어붙음", "🥶"), (40, "차가움", "❄️"), (60, "미지근함", "🌤️"), (80, "따뜻함", "☀️"), (101, "뜨거움", "🔥")]
VERDICT = {"keep": "추적 계속", "check": "계속하되 점검", "stop": "중단 검토", "hold": "판단 보류"}
N_CHECK = 3            # 주의가 이만큼 모이면 '계속하되 점검'
MC_MIN = 5e7           # 시가총액 5천만 달러 아래면 심각
VOL_DRY, VOL_LOW = -70, -50   # 한 달 평균 거래대금이 그 앞 석 달보다 이만큼 줄면 심각·주의
HIGH_DROP, REL_BAD = -90, -50  # 기록 안 최고가보다 90% 넘게 낮고, 1년 동안 비트코인보다 50%p 넘게 뒤지면 심각
LOG_MAX = 800


def load(name, default=None):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def ts(v):
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def before(rows, days, slack=3):
    """마지막 날에서 days 일 앞의 값. 그날이 비면 사흘 앞까지만 봐요"""
    if not rows:
        return None
    want = date.fromisoformat(rows[-1][0]) - timedelta(days=days)
    for r in reversed(rows):
        d = date.fromisoformat(r[0])
        if d <= want:
            return r if (want - d).days <= slack else None
    return None


def ret(rows, days):
    b = before(rows, days)
    return round((rows[-1][1] / b[1] - 1) * 100, 1) if b and b[1] else None


def vol_change(rows, a, b):
    """최근 a일 하루 평균 거래대금이 그 앞 b일보다 몇 % 달라졌는지. 오늘 줄은 아직 덜 찬 값이라 빼요"""
    v = [r[2] for r in rows[:-1] if len(r) > 2]
    if len(v) < a + b * .6 or any(x is None for x in v[-a:]):
        return None
    prev = [x for x in v[-a - b:-a] if x is not None]
    m = sum(prev) / len(prev) if prev else 0
    return round((sum(v[-a:]) / a / m - 1) * 100, 1) if m else None


def clip(x):
    return max(-1.0, min(1.0, x))


def band(v):
    return next((n, i) for hi, n, i in BAND if v < hi)


def temp(rows, btc, key, is_btc=False):
    """기간 하나의 시장온도. 필요한 기록이 없으면 까닭을 적고 비워 둬요"""
    name, days, s_ret, s_rel, (va, vb) = SPAN[key]
    r = ret(rows, days)
    if r is None:
        return {"name": name, "v": None, "why": f"{days}일 앞의 가격 기록이 아직 없어요"}
    lo_day = (date.fromisoformat(rows[-1][0]) - timedelta(days=days)).isoformat()
    w = [x[1] for x in rows if x[0] >= lo_day]
    lo, hi = min(w), max(w)
    parts = [["가격 자리", round((rows[-1][1] - lo) / (hi - lo) * 100) if hi > lo else 50, "최저 0·최고 100"],
             ["오르내린 폭", round(50 + 50 * clip(r / s_ret)), f"{r:+.1f}%"]]
    b = None if is_btc else ret(btc, days)
    rel = None if b is None else round(r - b, 1)
    if rel is not None:
        parts.append(["비트코인 대비", round(50 + 50 * clip(rel / s_rel)), f"{rel:+.1f}%p"])
    vc = vol_change(rows, va, vb)
    if vc is not None:  # 내리면서 늘어난 거래는 온기로 세지 않아요
        parts.append(["거래대금", 50 if vc > 0 and r < 0 else round(50 + 50 * clip(vc / 100)), f"앞 기간보다 {vc:+.0f}%"])
    v = round(sum(p[1] for p in parts) / len(parts))
    n, i = band(v)
    return {"name": name, "v": v, "band": n, "icon": i, "ret": r, "rel": rel, "vol": vc, "parts": parts}


def flow_line(T):
    """세 기간의 온도를 엮은 한 문장"""
    w, m, y = (T[k].get("v") for k in "wmy")
    if w is None or m is None:
        return "가격 기록이 모자라 흐름을 아직 말하기 어려워요."
    if y is None:
        return f"주간은 {T['w']['band']}, 월간은 {T['m']['band']}이에요. 1년 기록이 없어 긴 흐름은 비워 뒀어요."
    if w >= y + 15 and y < 40:
        return "긴 흐름은 아직 차가운데 최근 들어 온기가 돌아오는 모습이에요. 되돌림에 그칠지 더 지켜봐야 해요."
    if w <= y - 15 and y >= 60:
        return "긴 흐름은 따뜻한데 최근에 식는 모습이에요."
    if max(w, m, y) < 40:
        return "주간·월간·연간이 모두 차가워요. 아직 돌아선 신호가 없어요."
    if min(w, m, y) >= 60:
        return "주간·월간·연간이 모두 따뜻해요. 과열로 바뀌는지도 함께 봐야 해요."
    return "기간마다 온도가 달라요. 방향이 아직 정해지지 않은 모습이에요."


def sources(now, pool, px, cry, xrp):
    """코인 id → 판정에 쓸 자료. 공통 수집(coin_pool)이 먼저이고, 4코인은 crypto.json·xrp.json 으로도 채워요"""
    P, X = (pool or {}).get("items") or {}, (px or {}).get("items") or {}
    kr = (cry or {}).get("kr") or {}
    C = {c["id"]: c for c in (cry or {}).get("coins") or []}
    out = {}
    for cid in [*CORE, *(k for k in P if k not in CORE)]:
        p, c = P.get(cid) or {}, C.get(cid) or {}
        s = p.get("s") or c.get("s") or CORE.get(cid, ("",))[0]
        it = {"id": cid, "s": s, "n": p.get("n") or (CORE[cid][1] if cid in CORE else c.get("n")) or s}
        q = X.get(cid) or {}
        if q.get("rows"):
            it.update(rows=q["rows"], src=q.get("src"), px_url=q.get("source_url") or (OKX if q.get("src") == "OKX" else "https://www.coingecko.com/"), px_at=q.get("as_of_timestamp"))
        elif cid == "ripple" and (xrp or {}).get("market"):   # 코인베이스 일봉. 거래량은 XRP 개수라 종가를 곱해요
            it.update(rows=[[r[0], r[1], round(r[2] * r[1]) if r[2] is not None else None] for r in xrp["market"]], src="코인베이스",
                      px_url="https://api.exchange.coinbase.com/products/XRP-USD/candles", px_at=(xrp.get("at") or {}).get("market") or xrp.get("updated"))
        elif s in (((cry or {}).get("px") or {}).get("rows") or {}):
            y = cry["px"]
            it.update(rows=[[*r[:2], None] for r in y["rows"][s]], src="OKX", px_url=y.get("source_url") or OKX, px_at=y.get("as_of_timestamp"))
        else:
            it.update(rows=[], src=None, px_url=None, px_at=None)
        # 오늘 값이 비거나 0인 줄은 계산에서 빼요
        it["rows"] = [r for r in it["rows"] if r[1]]
        for k in ("mc", "r", "ath"):
            it[k] = p[k] if p.get(k) is not None else c.get(k)
        listed = kr.get("all") or []
        it["up"] = p["up"] if p.get("up") is not None else (s in listed if listed else None)
        it["warn"] = p["warn"] if p.get("warn") is not None else (s in (kr.get("warn") or []) if listed else None)
        it["closed"] = next((e[0][:10] for e in kr.get("events") or [] if e[1] == "원화 마켓 종료" and e[2] == s and s not in listed), None)
        it["at"] = p.get("as_of_timestamp") or (cry or {}).get("updated")
        out[cid] = it
    return out


def health(it, now, xrp=None):
    """추적이 잘 되고 있는지: 자료마다 언제 것인지, 빠진 날이 있는지"""
    H = []

    def add(name, at, hours, note=""):
        t = ts(at)
        ok = bool(t) and now - t <= timedelta(hours=hours)
        H.append({"name": name, "ok": ok, "at": at, "note": note or ("" if ok else "아직 못 받았어요" if not t else "새 값이 늦어지고 있어요")})
    add("시세·시가총액", it["at"], 3)
    add("하루 가격 기록", it["px_at"], 30)
    R = it["rows"]
    if R:
        end = date.fromisoformat(R[-1][0])
        have = {r[0] for r in R}
        n = min(90, (end - date.fromisoformat(R[0][0])).days + 1)
        gap = sum((end - timedelta(days=i)).isoformat() not in have for i in range(n))
        H[-1]["note"] = f"{len(R)}일 치" + (f", 최근 석 달에 빠진 날 {gap}일" if gap else ", 빠진 날 없음")
        H[-1]["ok"] = H[-1]["ok"] and gap <= 3
    if it["id"] == "ripple" and xrp:
        days = sorted(((xrp.get("chain") or {}).get("days")) or {})
        et = ((xrp.get("etf") or {}).get("totals")) or []
        add("거래소 지갑·원장", days and days[-1] + "T00:00:00+09:00", 60, days and f"{len(days)}번 기록")
        add("현물 ETF", et and et[-1][0] + "T00:00:00+00:00", 24 * 6, et and f"마지막 {et[-1][0]}")
        for m in xrp.get("missing") or []:
            H.append({"name": m, "ok": False, "at": None, "note": "이번에 못 받았어요"})
    bad = sum(not h["ok"] for h in H)
    return {"st": "wait" if not R else "late" if bad else "ok", "bad": bad, "rows": H}


def obstacles(it, T, btc, now, cry=None, xrp=None):
    """추적의 걸림돌. lv: stop 심각(하나만 있어도 중단 검토) / warn 주의 / watch 확인할 것(세지 않음)"""
    O, R = [], it["rows"]
    pxs = dict(as_of_timestamp=it["px_at"], max_age_hours=30, source_tier="aggregator_api", source_url=it["px_url"])
    now_src = dict(as_of_timestamp=it["at"], max_age_hours=3, source_tier="aggregator_api", source_url=f"https://www.coingecko.com/en/coins/{it['id']}")
    upb = dict(as_of_timestamp=(cry or {}).get("updated") or it["at"], max_age_hours=3, source_tier="primary_filing_onchain", source_url="https://api.upbit.com/v1/market/all?isDetails=true")

    def add(lv, k, t, why, src):
        O.append({"lv": lv, "k": k, "t": t, "why": why, "resolved": lv != "watch", **src})
    if it["warn"]:
        add("stop", "warn", "업비트가 유의 종목으로 지정했어요", "거래소가 문제를 확인하는 중이라는 뜻이에요. 풀리지 않으면 거래 지원이 끝날 수 있어요.", upb)
    if it["closed"]:
        add("stop", "closed", f"업비트 원화 거래 지원이 끝났어요({it['closed']})", "국내에서 값을 확인하고 거래할 곳이 줄어요.", upb)
    if it["mc"] is not None and it["mc"] < MC_MIN:
        add("stop", "small", "시가총액이 5천만 달러 아래예요", "적은 돈에도 값이 크게 흔들려 흐름을 읽기 어려워요.", now_src)
    if len(R) > 30:
        vc = vol_change(R, 30, 90)
        if vc is not None and vc <= VOL_LOW:
            dry = vc <= VOL_DRY
            add("stop" if dry else "warn", "vol", f"거래가 {'말라가고' if dry else '줄고'} 있어요", f"최근 한 달 하루 평균 거래대금이 그 앞 석 달보다 {abs(vc):.0f}% 적어요({it['src']} 기준).", pxs)
        hi = max(r[1] for r in R)
        off = round((R[-1][1] / hi - 1) * 100, 1)
        rel = T["y"].get("rel")
        if off <= HIGH_DROP and rel is not None and rel <= REL_BAD:
            add("stop", "broken", "큰 흐름이 무너진 상태예요", f"기록 안 최고가보다 {abs(off):.0f}% 낮고, 1년 동안 비트코인보다 {abs(rel):.0f}%포인트 뒤졌어요.", pxs)
        y = T["y"].get("ret")
        if y is not None and y <= -50:
            add("warn", "year", f"1년 동안 {abs(y):.0f}% 내렸어요", "긴 흐름이 아직 내림세예요. 짧은 반등만 보고 돌아섰다고 말하기 어려워요.", pxs)
        rels = [T["w"].get("rel"), T["m"].get("rel"), T["y"].get("rel")]
        if None not in rels and rels[0] < -2 and rels[1] < -5 and rels[2] < -10:
            add("warn", "lag", "주간·월간·연간 모두 비트코인보다 약해요", "시장 탓만은 아니고 이 코인에서 관심이 빠지고 있을 수 있어요.", pxs)
        lo = min(r[1] for r in R)
        if len(R) > 180 and R[-1][1] <= lo * 1.05:
            add("warn", "low", "기록 안 최저가 바로 위예요", f"최저가와 {(R[-1][1] / lo - 1) * 100:.1f}% 차이예요. 이 자리를 내주면 새 최저가예요.", pxs)
        d = [R[i][1] / R[i - 1][1] - 1 for i in range(len(R) - 29, len(R))]
        sd = statistics.pstdev(d) * 365 ** .5 * 100
        if sd >= 120:
            add("warn", "vola", "하루 흔들림이 아주 커요", f"최근 한 달의 흔들림을 1년으로 바꾸면 {sd:.0f}%예요. 120%를 넘으면 크다고 봐요.", pxs)
    if it["id"] == "ripple" and xrp:
        E = ((xrp.get("etf") or {}).get("totals")) or []
        if len(E) >= 20 and ts(E[-1][0]) and now - ts(E[-1][0]) <= timedelta(days=8):
            s = sum(r[4] or 0 for r in E[-20:])
            if s < -abs(E[-1][2] or 0) * .01:
                add("warn", "etf", "현물 ETF 에서 돈이 빠지고 있어요", f"최근 20거래일 동안 {abs(s) / 1e4:,.0f}만 달러가 순유출됐어요.",
                    dict(as_of_timestamp=E[-1][0] + "T00:00:00+00:00", max_age_hours=192, source_tier="aggregator_api", source_url="https://xrp-insights.com/"))
        U = ((xrp.get("more") or {}).get("unlock")) or {}
        t = now.astimezone(KST).date()
        for r in U.get("rows") or []:
            left = (date.fromisoformat(r[0]) - t).days if r[0] else -1
            if 0 <= left <= 14:
                add("watch", "unlock", f"{left}일 뒤 에스크로 {r[1] / 1e8:,.0f}억 XRP 가 풀려요" if left else f"오늘 에스크로 {r[1] / 1e8:,.0f}억 XRP 가 풀려요", "지금까지는 상당 부분을 다시 묶어 왔어요. 다시 묶는 양이 줄어드는지 봐요.",
                    {k: U.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")})
                break
    cut = (now - timedelta(days=7)).isoformat()
    N = [n for n in (cry or {}).get("news") or [] if it["s"] in (n.get("coin") or []) and "해킹·사고" in (n.get("k") or []) and n.get("time", "") >= cut]
    if N:
        add("watch", "news", f"7일 동안 해킹·사고 갈래로 나뉜 기사가 {len(N)}건 있어요", "제목 낱말로 나눈 것이라 이 코인의 사고가 아닐 수 있어요. 원문을 확인해야 해요.",
            dict(as_of_timestamp=N[0]["time"], max_age_hours=168, source_tier="media_summary", source_url=N[0].get("url")))
        O[-1]["heads"] = [{"t": n["title"], "u": n.get("url"), "s": n.get("source")} for n in N[:3]]
    return sorted(O, key=lambda o: ["stop", "warn", "watch"].index(o["lv"]))


def judge(it, T, O, H):
    """판정과 까닭. 사고팔라는 뜻이 아니라 이 코인을 계속 지켜볼지의 판단이에요"""
    n = it["n"]
    S, W = [o for o in O if o["lv"] == "stop"], [o for o in O if o["lv"] == "warn"]
    age = (datetime.now(timezone.utc) if it.get("now") is None else it["now"]) - (ts(it["px_at"]) or datetime(2000, 1, 1, tzinfo=timezone.utc))
    good = []
    for k, lb in (("w", "일주일"), ("m", "한 달"), ("y", "1년")):
        x = T[k].get("rel")
        if x is not None and x >= 2:
            good.append(f"{lb} 동안 비트코인보다 {x:.1f}%포인트 나았어요.")
    if it["up"] and not it["warn"]:
        good.append("업비트 원화 시장에서 유의 지정 없이 거래되고 있어요.")
    if it["r"] and it["r"] <= 100:
        good.append(f"시가총액 순위가 {it['r']}위라 시장의 관심과 자료가 충분해요.")
    vc = vol_change(it["rows"], 30, 90) if it["rows"] else None
    if vc is not None and vc > VOL_LOW:
        good.append("거래대금이 크게 마르지 않아 흐름을 읽을 수 있어요.")
    if S:   # 거래소 공지 같은 심각한 문제는 가격 기록이 모자라도 알려요
        v, line = "stop", f"{n} 추적을 중단하고 다른 코인으로 바꾸는 것을 검토할 때예요. {S[0]['t'].rstrip('.')}."
    elif T["m"].get("v") is None or age > timedelta(days=3):
        v, line = "hold", "가격 기록이 모자라거나 오래돼서 판단을 미뤘어요. 자료가 채워지면 다시 판단해요."
    elif len(W) >= N_CHECK:
        v, line = "check", f"{n} 추적은 이어 가되, 주의할 점이 {len(W)}가지라 걸림돌이 풀리는지 점검이 필요해요."
    else:
        v, line = "keep", f"{n} 추적을 이어 가도 되는 상태예요. 추적을 멈출 만한 심각한 문제는 없어요."
    flip = ["업비트가 유의 종목으로 지정하거나 거래 지원을 끝낼 때", "한 달 평균 거래대금이 그 앞 석 달보다 70% 넘게 줄 때", "기록 안 최고가보다 90% 넘게 낮아지고 1년 동안 비트코인보다 50%포인트 넘게 뒤질 때", "시가총액이 5천만 달러 아래로 내려갈 때"]
    return {"v": v, "label": VERDICT[v], "line": line, "good": good, "bad": [f"{o['t']}. {o['why']}" for o in S + W], "flip": [f"중단 검토로 바뀌는 때: {x}" for x in flip] if v != "stop" else ["걸림돌이 풀리면 자동으로 판정이 바뀌어요."]}


def build(now, pool, px, cry, xrp, old=None):
    S = sources(now, pool, px, cry, xrp)
    btc = S["bitcoin"]["rows"]
    log = {k: list(v) for k, v in ((old or {}).get("log") or {}).items()}
    items, day = {}, now.astimezone(KST).date().isoformat()
    for cid, it in S.items():
        it["now"] = now
        T = {k: temp(it["rows"], btc, k, cid == "bitcoin") for k in SPAN}
        H = health(it, now, xrp)
        O = obstacles(it, T, btc, now, cry, xrp)
        J = judge(it, T, O, H)
        R = it["rows"]
        items[cid] = {**{k: it[k] for k in ("id", "s", "n", "mc", "r", "ath", "up", "warn")}, "p": R[-1][1] if R else None, "temp": T, "flow": flow_line(T), "health": H, "obs": O, "judge": J, "src": it["src"],
                      "as_of_timestamp": it["px_at"], "max_age_hours": 30, "source_tier": "aggregator_api" if R else "PENDING_SOURCE", "source_url": it["px_url"], "resolved": bool(R)}
        # 날마다 한 줄. 지난 날의 줄은 고치지 않아요
        L = log.setdefault(cid, [])
        row = [day, J["v"], *(T[k].get("v") for k in "wmy"), R[-1][1] if R else None]
        if L and L[-1][0] == day:
            L[-1] = row
        elif not L or L[-1][0] < day:
            L.append(row)
        log[cid] = L[-LOG_MAX:]
    return {"updated": now.isoformat(timespec="seconds"), "about": "코인 추적_1종 판정. 온도와 판정 기준은 보드가 정한 자예요. log = [날짜, 판정, 주간, 월간, 연간 온도, 종가(달러)]", "items": items, "log": log}


# ---------------------------------------------------------------- 보이토스 판단(사람 말로 쓴 까닭)
SCHEMA = {"id": "코인 id 그대로", "s": "기호", "n": "이름", "t": "쓴 시각 ISO(+09:00)", "by": "scheduled 또는 manual", "auto": "자료 judge.v 그대로(쓸 때의 자동 판정)",
          "v": "keep | check | stop (자동 판정과 달라도 되지만 why 에 까닭)", "headline": "추적을 계속할지 멈출지와 가장 큰 까닭. 한두 문장",
          "why": [{"t": "까닭 한 가지, 1~3문장", "src": ["s1"]}], "obstacles": [{"t": "추적의 걸림돌", "why": "왜 걸림돌인지", "src": ["s2"]}],
          "stop_if": ["이렇게 되면 추적을 멈추고 다른 코인을 살펴본다는 조건(숫자나 날짜로)"], "next": ["다음에 확인할 것"],
          "sources": [{"id": "s1", "title": "제목", "url": "https://…", "opened": "본문을 열었으면 true", "as_of_timestamp": "ISO", "max_age_hours": 168, "source_tier": "primary_filing | aggregator_api | media_summary"}], "gaps": ["확인하지 못한 것"]}
HOW = ("코인 추적_1종 화면의 '보이토스 판단'이에요. due 의 코인마다 data 와 웹 원문을 확인해 schema 모양으로 docs/coin_track_ai.json 의 items[id] 에 넣고, 바꾸기 전 글은 history 맨 뒤에 그대로 더해요(지난 줄은 고치지 않아요). "
       "'계속 추적할 가치가 있는지'를 말하고 사고팔라는 말·목표가는 쓰지 않아요. 까닭은 둘 이상, 출처를 붙여요. 기사 한 곳만 본 것은 '한 곳 보도'라고 밝혀요. 숫자는 data 나 연 원문에 있는 것만 써요. "
       "stop 으로 쓰려면 거래소 유의 지정·공식 공지·원장 자료 같은 1차 자료가 있어야 해요. 다 쓰면 python3 collector/cointrack.py --check 를 통과시키고, updated 를 고친 뒤 이 파일도 함께 main 에 커밋해요.")


def due(track, ai, now, n=1):
    """다시 쓸 코인: 아직 없거나, 자동 판정이 바뀌었거나, 이레가 지난 것. 4코인 가운데 아무도 안 고른 것은 쓰지 않아요"""
    pool = (load("coin_pool.json", {}) or {}).get("items") or {}
    out = []
    for cid, it in (track.get("items") or {}).items():
        if cid != "ripple" and cid not in pool:
            continue
        a = (ai.get("items") or {}).get(cid)
        t = ts(a["t"]) if a else None
        if a and a.get("auto") == it["judge"]["v"] and t and now - t < timedelta(days=7):
            continue
        out.append((0 if a and a.get("auto") != it["judge"]["v"] else 1 if not a else 2, t.isoformat() if t else "", cid))
    return [c for *_, c in sorted(out)[:n]]


def pack(n=1, now=None):
    """종합 점검 예약 작업(watchai.py --dump)이 함께 내보내는 묶음"""
    now = now or datetime.now(timezone.utc)
    tr, ai = load("coin_track.json", {}) or {}, load("coin_track_ai.json", {}) or {}
    ids = due(tr, ai, now, n)
    return {"how": HOW, "schema": SCHEMA, "due": [{"id": i, "data": tr["items"][i], "기록": (tr.get("log") or {}).get(i, [])[-60:], "지난 판단": (ai.get("items") or {}).get(i)} for i in ids]}


BAN = re.compile(r"매수하|매도하|사세요|파세요|팔아야|사야\s*(?:해|할)|목표가|비중을\s*(?:줄|늘)|손절|물타기|보유 (?:종목|수량)")


def check(j):
    E = []
    for cid, x in (j.get("items") or {}).items():
        def bad(m, cid=cid):
            E.append(f"{cid}: {m}")
        if x.get("id") != cid or x.get("v") not in ("keep", "check", "stop") or x.get("auto") not in VERDICT:
            bad("id·v·auto 를 확인해 주세요")
        if not ts(x.get("t")):
            bad("쓴 시각이 없어요")
        if len(x.get("why") or []) < 2 or not x.get("stop_if") or not x.get("headline"):
            bad("까닭 둘 이상, 멈출 조건, 한 줄 결론이 있어야 해요")
        S = {s.get("id"): s for s in x.get("sources") or []}
        for s in S.values():
            if not all(s.get(k) for k in ("url", "as_of_timestamp", "max_age_hours", "source_tier")) or not isinstance(s.get("opened"), bool):
                bad(f"출처 {s.get('id')} 의 네 칸이나 opened 가 비었어요")
        for w in (x.get("why") or []) + (x.get("obstacles") or []):
            if not w.get("src") or any(i not in S for i in w["src"]):
                bad(f"출처가 없는 글: {str(w.get('t'))[:30]}")
        if x.get("v") == "stop" and not any(s["source_tier"].startswith("primary") and s["opened"] for s in S.values()):
            bad("중단 판단은 직접 연 1차 자료가 있어야 해요")
        m = BAN.search(json.dumps({k: v for k, v in x.items() if k != "sources"}, ensure_ascii=False))
        if m:
            bad(f"권유로 읽힐 수 있는 말: {m[0]}")
    return E


def main():
    if "--check" in sys.argv:
        E = check(load("coin_track_ai.json", {}) or {})
        print("\n".join("✗ " + e for e in E) or "✓ 코인 추적 보이토스 판단 형식")
        raise SystemExit(bool(E))
    now = datetime.now(timezone.utc)
    o = build(now, load("coin_pool.json"), load("coin_px.json"), load("crypto.json"), load("xrp.json"), load("coin_track.json"))
    OUT.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for x in o["items"].values():
        print(x["n"], x["judge"]["label"], *(f"{t['name']} {t['v']}" for t in x["temp"].values()), "걸림돌", len(x["obs"]), "자료", x["health"]["st"])


if __name__ == "__main__":
    main()
