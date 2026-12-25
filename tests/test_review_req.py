"""관찰 카드를 아이디마다 나누는 규칙 회귀 테스트 (2026-12-25, 인터넷 없음)"""
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import cardswap as W  # noqa: E402
import now_brief  # noqa: E402
import review_req as Q  # noqa: E402

NOW = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)
BAD = []


def check(name, ok, info=""):
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f" {info}"))
    if not ok:
        BAD.append(name)


def run(ai, **r):
    r = Q.clean(json.loads(json.dumps(r)))
    assert r, "요청이 걸러짐"
    ai = copy.deepcopy(ai)
    Q.apply(ai, r, NOW)
    return ai


def admin(ai):
    return sorted(set(ai["cards"]) - set(ai.get("hid") or {}))


O = lambda *ids: [{"id": i, "name": i[3:]} for i in ids]  # noqa: E731
A, B, C = "kr:000001", "kr:000002", "us:CCC"
base = {"themes": [], "cards": {A: {"name": "가", "mk": "kr", "code": "000001", "status": "관찰"}}, "past": {}, "requests": []}

x = run(base, act="sync", others=O(A, B), at=100)
check("다른 아이디가 고른 새 회사는 카드 요청, 관리자 목록은 그대로", [r["id"] for r in x["requests"]] == [B] and x["hid"] == {B: ""} and admin(x) == [A], x)
check("이미 있는 카드는 함께 씀", x["others"] == [A, B] and A not in x["hid"])
check("저장소에 아이디(누가)를 적지 않음", Q.clean({"act": "sync", "others": [{"id": A, "name": "가", "who": "friend"}]})["others"] == [{"id": A, "name": "가"}])
y = run(x, act="sync", others=O(A), at=50)
check("늦게 온 옛 목록은 무시", y["others"] == [A, B] and [r["id"] for r in y["requests"]] == [B])
y = run(x, act="sync", others=O(A), at=200)
check("아무도 안 보는 요청은 지움", y["requests"] == [] and "hid" not in y, y)

x["cards"][B] = {"name": "나", "mk": "kr", "code": "000002", "status": "관찰"}
x["requests"] = []
check("카드가 만들어져도 관리자에게는 안 보임", admin(x) == [A])
y = run(x, act="del", id=A, name="가", others=O(A, B), at=300)
check("관리자가 빼도 다른 아이디가 보면 카드는 남음", A in y["cards"] and y["hid"][A] == "2026-12-25" and admin(y) == [], y)
z = run(y, act="sync", others=O(B), at=400)
check("그 뒤 아무도 안 보면 관리자의 지난 카드로", z["past"][A]["until"] == "2026-12-25" and not z["past"][A].get("oth") and A not in z["cards"], z)
z = run(y, act="sync", others=O(A), at=400)
check("다른 아이디만 보던 카드는 oth 로 표시해 옮김", z["past"][B]["oth"] is True and B not in z["hid"], z)
z = run(z, act="add", id=B, name="나", others=O(A), at=500)
check("관리자가 고르면 되살리고 표시를 지움", B in admin(z) and "oth" not in z["cards"][B] and z["cards"][B]["pin"], z)
z = run(x, act="add", id=B, name="나", others=O(A, B), at=500)
check("다른 아이디만 보던 카드를 관리자가 고름", admin(z) == [A, B] and "hid" not in z, z)
z = run(base, act="del", id=A, name="가")
check("혼자 보던 카드는 예전처럼 지난 카드로", z["past"][A]["out"] == "보드에서 뺌" and not z["cards"], z)
z = run(base, act="add", id=C, name="C")
z = run(z, act="sync", others=O(C), at=1)
check("관리자가 요청한 회사를 다른 아이디도 고르면 관리자 요청 그대로", C not in z.get("hid", {}) and len(z["requests"]) == 1, z)
z = run(z, act="del", id=C, name="C", others=O(C), at=2)
check("관리자가 요청을 취소해도 다른 아이디 요청은 남음", z["hid"] == {C: ""} and len(z["requests"]) == 1, z)
check("잘못된 요청은 거름", not Q.clean({"act": "sync"}) and not Q.clean({"act": "add", "id": "x"}) and Q.clean({"act": "sync", "others": [{"id": "<b>"}]})["others"] == [])

# 자동 교체: 다른 아이디가 보는 카드는 지우지 않음
quit_ = [{"t": "신호", "met": True}]
mk = lambda n, **k: dict({"name": n, "mk": "kr", "code": "1", "status": "관찰", "quit_if": quit_, "log": []}, **k)  # noqa: E731
it = lambda i, **k: dict({"id": i, "mk": "kr", "score": 9, "cand": True, "q": {"ytd_yoy": 5, "rev_yoy": 5}, "links": []}, **k)  # noqa: E731
rev = {"markets": {"kr": {"ok": True, "as_of_timestamp": NOW.isoformat()}}, "items": [it("kr:n"), it("kr:a"), it("kr:h")], "watch": []}
ai = {"cards": {"kr:a": mk("가"), "kr:h": mk("남의것")}, "hid": {"kr:h": ""}, "others": ["kr:a", "kr:h"], "past": {}}
p = W.plan(rev, ai, NOW)
check("교체 대상은 관리자 목록만", [s["out"] for s in p["swaps"]] == ["kr:a"], p)
p["swaps"][0].update({"in": "kr:n", "in_why": "매출이 1년 전보다 5% 늘어난 회사예요."})
ai["cards"]["kr:n"] = dict(mk("새"), quit_if=[])
n, recs = W.apply(ai, rev, p, NOW)
check("바꿔도 다른 아이디가 보는 카드는 남김", "kr:a" in n["cards"] and n["hid"]["kr:a"] == "2026-12-25" and admin(n) == ["kr:n"] and len(recs) == 1, n)

# 지금 브리핑 ②의 종목별 토막
w = {"items": [{"id": "1", "type": "kr", "name": "가나", "status": "current", "chg": {"1d": 0.5}, "cfg": {"adm": True}},
               {"id": "2", "type": "kr", "name": "다라", "status": "current", "chg": {"1d": -7.0}, "cfg": {}},
               {"id": "3", "type": "kr", "name": "지난", "status": "past", "chg": {"1d": 9.0}, "cfg": {}}]}
check("종목별 토막은 지금 감시 종목 모두, 크게 움직인 순서", now_brief.each(w) == [["2", "다라", "다라는 하루에 7% 내렸어요."], ["1", "가나", None]], now_brief.each(w))
check("미리 만드는 글은 관리자 종목만", "다라" not in now_brief.part2(w))

if BAD:
    print("실패", len(BAD))
    sys.exit(1)
print("아이디별 관찰 카드·브리핑 테스트 통과")
