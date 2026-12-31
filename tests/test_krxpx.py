"""거래소 확정 시세 회귀 테스트 (2026-12-31 사용자 요청). 네트워크 없음, 값은 지어낸 것.   python3 tests/test_krxpx.py [--fixture]"""
import json
import pathlib
import sys
from datetime import date, datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import krxpx as K  # noqa: E402
from boardcheck import DIRECT  # noqa: E402

fails, NOW = [], datetime(2026, 12, 31, 14, 0, tzinfo=K.KST)


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


days, d = [], date(2026, 12, 30)
while len(days) < 70:
    if d.weekday() < 5:
        days.append(d.strftime("%Y%m%d"))
    d -= timedelta(days=1)
days.reverse()

# 1) 지수: 기간별 변화, 코스피와 차이, 기록이 모자라면 비움
H = {x: {"KOSPI시리즈|코스피": 1000 + i, "KOSPI시리즈|건설": 100 + i, **({"테마지수|새지수": 50.0} if i > 60 else {})} for i, x in enumerate(days)}


def ix(g, n, v):
    return {"basDt": days[-1], "idxCsf": g, "idxNm": n, "clpr": str(v), "epyItmsCnt": "3", "trPrc": "5000000000", "lstgMrktTotAmt": "9", "lsYrEdVsFltRt": "-7.05", "yrWRcrdHgst": str(v * 1.2 if v != 169 else 200),
            "yrWRcrdHgstDt": "20260601", "yrWRcrdLwst": str(v * .8 if v != 169 else 100), "yrWRcrdLwstDt": "20261123"}


I = K.index_view(H, [ix("KOSPI시리즈", "코스피", 1069), ix("KOSPI시리즈", "건설", 169), ix("테마지수", "새지수", 50), ix("KRX시리즈", "K-샤프지수(1년)", .2)])
B = I["items"]["KOSPI시리즈|건설"]
check("1개월 변화", B["c"]["1m"] == round((169 / 149 - 1) * 100, 2) and B["ex"]["1m"] == round(B["c"]["1m"] - round((1069 / 1049 - 1) * 100, 2), 2), B)
check("기록이 모자라면 비움", B["c"]["1y"] is None and I["items"]["테마지수|새지수"]["c"]["1m"] is None and I["items"]["테마지수|새지수"]["c"]["1w"] == 0)
check("올해 범위 자리, 샤프지수는 뺌", B["pos"] == 69 and not any("샤프" in k for k in I["items"]))

# 2) ETF 갈래와 드나든 돈
for n, want in {"KODEX 200": "국내주식", "TIGER 미국S&P500": "해외주식", "KODEX 레버리지": "레버리지", "KODEX 200선물인버스2X": "인버스", "TIGER CD금리투자KIS(합성)": "금리·단기자금",
                "KBSTAR 국고채30년": "채권", "ACE KRX금현물": "금·원자재", "TIGER 엔비디아미국채커버드콜밸런스(합성)": "채권", "KODEX 은행": "국내주식", "SOL 조선TOP3플러스": "국내주식"}.items():
    check(f"갈래 {n}", K.kind(n) == want, K.kind(n))
W = days[-22:]
E = {x: {"A": [100.0, 1000 + 10 * i], "B": [100.0, 1000], "S": [100.0 if i < 10 else 50.0, 1000 if i < 10 else 2000], **({"N": [100.0, 500]} if i > 18 else {})} for i, x in enumerate(W)}


def ef(c, n, px, nav, aum, tv="200000000"):
    return {"srtnCd": c, "itmsNm": n, "bssIdxIdxNm": "", "clpr": str(px), "nav": str(nav), "fltRt": ".5", "trPrc": tv, "nPptTotAmt": str(aum)}


V, T = K.etf_view(E, [ef("A", "KODEX 200", 100, 100, 121000), ef("B", "TIGER 미국S&P500", 103, 100, 100000), ef("S", "KODEX 은행", 50, 50, 100000), ef("N", "SOL 새것", 100, 100, 50000)])
check("드나든 돈", T["A"]["f"] == {"1d": 1000, "1w": 5000, "1m": 20000} and T["B"]["f"]["1m"] == 0, T["A"]["f"])
check("쪼갠 날은 돈이 아님", T["S"]["f"]["1m"] == 0 and V["split"] == 1, T["S"]["f"])
check("새로 상장한 돈은 유입이 아님", T["N"]["f"]["1m"] == 0, T["N"]["f"])
check("벌어진 ETF", V["gaps"] == ["B"] and T["B"]["gap"] == 3.0, V["gaps"])

# 3) 선물·옵션
F = K.fut_view([{"prdCtg": "파생 선물 코스피200 (주간)", "itmsNm": "코스피200 F 202703", "clpr": "701.5", "sptPrc": "700", "opnint": "100", "trqu": "50"},
                {"prdCtg": "파생 선물 코스피200 (주간)", "itmsNm": "코스피200 F 202706", "clpr": "705", "sptPrc": "700", "opnint": "10", "trqu": "5"},
                {"prdCtg": "파생 선물 코스피200 (야간)", "itmsNm": "코스피200 F 202703", "clpr": "650", "sptPrc": "700", "opnint": "999", "trqu": "9999"},
                {"prdCtg": "파생 선물 금양", "itmsNm": "금양       F 202504 (  10)", "clpr": "0", "sptPrc": "9900", "opnint": "79482", "trqu": "0"}])
check("베이시스", F["basis"] == 1.5 and F["oi"] == 110 and F["n"].endswith("202703"), F)


def op(s, k, tv, oi, m="202701"):
    return {"prdCtg": "파생 옵션 코스피200", "itmsNm": f"코스피200 {s} {m}   {k}", "trPrc": str(tv), "opnint": str(oi), "iptVlty": "20"}


O = K.opt_view([op("C", "710.0", 100, 30), op("C", "720.0", 100, 90), op("P", "690.0", 300, 60), op("P", "680.0", 0, 0, "202702")])
check("풋÷콜", O == {"near": "202701", "pcv": 1.5, "pco": .5, "call": [720.0, 90.0], "put": [690.0, 60.0]}, O)
check("모르는 모양이면 비움", K.opt_view([]) is None and K.fut_view([]) is None)

# 4) 종목: 시장 폭과 상장주식 수
ST = [{"srtnCd": f"{i:06}", "itmsNm": f"견본{i}", "mrktCtg": "KOSPI" if i < 1500 else "KOSDAQ", "clpr": "1000", "vs": str((i % 3) - 1), "fltRt": ".1", "trqu": "1", "trPrc": "100", "lstgStCnt": "110" if i == 7 else "100",
       "mrktTotAmt": "100000"} for i in range(2100)]
S, BR, SH = K.stock_view(ST, {"1m": (days[-21], {f"{i:06}": 100.0 for i in range(2100)})})
check("시장 폭", BR["KOSPI"]["up"] == 500 and BR["KOSDAQ"]["down"] == 200, BR)
check("주식 수 변화", SH["1m"]["items"] == [["000007", "견본7", 10.0]], SH)

G = {"gold": K.goods_view({"금 1kg": {x: 100000.0 + i for i, x in enumerate(days)}}), "co2": K.goods_view({"KAU26": {x: 30000.0 for x in days}})}
z = lambda k: K.src(k, days[-1], NOW)  # noqa: E731
J = {"src": {k: z(k) for k in ("index", "etf", "fut", "opt", "gold", "bond", "stock")}, "index": I, "etf": {**V, "items": T}, "fut": {"d": days[-1], "now": F, "log": [[K.iso(days[-1]), F]]},
     "opt": {"d": days[-1], "now": O, "log": [[K.iso(days[-1]), O]]}, "goods": G, "bond": {"d": days[-1], "items": {"KRX 채권지수": {"v": 202.0, "ytm": 3.8, "dur": 5.1, "c": {k: None for k in K.SPANS}, "y": [3.5 + i * .01 for i in range(31)]}}},
     "breadth": {"d": days[-1], **BR}, "shares": SH, "updated": NOW.isoformat(), **z("stock"), "resolved": False, "errors": {"배출권": "Timeout"}}
C = {"d": days[-1], **z("stock"), "items": S}
check("자료 점검", not K.problems(J, C), K.problems(J, C))
if "--fixture" in sys.argv:
    print("@@" + json.dumps([J, C], ensure_ascii=False) + "@@")
    sys.exit()

# 5) 못 받았을 때: 열쇠와 주소가 글에 섞이지 않음
K.KEY, K.DEAD[0] = "SECRETKEY", __import__("time").time() + 60
K.time.sleep = lambda s: None


class Bad:
    def get(self, u, params=None, timeout=None):
        raise K.requests.ConnectionError(f"{u}?serviceKey={params['serviceKey']}")


K.HTTP = Bad()
try:
    K.call("index")
    check("실패는 알림", False)
except K.Fail as x:
    check("실패 글에 열쇠와 주소가 없음", str(x) == "ConnectionError", str(x))

# 6) 설명 글
g = json.loads((ROOT / "docs/data/krx_guide.json").read_text(encoding="utf-8"))["px"]
check("칸마다 설명", set(g) == {"idx", "etf", "drv", "gds", "brd"} and all(all(x.get(f) for f in ("about", "mean", "so", "judge", "care")) and len(x["flow"]) >= 2 for x in g.values()))
t = json.dumps(g, ensure_ascii=False)
check("권유 말투 없음", not DIRECT.search(t), DIRECT.search(t))
if fails:
    raise SystemExit("거래소 확정 시세 테스트 실패: " + ", ".join(fails))
print("거래소 확정 시세 테스트 통과")
