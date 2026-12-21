"""📈 RSI·OBV 정량 인사이트 (2026-12-21 사용자 피드백 '전면 고도화').

교과서 설명 대신 이 종목 자체의 숫자로:
- RSI: (a) 최근 가격 고점·저점 대비 RSI 다이버전스, (b) 70/30 이탈·복귀·연속 일수, (c) 과거 이벤트 표본 n·상승 비율·중앙값·MDD
- OBV: (a) 가격 수익률 대비 OBV 기울기 괴리, (b) 거래량 상위 1~2일을 뺐을 때 순유입 민감도, (c) 평균선 위·아래 연속 일수 vs 과거 평균
- 플래그: HIGH_VOL_EXTREME / DIVERGENCE_WATCH / LOW_SAMPLE_CAUTION (요약보다 먼저 보여 줌)
- 항목마다 fact(사실·괴리) / trap(표본·왜곡 함정) / next(다음 확인 트리거) 세 줄
- tts: 음성용 문장(내부 상태 낱말 없음, 소표본 경고·참고용 한계 포함)

매수·매도 추천이나 목표가는 만들지 않는다. 입력 rows = [날짜, 종가, 거래량, (고가, 저가, ...)] 오래된 순.
"""
from __future__ import annotations

import statistics as st

RSI_HI, RSI_LO, RSI_HI2, RSI_LO2 = 70, 30, 80, 25
MIN_N = 10          # 이보다 적으면 통계 유의성 부족(LOW_SAMPLE_CAUTION)
FWD = 20            # 이벤트 뒤 몇 거래일을 보나
FLAG_WORDS = {      # 화면 배지·음성에서 쓰는 자연어 (내부 토큰은 음성에 넣지 않음)
    "HIGH_VOL_EXTREME": "변동성 극단",
    "DIVERGENCE_WATCH": "괴리 주의",
    "LOW_SAMPLE_CAUTION": "표본 부족",
}


def rsi_series(v, n=14):
    out = [None] * len(v)
    if len(v) <= n:
        return out
    d = [b - a for a, b in zip(v[:-1], v[1:])]
    g = sum(max(x, 0) for x in d[:n]) / n
    lo = sum(max(-x, 0) for x in d[:n]) / n

    def val():
        return 100.0 if lo == 0 else 100 - 100 / (1 + g / lo)
    out[n] = val()
    for i in range(n, len(d)):
        g = (g * (n - 1) + max(d[i], 0)) / n
        lo = (lo * (n - 1) + max(-d[i], 0)) / n
        out[i + 1] = val()
    return out


def obv_series(rows):
    o = [0.0]
    for a, b in zip(rows[:-1], rows[1:]):
        o.append(o[-1] + (b[2] if b[1] > a[1] else -b[2] if b[1] < a[1] else 0))
    return o


def _pct(a, b):
    return (a / b - 1) * 100 if a and b else None


def _r1(x):
    return None if x is None else round(x, 1)


def event_stats(v, R, test_enter, fwd=FWD, gap=10):
    """구간에 '새로 들어간 날'마다 fwd 거래일 뒤 수익률·그 사이 최대 낙폭(MDD).
    겹침을 줄이려고 이벤트 사이 gap 거래일을 둔다."""
    rets, mdds, last = [], [], -99
    for i in range(1, len(v) - fwd):
        if R[i] is None or R[i - 1] is None:
            continue
        if test_enter(R[i - 1], R[i]) and i - last > gap:
            p0 = v[i]
            seg = v[i + 1:i + fwd + 1]
            rets.append((seg[-1] / p0 - 1) * 100)
            peak, mdd = p0, 0.0
            for x in seg:
                peak = max(peak, x)
                mdd = min(mdd, (x / peak - 1) * 100)
            mdds.append(mdd)
            last = i
    n = len(rets)
    if not n:
        return {"n": 0, "low_sample": True}
    return {"n": n, "up_ratio": round(sum(1 for r in rets if r > 0) / n * 100), "median": _r1(st.median(rets)),
            "mdd_median": _r1(st.median(mdds)), "mdd_worst": _r1(min(mdds)), "low_sample": n < MIN_N}


def _swings(v, look, w=3, hi=True):
    """최근 look 봉 안의 국소 고점(또는 저점) 인덱스들 (앞뒤 w봉보다 높/낮은 날). 마지막 봉은 앞쪽만 본다."""
    n = len(v)
    out = []
    for i in range(max(w, n - look), n):
        left = v[i - w:i]
        right = v[i + 1:i + 1 + w]
        if hi and all(v[i] >= x for x in left + right) or (not hi and all(v[i] <= x for x in left + right)):
            if out and i - out[-1] <= w:
                if (v[i] >= v[out[-1]]) == hi:
                    out[-1] = i
                continue
            out.append(i)
    return out


def rsi_divergence(v, R, dates, look=40):
    """가격은 새 고점(저점)인데 RSI 고점(저점)은 낮아짐(높아짐)."""
    for hi in (True, False):
        s = [i for i in _swings(v, look, hi=hi) if R[i] is not None]
        if len(s) >= 2:
            a, b = s[-2], s[-1]
            if len(v) - 1 - b > 10:   # 마지막 꼭지가 오래됐으면 지금 얘기가 아님
                continue
            if hi and v[b] > v[a] and R[b] < R[a] - 2:
                return {"kind": "bear", "d1": dates[a], "d2": dates[b], "p1": v[a], "p2": v[b], "r1": _r1(R[a]), "r2": _r1(R[b])}
            if not hi and v[b] < v[a] and R[b] > R[a] + 2:
                return {"kind": "bull", "d1": dates[a], "d2": dates[b], "p1": v[a], "p2": v[b], "r1": _r1(R[a]), "r2": _r1(R[b])}
    return None


def zone_runs(R, look=250):
    """최근 look 봉에서 70 위·30 아래 진입 횟수, 복귀 횟수, 지금 연속 일수, 최장 연속."""
    seg = [x for x in R[-look:] if x is not None]
    res = {}
    for k, inside in (("hi", lambda x: x >= RSI_HI), ("lo", lambda x: x <= RSI_LO)):
        enters = exits = run = longest = 0
        prev = False
        for x in seg:
            cur = inside(x)
            if cur and not prev:
                enters += 1
            if prev and not cur:
                exits += 1
            run = run + 1 if cur else 0
            longest = max(longest, run)
            prev = cur
        res[k] = {"enters": enters, "exits": exits, "now_run": run, "longest": longest}
    # 지금 바깥이라면 마지막 복귀 뒤 며칠째
    since = None
    for j in range(len(seg) - 1, 0, -1):
        if (seg[j - 1] >= RSI_HI and seg[j] < RSI_HI) or (seg[j - 1] <= RSI_LO and seg[j] > RSI_LO):
            since = {"days": len(seg) - 1 - j, "from": "hi" if seg[j - 1] >= RSI_HI else "lo"}
            break
    res["last_return"] = since
    return res


def obv_block(rows, n=20):
    v = [r[1] for r in rows]
    vol = [r[2] for r in rows]
    o = obv_series(rows)
    m = len(o)
    vs = sum(vol[-n:])
    flow = (o[-1] - o[-1 - n]) / vs * 100 if vs else None
    px = _pct(v[-1], v[-1 - n])
    # (a) 기울기: 최근 n일 OBV 회귀 기울기를 일평균 거래량으로 나눔(하루에 평균 거래량의 몇 %씩 쌓였나)
    xs = list(range(n))
    ys = o[-n:]
    mx, my = sum(xs) / n, sum(ys) / n
    sl = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    avgv = vs / n if vs else None
    slope = sl / avgv * 100 if avgv else None
    gap = None
    if flow is not None and px is not None:
        if px > 3 and flow < -5:
            gap = "bear"
        elif px < -3 and flow > 5:
            gap = "bull"
    # (b) 거래량 상위 1~2일 뺀 순유입
    contrib = [(vol[i] if v[i] > v[i - 1] else -vol[i] if v[i] < v[i - 1] else 0, vol[i], i) for i in range(m - n, m)]
    top = sorted(contrib, key=lambda c: -c[1])
    ex = []
    for k in (1, 2):
        rest = top[k:]
        s_v = sum(c[1] for c in rest)
        ex.append(_r1(sum(c[0] for c in rest) / s_v * 100) if s_v else None)
    top_share = _r1(sum(c[1] for c in top[:2]) / vs * 100) if vs else None
    top_days = [rows[c[2]][0] for c in top[:2]]
    spike = None
    if flow is not None and None not in ex:
        if abs(flow) < 5 and all(abs(x) < 5 for x in ex):
            spike = "flat"          # 들어온 것도 나간 것도 거의 없음
        elif any((x > 0) != (flow > 0) and abs(x) >= 3 for x in ex):
            spike = "flip"          # 상위 1~2일 빼면 방향이 바뀜 = 단발 왜곡
        elif any(abs(x) < abs(flow) * 0.5 or abs(x - flow) >= 10 for x in ex):
            spike = "weak"          # 절반 넘게 줄어듦
        else:
            spike = "steady"        # 고르게 쌓임
    # (c) 평균선 위·아래 연속 일수 vs 과거 평균
    side = []
    for i in range(n - 1, m):
        side.append(o[i] > sum(o[i - n + 1:i + 1]) / n)
    runs, cur, cnt = {True: [], False: []}, side[0], 0
    for s_ in side:
        if s_ == cur:
            cnt += 1
        else:
            runs[cur].append(cnt)
            cur, cnt = s_, 1
    now_side, now_run = cur, cnt
    past = runs[now_side]
    avg_run = _r1(st.mean(past)) if past else None
    pctile = round(sum(1 for x in past if x < now_run) / len(past) * 100) if past else None
    return {"above": now_side, "run": now_run, "run_avg": avg_run, "run_pctile": pctile, "run_n": len(past),
            "flow": _r1(flow), "px": _r1(px), "slope": _r1(slope), "gap": gap,
            "flow_ex1": ex[0], "flow_ex2": ex[1], "top2_share": top_share, "top_days": top_days, "spike": spike, "n": n}


def _vol_regime(rows):
    v = [r[1] for r in rows]
    rets = [b / a - 1 for a, b in zip(v[:-1], v[1:]) if a]

    def sd(xs):
        return (sum(x * x for x in xs) / len(xs)) ** 0.5 * 100 if xs else None
    now = sd(rets[-20:])
    hist = [sd(rets[i - 20:i]) for i in range(20, len(rets) + 1, 5)][-50:]
    med = st.median(hist) if hist else None
    rng = None
    if len(rows[-1]) > 4 and all(r[3] and r[4] and r[1] for r in rows[-20:]):
        rng = st.mean((r[3] - r[4]) / r[1] * 100 for r in rows[-20:])  # 일중 고가-저가 폭
    return {"vol20": _r1(now), "vol_med": _r1(med), "range20": _r1(rng)}


READS = {  # 한 줄 판독 네 가지 (우선순위: 거래 공백 > 스파이크 주의 > 괴리 경계 > 수급 동행)
    "thin": "거래 공백", "spike": "스파이크 주의", "gap": "괴리 경계", "sync": "수급 동행"}
THIN_TV = 0.5   # 거래대금이 20일 평균의 이 배수 미만이면 '거래 공백'


def _md(d):
    return d[5:].replace("-", "/")


def _md_say(d):
    return f"{int(d[5:7])}월 {int(d[8:10])}일"


def read_state(ob, div, tv_ratio, ret20):
    px, fl = ob.get("px") or 0, ob.get("flow") or 0
    exs = [(k, x) for k, x in ((1, ob.get("flow_ex1")), (2, ob.get("flow_ex2"))) if x is not None]
    if tv_ratio is not None and tv_ratio < THIN_TV:
        return {"k": "thin", "label": READS["thin"], "line": f"거래대금이 20일 평균의 {tv_ratio}배로 낮아 지표 신호를 믿기 어려워요.",
                "say": f"한 줄 판독은 거래 공백이에요. 거래대금이 20일 평균의 {tv_ratio}배로 낮아 신호를 믿기 어려워요."}
    flip = [(k, x) for k, x in exs if (x > 0) != (fl > 0) and abs(x) >= 3 and abs(fl) >= 3]
    drop = [(k, x) for k, x in exs if abs(fl) >= 5 and abs(x) < abs(fl) * 0.5]
    if flip or drop:
        k, x = (flip or sorted(drop, key=lambda t: abs(t[1])))[0]
        days = (ob.get("top_days") or [])[:k]
        how = "부호가 바뀌어요" if flip else "거의 0으로 줄어요" if abs(x) < 3 else "크게 줄어요"
        line = f"거래량 상위 {k}일({', '.join(_md(d) for d in days)})을 빼면 20일 순유입 {fl:+.1f}%가 {x:+.1f}%로 {how}."
        say = f"{'과 '.join(_md_say(d) for d in days)} 거래를 빼면 20일 순유입 {fl:+.1f}%가 {x:+.1f}%로 {how}."
        return {"k": "spike", "label": READS["spike"], "line": line, "say": "한 줄 판독은 스파이크 주의예요.", "why": say, "days": days}
    hot_run = (ob.get("run_pctile") or 0) >= 90 and ob.get("run_n", 0) >= 5
    if (px > 3 and (not ob.get("above") or fl < 0)) or ob.get("gap") or (div and div.get("kind") == "bear") or (hot_run and ob.get("above") and px > 0):
        if px > 3 and not ob.get("above"):
            w = f"가격은 20일 {px:+.1f}%인데 OBV는 20일 평균선 아래예요."
        elif ob.get("gap") or (px > 3 and fl < 0):
            w = f"가격은 20일 {px:+.1f}%인데 OBV 순유입은 {fl:+.1f}%예요."
        elif hot_run:
            w = f"OBV가 평균선 위 {ob['run']}일째로 과거의 {ob['run_pctile']}% 자리까지 길어졌어요(지속일 과열)."
        else:
            w = "가격은 새 고점인데 RSI 고점은 낮아졌어요(약세 다이버전스)."
        return {"k": "gap", "label": READS["gap"], "line": w, "say": "한 줄 판독은 괴리 경계예요.", "why": w}
    w = f"가격 20일 {px:+.1f}%와 OBV 순유입 {fl:+.1f}%가 같은 방향이고, 거래량 큰 날을 빼도 유지돼요."
    return {"k": "sync", "label": READS["sync"], "line": w, "say": "한 줄 판독은 수급 동행이에요. " + w}


def trigger(read, ob, tv_ratio, typ):
    """다음 확인 항목 한 줄 (매매가 아니라 확인). line = 화면, say = 음성."""
    k = read["k"]
    low = tv_ratio is not None and tv_ratio < 1
    tv = (f"거래대금 1.0배 회복 여부(지금 {tv_ratio}배)" if low else f"거래대금 1.0배 이상 유지 여부(지금 {tv_ratio}배)")
    tv_s = (f"거래대금이 20일 평균만큼 회복되는지" if low else f"거래대금이 20일 평균 이상 유지되는지")
    up = ob.get("above")
    ob_t, ob_s = f"OBV 20일선 {'유지' if up else '회복'} 여부", f"OBV가 20일선 {'위를 지키는지' if up else '위로 올라서는지'}"
    co = "공시·외국인·기관 수급" if typ == "kr" else "공시·기관 보유 변화" if typ == "us" else "ETF·거래소 입출금"
    co_t, co_s = f"{co} 동반 여부", f"{co}이 함께 움직이는지"
    if k == "thin":
        P = [(tv, tv_s), (ob_t, ob_s), (co_t, co_s)]
    elif k == "spike":
        d = read.get("days") or []
        P = [(f"{', '.join(_md(x) for x in d)} 거래 이유({co}) 확인", f"{'과 '.join(_md_say(x) for x in d)} 거래 이유가 {co}에서 확인되는지"),
             (ob_t, ob_s), (tv, tv_s)]
    elif k == "gap":
        P = [(ob_t, ob_s), (tv, tv_s), (co_t, co_s)]
    else:
        P = [(ob_t + f"(지금 {ob.get('run')}일째)", ob_s), (tv, tv_s), (co_t, co_s)]
    return {"line": " · ".join(a for a, _ in P), "say": ", ".join(b for _, b in P)}


def analyze(rows, typ="kr", pos52=None, as_of_url=None, partial=False):
    rows = [r for r in rows if r and r[1] is not None and len(r) > 2 and r[2] is not None]
    if len(rows) < 60:
        return None
    v = [r[1] for r in rows]
    dates = [r[0] for r in rows]
    R = rsi_series(v)
    r = R[-1]
    zr = zone_runs(R)
    div = rsi_divergence(v, R, dates)
    ev_lo = event_stats(v, R, lambda a, b: a > RSI_LO >= b)
    ev_hi = event_stats(v, R, lambda a, b: a < RSI_HI <= b)
    ob = obv_block(rows)
    vr = _vol_regime(rows)
    ret20 = _pct(v[-1], v[-21])
    tvr = rows[:-1] if (typ == "coin" or partial) else rows      # 장중(코인은 늘) 마지막 날은 아직 진행 중
    tv = [r_[1] * r_[2] for r_ in tvr[-21:]]
    tv_ratio = _r1(tv[-1] / (sum(tv[:-1]) / 20)) if sum(tv[:-1]) else None
    zone = "과열" if r >= RSI_HI else "과매도" if r <= RSI_LO else "보통"
    focus = ev_hi if r >= 50 else ev_lo           # 지금 가까운 쪽 이벤트 통계
    focus_k = "hi" if r >= 50 else "lo"

    flags, why = [], {}
    hv = vr["vol20"] is not None and vr["vol_med"] and vr["vol20"] >= max(4.0, 1.5 * vr["vol_med"])
    big = ret20 is not None and abs(ret20) >= 20
    v20 = vr["vol20"] or 0
    conflict = pos52 is not None and pos52 <= 35 and ret20 is not None and ret20 >= 15 and v20 >= 4   # 1년 저점권인데 단기 급등·큰 흔들림
    if (hv and big) or (ret20 is not None and abs(ret20) >= 25 and v20 >= 5) or conflict:
        flags.append("HIGH_VOL_EXTREME")
        why["HIGH_VOL_EXTREME"] = (f"20일 {ret20:+.1f}%, 하루 흔들림 ±{vr['vol20']:.1f}%(1년 보통 ±{vr['vol_med']:.1f}%)"
                                   + (f", 1년 범위 {pos52}% 자리" if pos52 is not None else "") + (" — 1년 저점권에서 단기 급등" if conflict else ""))
    if div or ob["gap"] or ob["spike"] == "flip":
        flags.append("DIVERGENCE_WATCH")
        why["DIVERGENCE_WATCH"] = ", ".join(x for x in (
            "RSI 다이버전스" if div else "", "가격·OBV 방향 엇갈림" if ob["gap"] else "", "상위 1~2일 빼면 OBV 방향 바뀜" if ob["spike"] == "flip" else "") if x)
    if focus["n"] < MIN_N:
        flags.append("LOW_SAMPLE_CAUTION")
        why["LOW_SAMPLE_CAUTION"] = f"{'70 위' if focus_k == 'hi' else '30 아래'} 진입 사례 {focus['n']}건(기준 {MIN_N}건 미만)"

    nxt_kr = "DART 공시, 외국인·기관 순매수 방향" if typ == "kr" else "SEC 공시·기관 보유" if typ == "us" else "ETF 흐름·거래소 순입출금"
    tvs = f"거래대금 20일 평균의 {tv_ratio}배" if tv_ratio is not None else "거래대금"
    items = []
    # RSI ① 다이버전스
    if div:
        k = "약세" if div["kind"] == "bear" else "강세"
        items.append({"k": "RSI 다이버전스", "fact": f"{k} 다이버전스: 가격 {div['d1'][5:]} {div['p1']:,g} → {div['d2'][5:]} {div['p2']:,g}, RSI {div['r1']} → {div['r2']}.",
                      "trap": "꼭지 두 개만 견준 모양 신호라 표본 통계가 없어요. 거래량 없이 생기면 자주 무효가 돼요.",
                      "next": f"{'직전 저점' if div['kind'] == 'bear' else '직전 고점'} 돌파 여부, {tvs}, {nxt_kr}."})
    else:
        items.append({"k": "RSI 다이버전스", "fact": "최근 40봉 가격 고점·저점과 RSI 꼭지가 같은 방향이에요(다이버전스 없음).",
                      "trap": "꼭지가 하나뿐이면 판정을 못 해요. 옆걸음 구간에선 신호가 늦어요.",
                      "next": f"새 고점·저점이 나올 때 RSI 꼭지 비교, {tvs}."})
    # RSI ② 이탈·복귀·과거 표본
    z = zr["hi" if focus_k == "hi" else "lo"]
    lr = zr["last_return"]
    stat = (f"과거 {focus['n']}건: 20일 뒤 상승 {focus['up_ratio']}%, 중앙값 {focus['median']:+.1f}%, MDD 중앙 {focus['mdd_median']:.1f}%·최악 {focus['mdd_worst']:.1f}%"
            if focus["n"] else "과거 사례 0건")
    items.append({"k": f"RSI {RSI_HI if focus_k == 'hi' else RSI_LO} {'이탈' if focus_k == 'hi' else '이탈'}·복귀",
                  "fact": (f"RSI {r:.0f}({zone}). 1년간 {'70 위' if focus_k == 'hi' else '30 아래'} 진입 {z['enters']}회·복귀 {z['exits']}회, 최장 {z['longest']}일"
                           + (f", 지금 {z['now_run']}일째 머묾" if z["now_run"] else "")
                           + (f", 마지막 복귀 {lr['days']}일 전({'70 위→아래' if lr['from'] == 'hi' else '30 아래→위'})" if lr else "") + "."),
                  "trap": stat + (" → 통계 유의성 부족, 참고 불가." if focus["low_sample"] else "."),
                  "next": f"{'70' if focus_k == 'hi' else '30'}선 재진입·복귀 여부, {tvs}, {nxt_kr}."})
    # OBV ① 기울기 괴리
    side = "위" if ob["above"] else "아래"
    items.append({"k": "OBV 기울기 괴리",
                  "fact": f"20일 가격 {ob['px']:+.1f}% vs OBV 순유입 {ob['flow']:+.1f}%(기울기 하루 평균 거래량의 {ob['slope']:+.0f}%)"
                          + (". 방향 엇갈림." if ob["gap"] else ". 같은 방향." if (ob["px"] or 0) * (ob["flow"] or 0) > 0 else ". 방향이 다르지만 기준(가격 ±3%·순유입 ±5%) 미만."),
                  "trap": "OBV는 종가 등락만 보고 거래량 전부를 한쪽에 몰아요. 보합·장중 반전이 많은 날은 과장돼요."
                          + (" 코인은 코인베이스 한 곳 거래량이에요." if typ == "coin" else ""),
                  "next": f"OBV가 20일 평균선 {'아래로 내려가는지' if ob['above'] else '위로 올라서는지'}, {nxt_kr}."})
    # OBV ② 스파이크 민감도 + 연속 일수
    sp = {"flat": "들어오고 나간 게 거의 없음(판정 보류)", "flip": "단발 거래 왜곡(상위 1~2일 빼면 방향이 바뀜)", "weak": "일부 왜곡(상위 1~2일 빼면 크기가 크게 바뀜)", "steady": "지속 흐름(상위 1~2일 빼도 같은 방향·비슷한 크기)"}.get(ob["spike"], "-")
    items.append({"k": "OBV 순유입 민감도·지속일",
                  "fact": (f"순유입 {ob['flow']:+.1f}% → 상위 1일 제외 {ob['flow_ex1']:+.1f}%, 2일 제외 {ob['flow_ex2']:+.1f}%: {sp}. "
                           if ob["flow_ex2"] is not None else f"순유입 {ob['flow']}%. ")
                          + (f"평균선 {side} {ob['run']}일째로 과거 평균 {ob['run_avg']}일보다 {'길어요' if ob['run'] > ob['run_avg'] else '짧아요'}(과거 {ob['run_n']}번 중 {ob['run_pctile']}% 자리)."
                             if ob["run_avg"] is not None else f"평균선 {side} {ob['run']}일째, 비교할 과거 구간이 없어요."),
                  "trap": (f"상위 2일이 20일 거래량의 {ob['top2_share']:.0f}%라 " if ob["top2_share"] is not None else "")
                          + ("한두 날 거래가 숫자를 좌우해요." if ob["spike"] in ("flip", "weak") else "숫자가 특정일에 덜 기대요.")
                          + (" 지속일 표본이 적어 참고 불가." if ob["run_n"] < MIN_N else ""),
                  "next": f"거래량 큰 날의 이유(공시·뉴스), {tvs}."})

    badges = {"rsi": f"RSI {r:.0f} {zone}", "obv": f"OBV 평균선 {side} {ob['run']}일째",
              "sample": {"n": focus["n"], "of": "70 위 진입" if focus_k == "hi" else "30 아래 진입", "ok": not focus["low_sample"]}}
    read = read_state(ob, div, tv_ratio, ret20)
    trig = trigger(read, ob, tv_ratio, typ)
    panels = {
        "momentum": {"rsi": _r1(r), "zone": zone, "ret20": _r1(ret20), "pos52": pos52, "tv_ratio": tv_ratio},
        "flow": {"above": ob["above"], "run": ob["run"], "run_avg": ob["run_avg"], "run_pctile": ob["run_pctile"],
                 "flow": ob["flow"], "flow_ex1": ob["flow_ex1"], "flow_ex2": ob["flow_ex2"], "spike": ob["spike"], "top_days": ob["top_days"]},
    }
    # 음성 문장: [한 줄 판독] → [핵심 괴리·스파이크] → [확인 트리거] → 소표본·참고용 한계. 내부 토큰 없음
    tts = [read["say"]]
    if read.get("why"):
        tts.append(read["why"])
    if "HIGH_VOL_EXTREME" in flags:
        tts.append(f"20일 동안 {ret20:+.1f}% 움직였고 하루 흔들림이 평균 {vr['vol20']:.1f}%라, 변동성 극단 경고도 함께 있어요.")
    if div and read["k"] != "gap":
        tts.append(f"가격과 RSI 사이에 {'약세' if div['kind'] == 'bear' else '강세'} 다이버전스도 보여요.")
    tts.append("다음으로 확인할 것은 " + trig["say"] + "예요.")
    if focus["n"] == 0:
        tts.append(f"과거에 RSI가 {'70을 넘은' if focus_k == 'hi' else '30 아래로 내려간'} 사례는 0건이라 통계는 참고용이에요.")
    elif focus["low_sample"]:
        tts.append(f"과거 사례가 {focus['n']}건뿐이라 통계는 참고용이에요.")
    tts.append("기술 지표는 참고용이고, 매매 판단은 공시와 수급을 함께 봐 주세요.")
    return {"read": read, "trigger": trig, "panels": panels,
            "flags": flags, "flag_why": why, "badges": badges, "items": items, "tts": tts,
            "rsi": _r1(r), "zone": zone, "div": div, "zone_runs": zr, "events": {"hi": ev_hi, "lo": ev_lo},
            "obv": ob, "vol": vr, "ret20": _r1(ret20), "tv_ratio": tv_ratio, "min_n": MIN_N,
            "as_of_timestamp": dates[-1], "max_age_hours": 24 if typ == "coin" else 72, "source_tier": "aggregator_api",
            "source_url": as_of_url, "rows_used": len(rows)}
