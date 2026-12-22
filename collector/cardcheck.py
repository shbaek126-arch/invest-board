"""🌱 투자검토 카드 ↔ 🏢 회사 프로필 분기 실적 대조 (2026-12-22 사용자 요청) — 무료, AI 없음

왜: 관찰 카드는 연간 실적만 받아 써서, 올해 분기 실적이 이미 나왔는데도 '아직 적자' 같은 옛말이 남아 있었어요.
이 모듈은 카드마다 가장 최근 분기 실적을 붙이고, 카드의 실적 조건을 그 숫자로 다시 셈해 어긋난 곳을 찾아요.

  python collector/cardcheck.py            docs/card_fin.json 저장 (profile.yml 이 프로필 다음에)
  python collector/cardcheck.py --check    카드 글과 맞지 않는 곳 출력. 보고서가 나온 지 GRACE_DAYS 일이 지났는데도 그대로면 실패(1)

분기 하나의 값과 올해 누적 값을 따로 적어요. 한 분기만 어긋나면 '분기만', 누적까지 어긋나면 '누적도'로 나눠 과장하지 않아요.
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
KST = timezone(timedelta(hours=9))
GRACE_DAYS = 14      # 새 분기 보고서가 나온 뒤 주간 정리가 카드를 고칠 때까지 기다리는 날수
MAX_AGE_H = 24 * 135  # 분기 실적은 다음 분기 보고서가 나올 때까지 유효


def load(name):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def qname(p):
    """'2026.09' -> '2026년 3분기' (결산월이 분기 끝이 아니면 그 달을 그대로)"""
    y, m = p.split(".")
    return f"{y}년 {int(m) // 3}분기" if int(m) % 3 == 0 else f"{y}년 {int(m)}월 분기"


def _pct(a, b):
    return round((a / b - 1) * 100, 1) if a is not None and b and b > 0 else None


def _opm(op, rev):
    return round(op / rev * 100, 1) if op is not None and rev and rev > 0 else None


def facts(p):
    """프로필 한 곳 -> 최근 분기와 올해 누적. 분기 값이 없으면 None."""
    q = {x[0]: (x[1], x[2]) for x in p.get("fin_q") or [] if len(x) > 2 and x[1] is not None}
    if not q:
        return None
    last = max(q)
    y, m = last.split(".")
    rev, op = q[last]
    prev = q.get(f"{int(y) - 1}.{m}")
    # 올해 누적: 1분기부터 빠짐없이 있을 때만(12월 결산으로 보이는 회사만)
    months = [f"{i:02d}" for i in range(3, int(m) + 1, 3)]
    cur = [q.get(f"{y}.{i}") for i in months]
    full = int(m) % 3 == 0 and all(cur)
    ytd_rev = sum(x[0] for x in cur) if full else None
    ytd_op = sum(x[1] for x in cur) if full and all(x[1] is not None for x in cur) else None
    # 지난해 같은 기간 = 지난해 연간 − 지난해 남은 분기(분기 자료가 짧을 때), 또는 분기 합
    before = [q.get(f"{int(y) - 1}.{i}") for i in months]
    base = None
    if full:
        if all(before):
            base = sum(x[0] for x in before)
        else:
            ann = {x[0]: x[1] for x in p.get("fin_y") or []}.get(f"{int(y) - 1}.12")
            rest = [q.get(f"{int(y) - 1}.{i:02d}") for i in range(int(m) + 3, 13, 3)]
            if ann and all(rest):
                base = ann - sum(x[0] for x in rest)
    s = p.get("src") or {}
    r = s.get("q") if p.get("mk") == "kr" else None
    ev = next((e for e in p.get("events") or [] if e.get("k") == "result"), None) if p.get("mk") == "us" else None
    url = (f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcp']}" if r else (ev or {}).get("u") or (s.get("main") or {}).get("u"))
    return {"q": last, "q_name": qname(last), "unit": "억원" if p.get("mk") == "kr" else "백만 달러",
            "rev": rev, "op": op, "opm": _opm(op, rev), "rev_yoy": _pct(rev, prev[0]) if prev else None, "op_prev": prev[1] if prev else None,
            "ytd_rev": ytd_rev, "ytd_op": ytd_op, "ytd_opm": _opm(ytd_op, ytd_rev), "ytd_yoy": _pct(ytd_rev, base),
            "as_of_timestamp": (r or ev or s.get("main") or {}).get("d"), "max_age_hours": MAX_AGE_H,
            "source_tier": "primary_filing" if url else "aggregator_api", "source_url": url,
            "series": [[k, *q[k]] for k in sorted(q)][-5:]}


# 조건 글 -> (이름, 값 고르기, 참인지). 분기 값과 누적 값에 같은 잣대를 대요
def rule(t):
    """실적으로 바로 셈할 수 있는 조건이면 (무엇, 판정 함수), 아니면 None"""
    m = re.search(r"영업이익률이?\s*(?:다시\s*)?(\d+)%\s*(이상|안팎|아래)", t)
    if m:
        n, w = float(m[1]), m[2]
        return "opm", (lambda v: v < n) if w == "아래" else (lambda v: v >= n * (0.85 if w == "안팎" else 1))
    m = re.search(r"매출 증가율이?\s*\+?(\d+)%\s*(이상|아래)", t)
    if m:
        n = float(m[1])
        return "yoy", (lambda v: v < n) if m[2] == "아래" else (lambda v: v >= n)
    if re.search(r"영업적자로 돌아", t):
        return "op", lambda v: v < 0
    if re.search(r"영업흑자", t):
        return "op", lambda v: v > 0
    if re.search(r"매출이 다시 (크게 )?줄어|매출 성장이 멈", t):
        return "yoy", lambda v: v < 0
    if re.search(r"매출 증가가|매출이 한 해 더 늘", t):
        return "yoy", lambda v: v > 0
    return None


def judge(t, f):
    """조건 하나를 최근 분기·올해 누적으로 셈한 결과 {q, ytd}. 셈할 수 없으면 None"""
    r = rule(t)
    if not r or not f:
        return None
    k, ok = r
    a = {"opm": f["opm"], "yoy": f["rev_yoy"], "op": f["op"]}[k]
    b = {"opm": f["ytd_opm"], "yoy": f["ytd_yoy"], "op": f["ytd_op"]}[k]
    return {"q": ok(a) if a is not None else None, "ytd": ok(b) if b is not None else None}


def cites(text, f):
    """글이 가장 최근 분기를 언급하는지('2026년 3분기', '1~3분기'도 인정)"""
    y, n = f["q"][:4], int(f["q"][5:]) // 3
    return bool(re.search(rf"{y}년[^.。]*?{n}분기", text or ""))


def conflicts(card, f):
    """카드 표시와 최근 실적이 어긋난 조건, 최근 분기를 모르는 글"""
    out = []
    if not f:
        return out
    if not cites(card.get("now"), f):
        out.append({"at": "now", "t": "지금 상황", "why": f"{f['q_name']} 실적이 글에 없어요"})
    for side in ("buy_if", "quit_if"):
        for c in card.get(side) or []:
            j = judge(c["t"], f)
            if not j or cites(c.get("note"), f):
                continue
            bad = [x for x in ("q", "ytd") if j[x] is not None and j[x] != c.get("met")]
            if bad:
                out.append({"at": side, "t": c["t"], "why": ("올해 누적과도 달라요" if "ytd" in bad else "최근 분기와 달라요"), "judge": j})
    return out


def build(now=None):
    now = now or datetime.now(KST)
    P = {f"{x['mk']}:{x['code']}": x for x in load("profile.json").get("items") or []}
    out = {}
    for cid, card in (load("review_ai.json").get("cards") or {}).items():
        f = facts(P[cid]) if cid in P else None
        if not f:
            out[cid] = {"name": card.get("name"), "resolved": False, "reason": "회사 프로필에 분기 실적이 없어요(미확인)"}
            continue
        out[cid] = {"name": card.get("name"), "resolved": True, **f, "conflicts": conflicts(card, f)}
    return {"updated": now.isoformat(timespec="seconds"), "items": out}


def check(d, today):
    """오래 묵은 어긋남만 실패로 셈"""
    late = 0
    for cid, x in d["items"].items():
        if not x["resolved"]:
            print(f"보류 {cid} {x['name']}: {x['reason']}")
            continue
        if not x["conflicts"]:
            continue
        try:
            age = (today - datetime.strptime(x["as_of_timestamp"], "%Y-%m-%d").date()).days
        except (TypeError, ValueError):
            age = None
        old = age is not None and age > GRACE_DAYS
        late += old
        print(f"{'✗' if old else '·'} {cid} {x['name']} ({x['q_name']}, 보고서 {age}일째): " + " / ".join(f"{c['t']} — {c['why']}" for c in x["conflicts"]))
    print(f"관찰 카드 {len(d['items'])}곳 대조, 고칠 곳 {late}곳")
    return 1 if late else 0


def main():
    d = build()
    if "--check" in sys.argv:
        return check(d, datetime.now(KST).date())
    (D / "card_fin.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/card_fin.json", len(d["items"]), "곳, 어긋난 카드", sum(bool(x.get("conflicts")) for x in d["items"].values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
