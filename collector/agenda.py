"""📅 종목·시장 일정 모아 보기 (2026-12-22 사용자 요청) — 무료, AI 없음, 네트워크 없음

딥리서치·종합 점검·공시·규제 자료에 흩어져 있던 앞으로의 날짜를 docs/agenda.json 한 곳에 모아요(watch.yml 1시간마다).
  python collector/agenda.py

날짜를 셋으로 나눠 적어요. 섞어서 확정처럼 보이지 않게 하려는 거예요.
  day    날짜가 자료에 적혀 있음            month  달까지만 알려짐
  guess  지난해 같은 발표일로 짐작(ESTIMATE, resolved: false) — 회사가 날짜를 알린 것이 아님
미국 일정은 한국 시간 날짜로 바꿔 적어요. D-day 는 화면이 한국 날짜로 셈해요.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import events

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
KST = timezone(timedelta(hours=9))
AHEAD = 400        # 이 날수 앞까지만
GUESS_AHEAD = 120  # 짐작한 실적 발표일은 가까운 것만
# 시장 일정 날짜는 지표해석 일정표(events.py SCHED) 한 곳에만 적어요. 두 화면의 날짜가 어긋나지 않게 하려는 거예요
MARKET = {"fomc": ("금리", lambda p: "미국 기준금리 결정(FOMC) 발표", "한국 시간 새벽에 나와요"),
          "us_cpi": ("물가", lambda p: f"미국 소비자물가({p}분) 발표", "한국 시간 밤에 나와요"),
          "us_jobs": ("고용", lambda p: f"미국 고용보고서({p}분) 발표", "한국 시간 밤에 나와요"),
          "bok": ("금리", lambda p: "한국은행 기준금리 결정", "언론 보도로 확인한 날짜예요"),
          "genius": ("규제", lambda p: "미국 스테이블코인법(GENIUS) 발효", "규칙 전환이 시작되는 날이고 기관별 규칙 단계는 서로 달라요")}


def load(name):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def when(t):
    """딥리서치의 '언제' 글 -> (날짜, 정밀도). 지난 기간·범위·미확인은 None"""
    t = str(t or "")
    if re.search(r"미확인|수시", t):
        return None
    m = re.match(r"\s*(\d{4}-\d{2}-\d{2})(?!\s*~)", t)
    if m:
        return m[1], "month" if re.match(r"\s*\d{4}-\d{2}-\d{2}\s*이후", t) else "day"
    m = re.match(r"\s*(\d{4})(?:-|년\s*)(\d{1,2})(?:월)?(?=\D|$)", t)
    if m and 1 <= int(m[2]) <= 12:
        return f"{m[1]}-{int(m[2]):02d}", "month"
    return None


def later(d, prec, today):
    """앞으로의 일정만(달까지만 아는 것은 그 달이 끝날 때까지)"""
    lim = (today + timedelta(days=AHEAD)).isoformat()
    return (d >= today.isoformat() if prec != "month" or len(d) > 7 else d >= today.isoformat()[:7]) and d <= lim


def _mon(d):
    return int(d[:4]) * 12 + int(d[5:7])


def market():
    out = []
    for r in events.calendar_rows():
        if r["id"] in MARKET and r["prec"] == "day":
            kind, title, note = MARKET[r["id"]]
            out.append(dict(id="market", name="시장 공통", d=r["d"], prec="day", kind=kind, t=title(r["p"]), note=note, guess=r["guess"], tier=r["source_tier"], url=r["source_url"]))
    # 진행 중인 법안·조치의 공식 날짜(monitor_guide.json tracks 의 dates)
    for t in [t for x in load("data/monitor_guide.json").get("items") or [] for t in x.get("tracks") or []]:
        out += [dict(id="market", name="시장 공통", d=d, prec="day", kind="규제", t=s, note=t["stage"], guess=False, tier=t["source_tier"], url=t["source_url"]) for d, s in t.get("dates") or []]
    return out


def guesses(p, today):
    """지난해 실적 발표 공시일 + 1년. 가장 가까운 것 하나만"""
    ds = sorted({e["d"] for e in p.get("events") or [] if e.get("k") == "result" and not str(e.get("t")).startswith("[기재정정]")})
    for d in ds:
        try:
            y = date.fromisoformat(d)
            n = y.replace(year=y.year + 1)
        except ValueError:
            continue
        if today <= n <= today + timedelta(days=GUESS_AHEAD):
            return d, n.isoformat()
    return None


def build(now=None):
    now = now or datetime.now(KST)
    today = now.astimezone(KST).date()
    P = {f"{x['mk']}:{x['code']}": x for x in load("profile.json").get("items") or []}
    names = {}   # 화면 종목 id -> (이름, 프로필 열쇠)
    for s in ("current",):
        for c in load("watch_list.json").get(s) or []:
            names[c["id"]] = (c["name"], None if c["type"] == "coin" else "kr:" + c["id"] if c["type"] == "kr" else "us:" + (c.get("ticker") or c["id"].split(".")[0]))
    have = {v[1] for v in names.values()}
    for cid, c in (load("review_ai.json").get("cards") or {}).items():
        if cid not in have:
            names[c["code"]] = (c["name"], cid)
    have, out = {v[1] for v in names.values()}, market()
    for k, f in (load("data/staples_firms.json").get("firms") or {}).items():   # 🛒 필수소비재 업체(2026-12-29). 이미 있는 종목은 그 이름표를 그대로 써요
        sid = next((i for i, v in names.items() if v[1] == k), f["nv"])
        if k not in have:
            names[sid] = (f["name"], k)
        out += [dict(id=sid, name=f["name"], d=x["d"], prec="day", kind="실적", t=x["t"], note=f"한국 시간 {x['tm']}", guess=False, tier=x["source_tier"], url=x["source_url"], t_src=x["as_of_timestamp"]) for x in f.get("dates") or []]
    for sid, r in (load("watch_research.json").get("items") or {}).items():
        src = {s["id"]: s for s in r.get("sources") or []}
        nm = r.get("name") or (names.get(sid) or [sid])[0]
        for c in (r.get("aux") or {}).get("catalysts") or []:
            w = when(c.get("when"))
            if not w:
                continue
            s = next((src[i] for i in c.get("src") or [] if i in src), {})
            guess = "예상" in c["when"]
            out.append(dict(id=sid, name=nm, d=w[0], prec=w[1], kind=c.get("kind") or "일정", t=c["what"], note=c.get("note") or "", guess=guess,
                            tier=s.get("tier") or "PENDING_SOURCE", url=s.get("url"), t_src=r.get("t")))
    for sid, x in (load("watch_ai.json").get("items") or {}).items():
        for e in x.get("dates") or []:
            w = when(e.get("d"))
            if w:
                out.append(dict(id=sid, name=(names.get(sid) or [sid])[0], d=w[0], prec=w[1], kind="일정", t=e["what"], note="", tier="media_summary" if "dart" not in str(e.get("source")) and "sec.gov" not in str(e.get("source")) else "primary_filing",
                                url=e.get("source"), t_src=x.get("t")))
    for sid, (nm, key) in names.items():
        p = P.get(key)
        if not p:
            continue
        g = guesses(p, today)
        if g and not any(o["id"] == sid and "실적" in o["t"] and abs(_mon(o["d"]) - _mon(g[1])) <= 1 for o in out):
            out.append(dict(id=sid, name=nm, d=g[1], prec="day", guess=True, kind="실적", t="실적 발표(예상)", note=f"지난해 {g[0]} 발표를 보고 짐작한 날이에요. 회사가 알린 날짜가 아니에요", tier="ESTIMATE", url=None))
        for e in p.get("events") or []:
            end = (e.get("b") or {}).get("end")
            if any(o["id"] == sid and o["d"] == end for o in out):
                continue
            if e.get("k") == "contract" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(end or "")):
                out.append(dict(id=sid, name=nm, d=end, prec="day", kind="계약", t=f"공급계약 기간 끝: {(e['b'].get('what') or '내용 미확인')[:40]}", note="처음 계약 공시에 적힌 날이에요. 정정 공시로 바뀌었을 수 있어요", tier="primary_filing",
                                url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={e['rcp']}" if e.get("rcp") else e.get("u")))
    seen, rows = set(), []
    stamp = now.isoformat(timespec="seconds")
    for o in sorted(out, key=lambda o: (o["d"] if len(o["d"]) > 7 else o["d"] + "-99", o["name"])):
        k = (o["id"], o["d"], re.sub(r"\W", "", o["t"])[:14])
        if k in seen or not later(o["d"], o["prec"], today):
            continue
        seen.add(k)
        g = bool(o.pop("guess", False))
        rows.append({"id": o["id"], "name": o["name"], "d": o["d"], "prec": o["prec"], "guess": g, "kind": o["kind"], "t": o["t"], "note": o["note"],
                     "resolved": not g and bool(o.get("url")), "as_of_timestamp": o.get("t_src") or stamp, "max_age_hours": 24 * 14,
                     "source_tier": "ESTIMATE" if g else o["tier"], "source_url": o.get("url")})
    return {"updated": stamp, "items": rows}


def main():
    d = build()
    (D / "agenda.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/agenda.json", len(d["items"]), "건")


if __name__ == "__main__":
    main()
