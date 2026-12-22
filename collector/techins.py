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
import re

import statistics as st

from voice import disc_info

RSI_HI, RSI_LO, RSI_HI2, RSI_LO2 = 70, 30, 80, 25
MIN_N = 10          # 이보다 적으면 통계 유의성 부족(LOW_SAMPLE_CAUTION)
FWD = 20            # 이벤트 뒤 몇 거래일을 보나
FLAG_WORDS = {      # 화면 배지·음성에서 쓰는 자연어 (내부 토큰은 음성에 넣지 않음)
    "HIGH_VOL_EXTREME": "변동성 극단",
    "DIVERGENCE_WATCH": "괴리 주의",
    "LOW_SAMPLE_CAUTION": "표본 부족",
    "REGIME_CONFLICT": "레짐 충돌(단기 급등락 주의)",
    "LOW_LIQUIDITY": "유동성 공백(신뢰도 낮음)",
}
UP_LABELS = ("상승 추세", "상승 쪽 기울기")
DOWN_LABELS = ("하락 추세", "하락 쪽 기울기")
STAGE = {"trend": "동행", "trap": "과열·분산", "thin": "공백", "shake": "흔들기", "event": "이벤트"}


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


PHASES = {  # 4국면 오버랩 (우선순위: 이벤트 드리븐 > 상승 함정·분산 > 개미털기·흔들기 > 추세 동행·매집)
    "event": "이벤트 드리븐", "trap": "상승 함정·분산", "shake": "개미털기·흔들기", "trend": "추세 동행·매집"}
THIN_TV = 0.5    # 거래대금이 20일 평균의 이 배수 미만이면 '거래 공백'(신뢰도 낮음 표시, 국면은 그대로)
SURGE_TV = 3.0   # 이 배수 이상이면 거래대금 급등 → 이벤트 드리븐
EVENT_DAYS = 5   # 최근 몇 거래일 안의 중요 공시를 이벤트로 보나


def _md(d):
    return d[5:].replace("-", "/")


def _md_say(d):
    return f"{int(d[5:7])}월 {int(d[8:10])}일"


def _spike(ob):
    """상위 1~2일을 빼면 순유입 부호가 바뀌거나(flip) 절반 아래로 줄어드는지(drop)."""
    fl = ob.get("flow") or 0
    exs = [(k, x) for k, x in ((1, ob.get("flow_ex1")), (2, ob.get("flow_ex2"))) if x is not None]
    flip = [(k, x) for k, x in exs if (x > 0) != (fl > 0) and abs(x) >= 3 and abs(fl) >= 3]
    drop = [(k, x) for k, x in exs if abs(fl) >= 5 and abs(x) < abs(fl) * 0.5]
    if not (flip or drop):
        return None
    k, x = (flip or sorted(drop, key=lambda t: abs(t[1])))[0]
    days = (ob.get("top_days") or [])[:k]
    how = "부호가 바뀌어요" if flip else "거의 0으로 줄어요" if abs(x) < 3 else "크게 줄어요"
    return {"k": k, "x": x, "days": days, "flip": bool(flip),
            "line": f"거래량 상위 {k}일({', '.join(_md(d) for d in days)})을 빼면 20일 순유입 {fl:+.1f}%가 {x:+.1f}%로 {how}.",
            "say": f"{'과 '.join(_md_say(d) for d in days)} 거래를 빼면 20일 순유입 {fl:+.1f}%가 {x:+.1f}%로 {how}."}


def _shakeout(rows, o, look=10):
    """최근 look 봉 안에 직전 20일 고점 대비 8% 넘게 빠지거나 장중 20일 저점을 깼다가, 지금은 회복했고 OBV 저점은 지켰는지."""
    if len(rows) < look + 25:
        return None
    v = [r[1] for r in rows]
    lows = [(r[4] if len(r) > 4 and r[4] else r[1]) for r in rows]
    n = len(v)
    i0 = n - look
    prior_hi = max(v[i0 - 20:i0])
    prior_lo = min(lows[i0 - 20:i0])
    j = min(range(i0, n), key=lambda i: lows[i])
    dd = (lows[j] / prior_hi - 1) * 100
    broke = lows[j] < prior_lo
    if not (dd <= -8 or broke) or j == n - 1:
        return None
    rec = (v[-1] / lows[j] - 1) * 100
    ma20 = sum(v[-20:]) / 20
    half = v[-1] >= lows[j] + (prior_hi - lows[j]) * 0.5
    if not (rec >= 5 and (v[-1] >= ma20 or half)):
        return None
    obv_held = o[j] > min(o[i0 - 20:i0]) or o[-1] > sum(o[-20:]) / 20
    return {"d": rows[j][0], "low": lows[j], "dd": _r1(dd), "rec": _r1(rec), "broke": broke, "obv_held": obv_held}


def phase_state(rows, v, ob, div, tv_ratio, ret20, pos52, cat, typ):
    """4국면 중 하나 + 판독 한 줄. cat = 촉매(최근 중요 공시·악재 기사 수)."""
    cat = cat or {}
    n = len(v)
    ma20, ma60 = sum(v[-20:]) / 20, sum(v[-60:]) / 60
    hi60 = max(v[-60:])
    near_hi = v[-1] >= hi60 * 0.97 or (pos52 is not None and pos52 >= 90)
    px, fl = ob.get("px") or 0, ob.get("flow") or 0
    sp = _spike(ob)
    o = obv_series(rows)
    kd = cat.get("key") or []
    # 1) 이벤트 드리븐: 최근 중요 공시·판결·법안·수급 이벤트, 또는 거래대금 급등
    if kd or (tv_ratio is not None and tv_ratio >= SURGE_TV):
        if kd:
            e = kd[0]
            w = f"최근 {EVENT_DAYS}거래일 안에 중요 공시 {len(kd)}건({_md(e['d'])} {e['t'][:28]}). 차트 신호보다 원문 확인이 먼저예요."
            ws = f"최근 중요 공시가 {len(kd)}건 있어서, 차트보다 원문 확인이 먼저예요."
        else:
            w = f"거래대금이 20일 평균의 {tv_ratio}배로 급등했어요. 차트 신호보다 무슨 일이 있었는지 확인이 먼저예요."
            ws = f"거래대금이 평소의 {tv_ratio}배로 급등해서, 차트보다 무슨 일인지 확인이 먼저예요."
        return {"k": "event", "label": PHASES["event"], "line": w, "say": "한 줄 판독은 이벤트 드리븐이에요.", "why": ws, "event": kd[:2]}
    # 2) 상승 함정·분산: 신고가·단기 급등인데 OBV 둔화·하락, 스파이크 빼면 반전·급감, 약세 다이버전스
    up = near_hi or (ret20 or 0) >= 15
    weak_obv = fl < 0 or not ob.get("above") or ob.get("gap") == "bear"
    if (up and (weak_obv or sp)) or (div and div.get("kind") == "bear") or (sp and px > 3):
        if sp and (up or px > 3):
            w, ws = sp["line"], sp["say"]
        elif up and weak_obv:
            w = f"가격은 {'신고가 근처' if near_hi else f'20일 {px:+.1f}%'}인데 OBV는 {'20일 평균선 아래' if not ob.get('above') else f'순유입 {fl:+.1f}%'}예요."
            ws = w
        else:
            w = "가격은 새 고점인데 RSI 고점은 낮아졌어요(약세 다이버전스)."
            ws = w
        return {"k": "trap", "label": PHASES["trap"], "line": w, "say": "한 줄 판독은 상승 함정, 분산 쪽이에요.", "why": ws,
                "days": sp["days"] if sp else []}
    # 3) 개미털기·흔들기: 단기 급락·장중 이탈 뒤 회복, OBV·저점 방어, 뚜렷한 악재 없음
    sh = _shakeout(rows, o)
    if sh and sh["obv_held"] and not cat.get("bad"):
        w = (f"{_md(sh['d'])}에 {'장중 20일 저점을 깨며 ' if sh['broke'] else ''}{sh['dd']:+.1f}%까지 밀렸다가 {sh['rec']:+.1f}% 회복했고, "
             f"OBV 저점은 지켰어요. 최근 7일 악재 기사·공시 없음.")
        return {"k": "shake", "label": PHASES["shake"], "line": w, "say": "한 줄 판독은 개미털기, 흔들기 쪽이에요.", "why": w, "low": sh}
    # 4) 추세 동행·매집 (방향이 같으면 동행. 하락 동행은 매집이 아니라고 밝힘)
    trend_up = v[-1] > ma20 > ma60
    trend_dn = v[-1] < ma20 < ma60
    if trend_up and fl > 0:
        w = f"20·60일선 위 상승 추세에 OBV 순유입 {fl:+.1f}%가 같이 가요{'(거래량 큰 날을 빼도 유지)' if not sp else ''}."
    elif trend_dn and fl < 0:
        w = f"20·60일선 아래 하락 추세와 OBV 순유입 {fl:+.1f}%가 같이 가요(하락 동행, 매집 아님)."
    else:
        w = f"가격 20일 {px:+.1f}%, OBV 순유입 {fl:+.1f}%로 뚜렷한 엇갈림이나 이벤트가 없어요(추세 탐색)."
    return {"k": "trend", "label": PHASES["trend"], "line": w, "say": "한 줄 판독은 추세 동행 쪽이에요. " + w}


def _money(x, typ):
    if x is None:
        return "-"
    if typ == "kr":
        return f"{x / 1e8:,.0f}억 원" if x >= 1e8 else f"{x / 1e4:,.0f}만 원"
    return f"{x / 1e6:,.1f}백만 달러"


def spike_days(rows, days, vol20):
    """상위 거래량 날마다 그날 등락·장대봉 여부. 장대봉 = 그날 등락이 평소 흔들림의 2배 이상(최소 5%)."""
    idx = {r[0]: i for i, r in enumerate(rows)}
    out = []
    for d in days:
        i = idx.get(d)
        if not i:
            continue
        ret = (rows[i][1] / rows[i - 1][1] - 1) * 100
        big = abs(ret) >= max(5.0, 2 * (vol20 or 0))
        kind = ("장대양봉" if ret > 0 else "장대음봉") if big else ("상승" if ret > 0 else "하락" if ret < 0 else "보합")
        lo = rows[i][4] if len(rows[i]) > 4 and rows[i][4] else rows[i][1]
        hi = rows[i][3] if len(rows[i]) > 3 and rows[i][3] else rows[i][1]
        prev = [r[2] for r in rows[max(0, i - 20):i] if r[2]]
        vx = round(rows[i][2] / (sum(prev) / len(prev)), 1) if prev and sum(prev) > 0 else None
        out.append({"d": d, "ret": _r1(ret), "kind": kind, "big": big, "low": lo, "high": hi, "close": rows[i][1],
                    "vx": vx, "char": spike_char(rows, i, ret, big, lo, hi)})
    return out


def spike_char(rows, i, ret, big, lo, hi):
    """스파이크 성격: 그날 종가 위치(꼬리)와 그 뒤 저가·고가 이탈로 매집성인지 반전·투매성인지 가름."""
    c = rows[i][1]
    rng = (hi - lo) if hi and lo and hi > lo else 0
    pos = (c - lo) / rng if rng else 0.5
    after = [r[1] for r in rows[i + 1:]]
    if ret > 0:
        if after and min(after) < lo:
            return "반전(이후 저가 이탈)"
        if rng and pos < 0.4:
            return "반전 경계(긴 윗꼬리)"
        return "매집성(고가권 마감)"
    if ret < 0:
        if after and max(after) > hi:
            return "투매 뒤 회복(이후 고가 돌파)" if big else "하락 뒤 회복(이후 고가 돌파)"
        if big:
            return "투매성(장대음봉)"
        if rng and pos > 0.6:
            return "저가 매수 유입(아래꼬리)"
        return "매도 우위"
    return "방향 없음"


CHECKS = {  # 종목별 핵심 체크 한 칸(리스크·조건 문장과 겹치지 않게 따로 둠). 매매 지시가 아니라 볼 점.
    "event": ("이벤트 확인", "공시·뉴스 원문을 먼저 확인할 구간이에요."),
    "chase": ("단기 급등 후 변동성 확대 구간·거래량 확인 대기", "단기간에 크게 올라 하루 움직임이 커진 상태예요. 거래량이 이어지는지 확인되지 않았어요."),
    "recover": ("전고점·OBV 회복 확인", "직전 고점과 OBV 평균선을 되찾는지 확인할 구간이에요."),
    "liquidity": ("거래 회복 확인", "거래대금이 평소 수준으로 돌아오는지 확인할 구간이에요."),
    "hold": ("추세 유지 확인", "지금 흐름이 20일선과 OBV 평균선 위에서 이어지는지 확인할 구간이에요."),
}


def check_slot(read, reg, ret20, ob, div, thin):
    k = read["k"]
    if k == "event":
        c = "event"
    elif k == "thin" or thin:
        c = "liquidity"
    elif ret20 is not None and (ret20 >= 20 or (ret20 >= 10 and reg) or (k == "trap" and ret20 >= 0)):
        c = "chase"
    elif k == "shake" or not ob.get("above") or (div and div.get("kind") == "bear") or (ret20 is not None and ret20 < 0):
        c = "recover"
    else:
        c = "hold"
    return {"k": c, "label": CHECKS[c][0], "line": CHECKS[c][1]}


def _josa(w, a="이에요", b="예요"):
    c = w.rstrip(")").split("(")[0].strip()[-1:]
    return a if c and "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else b


# 판단 스탠스(매매 지시 아님). 2026-12-22 사용자 요청으로 매매 시점처럼 들리던 옛 이름(관망·조건부 재평가·이탈 경계)을 상태를 말하는 이름으로 바꿨어요.
STANCES = ("공시 확인 대기", "조건 점검 구간", "수급 약화 경계")
TAG_SRC, TAG_THIN = "원문 확인 대기", "유동성 얇음"  # 공시를 기다리는 것과 거래가 얇은 것은 다른 이유라 따로 붙여요


def trend_obv_mix(label, ob):
    """상단 추세 배지와 OBV 평균선 위치가 엇갈릴 때 '단기 vs 중기' 사유 한 줄."""
    if not label:
        return None
    run = ob.get("run") or "-"
    if label in DOWN_LABELS and ob.get("above"):
        return {"line": f"단기 조정 vs 중기 수급 유지: 가격 배지는 '{label}'이지만 OBV는 20일 평균선 위 {run}일째",
                "say": f"가격은 {label}지만 OBV는 평균선 위를 지키고 있어서, 단기 조정 속에서도 중기 수급은 유지되는 모양이에요."}
    if label in UP_LABELS and not ob.get("above"):
        return {"line": f"중기 추세 vs 단기 수급 이탈: 가격 배지는 '{label}'이지만 OBV는 20일 평균선 아래 {run}일째",
                "say": f"가격은 {label}지만 OBV는 평균선 아래에 있어서, 중기 추세에 비해 단기 수급이 빠지는 모양이에요."}
    return None


def stance_of(read, reg, thin, div, ob, mix, ret20, tv_ratio=None):
    """판단 스탠스 1줄: 공시 확인 대기 / 조건 점검 구간 / 수급 약화 경계. 매수·매도 지시가 아니라 지금 판정을 얼마나 믿을지."""
    k = read["k"]
    down = k == "trend" and "하락" in read.get("line", "")
    if k == "event":
        lab, why = STANCES[0], ("공시 원문 확인 전까지 차트 판정을 보류하는 상태" if read.get("event") else "거래가 갑자기 는 이유를 공시·기사에서 확인하기 전까지 차트 판정을 보류하는 상태")
    elif k == "thin" or thin:
        lab, why = STANCES[1], "거래가 평소 수준으로 붙는지 확인하기 전까지 판정을 보류하는 상태"
    elif k == "trap" or (div and div.get("kind") == "bear") or (reg and (ret20 or 0) > 0) or down or (mix and mix["line"].startswith("중기 추세")):
        lab, why = STANCES[2], ("가격·RSI 꼭지가 엇갈리는 다이버전스 상태" if div and div.get("kind") == "bear" else
                              "상승 근거가 거래량 큰 하루이틀에 기대 있는 상태" if k == "trap" else
                              "하락 동행 중인 상태" if down else "추세와 수급·수익률이 엇갈린 상태")
    else:
        lab, why = STANCES[1], ("흔들기 구간이라 저점을 지키는지 보고 다시 판단하는 구간" if k == "shake" else
                                 "거래가 얇아 동행을 확인한 뒤 다시 판단하는 구간" if read.get("caveat") else
                                 "단기 조정이지만 수급이 유지돼 평균선을 지키는지 보고 다시 판단하는 구간" if mix else "동행이 이어지는지를 조건으로 다시 판단하는 구간")
    low = tv_ratio is not None and tv_ratio < 1.0
    tags = ([TAG_SRC] if k == "event" else []) + ([TAG_THIN] if low else [])
    say = f"판단 스탠스는 {lab}{_josa(lab, '으로', '로')}, {why}{_josa(why)}."
    if k == "event" and low and not thin:  # thin 이면 첫 문장에서 이미 말해요
        say += f" 이와 별도로 거래대금도 평소의 {tv_ratio}배뿐이라 유동성이 얇아요."
    return {"label": lab, "line": f"{lab}: {why}", "say": say, "tags": tags}


def invalidation(read, ob, sp_days, rows, typ="kr"):
    """무효화 조건 1줄(숫자 포함). 이 조건이 나오면 지금 판정을 버림. line 은 화면, say 는 음성(뜻은 같고 말하는 문장)."""
    k = read["k"]
    won = "원" if typ == "kr" else " 달러"
    if k == "event":
        if ob.get("above"):
            t = "원문 확인 뒤에도 OBV가 20일 평균선을 종가로 이탈하면 수급 근거 무효"
            y = "원문을 확인한 뒤에도 OBV가 20일 평균선 아래에서 마감하는 거예요. 그러면 수급 근거가 사라진 것으로 봐요."
        else:
            t = f"원문 확인 뒤 OBV가 20일 평균선을 종가로 회복하면 수급 약세 판정 무효(지금 평균선 아래 {ob.get('run') or '-'}일째)"
            y = "원문을 확인한 뒤 OBV가 20일 평균선 위에서 마감하는 거예요. 그러면 수급이 약하다는 판정을 거둬요."
    elif k == "thin":
        t = "RVOL 1.0배 미달이 이어지면 판정 보류 유지(신호 무효)"
        y = "거래대금이 20일 평균을 계속 밑도는 거예요. 그러면 이 신호는 쓰지 않고 판정을 계속 보류해요."
    elif k == "trap":
        big = [d for d in sp_days if d.get("big") and d["ret"] > 0]
        if big:
            t = f"{_md(big[0]['d'])} 장대양봉 저가 {big[0]['low']:,g} 종가 이탈 시 상승 근거 무효"
            y = f"{_md_say(big[0]['d'])} 장대양봉의 저가인 {big[0]['low']:,g}{won} 아래에서 마감하는 거예요. 그러면 상승 근거가 사라진 것으로 봐요."
        else:
            t = "OBV 20일 평균선 종가 이탈 시 상승 근거 무효"
            y = "OBV가 20일 평균선 아래에서 마감하는 거예요. 그러면 상승 근거가 사라진 것으로 봐요."
    elif k == "shake":
        lo = min(r[1] for r in rows[-20:])
        t = f"20일 최저 종가 {lo:,g} 이탈 시 흔들기 판정 무효(하락 전환)"
        y = f"최근 20일 중 가장 낮은 종가인 {lo:,g}{won} 아래로 내려가는 거예요. 그러면 흔들기가 아니라 하락으로 돌아선 것으로 봐요."
    elif ob.get("above"):
        t = "OBV 20일 평균선 종가 이탈 또는 RVOL 1.0배 미달 시 동행 판정 무효"
        y = "OBV가 20일 평균선 아래에서 마감하거나, 거래대금이 20일 평균에 못 미치는 거예요. 그러면 동행 판정을 거둬요."
    else:
        t = "OBV 20일 평균선 종가 회복 시 하락 동행 판정 무효"
        y = "OBV가 20일 평균선 위에서 마감하는 거예요. 그러면 하락 동행 판정을 거둬요."
    return {"line": t, "say": y}


def rsi_guide(r, read, tv_ratio):
    """RSI 칩(예: 'RSI 49 보통') 해석·볼 것·스탠스 방향 — 종목 자료로 만듦. 매수·매도 지시 낱말 없음."""
    ev = read.get("event") or []
    if r >= 80:
        what, look, st = "강한 과열(80 이상)이에요. 짧은 기간 매우 많이 오른 상태예요.", "다시 70 아래로 내려오는지(힘 빠짐), 되돌림 폭", "급등 뒤라 되돌림 폭을 확인하는 수급 약화 경계"
    elif r >= 70:
        what, look, st = "과열 구간(70 이상)이에요. 오르는 힘이 강하지만 쉬어 갈 수 있어요.", "70 위 체류가 이어지는지, 70 아래로 내려오는지", "70 아래로 내려오면 힘 빠짐으로 보고 수급 약화 경계"
    elif r >= 55:
        what, look, st = "50 위로 오르는 힘이 우세한 구간이에요(과열 전).", "60~70 쪽으로 이어지는지, 50 아래로 밀리는지", "50 위 유지와 거래대금 동반 여부를 보는 조건 점검 구간"
    elif r >= 45:
        what, look, st = "최근 14일 오르는 힘과 내리는 힘의 균형점(50) 부근이에요. 과열도 과매도도 아닌 중립·전환 대기예요.", "50 위 안착 뒤 55~60대로 올라서는지", "50 위에서 거래대금 1.0배 이상이 붙는지 보는 조건 점검 구간"
    elif r >= 30:
        what, look, st = "50 아래로 내리는 힘이 우세한 구간이에요(과매도 전).", "45~50을 되찾는지, 30 쪽으로 더 밀리는지", "50 회복 여부를 보는 조건 점검 구간, 30 쪽으로 밀리면 수급 약화 경계"
    elif r >= 25:
        what, look, st = "과매도 구간(30 이하)이에요. 짧은 기간 많이 빠진 상태예요.", "30 위로 다시 올라오는지(반등 시작)", "30 재돌파 여부를 보는 조건 점검 구간"
    else:
        what, look, st = "강한 과매도(25 이하)예요. 투매가 나온 상태일 수 있어요.", "30 위로 다시 올라오는지, 거래대금이 줄며 바닥을 다지는지", "30 재돌파 여부를 보는 조건 점검 구간"
    if ev:
        look += f", 공시 원문({_md(ev[0]['d'])} {ev[0]['t'][:24]})의 조건·일정·희석 여부"
        st = "공시 원문 확인 전엔 판정 보류(공시 확인 대기), 확인 뒤 " + st
    if tv_ratio is not None and tv_ratio < 1.0 and "거래대금" not in st:
        st += f" (지금 거래대금 {tv_ratio}배라 신호 약함)"
    return {"chip": f"RSI {r:.0f}", "what": what, "look": look, "stance": st}


def obv_guide(ob, tv_ratio, sp_days):
    """OBV 칩(예: 'OBV 평균선 위 18일째') 해석·볼 것·스탠스 방향."""
    side = "위" if ob.get("above") else "아래"
    run, avg = ob.get("run"), ob.get("run_avg")
    cmp_ = (f"과거 평균({avg}일)보다 {'길게' if run > avg else '짧게'} 이어진" if avg is not None and run is not None else "비교할 과거 구간 없이")
    what = f"20일 OBV 평균선 {side} 체류 {run}거래일째로, {cmp_} 수급 {'우위' if ob.get('above') else '약세'} 구간이에요."
    looks = []
    dip = [d for d in sp_days if d["ret"] < 0]
    if ob.get("above") and dip:
        d = dip[0]
        looks.append(f"흔들림({_md(d['d'])} {d['ret']:+.1f}% {d.get('char', d['kind']).split('(')[0]}) 뒤에도 평균선을 지키는지")
    else:
        looks.append("평균선 " + ("사수 여부" if ob.get("above") else "종가 회복 여부"))
    if tv_ratio is not None and tv_ratio < 1.0:
        looks.append(f"RVOL {tv_ratio}배가 1.0배 이상으로 회복되는지")
    if ob.get("above"):
        st = "추세 유지 여부를 보는 조건 점검 구간, 평균선 종가 이탈 시 수급 약화 경계"
    else:
        st = "평균선 종가 회복 전까지 수급 약화 경계"
    return {"chip": f"OBV 평균선 {side} {run}일째", "what": what, "look": ", ".join(looks), "stance": st}


def decision_steps(read, ob, tv_ratio, thin, stance, inv):
    """판단 기준 3단계: (a) 이벤트 우선 (b) 수급 신뢰도 (c) 스탠스 + 무효화 조건."""
    ev = read.get("event") or []
    if ev:
        a = f"최근 공시 {len(ev)}건({_md(ev[0]['d'])} {ev[0]['t'][:24]}) — 원문·정정 내용 확인 전엔 차트 낙관 보류"
    else:
        a = "최근 5거래일 중요 공시·악재 없음 — 차트 판정을 그대로 참고"
    side = "위" if ob.get("above") else "아래"
    if thin:
        q = "유동성 공백(신뢰도 낮음)"
    elif not ob.get("above"):
        q = "수급 약세(평균선 아래)"
    elif tv_ratio is not None and tv_ratio < 1.0:
        q = "약한 동행(확인 필요)"
    else:
        q = "동행(신뢰 가능)"
    b = f"OBV 평균선 {side} {ob.get('run')}일째 + RVOL {tv_ratio if tv_ratio is not None else '-'}배 → {q}"
    c = f"{stance['label']} · 무효화: {inv['line']}"
    return [{"k": "a", "title": "이벤트 우선", "line": a}, {"k": "b", "title": "수급 신뢰도", "line": b},
            {"k": "c", "title": "판단 스탠스", "line": c}]


PHASE_SAY = {  # 음성에서 국면을 부르는 말(이름은 화면과 같고 앞뒤만 이어요)
    "event": "이벤트 드리븐 국면으로, 공시나 뉴스의 영향이 차트보다 큰 때예요",
    "trap": "상승 함정이나 분산을 조심해서 볼 국면이에요",
    "shake": "개미털기나 흔들기로 보이는 국면이에요",
    "trend": "추세 동행이나 매집으로 보이는 국면이에요"}
CHECK_SAY = {
    "chase": "단기 급등 뒤에도 거래량이 이어지는지예요",
    "recover": "직전 고점과 OBV 평균선을 되찾는지예요",
    "hold": "지금 추세가 유지되는지예요"}


def _moved(v):
    return "거의 제자리였어요" if abs(v) < 0.05 else f"{abs(v):.1f}% {'올랐어요' if v > 0 else '내렸어요'}"


def say_phase(read, pos52, ret20, reg, thin, tv_ratio, flags):
    """① 국면·위치를 말하는 문장으로. 경고(레짐 충돌·변동성 극단·유동성 공백·얇은 거래)는 하나도 빠뜨리지 않아요."""
    k = read["k"]
    if k == "thin":
        s = f"지금은 거래대금이 평소의 {tv_ratio}배뿐인 유동성 공백이라, 판정을 낮춰서 봐야 해요."
    elif read.get("caveat"):
        s = f"지금은 약한 동행 국면이에요. 거래대금이 평소의 {tv_ratio}배인 얇은 거래 속에서 나온 흐름이라 확인이 더 필요해요."
    else:
        s = f"지금은 {PHASE_SAY.get(k, read['label'] + ' 국면이에요')}."
    if pos52 is None:
        s += f" 1년 범위에서의 위치는 확인하지 못했고, 최근 20일 동안 {_moved(ret20)}."
    else:
        where = "가장 낮은 쪽에 가까운 " if pos52 <= 20 else "가장 높은 쪽에 가까운 " if pos52 >= 80 else ""
        s += f" 가격은 1년 범위에서 {where}{pos52}% 자리에 있고, 최근 20일 동안 {_moved(ret20)}."
    w = []
    if reg:
        w.append("추세 표시와 최근 움직임이 맞지 않는 레짐 충돌" if "급등이라" not in reg["line"] else "추세보다 단기 과열이 앞서는 레짐 충돌")
    if "HIGH_VOL_EXTREME" in flags:
        w.append("가격이 크게 출렁이는 변동성 극단")
    if w:
        s += f" {'과 '.join(w)}이 나타나서, 단기 급등락에 주의해야 해요."
    if thin and k != "thin":
        s += f" 거래대금도 평소의 {tv_ratio}배뿐인 유동성 공백이라, 이 판정은 신뢰도가 낮아요."
    return s


def say_flow(ob, sp_days, div):
    """② 수급 질을 말하는 문장으로. 숫자는 화면 줄과 같고, 그날그날의 봉 모양 같은 자세한 표시는 화면에만 둬요."""
    run, fl, sp = ob.get("run"), ob.get("flow"), ob.get("spike")
    s = f"거래량 흐름을 보여 주는 OBV는 20일 평균선 {'위' if ob.get('above') else '아래'}에 " + (f"{run}일째 머물러 있어요." if run else "있어요.")
    side = lambda v: "들어온" if v > 0 else "나간"  # noqa: E731

    def days(n):
        D = [_md_say(d["d"]) for d in sp_days[:n]]
        return f"{'가장 많았던 하루' if n == 1 else '많았던 이틀'}, {_and(D)}{'을' if D else ''}" if D else ("가장 많았던 하루를" if n == 1 else "많았던 이틀을")
    if sp in ("flip", "weak") and fl is not None:
        n_, ex = _ex_pick(ob)
        s += f" 최근 20일 거래량은 {side(fl)} 쪽이 전체의 {abs(fl):.1f}%만큼 더 많았는데, 거래량이 {days(n_)} 빼면 "
        if (ex > 0) != (fl > 0):
            s += f"오히려 {side(ex)} 쪽이 {abs(ex):.1f}%만큼 더 많아져요. "
        else:
            s += f"{abs(ex):.1f}%로 {'크게 줄어요' if abs(ex) < abs(fl) else '오히려 커져요'}. "
        s += f"그만큼 {'하루' if n_ == 1 else '이틀'} 동안의 큰 거래에 영향을 많이 받은 흐름이에요."
    elif sp == "steady" and fl is not None:
        s += f" 최근 20일 거래량은 {side(fl)} 쪽이 전체의 {abs(fl):.1f}%만큼 더 많았고, 거래량이 {days(2)} 빼도 같은 방향이라 고르게 이어진 흐름이에요."
    else:
        s += " 최근 20일 동안 들어온 거래와 나간 거래가 비슷해서, 수급 판정은 보류해요."
    if div:
        bear = div.get("kind") == "bear"
        s += f" 가격과 RSI의 꼭지가 서로 엇갈리는 {'약세' if bear else '강세'} 다이버전스도 보여요."
    return s


def _and(D):
    return "과 ".join(D)


def _ex_pick(ob):
    """거래량 상위 하루·이틀을 뺀 값 가운데 말할 것 하나: 방향이 바뀌면 그것, 아니면 차이가 큰 쪽. (며칠, 값)"""
    fl = ob["flow"]
    cand = [(i + 1, e) for i, e in enumerate((ob.get("flow_ex1"), ob.get("flow_ex2"))) if e is not None]
    flips = [c for c in cand if (c[1] > 0) != (fl > 0)]
    return (flips[0] if flips else max(cand, key=lambda c: abs(c[1] - fl))) if cand else (1, fl)


def practical_brief(read, stage, pos52, ret20, reg, thin, tv_ratio, flags, ob, sp_days, div, cond, chk, focus, focus_k,
                    stance=None, inv=None, mix=None):
    """종목별 실전 해석 3문장: ① 국면·위치 ② 수급 질·스파이크 함정 ③ 확인 트리거. 각 {k, title, line, say}."""
    lab = read["label"]
    pos = f"1년 범위 {pos52}% 자리" if pos52 is not None else "1년 범위 위치 미확인"
    extra = []
    if reg:
        extra.append("레짐 충돌(단기 급등락 주의)")
    if "HIGH_VOL_EXTREME" in flags:
        extra.append("변동성 극단")
    if thin and read["k"] != "thin":
        extra.append(f"거래대금 {tv_ratio}배의 유동성 공백(신뢰도 낮음)")
    if read.get("caveat"):
        extra.append(f"거래대금 {tv_ratio}배의 얇은 거래 속 동행(확인 필요)")
    s1 = f"{lab} 국면이에요. {pos}에서 20일 {ret20:+.1f}% 움직였어요."
    if read["k"] == "thin":
        s1 = f"{lab}이라 판정을 낮췄어요(거래대금 {tv_ratio}배). {pos}에서 20일 {ret20:+.1f}% 움직였어요."
    if extra:
        s1 += " " + "·".join(extra) + (_josa(extra[-1], "이 겹쳐요.", "가 겹쳐요.") if len(extra) > 1 else _josa(extra[0], "이 붙어요.", "가 붙어요."))
    side = "위" if ob.get("above") else "아래"
    fl = ob.get("flow")
    s2 = f"OBV는 20일 평균선 {side} {ob.get('run') or '-'}일째, 20일 순유입 {fl:+.1f}%" if fl is not None else f"OBV는 20일 평균선 {side}"
    def _days(n):
        return ", ".join(f"{_md(d['d'])} {d['ret']:+.1f}% {d.get('char', d['kind']).split('(')[0]}" for d in sp_days[:n])
    sp = ob.get("spike")
    if sp in ("flip", "weak") and fl is not None:
        n_, ex = _ex_pick(ob)
        how = "부호가 바뀌어" if (ex > 0) != (fl > 0) else ("크게 줄어" if abs(ex) < abs(fl) else "오히려 커져")
        s2 += f"인데 상위 {n_}일({_days(n_)}) 거래를 빼면 {ex:+.1f}%로 {how} 단발 스파이크 영향이 커요."
    elif sp == "steady":
        s2 += f"이고 거래량 큰 날({_days(2)})을 빼도 같은 방향이라 스파이크 왜곡은 작아요."
    else:
        s2 += "로 들어오고 나간 게 거의 없어 수급 판정은 보류해요."
    if div:
        s2 += f" 가격과 RSI 꼭지도 엇갈려요({'약세' if div.get('kind') == 'bear' else '강세'} 다이버전스)."
    cl = chk["label"]
    s3 = f"{cond['line']}. 핵심 체크: {cl}."
    s3s = f"확인 트리거는 {cond['say']}"
    if read["k"] == "event":  # '이벤트 확인'은 앞 문장과 같은 말이라 되풀이하지 않아요
        s3s = "지금은 차트보다 공시 원문 확인이 먼저예요. " + s3s
    else:
        s3s += f" 핵심 체크는 {CHECK_SAY.get(chk['k'], cl + _josa(cl))}."
    if stance:
        s3s += " " + stance["say"]
    if inv:
        s3s += f" 무효화 조건은 {inv['say']}"
    if focus["n"] == 0:
        note = f" 과거에 RSI가 {'70을 넘은' if focus_k == 'hi' else '30 아래로 내려간'} 사례는 0건이라 통계는 참고용이에요."
        s3s += note
    elif focus["low_sample"]:
        s3s += f" 과거 사례가 {focus['n']}건뿐이라 통계는 참고용이에요."
    return [{"k": "phase", "title": "국면·위치", "line": s1, "say": say_phase(read, pos52, ret20, reg, thin, tv_ratio, flags)},
            {"k": "flow", "title": "수급 질", "line": s2, "say": say_flow(ob, sp_days, div) + (" " + mix["say"] if mix else "")},
            {"k": "trigger", "title": "확인 트리거", "line": s3, "say": s3s}]


def regime_conflict(label, ret20, last, ma60, pos52):
    """추세 배지(상승/하락)와 중기 위치·20일 수익률이 반대면 설명 문자열."""
    if not label or ret20 is None:
        return None
    if label in UP_LABELS and (ret20 <= -10 or last < ma60 * 0.95):
        return {"line": f"배지는 '{label}'인데 20일 {ret20:+.1f}%{', 60일선 아래' if last < ma60 else ''}",
                "say": f"추세 배지는 {label}인데 20일 동안 {ret20:+.1f}% 움직여서 단기 급등락에 주의해야 해요."}
    if label in DOWN_LABELS and (ret20 >= 15 or (ret20 >= 10 and last > ma60)):
        return {"line": f"배지는 '{label}'인데 20일 {ret20:+.1f}%{', 60일선 위' if last > ma60 else ' 급반등'}",
                "say": f"추세 배지는 {label}인데 20일 동안 {ret20:+.1f}% 급반등해서 단기 급등락에 주의해야 해요."}
    if label in UP_LABELS and ret20 >= 30:
        return {"line": f"배지는 '{label}'이지만 20일 {ret20:+.1f}% 급등이라 추세보다 단기 과열 구간",
                "say": f"추세 배지는 {label}이지만 20일 동안 {ret20:+.1f}% 급등해서 단기 급등락에 주의해야 해요."}
    return None


def key_risk(read, reg, thin, tv_ratio, sp_days, ob, div, flags, why, focus):
    """종목별 핵심 리스크 1개 (우선순위: 레짐 충돌 > 유동성 공백 > 스파이크 성격 > 다이버전스 > 변동성 > OBV 지속 과열 > 표본)."""
    fl = ob.get("flow") or 0
    big = [x for x in sp_days if x["big"] and (x["ret"] > 0) == (fl > 0)]   # 순유입 방향을 만든 장대봉
    if reg:
        return {"k": "regime", "line": f"레짐 충돌(단기 급등락 주의): {reg['line']}.", "say": "레짐 충돌이에요. " + reg["say"]}
    if thin and read["k"] != "thin":
        return {"k": "thin", "line": f"유동성 공백: 거래대금 20일 평균의 {tv_ratio}배라 지금 판정의 신뢰도가 낮아요.",
                "say": f"유동성 공백이에요. 거래대금이 평소의 {tv_ratio}배라 판정 신뢰도가 낮아요."}
    if big or _spike(ob):
        s_ = ", ".join(f"{_md(x['d'])} {x['ret']:+.1f}% {x['kind']}" for x in sp_days)
        one = "단발 장대봉" if big else "몇몇 날"
        return {"k": "spike", "line": f"거래량 상위일 성격: {s_}. 순유입이 {one}에 기대요.",
                "say": "거래량 큰 날이 " + ", ".join(_md_say(x["d"]) + " " + x["kind"] for x in sp_days) + "이라 순유입이 그날에 기대고 있어요."}
    if div:
        k = "약세" if div["kind"] == "bear" else "강세"
        return {"k": "div", "line": f"{k} 다이버전스: 가격 {div['p1']:,g}→{div['p2']:,g}, RSI {div['r1']}→{div['r2']}.",
                "say": f"가격과 RSI의 {k} 다이버전스예요."}
    if "HIGH_VOL_EXTREME" in flags:
        return {"k": "vol", "line": f"변동성 극단: {why['HIGH_VOL_EXTREME']}.", "say": "변동성 극단 경고예요. 하루 흔들림이 평소보다 크게 커졌어요."}
    if (ob.get("run_pctile") or 0) >= 90:
        return {"k": "run", "line": f"OBV 평균선 {'위' if ob['above'] else '아래'} {ob['run']}일째로 과거의 {ob['run_pctile']}% 자리(지속 과열).",
                "say": "OBV 한쪽 흐름이 과거보다 오래 이어져 꺾일 때를 봐야 해요."}
    return {"k": "sample", "line": f"뚜렷한 리스크 신호는 없고, 과거 통계는 n={focus['n']}{'(참고용)' if focus['low_sample'] else ''}이에요.",
            "say": "뚜렷한 리스크 신호는 없어요."}


def check_condition(read, ob, div, tv_ratio, sp_days, rows, ma20, typ):
    """구체적 무효화·확인 조건 1개 (숫자 포함)."""
    k = read["k"]
    tvs = [r[1] * r[2] for r in rows[-21:-1]]
    avg_tv = sum(tvs) / len(tvs) if tvs else None
    if k == "event":
        ev = read.get("event") or []
        if ev:
            return {"line": f"공시 원문 확인: {_md(ev[0]['d'])} {ev[0]['t'][:30]} (차트 판정은 그 뒤)", "say": f"{_md_say(ev[0]['d'])}에 나온 {disc_info(ev[0]['t'])[0]} 공시의 원문을 확인하는 거예요."}
        return {"line": f"거래대금이 {tv_ratio}배로 뛴 이유(공시·뉴스) 확인, 다음 날도 1.0배 이상이면 이벤트 지속",
                "say": "거래대금이 갑자기 늘어난 이유를 확인하는 거예요."}
    if k == "thin":
        return {"line": f"거래대금 1.0배(20일 평균 {_money(avg_tv, typ)}) 회복 전까지 판정 보류", "say": "거래대금이 20일 평균만큼 회복되는지예요."}
    if k == "trap":
        rd = read.get("days") or []
        big = sorted([x for x in sp_days if x["big"] and x["ret"] > 0], key=lambda x: x["d"] not in rd)
        if big:
            x = big[0]
            return {"line": f"{_md(x['d'])} 장대양봉 저가 {x['low']:,g} 유지 여부 (깨지면 단발 거래 확인)",
                    "say": f"{_md_say(x['d'])} 장대양봉의 저가를 지키는지예요."}
        if div and div["kind"] == "bear":
            return {"line": f"전고점 {div['p2']:,g} 돌파와 RSI {div['r1']} 이상 회복 시 다이버전스 해소",
                    "say": "전고점을 넘으면서 RSI도 예전 고점을 회복하는지예요."}
        return {"line": f"OBV 20일 평균선 {'이탈' if ob.get('above') else '복귀'} 여부 (지금 {'위' if ob.get('above') else '아래'} {ob.get('run')}일째)",
                "say": f"OBV가 20일 평균선 {'아래로 내려가는지' if ob.get('above') else '위로 돌아오는지'}예요."}
    if k == "shake":
        lo = read.get("low") or {}
        return {"line": f"{_md(lo.get('d', '0000-00-00'))} 저점 {lo.get('low', 0):,g} 재이탈 시 흔들기 판정 무효", "say": "그 저점을 다시 깨지 않는지예요."}
    # trend (동행·탐색)
    if "탐색" in read.get("line", ""):
        return {"line": f"20일선 {ma20:,.4g} {'지지' if rows[-1][1] >= ma20 else '회복'} 여부로 방향 확인",
                "say": f"20일선을 {'지키는지' if rows[-1][1] >= ma20 else '되찾는지'}예요."}
    if ob.get("above"):
        return {"line": f"OBV 20일 평균선 이탈 시 동행 판정 무효 (지금 위 {ob.get('run')}일째)", "say": "OBV가 20일 평균선 아래로 내려가지 않는지예요."}
    return {"line": f"OBV 20일 평균선 복귀 전까지 하락 동행 (지금 아래 {ob.get('run')}일째)", "say": "OBV가 20일 평균선 위로 돌아오는지예요."}


def analyze(rows, typ="kr", pos52=None, as_of_url=None, partial=False, catalyst=None, trend_label=None):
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
              "sample": {"n": focus["n"], "of": "70 위 진입" if focus_k == "hi" else "30 아래 진입", "ok": not focus["low_sample"],
                         "label": f"n={focus['n']}" + ("(참고용)" if focus["low_sample"] else "")}}
    thin = tv_ratio is not None and tv_ratio < THIN_TV
    read = phase_state(rows, v, ob, div, tv_ratio, ret20, pos52, catalyst, typ)
    read["thin"] = thin
    ma20, ma60 = sum(v[-20:]) / 20, sum(v[-60:]) / 60
    # ① 저유동성 하향: 거래대금 0.5배 미만이면 '동행' 판정을 '유동성 공백'으로 낮춤
    if thin and read["k"] == "trend":
        read = {"k": "thin", "label": FLAG_WORDS["LOW_LIQUIDITY"], "thin": True, "was": read["line"],
                "line": f"거래대금이 20일 평균의 {tv_ratio}배라 동행 판정을 낮췄어요. (원래 판독: {read['line']})",
                "say": f"한 줄 판독은 유동성 공백이에요. 거래대금이 평소의 {tv_ratio}배라 신호를 믿기 어려워요."}
    # ①-2 얇은 거래 단서: 0.5~1.0배 동행은 라벨은 두되 '얇은 거래 속 동행(확인 필요)' 단서를 붙임
    if read["k"] == "trend" and tv_ratio is not None and tv_ratio < 1.0 and not thin:
        read["caveat"] = f"얇은 거래 속 동행(확인 필요) · 거래대금 {tv_ratio}배"
        read["caveat_say"] = f"다만 거래대금이 평소의 {tv_ratio}배라 얇은 거래 속 동행이어서 확인이 필요해요."
        read["was_label"] = read["label"]
        read["label"] = "약한 동행(확인 필요)"
    if thin:
        flags.append("LOW_LIQUIDITY")
        why["LOW_LIQUIDITY"] = f"거래대금 20일 평균의 {tv_ratio}배"
    # ② 스파이크 성격: 상위 거래량 날의 방향·장대봉 여부
    sp_days = spike_days(rows, ob.get("top_days") or [], vr.get("vol20"))
    # ③ 레짐 충돌: 추세 배지와 중기 위치·수익률이 반대
    reg = regime_conflict(trend_label, ret20, v[-1], ma60, pos52)
    if reg:
        flags.append("REGIME_CONFLICT")
        why["REGIME_CONFLICT"] = reg["line"]
    stage = STAGE.get(read["k"], "")
    if read["k"] == "trend" and "탐색" in read["line"]:
        stage = "탐색"
    elif read.get("caveat"):
        stage = "약한 동행"
    risk = key_risk(read, reg, thin, tv_ratio, sp_days, ob, div, flags, why, focus)
    cond = check_condition(read, ob, div, tv_ratio, sp_days, rows, ma20, typ)
    trig = {"line": cond["line"], "say": cond["say"]}
    chk = check_slot(read, reg, ret20, ob, div, thin)
    panels = {
        "momentum": {"rsi": _r1(r), "zone": zone, "ret20": _r1(ret20), "pos52": pos52, "tv_ratio": tv_ratio, "trend_label": trend_label},
        "flow": {"above": ob["above"], "run": ob["run"], "run_avg": ob["run_avg"], "run_pctile": ob["run_pctile"],
                 "flow": ob["flow"], "flow_ex1": ob["flow_ex1"], "flow_ex2": ob["flow_ex2"], "spike": ob["spike"], "top_days": ob["top_days"],
                 "spike_days": sp_days},
    }
    mix = trend_obv_mix(trend_label, ob)
    stance = stance_of(read, reg, thin, div, ob, mix, ret20, tv_ratio)
    inv = invalidation(read, ob, sp_days, rows, typ)
    guides = {"rsi": rsi_guide(r, read, tv_ratio), "obv": obv_guide(ob, tv_ratio, sp_days)}
    steps = decision_steps(read, ob, tv_ratio, thin, stance, inv)
    brief = practical_brief(read, stage, pos52, ret20, reg, thin, tv_ratio, flags, ob, sp_days, div, cond, chk, focus, focus_k,
                            stance, inv, mix)
    # 음성: 실전 해석 3문장만(국면·위치 → 수급 질·스파이크 함정 → 확인 트리거). 용어 설명은 읽지 않음.
    tts = [b["say"] for b in brief]
    return {"read": read, "brief": brief, "guides": guides, "steps": steps, "stance": stance, "invalid": inv, "mix": mix, "stage": stage, "risk": risk, "check": chk, "trigger": trig, "regime": reg, "spike_days": sp_days,
            "panels": panels, "catalyst": catalyst or {},
            "flags": flags, "flag_why": why, "badges": badges, "items": items, "tts": tts,
            "rsi": _r1(r), "zone": zone, "div": div, "zone_runs": zr, "events": {"hi": ev_hi, "lo": ev_lo},
            "obv": ob, "vol": vr, "ret20": _r1(ret20), "tv_ratio": tv_ratio, "min_n": MIN_N,
            "as_of_timestamp": dates[-1], "max_age_hours": 24 if typ == "coin" else 72, "source_tier": "aggregator_api",
            "source_url": as_of_url, "rows_used": len(rows)}
