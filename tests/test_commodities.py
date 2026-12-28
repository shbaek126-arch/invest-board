"""원자재·산업(collector/commodities.py) 회귀 테스트 (2026-12-27 사용자 요청).   python3 tests/test_commodities.py
--fixture 를 붙이면 화면 테스트(test_commodities.mjs)가 쓰는 견본을 글로 내보내요."""
import copy
import json
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
import commodities as C  # noqa: E402
import datasync  # noqa: E402

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=C.KST)
G, AI = C.load(C.GUIDE), C.load(C.AI)


def days(n, f, end=date(2026, 12, 24)):
    out = []
    for k in range(n, -1, -1):
        d = end - timedelta(days=k)
        if d.weekday() < 5:
            out.append((d.isoformat(), round(f(k), 4)))
    return out


def ser(f):
    return [[f"{2024 + (m // 12)}-{m % 12 + 1:02d}", round(f(m), 1), 0] for m in range(0, 35)]


def docs():
    names = sorted({t for g in G["items"] for u in g["uses"] for t in u.get("trade", [])})
    ths = sorted({t for g in G["items"] for u in g["uses"] for t in u.get("themes", [])})
    y = {"전기기기": 50.1, "일반기계": 10.2, "컴퓨터": 400.0, "가전": -1.6, "자동차": 3.2}
    return {"trade": {"updated": "2026-12-01T00:00:00+00:00", "items": [{"name": n, "last_ym": "2026-11", "yoy": 5.0, "yoy3": y.get(n, 7.0), "streak": 2, "ser": ser(lambda m: 10 + m * .3)} for n in names]},
            "themes": {"groups": [{"name": "시험", "themes": [{"no": i, "name": n} for i, n in enumerate(ths)]}]},
            "perf": {"updated": "2026-12-24T07:00:00+00:00", "periods": ["1주", "1개월", "3개월", "6개월", "1년"], "bench": {"KOSPI": [1, 11.7, -25.2, -36, 31.3]},
                     "themes": {str(i): {"r": [1, 30, -27.5 if n == "전선" else -10, 0, 5]} for i, n in enumerate(ths)}},
            "ihist": {"dollar": [list(r) for r in days(200, lambda k: 106 - k * .05)]},
            "cards": {"cards": [{"id": "dollar", "as_of_timestamp": "2026-12-24T00:00:00+09:00", "max_age_hours": 120, "source_tier": "aggregator_api", "source_url": "https://a.example/d"}]}}


def prices(g, pages):
    if g["id"] == "corn":
        raise RuntimeError("응답 없음")
    slope = {"alu": .05}.get(g["id"], 0)
    return days(850, lambda k: 100 * (1 + slope * min(k, 100) / 20) + 3 * math.sin(k / 30))


def proxy(x):
    """은은 하루에 반토막(주식 나누기) 난 자리가 있고, 천연가스는 못 받아요."""
    if x["code"] == "DHHNGSP":
        raise RuntimeError("열쇠 없음")
    if x["monthly"]:
        return [(f"{y}-{m:02d}-01", 100 + m) for y in (2024, 2025, 2026) for m in range(1, 13) if (y, m) <= (2026, 11)]
    return days(850, lambda k: (200 if k > 500 else 100) * (1 + .05 * min(k, 100) / 20))


SNAP = {g["code"]: {"d": "2026-12-24", "v": {"SIcv1": 42.75, "TIOc1": 88.81}.get(g["code"], 100.0), "name": g["name"], "unit": ""} for g in G["items"] if g["hist"] == "list"}
SNAP["CMCU0"] = {"d": "2026-12-24", "v": 12017.57, "name": "구리(현물)", "unit": "USD/TONNE"}
SEED = {i: [list(r) for r in days(850, lambda k: 100 * (1 + s * min(k, 100) / 20) + 3 * math.sin(k / 30))] for i, s in (("copper", .05), ("gold", 0), ("wti", 0))}
D, H = C.build(G, SEED, {}, NOW, docs(), prices, SNAP, proxy)
FM = C.load(C.FIRMS)
FIN = {"financeInfo": {"trTitleList": [{"isConsensus": "N", "key": "202509"}, {"isConsensus": "N", "key": "202609"}, {"isConsensus": "Y", "key": "202612"}],
                       "rowList": [{"title": "매출액", "columns": {"202509": {"value": "10,000"}, "202609": {"value": "12,000"}, "202612": {"value": "99,999"}}},
                                   {"title": "영업이익", "columns": {"202509": {"value": "500"}, "202609": {"value": "-30"}, "202612": {"value": "9"}}}]}}
YEAR = {"financeInfo": {**FIN["financeInfo"], "trTitleList": [{"isConsensus": "N", "key": "202512"}],
                        "rowList": [{"title": "매출액", "columns": {"202512": {"value": "45,000"}}}, {"title": "영업이익", "columns": {"202512": {"value": "1,200"}}}]}}


def fin(u):
    if "/001680/" in u:      # 대상은 못 받은 것으로
        raise RuntimeError("응답 없음")
    return YEAR if u.endswith("annual") else FIN


LINES = {i: [tuple(r) for r in H[i]] for i in H}
PROF = {k: {"fin_y": [["2025.12", 2070.1, 707.0]], "fin_q": [["2025.09", 554.6, 177.1], ["2026.09", 983.6, 174.5]], "src": {"main": {"u": "https://www.sec.gov/x"}}} for k in FM["firms"] if k.startswith("us:")}
D["firms"], D["firms_bad"] = C.firms_of(FM, {}, NOW, LINES, fin, lambda k, m: [tuple(r) for r in H["copper"]] + [("2026-12-25", 1.0)], PROF)
for it in D["items"]:
    it["qy"] = C.quarter_yoy(LINES[it["id"]])
if "--fixture" in sys.argv:
    print(json.dumps(D, ensure_ascii=False))
    sys.exit()
by = {i["id"]: i for i in D["items"]}

# 1) 추세 이름
assert C.trend_of({"1m": 4, "3m": 9})[0] == "오름세" and C.trend_of({"1m": -4, "3m": 9})[0] == "쉬어 감"
assert C.trend_of({"1m": 4, "3m": -9})[0] == "반등 시도" and C.trend_of({"1m": 2, "3m": -9})[0] == "내림세"
assert C.trend_of({"1m": 9, "3m": 1})[0] == "옆걸음" and C.trend_of({"1m": 9, "3m": None}) == ("기록 부족", None)
assert C.trend_of({"1m": 0, "3m": 8}, 2.0)[0] == "옆걸음"

# 2) 앞 값은 달력 날짜로 찾고, 너무 멀면 메우지 않아요
R = [["2026-09-24", 10.0], ["2026-12-24", 12.0]]
assert C.back(R, "2026-12-24", 91, 10) == ["2026-09-24", 10.0] and C.back(R, "2026-12-24", 30, 7) is None
assert C.merge([["2026-12-01", 5]], [("2026-12-01", 6), ("2026-12-30", 9), ("2026-12-02", 0)], "2026-12-24") == [["2026-12-01", 6]]

# 3) 구리: 산업은 느는데 값은 내림. 값이 오르면 금액도 느는 품목은 판정에서 빼요
cu = by["copper"]
assert cu["price"]["dir"] == "down" and cu["read"]["tag"] == "산업은 느는데 값은 내림" and (cu["read"]["up"], cu["read"]["down"], cu["read"]["n"]) == (3, 0, 5)
assert cu["pair"]["names"] == ["전기기기"] and cu["same"]["n"] == 12 and cu["same"]["enough"] and cu["alt"]["v"] == 12017.57
steel = [t for u in by["iron"]["uses"] for t in u["trade"] if t["name"] == "철강"]
assert steel and all(t["linked"] for t in steel) and by["iron"]["read"]["n"] == 3
wire = cu["uses"][0]["themes"][0]
assert wire["name"] == "전선" and wire["rel3"] == -2.3 and wire["side"] == "same"      # 코스피도 함께 내렸으면 '약함'이 아니에요
assert set(C.READING) == {(a, b) for a in ("up", "down", "flat") for b in ("up", "down", "mixed")}

# 4) 못 받은 원자재: 채우지 않고 적어요
corn = by["corn"]
gas = by["gas"]
assert "gas" in D["errors"] and gas["price"]["trend"] == "기록 부족" and gas["read"]["resolved"] is False and gas["price"]["pos"] is None and "basis" not in gas["price"]
# 대신 쓰는 값: 지금 값은 거래소 값 그대로, 추세만 다른 값으로 재고 무엇인지 적어요
ag, fe = by["silver"]["price"], by["iron"]["price"]
assert ag["v"] == 42.75 and ag["dir"] == "down" and "SLV" in ag["basis"]["name"] and ag["basis"]["source_url"].endswith("/SLV/total") and ag["n"] < 400   # 나누기 앞의 값은 버려요
assert fe["v"] == 88.81 and fe["basis"]["date"] == "2026-11-01" and fe["chg"]["3m"] is not None and not fe["late"]
assert corn["price"]["dir"] == "down" and "corn" not in D["errors"]
assert "basis" not in by["copper"]["price"]
D2, _ = C.build(G, H, D, NOW + timedelta(days=5), docs(), lambda g, p: (_ for _ in ()).throw(RuntimeError("막힘")), {})
c2 = {i["id"]: i for i in D2["items"]}["copper"]
assert c2["price"]["date"] == "2026-12-24" and c2["ok_at"] == cu["ok_at"] and len(D2["errors"]) == len(G["items"])
D3, _ = C.build(G, {}, {}, NOW, docs(), lambda g, p: [], {})
assert all(i["price"] is None and i["source_tier"] == "PENDING_SOURCE" and i["resolved"] is False for i in D3["items"]) and D3["summary"] == []

# 5) 출처 네 칸, 확인 못 한 배경은 빈 값
F = ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")
assert all(i.get(f) for i in D["items"] for f in F) and all(D["base"][k].get(f) for k in ("trade", "theme") for f in F)
mac = {m["id"]: m for m in D["macro"]}
assert mac["dollar"]["resolved"] and mac["dollar"]["dir"] == "up" and mac["us10y"]["resolved"] is False and "v" not in mac["us10y"]

# 6) 실제 자료의 이름과 이어지는지
T = C.load(ROOT / "docs/themes.json")
if T.get("groups"):
    ok = {t["name"] for g in T["groups"] for t in g["themes"]}
    bad = sorted({t for g in G["items"] for u in g["uses"] for t in u.get("themes", [])} - ok)
    if bad:
        print("  (알림) 네이버 테마 이름이 바뀐 것:", bad)

# 연결되는 회사: 전망 칸은 빼고, 오늘 값은 쓰지 않고, 못 받으면 지난 숫자를 날짜까지 그대로
f1 = D["firms"]["kr:103140"]
assert f1["q"] == [["2025.09", 10000.0, 500.0, None], ["2026.09", 12000.0, -30.0, None]] and f1["y"][0][1] == 45000.0 and f1["px_d"] == "2026-12-24"
assert f1["co"]["copper"][0] == f1["co"]["copper"][1] >= 40 and f1["as_of_timestamp"].startswith("2026-09-30") and all(f1.get(f) for f in F)
assert D["firms"]["us:CDE"]["cur"] == "백만달러" and D["firms"]["us:CDE"]["source_tier"] == "primary_filing"
assert D["firms_bad"] == ["kr:001680"] and "kr:001680" not in D["firms"]


def boom(u):
    raise RuntimeError("막힘")


soon, b1 = C.firms_of(FM, D["firms"], NOW + timedelta(hours=2), LINES, boom, lambda k, m: [], PROF)
late, b2 = C.firms_of(FM, D["firms"], NOW + timedelta(hours=30), LINES, boom, lambda k, m: [], PROF)
assert soon["kr:103140"] == f1 and b1 == ["kr:001680"] and late["kr:103140"] == f1 and "kr:103140" in b2
assert C.quarter_yoy([(f"2025-{m:02d}-01", 10) for m in (7, 8, 9)] + [(f"2026-{m:02d}-01", 12) for m in (7, 8, 9)] + [("2026-10-01", 50)]) == {"2026.09": 20.0}
assert C.same_weeks(H["copper"][:50], H["copper"][:50]) is None
assert not C.check_firms(FM, G), C.check_firms(FM, G)
z = copy.deepcopy(FM)
z["items"]["copper"]["links"][0].update(rise="up", why="")
z["items"]["tin"]["insight"]["judge"] = "지금 분할 매수하세요."
z["items"].pop("soy")
z["firms"]["kr:103140"]["src"] = []
P = " / ".join(C.check_firms(z, G))
assert all(w in P for w in ("copper·kr:006260", "권유로", "대두", "kr:103140: 이름")), P

# 7) 글 점검: 지금 파일은 통과, 틀린 것은 잡아요
assert not C.check_guide(G) and not C.check_ai(AI, G), C.check_guide(G) + C.check_ai(AI, G)
b = copy.deepcopy(AI)
x = b["items"]["copper"]
x["why"][0]["src"] = ["없음"]
x["say"][0] = "구리(현물)는 5% 올랐어요."
x["paths"][0]["then"] = "지금 분할 매수하세요."
x["history"][0]["headline"] = "고친 글"
P = " / ".join(C.check_ai(b, G, AI))
assert all(w in P for w in ("근거 출처", "음성 문장", "권유로", "지난 history")), P
assert {"docs/commodity_ai.json", "docs/data/commodity_guide.json", "docs/data/commodity_firms.json"} <= datasync.MAIN_ONLY and "docs/commodities.json" not in datasync.MAIN_ONLY
W = (ROOT / "relay/worker.js").read_text(encoding="utf-8")
assert W.count('"/commodity_ai.json"') == 2 and '"/commodities.json"' in W and '"/data/commodity_guide.json"' in W and '"/data/commodity_firms.json"' in W
print("원자재·산업 테스트 통과")
