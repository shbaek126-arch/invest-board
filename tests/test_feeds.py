"""국채 입찰·관세 공식 문서·TSMC 매출(collector/feeds.py) 회귀 테스트 (2026-12-24). 네트워크 없음"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
import boardcheck  # noqa: E402
import corrections as C  # noqa: E402
import feeds as F  # noqa: E402

A = lambda d, t, b, **k: {"auction_date": d, "security_type": "Note", "security_term": t, "bid_to_cover_ratio": b, "high_yield": "4.100000", "inflation_index_security": "No", "floating_rate": "No", **k}  # noqa: E731
rows = [A("2027-01-12", "10-Year", "null"), A("2026-12-09", "9-Year 11-Month", "2.500000", original_security_term="10-Year"), A("2026-11-10", "10-Year", "2.400000"),
        A("2026-10-10", "9-Year 10-Month", "2.600000"), A("2026-09-10", "9-Year 11-Month", "2.700000"), A("2026-12-20", "10-Year", "9", inflation_index_security="Yes"),
        A("2026-12-20", "2-Year", "3", floating_rate="Yes"), A("2026-12-01", "2-Year", "2.610000")]
t = {x["id"]: x for x in F.treasury(rows, "2026-12-23")}
assert set(t) == {"ust10", "ust2"} and t["ust10"]["v"] == "2.50배" and t["ust10"]["sub"] == "12월 9일(미국 날짜) 입찰 · 낙찰 금리 4.100% · 앞선 3번 평균 2.57배"
assert "평균" not in t["ust2"]["sub"], "견줄 입찰이 모자라면 평균을 말하지 않는다"
try:
    F.treasury([A("2026-12-09", "10-Year", "null")], "2026-12-23")
    raise SystemExit("결과가 없는데 값을 냄")
except ValueError:
    pass

now = datetime(2026, 12, 24, 9, tzinfo=F.KST)
D = lambda n, title, d="2026-12-01", **k: {"document_number": n, "title": title, "publication_date": d, "html_url": f"https://www.federalregister.gov/documents/{n}", **k}  # noqa: E731
T = F.tariff([D("1", "Adjusting Imports of Semiconductors Into the United States", "2026-12-10"), D("1", "Adjusting Imports of Semiconductors Into the United States", "2026-12-10"),
              D("2", "National Day of Something"), D("3", "Modifying Duties on Products of Korea", effective_on="2027-01-01"), D("4", "Tariff notice", html_url="https://evil.example/")], now)
assert [x["id"] for x in T] == ["fr1", "fr3"] and "반도체" in T[0]["n"] and "원문에서 확인" in T[0]["sub"] and "한국" in T[1]["n"] and "2027-01-01" in T[1]["sub"]

# 나라 이름만 다른 문서는 한 줄로 묶고 한국 원문을 잇는다. 설탕 물량 배정은 뺀다
P = "Notice in the Section 301 Investigation of Acts, Policies, and Practices of {} Relating to Structural Excess Capacity"
G = F.tariff([D("a", P.format("Japan")), D("b", P.format("Korea")), D("c", P.format("the European Union")), D("d", "Tariff-Rate Quota Allocations for Raw Cane Sugar"), D("e", P.format("Mexico"), "2026-12-16")], now)
assert [x["id"] for x in G] == ["fre", "frb"] and G[1]["sub"].startswith("한국을 포함해 3개") and G[1]["source_url"].endswith("/b") and "나라" not in G[0]["sub"] and "count" not in G[1]

R = {"出表日期": "1151217", "資料年月": "11511", "公司代號": "2330", "營業收入-當月營收": "561906541", "營業收入-上月營收": "586890319", "營業收入-去年當月營收": "343613802", "營業收入-去年同月增減(%)": "63.53"}
s = F.tsmc([{"公司代號": "1101"}, R])[0]
assert (s["n"], s["v"], s["period"], s["sub"]) == ("TSMC 11월 매출", "5,619억 대만달러", "2026-11", "1년 전보다 +63.5% · 앞 달보다 −4.3%") and s["as_of_timestamp"].startswith("2026-12-17")
try:
    F.tsmc([{**R, "營業收入-去年同月增減(%)": "6.3"}])
    raise SystemExit("어긋난 값을 받아들임")
except ValueError:
    pass

# 한 곳을 못 받으면 그곳만 지난 값·지난 날짜로 두고 실패를 남긴다
def boom():
    raise RuntimeError("막힘")


a = F.build({}, now, {"us_treasury": lambda: list(t.values()), "tariff": lambda: T, "tsmc_rev": lambda: [s]})
b = F.build(a, datetime(2026, 12, 25, 9, tzinfo=F.KST), {"us_treasury": boom, "tariff": lambda: [], "tsmc_rev": lambda: [s]})
assert not a["errors"] and b["items"]["us_treasury"] == a["items"]["us_treasury"] and b["ok_at"]["us_treasury"] == a["ok_at"]["us_treasury"] and b["errors"] == {"us_treasury": "RuntimeError"} and b["items"]["tariff"] == []
for L in a["items"].values():
    for x in L:
        assert all(x.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")) and not boardcheck.DIRECT.search(x["n"] + x["sub"])
for cat, n in (("liq", 2), ("earn", 1)):
    f = C.Facts(now.date())
    next(p for p in C.PLAN[cat] if p[0] == "feeds.json")[1](f, a)
    assert len(f.v) == n, cat
print("국채 입찰·관세 문서·TSMC 매출 테스트 통과")
