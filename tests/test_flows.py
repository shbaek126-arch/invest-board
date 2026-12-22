"""외국인·기관 순매수 상위의 기준일 회귀 테스트 (2026-12-22). 네트워크 없음.
그날 20:17 브리핑 때 기관 '오늘' 목록이 앞 거래일 금액 그대로였던 사고를 막는다."""
import json
import pathlib
import sys
import tempfile
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import briefing as B  # noqa: E402
import factbase as FB  # noqa: E402
import flows as F  # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


def item(code, qty, amt, day, est=False):
    return {"itemcode": code, "itemname": "종목" + code, "bizdateFrom": day, "bizdateTo": day, "accTradeVolume": str(qty),
            "accTradeAmount": str(amt), "nowPrice": "1000", "prevChangeRate": "-4.31", "estimated": est}


class Res:
    def __init__(self, j):
        self.j = j

    def json(self):
        return self.j


def got(day, qty=100, est=False):
    j = {"sections": {"buyRankList": [item("005930", qty, qty * 10**8, day, est)], "sellRankList": [item("000660", -qty, -qty * 10**8, day, est)]}}
    F.requests.get = lambda *a, **k: Res(j)
    return F.top("ORGANIZATION", "KOSPI", "DAY")[0]


K, Q = "ORGANIZATION-KOSPI-DAY", "FOREIGNER-KOSPI-DAY"
t = got("20261222")
check("기준일·매수·매도 읽기", t["asof"] == "20261222" and t["buy"][0][2] == 100 and t["sell"][0][0] == "000660", t)

T = {K: got("20261221"), Q: got("20261222", 7, est=True)}
F.mark_top(T, {}, "20261222")
check("앞 거래일 값이면 late·PENDING_SOURCE", T[K]["late"] and T[K]["status"] == "PENDING_SOURCE" and T[K]["resolved"] is False)
check("앞 거래일 금액 옆에 오늘 등락률을 두지 않음", T[K]["buy"][0][4] is None and T[Q]["buy"][0][4] == -4.31)
check("추정치는 ESTIMATE", T[Q]["status"] == "ESTIMATE" and T[Q]["resolved"] is False)
check("출처 4칸", all(T[K].get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))

T2 = {K: got("20261222")}
F.mark_top(T2, {K: T[K]}, "20261222")
check("날짜만 넘어가고 수량이 앞 거래일과 똑같으면 late", T2[K]["asof"] == "20261221" and T2[K]["late"])
T3 = {K: got("20261222", 55)}
F.mark_top(T3, {K: T2[K]}, "20261222")
check("새 값이 오면 풀림", T3[K]["status"] == "OK" and T3[K]["resolved"] and T3[K]["buy"][0][4] == -4.31)
T4 = {K: got("20261221")}
F.mark_top(T4, {}, "20261221")
check("장이 쉬는 날에는 최근 거래일 값이 정상", T4[K]["status"] == "OK")
T5 = {K: got("")}
F.mark_top(T5, {}, "20261222")
check("기준일이 없으면 추정하지 않고 미확인", T5[K]["asof"] is None and T5[K]["status"] == "PENDING_SOURCE")

with tempfile.TemporaryDirectory() as d:
    (pathlib.Path(d) / "flows.json").write_text(json.dumps({"investors": {}, "top_last": "20261222", "top": T}), encoding="utf-8")
    real, B.load = B.load, lambda f, dft=None: json.loads((pathlib.Path(d) / f).read_text(encoding="utf-8")) if f == "flows.json" else real(f, dft)
    m = B.money_bundle()["외국인·기관 순매수 상위 종목"]
    B.load = real
check("브리핑 묶음: 늦은 목록은 종목을 넘기지 않음", "순매수 상위" not in m[K] and "20261221" in str(m[K]), m[K])
check("브리핑 묶음: 추정치 주의", m[Q].get("주의") == "장중 추정치" and m[Q]["순매수 상위"], m[Q])

FL = {"top_last": "20261222", "top": T}
real, FB.load = FB.load, lambda f, dft=None: FL
at = datetime.fromisoformat
check("20:45 전에는 앞 거래일 값이 정상", FB.evening_lag("종목수급", {"asof": "20261221"}, at("2026-12-22T20:17:00+09:00")) is None)
check("20:45 뒤에도 앞 거래일 값이면 늦음(종목수급)", FB.evening_lag("종목수급", {"asof": "20261221"}, at("2026-12-22T20:51:00+09:00")))
check("20:45 뒤에도 앞 거래일 값이면 늦음(수급)", FB.evening_lag("수급", FL, at("2026-12-22T20:51:00+09:00")))
check("그날 값이면 정상", FB.evening_lag("종목수급", {"asof": "20261222"}, at("2026-12-22T20:51:00+09:00")) is None)
FB.load = real

if fails:
    sys.exit("실패: " + ", ".join(fails))
print("종목별 수급 기준일 테스트 통과")
