"""📈 내패턴_챠트 (2026-12-31 사용자 요청) — 무료, AI 없음

사용자가 그린 차트 패턴을 두 단계로 나눠 봐요. 사라는 말이 아니라 직접 살펴볼 까닭이 모였다는 표시예요.
  1차 rounding_watch         '라운딩 안착형태'. 미리 알아두고 지켜보는 단계라 '매수 검토해 볼 만함'을 붙이지 않아요
  2차 ma120_touch_ma60_hold  1차가 살아 있는 동안 120일선에 닿고 60일선을 지켰고, 일·주·월봉이 모두 정배열
  해제 invalidated           60일선 아래 마감, 하루 급락, 새 위험 공시·고위험 정정, 신용 경고(바로 해제)
  만료 expired               정한 기간 안에 다음 단계로 이어지지 않음

  python collector/mypattern.py --build    docs/my_pattern.json (perf.yml 하루 한 번, data 브랜치)
  python collector/mypattern.py --check    규칙·자료 검사
  python collector/mypattern.py --example  설명 그림의 예시 흐름을 다시 만들어요(기준 숫자를 바꾼 뒤, main 에 커밋)

기준 숫자와 이름은 docs/data/chart_pattern_rules.json 한 곳에만 있어요. 그 안의 reference_examples 는 상세 창의 참고 그림일 뿐이라
판정에 쓰지 않아요(rules_of 가 아예 버려요). 일봉을 처음부터 하루씩 되짚어 상태를 정하므로 몇 번을 돌려도 같은 답이에요.
못 받거나 모자란 값은 짐작하지 않고 '데이터 부족/보류'로 둬요. stops(이벤트·신용)와 log 의 지난 줄은 고치지 않아요.
"""
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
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
    fit, at, up = bowl(v[max(a, lo - ago):i + 1])
    if not up or fit < R["fit"] or not R["vertex"][0] <= at <= R["vertex"][1]:
        return None
    return {"low": v[lo], "low_at": lo, "drop": round(drop, 1), "rise": round((v[i] / v[lo] - 1) * 100, 1), "fit": round(fit, 2)}


def touched(rows, M, i, R):
    """그날 값의 범위가 120일선에 닿았는지. 고가·저가가 없으면 종가가 선을 넘나든 때만"""
    m, c = M[120][i], rows[i][1]
    hi, lo = (rows[i] + [None] * 5)[3:5]
    b = R["touch"] / 100
    if hi and lo:
        return lo <= m * (1 + b) and hi >= m * (1 - b)
    p = rows[i - 1][1]
    return abs(c / m - 1) <= b or (p - M[120][i - 1]) * (c - m) < 0


def run(rows, R, stops=(), hold_last=False):
    """일봉을 하루씩 되짚어 지금 상태를 정해요. stops: [{d, reason, why}] 이벤트·신용으로 바로 해제할 날.
    hold_last 는 오늘의 신용 자료를 확인하지 못한 때로, 마지막 날의 2차 승격만 미뤄요"""
    S = {"alert_stage": "none", "stage1_triggered_at": None, "stage2_triggered_at": None, "touched_at": None, "ended_at": None, "invalidation_reason": None}
    if len(rows) < R["look"] + 6:
        return {**S, "resolved": False, "hold": HOLD, "need": f"일봉이 {len(rows)}일치뿐이라 120일선으로 판정할 수 없어요."}
    v = [r[1] for r in rows]
    M = {n: mas(v, n) for n in R["ma"]}
    W, Mo = bars(rows, "week"), bars(rows, "month")
    cut = {}
    for s in stops:
        cut.setdefault(s["d"], s)
    al = lambda i: {"day": order([M[n][i] for n in R["ma"]]), "week": tf_order(W, v, i, R["week"]), "month": tf_order(Mo, v, i, R["month"])}  # noqa: E731
    st, x, i1, i2, it, end, past = dict(S), None, None, None, None, None, None
    last = len(rows) - 1

    def close(i, stage, reason=None, why=None):
        nonlocal end, past
        st.update(alert_stage=stage, ended_at=rows[i][0], invalidation_reason=reason)
        if why:
            st["invalidation_note"] = why
        end, past = i, i
    for i in range(max(R["look"], last - REPLAY), last + 1):
        d = rows[i][0]
        if st["alert_stage"] in LIVE:
            stop = cut.get(d)
            if v[i] < M[60][i]:
                close(i, "invalidated", "ma60_close_break")
            elif (v[i] / v[i - 1] - 1) * 100 <= -R["shock"]:
                close(i, "invalidated", "price_shock")
            elif stop:
                close(i, "invalidated", stop["reason"], stop.get("why"))
            elif st["alert_stage"] == LIVE[1]:
                if i - i2 >= R["window2"]:
                    close(i, "expired")
            else:
                if it is None and touched(rows, M, i, R):
                    it = i
                    st["touched_at"] = d
                if it is not None and i - it >= R["hold"] and not (hold_last and i == last) and all(al(i).values()):
                    st.update(alert_stage=LIVE[1], stage2_triggered_at=d)
                    i2 = i
                elif i - i1 >= R["window1"]:
                    close(i, "expired")
            continue
        if d in cut or (past is not None and i - past < R["cooldown"]):
            continue
        z = rounding(v, M, i, R)
        if z:
            st = {**S, "alert_stage": LIVE[0], "stage1_triggered_at": d}
            x, i1, i2, it, end = {**z, "low_at": rows[z["low_at"]][0]}, i, None, None, None
            if touched(rows, M, i, R):
                it = i
                st["touched_at"] = d
        elif end is not None and i - end >= R["show"]:
            st, x, end = dict(S), None, None
    A = al(last)
    out = {**st, "resolved": None not in A.values(), "align": A, "px": v[last], "px_d": rows[last][0], "ma": {str(n): round(M[n][last], 2) for n in R["ma"]}}
    if x:
        out["round"] = x
    if st["alert_stage"] in LIVE:
        k, w = (i1, R["window1"]) if i2 is None else (i2, R["window2"])
        out["left"] = max(0, w - (last - k))
    if st["alert_stage"] == LIVE[0]:
        nm = {"day": "일봉", "week": "주봉", "month": "월봉"}
        unk, no = [nm[k] for k in A if A[k] is None], [nm[k] for k in A if A[k] is False]
        need = [] if it is not None else ["주가가 120일선에 닿아야 해요."]
        if it is not None and last - it < R["hold"]:
            need.append(f"120일선에 닿은 뒤 {R['hold']}거래일 동안 종가가 60일선을 지켜야 해요.")
        if no:
            need.append(f"{'·'.join(no)}이 아직 정배열이 아니에요.")
        if unk:
            out["hold"] = HOLD
            need.append(f"{'·'.join(unk)} 자료가 모자라 정배열인지 판단을 미뤘어요.")
        if hold_last and not need:
            out["hold"] = HOLD
            need.append("오늘의 이벤트·신용 자료를 확인하지 못해 2차 판단을 미뤘어요.")
        out["need"] = " ".join(need)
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
}


def example(R=None):
    R, pre, show = R or rules_of(), 300, 50
    days = [x.isoformat() for x in (date(2024, 1, 1) + timedelta(days=i) for i in range(900)) if x.weekday() < 5]
    out = {}
    for name, K in SHAPES.items():
        v = [100.0] * pre
        for (a, p), (b, q) in zip(K, K[1:]):
            v += [p + (q - p) * (1 - math.cos(math.pi * (i - a) / (b - a))) / 2 for i in range(a, b)]
        v = [round(c + .5 * math.sin(i / 3), 2) for i, c in enumerate(v + [K[-1][1]])]
        S = run([[d, c, 1, c * 1.004, c * .996, None] for d, c in zip(days, v)], R)
        M = {n: mas(v, n) for n in R["ma"]}
        at = lambda d: days.index(d) - pre + show if d else None      # noqa: E731,B023
        lo = min(range(pre, pre + 60), key=lambda i: v[i])
        m = {"high": max(range(lo - 60, lo), key=lambda i: v[i]) - pre + show, "low": lo - pre + show, "stage1": at(S["stage1_triggered_at"]), "touch": at(S["touched_at"]), "stage2": at(S["stage2_triggered_at"]), "end": at(S["ended_at"])}
        if m["stage2"]:       # 터치한 뒤 종가가 60일선에 가장 가까웠던 날
            m["hold"] = min(range(m["touch"], m["stage2"]), key=lambda i: v[i + pre - show] / M[60][i + pre - show])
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


def risks(code, trg, am):
    """지금 붙어 있는 위험 공시·고위험 정정. 지난번에 없던 것이 생기면 이벤트로 봐요"""
    L = [b for b in (trg or {}).get("block") or [] if b.startswith("위험 공시")]
    return L + [f"고위험 정정: {x['d']} {x['t']}" for x in (am.get(code) or {}).get("alerts") or [] if x.get("grade") == "high"]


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
    trg = (load(D / "trigger.json").get("items") or {}) if trg is None else trg
    am = (load(D / "amend.json").get("items") or {}) if am is None else am
    cr, cwhy = credit(load(D / "events.json") if ev is None else ev, now)
    t = now.isoformat(timespec="seconds")
    stops, seen, items, miss = list(old.get("stops") or []), dict(old.get("seen") or {}), {}, []
    was, log = old.get("items") or {}, list(old.get("log") or [])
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
        d, now_r = rows[-1][0], risks(x["code"], trg.get(i), am)
        new = [z for z in now_r if z not in seen[i]] if i in seen else []
        seen[i] = now_r
        if new:
            stops.append({"id": i, "d": d, "reason": "event_risk", "why": new[0], "at": t})
        mine = [s for s in stops if s["id"] == i]
        if cr == "warn":
            c = {"id": "*", "mk": x["mk"], "d": d, "reason": "credit_shock", "why": cwhy, "at": t}
            if not any(s["id"] == "*" and s["d"] == d and s["mk"] == x["mk"] for s in stops):
                stops.append(c)
        mine += [s for s in stops if s["id"] == "*" and s["mk"] == x["mk"]]
        r = run(rows, R, mine, hold_last=cr == "unknown")
        u = f"https://m.stock.naver.com/{'domestic' if x['mk'] == 'kr' else 'worldstock'}/stock/{tick or x['code']}/total"
        items[i] = {**x, **r, **src(d, u)}
    since = old.get("since") or t
    for i, r in items.items():
        w = was.get(i) or {}
        k = ("alert_stage", "stage1_triggered_at", "stage2_triggered_at")
        if not r.get("held") and r["alert_stage"] != "none" and [w.get(q) for q in k] != [r.get(q) for q in k]:
            log.append({"at": t, "id": i, "name": r["name"], "stage": r["alert_stage"], "d": r["ended_at"] or r["stage2_triggered_at"] or r["stage1_triggered_at"], "reason": r["invalidation_reason"]})
    return {"updated": t, "since": since, **src(t, "https://github.com/shbaek126-arch/invest-board/blob/main/collector/mypattern.py"), "menu_key": J["menu_key"], "credit": {"state": cr, "why": cwhy},
            "count": {s: sum(r["alert_stage"] == s for r in items.values()) for s in STAGES}, "hold": sum(bool(r.get("hold")) for r in items.values()), "missing": miss, "items": items, "stops": stops, "seen": seen, "log": log}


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
    if any(not x.get(k) for x in [*j["stages"].values(), j["hold_guide"]] for k in ("what", "where", "flow", "judge")):
        E.append("단계 뜻풀이에 빈칸이 있어요")
    if load(EXAMPLE) != example(rules_of(j)):
        E.append("설명 그림의 예시가 지금 기준과 달라요. --example 로 다시 만들어요")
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
