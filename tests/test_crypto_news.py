"""가상자산 기사 30일 보관: 최근 파일과 지난 파일로 나눠도 빠지는 기사가 없는지"""
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
try:
    import feedparser  # noqa: F401
except ImportError:
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import crypto  # noqa: E402

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def art(t, k="ETF"):
    return {"id": f"{t.timestamp():.0f}{k}", "title": "t", "url": "u", "time": t.isoformat(), "sum": "s", "k": [k], "nat": [], "coin": ["BTC"]}


recent, arc, writes, runs = [], [], 0, 0
for h in range(0, 24 * 45, 3):  # 45일 동안 3시간마다 수집, 기사도 3시간마다 하나
    now = T0 + timedelta(hours=h)
    if 24 * 20 < h < 24 * 22:  # 이틀 동안 수집이 멈춰도
        continue
    recent, new = crypto.split_news([art(now), art(now, "시장 흐름"), *recent], arc, now)
    runs += 1
    if new is not None:
        arc, writes = new, writes + 1
    ids = {x["id"] for x in recent} | {x["id"] for x in arc}
    want = [T0 + timedelta(hours=i) for i in range(0, h + 1, 3) if not 24 * 20 < i < 24 * 22 and h - i <= 24 * 30 - 24]
    assert all(art(t)["id"] in ids for t in want), (h, "빠진 기사")
assert min(x["time"] for x in arc) >= (now - timedelta(days=31)).isoformat()
assert not any(x["k"] == ["시장 흐름"] or "sum" in x for x in arc)
assert writes < runs / 3, (writes, runs)
assert crypto.split_news(recent, arc, now)[1] is None and crypto.split_news(recent, arc, now, force=True)[1]  # 파일이 없으면 꼭 만든다
print(f"가상자산 기사 보관 테스트 통과 (수집 {runs}번 중 지난 파일 저장 {writes}번)")
