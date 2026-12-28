"""미국 시가총액(주식 종류 여럿)·빚·환율 회귀 시험: python3 tests/test_uscap.py"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
from screener import us  # noqa: E402
from screener.rules import Checker, fx_note  # noqa: E402

us._TICK.update({"HEI": 1, "HEI-A": 1, "GOOGL": 2, "GOOG": 2, "NVDA": 3, "JPM": 4, "JPM-PC": 4, "META": 5, "XADS": 6, "XADSB": 6, "SPL": 7, "SPL-B": 7})


def fx(sh, eps, ni, form="10-K", dei=None, ltd=None, tag="LongTermDebtAndCapitalLeaseObligations", interest=133e6):
    """companyfacts 모양의 작은 자료 (4년)"""
    g = {}

    def put(name, unit, v, instant=False):
        L = []
        for y in range(2023, 2027):
            e = {"end": f"{y}-10-31", "form": form, "filed": f"{y}-12-20", "val": v}
            if not instant:
                e["start"] = f"{y - 1}-11-01"
            L.append(e)
        g[name] = {"units": {unit: L}}
    put("Revenues", "USD", 5426e6)
    put("OperatingIncomeLoss", "USD", 1342e6)
    put("NetIncomeLoss", "USD", ni)
    put("EarningsPerShareDiluted", "USD/shares", eps)
    put("WeightedAverageNumberOfSharesOutstandingBasic", "shares", sh)
    put("StockholdersEquity", "USD", 5122e6, True)
    put("CashAndCashEquivalentsAtCarryingValue", "USD", 237e6, True)
    put("LongTermDebtCurrent", "USD", 3e6, True)
    put("InterestExpense", "USD", interest)
    if ltd:
        put(tag, "USD", ltd, True)
    d = {"us-gaap": g}
    if dei:
        d["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"end": dei, "val": sh, "form": form}]}}}
    return us.build_fin(d)


def co(code, cap, px):
    return {"id": "us:" + code, "code": code, "cap": cap, "price": px}


def mxn(cur="MXN", conv=True):
    """ASR 모양: 페소로 적고 가장 늦은 해만 달러로도 바꿔 적은 20-F"""
    g = {}
    for tax_name, v, inst in (("Revenue", 3.4e10, False), ("ProfitLossFromOperatingActivities", 2.0e10, False), ("ProfitLossAttributableToOwnersOfParent", 1.403e10, False),
                              ("EquityAttributableToOwnersOfParent", 5.4e10, True), ("CashAndCashEquivalents", 2e10, True), ("CashFlowsFromUsedInOperatingActivities", 1.8e10, False)):
        L = []
        for filed in (2024, 2025, 2026):
            for y in (filed - 3, filed - 2, filed - 1):
                e = {"end": f"{y}-12-31", "form": "20-F", "filed": f"{filed}-04-20", "val": v * (1.1 ** (y - 2025))}
                if not inst:
                    e["start"] = f"{y}-01-01"
                L.append(e)
        g[tax_name] = {"units": {cur: L}}
        if conv:
            g[tax_name]["units"]["USD"] = [dict(L[-1], val=v / 18)]
    L = [{"end": f"{y}-12-31", "start": f"{y}-01-01", "form": "20-F", "filed": "2026-04-20", "val": 46.8} for y in (2022, 2023, 2024, 2025)]
    g["DilutedEarningsLossPerShare"] = {"units": {cur + "/shares": L}}
    return us.build_fin({"ifrs-full": g})


def fx_cases(spec):
    """다른 나라 돈으로 내는 실적: PER 0.5배(ASR) 되풀이 막기"""
    xml = "<Cube time='2026-12-24'><Cube currency='USD' rate='1.0695'/><Cube currency='MXN' rate='21.3220'/><Cube currency='CNY' rate='7.1433'/></Cube>"
    day, R = us.parse_ecb(xml)
    assert day == "2026-12-24" and abs(1 / R["MXN"] - 19.936) < 0.01 and R["EUR"] == 1.0695
    us._FX.clear()
    us._FX["ecb"] = (day, R)
    f = mxn()
    # 달러로 바꿔 적은 해가 섞여도 장부 통화 하나로 읽음
    assert f["cur"] == "MXN" and abs(f["ni"][-1] / f["ni"][-2] - 1.1) < 1e-6, f["ni"]
    cache = {}
    u = us.to_usd(f, cache)
    assert f["ni"][-1] == 1.403e10 and u["fx"]["date"] == day and cache["fx"]["MXN"]["src"] == us.ECB_URL   # 캐시의 원래 값은 그대로
    c = {"id": "us:ASR", "code": "ASR", "cap": 7.5717e9, "price": 252.39}

    def run(ff):
        ck = Checker(spec, "us")
        it = dict(c)
        ck.financial(it, ff, False)
        ck.valuation(it, ff, [("20251231", 250.0, 1, None), ("20241231", 240.0, 1, None)])
        it.update(checks=ck.out, tags=ck.tags, metrics=ck.metrics)
        fx_note(it, ff)
        return it
    a, raw = run(u), run(f)
    assert 10.5 < a["metrics"]["per"] < 11 and a["metrics"]["per_band"] is None, a["metrics"]
    assert a["metrics"]["rev_cagr"] == raw["metrics"]["rev_cagr"] and a["metrics"]["opm"] == raw["metrics"]["opm"]
    # 환율이 없으면 셈하지 않고, 다른 돈에 달러 표시를 붙이지 않음
    us._FX.clear()
    us._FX["ecb"] = ("", {})
    n = us.to_usd(mxn("ARS"), {})
    b = run(n)
    m = b["metrics"]
    assert n["fx_unk"] and m["per"] is None and m["pbr"] is None and m["ev_ebitda"] is None and b["fx_unk"] == "ARS"
    assert not [x for x in b["checks"] if x["k"] != "cap" and "$" in str(x["v"])]
    # 지난 환율은 7일 안에 받은 것만
    from datetime import date, timedelta
    for days, ok in ((3, True), (30, False)):
        us._FX.clear()
        us._FX["ecb"] = ("", {})
        old = {"cur": "MXN", "rate": 0.05, "date": (date.today() - timedelta(days=days)).isoformat(), "src": us.ECB_URL}
        assert bool(us.to_usd(f, {"fx": {"MXN": old}}).get("fx")) == ok
    us._FX.clear()
    # SEC 에 다음 해 실적이 없는 회사는 어느 해 실적인지 표시. 제출 기한 전이면 표시하지 않음
    old = us.old_fy
    assert old({"ends": ["2023-12-31", "2024-12-31"]}, "2026-12-28") == {"end": "2024-12-31", "label": "2024년 실적 기준"}
    assert old({"ends": ["2025-03-31"]}, "2026-12-28")["label"] == "2025년 3월 결산 실적 기준"
    assert not old({"ends": ["2025-12-31"]}, "2026-12-28") and not old({"ends": ["2024-12-31"]}, "2026-04-30") and not old({}, "2026-12-28")
    import review
    got = review.fin_out(dict(u, ends=["2020-12-31"]), "us")
    assert got["old"]["label"] == "2020년 실적 기준" and "old" not in review.fin_out(dict(u, ends=["2020-12-31"]), "kr")
    # 달러로 내는 회사는 건드리지 않음
    d = fx(24.4e9, 4.9, 120e9)
    assert d["cur"] == "USD" and us.to_usd(d, {}) is d


def main():
    # 헤이코: 보통주 5,531만 주만 센 193억 달러 -> 두 종류를 더한 값
    f = fx(139.3e6, 6.45, 909.9e6, ltd=2437e6)
    c = us.fix_cap(co("HEI", 19.2555e9, 348.14), f)
    assert 48e9 < c["cap"] < 49e9 and c["cap_list"] == 19.2555e9, c
    # 이미 고친 값은 다시 불어나지 않음
    assert us.fix_cap(dict(c), f)["cap"] == c["cap"]
    # 예전에 한 종류였던 회사의 묵은 주식 수는 '한 종류'의 근거가 아님
    assert us.fix_cap(co("HEI", 19.2555e9, 348.14), fx(139.3e6, 6.45, 909.9e6, dei="2020-12-01"))["cap"] > 48e9
    # 구글
    assert 3.5e12 < us.fix_cap(co("GOOGL", 1.96689e12, 292.91), fx(12.1e9, 10.8, 132e9))["cap"] < 3.6e12
    # 그대로 두는 회사: 한 종류, 우선주만 따로 있음, 목록이 이미 합계, 해외 회사(20-F, 주식예탁증서 비율이 다름), 주식 한 종류로 신고
    for code, cap, px, ff in (("NVDA", 3.4e12, 141.83, fx(50e9, 4.9, 120e9)), ("JPM", 8e11, 300, fx(5.4e9, 20, 55e9)),
                              ("GOOGL", 3.6e12, 292.91, fx(12.1e9, 10.8, 132e9)), ("XADS", 1e11, 90, fx(5.6e9, 2, 1e10, form="20-F")),
                              ("HEI", 19.2e9, 348.14, fx(139e6, 6.45, 909e6, dei="2026-12-14"))):
        x = us.fix_cap(co(code, cap, px), ff)
        assert x["cap"] == cap and "cap_list" not in x and "cap_unk" not in x, (code, x)
    # 10배가 넘게 어긋나면(주식 병합 등) 고치지 않고 확인 필요로 남김
    x = us.fix_cap(co("SPL", 1e9, 50), fx(1e9, 1, 1e9))
    assert x["cap"] == 1e9 and x["cap_unk"], x
    # 기준보다 작아 보여도 다른 종류가 있으면 재무를 볼 때까지 남김
    got = [c["code"] for c in us.admit([co("HEI", 1.2e9, 1), co("NVDA", 1.2e9, 1), co("JPM", 1.2e9, 1), co("GOOGL", 1e8, 1), co("META", 3e9, 1)], 2e9)]
    assert got == ["HEI", "META"], got

    # 빚: 이름이 다른 칸에서도 찾고, 못 찾으면 '순현금'이라고 하지 않음
    assert f["debt"][-1] == 2440e6 and not f["debt_unk"][-1], f["debt"]
    bad = fx(139.3e6, 6.45, 909.9e6)
    assert bad["debt_unk"][-1]
    assert not us.debt_missing(2.5e6, None, 1907e6) and not us.debt_missing(None, None, 1e9) and not us.debt_missing(736e6, 48.5e9, 126e9)
    spec = yaml.safe_load((ROOT / "collector" / "screen_spec.yaml").read_text(encoding="utf-8"))
    for ff, val in ((f, 237e6 - 2440e6), (bad, None)):
        ck = Checker(spec, "us")
        it = us.fix_cap(co("HEI", 19.2555e9, 348.14), ff)
        ck.financial(it, ff, False)
        ck.valuation(it, ff, [])
        assert ck.metrics["net_cash"] == val and "순현금 기업 우대" not in ck.tags, ck.metrics
        assert 53 < ck.metrics["per"] < 54, ck.metrics["per"]
        assert (ck.metrics["ev_ebitda"] is None) == (val is None) and (ck.metrics["roic"] is None) == (val is None)
    clean = fx(24.4e9, 4.9, 120e9, interest=1e5)
    ck = Checker(spec, "us")
    ck.financial(co("NVDA", 3.4e12, 141.83), clean, False)
    assert "순현금 기업 우대" in ck.tags
    # 옛 캐시는 새것으로 치지 않음
    assert not us.fin_fresh({"t": "2099", "f": {}}, "2026") and us.fin_fresh({"t": "2099", "f": f}, "2026") and not us.fin_fresh(None, "2026")
    fx_cases(spec)
    print("test_uscap 통과")


main()
