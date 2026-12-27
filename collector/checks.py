"""보이토스 확인 보고 — '해 볼 일'·'확인 방법'·'더 확인해 볼 것'·'지켜볼 점'을 보이토스가 직접 확인해요.

사용자 요청(2026-12-08): "해볼 일은 보이토스가 모니터링하고 있다가 나한테 결과를 알려줘야 하는 거 아닌가?
같은 내용의 다른 항목·카테고리도 똑같이 모니터링해서 보고해 줘."

확인할 일을 모으는 곳
  advisor-todo   보이토스 비서 노트의 '보이토스가 확인할 일'(옛 '해 볼 일')       — 노트 뒤 14일까지, 매일
  advisor-focus  비서 노트 '이번에 지켜볼 것'의 확인 방법(check)                     — 노트 뒤 14일까지, 매일
  advisor-stock  비서 노트 '내 감시 종목'의 종목별 확인할 것(stocks[].check)       — 가장 최근 노트 것만, 매일
  gauge          📡 보이토스가 추적하는 지표가 선을 넘거나 되돌아온 일(indicators.json watch.log) — 14일까지, 매일
  discover       🔎 종목 발굴 4단계 정성 평가의 '더 확인해 볼 것'(verify)            — 7일마다
  profile        🏢 회사 프로필 보이토스 정리의 '지켜볼 점'(watch)                    — 7일마다

결과는 docs/checks_ai.json(main)에 쌓여요. 화면은 원래 문장(src·ref·ask)으로 결과를 찾아 바로 아래에 보여 줘요.

  python3 collector/checks.py --dump /tmp/checks.json [--n 16]   예약 작업이 확인할 일 목록(오늘 차례인 것)을 받아요
  python3 collector/checks.py --apply /tmp/checks_done.json      예약 작업이 쓴 결과를 docs/checks_ai.json 에 합쳐요
  python3 collector/checks.py --status                           기다리는 일·최근 결과를 짧게 보여 줘요
"""
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
OUT = D / "checks_ai.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
TODAY = NOW.date()

STATES = ["확인함", "계속 지켜봄", "아직 때가 아님", "확인 못 함"]
DONE = {"확인함"}  # 이 상태가 되면 다시 고르지 않아요 (advisor 는 기한이 지나면 자연히 빠져요)
ADVISOR_DAYS = 14   # 비서 노트의 확인할 일은 노트 날짜 뒤 14일까지 지켜봐요
RECHECK = {"advisor-todo": 1, "advisor-focus": 1, "advisor-stock": 1, "gauge": 1, "discover": 7, "profile": 7}
SRC_NAME = {"advisor-todo": "비서 노트 · 확인할 일", "advisor-focus": "비서 노트 · 지켜볼 것", "advisor-stock": "비서 노트 · 감시 종목",
            "gauge": "추적하는 지표", "discover": "종목 발굴 · 더 확인해 볼 것", "profile": "회사 프로필 · 지켜볼 점"}

# 어떤 자료에서 확인하면 되는지 (예약 작업이 datasync pull 뒤 읽는 파일)
WHERE = {
    "종목·코인 등락·공시·수급·기사": "docs/watch.json (items[].chg 1d·5d·20d, moves, disc 공시, flows, news, signals)",
    "지수·시세": "docs/market.json · docs/market/ · docs/spark.json",
    "외국인·기관 수급": "docs/flows.json · docs/whobuys.json · docs/institutions.json",
    "투자지표(금리·물가·환율)": "docs/indicators.json",
    "테마·분야": "docs/themes.json · docs/theme_perf.json · docs/hangyeol.json(분야 국면·세 렌즈)",
    "XRP·코인": "docs/xrp.json · docs/crypto.json",
    "뉴스": "docs/news.json · docs/insights.json",
    "수출입": "docs/trade.json",
    "회사 보고서·공시": "docs/profile.json(공시 events, 품목·실적) · docs/discover.json · docs/ownership.json",
    "보드 밖": "웹 검색(공식 발표·거래소·DART·SEC·믿을 만한 언론) — 확인한 것만 checked 에 출처·URL·기준일과 함께",
}

HOW = """너는 사용자의 투자 비서 '보이토스'야. 아래 items 는 보이토스가 사용자에게 '확인해 보세요/지켜보세요'라고 했던 일이야.
사용자는 이걸 직접 하지 않아도 되도록 보이토스가 대신 확인해서 결과를 보고하길 원해(2026-12-08).
1. items 를 하나씩 읽고, ask 가 묻는 것을 where 의 보드 자료(필요하면 웹)로 직접 확인해. prev 가 있으면 지난 결과에서 무엇이 바뀌었는지 봐.
2. 결과를 /tmp/checks_done.json 에 {"results": [...]} 로 써. 항목마다 schema 모양:
   - state: 확인함(답이 나옴) / 계속 지켜봄(지금까지의 결과는 있지만 기한까지 더 봐야 함) / 아직 때가 아님(due 전이라 확인할 숫자가 아직 없음) / 확인 못 함(자료가 없거나 막힘 — 왜인지 result 에).
   - result: 사용자에게 하는 보고 1~3문장, ~요 말투. 숫자는 자료 값 그대로, 날짜를 붙여서. '해 보세요'가 아니라 '확인해 보니 ~예요'.
     ask 가 '적어 보세요·나눠 보세요·비교해 보세요'면 보이토스가 직접 적고·나누고·비교한 결과를 써(예: 종목별 등락을 지수와 나란히 한 줄로).
     사용자만 알 수 있는 것(사용자의 보유 비중·계좌·펀드 구성, 개인 메모)은 지어내지 말고 '확인 못 함'에 '보유 비중은 보드에 없어요. 알려 주시면 계산해 드릴게요'처럼 써.
   - basis: 쓴 자료의 짧은 이름(예: 보유감시, 수급, 지표, 웹:DART).
   - checked: 웹에서 확인한 사실 [{what, source, url, date}] (없으면 빈 배열).
   - next: 다시 볼 날 YYYY-MM-DD (계속 지켜봄·아직 때가 아님일 때).
   - src 가 gauge 면 보이토스가 정해 둔 선을 지표가 실제로 넘거나 되돌아온 일이야(2026-12-27 사용자 요청). 네 가지를 한 문장씩 써: 지금 값과 선 / 왜 넘었는지(웹이나 보드 뉴스로 확인한 것만, 못 찾으면 '이유는 아직 확인하지 못했어요') / 이어지면 어떻게 되는지(조건부) / 다음에 무엇의 어떤 숫자를 볼지.
   - '살펴봐야 해요·지켜봐야 해요'로 끝내지 마. 무엇의 어떤 숫자를 보는지 적거나, 보이토스가 언제 다시 보고할지(next)를 적어.
   - key 는 items 의 key 를 그대로.
   - 화면은 아이디마다 자기 감시 종목 이야기만 보여 줘(2026-12-25 사용자 요청). 그래서 result 에 감시 종목이 여럿 나오면 한 문장에 한 종목만 쓰고, 문장마다 종목 이름을 넣어.
     src 가 advisor-stock 이면 그 종목 이야기만 써. '사용자가 들고 있는'처럼 누가 갖고 있는지 드러나는 말은 쓰지 마.
3. `python3 collector/checks.py --apply /tmp/checks_done.json` 으로 합쳐(docs/checks_ai.json 이 바뀌어). 매수·매도 지시는 하지 마."""

SCHEMA = {"key": "items 의 key 그대로", "state": "|".join(STATES), "result": "보고 1~3문장(~요)",
          "basis": ["자료 짧은 이름"], "checked": [{"what": "", "source": "", "url": "", "date": "YYYY-MM-DD"}],
          "next": "YYYY-MM-DD (없으면 빈 문자열)"}


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def key_of(src, ref, ask):
    return hashlib.sha1(f"{src}|{ref}|{ask}".encode("utf-8")).hexdigest()[:12]


def todo_text(x):
    """todo 는 문자열(옛 노트) 또는 {what, how, due} (2026-12-08 뒤)."""
    if isinstance(x, str):
        return x, None, ""
    return (x.get("what") or x.get("name") or ""), (x.get("due") or None), (x.get("how") or "")


def gauge_ask(x):
    """선을 넘은 기록 한 줄 → 확인할 일. 화면(chkGet)이 같은 ref 로 결과를 찾아요"""
    how = "선을 넘었어요" if x["to"] == "넘음" else "선 안쪽으로 돌아왔어요"
    return {"src": "gauge", "ref": f"{x['key']}@{x['t']}", "name": x["name"], "due": x["t"][:10], "how": "",
            "ask": f"{x['name']}: {x['d']} 값이 {x['now']}, {how}(선: {x['line_txt']}). 왜 그런지와 이어질 흐름을 확인해요."}


def gather():
    """지금 지켜봐야 할 모든 확인할 일 (기한이 지난 비서 노트 일은 빼요)."""
    out = []
    A = load(D / "advisor.json", {}) or {}
    seen = set()
    for n in (A.get("notes") or [])[:ADVISOR_DAYS + 2]:
        try:
            nd = datetime.fromisoformat(n["date"]).date()
        except Exception:
            continue
        if (TODAY - nd).days > ADVISOR_DAYS:
            continue
        for x in n.get("todo") or []:
            ask, due, how = todo_text(x)
            if ask:
                out.append({"src": "advisor-todo", "ref": n["date"], "ask": ask, "due": due, "how": how, "name": ""})
        for f in n.get("focus") or []:
            if isinstance(f, dict) and (f.get("check") or f.get("name")):
                out.append({"src": "advisor-focus", "ref": n["date"], "ask": f.get("check") or f.get("name"), "name": f.get("name", ""),
                            "why": f.get("why", ""), "due": f.get("due"), "how": ""})
        for s in n.get("stocks") or []:  # 종목별 확인할 것은 가장 최근 노트 것만 (날마다 문장이 조금씩 달라져 쌓이지 않게)
            if isinstance(s, dict) and s.get("id") and s["id"] not in seen:
                seen.add(s["id"])
                if s.get("check"):
                    out.append({"src": "advisor-stock", "ref": s["id"], "ask": s["check"], "name": s.get("name", ""),
                                "why": s.get("text", ""), "due": s.get("due"), "how": ""})
    for x in ((load(D / "indicators.json", {}) or {}).get("watch") or {}).get("log") or []:
        if (TODAY - datetime.fromisoformat(x["t"]).date()).days <= ADVISOR_DAYS:
            out.append(gauge_ask(x))
    Dv = load(D / "discover_ai.json", {}) or {}
    DJ = load(D / "discover.json", {}) or {}
    disc = {c.get("id"): c for c in (DJ.get("passed") or []) + (DJ.get("near") or []) if isinstance(c, dict)}
    for cid, a in (Dv.get("items") or {}).items():
        c = disc.get(cid) or {}
        nm = c.get("name_kr") or c.get("name") or cid
        for v in a.get("verify") or []:
            out.append({"src": "discover", "ref": cid, "ask": v, "name": nm, "due": None, "how": ""})
    P = load(D / "profile_ai.json", {}) or {}
    prof = {}
    for o in ((load(D / "profile.json", {}) or {}).get("items") or []):
        prof[f"{o.get('mk')}:{o.get('code')}"] = o.get("name")
    for pid, a in (P.get("items") or {}).items():
        for v in a.get("watch") or []:
            if isinstance(v, str) and v:
                out.append({"src": "profile", "ref": pid, "ask": v, "name": prof.get(pid) or pid, "due": None, "how": ""})
    for x in out:
        x["key"] = key_of(x["src"], x["ref"], x["ask"])
    return out


def ts(s):
    try:
        t = datetime.fromisoformat(s)
        return t if t.tzinfo else t.replace(tzinfo=KST)
    except Exception:
        return None


def pick(n):
    cur = (load(OUT, {}) or {}).get("items") or {}
    rows = []
    for x in gather():
        prev = cur.get(x["key"])
        if prev and prev.get("state") in DONE:
            continue
        due = x.get("due")
        nxt = (prev or {}).get("next") or ""
        last = ts((prev or {}).get("t") or "")
        if nxt and nxt > TODAY.isoformat():
            continue  # 보이토스가 '이 날 다시 보자'고 한 날이 아직 안 왔어요
        if prev and last and (NOW - last) < timedelta(days=RECHECK[x["src"]]) - timedelta(hours=6):
            continue
        # 순서: 오늘까지 기한인 비서 노트 일 → 처음 보는 비서 노트 일 → 처음 보는 종목 일 → 오래 안 본 것
        adv = x["src"].startswith("advisor") or x["src"] == "gauge"
        dued = bool(due and due <= TODAY.isoformat())
        stock = x["src"] == "advisor-stock"  # 종목별 확인은 시장 확인 다음에
        rank = (2.5 if stock else 0 if adv and dued else 1 if adv and not prev else 2 if adv else 3 if not prev else 4,
                last.timestamp() if last else 0)
        if prev:
            x["prev"] = {k: prev.get(k) for k in ("state", "result", "t") if prev.get(k)}
        rows.append((rank, x))
    rows.sort(key=lambda r: r[0])
    return [x for _, x in rows[:n]], len(rows)


def dump(path, n=16):
    items, left = pick(n)
    out = {"how": HOW, "schema": SCHEMA, "where": WHERE, "today": TODAY.isoformat(),
           "src_names": SRC_NAME, "left": left, "items": items}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"오늘 확인할 일 {len(items)}개 (차례를 기다리는 일 모두 {left}개) -> {path}")


def apply(path):
    R = load(path, {}) or {}
    res = R.get("results") if isinstance(R, dict) else R
    meta = {x["key"]: x for x in gather()}
    C = load(OUT, {}) or {}
    items = C.get("items") or {}
    ok = bad = 0
    for r in res or []:
        k = r.get("key")
        m = meta.get(k) or items.get(k)
        if not m or r.get("state") not in STATES or not (r.get("result") or "").strip():
            print("건너뜀(키·상태·결과 확인):", k, r.get("state"))
            bad += 1
            continue
        old = items.get(k) or {}
        log = ([{"t": old["t"], "state": old.get("state"), "result": old.get("result")}] if old.get("t") else []) + (old.get("log") or [])
        items[k] = {"src": m["src"], "ref": m["ref"], "name": m.get("name", ""), "ask": m["ask"], "due": m.get("due"),
                    "state": r["state"], "result": r["result"].strip(), "basis": r.get("basis") or [],
                    "checked": r.get("checked") or [], "next": r.get("next") or "",
                    "t": NOW.isoformat(timespec="seconds"), "first": old.get("first") or NOW.isoformat(timespec="seconds"),
                    "log": log[:6]}
        ok += 1
    # 원래 문장이 사라졌고 30일 넘게 안 본 결과는 정리해요
    live = set(meta)
    for k in list(items):
        t = ts(items[k].get("t") or "")
        if k not in live and (not t or NOW - t > timedelta(days=30)):
            del items[k]
    C = {"updated": NOW.isoformat(timespec="seconds"), "by": "보이토스", "items": items}
    OUT.write_text(json.dumps(C, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"결과 {ok}개 합침, {bad}개 건너뜀 -> {OUT}")
    return bad == 0


def status():
    C = (load(OUT, {}) or {}).get("items") or {}
    _, left = pick(10 ** 6)
    print(f"기다리는 일 {left}개, 결과 {len(C)}개")
    for v in sorted(C.values(), key=lambda v: v.get("t", ""), reverse=True)[:12]:
        print(f"- [{v['state']}] {SRC_NAME.get(v['src'], v['src'])} {v.get('name') or v['ref']}: {v['ask'][:50]} → {v['result'][:80]}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--dump"] and len(a) > 1:
        dump(a[1], int(a[a.index("--n") + 1]) if "--n" in a else 16)
    elif a[:1] == ["--apply"] and len(a) > 1:
        sys.exit(0 if apply(a[1]) else 1)
    elif a[:1] == ["--status"]:
        status()
    else:
        print(__doc__)
