"""🌱 투자검토 관찰 카드: 보드 화면에서 '지켜보기'·'빼기'를 누르면 고치는 곳 (2026-12-16 사용자 요청)

보드(워커 POST /api/review) -> review_req.yml (inputs.req) -> 이 스크립트 -> docs/review_ai.json (main)

  add    : 카드가 없으면 requests(카드 만들어 달라는 요청)에 넣어요. 다음 일요일 아침 보이토스가
           review.py --ai-dump 로 요청을 보고 카드를 만들고 requests 에서 지워요.
           예전에 뺀 카드(past)면 그 카드를 바로 되살려요(AI 없이).
  del    : 카드를 past(지난 관찰 카드)로 옮기고 뺀 날짜를 적어요. 아직 요청 중이면 요청을 지워요.

  sync   : 관찰 카드는 아이디마다 따로예요(2026-12-25). 카드 글은 함께 쓰고, 다른 아이디들이 고른 회사는 워커가 합친 목록(others)으로
           보내요. 저장소는 공개라서 누가 골랐는지는 넘기지도 적지도 않아요. 관리자 목록에 없는 회사는 hid 에 적어요.

  REVIEW_REQ='{"act":"add","id":"kr:062040","name":"산일전기"}' python collector/review_req.py
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AI = ROOT / "docs" / "review_ai.json"
KST = timezone(timedelta(hours=9))
ID_RX = re.compile(r"^(kr:[0-9A-Z]{6}|us:[A-Z0-9.\-]{1,12})$")
PAST_MAX = 40
REQ_MAX = 45


def _name(v, cid):
    return re.sub(r"[<>\"'\\]", "", str(v or "")).strip()[:40] or cid.split(":", 1)[1]


def clean(r):
    if not isinstance(r, dict):
        return None
    act = str(r.get("act") or "")
    cid = str(r.get("id") or "").strip()
    out = {"act": act, "at": int(r["at"]) if isinstance(r.get("at"), (int, float)) else 0}
    if isinstance(r.get("others"), list):
        out["others"] = [{"id": str(x["id"]), "name": _name(x.get("name"), str(x["id"]))} for x in r["others"]
                         if isinstance(x, dict) and ID_RX.match(str(x.get("id") or ""))]
    if act == "sync":
        return out if "others" in out else None
    if act not in ("add", "del") or not ID_RX.match(cid):
        return None
    return dict(out, id=cid, name=_name(r.get("name"), cid))


def retire(ai, cid, until, **kw):
    """카드를 지난 관찰 카드로 옮겨요"""
    c = ai["cards"].pop(cid)
    c.update(until=until, out="보드에서 뺌", **kw)
    past = ai.setdefault("past", {})
    past[cid] = c
    for k in sorted(past, key=lambda k: past[k].get("until") or "")[: max(0, len(past) - PAST_MAX)]:
        past.pop(k)
    return c


def revive(ai, cid):
    c = ai["past"].pop(cid)
    for k in ("until", "out", "auto", "oth"):
        c.pop(k, None)
    ai["cards"][cid] = c
    return c


def request(ai, cid, name, today):
    mk, code = cid.split(":", 1)
    ai["requests"] = (ai["requests"] + [{"id": cid, "name": name, "mk": mk, "code": code, "d": today}])[-REQ_MAX:]


def sync(ai, others, at, today):
    """다른 아이디들이 고른 회사(합친 목록, 누가 골랐는지는 없음)를 카드에 맞춰요.

    others  관리자가 아닌 아이디들이 지켜보는 회사 id
    hid     카드는 있지만 관리자 목록에는 없는 회사 {id: 관리자가 뺀 날짜, 고른 적이 없으면 ""}
    """
    if at and at < (ai.get("others_at") or 0):   # 늦게 도착한 옛 목록
        return
    held, hid = {x["id"] for x in others}, ai.setdefault("hid", {})
    for x in others:
        cid = x["id"]
        if cid in ai["cards"] or any(r.get("id") == cid for r in ai["requests"]):
            continue
        if cid in ai["past"]:
            old = ai["past"][cid]
            hid[cid] = "" if old.get("oth") else old.get("until") or ""
            c = revive(ai, cid)
            c["log"] = ([{"d": today, "note": "다시 지켜보기 시작했어요. 다음 주 확인 때 숫자를 새로 봐요."}] + (c.get("log") or []))[:12]
        else:
            request(ai, cid, x["name"], today)
            hid[cid] = ""
    for cid in [k for k in hid if k not in held]:   # 이제 아무도 보지 않는 회사
        was = hid.pop(cid)
        if cid in ai["cards"]:
            retire(ai, cid, was or today, **({} if was else {"oth": True}))
        ai["requests"] = [r for r in ai["requests"] if r.get("id") != cid]
    ai["others"] = sorted(held)
    if at:
        ai["others_at"] = at


def apply(ai, r, now):
    for k, v in (("cards", {}), ("past", {}), ("requests", [])):
        ai[k] = ai.get(k) or v
    today = now.astimezone(KST).date().isoformat()
    if "others" in r:
        sync(ai, r["others"], r.get("at") or 0, today)
    hid = ai.setdefault("hid", {})
    msg = "다른 아이디의 관찰 카드 목록을 맞췄어요"
    if r["act"] != "sync":
        msg = one(ai, r, hid, today)
    for k in ("past", "hid", "others"):
        if not ai.get(k):
            ai.pop(k, None)
    return msg


def one(ai, r, hid, today):
    """관리자가 자기 목록에 넣거나 뺀 회사 하나"""
    cid, cards = r["id"], ai["cards"]
    asked = any(x.get("id") == cid for x in ai["requests"])
    if r["act"] == "add":
        if cid in cards and cid in hid:
            hid.pop(cid)
            cards[cid]["pin"] = True
            return f"{r['name']}: 관찰 카드를 넣었어요"
        if cid in cards:
            return f"{r['name']}: 이미 관찰 카드가 있어요"
        if cid in ai["past"]:
            c = revive(ai, cid)
            c["log"] = ([{"d": today, "note": "보드에서 다시 지켜보기 시작했어요. 다음 주 확인 때 숫자를 새로 봐요."}] + (c.get("log") or []))[:12]
            c["pin"] = True   # 사용자가 되살린 회사는 자동 교체에서 빼요 (cardswap.py)
            return f"{c.get('name') or r['name']}: 지난 카드를 되살렸어요"
        hid.pop(cid, None)
        if not asked:
            request(ai, cid, r["name"], today)
        return f"{r['name']}: 카드 만들기 요청을 넣었어요"
    if cid in (ai.get("others") or []) and (cid in cards or asked):   # 다른 아이디가 보는 회사: 관리자 목록에서만 빼요
        hid[cid] = today if cid in cards else ""
        return f"{r['name']}: 내 관찰 카드에서 뺐어요"
    if cid in cards:
        return f"{retire(ai, cid, today).get('name') or r['name']}: 관찰 카드에서 뺐어요"
    ai["requests"] = [x for x in ai["requests"] if x.get("id") != cid]
    return f"{r['name']}: 요청을 취소했어요"


def main():
    raw = os.environ.get("REVIEW_REQ") or (sys.argv[1] if len(sys.argv) > 1 else "")
    try:
        r = clean(json.loads(raw))
    except (ValueError, TypeError):
        r = None
    if not r:
        print("요청이 잘못됐어요:", raw[:200])
        return 1
    ai = json.loads(AI.read_text(encoding="utf-8")) if AI.exists() else {"themes": [], "cards": {}}
    msg = apply(ai, r, datetime.now(timezone.utc))
    AI.write_text(json.dumps(ai, ensure_ascii=False, indent=1), encoding="utf-8")
    print(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
