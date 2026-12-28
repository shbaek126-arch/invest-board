"""관심 코인 모으기(coinpool.py): 목록 정리, 기호가 같은 다른 코인, 못 받은 값. 네트워크 없음"""
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
try:
    import feedparser  # noqa: F401
except ImportError:
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import coinpool as P  # noqa: E402

BASE = [b[0] for b in P.ALWAYS]
now = datetime.now(timezone.utc)
day = lambda n: (now - timedelta(days=n)).date().isoformat()  # noqa: E731

# 1) 목록: 기본 4종과 XLM 은 늘, 겹친 것과 모양이 틀린 것은 빼고, 40종까지
L = P.clean([{"id": "dogecoin", "s": "doge", "n": "도지코인"}, {"id": "bitcoin", "s": "BTC", "n": "x"}, {"id": "../x", "s": "A"}, {"id": "ok", "s": ""}, "x", {"id": "dogecoin", "s": "DOGE"}])
assert [x["id"] for x in L] == [*BASE, "dogecoin"] and L[-1] == {"id": "dogecoin", "s": "DOGE", "n": "도지코인"}, L
assert len(P.clean([{"id": f"c{i}", "s": f"C{i}"} for i in range(99)])) == P.MAX
src = (ROOT / "relay" / "worker.js").read_text(encoding="utf-8")
assert f"COIN_ALL_MAX = {P.MAX}" in src and all(f'["{i}", "{s}", "{n}"]' in src for i, s, n in P.ALWAYS), "워커와 같은 기본 목록·한도"

# 2) 카드: 업비트의 같은 기호가 다른 코인이면 원화 값·유의 표시·기사를 빌려 쓰지 않음
row = lambda i, s, n, p: {"id": i, "s": s, "n": n, "p": p, "h1": 0, "d1": 1, "d7": 2, "d30": 3, "mc": 1, "v": 1, "r": 9, "ath": -1, "sp": []}  # noqa: E731
art = lambda t, coin: {"id": t, "title": t, "url": "https://a.example/", "time": (now - timedelta(hours=2)).isoformat(), "k": ["ETF"], "coin": coin}  # noqa: E731
CR = {"updated": now.isoformat(), "kimchi": {"usdt_krw": 1400}, "etf": {"BTC": {"rows": [["2026-12-24", 5.0, {}]]}}, "dvol": {"BTC": [["2026-12-24", 60]]}, "deriv": {},
      "kr": {"px": {"DOGE": [70, 1.0, 5], "ABC": [1400000, 1.0, 5]}, "warn": ["DOGE", "ABC"], "names": {"DOGE": "도지코인", "ABC": "에이비씨"}},
      "news": [art("도지코인 결제 확대", ["DOGE"]), art("에이비씨 상장", ["ABC"]), art("Bitcoin ETF", ["BTC"])]}
px = {"rows": [[day(n), 0.1 if n > 90 else 0.05, 1] for n in range(400, -1, -1)]}
d = P.item({"id": "dogecoin", "s": "DOGE", "n": "도지코인"}, row("dogecoin", "DOGE", "Dogecoin", 0.05), CR, {"fund_y": 3.0}, px)
assert d["up"] and d["warn"] and d["krw"] == 70 and d["kimp"] == 0 and d["news1"] == 1 and "etf" not in d and d["fund_y"] == 3.0, d
assert d["d90"] == 0 or d["d90"] == -50, d
assert d["d180"] == -50 and d["d365"] == -50, d
x = P.item({"id": "abc-other", "s": "ABC", "n": "Another"}, row("abc-other", "ABC", "Another", 2.0), CR, None, None)
assert not x["up"] and not x["warn"] and "krw" not in x and x["news7"] == 0 and x["d90"] is None, x
b = P.item({"id": "bitcoin", "s": "BTC", "n": "비트코인"}, row("bitcoin", "BTC", "Bitcoin", 50000), CR, None, None)
assert b["etf"]["d1"] == 5.0 and b["dvol"] == 60 and b["news1"] == 1, b
f = P.item({"id": "fake-bitcoin", "s": "BTC", "n": "Fake"}, row("fake-bitcoin", "BTC", "Fake", 0.1), CR, None, None)
assert "etf" not in f and "dvol" not in f, "기호만 같은 코인에 비트코인 ETF 를 붙이지 않음"


# 3) 시세를 못 받으면 지난 카드와 지난 시각 그대로, 처음 보는 코인은 만들지 않음
def boom(*a, **k):
    raise RuntimeError("막힘")


P.C.get, P.C.log, P.time.sleep = boom, lambda *a: None, lambda s: None
old = {"items": {"dogecoin": {**d, "as_of_timestamp": "2026-12-01T00:00:00+00:00"}}}
I, PX = P.build(P.clean([{"id": "dogecoin", "s": "DOGE", "n": "도지코인"}, {"id": "new", "s": "NEW"}]), CR, old, {"items": {"dogecoin": px}})
assert list(I) == ["dogecoin"] and I["dogecoin"]["as_of_timestamp"].startswith("2026-12-01") and PX["dogecoin"] is px and "markets" in P.C.ERR

# 4) 시세만 되고 선물·일봉이 막히면 빈칸으로 두고 까닭을 남김
P.C.ERR.clear()
P.markets = lambda ids: {"dogecoin": row("dogecoin", "DOGE", "Dogecoin", 0.05)}
I, PX = P.build(P.clean([{"id": "dogecoin", "s": "DOGE", "n": "도지코인"}]), CR, {}, {})
g = I["dogecoin"]
assert g["p"] == 0.05 and g["fund_y"] is None and g["oi"] is None and g["d365"] is None and not PX and "px_dogecoin" in P.C.ERR and "none_bitcoin" in P.C.ERR, (g, P.C.ERR)
assert all(g[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")), "출처 네 칸"

# 5) 기사 검색: 고른 코인마다 하나씩
P.C.picks = lambda: [{"id": "dogecoin", "s": "DOGE", "n": "도지코인"}, {"id": "leo-token", "s": "LEO", "n": "LEO Token"}]
assert P.C.pick_queries() == ['"도지코인" 코인', '"LEO Token" crypto']
assert any(k == "LEO" and r.search("LEO Token burns") for k, _, r in P.C.coin_tags({}, []))
print("관심 코인 모으기 테스트 통과")
