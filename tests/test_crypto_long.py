"""가상자산 동향 긴 기간(3개월·6개월·1년): 기록이 모자라면 추정하지 않고 비우는지"""
import sys
import types
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
try:
    import feedparser  # noqa: F401
except ImportError:  # 뉴스 수집에만 쓰는 꾸러미라 계산 시험에는 없어도 돼요
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import crypto  # noqa: E402

END = date(2026, 12, 22)


def ser(n, f):
    return [[(END - timedelta(days=i)).isoformat(), f(i)] for i in range(n, -1, -1)]


full = ser(380, lambda i: 100.0 + i)  # 지금 100, i일 전 100+i
o = {"px": {"as_of_timestamp": "2026-12-22T00:00:00+00:00", "max_age_hours": 6, "source_tier": "aggregator_api", "source_url": crypto.PX_URL,
            "rows": {"BTC": full, "ETH": full, "XRP": full, "SOL": full[-100:]}},
     "etf": {"BTC": {"rows": [[d, 1.0, {}] for d, _ in full]}, "SOL": {"rows": [[d, 1.0, {}] for d, _ in full[-14:]]}},
     "stable": ser(380, lambda i: 300 - i / 10), "fng": [[d, 20, "Fear"] for d, _ in full]}
L = crypto.long_periods(o)
P = L["periods"]
assert list(P) == ["3개월", "6개월", "1년"]
assert all(L[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url"))
assert P["1년"]["px"]["BTC"] == crypto.pct(465.0, 100.0), P["1년"]["px"]
assert P["3개월"]["px"]["SOL"] is not None and P["6개월"]["px"]["SOL"] is None
assert "솔라나 가격은 6개월 전 기록이 없어" in P["6개월"]["text"]
assert P["3개월"]["etf"]["BTC"] == 90.0 and P["3개월"]["etf"]["SOL"] is None
assert P["3개월"]["stable"] == 90 and P["3개월"]["fng"] == [20, 20]
gap = [r for r in full if not "2026-09-01" <= r[0] <= "2026-09-30"]  # 90일 전(9/23) 앞뒤가 빈 기록
assert crypto.since(gap, 90) is None
E_ = crypto.long_periods({})
assert E_["periods"]["1년"]["px"]["BTC"] is None and E_["periods"]["1년"]["stable"] is None
print("가상자산 긴 기간 테스트 통과")
