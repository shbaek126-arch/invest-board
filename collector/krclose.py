"""국내 종목의 정규장 마감 값 -> docs/market/kr_close.json (AI 없음)

네이버 시세는 15:40(KST) 뒤 넥스트레이드 저녁 거래까지 반영해 계속 움직인다. 예를 들어 2026-12-23
두산에너빌리티는 정규장 +7.71% 로 끝났는데 저녁에는 +10.21% 로 나왔다. 그날의 등락을 말하는 화면·브리핑이
저녁 값을 '마감'처럼 쓰지 않도록, 장이 끝나고 저녁 거래가 열리기 전(15:31~15:40)에 받은 값을 따로 남겨 두고
다음 장이 열릴 때까지 그 값을 쓴다. 그 사이에 못 받은 날은 추정하지 않고 '저녁 거래 포함'으로 둔다.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "market" / "kr_close.json"
IDX = OUT.with_name("idx.json")
KST = timezone(timedelta(hours=9))
SRC = "https://m.stock.naver.com/api/stocks/marketValue/KOSPI"
SNAP = (15 * 60 + 31, 15 * 60 + 40)   # 이 사이(분)에 받은 값만 정규장 마감 값으로 본다
AFTER = SNAP[1]                       # 저녁 거래가 열리는 시각
PRE = 8 * 60                          # 다음 날 아침 거래가 열리는 시각


def _min(t):
    return t.hour * 60 + t.minute


def kospi_day(rows):
    """지수표의 코스피 거래일(YYYY-MM-DD). 휴장일이면 앞 거래일이 나온다"""
    return next((str(r[6])[:10] for r in rows or [] if r[0] == "코스피" and r[6]), "")


def in_window(now):
    return now.weekday() < 5 and SNAP[0] <= _min(now) < SNAP[1]


def snapshot(rows, day, start, end):
    """받기 시작한 때와 끝난 때가 모두 마감 뒤·저녁 거래 앞이고 오늘이 거래일일 때만 만든다. 아니면 None"""
    if not rows or not in_window(start) or not in_window(end) or start.date() != end.date() or day != end.date().isoformat():
        return None
    return {"asof": day, "taken": end.isoformat(timespec="seconds"), "as_of_timestamp": f"{day}T15:30:00+09:00", "max_age_hours": 96,
            "source_tier": "aggregator_api", "source_url": SRC, "resolved": True,
            "rows": {r[0]: [r[3], r[4]] for r in rows if r[3] is not None and r[4] is not None}}


def phase(now=None):
    """regular: 네이버 값이 정규장 값 / after: 저녁·이른 아침 거래가 섞였을 수 있음"""
    now = now or datetime.now(KST)
    m = _min(now)
    return "regular" if now.weekday() < 5 and 9 * 60 <= m < AFTER else "after"


def load(now=None, path=OUT, idx=IDX):
    """지금 써야 하는 정규장 마감 값 {코드: [종가, 등락률]} 과 기준일. 쓸 때가 아니거나 없으면 ({}, "")"""
    now = now or datetime.now(KST)
    if phase(now) == "regular":
        return {}, ""
    try:
        s = json.loads(Path(path).read_text(encoding="utf-8"))
        i = json.loads(Path(idx).read_text(encoding="utf-8"))
        day, asof = kospi_day(i.get("rows")), s["asof"]
        if not day or day != asof or now < datetime.fromisoformat(s["taken"]):
            return {}, ""   # 오늘 마감 값을 못 받았으면 앞 거래일 값으로 메우지 않는다
        # 지수 자료가 묵었으면 그 사이 새 장이 열렸는지 알 수 없다(주말은 장이 없으니 그대로 쓴다)
        if now.weekday() < 5 and now.date().isoformat() > asof and _min(now) >= PRE \
                and now - datetime.fromisoformat(i["updated"]) > timedelta(hours=1):
            return {}, ""
        return s["rows"], asof
    except Exception:  # noqa: BLE001
        return {}, ""


def fix_rows(rows, code, shut):
    """일봉 [[날짜, 종가, ...], ...] 의 마지막 날이 그 마감일이면 종가만 정규장 값으로 바꾼 새 목록"""
    vals, asof = shut
    v = vals.get(code)
    if not v or not rows or str(rows[-1][0]).replace("-", "") != asof.replace("-", ""):
        return rows
    last = rows[-1]
    return [*rows[:-1], type(last)([last[0], v[0], *last[2:]])]
