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
broken("결과별 풀이", lambda g, c, a: g["items"][0]["look"].append("새 확인 항목"))
broken("결과별 풀이", lambda g, c, a: g["shocks"][0]["first_if"][0].pop())
broken("높으면·적정하면·낮으면", lambda g, c, a: g["items"][0]["levels"].pop(1))
broken("지금 자리", lambda g, c, a: a["levels"].popitem())
broken("market 칸이 없어요", lambda g, c, a: a["views"].popitem())
broken("원래 풀이에 없는 숫자", lambda g, c, a: a["views"]["fomc|12월 회의"].update(market="세 지수가 7% 내렸어요."))
broken("시장 반응이 섞였어요", lambda g, c, a: a["views"]["fomc|12월 회의"].update(reason="물가가 높아요. 발표 뒤 미국 세 지수가 1% 가까이 내렸어요."))
broken("권유로 읽힐", lambda g, c, a: g["items"][0]["act"].append("지금 비중을 줄이세요"))
assert any("45일" in p for p in E.check(G, CAL, AI, AI, date(2027, 12, 20)))

# 일정표 자동 검증: 틀린 것은 막고, 원문으로 확정하지 못한 것은 '확인 필요'
def caught(want, i, d, fn):
    c = copy.deepcopy(CAL["items"])
    fn(c, next(r for r in c if (r["id"], r["d"]) == (i, d)))
    V = [(k, w) for k, kind, w in E.verify(c) if kind == "error"]
    assert any(want in w for _, w in V), (want, V)


assert not [v for v in E.verify(CAL["items"]) if v[1] == "error"]
caught("소관 기관", "us_retail", "2027-01-15", lambda c, r: r.update(source_url="https://www.whitehouse.gov/x.pdf"))
caught("소관 기관", "us_retail", "2027-01-15", lambda c, r: r.update(source_url="https://notcensus.gov/x"))
caught("셋째 금요일", "us_opex", "2027-06-17", lambda c, r: r.update(d="2027-06-24"))
caught("휴일", "us_opex", "2027-06-17", lambda c, r: r.update(d="2027-06-18"))
caught("앞선 날짜", "us_claims", "2026-12-23", lambda c, r: r.update(d="2026-12-17"))
caught("두 번", "us_claims", "2026-12-31", lambda c, r: c.append(dict(r)))
caught("주의 발표가 빠졌", "us_claims", "2026-12-31", lambda c, r: c.remove(r))
caught("휴일", "us_claims", "2027-11-10", lambda c, r: r.update(d="2027-11-11", loc=None))
caught("2027년 3분기 발표가 빠졌", "cn_gdp", "2027-10", lambda c, r: c.remove(r))
caught("한쪽만", "us_gdp", "2026-12-23", lambda c, r: c.remove(r))
caught("년까지라", "kr_cpi", "2027-02", lambda c, r: r.update(resolved=True))
for r in CAL["items"]:
    assert bool(r.get("needs_review")) == bool(r.get("review")) and not (r.get("needs_review") and r["resolved"]), r
    if r["id"] in ("kr_cpi", "kr_ip"):
        assert bool(r.get("needs_review")) == (r["d"] >= "2027"), r
assert CAL["needs_review"] == sum(bool(r.get("needs_review")) for r in CAL["items"])

# 국면 보조 표시: 범위 한계, 메모, 낙폭 심화, 기저효과. 상태 이름은 그대로예요
def dips(now_v):
    days = [(date(2026, 6, 22) + E.timedelta(days=i)).isoformat() for i in range(0, 185)]
    return {"kospi": [[d, 100 if i == 0 else now_v] for i, d in enumerate(days)]}


def kospi(v):
    c = {"id": "kospi", "value": v, "date": "2026-12-23", "max_age_hours": 120, "source_url": "https://x"}
    return next(r for r in E.phase({"cards": [c]}, dips(v), [], now)["rows"] if r["name"].startswith("코스피"))


assert "국내 신용" in old["scope"] and sum(bool(r.get("memo")) for r in old["rows"]) == 2
deep, mild, calm = kospi(57), kospi(75), kospi(99)
assert deep["st"] == "경고" and deep["depth"]["tag"] == "낙폭 심화" and deep["depth"]["days"] == 184 and "석 달 넘게" in deep["depth"]["span"], deep
assert mild["st"] == "경고" and mild["depth"]["tag"] == "낙폭 확대" and "depth" not in calm


def export(v):
    c = {"id": "export", "value": v, "date": "2026-11-30", "max_age_hours": 1080, "source_url": "https://x"}
    t = {"months": [{"ym": "2025-11", "exp": 100, "exp_yoy": 8.0}, {"ym": "2026-11", "exp": 200, "exp_yoy": v}], "items": [{"name": "반도체", "ser": [["2025-11", 20, 1], ["2026-11", 100, 400]]}]}
    return next(r for r in E.phase({"cards": [c]}, {}, [], now, t)["rows"] if r["name"].startswith("한국 수출"))


big = export(100.0)
assert big["st"] == "정상" and big["flags"] == ["이상치·기저효과 점검"] and "+25.0%" in big["flag_note"] and "낮은 기저만으로는" in big["flag_note"], big
assert "두세 달 이어지는지" in big["flag_note"]
assert "flags" not in export(12.0)
t3 = {"months": [{"ym": f"2026-{m}", "exp": 100, "exp_yoy": v} for m, v in (("09", 10.0), ("10", 50.0), ("11", 100.0))]}
assert "9월 +10.0%, 10월 +50.0%, 11월 +100.0%" in E.base_note(t3) and "두세 달 이어지는지" in E.base_note(t3)
t3["months"][0]["exp_yoy"] = 83.5
assert "석 달째 큰 폭" in E.base_note(t3)

# 금리 역전 둘을 나란히: 한쪽을 못 받아도 다른 쪽은 그대로
two = (0, "지금 차이 +0.17%p", "2026-12-23", "https://x", 120)
c3 = {"v": -0.2, "inv": 20, "at": "2026-12-22", "max_age_hours": 120, "source_url": "https://y", "held": False}
p = E.curve_pair(two, c3, now)
assert [q["st"] for q in p["pair"]] == ["정상", "경고"] and "엇갈려요" in p["pair_note"], p
for c in (None, {"v": None}, dict(c3, at="2026-11-01")):
    p = E.curve_pair(two, c, now)
    assert p["pair"][0]["vt"] == "+0.17%p" and p["pair"][1]["st"] == "미확인" and "10년-2년만" in p["pair_note"], p
assert E.curve_pair(None, c3, now)["pair"][1]["v"] == -0.2 and "둘 다 이번에" in E.curve_pair(None, None, now)["pair_note"]
import fredcache  # noqa: E402
fredcache.get_csv = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("막힘"))
assert E.fetch3m({}, now)["source_tier"] == "PENDING_SOURCE" and E.fetch3m({"curve3m": c3}, now)["held"] is True
fredcache.get_csv = lambda *a, **k: "observation_date,T10Y3M\n" + "\n".join(f"2026-11-{d:02d},{0.1 if d > 5 else -0.1}" for d in range(1, 26)) + "\n"
assert E.fetch3m({}, now)["inv"] == 0 and E.fetch3m({}, now)["v"] == 0.1

# 일정 상태 나누기·휴일 규칙·함께 나오는 지표
st = {(r["id"], r["d"]): r for r in CAL["items"]}
assert all(r["review_status"] == "unannounced" for r in CAL["items"] if r["id"] in ("kr_cpi", "kr_ip") and r["d"] >= "2027")
assert st["us_opex", "2027-06-17"]["tags"] == [E.SHIFT] and "tags" not in st["us_opex", "2027-03-19"] and st["us_claims", "2027-11-10"]["tags"] == [E.SHIFT] and "tags" not in st["us_claims", "2026-12-31"]
assert all(r.get("bundle") == "us_pce_gdp" for r in CAL["items"] if r["id"] in ("us_pce", "us_gdp")) and CAL["unannounced"] >= 1

# 준비 중 항목은 값 없이, 보류 목록은 빠짐없이
BL = E.load(E.G / "event_backlog.json")
assert E.check_backlog(G, CAL, AI, BL, BL) == [], E.check_backlog(G, CAL, AI, BL, BL)
assert {"kr_credit", "kr_jobs", "us_treasury", "tsmc_rev"} <= {g["id"] for g in G["planned"]} | {g["id"] for g in G["items"]}


def bl(want, fn):
    b = copy.deepcopy(BL)
    fn(b["items"])
    P = E.check_backlog(G, CAL, AI, b, BL)
    assert any(want in p for p in P), (want, P)


bl("보류 목록에 없어요: schedule:kr_cpi", lambda L: next(x for x in L if x["id"] == "schedule:kr_cpi").update(status="확인 끝"))
bl("지워졌어요", lambda L: L.pop(0))
bl("원문 주소가 필요", lambda L: L[0].update(status="확인 끝", resolved=True))
bl("resolved false", lambda L: L[0].update(resolved=True))

# 미검증 배지: 발표 기관 원문을 연 기록이 없으면 언론이 여럿이어도 미검증
B = E.badges(AI)
assert B == AI["badges"] and set(B.values()) <= set(E.BADGE)
x = copy.deepcopy(AI)
x["source_checks"] = AI["source_checks"][:3]     # 뒤에 더해지는 대조와 상관없이 첫 세 줄로 시험
B = E.badges(x)
assert B["kr_export10|12월 1~20일"] == B["kr_cpi|2026년 11월"] == B["bok|11월"] == "미검증"
assert B["us_retail|2026년 11월"] == B["ecb|12월"] == B["boj|12월"] == "부분 미확인", "원문에서 못 찾은 숫자가 있으면 부분 미확인"
x["source_checks"] = []
assert E.badges(x)["ecb|12월"] == E.badges(x)["boj|12월"] == "미검증"
broken("--stamp", lambda g, c, a: a["badges"].update({"kr_export10|12월 1~20일": "모름"}))
broken("원문을 연 것만", lambda g, c, a: a["source_checks"][0].update(source_tier="TIER_2_PRESS"))
broken("지난 source_checks", lambda g, c, a: a["source_checks"].pop(0), AI)
broken("지난 insight_log", lambda g, c, a: a["insight_log"].clear(), AI)
broken("해석 칸으로", lambda g, c, a: next(p for p in a["insight"]["points"] if p["kind"] == "사실").update(t="이익보다 앞날에 매긴 값이 낮아진 쪽에 가까워요."))
broken("limit", lambda g, c, a: a["insight"]["points"].append({"kind": "해석", "h": "가", "t": "나"}))

broken("PENDING_SOURCE 로 둬요", lambda g, c, a: g["planned"][0]["metrics"][0].update(v=0.5))
broken("bundles", lambda g, c, a: g["bundles"].clear())

# 결과가 나왔는데 풀이가 없는 발표만 찾아요
L = E.due(CAL, {"readings": []}, G, datetime(2027, 1, 13, 22, 29, tzinfo=E.KST))
assert not any(r["id"] == "us_cpi" for r in L) and any(r["id"] == "us_jobs" for r in L)
assert any(r["id"] == "us_cpi" for r in E.due(CAL, {"readings": []}, G, datetime(2027, 1, 13, 22, 30, tzinfo=E.KST)))

# 연결: 다가오는 일정과 날짜가 같고, 장부·수집·main 전용 목록에 들어 있음
# (진행 중인 조치의 날짜는 정책 레이더 tracks 의 dates 에서만 와요)
TR = {(d, s) for m in agenda.load("data/monitor_guide.json")["items"] for t in m.get("tracks") or [] for d, s in t.get("dates") or []}
for x in agenda.market():
    assert (x["d"], x["t"]) in TR or any(r["d"] == x["d"] for r in CAL["items"])
assert "events" in C.CATS and {p[0] for p in C.PLAN["events"]} >= {"data/event_calendar.json", "data/event_ai.json"}
F = C.Facts(DAY)
C._event_reads(F, AI)
C._event_dates(F, CAL)
assert F.v
assert {f"docs/data/event_{n}.json" for n in ("guide", "calendar", "ai", "backlog")} <= datasync.MAIN_ONLY and "docs/events.json" not in datasync.MAIN_ONLY
wf = (ROOT / ".github/workflows/indicators.yml").read_text(encoding="utf-8")
assert "collector/events.py ||" in wf and "docs/events.json" in wf
assert "/docs/events.json" in (ROOT / ".gitignore").read_text(encoding="utf-8")
print("ok 지표해석: 일정·국면·풀이·연결")
