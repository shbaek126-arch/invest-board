"""📈 지표로 보는 인사이트(horizons.py): 기간별 스키마, 표본 부족 배지, 방향 판정, 덧붙이기만 하는 기록, 권유 말투.
python3 tests/test_horizons.py"""
import copy
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import corrections as C  # noqa: E402
import horizons as Z  # noqa: E402

E = Z.E
NOW = datetime(2026, 12, 23, 22, tzinfo=E.KST)
GUIDE, CAL = E.load(E.G / "event_guide.json"), E.load(E.G / "event_calendar.json")
SRC = {"max_age_hours": 24 * 60, "source_tier": "aggregator_api", "source_url": "https://example.com"}


def daily(f, n=400):
    return [[(date(2026, 12, 23) - timedelta(days=n - i)).isoformat(), f(i / n)] for i in range(n + 1)]


def data(**over):
    """모든 값이 1년 넘게 있는 지어낸 자료"""
    H = {"sp500": daily(lambda t: 100 + 20 * t), "kospi": daily(lambda t: 100 + 20 * t), "vix": daily(lambda t: 16), "usdkrw": daily(lambda t: 1300), "usdjpy": daily(lambda t: 150),
         "hy": daily(lambda t: 3), "us10y": daily(lambda t: 4), "kr3y": daily(lambda t: 3),
         "claims": [[(date(2026, 12, 19) - timedelta(days=7 * i)).isoformat(), 200000] for i in range(60)][::-1], "unrate": [[Z.back("2026-11", i) + "-01", 4.0] for i in range(14)][::-1]}
    H["cpi"] = H["kr_unrate"] = H["unrate"]
    H.update(kr_aa=daily(lambda t: .6), kr_short=daily(lambda t: .1))
    H.update(over)
    K = {k: {"ser": H.pop(k), "held": False, "as_of_timestamp": "2026-12-23T00:00:00+09:00", **SRC} for k in Z.KR_SRC if k in H}
    ind = {"cards": [dict(SRC, id=k, date="2026-12-23", as_of_timestamp="2026-12-23T00:00:00+09:00") for k in [*H, "export"]]}
    ev = {"series": [dict(SRC, id="us_jobs", name="늘어난 일자리", v=100, held=False, as_of_timestamp="2026-11-01T00:00:00+09:00", ser=[[Z.back("2026-11", i) + "-01", 100] for i in range(13)][::-1])]}
    ym = [Z.back("2026-11", i) for i in range(26)][::-1]
    trade = {"months": [{"ym": m, "exp": 100 if m < "2025-12" else 110} for m in ym], "items": [{"name": "반도체", "ser": [[m, 20, 1] for m in ym]}]}
    return ind, H, ev, trade, K


def reading(day):
    return {"readings": [{"id": "us_cpi", "event": "미국 소비자물가", "period": "가", "released": day, "sources": [{"source_tier": "TIER_1_OFFICIAL", "read": "본문"}]}]}


def run(d, ai=None, prev=None, guide=GUIDE, now=NOW):
    ind, H, ev, trade, kr = d
    r = Z.build(ind, H, ev, trade, guide, CAL, ai or reading("2025-12-01"), prev or {}, now, kr)
    assert Z.check(r, prev) == [], Z.check(r, prev)
    return r


# 스키마: 기간 다섯 개와 요청한 칸
full = run(data())
assert list(full["horizons"]) == ["1W", "1M", "3M", "6M", "1Y"]
for h, x in full["horizons"].items():
    assert {"horizon", "as_of", "included_count", "missing_or_pending_count", "direction_tag", "layer_rollup", "divergences", "next_checks"} <= set(x) and x["horizon"] == h
    assert list(x["layer_rollup"]) == ["price", "real", "credit"]
    # 기업어음 금리와 취업자 수는 어느 기간이든 준비 중이고, 줄마다 표본 부족 배지
    P = [p for y in x["layer_rollup"].values() for p in y["planned"]]
    assert {p["id"] for p in P} == {"kr_credit", "kr_jobs"} and all(p["label"] == "누적 표본 부족(보류 1건 포함)" for p in P)
    assert x["missing_or_pending_count"] == 2 and all(NOW.date().isoformat() <= c["d"] for c in x["next_checks"])
assert full["horizons"]["1Y"]["sample"] == {"ok": True, "badge": None, "why": []} and full["horizons"]["1Y"]["included_count"] == 13
assert full["horizons"]["1Y"]["direction_tag"] == "나아지는 쪽"
assert full["horizons"]["1W"]["layer_rollup"]["real"]["state"] == "short" and full["horizons"]["1W"]["sample"]["badge"] == "누적 표본 부족(보류 2건 포함)", "달마다 나오는 숫자로 한 주를 말하지 않아요"

# 풀이 기록이 짧으면 긴 기간에 배지
r = run(data(), reading("2026-11-26"))
assert [h for h, x in r["horizons"].items() if not x["sample"]["ok"]] == ["1W", "3M", "6M", "1Y"] and "보류" in r["horizons"]["1Y"]["sample"]["badge"]

# 자료가 짧으면 지난 값으로 메우지 않고 미확인으로 세고 판독을 보류
r = run(data(hy=daily(lambda t: 3, 40), kr_aa=daily(lambda t: .6, 40)))
x = r["horizons"]["1Y"]
hy = x["layer_rollup"]["credit"]["items"][0]
assert hy["state"] == "na" and hy["source_tier"] == "PENDING_SOURCE" and hy["resolved"] is False and x["direction_tag"] == "판독 보류" and x["missing_or_pending_count"] == 4
assert r["horizons"]["1M"]["layer_rollup"]["credit"]["state"] == "flat"
empty = Z.build({}, {}, {}, {}, {}, {}, {}, {}, NOW)
assert Z.check(empty) == [] and all(x["direction_tag"] == "판독 보류" and x["included_count"] == 0 and x["sample"]["badge"] for x in empty["horizons"].values())
old = data()
old[0]["cards"][0]["as_of_timestamp"] = "2026-09-01T00:00:00+09:00"
assert run(old)["horizons"]["1M"]["layer_rollup"]["price"]["items"][0]["state"] == "na", "묵은 값은 쓰지 않아요"

# 방향: 신용이 벌어지면 신용, 처음보다 올랐어도 고점에서 크게 밀렸으면 '나아짐'이 아님, 엔화 약세는 '나아짐'이 아님
assert run(data(hy=daily(lambda t: 3 + 2 * t)))["horizons"]["1Y"]["direction_tag"] == "미국 신용이 약해짐"
k = run(data(kospi=daily(lambda t: 100 + 200 * t if t < .6 else 130)))["horizons"]["1Y"]
ki = k["layer_rollup"]["price"]["items"][1]
assert ki["state"] == "mixed" and ki["from_high"] <= -20 and k["layer_rollup"]["price"]["state"] == "mixed" and any(v["a"] == "kospi" and v["b"] == "high" for v in k["divergences"]), ki
assert run(data(usdjpy=daily(lambda t: 100 + 60 * t)))["horizons"]["1Y"]["layer_rollup"]["price"]["items"][4]["state"] == "flat"
b = data()
b[3]["months"][-1]["exp"] = None
assert Z.exports(b[3], 1)[2] == "2026-10"
b[3]["months"][-3]["exp"] = None
assert Z.exports(b[3], 3) is None, "한 달이라도 비면 합계를 내지 않아요"
jump = data()
for m in jump[3]["months"]:
    m["exp"] = 100 if m["ym"] < "2025-12" else 200
jump[3]["items"][0]["ser"] = [[m["ym"], 20 if m["ym"] < "2025-12" else 110, 1] for m in jump[3]["months"]]
j = run(jump)["horizons"]["3M"]
assert j["layer_rollup"]["real"]["items"][3]["flags"] == [E.ODD_TAG] and any(v["b"] == "ex_semi" for v in j["divergences"])

# 세 표가 같은 칸을 쓰도록 견준 지표마다 처음·지금·흐름·읽는 법·기준이 있어요(2026-12-28 사용자 요청)
assert set(Z.READ) == {s[0] for s in Z.ITEMS} and set(full["how"]) == set(Z.LAYER)
for h, x in full["horizons"].items():
    for y in x["layer_rollup"].values():
        assert y["say"].endswith("요.")
        for i in y["items"]:
            assert i["what"] and (i["state"] not in Z.SEEN or all(i.get(k) for k in ("start_t", "start_at", "now_t", "now_at", "text", "read", "rule")) and len(i["ser"]) >= 2), (h, i)
    if h == "1W":   # 달마다 나오는 숫자는 견주지 않아도 최근 값과 여섯 달 흐름은 보여요
        assert all(i["now_t"] and len(i["ser"]) >= 6 and "read" not in i for i in x["layer_rollup"]["real"]["items"] if i["state"] == "none")
assert Z.people(47) == "+4만 7천 명" and Z.people(-6) == "-6천 명" and Z.people(0) == "0 명".replace(" ", "") and Z.people(1234) == "+123만 4천 명"
q = Z.pick([[str(i), 99 if i == 77 else -9 if i == 5 else i % 3] for i in range(300)])
assert len(q) <= 34 and {q[0][0], q[-1][0], "77", "5"} <= {"0", "299"} | {r[0] for r in q}

# '이렇게 되면 이렇게 돼요': 지금 어느 경우인지 고르고, 자료가 모자라면 고르지 않아요(2026-12-28 사용자 요청)
def cs(d, h="1Y"):
    return {k: v["case"]["id"] for k, v in run(d)["horizons"][h]["layer_rollup"].items()}


up, dn = daily(lambda t: 3 + 2 * t), daily(lambda t: 100 - 50 * t)
assert cs(data())["real"] == cs(data())["credit"] == "calm"
assert cs(data(hy=up))["credit"] == "us" and cs(data(kr_aa=daily(lambda t: .5 + .5 * t)))["credit"] == "kr" and cs(data(kr_aa=daily(lambda t: .5 + .5 * t), hy=up))["credit"] == "both"
assert cs(data(kospi=dn))["price"] == "only" and cs(data(kospi=dn, hy=up))["price"] == "spread" and cs(data(kospi=dn, usdkrw=daily(lambda t: 1000 + 500 * t)))["price"] == "won"
assert cs(data(vix=daily(lambda t: 15 + 40 * t)))["price"] == "early"
assert cs(data(), "1W")["real"] is None and "고르지 않았어요" in run(data())["horizons"]["1W"]["layer_rollup"]["real"]["case"]["why"]
for k, v in Z.HOW.items():
    ids = [c["id"] for c in v["flow"]]
    assert len(ids) == len(set(ids)) >= 4 and all(c["when"] and c["then"] and c["look"] for c in v["flow"]) and v["judge"], k
assert all(y["case"]["id"] is None for x in empty["horizons"].values() for y in x["layer_rollup"].values())

# 어긋나는 것과 배경도 같은 표: 제목·두 값·뜻·이어서 확인할 것이 빠지지 않아요(2026-12-28 사용자 요청)
n = 0
for d in (data(kospi=dn), data(kospi=dn, hy=up), data(kospi=dn, kr_aa=daily(lambda t: .5 + .5 * t)), data(hy=up), data(kospi=daily(lambda t: 100 + 200 * t if t < .6 else 130)), jump, (*data(kospi=dn)[:4], {})):
    for x in run(d)["horizons"].values():
        for v in x["divergences"]:
            n += 1
            assert all(v[k] for k in ("title", "mean", "look", "text")) and len(v["pair"]) >= 2 and all(a and b for a, b in v["pair"]), v
        assert all(b["read"].endswith("요.") and b["change"].endswith("%p") for b in x["background"])
assert n >= 10

# 국내 신용: 어느 나라 신용인지 이름을 바로 적고, 못 받으면 지난 값과 지난 날짜 그대로
assert run(data(kr_aa=daily(lambda t: .5 + .5 * t)))["horizons"]["1Y"]["direction_tag"] == "국내 신용이 약해짐"
assert run(data(kr_aa=daily(lambda t: .5 + .5 * t), hy=daily(lambda t: 3 + 2 * t)))["horizons"]["1Y"]["direction_tag"] == "미국·국내 신용이 약해짐"
assert Z.unrate_rows({"calendars": [{"periodDate": "20261231", "actualValue": 0.0, "isRelease": False}, {"periodDate": "20261130", "actualValue": 2.6, "isRelease": True}, {"periodDate": "20261031", "actualValue": 2.5, "isRelease": True}]}) == [["2026-10-01", 2.5], ["2026-11-01", 2.6]]
k1 = Z.kr_pack({"kr_aa": [["2026-12-21", .6], ["2026-12-22", .7]]}, {}, NOW)
k2 = Z.kr_pack({}, k1, NOW)
assert list(k1) == ["kr_aa"] and k2["kr_aa"]["held"] and k2["kr_aa"]["ser"] == k1["kr_aa"]["ser"] and k2["kr_aa"]["as_of_timestamp"].startswith("2026-12-22")
assert Z.kr_pack({"kr_aa": [["2026-12-19", .6], ["2026-12-20", .7]]}, k1, NOW)["kr_aa"]["held"], "앞선 날짜로 되돌아가지 않아요"
kn = run((*data()[:4], {}))["horizons"]["1Y"]
assert [i["state"] for i in kn["layer_rollup"]["credit"]["items"]] == ["flat", "na", "na"] and kn["direction_tag"] == "판독 보류"

# 기록은 주마다 한 줄, 뒤에만
again = run(data(), prev=full, now=NOW + timedelta(hours=2))
assert again["log"] == full["log"] and len(run(data(), prev=full, now=NOW + timedelta(days=7))["log"]) == 2
bad = copy.deepcopy(full)
bad["log"][0]["tags"]["1W"] = "바꿈"
assert any("지난 판독" in p for p in Z.check(bad, full))


def broken(want, fn):
    d = copy.deepcopy(full)
    fn(d["horizons"])
    assert any(want in p for p in Z.check(d)), (want, Z.check(d))


broken("기간 다섯 개", lambda h: h.pop("6M"))
broken("divergences", lambda h: h["1M"].pop("divergences"))
broken("배지가 안 맞아요", lambda h: h["1W"]["sample"].update(ok=True, badge=None))
broken("건수가", lambda h: h["1M"].update(missing_or_pending_count=0))
broken("권유로", lambda h: h["1M"].update(summary="지금 비중을 줄이세요"))

# 연결: 수집, 장부, main 에 커밋하지 않기
wf = (ROOT / ".github/workflows/indicators.yml").read_text(encoding="utf-8")
assert "collector/horizons.py ||" in wf and "docs/horizons.json" in wf and "/docs/horizons.json" in (ROOT / ".gitignore").read_text(encoding="utf-8")
F = C.Facts(date(2026, 12, 23))
C._horizons(F, full)
assert F.v and "horizons.json" in {p[0] for p in C.PLAN["events"]}
print("ok 기간별 인사이트: 스키마·표본 부족·방향·기록")
