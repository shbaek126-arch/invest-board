"""🎯 판정 성적 기록 (2026-12-22 사용자 요청) — 무료, AI 없음

보드가 내놓은 판정이 그 뒤 실제로 어떻게 됐는지 남겨요. 비서 브리핑의 '지난 조언 점검'은 글을 스스로 채점한 것이고,
여기는 규칙으로만 셈해요. 매일 장 마감 뒤 perf.yml 에서 한 번 돌아요.

  python collector/scoreboard.py            새 판정 적기 + 때가 된 판정의 결과 채우기 -> docs/score.json
  python collector/scoreboard.py --offline  시세를 받지 않고 적힌 것만 다시 셈

적는 것(갈래)
  discover  🔎 종목 발굴 '모든 조건 통과'에 처음 들어온 날
  review    🌱 투자검토 카드의 단계가 정해진 날(관찰·검토·투자 가능·보류)
  trigger   🚦 매수 검토 트리거가 새로 켜진 날
  techins   🔭 종목 감시의 RSI·OBV 판단 스탠스가 바뀐 날
결과: 판정한 날 종가부터 5·20·60거래일 뒤 등락, 같은 기간 시장(코스피·코스닥·나스닥·비트코인) 등락과의 차이.

지키는 것
  - 판정 줄은 한 번 적으면 고치거나 지우지 않아요. 결과 칸만 때가 되면 한 번 채워요.
  - 판정한 때보다 앞선 시세로 셈해요(판정 시각 전에 끝난 마지막 거래일의 종가). 나중 값으로 유리하게 고르지 않아요.
  - 기준 종가와 결과 종가는 결과를 채우는 날 받은 같은 수정주가 자료에서 함께 읽어요(무상증자·분할로 어긋나지 않게).
  - 아직 때가 안 된 결과가 나올 날(due)은 휴장일 표로 센 예상일이에요. 판정 줄이 아니라 따로 적어요.
  - 2026-12-29 뒤에 적는 줄에는 그때 그 판정을 한 까닭(note)을 함께 남겨요. 옛 줄에는 뒤늦게 채우지 않아요.
  - 표본 10건 미만은 '참고용'. 성적이 좋다고 앞으로도 그렇다는 뜻이 아니에요.
"""
import json
import statistics
import sys
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
D = ROOT / "docs"
OUT = D / "score.json"
KST = timezone(timedelta(hours=9))
STEPS = (5, 20, 60)
MIN_N = 10
FIXED = ("id", "cat", "key", "name", "mk", "label", "at", "backfilled", "note")
BENCH = {"KOSPI": "코스피", "KOSDAQ": "코스닥", ".IXIC": "나스닥", "BTC": "비트코인"}


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ts(t):
    d = datetime.fromisoformat(str(t))
    return d if d.tzinfo else d.replace(tzinfo=KST)


def base_day(at, mk):
    """판정 시각 전에 끝난 마지막 거래일의 위쪽 끝 날짜. 국내는 15:30, 미국은 다음 날 한국 06시, 코인은 UTC 하루가 끝난 뒤"""
    t = ts(at).astimezone(KST)
    if mk == "kr":
        return (t if (t.hour, t.minute) >= (15, 40) else t - timedelta(days=1)).date().isoformat()
    if mk == "us":
        return (t - timedelta(days=1 if t.hour >= 7 else 2)).date().isoformat()
    return (t.astimezone(timezone.utc) - timedelta(days=1)).date().isoformat()


def new_calls(old, disc, rev, watch, trig=None):
    """지금 자료에서 아직 적지 않은 판정"""
    last = {}
    for e in old:
        last[(e["cat"], e["key"])] = e
    out = []

    def add(cat, key, name, mk, label, at, back=False, note=None):
        e = {"id": f"{cat}:{key}:{str(at)[:16]}", "cat": cat, "key": key, "name": name, "mk": mk, "label": label, "at": at, "backfilled": back, "r": {}}
        if note:
            e["note"] = note
        out.append(e)

    said = lambda c: ((c.get("log") or [{}])[0]).get("note")  # noqa: E731  카드 기록의 가장 최근 줄

    # 발굴: 처음 통과한 때 한 번만 적음
    for c in disc.get("passed") or []:
        e = last.get(("discover", c["id"]))
        if not e:
            add("discover", c["id"], c.get("name_kr") or c["name"], c["mk"], "조건 모두 통과", disc["updated"])
    for cid, c in (rev.get("cards") or {}).items():
        e = last.get(("review", cid))
        if not e:
            first = min([x["d"] for x in c.get("log") or [] if x.get("d")] or [str(c["t"])[:10]])
            back = first < str(c["t"])[:10]
            add("review", cid, c["name"], c["mk"], c["status"], (first + "T23:00:00+09:00") if back else c["t"], back, None if back else said(c))
        elif e["label"] != c["status"]:
            add("review", cid, c["name"], c["mk"], c["status"], c["t"], note=said(c))
    # 매수 검토 트리거: 새로 켜진 날마다 한 줄. 꺼졌다가 다시 켜지면 새 줄이에요 (2026-12-29)
    for tid, r in ((trig or {}).get("items") or {}).items():
        e = last.get(("trigger", tid))
        if r.get("state") == "on" and r.get("since") and (not e or ts(e["at"]) < ts(r["since"])):
            add("trigger", tid, r["name"], r["mk"], r["label"], r["since"], note=r.get("say"))
    for it in watch.get("items") or []:
        tech = (it.get("trend") or {}).get("tech") or {}
        st = (tech.get("stance") or {}).get("label")
        if it.get("status") != "current" or not st:
            continue
        key = {"kr": "kr:", "us": "us:", "coin": "coin:"}[it["type"]] + it["id"]
        e = last.get(("techins", key))
        if not e or e["label"] != st:
            add("techins", key, it["name"].split(" (")[0], it["type"], st, watch["updated"],
                note=" / ".join(x for x in (tech["stance"].get("line"), (tech.get("invalid") or {}).get("line")) if x) or None)
    return out


def fill(e, rows, bench, bname):
    """때가 된 결과 칸만 채움. rows·bench = [[날짜, 종가, …]] 오름차순"""
    days = [r[0] for r in rows]
    i = bisect_right(days, base_day(e["at"], e["mk"])) - 1
    if i < 0:
        return False
    bd, bc = [r[0] for r in bench], [r[1] for r in bench]
    near = lambda d: bisect_right(bd, d) - 1  # noqa: E731
    ch = False
    for n in STEPS:
        # 마지막 줄은 아직 장이 안 끝난 값일 수 있어 그 앞까지만 씀
        if str(n) in e["r"] or i + n >= len(rows) - 1:
            continue
        a, b = rows[i], rows[i + n]
        ret = round((b[1] / a[1] - 1) * 100, 2)
        x = {"from": a[0], "to": b[0], "ret": ret, "bench": None, "ex": None}
        p, q = near(a[0]), near(b[0])
        if p >= 0 and q > p:
            x["bench"] = round((bc[q] / bc[p] - 1) * 100, 2)
            x["ex"] = round(ret - x["bench"], 2)
        e["r"][str(n)] = x
        e["bench_name"] = bname
        ch = True
    return ch


def due(e):
    """아직 비어 있는 결과가 나올 예상일 {"5": "2027-01-06"}. 휴장일 표(events.py)로 세고, 표에 없는 임시 휴장은 모르니 예상이에요"""
    import events as V  # noqa: PLC0415
    off = {"kr": V.KR_OFF | {date(2026, 12, 25), date(2026, 12, 31)}, "us": V.US_MKT}.get(e["mk"])
    shut = lambda d: off is not None and (d.weekday() > 4 or d in off)  # noqa: E731  코인은 쉬는 날이 없음
    d = date.fromisoformat(next(iter(e["r"].values()))["from"] if e["r"] else base_day(e["at"], e["mk"]))
    while shut(d):
        d -= timedelta(days=1)
    out = {}
    for n in range(1, max(STEPS) + 1):
        d += timedelta(days=1)
        while shut(d):
            d += timedelta(days=1)
        if n in STEPS and str(n) not in e["r"]:
            out[str(n)] = d.isoformat()
    return out


def summary(rows):
    out = {}
    for e in rows:
        out.setdefault(e["cat"], {}).setdefault(e["label"], []).append(e)
    res = {}
    for cat, L in out.items():
        res[cat] = {}
        for lab, es in L.items():
            s = {"n_all": len(es)}
            for n in STEPS:
                v = [e["r"][str(n)] for e in es if str(n) in e["r"]]
                ex = [x["ex"] for x in v if x["ex"] is not None]
                s[str(n)] = {"n": len(v), "med": round(statistics.median([x["ret"] for x in v]), 1) if v else None,
                             "ex_med": round(statistics.median(ex), 1) if ex else None, "beat": sum(x > 0 for x in ex) if ex else None, "n_ex": len(ex),
                             "small": len(v) < MIN_N}
            res[cat][lab] = s
    return res


def kept(old, new):
    """앞 줄이 바뀌거나 사라지지 않았는지. 이미 채운 결과도 그대로여야 해요"""
    if len(new) < len(old):
        return False
    return all(all(a.get(k) == b.get(k) for k in FIXED) and all(b["r"].get(n) == x for n, x in a["r"].items()) for a, b in zip(old, new))


def main():
    old = load(OUT)
    if OUT.exists() and not old:
        print("score.json 을 읽을 수 없어 멈춰요(빈 기록으로 덮어쓰지 않게)", file=sys.stderr)
        return 1
    rows = old.get("calls") or []
    before = json.loads(json.dumps(rows))
    rows = rows + new_calls(rows, load(D / "discover.json"), load(D / "review_ai.json"), load(D / "watch.json"), load(D / "trigger.json"))
    errs = []
    if "--offline" not in sys.argv:
        import watch as W  # noqa: PLC0415
        bench, got = {}, {}
        for e in rows:
            left = [n for n in STEPS if str(n) not in e["r"]]
            age = (datetime.now(KST) - ts(e["at"]).astimezone(KST)).days
            if not left or age < left[0]:   # 거래일 n일은 달력으로 적어도 n일
                continue
            if e["key"] not in got:
                code = e["key"].split(":", 1)[1]
                try:
                    if e["mk"] == "us" and "." not in code:  # 네이버는 나스닥 .O · 뉴욕 없음 등 거래소 꼬리표가 필요해요
                        for t in (code + ".O", code, code + ".N", code + ".K"):
                            try:
                                pr = W.naver_day(f"foreign/item/{t}", 200)
                            except Exception:  # noqa: BLE001
                                pr = []
                            if pr:
                                code = t
                                break
                        got[e["key"]] = (pr, {"mk": "US"})
                    else:
                        it = {"id": code, "type": e["mk"]}
                        got[e["key"]] = (W.prices(it), W.basic(it))
                except Exception as x:  # noqa: BLE001
                    got[e["key"]] = ([], {})
                    errs.append({"key": e["key"], "name": e["name"], "status": "보류", "reason": str(x)[:80]})
            pr, info = got[e["key"]]
            if len(pr) < 10:
                continue
            bn, br = W.bench_for({"type": e["mk"]}, info, bench)
            fill(e, pr, br, BENCH[bn])
    if not kept(before, rows):
        print("앞 줄이 바뀌었어요 — 저장하지 않음", file=sys.stderr)
        return 1
    now = datetime.now(KST).isoformat(timespec="seconds")
    OUT.write_text(json.dumps({"updated": now, "as_of_timestamp": now, "max_age_hours": 96, "source_tier": "aggregator_api",
                               "source_url": "https://m.stock.naver.com/", "steps": STEPS, "min_n": MIN_N, "summary": summary(rows), "missing": errs,
                               "due": {e["id"]: x for e in rows if (x := due(e))}, "calls": rows},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/score.json 판정", len(rows), "건, 결과가 나온 판정", sum(bool(e["r"]) for e in rows), "건, 못 받은 곳", len(errs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
