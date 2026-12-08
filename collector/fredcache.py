"""FRED(미국 연준 경제 자료) 값을 미리 받아 두기

FRED 는 GitHub 서버 가운데 일부(실행할 때마다 서버가 바뀜)에서 응답을 주지 않아요(2026-12-08 시험:
어떤 서버에선 0.1초, 어떤 서버에선 계속 무응답). 투자지표 작업은 2시간에 한 번뿐이라 막힌 서버에 걸리면
실업수당 청구·하이일드 스프레드를 계속 못 받았어요. 그래서 10분마다 도는 뉴스 수집 작업이
6시간이 지난 시리즈만 짧게 한 번 시도해서 data/fred_cache.json 에 넣어 두고,
투자지표(indicators.py)는 FRED 가 안 될 때 이 값을 써요. 막힌 서버면 바로 그만둬요(수집을 늦추지 않음).

  python collector/fredcache.py
"""
import csv
import io
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "fred_cache.json"
SERIES = {"ICSA": 3, "BAMLH0A0HYM2": 3, "CPIAUCSL": 4, "UNRATE": 4}   # 시리즈: 받을 햇수
EVERY = timedelta(hours=6)
UA = {"User-Agent": "Mozilla/5.0 (invest-board indicators)"}


def load():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main():
    c = load()
    now = datetime.now(timezone.utc)
    for sid, years in SERIES.items():
        got = (c.get(sid) or {}).get("t")
        if got and datetime.fromisoformat(got) > now - EVERY:
            continue
        start = (date.today() - timedelta(days=365 * years)).isoformat()
        try:
            r = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}", headers=UA, timeout=(4, 8))
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            print("FRED 응답 없음 — 이번엔 그만둬요:", sid, str(e)[:80])
            break
        rows = []
        for row in list(csv.reader(io.StringIO(r.text)))[1:]:
            try:
                rows.append([row[0], float(row[1])])
            except (ValueError, IndexError):
                pass
        if rows:
            c[sid] = {"t": now.isoformat(timespec="seconds"), "rows": rows}
            print("FRED 받음", sid, len(rows), "개, 마지막", rows[-1])
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
