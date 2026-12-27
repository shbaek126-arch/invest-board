"""코인 추적_1종(2026-12-27 사용자 요청) 회귀 테스트. 네트워크 없음."""
import copy
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
import cointrack as T  # noqa: E402
import datasync  # noqa: E402

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
AT = "2026-12-27T11:50:00+00:00"


def rows(f, n=400, vol=lambda i: 1e8):
    return [[(date(2026, 12, 27) - timedelta(days=n - 1 - i)).isoformat(), f(i), vol(i)] for i in range(n)]


def run(px, meta=None, old=None, now=NOW, kr=None, news=None):
    pool = {"items": {"abc": {"s": "ABC", "n": "가나코인", "mc": 5e9, "r": 40, "up": True, "warn": False, "as_of_timestamp": AT, **(meta or {})}}}
    pxs = {"items": {"abc": {"src": "OKX", "as_of_timestamp": AT, "rows": px}, "bitcoin": {"src": "OKX", "as_of_timestamp": AT, "rows": rows(lambda i: 100)}}}
    cry = {"updated": AT, "coins": [], "kr": kr or {"all": ["ABC", "BTC"], "warn": [], "events": []}, "news": news or []}
    return T.build(now, pool, pxs, cry, {}, old)


# 1) 오르는 코인: 온도가 높고 계속
up = run(rows(lambda i: 100 + i * .5))["items"]["abc"]
assert up["judge"]["v"] == "keep" and up["temp"]["y"]["v"] > 60 and up["health"]["st"] == "ok" and not up["obs"], up
assert all(up[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url"))
# 2) 1년 기록이 없으면 연간 온도를 비우고 지어내지 않아요
s = run(rows(lambda i: 100 + i, 120))["items"]["abc"]
assert s["temp"]["y"]["v"] is None and s["temp"]["m"]["v"] is not None and s["judge"]["v"] == "keep"
# 3) 기록이 없거나 오래되면 보류
assert run([])["items"]["abc"]["judge"]["v"] == "hold" and run([])["items"]["abc"]["source_tier"] == "PENDING_SOURCE"
late = run(rows(lambda i: 100), now=NOW + timedelta(days=5))["items"]["abc"]
assert late["judge"]["v"] == "hold" and late["health"]["st"] == "late"
# 4) 유의 지정은 기록이 모자라도 중단 검토. 시가총액·거래 마름도 심각
assert run([], {"warn": True})["items"]["abc"]["judge"]["v"] == "stop"
assert run(rows(lambda i: 100), {"mc": 1e7})["items"]["abc"]["judge"]["v"] == "stop"
dry = run(rows(lambda i: 100, vol=lambda i: 1e8 if i < 369 else 1e7))["items"]["abc"]
assert dry["judge"]["v"] == "stop" and dry["obs"][0]["k"] == "vol"
half = run(rows(lambda i: 100, vol=lambda i: 1e8 if i < 369 else 4e7))["items"]["abc"]
assert half["judge"]["v"] == "keep" and half["obs"][0]["lv"] == "warn"
# 5) 길게 내린 코인: 주의가 셋 넘으면 점검, 90% 넘게 무너지면 중단 검토
dn = run(rows(lambda i: 100 - i * .2))["items"]["abc"]
assert dn["judge"]["v"] == "check" and {o["k"] for o in dn["obs"]} >= {"year", "lag", "low"}, dn["obs"]
assert run(rows(lambda i: 100 * .993 ** i))["items"]["abc"]["judge"]["v"] == "stop"
# 6) 기사는 확인할 것으로만, 판정은 그대로
n = [{"title": "가나코인 해킹", "url": "https://a.example/1", "source": "시험", "time": AT, "coin": ["ABC"], "k": ["해킹·사고"]}] * 9
x = run(rows(lambda i: 100 + i * .5), news=n)["items"]["abc"]
assert x["judge"]["v"] == "keep" and [o["lv"] for o in x["obs"]] == ["watch"] and x["obs"][0]["resolved"] is False
# 7) 내리면서 늘어난 거래는 온기로 세지 않아요
f = run(rows(lambda i: 100 if i < 392 else 100 - (i - 391) * 3, vol=lambda i: 1e8 if i < 392 else 9e8))["items"]["abc"]["temp"]["w"]
assert f["v"] < 40 and next(p for p in f["parts"] if p[0] == "거래대금")[1] == 50
# 8) 날마다 한 줄. 같은 날은 고쳐 쓰고 지난 날은 그대로
a = run(rows(lambda i: 100 + i))
b = run(rows(lambda i: 100), old=copy.deepcopy(a))
c = run(rows(lambda i: 100), old=copy.deepcopy(a), now=NOW + timedelta(days=1))
assert len(b["log"]["abc"]) == 1 and len(c["log"]["abc"]) == 2 and c["log"]["abc"][0] == a["log"]["abc"][0]
# 9) 누가 고른 것인지는 적지 않아요. main 전용 파일 등록
assert set(a) == {"updated", "about", "items", "log"} and "docs/coin_track_ai.json" in datasync.MAIN_ONLY and "docs/coin_track.json" not in datasync.MAIN_ONLY
# 10) 보이토스 판단 형식
J = json.loads((ROOT / "docs/coin_track_ai.json").read_text(encoding="utf-8"))
assert not T.check(J), T.check(J)
for fix, want in ((lambda y: y.update(why=y["why"][:1]), "까닭"), (lambda y: y.update(headline="지금 매수하세요"), "권유"), (lambda y: y["why"][0].update(src=["zz"]), "출처"),
                  (lambda y: (y.update(v="stop"), [q.update(source_tier="media_summary") for q in y["sources"]]), "1차 자료")):
    K = copy.deepcopy(J)
    fix(K["items"]["ripple"])
    assert any(want in e for e in T.check(K)), want
print("코인 추적 테스트 통과")
