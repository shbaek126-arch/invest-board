"""내패턴_챠트 상태 판정 회귀 테스트 (2026-12-31 사용자 요청). 네트워크 없음."""
import copy
import json
import math
import pathlib
import sys
from datetime import date, datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import alert  # noqa: E402
import boardcheck  # noqa: E402
import mypattern as P  # noqa: E402

fails = []
R = P.rules_of()
ONE, TWO = P.LIVE


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {str(info)[:420]}"))
    if not cond:
        fails.append(name)


# 날짜는 앞에서부터 고정: 하루씩 늘려도 지난날의 주봉·월봉 경계가 바뀌지 않게
DAYS = [x.isoformat() for x in (date(2024, 12, 2) + timedelta(days=i) for i in range(1200)) if x.weekday() < 5]


def rows(v):
    return [[d, float(c), 1000, c * 1.005, c * .995, None] for d, c in zip(DAYS, v)]


# 사용자가 그린 모양: 긴 수평 구간 → 내려와 둥근 바닥 → 60일선 위에 안착 → 120일선을 지나 오름
FLAT = [100 + math.sin(i / 7) for i in range(400)]
BOWL = [100 - 25 * math.sin(math.pi * i / 80) for i in range(81)]
UP = [100 + .6 * i for i in range(1, 60)]
RUNUP = FLAT + BOWL + UP      # 120일선에 닿은 뒤 한 번도 눌리지 않고 오르기만 한 흐름


def curve(K):
    """[거래일, 값] 사이를 부드럽게"""
    out = []
    for (a, x), (b, y) in zip(K, K[1:]):
        out += [x + (y - x) * (1 - math.cos(math.pi * (i - a) / (b - a))) / 2 for i in range(a, b)]
    return out + [K[-1][1]]


FULL = FLAT + curve([[0, 100], [40, 80], [85, 101], [100, 93], [125, 135], [150, 141]])
S = [P.run(rows(FULL[:n]), R) for n in range(440, len(FULL) + 1)]
one = next(i for i, s in enumerate(S) if s["alert_stage"] == ONE)
two = next(i for i, s in enumerate(S) if s["alert_stage"] == TWO)
A, B, NB = S[one], S[two], 440 + two

check("1차만: 라운딩 안착형태, 2차 날짜 없음", A["alert_stage"] == "rounding_watch" and A["stage1_triggered_at"] and A["stage2_triggered_at"] is None and A["invalidation_reason"] is None, A)
check("1차 전에는 아무 표시도 없음", all(s["alert_stage"] == "none" for s in S[:one]))
check("1차에서 2차로: 1차 날짜가 남고 터치·눌림·정배열이 확인됨", one < two and B["stage1_triggered_at"] == A["stage1_triggered_at"] < B["touched_at"] < B["pulled_at"] <= B["stage2_triggered_at"] and all(B["align"].values()), B)
check("승격 전날까지는 1차 그대로", all(s["alert_stage"] == ONE for s in S[one:two]))
check("1차 없이는 정배열이어도 2차가 아님", P.run(rows([100 * 1.002 ** i for i in range(600)]), R)["alert_stage"] == "none")
check("되풀이해도 같은 답", P.run(rows(FULL[:NB]), R) == B)


def after(tail, n=NB, **k):
    return P.run(rows(FULL[:n] + tail), R, **k)


m60 = B["ma"]["60"]
z = after([m60 * .97])
check("2차에서 60일선 종가 이탈은 바로 해제", z["alert_stage"] == "invalidated" and "ma60_close_break" in [z["invalidation_reason"], *z["secondary_reasons"]] and z["ended_at"] == DAYS[NB], z)
z = P.run(rows(FULL[:440 + one] + [A["ma"]["60"] * .99]), R)
check("1차에서 60일선 이탈도 해제, 사유가 남음", (z["alert_stage"], z["invalidation_reason"], z["stage2_triggered_at"]) == ("invalidated", "ma60_close_break", None), z)
wick = rows(FULL[:NB] + [B["px"]])
wick[-1][4] = m60 * .9
check("장중에만 내려갔다 온 것은 해제가 아님", P.run(wick, R)["alert_stage"] == TWO)
d = DAYS[NB]
z = after([B["px"]], stops=[{"d": d, "reason": "credit_shock", "why": "하이일드 스프레드"}])
check("신용 급변은 바로 해제", (z["alert_stage"], z["invalidation_reason"]) == ("invalidated", "credit_shock"), z)
z = after([B["px"]], stops=[{"d": d, "reason": "event_risk", "why": "위험 공시"}])
check("이벤트 급변은 바로 해제", (z["alert_stage"], z["invalidation_note"]) == ("invalidated", "위험 공시"), z)
hi = FULL[:NB] + [B["px"] + 2 * i for i in range(1, 25)]
z = P.run(rows(hi + [hi[-1] * .84]), {**R, "window2": 99})
check("하루 급락은 해제하고 원문 확인을 적음", z["alert_stage"] == "invalidated" and z["invalidation_reason"] == "price_shock" and "원문" in P.load(P.RULES)["invalidation_reasons"]["price_shock"], z)

z = P.run(rows(FULL[:440 + one + 3]), {**R, "window1": 3})
check("1차 기간이 지나면 만료", (z["alert_stage"], z["stage2_triggered_at"], z["invalidation_reason"]) == ("expired", None, None), z)
MORE = rows((FULL + [FULL[-1] + .6 * i for i in range(1, 80)])[:NB + 45])
z = P.run(MORE, R)
check("2차 기간이 지나도 만료, 앞 날짜는 남음", z["alert_stage"] == "expired" and z["stage2_triggered_at"] == P.run(MORE, {**R, "window2": 99})["stage2_triggered_at"], z)

for nm, v in (("일봉 없음", []), ("120일이 안 됨", FULL[:100])):
    z = P.run(rows(v), R)
    check(f"{nm}은 데이터 부족/보류", z["alert_stage"] == "none" and z["hold"] == P.HOLD and not z["resolved"] and "px" not in z, z)
short = rows(FULL[:NB])[-200:]
z = P.run(short, {**R, "window1": 99})
check("월봉이 모자라면 2차로 올리지 않고 보류", z["alert_stage"] == ONE and z["align"]["month"] is None and z["hold"] == P.HOLD and "월봉" in z["need"], z)
z = P.run(rows(FULL[:NB]), R, unknown=("credit",))
check("오늘의 신용 자료를 모르면 승격을 미룸", z["alert_stage"] == ONE and z["hold"] == P.HOLD and "신용" in z["need"], z)
bare = [r[:3] for r in rows(FULL[:NB])]
check("고가·저가가 없으면 종가로만 봄(오류 없음)", P.run(bare, R)["alert_stage"] in (ONE, TWO))

# 제미니 검토 뒤 보강 (2026-12-31 사용자 요청)
z = after([B["px"] * .7])
check("급락과 60일선 이탈이 겹치면 급락이 먼저, 이탈은 부가 사유", (z["invalidation_reason"], z["secondary_reasons"]) == ("price_shock", ["ma60_close_break"]), z)
z = after([B["px"] * .7], stops=[{"d": DAYS[NB], "reason": "event_risk", "why": "위험 공시: 견본"}, {"d": DAYS[NB], "reason": "credit_shock", "why": "신용 견본"}])
check("같은 날의 공시·신용 사유도 모두 남음", z["secondary_reasons"] == ["ma60_close_break", "event_risk", "credit_shock"] and "위험 공시: 견본" in z["invalidation_note"], z)
z = after([m60 * .99])
check("60일선만 살짝 깨지면 이탈만", (z["invalidation_reason"], z["secondary_reasons"]) == ("ma60_close_break", []) or z["invalidation_reason"] == "price_shock", z)
for n in (20, 30, 40):
    V = FLAT + [100 - 25 * i / n for i in range(1, n + 1)] + [75 + 25 * i / n for i in range(1, n + 1)]
    check(f"V자 반등({n}일)은 1차가 아님", all(P.run(rows(V[:k]), R)["stage1_triggered_at"] is None for k in range(400 + n, len(V) + 1)))
    check(f"V자 반등({n}일)은 머문 비율로만 걸러짐", any(P.run(rows(V[:k]), {**R, "flat": 0})["alert_stage"] == ONE for k in range(400 + n, len(V) + 1)))
check("머문 비율: V자 0.20 안팎, 포물선 0.45 안팎", abs(P.dwell([abs(i) for i in range(-100, 101)], 20) - .2) < .02 and abs(P.dwell([i * i for i in range(-100, 101)], 20) - .447) < .02)
LONG = {**R, "window1": 99}      # 만료와 섞이지 않게 기간만 늘려요
z = P.run(rows(RUNUP), LONG)
check("눌림 없이 오르기만 하면 2차가 아님", z["alert_stage"] == ONE and z["blocked_by"] == ["pull"] and "눌렸다가" in z["need"], z)
check("눌림 조건만 빼면 2차였던 흐름", P.run(rows(RUNUP), {**R, "near": 99, "pull": -99})["stage2_triggered_at"] is not None)
q = [[*r[:3], None, None, None] for r in rows(RUNUP)]
z = P.run(q, LONG)
check("저가가 없어 눌림을 가릴 수 없으면 보류", z["alert_stage"] == ONE and z["hold"] == P.HOLD and "pull?" in z["blocked_by"], z)
i1 = DAYS.index(A["stage1_triggered_at"])
check("1차 날의 터치는 세지 않음", P.run([[*r[:3], 1e4, 1.0, None] if k == i1 else r for k, r in enumerate(rows(FULL[:i1 + 1]))], R)["touched_at"] is None)

# 경계값: 화면 글의 '이상'과 코드가 같은지
Rn = {**R, "fit": -9, "vertex": [0, 1], "flat": 0}
def deep(lo):  # noqa: E302
    v = [100.0] * 300 + [100 - (100 - lo) * math.sin(math.pi * i / 80) for i in range(81)]
    v[340] = lo
    return any(P.run(rows(v[:k]), Rn)["alert_stage"] == ONE for k in range(355, 382))
check("내린 폭: 정확히 15%는 통과, 14.9%는 아님", deep(85.0) and not deep(85.1))
it = DAYS.index(B["touched_at"])
Mx = {n: P.mas(FULL, n) for n in R["ma"]}
z = {h: P.run(rows(FULL[:NB]), {**LONG, "hold": h})["alert_stage"] for h in (NB - 1 - it, NB - it)}
check("터치 뒤 지킨 날: 정확히 hold 일째는 통과, 하루 모자라면 아님", list(z.values()) == [TWO, ONE], z)
z = {k: after([B["px"] * k], n=NB)["invalidation_reason"] for k in (.85, .8501)}
check("하루 급락: 정확히 15%는 해제", z[.85] == "price_shock" and z[.8501] != "price_shock", z)

# 월봉 옵션과 막는 조건
k = next(i for i, s in enumerate(S) if s["alert_stage"] == ONE and s.get("month_bottleneck")) if any(s.get("month_bottleneck") for s in S) else None
soft = [P.run(rows(FULL[:n]), {**R, "month_mode": "soft_ref"}) for n in range(440, NB + 1)]
two_s = next(i for i, s in enumerate(soft) if s["alert_stage"] == TWO)
check("month_mode 기본은 strict, soft_ref 는 월봉을 참고로만", R["month_mode"] == "strict" and two_s <= two and "month" not in (soft[two_s - 1]["blocked_by"]), (two_s, two))
check("월봉만 막을 때 month_bottleneck", (k is None) == (two_s == two) and all(s["blocked_by"] == ["month"] for s in S if s.get("month_bottleneck")), k)
check("모르는 month_mode 는 막음", any("month_mode" in e for e in P.rule_problems({**P.load(P.RULES), "rules": {**R, "month_mode": "x"}})))

# 조정주가·신용·공시를 모를 때
cutd = [r[:] for r in rows(FULL[:NB])]
for r_ in cutd[:NB - 200]:
    for c in (1, 3, 4):
        r_[c] *= 5      # 조정되지 않은 5대 1 분할이 앞쪽에 낀 일봉
z = P.run(cutd, LONG)
check("조정 여부를 모르는 값 뜀이 있으면 2차 보류", z["alert_stage"] != TWO and z["price_adjusted"] == "unverified" and z["hold"] == P.HOLD and "액면분할" in z["need"], z)
check("값 뜀이 없으면 표시 없음", B["price_adjusted"] == "no_gap")
for u, w in (("credit", "신용"), ("event", "공시")):
    z = P.run(rows(FULL[:NB + 3]), R, unknown=(u,))
    check(f"이미 2차여도 {w}을 모르면 검토 표시를 끔", z["alert_stage"] == TWO and z["hold"] == P.HOLD and w in z["need"], z)

# 되짚기 시작점: 지난 상태를 이어받으면 시작점이 밀려도 같은 답
keep, P.REPLAY = P.REPLAY, 25
V = rows((FULL + [FULL[-1] - .4 * i for i in range(1, 60)]))
c, cold, warm, gold = None, [], [], []
for n in range(440, len(V) + 1):
    z = json.loads(json.dumps(P.run(V[:n], R, prior=c)))
    c = z.get("carry")
    warm.append(z)
    cold.append(P.run(V[:n], R))
P.REPLAY = 10 ** 6
gold = [P.run(V[:n], R) for n in range(440, len(V) + 1)]
P.REPLAY = keep
ky = lambda s: [s.get(q) for q in P.KEYS]  # noqa: E731
check("이어받으면 처음부터 되짚은 답과 같음", [ky(s) for s in warm] == [ky(s) for s in gold], next(((a, b) for a, b in zip(map(ky, warm), map(ky, gold)) if a != b), None))
check("이어받지 못하면 unknown 으로 남김", cold[-1]["prior_state"] == "unknown" and warm[-1]["prior_state"] == "carried" and [ky(s) for s in cold] != [ky(s) for s in gold])
P.REPLAY = 25
check("기준이 바뀌었거나 값이 다시 조정됐으면 이어받지 않음", P.run(V, {**R, "far120": 11}, prior=c)["prior_state"] == "unknown" and P.run(V, R, prior={**c, "px": c["px"] * 5})["prior_state"] == "unknown")
P.REPLAY = keep

# 참고 차트는 판정과 완전히 따로
J = P.load(P.RULES)
K = copy.deepcopy(J)
K["reference_examples"] = {}
check("참고 차트를 지워도 판정 숫자가 같음", P.rules_of(K) == P.rules_of(J) and "reference_examples" not in P.rules_of(J))
check("규칙·참고 차트 파일 이상 없음", not P.rule_problems(J), P.rule_problems(J))
# 설명 그림은 손으로 찍은 자리가 아니라 판정 코드가 정한 날 (2026-12-31 사용자 요청)
X = P.load(P.EXAMPLE)["paths"]
mk = X["main"]["marks"]
check("예시 그림: 바닥 → 1차 → 터치 → 60일선 지지 → 2차", X["main"]["stage"] == TWO and mk["high"] < mk["low"] < mk["stage1"] <= mk["touch"] < mk["hold"] < mk["stage2"], mk)
check("예시 그림: 2차 전까지 종가가 60일선을 지킴", all(c[0] >= c[3] for c in X["main"]["rows"][mk["stage1"]:]))
check("예시 그림: 해제와 만료", X["invalidated"]["reason"] == "ma60_close_break" and X["expired"]["stage"] == "expired")
bad = copy.deepcopy(J)
bad["rules"]["drop"] = 40
check("기준을 바꾸고 그림을 다시 만들지 않으면 막음", any("예시" in e for e in P.rule_problems(bad)))
bad = copy.deepcopy(J)
bad["stages"]["invalidated"]["where"] = ""
check("단계 뜻풀이가 비면 막음", any("뜻풀이" in e for e in P.rule_problems(bad)))
bad = copy.deepcopy(J)
bad["reference_examples"]["long_horizon_context"]["image"] = "https://x/y.png"
check("외부 링크 그림은 막음", any("그림" in e for e in P.rule_problems(bad)))
check("사용자 메모 그대로", "8월 저점(10,110)" in J["reference_examples"]["high_retest_after_uptrend"]["memo"] and "MA60 56,675.83" in J["reference_examples"]["long_horizon_context"]["memo"])
check("권유 말투 없음", not boardcheck.DIRECT.search(json.dumps({k: v for k, v in J.items() if k != "reference_examples"}, ensure_ascii=False)))

# 묶기: 새 이벤트·신용·못 받은 날·기록
d = DAYS[NB - 1]
NOW = datetime.fromisoformat(d + "T16:10:00+09:00").astimezone(P.KST)
U = {"kr:000001": {"id": "kr:000001", "mk": "kr", "code": "000001", "name": "견본"}}
row = lambda st, **k: {"layer": "credit", "name": "하이일드 스프레드", "st": st, "vt": "9%p", "resolved": True, "as_of_timestamp": DAYS[NB - 2] + "T00:00:00+09:00", "max_age_hours": 120, **k}  # noqa: E731
EV = {"phase": {"rows": [row("정상")]}}
G = {"kr:000001": (rows(FULL[:NB]), "000001", None)}
bd = lambda old=None, ev=EV, got=G, trg=None, am=None, now=NOW: P.build(got, now, U, old or {}, ev, trg or {}, am or {})  # noqa: E731
nj = {"updated": NOW.isoformat(), "items": {}}
aj = {"updated": NOW.isoformat(), "items": {"000001": {"status": "확인"}}}
check("공시 확인: 파일이 묵었거나 그 종목이 보류면 모름", P.event_ok("000001", nj, aj, NOW) and not P.event_ok("000002", nj, aj, NOW) and not P.event_ok("000001", {}, aj, NOW)
      and not P.event_ok("000001", nj, {**aj, "updated": (NOW - timedelta(days=5)).isoformat()}, NOW))
j = bd()
check("막는 조건 진단이 함께 나옴", j["diag"]["month_mode"] == "strict" and j["diag"]["stage1"] == 0 and j["rules_sig"] == P.sig_of(R), j["diag"])
r = j["items"]["kr:000001"]
check("묶음 결과가 2차이고 검사를 통과", r["alert_stage"] == TWO and not P.problems(j) and j["count"][TWO] == 1, P.problems(j))
check("출처 네 칸", all(r[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))
check("같은 날 다시 돌려도 기록이 늘지 않음", bd(j)["log"] == j["log"] and len(j["log"]) == 1)
AM = {"000001": {"alerts": [{"grade": "high", "d": d, "t": "회사합병결정"}]}}
check("처음부터 있던 고위험 정정은 새 이벤트가 아님", bd(am=AM)["items"]["kr:000001"]["alert_stage"] == TWO)
z = bd(j, am=AM)
check("새로 나온 고위험 정정은 해제", z["items"]["kr:000001"]["invalidation_reason"] == "event_risk" and not P.problems(z, j), z["items"]["kr:000001"]["alert_stage"])
check("해제한 까닭은 다음 날에도 남음", bd(z, am=AM)["items"]["kr:000001"]["alert_stage"] == "invalidated" and len(bd(z, am=AM)["stops"]) == 1)
z = bd(j, ev={"phase": {"rows": [row("경고")]}})
check("신용 경고선을 넘으면 해제", z["items"]["kr:000001"]["invalidation_reason"] == "credit_shock")
z = bd(ev={})
check("신용 자료가 없으면 2차로 올리지 않음", z["items"]["kr:000001"]["alert_stage"] == ONE and z["credit"]["state"] == "unknown")
U["kr:000002"] = {**U["kr:000001"], "id": "kr:000002", "code": "000002"}
z = bd(j, got={**G, "kr:000002": (None, None, "응답 없음")})
check("못 받은 종목은 데이터 부족/보류", z["items"]["kr:000002"]["hold"] == P.HOLD and z["missing"][0]["id"] == "kr:000002")
z = bd({**j, "items": {**j["items"], "kr:000002": r}}, got={**G, "kr:000002": (None, None, "응답 없음")})["items"]["kr:000002"]
check("못 받은 날은 지난 상태와 날짜를 두고 보류", z["held"] and z["alert_stage"] == TWO and z["as_of_timestamp"] == r["as_of_timestamp"] and z["hold"] == P.HOLD)
check("지난 기록을 고치면 막음", bool(P.problems({**j, "log": []}, j)))
check("1차 없는 2차를 막음", bool(P.problems({**j, "items": {"x": {**r, "stage1_triggered_at": None}}})))

# 알림: 단계마다 한 번, 1차에는 검토 문구 없음, 해제는 앞서 보낸 신호만
W = {"items": [{"id": "000001", "type": "kr", "status": "current", "cfg": {"adm": True}}]}
j["items"].pop("kr:000002", None)
pt = lambda q, was=(), w=W: alert.pattern(q, w, NOW, was)  # noqa: E731
mk = lambda s, **k: {**j, "items": {"kr:000001": {**r, "alert_stage": s, **k}}}  # noqa: E731
k1, t1 = pt(mk(ONE, stage1_triggered_at=d))[0]
k2, t2 = pt(mk(TWO, stage1_triggered_at=DAYS[NB - 30], stage2_triggered_at=d))[0]
check("1차 알람에는 매수 검토 문구가 없음", "라운딩 안착형태" in t1 and "매수" not in t1, t1)
check("2차 알람에는 비권고 설명이 함께 붙음", "120일선 터치 및 60일선 지지" in t2 and "매수 검토해 볼 만함: 사라는 말이 아니라" in t2, t2)
check("같은 신호는 열쇠가 같음(중복 방지)", pt(mk(TWO, stage1_triggered_at=DAYS[NB - 30], stage2_triggered_at=d))[0][0] == k2 != k1)
IV = mk("invalidated", stage1_triggered_at=DAYS[NB - 30], ended_at=d, invalidation_reason="ma60_close_break")
check("해제는 앞서 알린 신호만", not pt(IV) and "60일선" in pt(IV, {k2})[0][1])
check("오래된 신호와 남의 종목은 보내지 않음", not pt(mk(ONE, stage1_triggered_at=DAYS[NB - 20])) and not pt(mk(ONE, stage1_triggered_at=d), w={"items": []}))
check("못 받아 보류한 상태는 보내지 않음", not pt(mk(TWO, stage2_triggered_at=d, held=True)))
check("묵은 자료는 보내지 않음", not pt({**mk(ONE, stage1_triggered_at=d), "updated": DAYS[NB - 9] + "T16:00:00+09:00"}))


def fixture():
    """화면 테스트가 쓰는 묶음: 상태마다 한 종목씩, 남의 감시 종목 하나."""
    U2 = {f"kr:00000{i}": {**U["kr:000001"], "id": f"kr:00000{i}", "code": f"00000{i}", "name": n} for i, n in enumerate(("일차견본", "이차견본", "해제견본", "만료견본", "보류견본", "없음견본", "남의견본"), 1)}
    U2["kr:000007"]["watch_only"] = True
    V = {1: FULL[:440 + one], 2: FULL[:NB], 3: FULL[:NB - 1] + [m60 * .95], 4: None, 5: FULL[:90], 6: [100 * 1.002 ** i for i in range(NB)], 7: FULL[:NB]}  # noqa: E241
    # 길이가 달라도 마지막 날은 모두 같게
    end = lambda v: [[DAYS[NB - len(v) + i], *r[1:]] for i, r in enumerate(rows(v))]  # noqa: E731
    q = P.build({f"kr:00000{i}": (end(v), f"00000{i}", None) if v else (None, None, "응답 없음") for i, v in V.items()}, NOW, U2, {}, EV, {}, {})
    x = P.run(MORE, R)
    q["items"]["kr:000004"] = {**q["items"]["kr:000002"], **{k: v for k, v in U2["kr:000004"].items()}, **{k: v for k, v in x.items() if k != "left"}}
    q["items"]["kr:000004"].pop("left", None)
    q["missing"] = []
    return q


if "--fixture" in sys.argv:
    F = fixture()
    print("@@" + json.dumps(F, ensure_ascii=False))
    sys.exit(0)
print(f"\n실패 {len(fails)}")
sys.exit(1 if fails else 0)
