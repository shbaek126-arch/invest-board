"""매수 검토 트리거 회귀 테스트 (2026-12-29 사용자 요청). 네트워크 없음."""
import pathlib
import sys
from datetime import date

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import boardcheck as B  # noqa: E402
import trigger as T  # noqa: E402

fails, today = [], date(2026, 12, 29)


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


S = {"as_of_timestamp": "2026-12-01", "max_age_hours": 99, "source_tier": "primary_filing", "source_url": "https://x"}
X = {"id": "kr:1", "mk": "kr", "code": "1", "name": "견본", "at": ["sprout"]}
Q = {"q": "2026.09", "q_name": "2026년 3분기", "unit": "억원", "rev": 130, "op": 20, "op_prev": 10, "rev_yoy": 30.0, "source_url": "https://x", "series": [["a", 100, 10], ["b", 1, 12], ["c", 1, 1], ["d", 1, 1], ["e", 130, 20]]}
EV = {"k": "contract", "d": "2026-12-10", "t": "단일판매ㆍ공급계약체결", "rcp": "1", "b": {"pct": 12.0, "what": "장비"}}
P = {"d": "2026-12-28", "px": 110, "ma60": 100, "gap": 10.0, "r20": 9.0, "ex20": 5.0, "bench": "코스닥"}
W = {"tag": "순풍", "parts": [{"sign": 1, "why": "좋아요."}], **S}


def go(q=Q, ev=(EV,), p=P, w=W, x=X, card=None, am=None, sp=None, own=None, th=None, flow=None):
    return T.decide(x, q, {"events": list(ev)}, sp or {}, card, am, own, w, flow or {}, th or {}, p, today)


r = go()
check("셋이 갖춰지면 켜짐", r["state"] == "on" and all(r["ok"].values()), r)
check("꺼지는 때를 숫자로 함께 적음", len(r["off"]) == 3 and "100원" in r["off"][0]["when"] and "12억" in r["off"][1]["when"], r["off"])
check("문장에 지표·소식·흐름이 모두 있음", all(w in r["say"] for w in ("지표:", "소식:", "흐름:")))
check("출처 네 칸", not T.problems({"items": {"kr:1": r}, "log": []}))
check("소식이 없으면 하나 더 필요", go(ev=())["state"] == "two" and go(ev=())["need"][0]["g"] == "news")
for nm, e in (("금액을 못 읽은 계약", {**EV, "b": {}}), ("작은 계약", {**EV, "b": {"pct": 3}}), ("오래된 계약", {**EV, "d": "2026-06-01"}), ("해지 공시", {**EV, "t": "단일판매ㆍ공급계약해지"}),
              ("정정 공시", {**EV, "t": "[기재정정]단일판매ㆍ공급계약체결"}), ("거래정지 안내", {**EV, "t": "주권매매거래정지 (단일판매공급계약)"})):
    check(f"{nm}는 소식으로 세지 않음", not go(ev=(e,))["ok"]["news"])
us = {**X, "mk": "us", "id": "us:1"}
check("미국 대출 계약은 소식이 아님", not T.news(us, {"events": [{**EV, "u": "https://s", "b": {"what": "Credit Agreement"}}]}, {}, today)[0])
for nm, kw in (("위험 공시", {"x": {**X, "drop": ["횡령"]}}), ("고위험 정정", {"am": {"grade": "고위험 정정"}}), ("확인된 위험 신호", {"card": {"status": "관찰", "quit_if": [{"t": "적자", "met": True}]}}),
               ("보류 카드", {"card": {"status": "보류"}}), ("현금 부족", {"x": {**X, "cautions": ["남은 현금이 한 해 유출의 0.3배뿐"]}}), ("공시 이력", {"sp": {"disc": {"flag": True, "why": [{"k": "정정", "t": "거듭"}]}}})):
    z = go(**kw)
    check(f"{nm}가 있으면 셋이 좋아도 안 켜짐", z["state"] == "block" and z["block"], z["state"])
check("적자 분기는 먼저 풀 것", go(q={**Q, "op": -5})["state"] == "block")
check("공시를 못 읽은 회사는 보류", go(x={**X, "unread": True})["state"] == "hold")
check("일봉이나 실적을 못 받으면 보류", go(p=None)["state"] == "hold" and go(q=None)["state"] == "hold")
check("오래된 분기는 쓰지 않음", go(q={**Q, "q": "2025.12"})["state"] == "hold")
check("시장보다 약하면 흐름 아님", not go(p={**P, "ex20": -2.0})["ok"]["flow"])
check("주가만으로는 흐름이 아님", not go(w={})["ok"]["flow"])
many = {"1": [(1, "가", "퍼지는 중")] + [(i, "나", "잠잠") for i in range(2, 6)], "_t": "2026-12-28"}
check("여러 테마 가운데 하나만 움직이면 세지 않음", not go(w={}, th=many)["ok"]["flow"])
hot = go(p={**P, "r20": 45.0})
check("급하게 오른 종목은 걸리는 점에 적음", any("45" in c for c in hot["care"]))
check("영업이익이 없으면 매출만으로 안 됨", not go(q={**Q, "op": None, "op_prev": None})["ok"]["num"])
pf = {"code": "1", "fin_q": [["2025.09", 100.0, 5.0], ["2025.12", 1, 1], ["2026.03", 1, 1], ["2026.06", 1, 1], ["2026.09", 120.0, 9.0]]}
check("프로필 분기 표로 1년 전과 견줌", T.quarter("kr", None, pf)["rev_yoy"] == 20.0 and T.quarter("kr", None, pf)["op_prev"] == 5.0)
rows = [[f"2026-{9 + i // 28:02d}-{i % 28 + 1:02d}", 100 + i] for i in range(84)]
pr = T.price(rows, [[a, 100] for a, _ in rows], "코스닥")
check("60일 평균·시장 대비", pr["ma60"] == 153.5 and pr["ex20"] == pr["r20"] == 12.3, pr)
check("60일이 안 되면 셈하지 않음", T.price(rows[:50], rows, "x") is None)
check("지난 기록을 고치면 막음", T.problems({"items": {}, "log": [{"d": 1}]}, {"log": [{"d": 2}]}))
src = (ROOT / "collector/trigger.py").read_text(encoding="utf-8")
html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
blk = html[html.index("매수 검토 트리거 (trigger.json"):html.index("종목 발굴 (SPEC.md")]
import re  # noqa: E402
for n, t in (("수집기", src), ("화면", blk)):
    m = re.search(B.DIRECT, t) if isinstance(B.DIRECT, str) else B.DIRECT.search(t)
    check(f"{n} 글에 매매 지시 말투 없음", not m, m)
tips = (ROOT / "docs/tips.js").read_text(encoding="utf-8")
check("상태마다 뜻 창이 있음", all(k in tips for k in ("매수 검토해 볼 만함", "아직 모자람", "먼저 풀어야 할 것", "확인 보류")))
print("모두 통과" if not fails else f"실패 {len(fails)}: {fails}")
sys.exit(1 if fails else 0)
