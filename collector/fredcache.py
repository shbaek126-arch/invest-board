"""FRED(미국 연준 경제 자료) 값을 미리 받아 두기

FRED 는 GitHub 서버 가운데 일부(실행할 때마다 서버가 바뀜)에서 응답을 주지 않아요(2026-12-08 시험:
어떤 서버에선 0.1초, 어떤 서버에선 계속 무응답). 투자지표 작업은 2시간에 한 번뿐이라 막힌 서버에 걸리면
실업수당 청구·하이일드 스프레드를 계속 못 받았어요(2026-12-14 확인: 사실은 모든 서버에서 막힘 →
이제 우리 Cloudflare 워커 /fred 를 거쳐 받아요, get_csv). 그래서 10분마다 도는 뉴스 수집 작업이
6시간이 지난 시리즈만 짧게 한 번 시도해서 data/fred_cache.json 에 넣어 두고,
투자지표(indicators.py)는 FRED 가 안 될 때 이 값을 써요. 막힌 서버면 바로 그만둬요(수집을 늦추지 않음).

  python collector/fredcache.py
"""
import csv
import io
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "fred_cache.json"
SERIES = {"ICSA": 3, "BAMLH0A0HYM2": 3, "CPIAUCSL": 4, "UNRATE": 4}   # 시리즈: 받을 햇수
EVERY = timedelta(hours=6)
UA = {"User-Agent": "Mozilla/5.0 (invest-board indicators)"}


def relay_base():
    """화면이 쓰는 Cloudflare 워커 주소(docs/config.json 의 relay)."""
    try:
        return json.loads((ROOT / "docs" / "config.json").read_text(encoding="utf-8")).get("relay", "").rstrip("/")
    except Exception:
        return ""


def get_csv(sid, start, timeout=(4, 8), direct=True):
    """FRED csv 글자를 받아요. GitHub 서버에선 FRED 가 응답을 안 줘서(2026-12-08~14 매번 시간 초과)
    먼저 우리 Cloudflare 워커(/fred)를 거쳐 받고, 안 되면 FRED 에 바로 물어봐요.
    워커가 아직 옛 버전이면 csv 대신 로그인 화면·오류가 오니, 첫 줄이 날짜 머리글인지 확인해요."""
    last = None
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:   # 공식 API(api.stlouisfed.org, 무료 키). 그래프 주소와 다른 서버라 막히지 않기를 기대 (2026-12-14)
        try:
            r = requests.get("https://api.stlouisfed.org/fred/series/observations",
                             params={"series_id": sid, "api_key": key, "file_type": "json", "observation_start": start},
                             headers=UA, timeout=timeout)
            r.raise_for_status()
            obs = r.json().get("observations") or []
            lines = [f"{o['date']},{o['value']}" for o in obs if o.get("value") not in (None, "", ".")]
            if lines:
                return f"observation_date,{sid}\n" + "\n".join(lines) + "\n"
            raise ValueError("빈 자료")
        except Exception as e:  # noqa: BLE001
            last = RuntimeError(f"FRED API {type(e).__name__}")   # 오류 글에 키 든 주소가 나오지 않게 (공개 로그)
            print("  FRED API 실패:", sid, type(e).__name__, getattr(getattr(e, "response", None), "status_code", ""))
    base = relay_base()
    urls = ([f"{base}/fred?id={sid}&cosd={start}"] if base else []) + \
           ([f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}"] if direct else [])
    for u in urls:
        try:
            r = requests.get(u, headers=UA, timeout=timeout)
            r.raise_for_status()
            head = r.text[:40].lower()
            if not (head.startswith("observation_date") or head.startswith("date")):
                raise ValueError("csv 아님: " + r.text[:30].replace("\n", " "))
            return r.text
        except Exception as e:  # noqa: BLE001
            last = e
            print("  FRED 받기 실패:", u.split("?")[0], str(e)[:80])
    raise last or RuntimeError("FRED 주소 없음")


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
            text = get_csv(sid, start)
        except Exception as e:  # noqa: BLE001
            print("FRED 응답 없음 — 이번엔 그만둬요:", sid, str(e)[:80])
            break
        rows = []
        for row in list(csv.reader(io.StringIO(text)))[1:]:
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
