"""📈 내패턴_챠트 (2026-12-31 사용자 요청) — 무료, AI 없음

사용자가 그린 차트 패턴을 두 단계로 나눠 봐요. 사라는 말이 아니라 직접 살펴볼 까닭이 모였다는 표시예요.
  1차 rounding_watch         '라운딩 안착형태'. 미리 알아두고 지켜보는 단계라 '매수 검토해 볼 만함'을 붙이지 않아요
  2차 ma120_touch_ma60_hold  1차 다음 날부터 120일선에 닿고, 60일선 가까이 눌렸다가 지켰고, 일·주·월봉이 모두 정배열
  해제 invalidated           60일선 아래 마감, 하루 급락, 새 위험 공시·고위험 정정, 신용 경고(바로 해제)
  만료 expired               정한 기간 안에 다음 단계로 이어지지 않음

  python collector/mypattern.py --build    docs/my_pattern.json (perf.yml 하루 한 번, data 브랜치)
  python collector/mypattern.py --check    규칙·자료 검사
  python collector/mypattern.py --example  설명 그림의 예시 흐름을 다시 만들어요(기준 숫자를 바꾼 뒤, main 에 커밋)

기준 숫자와 이름은 docs/data/chart_pattern_rules.json 한 곳에만 있어요. 그 안의 reference_examples 는 상세 창의 참고 그림일 뿐이라
판정에 쓰지 않아요(rules_of 가 아예 버려요). 일봉을 처음부터 하루씩 되짚어 상태를 정하므로 몇 번을 돌려도 같은 답이에요.
되짚기는 최근 REPLAY 거래일만 해요. 그 앞의 상태는 지난번에 적어 둔 carry 를 이어받고, 없으면 prior_state 를 unknown 으로 남겨요.
네이버 일봉은 액면분할을 반영한 값이에요(2026-12-31 에코프로·엔비디아로 확인). 종목마다 확인하지는 못하므로 하루에 gap% 이상 뛴 곳은 보류해요.
못 받거나 모자란 값은 짐작하지 않고 '데이터 부족/보류'로 둬요. stops(이벤트·신용)와 log 의 지난 줄은 고치지 않아요.
"""
import hashlib
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
from trigger import krx_of  # noqa: E402
D = ROOT / "docs"
OUT = D / "my_pattern.json"
RULES = D / "data" / "chart_pattern_rules.json"
EXAMPLE = D / "data" / "chart_pattern_example.json"
KST = timezone(timedelta(hours=9))
STAGES = ("none", "rounding_watch", "ma120_touch_ma60_hold", "invalidated", "expired")
LIVE = STAGES[1:3]
HOLD = "데이터 부족/보류"
DAYS = 1150      # 월봉 12개월 평균까지 셈하려면 넉넉히 세 해치
REPLAY = 260     # 하루씩 되짚는 거래일 수
SPAN = 250       # 이 거래일 안에 조정 여부를 모르는 값 뜀이 있으면 2차로 올리지 않아요(월봉 12개월 평균 길이)
VER = 2          # 판정하는 식을 바꾸면 올려요. 옛 식으로 적은 carry 를 이어받지 않게 해요
CHART = 130
STALE = 10       # 마지막 일봉이 이보다 오래되면(거래정지 등) 판정하지 않아요


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if d is None else d


def rules_of(j=None):
    """판정에 쓰는 숫자만. 참고 차트(reference_examples)는 여기서 버려져요"""
    return dict((j or load(RULES))["rules"])


def sig_of(R):
    return hashlib.sha256(json.dumps([VER, R], sort_keys=True).encode()).hexdigest()[:10]


def src(asof, url, hours=96):
    return {"as_of_timestamp": asof, "max_age_hours": hours, "source_tier": "aggregator_api", "source_url": url}


# ---------------------------------------------------------------- 셈
def mas(v, n):
    """이동평균 목록. 날수가 모자란 앞쪽은 None"""
    out, s = [], 0.0
    for i, x in enumerate(v):
        s += x
        if i >= n:
            s -= v[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def order(v):
    """짧은 평균이 긴 평균보다 차례로 위인지. 하나라도 없으면 None(모름)"""
    return None if any(x is None for x in v) else all(a > b for a, b in zip(v, v[1:]))


def bars(rows, kind):
    """날마다 그날까지의 주봉·월봉 종가를 만들 때 쓰는 묶음 이름"""
    if kind == "month":
        return [r[0][:7] for r in rows]
    return ["%d-%02d" % date.fromisoformat(r[0]).isocalendar()[:2] for r in rows]


def tf_order(keys, close, i, spans):
    """i 번째 날까지의 주봉(월봉) 정배열. 진행 중인 주·달은 그날 종가로 봐요. 첫 묶음은 잘렸을 수 있어 세지 않아요"""
    c, j = [], i
    while j >= 0 and len(c) < spans[-1]:
        c.append(close[j])
        k = keys[j]
        while j >= 0 and keys[j] == k:
            j -= 1
        if j < 0:
            c.pop()
    return order([sum(c[:n]) / n if len(c) >= n else None for n in spans])


def bowl(v):
    """종가에 이차곡선을 맞춰 (설명력, 바닥 자리 0~1, 위로 휘었는지)"""
    n = len(v)
    x = [2 * i / (n - 1) - 1 for i in range(n)]
    s2, s4 = sum(a * a for a in x), sum(a ** 4 for a in x)
    sy, sxy, sx2y = sum(v), sum(a * b for a, b in zip(x, v)), sum(a * a * b for a, b in zip(x, v))
    b = sxy / s2
    a = (n * sx2y - s2 * sy) / (n * s4 - s2 * s2)
    c = (sy - a * s2) / n
    m = sy / n
    tot = sum((y - m) ** 2 for y in v)
    if a <= 0 or not tot:
        return 0.0, None, False
    res = sum((y - (a * t * t + b * t + c)) ** 2 for t, y in zip(x, v))
    return 1 - res / tot, (-b / (2 * a) + 1) / 2, True


def dwell(v, zone):
    """바닥에 머문 비율: 높이의 아래쪽 zone% 안에 든 날의 비율. 높이와 상관없이 뾰족한 V자는 약 0.20, 둥근 포물선은 약 0.45"""
    lo, hi = min(v), max(v)
    return sum(x <= lo + (hi - lo) * zone / 100 for x in v) / len(v)


def gap_days(v, gap):
    """하루에 gap% 이상 내리거나 그만큼을 되돌리게 오른 날. 액면분할·병합이 조정되지 않은 값인지 가릴 수 없어요"""
    k = 1 - gap / 100
    return [i for i in range(1, len(v)) if not k < v[i] / v[i - 1] < 1 / k]


def pulled(rows, M, it, i, R):
    """터치 다음 날부터 i 까지 60일선 가까이 눌렸다가 지킨 날. (자리 또는 None, 저가를 몰라 가릴 수 없는지)
    눌림: 터치 뒤 가장 높은 종가보다 pull% 이상 내려온 저가가 60일선의 -band% ~ +near% 안. 종가가 60일선 아래면 이미 해제돼요"""
    pk, unk = rows[it][1], False
    for k in range(it + 1, i + 1):
        lo = (rows[k] + [None] * 5)[4]
        unk |= not lo
        x, m = lo or rows[k][1], M[60][k]
        if m * (1 - R["band"] / 100) <= x <= m * (1 + R["near"] / 100) and x <= pk * (1 - R["pull"] / 100):
            return k, False
        pk = max(pk, rows[k][1])
    return None, unk


def rounding(v, M, i, R):
    """i 번째 날에 1차 모양인지. 맞으면 까닭(숫자), 아니면 None"""
    if i < R["look"] or any(M[n][i] is None for n in (20, 60, 120)):
        return None
    if not (v[i] >= M[60][i] and v[i] <= M[120][i] * (1 + R["far120"] / 100)):
        return None
    if any(v[k] < max(M[20][k], M[60][k]) for k in range(i - R["settle"] + 1, i + 1)) or M[20][i] <= M[20][i - 5]:
        return None
    a = i - R["look"] + 1
    lo = min(range(a, i + 1), key=lambda k: v[k])
    ago = i - lo
    if not R["low_min"] <= ago <= R["low_max"]:
        return None
    hi = max(v[a:lo + 1])
    drop = (1 - v[lo] / hi) * 100
    if drop < R["drop"]:
        return None
    w = v[max(a, lo - ago):i + 1]
    fit, at, up = bowl(w)
    if not up or fit < R["fit"] or not R["vertex"][0] <= at <= R["vertex"][1]:
        return None
    flat = dwell(M[5][max(a, lo - ago):i + 1], R["flat_zone"])      # 하루짜리 튀는 값에 흔들리지 않게 5일 평균으로 재요
    if flat < R["flat"]:
        return None
    return {"flat": round(flat, 2), "low": v[lo], "low_at": lo, "drop": round(drop, 1), "rise": round((v[i] / v[lo] - 1) * 100, 1), "fit": round(fit, 2)}


def touched(rows, M, i, R):
    """그날 값의 범위가 120일선에 닿았는지. 고가·저가가 없으면 종가가 선을 넘나든 때만"""
    m, c = M[120][i], rows[i][1]
    hi, lo = (rows[i] + [None] * 5)[3:5]
    b = R["touch"] / 100
    if hi and lo:
        return lo <= m * (1 + b) and hi >= m * (1 - b)
    p = rows[i - 1][1]
    return abs(c / m - 1) <= b or (p - M[120][i - 1]) * (c - m) < 0


KEYS = ("alert_stage", "stage1_triggered_at", "stage2_triggered_at", "touched_at", "pulled_at", "ended_at", "invalidation_reason", "secondary_reasons", "invalidation_note")
NM = {"day": "일봉", "week": "주봉", "month": "월봉"}


def run(rows, R, stops=(), unknown=(), prior=None):
    """일봉을 하루씩 되짚어 지금 상태를 정해요. stops: [{d, reason, why}] 이벤트·신용으로 바로 해제할 날.
    unknown 은 오늘 확인하지 못한 것(credit·event)이고, 마지막 날의 2차 승격을 미루고 2차 표시도 보류로 둬요.
    prior 는 지난번 결과의 carry 예요. 되짚기 시작점이 날마다 하루씩 밀려도 그 앞의 상태와 쉬는 기간을 잊지 않게 해요"""
    S = {**dict.fromkeys(KEYS[:-1]), "alert_stage": "none", "secondary_reasons": []}
    if len(rows) < R["look"] + 6:
        return {**S, "resolved": False, "hold": HOLD, "need": f"일봉이 {len(rows)}일치뿐이라 120일선으로 판정할 수 없어요."}
    v, ix = [r[1] for r in rows], {r[0]: i for i, r in enumerate(rows)}
    M = {n: mas(v, n) for n in R["ma"]}
    W, Mo = bars(rows, "week"), bars(rows, "month")
    G = gap_days(v, R["gap"])
    jump = lambda i, n: next((k for k in reversed(G) if i - n < k <= i), None)  # noqa: E731
    must = ("day", "week") if R["month_mode"] == "soft_ref" else ("day", "week", "month")
    cut = {}
    for s in stops:
        cut.setdefault(s["d"], []).append(s)
    al = lambda i: {"day": order([M[n][i] for n in R["ma"]]), "week": tf_order(W, v, i, R["week"]), "month": tf_order(Mo, v, i, R["month"])}  # noqa: E731
    last = len(rows) - 1
    head = last - REPLAY
    st, x, past, begin, carry, how = dict(S), None, None, max(R["look"], head), None, "full" if head <= R["look"] else "unknown"
    p = prior or {}
    if head > R["look"] and p.get("sig") == sig_of(R) and R["look"] <= ix.get(p.get("d"), 0) <= head and abs(v[ix[p["d"]]] / p["px"] - 1) <= .005:
        st, x, past, begin, how = {**S, **p["st"]}, p["round"], ix.get(p["past"]), ix[p["d"]] + 1, "carried"
        carry = p if begin > head else None
    i1, i2, it, end = (ix.get(st[k]) for k in KEYS[1:4] + ("ended_at",))

    def blocks(i):
        """2차를 막고 있는 조건의 이름들. 뒤에 ? 가 붙으면 자료가 없어 모르는 것"""
        if it is None:
            B = ["touch"]
        else:
            k, unk = pulled(rows, M, it, i, R)
            B = (["hold"] if i - it < R["hold"] else []) + ([] if k is not None else ["pull?" if unk else "pull"])
        a = al(i)
        return B + [k if a[k] is False else k + "?" for k in must if not a[k]] + (["adj?"] if jump(i, SPAN) is not None else [])
    for i in range(begin, last + 1):
        d = rows[i][0]
        if st["alert_stage"] in LIVE:
            # 하루 급락을 60일선 이탈보다 먼저 봐요. 겹치면 나머지 사유도 남겨 공시·기사 확인 안내가 빠지지 않게 해요
            why = [("price_shock", None)] if (v[i] / v[i - 1] - 1) * 100 <= -R["shock"] else []
            why += [("ma60_close_break", None)] if v[i] < M[60][i] else []
            why += [(z["reason"], z.get("why")) for z in cut.get(d, [])]
            done = "invalidated" if why else None
            if not why and st["alert_stage"] == LIVE[1]:
                done = "expired" if i - i2 >= R["window2"] else None
            elif not why:
                if it is None and i > i1 and touched(rows, M, i, R):
                    it = i
                    st["touched_at"] = d
                B = blocks(i)
                if not B and unknown and i == last:
                    pass      # 오늘 자료만 모르는 것이라 올리지도, 기간 만료로 끝내지도 않아요
                elif not B:
                    st.update(alert_stage=LIVE[1], stage2_triggered_at=d, pulled_at=rows[pulled(rows, M, it, i, R)[0]][0])
                    i2 = i
                elif i - i1 >= R["window1"]:
                    done = "expired"
            if done:
                st.update(alert_stage=done, ended_at=d, invalidation_reason=why[0][0] if why else None, secondary_reasons=list(dict.fromkeys(q for q, _ in why[1:] if q != why[0][0])))
                if any(t for _, t in why):
                    st["invalidation_note"] = " ".join(t for _, t in why if t)
                end = past = i
        elif d not in cut and (past is None or i - past >= R["cooldown"]):
            z = rounding(v, M, i, R) if jump(i, R["look"]) is None else None
            if z:
                st = {**S, "alert_stage": LIVE[0], "stage1_triggered_at": d}
                x, i1, i2, it, end = {**z, "low_at": rows[z["low_at"]][0]}, i, None, None, None
            elif end is not None and i - end >= R["show"]:
                st, x, end = dict(S), None, None
        if i == head:
            carry = {"d": d, "px": v[i], "sig": sig_of(R), "st": dict(st), "round": x, "past": rows[past][0] if past is not None else None}
    A, g = al(last), jump(last, SPAN)
    out = {**st, "resolved": all(A[k] is not None for k in must), "align": A, "px": v[last], "px_d": rows[last][0], "ma": {str(n): round(M[n][last], 2) for n in R["ma"]},
           "prior_state": how, "price_adjusted": "no_gap" if g is None else "unverified"}
    if carry:
        out["carry"] = carry
    jw = f"{rows[g][0]}에 값이 하루 {(v[g] / v[g - 1] - 1) * 100:+.0f}% 뛰었어요. 액면분할 같은 조정이 빠진 값인지 확인하지 못해 판단을 미뤘어요." if g is not None else ""
    uw = f"오늘의 {'·'.join({'credit': '신용', 'event': '공시'}[u] for u in unknown)} 자료를 확인하지 못해" if unknown else ""
    if x:
        out["round"] = x
    if st["alert_stage"] in LIVE:
        k, w = (i1, R["window1"]) if i2 is None else (i2, R["window2"])
        out["left"] = max(0, w - (last - k))
    if st["alert_stage"] == LIVE[0]:
        B = blocks(last)
        out["blocked_by"] = B + [u + "?" for u in unknown]
        out["month_bottleneck"] = [b.rstrip("?") for b in B] == ["month"]
        no, unk = [NM[k] for k in must if k in B], [NM[k] for k in must if k + "?" in B]
        need = ["1차 다음 날부터 주가가 120일선에 닿아야 해요."] if "touch" in B else []
        if "hold" in B:
            need.append(f"120일선에 닿은 뒤 {R['hold']}거래일 이상 종가가 60일선을 지켜야 해요.")
        if "pull" in B:
            need.append("60일선 가까이 눌렸다가 지킨 날이 아직 없어요.")
        if no:
            need.append(f"{'·'.join(no)}이 아직 정배열이 아니에요.")
        if "pull?" in B:
            need.append("일봉의 저가가 빠져 60일선까지 눌렸는지 판단을 미뤘어요.")
        if unk:
            need.append(f"{'·'.join(unk)} 자료가 모자라 정배열인지 판단을 미뤘어요.")
        if "adj?" in B:
            need.append(jw)
        if unknown and not B:
            need.append(uw + " 2차 판단을 미뤘어요.")
        if any(b.endswith("?") for b in B) or (unknown and not B):
            out["hold"] = HOLD
        out["need"] = " ".join(need)
    elif st["alert_stage"] == LIVE[1] and (unknown or g is not None):
        out.update(hold=HOLD, need=" ".join(z for z in (jw, uw and uw + " 검토 표시를 잠시 껐어요.") if z))
    elif st["alert_stage"] == "none" and jump(last, R["look"]) is not None:
        out.update(hold=HOLD, need=jw)
    if st["alert_stage"] in LIVE or end is not None and last - end <= R["cooldown"]:      # 오래전에 끝난 신호는 그림 자료를 줄여요
        a, dg = max(119, last - CHART + 1), 0 if v[last] >= 1000 else 2
        out["chart"] = [[rows[i][0], v[i], *(round(M[n][i], dg) for n in R["ma"])] for i in range(a, last + 1)]
    return out


# ---------------------------------------------------------------- 설명 그림
# 지어낸 주가예요(100에서 시작). [거래일, 값] 사이를 부드럽게 이어요. 단계 날짜는 손으로 찍지 않고 run 이 정한 날을 그대로 써요
SHAPES = {
    "main": [[0, 100], [40, 80], [85, 101], [100, 93], [125, 135], [150, 141]],
    "invalidated": [[0, 100], [40, 80], [85, 101], [112, 84]],
    "expired": [[0, 100], [40, 80], [85, 99], [105, 96], [130, 98]],
    "vshape": [[0, 100], [30, 75], [60, 99], [75, 101]],      # 곧게 내렸다 곧게 오른 V자. 1차로 잡히면 안 돼요
}


def example(R=None):
    R, pre, show = R or rules_of(), 300, 50
    days = [x.isoformat() for x in (date(2024, 1, 1) + timedelta(days=i) for i in range(900)) if x.weekday() < 5]
    out = {}
    for name, K in SHAPES.items():
        v = [100.0] * pre
        for (a, p), (b, q) in zip(K, K[1:]):
            v += [p + (q - p) * ((i - a) / (b - a) if name == "vshape" else (1 - math.cos(math.pi * (i - a) / (b - a))) / 2) for i in range(a, b)]
        v = [round(c + .5 * math.sin(i / 3), 2) for i, c in enumerate(v + [K[-1][1]])]
        S = run([[d, c, 1, c * 1.004, c * .996, None] for d, c in zip(days, v)], R)
        M = {n: mas(v, n) for n in R["ma"]}
        at = lambda d: days.index(d) - pre + show if d else None      # noqa: E731,B023
        lo = min(range(pre, pre + 60), key=lambda i: v[i])
        m = {"high": max(range(lo - 60, lo), key=lambda i: v[i]) - pre + show, "low": lo - pre + show, "stage1": at(S["stage1_triggered_at"]), "touch": at(S["touched_at"]), "stage2": at(S["stage2_triggered_at"]), "end": at(S["ended_at"])}
        if m["stage2"]:       # 터치한 뒤 종가가 60일선에 가장 가까웠던 날
            m["hold"] = min(range(m["touch"] + 1, m["stage2"]), key=lambda i: v[i + pre - show] / M[60][i + pre - show])
        out[name] = {"stage": S["alert_stage"], "reason": S["invalidation_reason"], "marks": m,
                     "rows": [[round(x, 1) for x in (v[i], *(M[n][i] for n in R["ma"]))] for i in range(pre - show, len(v))]}
    return {"note": "설명하려고 지어낸 흐름이에요. 실제 종목이 아니에요.", "paths": out}


# ---------------------------------------------------------------- 이벤트·신용
def credit(ev, now):
    """(상태, 까닭). 경고면 바로 해제, 자료가 없거나 오래됐으면 확인 못 함"""
    L = [r for r in (ev.get("phase") or {}).get("rows") or [] if r.get("layer") == "credit"]
    if not L:
        return "unknown", "신용 자료를 받지 못했어요."
    bad = [r for r in L if r.get("st") == "경고"]
    if bad:
        return "warn", f"{bad[0]['name']} {bad[0].get('vt') or ''}".strip()
    if any(not r.get("resolved") or (now - datetime.fromisoformat(r["as_of_timestamp"])).total_seconds() / 3600 > r["max_age_hours"] + 72 for r in L):
        return "unknown", "신용 자료가 오래됐거나 빠졌어요."
    return "ok", None


def risks(code, trg, am, krx=()):
    """지금 붙어 있는 위험 공시·고위험 정정·최근 거래소 시장조치. 지난번에 없던 것이 생기면 이벤트로 봐요"""
    L = [b for b in (trg or {}).get("block") or [] if b.startswith("위험 공시")]
    return L + list(krx) + [f"고위험 정정: {x['d']} {x['t']}" for x in (am.get(code) or {}).get("alerts") or [] if x.get("grade") == "high"]


def event_ok(code, trg, am, now):
    """공시 자료를 확인했는지. 파일이 없거나 묵었거나 그 종목의 공시 조회가 보류면 모르는 것이에요"""
    for j in (trg, am):
        t = (j or {}).get("updated")
        if not t or (now - datetime.fromisoformat(t)).total_seconds() / 3600 > 96:
            return False
    return ((am.get("items") or {}).get(code) or {}).get("status") == "확인"


# ---------------------------------------------------------------- 수집
def universe():
    import ownership  # noqa: PLC0415
    kr, us, tags = ownership.universe()
    w = {x["id"].split(".")[0] if x["type"] == "us" else x["id"] for x in load(D / "watch_list.json").get("current") or [] if x["type"] != "coin"}
    out, ko = {}, {}
    for f in ("discover.json", "review.json", "trigger.json"):      # 미국 회사의 한글 이름
        j = load(D / f)
        T = j.get("items") or []
        for x in (list(T.values()) if isinstance(T, dict) else T) + (j.get("passed") or []) + (j.get("watch") or []):
            if isinstance(x, dict) and x.get("code"):
                ko.setdefault(f"{x['mk']}:{x['code']}", x.get("name_kr") or (x["name"] if f == "trigger.json" else None))
    for mk, L in (("kr", kr), ("us", us)):
        for c, n in L.items():
            only = tags[c] <= {"감시"}      # 누군가의 감시 목록에만 있는 종목은 그 사람 화면에서만 보이게 표시해요
            out[f"{mk}:{c}"] = {"id": f"{mk}:{c}", "mk": mk, "code": c, "name": ko.get(f"{mk}:{c}") or n, **({"watch_only": True} if only and c in w else {})}
    return out


def fetch(U, now):
    import watch as W  # noqa: PLC0415
    ny = now - timedelta(hours=14)
    live = {"kr": now.date().isoformat() if (now.hour, now.minute) < (15, 40) else None, "us": ny.date().isoformat() if ny.hour < 17 else None}

    def one(x):
        why, ok = "일봉 응답 없음", False
        for t in [x["code"]] if x["mk"] == "kr" else [x["code"] + s for s in (".O", "", ".N", ".K")]:
            try:
                rows = W.naver_day(f"{'domestic' if x['mk'] == 'kr' else 'foreign'}/item/{t}", DAYS)
                ok = True
            except Exception as e:  # noqa: BLE001
                why = why if ok else str(e)[:80]
                continue
            if rows:
                return x["id"], [r for r in rows if r[0] != live[x["mk"]]], t, None
        return x["id"], None, None, why
    with ThreadPoolExecutor(4) as ex:
        return {i: (r, t, w) for i, r, t, w in ex.map(one, U.values())}


def build(got=None, now=None, U=None, old=None, ev=None, trg=None, am=None):
    now = now or datetime.now(KST)
    J, R = load(RULES), rules_of()
    old = load(OUT) if old is None else old
    U = U or universe()
    got = fetch(U, now) if got is None else got
    if sum(bool(g[0]) for g in got.values()) < len(U) / 2:
        raise SystemExit("일봉을 절반도 못 받아 지난 결과를 그대로 둬요")
    files = trg is None and am is None      # 시험에서 건네준 값은 확인한 것으로 봐요
    TJ, AJ = (load(D / "trigger.json"), load(D / "amend.json")) if files else ({"items": trg or {}}, {"items": am or {}})
    trg, am = TJ.get("items") or {}, AJ.get("items") or {}
    KX = load(D / "krx.json") if files else {}     # 거래소가 보름 안에 새로 낸 무거운 조치(거래정지·상장폐지 심사 등)도 위험 공시로 봐요 (2026-12-31)
    cr, cwhy = credit(load(D / "events.json") if ev is None else ev, now)
    t = now.isoformat(timespec="seconds")
    stops, seen, items, miss = list(old.get("stops") or []), dict(old.get("seen") or {}), {}, []
    was, log = old.get("items") or {}, list(old.get("log") or [])
    sig = sig_of(R)
    for i, x in U.items():
        rows, tick, why = got.get(i) or (None, None, "일봉 응답 없음")
        if rows and (now.date() - date.fromisoformat(rows[-1][0])).days > STALE:
            rows, why = None, f"마지막 일봉이 {rows[-1][0]}이에요(거래정지 등)"
        if not rows:
            miss.append({"id": i, "name": x["name"], "status": "보류", "reason": why})
            if i in was:       # 못 받은 날은 지난 상태와 지난 날짜를 그대로 두고 보류로 적어요
                items[i] = {**was[i], "held": True, "hold": HOLD, "resolved": False}
            else:
                items[i] = {**x, **run([], R), "need": "일봉을 받지 못해 판단을 미뤘어요."}
            continue
        d, now_r = rows[-1][0], risks(x["code"], trg.get(i), am, krx_of(KX, x["code"], now, 15) if x["mk"] == "kr" else ())
        sure = not files or event_ok(x["code"], TJ, AJ, now)
        new = [z for z in now_r if z not in seen[i]] if i in seen else []
        if sure or i in seen:      # 자료를 못 받은 날 비워 두면 다음 날 옛 공시가 새 이벤트로 보여요
            seen[i] = now_r if sure else seen[i] + new
        if new:
            stops.append({"id": i, "d": d, "reason": "event_risk", "why": new[0], "at": t})
        mine = [s for s in stops if s["id"] == i]
        if cr == "warn":
            c = {"id": "*", "mk": x["mk"], "d": d, "reason": "credit_shock", "why": cwhy, "at": t}
            if not any(s["id"] == "*" and s["d"] == d and s["mk"] == x["mk"] for s in stops):
                stops.append(c)
        mine += [s for s in stops if s["id"] == "*" and s["mk"] == x["mk"]]
        r = run(rows, R, mine, [k for k, no in (("credit", cr == "unknown"), ("event", not sure)) if no], (was.get(i) or {}).get("carry"))
        u = f"https://m.stock.naver.com/{'domestic' if x['mk'] == 'kr' else 'worldstock'}/stock/{tick or x['code']}/total"
        items[i] = {**x, **r, **src(d, u)}
    since = old.get("since") or t
    for i, r in items.items():
        w = was.get(i) or {}
        k = ("alert_stage", "stage1_triggered_at", "stage2_triggered_at")
        if not r.get("held") and r["alert_stage"] != "none" and [w.get(q) for q in k] != [r.get(q) for q in k]:
            log.append({"at": t, "id": i, "name": r["name"], "stage": r["alert_stage"], "d": r["ended_at"] or r["stage2_triggered_at"] or r["stage1_triggered_at"], "reason": r["invalidation_reason"],
                        **({"secondary": r["secondary_reasons"]} if r["secondary_reasons"] else {}), **({"by": "기준 바뀜"} if old.get("rules_sig") != sig and w else {})})
    return {"updated": t, "since": since, **src(t, "https://github.com/shbaek126-arch/invest-board/blob/main/collector/mypattern.py"), "menu_key": J["menu_key"], "rules_sig": sig, "diag": diag(items, R), "credit": {"state": cr, "why": cwhy},
            "count": {s: sum(r["alert_stage"] == s for r in items.values()) for s in STAGES}, "hold": sum(bool(r.get("hold")) for r in items.values()), "missing": miss, "items": items, "stops": stops, "seen": seen, "log": log}


def diag(items, R):
    """2차가 왜 안 나오는지: 1차 종목마다 막고 있는 조건을 세요. 판정에는 쓰지 않아요"""
    L = [r for r in items.values() if r["alert_stage"] == LIVE[0] and not r.get("held")]
    B = [[b.rstrip("?") for b in r.get("blocked_by") or []] for r in L]
    return {"month_mode": R["month_mode"], "stage1": len(L), "touched": sum("touch" not in b for b in B), "month_only": sum(b == ["month"] for b in B),
            "blocked": {k: sum(k in b for b in B) for k in ("touch", "hold", "pull", "day", "week", "month", "adj", "credit", "event")}}


def alerts(j, now, fresh=3, only=None):
    """텔레그램에 보낼 [(열쇠, 종목, 상태)]. 열쇠에 1차 날짜가 들어 같은 신호는 한 번만 가요. 이미 끝났거나 오래된 신호는 보내지 않아요"""
    lo, out = (now - timedelta(days=fresh)).date().isoformat(), []
    for i, r in (j.get("items") or {}).items():
        s = r["alert_stage"]
        d = {LIVE[0]: r.get("stage1_triggered_at"), LIVE[1]: r.get("stage2_triggered_at"), "invalidated": r.get("ended_at")}.get(s)
        if r.get("held") or not d or d < lo or (only is not None and i not in only):
            continue
        out.append((f"mypat:{i}:{s}:{r['stage1_triggered_at']}", r, s))
    return out


def problems(j, old=None):
    E = []
    for i, r in (j.get("items") or {}).items():
        s = r["alert_stage"]
        if s not in STAGES:
            E.append(f"{i}: 모르는 상태 {s}")
        if s == LIVE[1] and not (r.get("pulled_at") or r.get("held")):
            E.append(f"{i}: 60일선 눌림 확인 없이 2차예요")
        if s == LIVE[1] and not (r["stage1_triggered_at"] and r["stage2_triggered_at"] and r["touched_at"] and r["stage1_triggered_at"] <= r["stage2_triggered_at"]):
            E.append(f"{i}: 1차 없이 2차로 올라갔어요")
        if s == "invalidated" and not r["invalidation_reason"]:
            E.append(f"{i}: 해제 사유가 없어요")
        if r.get("px") and not all(r.get(k) for k in src(0, 0)):
            E.append(f"{i}: 출처 네 칸이 비었어요")
    for k in ("log", "stops") if old else ():
        if j[k][:len(old.get(k) or [])] != (old.get(k) or []):
            E.append(f"{k} 의 지난 줄이 바뀌었어요")
    return E


def rule_problems(j):
    E = [] if (j["menu_key"], j["menu_label"]) == ("my_pattern_chart", "내패턴_챠트") else ["메뉴 열쇠·이름이 바뀌었어요"]
    E += [] if tuple(j["stages"]) == STAGES else ["상태 이름이 코드와 달라요"]
    if j["rules"].get("month_mode") not in ("strict", "soft_ref"):
        E.append("month_mode 는 strict 나 soft_ref 여야 해요")
    if any(not x.get(k) for x in [*j["stages"].values(), j["hold_guide"]] for k in ("what", "where", "flow", "judge")):
        E.append("단계 뜻풀이에 빈칸이 있어요")
    if load(EXAMPLE) != example(rules_of(j)):
        E.append("설명 그림의 예시가 지금 기준과 달라요. --example 로 다시 만들어요")
    if not any(f"{j['rules']['gap']}%" in t for t in j.get("hold_rules") or []):
        E.append("보류 기준과 설명의 숫자가 달라요")
    if str(j["rules"]["shock"]) + "%" not in j["invalidation_reasons"]["price_shock"]:
        E.append("급락 기준과 설명의 숫자가 달라요")
    for k in ("high_retest_after_uptrend", "long_horizon_context"):
        x = j["reference_examples"].get(k)
        if not x or not x["memo"] or not x["unverified"]:
            E.append(f"참고 차트 {k} 의 메모나 미확인 칸이 없어요")
        elif "://" in x["image"] or not (D / x["image"]).is_file():
            E.append(f"참고 차트 {k} 의 그림이 저장소 안에 없어요")
    return E


def main():
    if "--example" in sys.argv:
        EXAMPLE.write_text(json.dumps(example(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        return 0
    if "--check" in sys.argv:
        E = rule_problems(load(RULES)) + problems(load(OUT))
        print("\n".join(E) or "내패턴_챠트 규칙·자료 이상 없음")
        return 1 if E else 0
    old = load(OUT)
    if OUT.exists() and not old:
        print("my_pattern.json 을 읽을 수 없어 멈춰요", file=sys.stderr)
        return 1
    j = build(old=old)
    E = problems(j, old)
    if E:
        print("\n".join(E), file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/my_pattern.json", j["count"], "보류", j["hold"], "못 받은 곳", len(j["missing"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
