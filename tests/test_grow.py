"""보드 종목 늘리기(grow.py) 회귀 테스트 (2026-12-31 사용자 요청). 네트워크 없음."""
import copy
import json
import pathlib
import sys
import tempfile
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import alert  # noqa: E402
import grow as G  # noqa: E402
import ownership as O  # noqa: E402
import whobuys as W  # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {str(info)[:300]}"))
    if not cond:
        fails.append(name)


def kr(i, **k):
    c = f"{i:05d}0"
    return {"id": "kr:" + c, "code": c, "name": f"회사{i}", "cap": (5000 - i) * 1e9, "end_type": "stock", "halt": False, **k}


T0 = datetime(2027, 1, 3, 3, 0, tzinfo=timezone.utc)   # 일요일 낮(한국)
KR = [kr(i) for i in range(1, 2300)]
US = [{"id": f"us:A{i}", "code": f"A{i}", "name": f"US{i}"} for i in range(1600)]
NXT = [{"id": f"us:A{i}", "name": f"US{i}", "name_kr": "", "n": 2, "fails": ["ROE", "부채비율"]} for i in range(50, 90)]
ST = {"min": {"dart_min": 140, "whobuys_min": 4, "perf_min": 6}, "miss": {"own": 1.0, "profile": 1.0, "pattern": 0, "amend": 0}, "size": {"cache_mb": 39, "screen_mb": 8}}
PUB = {x["id"]: x["name"] for x in KR[:300]} | {f"us:A{i}": f"US{i}" for i in range(50)}
L = {"kr": KR, "us": US}


def start(pub=PUB):
    g = G.new()
    G.keep_new(g, pub, "2027-01-03", True)
    return g


def week(g, n, pub=PUB, lists=L, st=ST, us=(True, "2027-01-02")):
    now = T0 + timedelta(days=7 * n)
    G.keep_new(g, pub, now.astimezone(G.KST).date().isoformat(), False)
    G.step(g, pub, now, lists, NXT, copy.deepcopy(st), us)
    return g["log"][-1]


g = start()
x = week(g, 0)
check("첫 주에 10곳(국내 7, 미국 3)", len(x["add"]) == 10 and sum(i.startswith("us:") for i in x["add"]) == 3 and x["total"] == 360, x)
check("국내는 시가총액이 큰 순서", x["add"][:7] == [k["id"] for k in KR[300:307]], x["add"])
check("미국은 발굴 조건에 가까운 순서와 까닭", x["add"][7:] == ["us:A50", "us:A51", "us:A52"] and "2개가 모자라요: ROE" in g["items"]["us:A50"]["note"])

few = dict(list(PUB.items())[20:])
x = week(g, 1, few)
check("순위가 밀린 종목도 남음", all(i in g["items"] for i in PUB) and x["total"] == 370, x["total"])
x = week(g, 2, few | {f"kr:9{i:04d}0": f"새{i}" for i in range(4)})
check("저절로 들어온 4곳도 10곳 안에 셈", x["auto"] == 4 and len(x["add"]) == 6 and x["total"] == 380, x)

x = week(start(), 0, us=(False, "2026-12-17"))
check("미국 지분 자료를 못 받으면 국내로 채움", len(x["add"]) == 10 and all(i.startswith("kr:") for i in x["add"]) and x["us"] == "2026-12-17", x)

odd = [kr(301, code="003015", id="kr:003015"), kr(302, name="견본스팩1호"), kr(303, end_type="etf"), kr(304, halt=True)]
x = week(start(), 0, lists={"kr": KR[:300] + odd + KR[304:], "us": US})
check("우선주·스팩·ETF·거래정지는 넣지 않음", not {k["id"] for k in odd} & set(x["add"]) and len(x["add"]) == 10, x["add"])

# 빼기: 두 주 연속일 때만
g = start()
week(g, 0)
one = {"kr": [dict(k, halt=k["code"] == KR[5]["code"]) for k in KR if k["code"] != KR[6]["code"]], "us": US}
x = week(g, 1, lists=one)
check("한 주만 정지·목록에 없으면 남김", not x["out"] and set(g["bad"]) == {KR[5]["id"], KR[6]["id"]}, g["bad"])
x = week(g, 2, lists=one)
check("두 주 연속이면 뺌", set(x["out"]) == {KR[5]["id"], KR[6]["id"]} and {o["why"] for o in g["out"]} == set(G.WHY.values()), g["out"])
G.keep_new(g, PUB, "2027-01-18", False)
check("뺀 종목이 정지된 동안 다시 적히지 않음", KR[5]["id"] not in g["items"])
g2 = start()
week(g2, 0)
week(g2, 1, lists=one)
week(g2, 2)
check("한 주 만에 풀리면 표시를 지움", not g2["bad"] and KR[5]["id"] in g2["items"])
week(g2, 3, lists={"kr": KR, "us": US[:100]}), week(g2, 4, lists={"kr": KR, "us": US[:100]})
check("덜 받은 목록으로는 빼지 않음", not g2["out"] and not g2["bad"])
try:
    week(start(), 0, lists={"kr": KR[:500], "us": US})
    check("국내 목록을 덜 받은 주에는 늘리지 않음", False)
except RuntimeError:
    check("국내 목록을 덜 받은 주에는 늘리지 않음", True)

# 멈춤
for name, st in (("수집 시간", {"min": {"dart_min": 301, "whobuys_min": 4, "perf_min": 6}}), ("한 번에 끝나야 하는 작업", {"min": {"dart_min": 100, "whobuys_min": 31, "perf_min": 6}}),
                 ("못 받은 종목", {"miss": dict(ST["miss"], profile=4.5)}), ("파일 크기", {"size": {"cache_mb": 81, "screen_mb": 8}})):
    g = start()
    week(g, 0)
    x = week(g, 1, st={**ST, **st})
    check(f"{name} 기준을 넘으면 멈추고 까닭을 적음", g["state"] == "paused" and len(x["stop"]) == 1 and not x["add"] and x["total"] == 360, x)
check("멈춘 주에 텔레그램 한 번", [k for k, _ in alert.grow(g)] == [f"grow:{x['week']}"] and "사세요" not in alert.grow(g)[0][1])
x = week(g, 2)
check("풀리면 다음 주에 이어 감", g["state"] == "on" and len(x["add"]) == 10 and not alert.grow(g))

# 목표
big = {x["id"]: x["name"] for x in KR[:594]}
g = start(big)
x = week(g, 0, big)
check("600곳에서 멈춤", len(x["add"]) == 6 and x["total"] == 600 and g["state"] == "full", x)
G.keep_new(g, {"kr:999990": "새 회사"}, "2027-01-05", False)
check("목표를 채우면 더 적어 두지 않음", len(g["items"]) == 600)

# 때
D = {"updated": "2027-01-03T01:00:00+00:00", "next": []}
check("한 주는 일요일부터", G.week_of(T0) == "2027-01-03" and G.week_of(T0 - timedelta(hours=13)) == "2026-12-27")
check("이번 주 발굴을 기다림", G.ready(D, T0) and not G.ready({**D, "updated": "2026-12-29T01:00:00+00:00"}, T0) and not G.ready({"updated": D["updated"]}, T0))
check("발굴이 끝내 없으면 토요일에", G.ready({}, T0 + timedelta(days=6)) and not G.ready({}, T0 + timedelta(days=5)))

# 재기
F = {"own": {"items": [{"mk": "kr", "code": "1"}]}, "profile": {"items": [{"mk": "kr", "code": "1"}, {"mk": "us", "code": "A"}]}, "pattern": {"missing": [{"id": "us:A"}]}, "amend": {"pending": ["2"]}}
m = G.missing({"kr:1", "kr:2", "us:A", "kr:3"}, {"kr:3": "2027-01-02"}, T0, F)
check("못 받은 비율(새 종목 빼고, 미국 지분은 따로)", m == {"own": 50.0, "profile": 33.3, "pattern": 33.3, "amend": 33.3}, m)


def api(p):
    if "/jobs" in p:
        return {"jobs": [{"started_at": "2027-01-02T14:30:00Z", "completed_at": "2027-01-02T15:10:00Z"}]}
    return {"workflow_runs": [{"id": 1, "created_at": "2027-01-02T10:00:00Z"}, {"id": 2, "created_at": "2026-12-20T10:00:00Z"}]}


check("도는 시간: DART 셋은 하루 합, 자정을 넘겨도 하루로", G.minutes(T0, api) == {"dart_min": 120, "whobuys_min": 40, "perf_min": 40}, G.minutes(T0, api))
check("미국 지분 자료가 묵었는지", G.us_ok({"us": {"A": {"d": "2027-01-01"}}}, T0)[0] and not G.us_ok({"us": {"A": {"d": "2026-12-17"}}}, T0)[0] and not G.us_ok({}, T0)[0])

# 읽는 쪽: 지분구조 묶음과 수급 대상
with tempfile.TemporaryDirectory() as td:
    root = pathlib.Path(td)
    (root / "docs").mkdir()
    put = lambda f, o: (root / "docs" / f).write_text(json.dumps(o), encoding="utf-8")  # noqa: E731
    put("watch_list.json", {"current": [{"type": "kr", "id": "000040", "name": "넷"}]})
    put("whobuys.json", {"stocks": [{"c": "000010", "n": "하나", "cap": 9}, {"c": "000020", "n": "둘", "cap": 1, "g": 1}]})
    put("grow.json", {"items": {"kr:000010": {"n": "하나", "why": "first"}, "kr:000020": {"n": "둘", "why": "grow"}, "kr:000030": {"n": "셋", "why": "auto"}, "us:AB": {"n": "에이비", "why": "grow"}}})
    a, b, O.ROOT, W.ROOT = O.ROOT, W.ROOT, root, root
    try:
        k, u, t = O.universe()
        w = W.grown({"000010": {}}, [{"code": "000020", "name": "둘", "mk": "Q", "cap": 5}])
    finally:
        O.ROOT, W.ROOT = a, b
check("묶음 표시", dict(t) == {"000040": {"감시"}, "000010": {"수급"}, "000020": {"늘림"}, "000030": {"유지"}, "AB": {"늘림"}} and u == {"AB": "에이비"}, dict(t))
check("수급 대상에 국내만 더함", w == {"000020": {"code": "000020", "name": "둘", "mk": "Q", "cap": 5, "g": 1}, "000030": {"code": "000030", "name": "셋", "mk": "", "cap": None, "g": 1}}, w)

# 나스닥이 응답하지 않으면 그만둠
n = [0]


def boom(*a, **k):
    n[0] += 1
    raise OSError("time out")


get, slp, O.requests.get, O.time.sleep = O.requests.get, O.time.sleep, boom, lambda s: None
try:
    for _ in range(3):
        O.build_us("A", "a")
finally:
    O.requests.get, O.time.sleep = get, slp
check("나스닥 실패를 셈", O.NQ_DEAD[0] == 6 and n[0] == 18, O.NQ_DEAD)

print("실패", len(fails), fails) if fails else print("보드 종목 늘리기 테스트 통과")
sys.exit(1 if fails else 0)
