"""🌱 투자검토 관찰 카드: 보드 화면에서 '지켜보기'·'빼기'를 누르면 고치는 곳 (2026-12-16 사용자 요청)

보드(워커 POST /api/review) -> review_req.yml (inputs.req) -> 이 스크립트 -> docs/review_ai.json (main)

  add    : 카드가 없으면 requests(카드 만들어 달라는 요청)에 넣어요. 다음 일요일 아침 보이토스가
           review.py --ai-dump 로 요청을 보고 카드를 만들고 requests 에서 지워요.
           예전에 뺀 카드(past)면 그 카드를 바로 되살려요(AI 없이).
  del    : 카드를 past(지난 관찰 카드)로 옮기고 뺀 날짜를 적어요. 아직 요청 중이면 요청을 지워요.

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
REQ_MAX = 15


def clean(r):
    if not isinstance(r, dict):
        return None
    act = str(r.get("act") or "")
    cid = str(r.get("id") or "").strip()
    if act not in ("add", "del") or not ID_RX.match(cid):
        return None
    name = re.sub(r"[<>\"'\\]", "", str(r.get("name") or "")).strip()[:40] or cid.split(":", 1)[1]
    return {"act": act, "id": cid, "name": name}


def apply(ai, r, now):
    cards = ai.setdefault("cards", {})
    past = ai.setdefault("past", {})
    reqs = [x for x in ai.get("requests") or [] if x.get("id") != r["id"]]
    today = now.astimezone(KST).date().isoformat()
    cid = r["id"]
    mk, code = cid.split(":", 1)
    if r["act"] == "add":
        if cid in cards:
            msg = f"{r['name']}: 이미 관찰 카드가 있어요"
        elif cid in past:
            c = past.pop(cid)
            c.pop("until", None)
            c.pop("out", None)
            c["log"] = ([{"d": today, "note": "보드에서 다시 지켜보기 시작했어요. 다음 주 확인 때 숫자를 새로 봐요."}] + (c.get("log") or []))[:12]
            c["pin"] = True   # 사용자가 되살린 회사는 자동 교체에서 빼요 (cardswap.py)
            cards[cid] = c
            msg = f"{c.get('name') or r['name']}: 지난 카드를 되살렸어요"
        else:
            reqs.append({"id": cid, "name": r["name"], "mk": mk, "code": code, "d": today})
            reqs = reqs[-REQ_MAX:]
            msg = f"{r['name']}: 카드 만들기 요청을 넣었어요"
    else:
        if cid in cards:
            c = cards.pop(cid)
            c["until"] = today
            c["out"] = "보드에서 뺌"
            past[cid] = c
            if len(past) > PAST_MAX:
                for k in sorted(past, key=lambda k: past[k].get("until") or "")[: len(past) - PAST_MAX]:
                    past.pop(k)
            msg = f"{c.get('name') or r['name']}: 관찰 카드에서 뺐어요"
        else:
            msg = f"{r['name']}: 요청을 취소했어요"
    ai["requests"] = reqs
    if not ai["past"]:
        ai.pop("past")
    return msg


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
