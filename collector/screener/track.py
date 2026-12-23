"""재검색 상태와 드나든 종목 (2026-12-23 사용자 요청)

- 시장마다 '언제 끝까지 다시 찾았는지'(markets)를 따로 적어요. 한쪽이 실패하면 지난 결과를 두되 날짜도 지난 날짜 그대로예요.
- 공시를 못 읽은 회사는 통과가 아니라 '보류'(hold). 보류는 '빠짐'으로 세지 않아요.
- 들어오고 빠진 회사와 이유(changes)는 마지막으로 확인된 명단(base)과 견줘요.
"""
import json
import subprocess
from datetime import datetime
from pathlib import Path

from .common import KST

MAX_AGE_H = 24 * 9
KEEP = 120        # 드나든 기록을 남기는 수
RETRY_MAX = 4     # 덜 끝난 검색을 한 주에 자동으로 다시 하는 횟수(첫 실행 포함)
SRC = {"kr": "https://m.stock.naver.com/", "us": "https://www.nasdaq.com/market-activity/stocks/screener"}


def today(now):
    return now.astimezone(KST).date().isoformat()


def diff(mk, base, cur, held, why_in, why_out, now):
    """base·cur = {id: 이름}. why_out(id) -> (이유, 확실한가). 확실하지 않으면(자료를 못 받음) 빠졌다고 하지 않고 명단에 남겨요"""
    rows, keep = [], dict(cur)
    for i, nm in cur.items():
        if i not in base:
            rows.append({"d": today(now), "mk": mk, "id": i, "name": nm, "act": "in", "why": why_in(i)})
    for i, nm in base.items():
        if i in cur:
            continue
        if i in held:
            keep[i] = nm
            continue
        why, sure = why_out(i)
        if sure:
            rows.append({"d": today(now), "mk": mk, "id": i, "name": nm, "act": "out", "why": why})
        else:
            keep[i] = nm
    return rows, keep


def names(rows):
    return {mk: {c["id"]: c.get("name_kr") or c["name"] for c in rows if c["mk"] == mk} for mk in ("kr", "us")}


def first(name, key):
    """기록(base)이 아직 없을 때 견줄 명단: main 에 남아 있는, 공시까지 읽힌 마지막 결과(2026-12-16). 못 읽으면 None"""
    try:
        r = subprocess.run(["git", "show", f"HEAD:docs/{name}"], capture_output=True, cwd=Path(__file__).parent, timeout=60)
        d = json.loads(r.stdout)
        return (names(d[key]), d["updated"]) if r.returncode == 0 and d.get(key) else None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


def state(old, mk, ok, now, held=0, reason="", src=None, blank=0):
    """시장 하나의 재검색 상태"""
    prev = (old.get("markets") or {}).get(mk) or {}
    t = now.isoformat()
    s = {"ok": ok, "tried": t, "as_of_timestamp": t if ok else prev.get("as_of_timestamp") or old.get("updated"), "held": held,
         "max_age_hours": MAX_AGE_H, "source_tier": "aggregator_api", "source_url": SRC[mk]}
    if ok and src:
        s.update(source_url=src["url"], list=src["name"], backup=src["backup"])
    if ok and blank:
        s["blank"] = blank   # 보류 가운데 업종·상장 시기를 못 채운 곳
    if not ok:
        s.update({k: prev[k] for k in ("list", "backup", "blank") if k in prev})
        s.update(reason=reason[:160], held=prev.get("held", 0))
    return s


def retry(old, incomplete, now):
    """덜 끝난 검색을 몇 번째 했는지. 끝나면 0, 마지막 시도가 사흘 넘었으면(다음 주) 다시 1부터"""
    if not incomplete:
        return {"n": 0, "last": now.isoformat()}
    r = old.get("retry") or {}
    recent = r.get("last") and (now - datetime.fromisoformat(r["last"])).days < 3
    return {"n": (r.get("n", 0) if recent else 0) + 1, "last": now.isoformat()}


def due(d, now, gap_h=2):
    """자동으로 다시 찾을 차례인가 (health.py 가 매시간 물어봐요)"""
    r = d.get("retry") or {}
    if not 0 < r.get("n", 0) < RETRY_MAX or not r.get("last"):
        return False
    return (now - datetime.fromisoformat(r["last"])).total_seconds() >= gap_h * 3600


def incomplete(markets):
    return any(not m.get("ok") or m.get("held") for m in markets.values())
