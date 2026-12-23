"""🗓️ 지표해석(events.py): 한국 시간 변환, 국면 판정, 결과 풀이는 뒤에만, 깨진 자료 잡기, 화면·장부·수집 연결.
python3 tests/test_events.py"""
import copy
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import events as E  # noqa: E402
import agenda  # noqa: E402
import corrections as C  # noqa: E402
import datasync  # noqa: E402

G, CAL, AI = (E.load(E.G / f"event_{n}.json") for n in ("guide", "calendar", "ai"))
DAY = date(2026, 12, 23)
assert E.check(G, CAL, AI, AI, DAY) == [], E.check(G, CAL, AI, AI, DAY)
assert {g["mkt"] for g in G["items"]} == {"kr", "us", "world", "coin"}, "국내·국외가 모두 있어야 해요"
assert {r["id"] for r in CAL["items"]} == {g["id"] for g in G["items"]}, "읽는 법마다 일정이 하나는 있어야 해요"

# 일정: 겨울·여름 시간, 날짜가 넘어가는 새벽 발표, 예상일 격리, 출처 네 칸
R = {(r["id"], r["d"]): r for r in CAL["items"]}
assert R["us_cpi", "2027-01-13"]["tm"] == "22:30" and R["us_cpi", "2027-04-13"]["tm"] == "21:30"
assert R["fomc", "2027-01-28"]["tm"] == "04:00" and R["fomc", "2027-06-10"]["tm"] == "03:00"
for r in CAL["items"]:
    assert all(r.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")), r
    assert r["guess"] == (not r["resolved"]), r

# 국면 판정: 어느 층이 흔들리는지로 갈라요
def rows(**st):
    return [{"layer": l, "name": E.DROP if i == 0 else "그 밖", "st": s} for l in E.LAYERS for i, s in enumerate(st.get(l) or ["정상"] * 3)]


for want, st in {"calm": {}, "swing": {"price": ["살핌", "정상", "정상"]}, "drop": {"price": ["경고", "정상", "정상"]},
                 "slump": {"price": ["경고"] * 3, "real": ["살핌", "살핌", "정상"]}, "credit": {"credit": ["경고", "정상", "정상"]},
                 "crisis": {"real": ["경고", "정상", "정상"], "credit": ["살핌", "살핌", "정상"]}, "hold": {"credit": ["미확인", "미확인", "정상"]}}.items():
    assert E.decide(rows(**st))[0] == want, want
assert E.decide(rows(lead=["경고", "미확인", "미확인"]))[0] == "calm", "금리 역전만으로 국면이 바뀌거나 보류되지 않아요"
assert E.decide(rows(price=["정상", "경고", "정상"]))[0] == "swing", "엔화·변동성만 뛰면 단기 흔들림"
assert {r[1].split(",")[0]: r[0] for r in E.RULES}["엔화"] == "price" and {r[0] for r in E.RULES if "역전" in r[1]} == {"lead"}
now = datetime(2026, 12, 23, 22, tzinfo=E.KST)
assert E.phase({}, {}, [], now)["state"] == "hold", "자료가 하나도 없으면 판독 보류"
old = E.phase({"cards": [{"id": "hy", "value": 9.9, "date": "2026-01-02", "max_age_hours": 120, "source_url": "https://x"}]}, {}, [], now)
assert all(r["st"] == "미확인" for r in old["rows"]), "묵은 값은 판정에 쓰지 않아요"

# 셈: 달이 비면 그 달은 건너뛰어요
M = [(f"2026-{m:02d}-01", v) for m, v in ((1, 100), (2, 110), (4, 121))]
assert E.calc(M, "mom") == [("2026-02-01", 10.0)] and E.calc(M, "diff") == [("2026-02-01", 10)]


# 깨진 자료는 잡혀요
def broken(want, fn, prev=None):
    g, c, a = map(copy.deepcopy, (G, CAL, AI))
    fn(g, c, a)
    P = E.check(g, c, a, prev, DAY)
    assert any(want in p for p in P), (want, P)


broken("칸이 비었어요", lambda g, c, a: g["items"][0].pop("crisis"))
broken("SCHED 와 달라요", lambda g, c, a: c["items"].pop())
broken("이어 볼 지표", lambda g, c, a: g["items"][0]["next"].append("없는것"))
broken("impact 는", lambda g, c, a: a["readings"][0].update(impact="폭락"))
broken("본문을 연 출처만", lambda g, c, a: a["readings"][0]["sources"][0].update(read="제목"))
broken("gap 에", lambda g, c, a: a["readings"][0].update(expected=None, gap=None))
broken("고치거나 지웠어요", lambda g, c, a: a["readings"].pop(0), AI)
broken("고치거나 지웠어요", lambda g, c, a: a["readings"][0].update(read="바꿈"), AI)
broken("권유로 읽힐", lambda g, c, a: g["items"][0]["act"].append("지금 비중을 줄이세요"))
assert any("45일" in p for p in E.check(G, CAL, AI, AI, date(2027, 12, 20)))

# 결과가 나왔는데 풀이가 없는 발표만 찾아요
L = E.due(CAL, {"readings": []}, G, datetime(2027, 1, 13, 22, 29, tzinfo=E.KST))
assert not any(r["id"] == "us_cpi" for r in L) and any(r["id"] == "us_jobs" for r in L)
assert any(r["id"] == "us_cpi" for r in E.due(CAL, {"readings": []}, G, datetime(2027, 1, 13, 22, 30, tzinfo=E.KST)))

# 연결: 다가오는 일정과 날짜가 같고, 장부·수집·main 전용 목록에 들어 있음
for x in agenda.market():
    assert any(r["d"] == x["d"] for r in CAL["items"])
assert "events" in C.CATS and {p[0] for p in C.PLAN["events"]} == {"data/event_calendar.json", "data/event_ai.json"}
F = C.Facts(DAY)
C._event_reads(F, AI)
C._event_dates(F, CAL)
assert F.v
assert {f"docs/data/event_{n}.json" for n in ("guide", "calendar", "ai")} <= datasync.MAIN_ONLY and "docs/events.json" not in datasync.MAIN_ONLY
wf = (ROOT / ".github/workflows/indicators.yml").read_text(encoding="utf-8")
assert "collector/events.py ||" in wf and "docs/events.json" in wf
assert "/docs/events.json" in (ROOT / ".gitignore").read_text(encoding="utf-8")
print("ok 지표해석: 일정·국면·풀이·연결")
