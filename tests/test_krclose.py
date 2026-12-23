"""정규장 마감 값·코인 기간·브리핑 코인 등락 회귀 테스트 (2026-12-24). 네트워크 없음.
2026-12-23 저녁, 보드의 두산에너빌리티 등락률이 정규장 +7.71% 가 아니라 저녁 거래가 섞인 +10.21% 로 나온 일을 막는다."""
import json
import pathlib
import sys
import tempfile
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import krclose  # noqa: E402
import now_brief  # noqa: E402
import watch  # noqa: E402

T = lambda s: datetime.fromisoformat(s + "+09:00")  # noqa: E731
ROWS = [["034020", "두산에너빌리티", "P", 55900.0, 7.71, 1.0], ["000000", "값 없음", "P", None, None, None]]
IDX = [["코스피", "국내지수", "", 5223.44, 0.97, 50.0, "2026-12-23T15:31:00+09:00"]]
day = krclose.kospi_day(IDX)
assert day == "2026-12-23"

# 1) 마감 뒤·저녁 거래 앞에 받은 것만 남긴다
S = krclose.snapshot(ROWS, day, T("2026-12-23T15:32:00"), T("2026-12-23T15:32:40"))
assert S["rows"] == {"034020": [55900.0, 7.71]} and all(S[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url"))
for a, b in (("15:30:10", "15:32:00"), ("15:39:30", "15:40:10"), ("16:03:00", "16:03:30")):
    assert krclose.snapshot(ROWS, day, T(f"2026-12-23T{a}"), T(f"2026-12-23T{b}")) is None, (a, b)
assert krclose.snapshot(ROWS, day, T("2026-12-25T15:32:00"), T("2026-12-25T15:33:00")) is None, "휴장일에는 만들지 않는다"

# 2) 다음 장이 열릴 때까지만, 같은 거래일일 때만 쓴다
with tempfile.TemporaryDirectory() as t:
    p, q = pathlib.Path(t) / "c.json", pathlib.Path(t) / "i.json"
    p.write_text(json.dumps(S), encoding="utf-8")

    def at(now, traded="2026-12-23T20:15:00+09:00", updated=None):
        q.write_text(json.dumps({"updated": (T(updated or now)).isoformat(), "rows": [[*IDX[0][:6], traded]]}), encoding="utf-8")
        return krclose.load(T(now), p, q)[1]
    assert at("2026-12-23T20:50:00") == day and at("2026-12-24T07:30:00") == day
    assert at("2026-12-23T15:35:00") == "" and at("2026-12-24T10:00:00") == "", "장중에는 네이버 값 그대로"
    assert at("2026-12-24T18:00:00", "2026-12-24T18:00:00+09:00") == "", "새 거래일인데 마감 값을 못 받았으면 앞날 값을 쓰지 않는다"
    assert at("2026-12-24T18:00:00", updated="2026-12-24T09:00:00") == "", "지수 자료가 묵었으면 쓰지 않는다"
    assert at("2026-12-25T18:00:00") == day, "휴장일에는 마지막 마감 값"

# 3) 일봉의 마지막 날만 바꾼다(튜플·목록, 날짜 모양 두 가지)
shut = (S["rows"], day)
assert krclose.fix_rows([("20261222", 51900.0), ("20261223", 57200.0)], "034020", shut)[-1] == ("20261223", 55900.0)
assert krclose.fix_rows([["2026-12-23", 57200.0, 9]], "034020", shut) == [["2026-12-23", 55900.0, 9]]
old = [["2026-12-22", 51900.0, 9]]
assert krclose.fix_rows(old, "034020", shut) is old and krclose.fix_rows(old, "034020", ({}, "")) is old

# 4) 코인의 1주·1개월은 달력 날짜(7·30일), 주식은 거래일(5·20일)
from datetime import timedelta  # noqa: E402
d0 = datetime(2026, 1, 1)
rows = [[(d0 + timedelta(days=i)).strftime("%Y-%m-%d"), 100.0 + i] for i in range(400)]
c = [r[1] for r in rows]
chg = lambda n: watch.pct(c[-1], c[-1 - n])  # noqa: E731
coin, stock = watch.spans(rows, chg, "coin"), watch.spans(rows, chg, "us")
assert coin["5d"] == chg(7) and coin["20d"] == chg(30) and coin["250d"] == chg(365) and coin["1d"] == chg(1)
assert stock["5d"] == chg(5) and stock["250d"] == chg(250)
assert watch.spans(rows[-20:], chg, "coin")["20d"] is None and watch.spans([], lambda n: None, "coin")["5d"] is None

# 5) 지금 브리핑: 코인 등락은 두 곳 모두 24시간 값, 묵었으면 쓰지 않는다
now = T("2026-12-24T01:00:00")
cry = {"updated": "2026-12-23T15:50:00+00:00", "core": [{"s": "BTC", "krw": 1.0, "d1": 1.7}, {"s": "XRP", "krw": 1027.0, "d1": 4.2}]}
co = now_brief.coin24(cry, now)
assert co["XRP"] == (1027.0, 4.2) and now_brief.coin24({**cry, "updated": "2026-12-23T10:00:00+00:00"}, now) == {} == now_brief.coin24({}, now)
a = now_brief.part1(now, {}, co)
b = now_brief.part2({"items": [{"id": "XRP", "type": "coin", "name": "XRP (리플)", "chg": {"1d": -3.0}}]}, co)
assert "24시간 동안 1.7% 올랐고, 엑스알피는 1,027원으로 4.2% 올랐어요" in a and "4.2% 올랐어요" in b and "3%" not in b, (a, b)
print("정규장 마감 값·코인 기간·브리핑 코인 등락 테스트 통과")
