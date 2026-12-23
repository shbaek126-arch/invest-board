"""재검색 보류·드나든 종목·관찰 카드 자동 교체 회귀 테스트 (인터넷 없음)"""
import copy
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import cardswap as W  # noqa: E402
import discover as D  # noqa: E402
import review as R  # noqa: E402
from screener import common, kr, track, us  # noqa: E402

BAD = []


def check(name, ok, info=""):
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f" {info}"))
    if not ok:
        BAD.append(name)


NOW = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)

# ── 재검색 상태
old = {"updated": "2026-12-16T07:00:00+00:00"}
s = track.state(old, "us", False, NOW, reason="x")
check("실패한 시장은 지난 날짜를 그대로 둠", s["as_of_timestamp"] == old["updated"] and not s["ok"])
check("성공한 시장은 새 날짜", track.state(old, "kr", True, NOW)["as_of_timestamp"] == NOW.isoformat())
rows, base = track.diff("kr", {"a": "가", "b": "나", "c": "다", "e": "마"}, {"a": "가", "d": "라"}, {"b"}, lambda i: "통과",
                        lambda i: ("매출 줄어듦", True) if i == "c" else ("자료 없음", False), NOW)
check("들어옴·빠짐만 적고 보류·자료 없음은 빠짐이 아님", [(r["id"], r["act"]) for r in rows] == [("d", "in"), ("c", "out")], rows)
check("보류 회사는 견주는 명단에 남음", set(base) == {"a", "b", "d", "e"}, base)
o, t = {}, NOW
for _ in range(4):
    o = {"retry": track.retry(o, True, t)}
    t += timedelta(hours=3)
check("한 주 네 번까지만 다시 찾음", o["retry"]["n"] == 4 and not track.due(o, t))
check("다음 주에는 다시 1번부터", track.retry(o, True, t + timedelta(days=6))["n"] == 1)
check("두 시간이 지나야 다시 찾음", track.due({"retry": {"n": 1, "last": NOW.isoformat()}}, NOW + timedelta(hours=2)) and not track.due({"retry": {"n": 1, "last": NOW.isoformat()}}, NOW + timedelta(hours=1)))
check("오류 글의 인증 열쇠를 가림", "abc123" not in common.hide("https://x/api?crtfc_key=abc123&corp=1 실패"))

# ── 발굴: 공시를 못 읽으면 통과가 아니라 보류
spec = yaml.safe_load((ROOT / "collector/screen_spec.yaml").read_text(encoding="utf-8"))
ok = lambda k, s=3: {"k": k, "s": s, "t": k, "ok": True, "v": "1", "need": "1", "hard": True}  # noqa: E731


def co(i, extra):
    return {"id": i, "mk": "kr", "code": i[3:], "name": i, "market": "KOSPI", "metrics": {}, "checks": [ok("cap"), ok("roe")], "_x": extra}


def deep(c, _):
    c["checks"] += c["_x"]


keep = D.kr_deep, D.peer_check
D.kr_deep, D.peer_check = deep, lambda *a: None
U = [co("kr:1", [ok("delist", 1)]), co("kr:2", [{"k": "disc", "s": 1, "t": "DART", "ok": None, "v": "-", "need": "-", "hard": True}]), co("kr:3", []),
     co("kr:4", [ok("delist", 1), dict(ok("owner", 1), ok=False, v="2회", need="1회 이하")])]
r = D.finish("kr", spec, U, U, [], {"kr:9": ("시가총액 부족", True)})
D.kr_deep, D.peer_check = keep
check("공시를 읽은 회사만 통과", [c["id"] for c in r["passed"]] == ["kr:1"])
check("공시를 못 읽거나 중간에 실패하면 보류", [c["id"] for c in r["hold"]] == ["kr:2", "kr:3"])
check("빠진 이유에 값과 기준", r["why_out"]("kr:4") == ("owner: 2회 (기준 1회 이하)", True) and r["why_out"]("kr:9")[1], r["why_out"]("kr:4"))

# ── 투자검토: 공시를 못 읽은 후보
rv = spec["review"]
c = {"id": "kr:1", "code": "1", "name": "가", "g": {}}
real = kr.disclosures
kr.disclosures = lambda *a: ([], False)
check("새싹 후보도 공시를 못 읽으면 보류", R.kr_deep(dict(c), rv, spec)["unread"] is True)
kr.disclosures = lambda *a: ([{"d": "2026-12-01", "t": "최대주주변경", "who": "", "rcp": "1"}, {"d": "2026-11-01", "t": "최대주주변경", "who": "", "rcp": "2"}], True)
x = R.kr_deep(dict(c), rv, spec)
check("읽었으면 보류가 풀리고 위험 공시를 셈", x["unread"] is False and x["drop"] == ["최대주주 변경 2회"], x)
kr.disclosures = real

# ── 미국 예비 목록(네이버)
today = "2026-12-23"
S = lambda L, files=(): {"filings": {"recent": {"filingDate": [d for d, _ in L], "form": [f for _, f in L]}, "files": [{"filingFrom": f} for f in files]}}  # noqa: E731
check("거래소 등록 서류로 상장 연도를 읽음", us.listed_when(S([("2025-01-05", "S-1"), ("2025-03-10", "8-A12B"), ("2025-05-10", "10-Q")]), today) == (2025, False))
check("오래된 회사의 뒤늦은 등록 서류(채권 등)는 상장으로 안 봄", us.listed_when(S([("2019-03-01", "10-K"), ("2025-03-10", "8-A12B")]), today) == (None, True))
check("서류가 잘려 앞쪽을 모르지만 오래된 회사", us.listed_when(S([("2025-06-01", "4"), ("2026-02-01", "10-K")], ["1996-01-01"]), today) == (None, True))
check("가릴 수 없으면 비워 둠", us.listed_when(S([("2025-06-01", "4"), ("2026-02-01", "10-K")], ["2022-01-01"]), today) == (None, False) and us.listed_when({}, today) == (None, False))
check("금융업 번호: 은행·보험은 금융, 특허 사용료·리츠·제조는 아님", [us.is_fin(x) for x in ("6022", "6331", "6770", "6794", "6798", "3674")] == [True, True, True, False, False, False])
AP = lambda cap: [{"code": "AAPL", "price": 340.0, "cap": cap}]  # noqa: E731
check("시가총액 단위를 애플 주식 수로 맞춤", us.usd_unit(AP(4.96e12)) == 1 and us.usd_unit(AP(4.96e9)) == 1e3 and us.usd_unit(AP(4.96e6)) == 1e6)
try:
    us.usd_unit(AP(6.8e15))
    check("단위를 모르면 멈춤", False)
except RuntimeError:
    check("단위를 모르면 멈춤", True)
real = us.nasdaq_list, us.naver_list, us.submissions


def boom(*_):
    raise RuntimeError("시간 초과")


row = lambda c, **k: dict({"id": "us:" + c, "code": c, "sector": "", "industry": "", "ipoyear": None, "cap": 1e10}, **k)  # noqa: E731
us.nasdaq_list, us.naver_list = boom, lambda: [row("AAA"), row("BBB")]
ca = {"us_info": {"AAA": ["Technology", "Software", 2025]}}
L, src = us.universe(ca)
check("나스닥이 실패하면 네이버 목록 + 지난 업종·상장 연도", src["backup"] and L[0]["sector"] == "Technology" and L[0]["ipoyear"] == 2025 and L[1]["sector"] == "")
us.naver_list = boom
check("바로 뒤의 투자검토는 같은 목록을 다시 씀", us.universe(ca)[1]["name"] == src["name"])
us.submissions = lambda cik: dict(S([("2025-03-10", "8-A12B")]), sic="3674", sicDescription="Semiconductors") if cik == 1 else S([("2025-03-10", "8-A12B")])
info = {}
x1, x2 = us.fill(row("BBB", cik=1), info), us.fill(row("CCC", cik=2), info)
check("SEC 자료로 업종·상장 시기를 채움", x1["sector"] == "Semiconductors" and x1["ipoyear"] == 2025 and not x1["blank"] and "1" in info)
check("업종을 못 채우면 보류 표시, 다음에 다시 봄", x2["blank"] and "2" not in info)
us.submissions = boom
check("SEC 를 못 받아도 보류", us.fill(row("DDD", cik=3), info)["blank"])
check("숫자·공시를 넘어도 업종을 모르면 통과가 아님", D.read_ok({"checks": [{"k": "delist"}]}) and not D.read_ok({"checks": [{"k": "delist"}], "blank": True}))
us.nasdaq_list, us.naver_list, us.submissions = real
st = track.state({}, "us", True, NOW, held=3, src=us.SRC_NV, blank=2)
check("어느 목록을 썼는지 남김", st["list"] == "네이버 해외주식" and st["backup"] and st["blank"] == 2 and "naver" in st["source_url"])


# ── 카드 교체
item = lambda i, sc=70, **k: dict({"id": i, "mk": i[:2], "name": i, "score": sc, "cautions": [], "drop": [], "unread": False, "cand": True, "links": [["네이버", "https://x"]], "q": {"ytd_yoy": 40.0, "rev_yoy": 10.0}}, **k)  # noqa: E731
card = lambda n, st="관찰", d="2026-12-06", **k: dict({"name": n, "mk": "kr", "status": st, "buy_if": [{"t": "b", "met": True, "note": ""}], "quit_if": [{"t": "매출이 줄어듦", "met": False, "note": ""}],  # noqa: E731
                                                     "log": [{"d": d, "note": "관찰 카드 시작"}], "t": NOW.isoformat()}, **k)
mk = {"kr": {"ok": True, "as_of_timestamp": NOW.isoformat()}, "us": {"ok": False, "as_of_timestamp": "2026-12-16T00:00:00+00:00"}}
quit_ = [{"t": "매출이 줄어듦", "met": True, "note": "3분기 -52%"}]
AI = {"cards": {"kr:q": card("위험신호", quit_if=quit_), "kr:p": card("직접고름", quit_if=quit_, pin=True), "kr:l": card("보드요청", quit_if=quit_, log=[{"d": "2026-12-20", "note": "보드에서 요청해 관찰 카드 시작"}]),
                "kr:w": card("미달"), "kr:g": card("검토미달", "검토"), "kr:s": card("오래됨", d="2026-10-01", buy_if=[{"t": "b", "met": None}]), "kr:r": card("위험공시", "검토"),
                "kr:u": card("못읽음", quit_if=quit_), "us:x": card("미국", mk="us", quit_if=quit_), "kr:ok": card("그대로")},
      "past": {"kr:n5": {"name": "뺀곳", "until": "2026-12-01"}, "kr:n6": {"name": "쉬는곳", "until": "2026-12-20", "auto": True}}}
REV = {"markets": mk, "weak": {"kr:w": {"n": 2}, "kr:g": {"n": 3}, "kr:ok": {"n": 1}},
       "items": [item("kr:n1", 90), item("kr:n2", 80), item("kr:n3", 95, unread=True), item("kr:n4", 95, cautions=["a", "b"]), item("kr:n5", 99), item("kr:n6", 98), item("us:n9", 99)],
       "watch": [item("kr:q"), item("kr:p"), item("kr:l"), item("kr:w", cand=False, not_cand="매출 성장이 기준 아래"), item("kr:g", cand=False), item("kr:s"), item("kr:r", drop=["횡령·배임 등 공시"], risk=[{"d": "2026-11-11", "k": "crime", "t": "횡령ㆍ배임 혐의발생", "u": ""}]), item("kr:u", unread=True), item("us:x"), item("kr:ok", cand=False)]}
p = W.plan(REV, AI, NOW)
check("위험 공시 → 위험 신호 → 두 주 미달 순서로 3곳", [x["out"] for x in p["swaps"]] == ["kr:r", "kr:q", "kr:w"], [x["out"] for x in p["swaps"]])
sk = {x["id"] for x in p["skipped"]}
R = lambda *e: W.live_risk({"risk": [{"d": d, "k": k, "t": t} for d, k, t in e]}, NOW)  # noqa: E731
check("실질심사 '제외 결정'이 나온 뒤의 옛 공시는 위험으로 세지 않음", not R(("2026-02-02", "delist", "기타시장안내 (상장적격성 실질심사 대상 제외 결정)"), ("2026-01-13", "crime", "기타시장안내 (실질심사 대상여부 결정을 위한 조사기간 연장 안내)")))
check("제외 결정 뒤에 새로 나온 위험 공시는 셈", len(R(("2026-02-02", "delist", "상장적격성 실질심사 대상 제외 결정"), ("2026-11-01", "crime", "횡령ㆍ배임 혐의발생"))) == 1)
H = lambda t: kr.classify([{"d": NOW.date().isoformat(), "t": t, "rcp": "1"}])["ev"]["halt"]  # noqa: E731
check("무상증자·액면분할로 잠깐 멈춘 건 거래정지 이력이 아님", not H("주권매매거래정지 (무상증자)") and not H("주권매매거래정지 (액면분할)") and len(H("주권매매거래정지 (횡령ㆍ배임 혐의)")) == 1)
check("투자경고·관리종목 지정은 교체 이유", len(R(("2026-11-01", "warn", "투자경고종목 지정"), ("2026-11-02", "warn", "관리종목지정"))) == 2)
check("불성실공시 지정·지정 예고·1년 넘은 공시·CB 는 교체 이유가 아님", not R(("2026-11-11", "warn", "불성실공시법인지정"), ("2026-10-20", "warn", "불성실공시법인지정예고"), ("2025-03-01", "warn", "투자경고종목 지정"), ("2026-10-13", "mezz", "전환사채권발행결정")))
check("못 읽은 회사·재검색 실패한 시장은 판단하지 않음", {"kr:u", "us:x"} <= sk and "kr:s" in sk, sk)
check("직접 고른 카드는 빼지 않음", not {"kr:p", "kr:l"} & ({x["out"] for x in p["swaps"]} | sk))
check("대신할 후보는 확인된 곳만, 뺀 회사·쉬는 회사 제외", [x["id"] for x in p["swaps"][0]["options"]] == ["kr:n1", "kr:n2"], [x["id"] for x in p["swaps"][0]["options"]])
check("최근 분기가 크게 꺾였거나 확인 안 된 후보는 넣지 않음", [W.steady({"q": q}) for q in ({"ytd_yoy": 50, "rev_yoy": -65}, {"ytd_yoy": -5, "rev_yoy": 10}, {"ytd_yoy": None, "rev_yoy": 10}, None, {"ytd_yoy": 70, "rev_yoy": -11})] == [False, False, False, False, True])
T = {"매출액": {"2025/09": 157.0, "2026/09": 55.0, "2026/12E": 200.0}, "영업이익": {"2025/09": 68.0, "2026/09": -5.0}}
check("분기 표에서 추정치를 빼고 읽음", kr.fin_rows(T) == [["2025.09", 157.0, 68.0], ["2026.09", 55.0, -5.0]], kr.fin_rows(T))
check("후보가 없으면 그대로", not W.plan(dict(REV, items=[]), AI, NOW)["swaps"])


def tries(ai, pl):
    try:
        return W.apply(ai, REV, pl, NOW)
    except ValueError as e:
        return str(e)


p["swaps"][1].update({"in": "kr:n1", "in_why": "최근 1년 매출이 120% 늘고 흑자로 돌아섰어요."})
check("새 카드가 없으면 적용하지 않음", isinstance(tries(AI, p), str))
A2 = copy.deepcopy(AI)
A2["cards"]["kr:n1"] = card("새회사")
new, recs = tries(A2, p)
check("옛 카드는 past, 새 카드에 이동 기록", "kr:q" not in new["cards"] and new["past"]["kr:q"]["out"] == "자동 교체 → 새회사" and new["cards"]["kr:n1"]["log"][0]["note"].startswith("'위험신호' 대신 관찰 카드로 이동했어요"))
check("교체 기록에 뺀 이유·들어온 이유·출처", len(recs) == 1 and "3분기 -52%" in recs[0]["out_why"] and "120%" in recs[0]["in_why"] and all(recs[0].get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))
check("원본은 바뀌지 않음", "kr:q" in A2["cards"])
check("이번 주 한도에서 이미 바꾼 수를 뺌", len(W.plan(REV, new, NOW)["swaps"]) <= 2)
q = copy.deepcopy(p)
q["swaps"][1]["in"] = "kr:n3"
A3 = copy.deepcopy(A2)
A3["cards"]["kr:n3"] = card("못읽은곳")
check("공시를 못 읽은 회사로는 바꾸지 않음", isinstance(tries(A3, q), str))
check("음성 문장", W.lines(new, NOW) == ["관찰 카드를 위험신호에서 새회사로 바꿨어요. 위험 신호가 확인됐어요."], W.lines(new, NOW))
check("조사", W.josa("산일", "으로", "로") == "로" and W.josa("파두원", "으로", "로") == "으로" and W.josa("RKLB", "은", "는") == "는")
k = W.weak({}, {"kr:w": {"cand": False}}, {"kr:w"}, NOW)
k = W.weak(k, {"kr:w": {"cand": False}}, {"kr:w"}, NOW + timedelta(hours=5))
check("같은 주에 다시 돌아도 한 번만 셈", k["kr:w"]["n"] == 1)
check("다음 주에도 미달이면 2", W.weak(k, {"kr:w": {"cand": False}}, {"kr:w"}, NOW + timedelta(days=7))["kr:w"]["n"] == 2)
check("조건에 다시 맞으면 지움, 못 읽었으면 그대로", not W.weak(k, {"kr:w": {"cand": True}}, {"kr:w"}, NOW) and W.weak(k, {"kr:w": {"cand": False, "unread": True}}, {"kr:w"}, NOW + timedelta(days=7)) == k)

if BAD:
    print("실패:", BAD)
    sys.exit(1)
print("재검색·보류·관찰 카드 교체 테스트 통과")
