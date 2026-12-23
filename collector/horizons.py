"""📈 지표로 보는 인사이트: 발표 하나가 아니라 주간·월간·분기·6개월·1년 동안 쌓인 방향을 한 번에 보기 (2026-12-23 사용자 요청, AI 없음)

indicators.json·indicators_hist.json(날마다 쌓은 값), events.json(FRED 월간 값), trade.json(수출 금액)을 기간의 처음과 지금으로 견줘
docs/horizons.json(data 브랜치)에 적어요. 표본이 모자라거나 아직 잇지 못한 값(국내 신용·고용)은 채우지 않고 보류로 세요.

  python3 collector/horizons.py           계산해서 docs/horizons.json 저장
  python3 collector/horizons.py --check   저장된 파일의 형식 확인
"""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import events as E  # noqa: E402

D, KST, load = E.D, E.KST, E.load
OUT = D / "horizons.json"
# 기간: (이름, 날 수, 달 수, 주 수, 변화 폭 기준 배수). 달마다 나오는 지표는 한 주 안에 새 값이 없어 주간에서 빼요
HZ = {"1W": ("주간", 7, 0, 1, 0.5), "1M": ("월간", 30, 1, 4, 1), "3M": ("분기", 91, 3, 13, 1.7), "6M": ("6개월", 182, 6, 26, 2.4), "1Y": ("1년", 365, 12, 52, 3.5)}
LAYER = {"price": ("주가·변동성", "주가, 환율이 얼마나 흔들렸는지", 3), "real": ("실물·수출", "일자리와 수출이 버티는지", 2), "credit": ("신용", "돈 빌리기가 어려워지는지", 1)}   # 이름, 무엇, 판독에 필요한 최소 지표 수
# (id, 층, 이름, 셈법, 한 달에 이만큼 움직이면 '변화', 단위, 나쁜 방향, 읽는 법 id)
ITEMS = [
    ("sp500", "price", "S&P 500", "pct", 4, "%", -1, None), ("kospi", "price", "코스피", "pct", 5, "%", -1, None),
    ("vix", "price", "공포지수(VIX)", "diff", 5, "", 1, None), ("usdkrw", "price", "원/달러 환율", "pct", 2, "%", 1, "bok"), ("usdjpy", "price", "달러/엔 환율", "pct", 3, "%", -1, "boj"),
    ("unrate", "real", "미국 실업률", "diff", 0.2, "%p", 1, "us_jobs"), ("claims", "real", "미국 새 실업수당 신청", "pct", 8, "%", 1, "us_claims"),
    ("jobs", "real", "미국 일자리 (달마다 평균)", "mean", 50, "천 명", -1, "us_jobs"), ("export", "real", "한국 수출 합계 (1년 전 대비)", "sum", 5, "%", -1, "kr_export"),
    ("hy", "credit", "하이일드 스프레드", "diff", 0.4, "%p", 1, None),
]
BACK = [("us10y", "미국 10년 금리"), ("kr3y", "한국 3년 금리"), ("cpi", "미국 소비자물가 상승률")]   # 배경. 판정에 넣지 않아요
PLAN = {"kr_credit": "credit", "kr_jobs": "real"}   # 자료를 이으면 이 층에 들어올 '준비 중' 지표
STATE = {"worse": "나빠짐", "better": "나아짐", "flat": "큰 변화 없음", "mixed": "고점에서 크게 밀림", "none": "새 발표 없음", "na": "미확인"}
TAG = {"worse": "나빠지는 쪽", "better": "나아지는 쪽", "mixed": "엇갈림", "flat": "큰 변화 없음", "short": "표본 부족"}
CAP = 1.7        # 실업률·신용·공포지수처럼 천천히 움직이는 값은 기간이 길어도 기준 폭을 이 배수까지만 키워요
ONE = {"usdjpy"}  # 한쪽(엔화 강세)만 위험 신호라 반대로 움직여도 '나아짐'으로 세지 않아요
PEAK = 20        # 처음보다 올랐어도 기간 안 고점에서 20% 넘게 내려와 있으면 따로 알려요(약세장이라고 흔히 부르는 폭)
SLACK = 7        # 풀이 기록이 기간의 시작보다 이만큼 늦게 시작한 것까지는 채운 것으로 봐요
SEEN = ("worse", "better", "flat", "mixed")   # 견줄 수 있었던 지표
SHORT = "누적 표본 부족(보류 {n}건 포함)"
NOTE = "기간의 처음과 지금을 견준 값이에요. 변화로 보는 폭은 보드가 정한 선이고, 기간이 길수록 크게 잡아요. 앞날을 맞히는 숫자가 아니라 지금까지 쌓인 방향이에요. 수출 합계는 금액으로 셈해서 발표된 증가율과 조금 다를 수 있어요."


def back(ym, n):
    y, m = divmod(int(ym[:4]) * 12 + int(ym[5:7]) - 1 - n, 12)
    return f"{y}-{m + 1:02d}"


def rows_of(hist, k):
    v = hist.get(k)
    v = sorted(v.items()) if isinstance(v, dict) else v or []
    return [(r[0], r[1]) for r in v if isinstance(r, (list, tuple)) and len(r) > 1 and isinstance(r[1], (int, float))]


def span(rows, h, cid):
    """기간의 처음 값과 그 뒤의 값들. 처음 값이 없으면 None"""
    _, days, months, weeks, _ = HZ[h]
    last = date.fromisoformat(rows[-1][0])
    if cid in ("unrate", "cpi"):
        m = {d[:7]: (d, x) for d, x in rows}
        s = m.get(back(rows[-1][0][:7], months))
    else:
        t = last - timedelta(days=7 * weeks if cid == "claims" else days)
        c = [r for r in rows if r[0] <= t.isoformat()]
        s = c[-1] if c and (t - date.fromisoformat(c[-1][0])).days <= 10 else None
    return (s, [r for r in rows if r[0] >= s[0]]) if s else None


def exports(trade, n, name=None):
    """최근 n달 수출 합계를 1년 전 같은 달들과 견줌(%). 한 달이라도 비면 None"""
    M = {m["ym"]: m.get("exp") for m in trade.get("months") or []}
    if name:
        S = {r[0]: r[1] for r in next((x["ser"] for x in trade.get("items") or [] if x["name"] == name), [])}
        M = {k: v - S[k] if v and S.get(k) else None for k, v in M.items()}
    have = [k for k, v in M.items() if v]
    if not have:
        return None
    a = max(have)
    A, B = ([M.get(back(a, i + o)) for i in range(n)] for o in (0, 12))
    if not all(A + B):
        return None
    return round((sum(A) / sum(B) - 1) * 100, 1), back(a, n - 1), a


def item(spec, h, C, hist, ev, trade, now):
    cid, layer, name, how, th, unit, bad, guide = spec
    _, _, months, _, k = HZ[h]
    c = C.get(cid) or {}
    r = {"id": cid, "name": name, "unit": unit, "guide": guide, "resolved": True, "source_tier": "aggregator_api", "source_url": c.get("source_url"), "max_age_hours": c.get("max_age_hours") or 120,
         "as_of_timestamp": c.get("as_of_timestamp") or now.isoformat(timespec="seconds")}

    def out(st, why=None):
        if st == "na":
            r.update(resolved=False, source_tier="PENDING_SOURCE")
        return dict(r, state=st, label=STATE[st], **({"why": why} if why else {}))
    if h == "1W" and cid in ("unrate", "jobs", "export"):
        return out("none", "달마다 나오는 숫자라 한 주로는 견주지 않아요")
    if how == "mean":
        s = next((x for x in ev.get("series") or [] if x["id"] == "us_jobs" and x["name"] == "늘어난 일자리"), None)
        if s:
            r.update(source_url=s["source_url"], max_age_hours=s["max_age_hours"], as_of_timestamp=s["as_of_timestamp"])
        if not s or s.get("v") is None or s.get("held") or len(s.get("ser") or []) < months:
            return out("na", "이번에 못 받았거나 기간이 모자라요")
        y = s["ser"][-months:]
        v, frm, to, w = round(sum(x[1] for x in y) / months, 1), y[0][0][:7], y[-1][0][:7], (0, th)
        r.update(change=v, text=f"달마다 평균 {v:+,.0f}천 명", start=None, now=None)
        st = "worse" if v < w[0] else "better" if v >= w[1] else "flat"
    elif how == "sum":
        x = exports(trade, months)
        if not x or not c:
            return out("na", "이번에 못 받았거나 기간이 모자라요")
        v, frm, to = x
        r.update(change=v, text=f"{v:+.1f}%", start=None, now=None)
        st = "worse" if v < 0 else "better" if v >= th else "flat"
        if abs(v) >= E.ODD:
            r["flags"] = [E.ODD_TAG]
    else:
        y = rows_of(hist, cid)
        s = span(y, h, cid) if y and c else None
        if not s:
            return out("na", "이 기간의 처음 값이 아직 없어요" if y else "이번에 못 받았어요")
        a, b = s[0][1], y[-1][1]
        v = round((b / a - 1) * 100 if how == "pct" else b - a, 2)
        frm, to = s[0][0], y[-1][0]
        r.update(change=v, text=f"{v:+,.1f}{unit}" if how == "pct" else f"{v:+,.2f}{unit}", start=a, now=b, high=max(x for _, x in s[1]), low=min(x for _, x in s[1]))
        k = k if cid in ("sp500", "kospi", "usdkrw", "usdjpy") else min(k, CAP)
        st = "flat" if abs(v) < th * k or cid in ONE and v * bad < 0 else "worse" if v * bad > 0 else "better"
        if cid in ("sp500", "kospi"):
            r["from_high"] = round((b / r["high"] - 1) * 100, 1)
            if st != "worse" and r["from_high"] <= -PEAK:
                st = "mixed"
    r.update({"from": frm, "to": to, "n_obs": months if how in ("mean", "sum") else len(s[1])})
    if now - datetime.fromisoformat(r["as_of_timestamp"]) > timedelta(hours=r["max_age_hours"]):
        return out("na", "오래된 값이라 뺐어요")
    return out(st)


def layer_tag(rows, need):
    ok = [r["state"] for r in rows if r["state"] in SEEN]
    if len(ok) < need:
        return "short"
    w, b = ok.count("worse"), ok.count("better")
    if "mixed" in ok and not (w >= 2 * b and w):
        return "mixed"
    return "flat" if not w and not b else "worse" if w >= 2 * b and w else "better" if b >= 2 * w and b else "mixed"


def direction(t):
    """세 층의 방향 -> 종합. 주가나 신용의 표본이 모자라면 판독하지 않아요. 실물만 모자라면 나머지로 말하고 배지를 붙여요"""
    p, r, c = t["price"], t["real"], t["credit"]
    if "short" in (p, c):
        return "판독 보류", "m"
    if r == c == "worse":
        return "실물과 미국 신용이 함께 약해짐", "b"
    if c == "worse":
        return "미국 신용이 약해짐", "b"
    if r == "worse":
        return "실물이 약해짐", "b"
    if p == "worse":
        return "주가·변동성만 약해짐", "m"
    if "mixed" in (p, r, c):
        return "엇갈림", "m"
    return ("나아지는 쪽", "g") if "better" in (p, r, c) else ("큰 변화 없음", "g")


def diverge(I, trade, h):
    """서로 어긋나는 것. 까닭은 짐작하지 않고 어긋난 사실과 확인할 점만 적어요"""
    out = []

    def add(a, b, t):
        out.append({"a": a, "b": b, "text": t})
    st = {k: v["state"] for k, v in I.items()}
    tx = {k: v.get("text") for k, v in I.items()}
    for k in ("sp500", "kospi"):
        if st[k] == "mixed":
            add(k, "high", f"{I[k]['name']}{'은' if k == 'sp500' else '는'} 기간의 처음보다 {tx[k]}지만, 기간 안 고점보다는 {I[k]['from_high']:+.1f}%예요. 처음과 끝만 견주면 중간에 크게 밀린 것이 안 보여요.")
    if {st["sp500"], st["kospi"]} == {"worse", "better"}:
        add("sp500", "kospi", f"S&P 500은 {tx['sp500']}, 코스피는 {tx['kospi']}예요. 한국만의 이유가 있는지 확인할 때예요.")
    if st["export"] == "better" and st["kospi"] == "worse":
        add("export", "kospi", f"수출 합계는 1년 전보다 {tx['export']}인데 코스피는 {tx['kospi']}예요. 기업 이익 전망이 어느 쪽을 따라가는지 확인해요.")
    if st["export"] == "worse" and st["kospi"] == "better":
        add("export", "kospi", f"코스피는 {tx['kospi']} 올랐는데 수출 합계는 {tx['export']}예요. 실적이 따라오는지 확인해요.")
    x = exports(trade, HZ[h][2], "반도체") if st["export"] in ("worse", "better", "flat") else None
    if x and abs(I["export"]["change"] - x[0]) >= 20:
        add("export", "ex_semi", f"수출 합계는 {tx['export']}, 반도체를 빼면 {x[0]:+.1f}%예요(보드가 셈한 값). 반도체 하나에 얼마나 기대는지 함께 봐요.")
    if st["hy"] == "worse" and st["sp500"] in ("better", "flat"):
        add("hy", "sp500", f"미국 주가는 버티는데 하이일드 스프레드는 {tx['hy']} 벌어졌어요. 돈줄이 먼저 조여지는지 확인해요.")
    if st["hy"] in ("better", "flat") and st["kospi"] == "worse":
        add("hy", "kospi", "코스피는 내렸지만 미국 신용은 조용해요. 국내 신용은 아직 자료가 없어 확인하지 못했어요.")
    if st["unrate"] == "better" and st["jobs"] == "worse":
        add("unrate", "jobs", "실업률은 내렸는데 일자리 수는 줄었어요. 일하려는 사람이 줄어 실업률이 낮아 보이는지 확인해요.")
    return out


def checks(h, cal, guide, now):
    """이 기간의 방향을 바꿀 수 있는 다음 발표. 짧은 기간은 가까운 것만, 긴 기간은 지표마다 하나씩"""
    G, seen, out = {g["id"]: g for g in guide.get("items") or []}, set(), []
    end = (now.date() + timedelta(days={"1W": 7, "1M": 31}.get(h, 92))).isoformat()
    for r in cal.get("items") or []:
        g = G.get(r["id"])
        if not g or r["prec"] != "day" or not now.strftime("%Y-%m-%dT%H:%M") < f"{r['d']}T{r['tm'] or '23:59'}" <= end + "T99" or r["id"] in seen or g["imp"] < (2 if h == "1W" else 3):
            continue
        seen.add(r["id"])
        out.append({"d": r["d"], "tm": r["tm"], "id": r["id"], "name": g["name"], "text": g["look"][0], "guess": r["guess"], "source_url": r["source_url"]})
    return out[:4 if h in ("1W", "1M") else 6]


def build(ind, hist, ev, trade, guide, cal, ai, prev, now):
    C = {c["id"]: c for c in ind.get("cards") or [] if not c.get("missing")}
    plan = {g["id"]: g for g in guide.get("planned") or []}
    bad, H = E.badges(ai), {}
    first = min((r["released"] for r in ai.get("readings") or []), default=None)
    for h, (nm, days, *_rest) in HZ.items():
        I = {s[0]: item(s, h, C, hist, ev, trade, now) for s in ITEMS}
        lo = (now.date() - timedelta(days=days)).isoformat()
        L, tags = {}, {}
        for k, (ln, ask, need) in LAYER.items():
            rows = [I[s[0]] for s in ITEMS if s[1] == k]
            wait = [{"id": i, "name": plan[i]["name"], "metrics": [m["name"] for m in plan[i]["metrics"]], "label": SHORT.format(n=len(plan[i]["metrics"]))} for i, x in PLAN.items() if x == k and i in plan]
            tags[k] = layer_tag(rows, need)
            L[k] = {"name": ln, "ask": ask, "tag": TAG[tags[k]], "state": tags[k], "included": sum(r["state"] in SEEN for r in rows), "need": need, "items": rows, "planned": wait}
        reads = [r for r in ai.get("readings") or [] if r["released"] >= lo]
        na = [r["name"] for r in I.values() if r["state"] == "na"]
        wait = [m for x in L.values() for p in x["planned"] for m in p["metrics"]]
        weak = [f"{r['event']} {r['period']}" for r in reads if bad[E.rkey(r)] != E.BADGE[0]]
        n = len(na) + len(wait) + len(weak)
        why = [f"{x['name']} 층에 견줄 수 있는 지표가 {x['included']}개뿐이에요" for x in L.values() if x["state"] == "short"]
        if not first or (date.fromisoformat(first) - date.fromisoformat(lo)).days > SLACK:
            why.append(f"발표 결과 풀이가 {first or '아직 없음'}부터 쌓여서 이 기간을 다 덮지 못해요")
        tag, tone = direction(tags)
        say = ", ".join(f"{x['name']}은 {x['tag']}" for x in L.values())
        H[h] = {"horizon": h, "name": nm, "from": lo, "as_of": now.isoformat(timespec="seconds"), "included_count": sum(x["included"] for x in L.values()), "missing_or_pending_count": n,
                "pending": {"values": na, "planned": wait, "readings": weak}, "readings_count": len(reads), "direction_tag": tag, "tone": tone, "summary": f"지난 {'한 주' if h == '1W' else '한 달' if h == '1M' else '석 달' if h == '3M' else '여섯 달' if h == '6M' else '한 해'} 동안 {say}이에요.",
                "sample": {"ok": not why, "badge": None if not why else SHORT.format(n=n), "why": why}, "layer_rollup": L, "divergences": diverge(I, trade, h), "next_checks": checks(h, cal, guide, now),
                "background": [dict(name=b, text=f"{s[0][1]:.2f}% → {y[-1][1]:.2f}%", source_url=C[i]["source_url"], as_of_timestamp=C[i]["as_of_timestamp"], max_age_hours=C[i]["max_age_hours"], source_tier=C[i]["source_tier"])
                               for i, b in BACK if i in C and not (h == "1W" and i == "cpi") for y in [rows_of(hist, i)] if y for s in [span(y, h, i)] if s]}
    # 주마다 한 줄씩 쌓는 판독 기록. 앞 줄은 고치지 않아요
    log = list(prev.get("log") or [])
    wk = "{}-W{:02d}".format(*now.isocalendar()[:2])
    if not any(x["week"] == wk for x in log):
        log.append({"week": wk, "t": now.isoformat(timespec="seconds"), "tags": {h: x["direction_tag"] for h, x in H.items()}, "layers": {h: {k: y["state"] for k, y in x["layer_rollup"].items()} for h, x in H.items()}, "short": [h for h, x in H.items() if not x["sample"]["ok"]]})
    return {"updated": now.isoformat(timespec="seconds"), "scope": E.SCOPE, "note": NOTE, "horizons": H, "log": log}


NEED = ("horizon", "as_of", "included_count", "missing_or_pending_count", "direction_tag", "layer_rollup", "divergences", "next_checks", "sample")


def check(d, prev=None):
    from boardcheck import DIRECT  # noqa: PLC0415
    P = []
    if list(d.get("horizons") or {}) != list(HZ):
        return ["기간 다섯 개(1W·1M·3M·6M·1Y)가 차례대로 있어야 해요"]
    for h, x in d["horizons"].items():
        P += [f"{h}: {k} 칸이 없어요" for k in NEED if k not in x]
        if P:
            return P
        if set(x["layer_rollup"]) != set(LAYER):
            P.append(f"{h}: 층이 달라요")
        if x["missing_or_pending_count"] != sum(len(v) for v in x["pending"].values()) or x["included_count"] != sum(y["included"] for y in x["layer_rollup"].values()):
            P.append(f"{h}: 건수가 안 맞아요")
        short = any(y["state"] == "short" for y in x["layer_rollup"].values())
        if x["sample"]["ok"] == bool(x["sample"]["badge"]) or short and x["sample"]["ok"] or x["sample"]["badge"] and x["sample"]["badge"] != SHORT.format(n=x["missing_or_pending_count"]):
            P.append(f"{h}: 표본 부족 배지가 안 맞아요")
        for y in x["layer_rollup"].values():
            for r in y["items"]:
                if any(k not in r for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")) or (r["state"] == "na") != (r["source_tier"] == "PENDING_SOURCE"):
                    P.append(f"{h} {r['id']}: 출처 네 칸 확인")
    P += [f"권유로 읽힐 수 있는 말: {t[:40]}" for t in E._texts(d) if DIRECT.search(t)]
    o = (prev or {}).get("log") or []
    if d.get("log", [])[:len(o)] != o:
        P.append("지난 판독 기록을 고치거나 지웠어요")
    return P


def main(a):
    if "--check" in a:
        d = load(OUT)
        P = check(d) if d else []
        print("\n".join("✗ " + p for p in P) or ("기간별 인사이트 문제 없음" if d else "horizons.json 이 아직 없어요(첫 수집 전)"))
        return 1 if P else 0
    now, prev = datetime.now(KST), load(OUT)
    d = build(load(D / "indicators.json"), load(ROOT / "data" / "indicators_hist.json"), load(D / "events.json"), load(D / "trade.json"), load(E.G / "event_guide.json"), load(E.G / "event_calendar.json"), load(E.G / "event_ai.json"), prev, now)
    P = check(d, prev)
    if P:
        print("\n".join("✗ " + p for p in P))
        return 1
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/horizons.json", {h: (x["direction_tag"], x["included_count"], x["sample"]["badge"]) for h, x in d["horizons"].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
