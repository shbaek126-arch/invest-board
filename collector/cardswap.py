"""🔁 투자검토 관찰 카드 자동 교체 (2026-12-23 사용자 요청) — 규칙은 여기서만 셈하고 AI 는 새 카드 글만 써요

  python collector/cardswap.py --plan FILE    빼야 할 카드와 이유, 대신 들어올 수 있는 후보를 FILE 에 적음
  python collector/cardswap.py --apply FILE   FILE 의 in·in_why 를 채운 뒤: 옛 카드를 past 로 옮기고 교체 기록(swaps)을 남김

빼는 까닭 (먼저 나온 것부터)
  risk   최근 1년 안의 위험 공시(관리종목·감사의견·횡령·최대주주 변경 등). 실질심사 '제외 결정'처럼 풀렸다는 공시가 뒤에 나온 것은 세지 않음
  quit   카드의 위험 신호가 확인됨
  weak   두 주 연속 새싹 후보 조건에 안 맞음 ('검토'·'투자 가능'은 이 이유로 빼지 않음)
  stale  8주 동안 확인된 조건이 하나도 없음 ('관찰'만)
지키는 것
  - 다른 아이디가 고른 회사(others·hid)의 카드는 지우지 않아요.
  - 사용자가 직접 고르거나 되살린 카드(pin)는 자동으로 빼지 않아요.
  - 그 시장의 재검색이 끝나고 공시까지 읽힌 회사로만 판단하고, 같은 시장의 확인된 후보로만 바꿔요. 대신할 곳이 없으면 그대로 둬요.
  - 후보 점수는 연간 실적이라, 최근 분기도 확인된 곳만 넣어요: 올해 누적 매출이 늘고, 최근 분기 매출이 30% 넘게 줄지 않은 회사.
  - 한 주에 3곳까지. 뺀 카드는 past 에 남아 화면에서 되살릴 수 있어요.
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
KST = timezone(timedelta(hours=9))
MAX_SWAP = 3
STALE_DAYS = 56
REST_DAYS = 56        # 자동으로 뺀 회사가 다시 후보로 들어올 수 있을 때까지
FRESH_DAYS = 9
RISK_DAYS = 365
CLEARED = re.compile(r"(심사|상장폐지).{0,12}(대상\s*제외|사유\s*해소)|상장\s*유지\s*결정|개선기간\s*종료.{0,10}유지")
OPTIONS = 5
LOOK = 15             # 최근 분기 실적까지 확인하는 앞쪽 후보 수(시장마다)
Q_DROP = -30          # 최근 분기 매출이 1년 전보다 이만큼 넘게 줄었으면 넣지 않음(%)
KEEP = 60
PAST_MAX = 40
SAY = {"risk": "위험 공시가 나왔어요", "quit": "위험 신호가 확인됐어요", "weak": "두 주 연속 후보 조건에 안 맞았어요", "stale": "8주 동안 확인된 조건이 없었어요"}


def _day(s):
    return datetime.fromisoformat(str(s)[:10]).date()


def weak(old, items, cards, now):
    """카드 회사가 후보 조건에 안 맞은 주를 셈. 같은 주에 여러 번 돌아도 한 번만(닷새 간격)"""
    today = now.astimezone(KST).date()
    out = {k: v for k, v in old.items() if k in cards}
    for i in cards:
        x = items.get(i)
        if not x or x.get("unread") or "cand" not in x:
            continue
        if x["cand"]:
            out.pop(i, None)
        elif i not in out:
            out[i] = {"n": 1, "since": today.isoformat(), "last": today.isoformat()}
        elif (today - _day(out[i]["last"])).days >= 5:
            out[i] = dict(out[i], n=out[i]["n"] + 1, last=today.isoformat())
    return out


def pinned(c):
    return bool(c.get("pin")) or any(re.search(r"보드에서 (요청|다시)", x.get("note") or "") for x in c.get("log") or [])


def usable(rev, mk, now):
    m = (rev.get("markets") or {}).get(mk) or {}
    return bool(m.get("ok")) and (now - datetime.fromisoformat(m["as_of_timestamp"])).days < FRESH_DAYS


def live_risk(it, now):
    """아직 풀리지 않은 최근 1년 안의 위험 공시. 후보에서 빠지는 이력(drop, 3년)과 달리 지금 걱정할 것만 봐요 (2026-12-23 파두: '제외 결정'을 위험으로 잘못 셈).
    불성실공시법인 지정은 벌점 0점짜리도 있어(에이피알) 제목만으로는 무게를 알 수 없으니 카드를 빼는 이유로는 안 써요. 새싹 후보에서 빠지는 건 그대로예요"""
    ev = [e for e in it.get("risk") or [] if e["k"] not in ("mezz", "rights") and not re.search(r"예고|불성실\s*공시", e["t"])]
    freed = max((e["d"] for e in ev if CLEARED.search(e["t"])), default="")
    today = now.astimezone(KST).date()
    return [e for e in ev if (today - _day(e["d"])).days <= RISK_DAYS and not (e["k"] in ("delist", "crime") and e["d"] <= freed)]


def why(cid, c, it, wk, now):
    """이 카드를 빼야 하는 이유 (종류, 글) 또는 None"""
    if it.get("drop"):
        r = live_risk(it, now)
        if r:
            e = max(r, key=lambda e: e["d"])
            return "risk", f"{e['t']} ({e['d']})"
    q = next((x for x in c.get("quit_if") or [] if x.get("met") is True), None)
    if q:
        return "quit", q["t"] + (f" — {q['note']}" if q.get("note") else "")
    if c["status"] in ("검토", "투자 가능"):
        return None
    if (wk.get(cid) or {}).get("n", 0) >= 2:
        return "weak", it.get("not_cand") or "후보 조건에 안 맞음"
    ds = [x["d"] for x in c.get("log") or [] if x.get("d")]
    start = c.get("since") or (min(ds) if ds else None)
    if c["status"] == "관찰" and start and (now.astimezone(KST).date() - _day(start)).days >= STALE_DAYS and not any(x.get("met") is True for x in c.get("buy_if") or []):
        return "stale", f"{start}부터 지켜봤지만 확인된 조건이 하나도 없음"
    return None


def steady(x):
    """최근 실적이 꺾이지 않았는가. 분기나 누적 값을 못 받았으면 확인 안 됨으로 봐요"""
    q = x.get("q") or {}
    return q.get("ytd_yoy") is not None and q["ytd_yoy"] > 0 and q.get("rev_yoy") is not None and q["rev_yoy"] >= Q_DROP


def options(rev, ai, mk, now):
    """대신 들어올 수 있는 후보: 공시·최근 분기까지 확인됐고 주의 표시가 하나 이하인 곳, 점수순"""
    cards, past = ai.get("cards") or {}, ai.get("past") or {}
    asked = {r.get("id") for r in ai.get("requests") or []}
    today = now.astimezone(KST).date()

    def resting(i):
        p = past.get(i)
        return p and not p.get("oth") and not (p.get("auto") and (today - _day(p["until"])).days >= REST_DAYS)
    L = [x for x in rev.get("items") or [] if x["mk"] == mk and x.get("cand", True) and steady(x) and not x.get("unread") and not x.get("drop")
         and x["id"] not in cards and x["id"] not in asked and not resting(x["id"]) and len(x.get("cautions") or []) <= 1]
    return sorted(L, key=lambda x: -x["score"])


def due(rev, ai, now):
    """빼야 할 카드와, 자료가 없어 판단하지 않은 카드"""
    data = {x["id"]: x for x in (rev.get("items") or []) + (rev.get("watch") or [])}
    out, skipped = [], []
    for cid, c in (ai.get("cards") or {}).items():
        if cid in (ai.get("hid") or {}):   # 다른 아이디가 직접 고른 카드는 바꾸지 않아요 (2026-12-25)
            continue
        it = data.get(cid)
        if pinned(c):
            continue
        if not usable(rev, c["mk"], now) or not it or it.get("unread"):
            skipped.append({"id": cid, "name": c["name"], "why": "이번 자료가 확인되지 않아 판단하지 않음"})
            continue
        w = why(cid, c, it, rev.get("weak") or {}, now)
        if w:
            out.append({"out": cid, "name": c["name"], "mk": c["mk"], "kind": w[0], "out_why": w[1]})
    out.sort(key=lambda x: list(SAY).index(x["kind"]))
    return out, skipped


def left(ai, now):
    """이번 주에 더 바꿀 수 있는 수"""
    today = now.astimezone(KST).date()
    return MAX_SWAP - sum(1 for s in ai.get("swaps") or [] if (today - _day(s["d"])).days < 6)


def plan(rev, ai, now):
    out, skipped = due(rev, ai, now)
    keep = []
    for x in out:
        opt = options(rev, ai, x["mk"], now)
        if not opt or len(keep) >= left(ai, now):
            skipped.append({"id": x["out"], "name": x["name"], "why": f"{SAY[x['kind']]} — " + ("이번 주 교체 한도" if opt else "대신할 확인된 후보가 없음")})
            continue
        keep.append(dict(x, options=opt[:OPTIONS + MAX_SWAP], **{"in": "", "in_why": ""}))
    return {"made": now.isoformat(), "swaps": keep, "skipped": skipped}


def apply(ai, rev, p, now):
    """교체를 적용한 새 ai 와 기록. 하나라도 어긋나면 ValueError (아무것도 바꾸지 않음)"""
    ai = json.loads(json.dumps(ai))
    fresh = {x["out"]: x for x in due(rev, ai, now)[0]}
    data = {x["id"]: x for x in rev.get("items") or []}
    today, recs, used, room = now.astimezone(KST).date().isoformat(), [], set(), left(ai, now)
    for s in p.get("swaps") or []:
        i, o = s.get("in"), s.get("out")
        if not i:
            continue
        x = fresh.get(o)
        if not x:
            raise ValueError(f"{s.get('name')}: 지금 규칙으로는 뺄 카드가 아니에요")
        if len(used) >= room:
            raise ValueError(f"한 주에 {MAX_SWAP}곳까지만 바꿔요")
        if i not in {q["id"] for q in s.get("options") or []} or i in used or i not in data or data[i]["mk"] != x["mk"] or data[i].get("unread") or data[i].get("drop") or not steady(data[i]):
            raise ValueError(f"{i}: 대신 들어올 수 있는 확인된 후보가 아니에요")
        card = (ai.get("cards") or {}).get(i)
        if not card or card.get("status") != "관찰":
            raise ValueError(f"{i}: 새 카드(status '관찰')를 먼저 만들어 주세요")
        t = str(s.get("in_why") or "").strip()
        if len(t) < 15 or not re.search(r"\d", t):
            raise ValueError(f"{i}: in_why 에 바꾼 이유를 숫자와 함께 적어 주세요")
        used.add(i)
        old = ai["cards"][o]
        ai.setdefault("past", {}).pop(i, None)
        if o in (ai.get("others") or []):   # 다른 아이디가 보는 회사는 카드를 남기고 관리자 목록에서만 빼요
            ai.setdefault("hid", {})[o] = today
        else:
            ai["past"][o] = ai["cards"].pop(o)
            old.update(until=today, auto=True, out=f"자동 교체 → {card['name']}")
        card["since"] = today
        card["log"] = ([{"d": today, "note": f"'{old['name']}' 대신 관찰 카드로 이동했어요. {t}"}] + (card.get("log") or []))[:12]
        u = (data[i].get("links") or [[None, None]])[0][1]
        recs.append({"d": today, "mk": x["mk"], "out": {"id": o, "name": old["name"], "status": old["status"]}, "in": {"id": i, "name": card["name"]},
                     "kind": x["kind"], "out_why": x["out_why"], "in_why": t, "as_of_timestamp": rev["markets"][x["mk"]]["as_of_timestamp"],
                     "max_age_hours": 24 * FRESH_DAYS, "source_tier": "aggregator_api", "source_url": u})
    past = ai.get("past") or {}
    for k in sorted(past, key=lambda k: past[k].get("until") or "")[:max(0, len(past) - PAST_MAX)]:
        past.pop(k)
    if recs:
        ai["swaps"] = (recs + (ai.get("swaps") or []))[:KEEP]
        ai["updated"] = now.isoformat()
    return ai, recs


def josa(w, a, b):
    """화면 josa() 와 같음: 받침이 있으면 a, 없거나 한글이 아니면 b ('으로'는 ㄹ 받침도 b)"""
    s = re.sub(r"[^가-힣A-Za-z0-9]", "", w)
    k = ord(s[-1]) - 44032 if s else -1
    return b if not 0 <= k < 11172 or not k % 28 or (a == "으로" and k % 28 == 8) else a


def lines(ai, now):
    """음성: 최근 이레 안의 교체. 화면 reviewLines() 와 같은 글"""
    today = now.astimezone(KST).date()
    return [f"관찰 카드를 {s['out']['name']}에서 {s['in']['name']}{josa(s['in']['name'], '으로', '로')} 바꿨어요. {SAY[s['kind']]}." for s in ai.get("swaps") or [] if (today - _day(s["d"])).days < 7]


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("--plan", "--apply"):
        print(__doc__)
        return 2
    now = datetime.now(timezone.utc)
    ld = lambda f: json.loads((D / f).read_text(encoding="utf-8"))  # noqa: E731
    ai, rev, f = ld("review_ai.json"), ld("review.json"), Path(sys.argv[2])
    if sys.argv[1] == "--plan":
        p = plan(rev, ai, now)
        f.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
        for s in p["swaps"]:
            print(f"뺄 카드: {s['name']} — {SAY[s['kind']]} ({s['out_why']}) / 후보 " + ", ".join(f"{o['id']} {o['name']} {o['score']}점" for o in s["options"]))
        for s in p["skipped"]:
            print(f"그대로: {s['name']} — {s['why']}")
        print(f"교체할 카드 {len(p['swaps'])}곳")
        return 0
    try:
        ai, recs = apply(ai, rev, json.loads(f.read_text(encoding="utf-8")), now)
    except ValueError as e:
        print("적용하지 않았어요:", e, file=sys.stderr)
        return 1
    if recs:
        (D / "review_ai.json").write_text(json.dumps(ai, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in recs:
        print(f"교체: {r['out']['name']} → {r['in']['name']}")
    print(f"교체 {len(recs)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
