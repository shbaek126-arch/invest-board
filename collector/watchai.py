"""🧭 종목별 종합 점검 — 보이토스가 종목마다 '주가 위치 · 수급 흐름 · 호재와 악재 · 핵심 변수 · 요약표'를 정리해요 (2026-12-15).

사용자 요청: 종목 감시에서 종목마다 이런 수준의 인사이트를 보여 줄 것
  "주가가 고점 대비 -64% 조정 뒤 6만 원대에서 바닥을 다지는 중, 하락 때는 개인이 물량을 받았고 최근 저점에서
   외국인이 다시 순매수, 호재(임상 진전) vs 악재(CB 전환가액 하향 → 오버행), 67,000~69,000원 돌파 때 물량 소화가 관건"

흐름
  1) GitHub Actions: watch.py 가 시세·수급·뉴스·공시와 중요한 공시의 본문(data/watch_cache.json disc_body)을 모아요.
  2) 예약 작업(보이토스): `python collector/watchai.py --dump /tmp/wai.json [--n 12] [--only 140410,196170]`
     → 덤프의 system·schema 대로 종목마다 JSON 을 만들어 docs/watch_ai.json(main 전용)의 items[id] 에 넣어요.
  3) `python collector/watchai.py --check /tmp/wai.json [--write]` 로 글 속 숫자를 자료 묶음과 대조해요
     (--write 면 items[id].fact_check 에 결과 저장). 어긋난 숫자는 고치거나 checked 에 출처를 적어요.
  4) 화면: 🔭 종목 감시 종목 상세 맨 위 '🧭 보이토스 종합 점검'.

원칙: 사라·팔아라가 아니라 근거와 조건. 숫자는 덤프·웹 확인(checked) 안에 있는 것만.
보유 수량·평단·평가금액은 이 파일(공개 저장소)에 절대 쓰지 않아요.
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
D = ROOT / "docs"
AI = D / "watch_ai.json"
CACHE = ROOT / "data" / "watch_cache.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def r1(v):
    return None if v is None else round(v, 1)


def pct(a, b):
    return None if not a or not b else round((a / b - 1) * 100, 2)


# ---------------------------------------------------------------- 자료 묶음
def price_pack(it):
    C = it.get("chart") or []
    t = it.get("trend") or {}
    out = {"last": it.get("last"), "date": it.get("date"), "unit": "원" if it["type"] == "kr" else "달러",
           "chg_pct": it.get("chg"), "trend": {k: t.get(k) for k in ("label", "short", "mid", "long", "rsi", "rsi_zone", "rsi_band", "obv", "hi52", "lo52", "from_hi", "from_lo", "pos52", "vol20")},
           "ma": t.get("ma"), "note": "가격은 하루 종가 기준(장중 최고·최저는 아님). hi52·lo52 = 최근 1년 종가 최고·최저, pos52 = 1년 중 위치(0 최저·100 최고)"}
    if C:
        Y = C[-250:]
        hi = max(Y, key=lambda r: r[1])
        lo = min(Y, key=lambda r: r[1])
        out["hi52_day"], out["lo52_day"] = hi[0], lo[0]
        # 고점 뒤 최저(고점 이후 얼마나 빠졌다가 얼마나 돌아왔나)
        after = [r for r in Y if r[0] >= hi[0]]
        if after:
            lo2 = min(after, key=lambda r: r[1])
            out["after_hi"] = {"low": lo2[1], "low_day": lo2[0], "low_from_hi_pct": pct(lo2[1], hi[1]), "now_from_low_pct": pct(C[-1][1], lo2[1])}
        # 달마다 종가 흐름 [달, 마지막 종가, 그 달 종가 최고, 최저, 하루 평균 거래량]
        M = {}
        for d, c, v in Y:
            M.setdefault(d[:7], []).append((c, v or 0))
        out["monthly"] = [[m, x[-1][0], max(a for a, _ in x), min(a for a, _ in x), round(sum(b for _, b in x) / len(x))] for m, x in sorted(M.items())]
        # 최근 20거래일 박스(종가 최고·최저)
        R = C[-20:]
        out["box20"] = {"hi": max(r[1] for r in R), "lo": min(r[1] for r in R)}
        out["recent10"] = [[r[0], r[1], r[2]] for r in C[-10:]]
    return out


def flow_pack(it):
    """화면의 '투자자별 전체 수급 흐름 요약'(wtFlowStory)과 같은 구간으로 합계를 내요. 억 원."""
    F = it.get("flows") or []
    N = len(F)
    if N < 25:
        return None
    PX = {r[0]: r for r in it.get("chart") or []}

    def close_at(i):
        for j in range(min(N - 1, max(0, i)), -1, -1):
            r = PX.get(F[j][0])
            if r:
                return r[1]
        return None
    segs = []
    if N >= 140:
        segs.append(["1년~6개월 전", max(0, N - 250), N - 120])
    segs += [["6개월~1개월 전", max(0, N - 120), N - 20], ["최근 1개월", N - 20, N]]
    out = {"unit": "억 원 순매수(+ 산 돈이 더 많음)", "cols": "[외국인, 기관, 개인]", "segments": []}
    for lb, a, b in segs:
        R = F[a:b]
        tv = sum(PX[r[0]][1] * PX[r[0]][2] / 1e8 for r in R if r[0] in PX and PX[r[0]][2] is not None)
        p0 = close_at(a - 1) or close_at(a)
        p1 = close_at(b - 1)
        out["segments"].append({"when": lb, "from": R[0][0] if R else None, "to": R[-1][0] if R else None, "days": len(R),
                                "net": [r1(sum(r[k] or 0 for r in R)) for k in (1, 2, 3)],
                                "price_ret_pct": pct(p1, p0), "price_from_to": [p0, p1],
                                "avg_daily_value": r1(tv / len(R)) if R else None,
                                "foreign_hold_pct": [(F[max(0, a - 1)] or [None] * 5)[4], (F[b - 1] or [None] * 5)[4]],
                                "individual_estimated": any(len(r) > 5 and r[5] == 1 for r in R)})
    out["short"] = {f"{n}일": [r1(sum(r[k] or 0 for r in F[-n:])) for k in (1, 2, 3)] for n in (1, 5, 20, 60, 120, 250) if N >= n}
    out["last_day"] = F[-1][0]

    def run(k):
        n, sg = 0, 0
        for r in reversed(F):
            v = r[k] or 0
            s = 1 if v > 0 else -1 if v < 0 else 0
            if not s or (sg and s != sg):
                break
            sg, n = s, n + 1
        return f"{n}일 {'순매수' if sg > 0 else '순매도'}" if n else "-"
    out["streak"] = {"외국인": run(1), "기관": run(2), "개인": run(3)}
    out["note"] = "개인 칸에 individual_estimated 가 true 면 그 구간 개인 값 일부는 −(외국인+기관) 추정. 연기금 종목별 하루 매매는 공개 안 됨(기관 안에 포함)."
    if it.get("nps"):
        out["nps"] = it["nps"]
    return out


def news_pack(it, nwt):
    cut = (NOW - timedelta(days=30)).isoformat()
    L = []
    for n in it.get("news") or []:
        if n.get("time", "") < cut:
            continue
        ai = nwt.get(n.get("t"))
        L.append({"d": (n.get("time") or "")[:10], "t": n.get("t"), "src": n.get("s"), "u": n.get("u"),
                  "rule": {1: "호재", -1: "악재"}.get(n.get("sent"), "중립"), "rule_words": (n.get("g") or []) + (n.get("b") or []),
                  "boitos": ({"sent": ai.get("sent"), "why": ai.get("why")} if ai else None),
                  "main_subject": bool(n.get("subj", 1)), "same_event_more": n.get("reln", 0)})
        if len(L) >= 40:
            break
    return {"count_rule": {"7일 [호재, 악재, 전체]": (it.get("bal") or {}).get("d7"), "30일 [호재, 악재, 전체]": (it.get("bal") or {}).get("d30")},
            "note": "화면 카드의 '7일 기사 호재 N / 악재 N'은 rule(낱말 규칙) 기준, 종목이 주인공인 기사만, 같은 사건은 한 건. boitos 는 기사 이유 정리(news_why)에서 본 판단.",
            "items": L}


def disc_pack(it, body):
    cut = (datetime.now(KST) - timedelta(days=365)).strftime("%Y-%m-%d")
    out = []
    for x in it.get("disc") or []:
        if x.get("d", "") < cut:
            continue
        m = re.search(r"rcpNo=(\d{14})", x.get("u", ""))
        rcp = m.group(1) if m else ""
        out.append({"d": x.get("d"), "t": x.get("t"), "u": x.get("u"), "rule": {1: "호재 낱말", -1: "악재 낱말"}.get(x.get("lv"), ""),
                    "body": (body or {}).get(rcp)})
    return out


def profile_pack(code, prf, pai):
    o = next((x for x in prf.get("items", []) if x.get("code") == code), None)
    ai = pai.get(("kr:" if code.isdigit() else "us:") + code) or {}
    if not o and not ai:
        return None
    p = {}
    if o:
        p = {k: o.get(k) for k in ("sum", "fin_y", "fin_q", "fin_e", "rnd", "ev_1y")}
        p["note"] = "fin_y·fin_q = [기간, 매출, 영업이익] 억 원(네이버 증권), sum.rev_g·opm = %, rnd.ratio = 매출 대비 연구개발비 %"
        p["events"] = [{"d": e.get("d"), "k": e.get("k"), "t": e.get("t"), "b": e.get("b")} for e in (o.get("events") or [])[:10]]
    if ai:
        p["boitos_profile"] = {k: ai.get(k) for k in ("one_line", "what", "new_items", "rnd", "plants", "gaps", "t") if ai.get(k)}
    return p


def sig_of(it):
    d = (it.get("disc") or [{}])[0]
    m = re.search(r"rcpNo=(\d{14})", d.get("u", "") or "")
    return f"{it.get('date')}|{m.group(1) if m else ''}"


SYSTEM = """너는 '보이토스'(인베스트 보드의 투자 비서)다. 종목 하나의 자료 묶음(price·flows·news·disc·profile·moves·signals)을 읽고,
사용자가 보여 준 예시 수준의 '종합 점검'을 쓴다. 예시: "메지온은 올해 초 52주 최고가 기록 후 큰 폭의 조정을 거쳐 6만 원대 중반에서
바닥을 다지는 구간. 하락 과정에서 개인이 물량을 받아냈고 최근 저점 부근에서 외국인이 다시 순매수. 호재(임상 일정 구체화) vs 악재(CB 전환가액
96,301원→67,411원 하향, 현재가가 새 전환가에 근접해 반등 때 잠재 매도 물량), 67,000~69,000원 구간 물량 소화가 관건."

반드시 지킬 것
1. 사실만. 숫자는 자료 묶음에 있는 것, 또는 네가 웹에서 확인하고 checked 에 출처(URL)를 적은 것만 쓴다. 계산한 숫자(고점 대비 %, 합계 등)는 calc 에 식을 적는다.
2. 연결해서 해석한다: 주가 자리(1년 중 위치·고점 대비·최근 박스)와 투자자별 수급 구간(1년~6개월 전/6개월~1개월 전/최근 1개월/1주/하루)을 엮어
   '누가 언제 어느 가격대에서 샀고 팔았나 → 지금 누구 물량이 어디에 쌓였나'를 말한다. 개인 매수가 몰린 가격대는 monthly 로 짚는다.
3. 호재·악재는 기사 제목 나열이 아니라 '주가에 반영되는 재료'로 묶는다. 공시 body 가 있으면 금액·전환가·주식 수·날짜를 읽어 쓴다.
   CB·BW·유상증자·전환가 조정·보호예수 해제·관리/환기종목·감사의견·임상·허가·계약은 특히 챙긴다. 공시 body 가 없거나 모자라면 웹(뉴스·KIND·DART)으로 확인하고 checked 에 적는다.
4. 화면 카드의 '7일 기사 호재 N / 악재 N'(news.count_rule)이 무엇을 가리키는지 실제 기사와 대조해 good/bad 에 반영한다(단순 시세 기사·간접 기사는 빼도 된다).
5. 핵심 변수에는 가격 조건(전환가·최근 박스 위아래·52주 고점 뒤 최저 등)과 날짜 조건(결산·임상 발표·지정 해제 심사 등)을 구체적으로 적는다.
6. 사라·팔아라·목표가 제시 금지. '~이면 ~ 신호', '~ 확인이 필요' 처럼 조건과 근거로 말한다. 고위험 요인(바이오 임상, 적자, 오버행 등)은 risk 에 한 줄.
7. 말투: 한국어 존댓말, 쉬운 말(국장/미장 대신 국내주식/미국주식), 한 문장은 짧게. 영문 약어는 처음에 풀어 쓴다(CB=전환사채).
8. 보유 수량·평단·평가금액은 절대 쓰지 않는다(공개 저장소).
9. 자료가 모자라 판단을 못 한 것은 gaps 에 적는다. 코인·미국주식은 수급(flows)이 없으니 그 자리에 시장·ETF·기관 보유 등 있는 자료로 쓴다."""

SCHEMA = {
    "sig": "todo 의 sig 그대로", "t": "정리 시각 ISO(+09:00)", "by": "scheduled 또는 manual",
    "headline": "두세 문장 결론: 지금 주가 자리 + 수급 흐름 + 방향을 가를 변수",
    "price": {"text": "주가 위치와 1년 흐름(고점·저점 날짜와 값, 고점 대비 %, 지금 박스권). 2~4문장", "points": ["짧은 사실 한 줄", "..."]},
    "flows": {"text": "수급 해석 한 줄 요약(예: 하락기 개인 흡수 → 횡보기 외국인 유입)",
              "phases": [{"when": "1년~6개월 전 / 6개월~1개월 전 / 최근 1개월(1주·하루 포함)", "text": "그 구간 주가 움직임과 누가 사고 팔았는지, 뜻"}]},
    "good": [{"t": "호재 재료 한 줄", "why": "주가에 어떤 뜻인지", "d": "날짜(있으면)", "src": "공시/뉴스/웹 + 제목이나 URL"}],
    "bad": [{"t": "악재·부담 요인 한 줄(오버행·재무·지정 이슈 포함)", "why": "...", "d": "...", "src": "..."}],
    "levels": [{"px": "숫자(가격)", "label": "이 가격의 뜻(예: CB 전환가액, 최근 20일 박스 위쪽, 고점 뒤 최저)"}],
    "table": [{"k": "점검 항목(주가 위치/수급 주체/핵심 변수/재무 등 3~5줄)", "now": "현재 상태(숫자 포함)", "mean": "시사점"}],
    "watch": ["앞으로 확인할 일(가격·날짜 조건이 있는 문장) 2~4개"],
    "risk": "이 종목 성격상 꼭 알아야 할 위험 한 줄",
    "basis": ["쓴 자료: 시세, 수급, 뉴스, 공시, 회사 프로필, 웹:출처이름"],
    "checked": [{"what": "웹에서 확인한 사실", "value": "숫자·내용", "source": "URL"}],
    "calc": [{"what": "계산한 것", "value": "결과", "how": "식"}],
    "dates": [{"d": "YYYY-MM-DD(앞으로의 날짜만)", "what": "무슨 날인지(CB 납입일·전환 청구 시작·신주 상장·보호예수 해제·임상 발표 등)", "source": "URL"}],
    "gaps": ["자료가 모자라 판단 못 한 것"],
}


def dump(path, n=12, only=None):
    W = load(D / "watch.json", {}) or {}
    cache = load(CACHE, {}) or {}
    ai = (load(AI, {}) or {}).get("items") or {}
    prf = load(D / "profile.json", {}) or {}
    pai = (load(D / "profile_ai.json", {}) or {}).get("items") or {}
    nwt = {}
    for L in ((load(D / "news_why.json", {}) or {}).get("items") or {}).values():
        for x in L:
            nwt[x.get("t")] = x
    cur = [it for it in W.get("items", []) if it.get("status") == "current"]
    if only:
        cur = [it for it in cur if it["id"] in only]
    stale = (NOW - timedelta(hours=18)).isoformat()

    def need(it):
        a = ai.get(it["id"])
        return only is not None or not a or (a.get("sig") != sig_of(it) and (a.get("t") or "") < stale)
    pri = lambda it: (0 if (it.get("cfg") or {}).get("adm") else 1, (ai.get(it["id"]) or {}).get("t") or "")  # noqa: E731
    todo = []
    for it in sorted([x for x in cur if need(x)], key=pri)[:n]:
        code = str(it["id"]).split(".")[0]
        body = (cache.get(it["id"]) or {}).get("disc_body") or {}
        prev = ai.get(it["id"])
        todo.append({"id": it["id"], "name": it["name"], "type": it["type"], "market": it.get("mk") or it.get("bench"), "sig": sig_of(it),
                     "data": {"price": price_pack(it), "flows": flow_pack(it), "news": news_pack(it, nwt), "disc": disc_pack(it, body),
                              "profile": profile_pack(code, prf, pai) if it["type"] != "coin" else None,
                              "moves": (it.get("moves") or [])[:8], "signals": it.get("signals"), "reports": it.get("reports"),
                              "extra": it.get("extra"), "links": it.get("links")},
                     "지난 점검": ({"t": prev.get("t"), "headline": prev.get("headline")} if prev else None)})
    out = {"how": "todo 의 종목마다 data 를 system 대로 읽고(필요하면 웹으로 공시·뉴스를 확인) schema 모양 JSON 을 만들어 docs/watch_ai.json 의 items[id] 에 넣는다. "
                  "updated 도 고친다. 다른 종목은 그대로 둔다. 다 쓰면 `python collector/watchai.py --check 덤프파일 --write` 로 숫자를 대조하고, "
                  "어긋난 숫자는 고치거나 checked·calc 에 근거를 적은 뒤 다시 돌린다. '코인 추적'의 due 에 코인이 있으면 그 how 대로 docs/coin_track_ai.json 도 고쳐 함께 커밋한다(todo 가 비어도 한다). '지난 점검'은 비교용일 뿐, 그 숫자를 다시 쓰지 않는다.",
           "코인 추적": __import__("cointrack").pack(),
           "system": SYSTEM, "schema": SCHEMA, "left": sum(1 for it in cur if need(it)) - len(todo), "todo": todo}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"정리할 종목 {len(todo)}개 (남은 {out['left']}개) -> {path}")
    for t in out["코인 추적"]["due"]:
        print("  코인 추적 판단을 새로 쓸 코인:", t["id"])
    for t in todo:
        print(" ", t["id"], t["name"], "공시 본문", sum(1 for x in t["data"]["disc"] if x.get("body")), "건")


# ---------------------------------------------------------------- 숫자 대조
def texts(x):
    out = [("headline", x.get("headline") or "")]
    p = x.get("price") or {}
    out += [("price", p.get("text") or "")] + [("price.points", s) for s in p.get("points") or []]
    f = x.get("flows") or {}
    out += [("flows", f.get("text") or "")] + [(f"flows.{q.get('when')}", q.get("text") or "") for q in f.get("phases") or []]
    for k in ("good", "bad"):
        out += [(k, f"{g.get('t', '')} {g.get('why', '')}") for g in x.get(k) or []]
    out += [("levels", f"{v.get('px')}") for v in x.get("levels") or []]
    out += [("table", f"{r.get('now', '')} {r.get('mean', '')}") for r in x.get("table") or []]
    out += [("watch", s) for s in x.get("watch") or []]
    return out


def check(path, write=False):
    from factbase import found, numbers_in, parse_amounts  # noqa: PLC0415
    dmp = load(path, {}) or {}
    A = load(AI, {}) or {}
    items = A.get("items") or {}
    bad = 0
    for t in dmp.get("todo", []):
        x = items.get(t["id"])
        if not x:
            print("✗", t["name"], "아직 안 씀")
            continue
        pool = set(numbers_in(t["data"]))
        for c in x.get("calc") or []:
            pool |= {v for v, *_ in parse_amounts(str(c.get("value", "")), keep_all=True)}
        for c in x.get("checked") or []:
            if c.get("source"):
                pool |= {v for v, *_ in parse_amounts(f"{c.get('what', '')} {c.get('value', '')}", keep_all=True)}
        pool = sorted(pool)
        n, miss = 0, []
        for where, s in texts(x):
            for val, step, un in parse_amounts(str(s)):
                n += 1
                if not found(val, step, pool, un):
                    miss.append({"where": where, "num": f"{val:,.10g}", "text": str(s)[:140]})
        bad += len(miss)
        print(("✓" if not miss else "△"), t["name"], f"숫자 {n}개 중 {n - len(miss)}개 자료와 맞음")
        for m in miss[:15]:
            print("    못 찾음", m["num"], "←", m["where"], ":", m["text"])
        if write:
            x["fact_check"] = {"at": NOW.astimezone(KST).isoformat(timespec="minutes"), "numbers": n, "matched": n - len(miss),
                               "unmatched": miss[:20], "checked": len(x.get("checked") or []), "calc": len(x.get("calc") or []), "gaps": len(x.get("gaps") or [])}
    if write:
        A["items"] = items
        AI.write_text(json.dumps(A, ensure_ascii=False, indent=1), encoding="utf-8")
    return bad


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    if a[0] == "--dump":
        if not (D / "watch.json").exists() or not CACHE.exists():
            from datasync import pull  # noqa: PLC0415
            pull()
        n = int(a[a.index("--n") + 1]) if "--n" in a else 12
        only = set(a[a.index("--only") + 1].split(",")) if "--only" in a else None
        return dump(a[1], n, only)
    if a[0] == "--check":
        check(a[1], "--write" in a)


if __name__ == "__main__":
    main()
