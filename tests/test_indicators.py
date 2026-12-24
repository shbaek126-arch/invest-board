"""투자지표 카드의 출처 네 칸 (CLAUDE.md 필수 원칙 1·11). 바깥 접속 없이 돌아요."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
import indicators as I  # noqa: E402

FOUR = ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")
bad = 0


def check(name, ok):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", name)


check("모든 지표가 SOURCE 표에 있음", {s["id"] for s in I.SPECS} == set(I.SOURCE))
check("주소는 모두 https", all(u.startswith("https://") for _, us in I.SOURCE.values() for u in us))
ser = [((date(2026, 12, 22) - timedelta(days=n)).isoformat(), 100.0 + n) for n in range(300, -1, -1)]
cards = [{**I.build(sp, ser), **I.source_cols(sp["id"], ser[-1][0], {})} for sp in I.SPECS]
check("값이 있는 카드는 네 칸이 모두 참", all(c.get(k) for c in cards for k in FOUR))
check("기준 시각은 값의 날짜", all(c["as_of_timestamp"] == "2026-12-22T00:00:00+09:00" for c in cards))
import indicators_levels as LV  # noqa: E402
check("모든 지표에 높으면·적정하면·낮으면", set(LV.LEVELS) == {s["id"] for s in I.SPECS} and all([x["k"] for x in c["guide"]["levels"]] == ["high", "mid", "low"] and all(x["band"] and x["effect"] for x in c["guide"]["levels"]) for c in cards))
check("구간은 낮은 선 < 높은 선", all(cut is None or cut[0] < cut[1] for cut, _ in LV.LEVELS.values()))
check("지금 자리", [LV.level_of("cpi", v, None, 0) for v in (3.7, 2.0, 1.0, None)] == ["high", "mid", "low", None] and [LV.level_of("dollar", 100, p, 400) for p in (90, 50, 10)] == ["high", "mid", "low"])
check("기록이 반년도 안 되면 자리를 정하지 않음", LV.level_of("dollar", 100, 90, 100) is None)
m = I.source_cols("vix", None, {})
check("값이 없으면 PENDING_SOURCE, 시각을 지어내지 않음", m["status"] == "PENDING_SOURCE" and m["resolved"] is False and m["as_of_timestamp"] is None)

h = {}
real = I.fred, I.bls
I.fred = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("막힘"))
I.bls = lambda sid: [("2026-11-01", 4.0)]
I.monthly_src("UNRATE", "LNS14000000", "unrate", h)
x = I.source_cols("unrate", "2026-11-01", h)
check("예비 출처(미 노동부)로 받으면 그 주소와 등급", "LNS14000000" in x["source_url"] and x["source_tier"] == "primary_filing")
h.pop("_fetched")
I.fred = lambda *a, **k: [("2026-11-01", 4.0)]
I.monthly_src("UNRATE", "LNS14000000", "unrate", h)
check("원래 출처로 돌아오면 주소도 돌아옴", I.source_cols("unrate", "2026-11-01", h)["source_url"].endswith("/UNRATE"))
I.fred, I.bls = real
sys.exit(1 if bad else 0)
