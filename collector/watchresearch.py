"""🔬 종목 딥리서치·교차검증 채우기 (2026-12-18)

docs/watch_research.json(main 전용) 의 items[종목 id] 에
  core_moat · value_chain · capex_timeline · revenue_eta · kill_switches · sources · model_disagreements
를 채우는 도구예요. 화면: 🔭 종목 감시 → 종목 상세 → 🔬 딥리서치 탭.

흐름
  1) 예약 작업(보이토스, 하루 2종목):
       python collector/watchresearch.py --dump /tmp/wrs.json [--n 2] [--only 196170,PLUG.O]
     덤프의 system·schema 대로 종목마다 JSON 을 써서 docs/watch_research.json 의 items[id] 에 넣어요.
     출처마다 근거 등급(tier)·확인 단계(status)를 붙여요. 덤프의 evidence 가 미리 나눠 둔 근거를 그대로 쓰면 돼요.
  2) 점검: python collector/watchresearch.py --check   (칸·출처 연결·단서만 근거인 주장·숫자 없는 출처)
  3) Gemini 교차검증(사람이 할 때):
       python collector/watchresearch.py --gemini 196170 > /tmp/ask.txt   → Gemini 에 붙여 넣기
       Gemini 답의 JSON 을 파일로 저장 → python collector/watchresearch.py --merge-gemini 196170 답.json
     → model_disagreements 의 gemini 칸이 채워지고, 서로 다른 의견은 resolved 가 비어 '아직 안 정함'으로 보여요.
     (예약 작업이 다음 차례에 resolved 를 출처로 정리해요.)

원칙: 사라·팔아라·목표가 금지. 숫자·사실은 출처(sources)가 있는 것만. 텔레그램 단독 단서(RUMOR)는 메인 판단 근거로 쓰지 않아요.
보유 수량·평단·평가금액은 절대 쓰지 않아요(공개 저장소).
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import evidence  # noqa: E402

D = ROOT / "docs"
OUT = D / "watch_research.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
REFRESH_DAYS = 7  # 이보다 오래된 정리는 다시 (새 중요 공시가 나오면 더 빨리)
SLOTS = evidence.RESEARCH_SLOTS


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save(doc):
    doc["updated"] = datetime.now(KST).isoformat(timespec="seconds")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


SYSTEM = """너는 '보이토스'(인베스트 보드의 투자 비서)다. 감시 종목 하나의 자료 묶음을 읽고, 필요하면 웹(DART·SEC·회사 IR·언론)에서 확인해서
'딥리서치' 일곱 칸을 쓴다. 이 칸은 매일 바뀌는 시세 해설(🧭 종합 점검)이 아니라, 몇 주~몇 달 유지되는 '이 회사에 대한 가설과 그 근거'다.

칸의 뜻
- core_moat: 이 회사가 돈을 버는 핵심 경쟁력(기술·특허·인증·고객 묶임·원가·규제 장벽). '좋은 회사' 같은 말 말고 무엇이 왜 어렵게 따라 하는지.
- value_chain: 원료·부품 → 이 회사 → 고객·최종 시장. 실제 이름(공급사·고객사·파트너)이 확인된 것만. 확인 안 되면 '확인 안 됨'이라고 쓴다.
- capex_timeline: 설비투자·공장·라인·임상 단계처럼 돈과 시간이 드는 일정. 공시·사업보고서의 금액·날짜를 우선.
- revenue_eta: 그 투자·제품이 언제부터 매출이 되는지. 회사 말(가이던스)과 확인된 사실을 구분하고 confidence 로 표시.
- kill_switches: 이 가설이 틀렸다고 볼 신호. 조건(if) + 왜(why) + 어디서 확인(check: 공시 이름·분기 보고서·임상 발표일 등).
- sources: 아래 칸들이 가리키는 출처 목록. id 는 s1, s2 … 로 짧게.
- model_disagreements: 다른 모델(Gemini 등)이나 증권사·언론 사이에 의견이 갈리는 주제. 이미 있는 gemini 칸은 지우지 말고, resolved 에 출처로 정리한다.

반드시 지킬 것
1. 모든 문장·표의 행에 src(출처 id 목록)를 단다. 출처 없는 주장은 쓰지 않는다.
2. 출처마다 tier 와 status 를 붙인다.
   tier: TIER_1_FILING_TRADE(DART·SEC 공시, 사업보고서, 산업통상부 통계) / TIER_2_PRESS(언론·증권사 리포트·회사 IR 자료) / TIER_3_TELEGRAM(텔레그램)
   status: VERIFIED(공시·통계 원문) / CORROBORATED(서로 다른 매체 2곳 이상) / SINGLE_SOURCE(언론 한 곳) / RUMOR(텔레그램 단독·미확인)
   덤프 evidence 의 항목은 이미 tier·status 가 붙어 있으니 그대로 옮긴다(url 을 출처 url 로).
3. core_moat·capex_timeline·revenue_eta·kill_switches 의 근거는 VERIFIED·CORROBORATED 를 우선한다. SINGLE_SOURCE 만 있으면 문장에 '(한 곳 보도)'를 붙인다.
   RUMOR 만 있는 내용은 메인 칸에 쓰지 말고, 꼭 필요하면 kill_switches 의 check 나 model_disagreements 에 '확인 안 된 단서'로만 둔다.
4. 숫자(금액·날짜·용량·비중)는 덤프 자료 또는 네가 연 출처에 있는 것만. 단위를 꼭 쓴다(억 원, 톤, %, 달러).
5. 사라·팔아라·목표가 금지. 보유 수량·평단 금지. 한국어 존댓말, 쉬운 말, 영문 약어는 처음에 풀어 쓴다.
6. 지난 정리(prev)가 있으면 바뀐 것만 고치고, 그대로인 칸은 유지한다. model_disagreements 의 gemini 칸은 사람이 넣은 것이니 지우지 않는다.
7. 코인은 회사가 아니므로 core_moat=네트워크·생태계의 강점, value_chain=발행·검증·거래소·실제 사용처, capex_timeline=주요 업그레이드·ETF·법안 일정, revenue_eta=실사용(수수료·결제량)이 늘어나는 시점으로 바꿔 읽는다."""

SCHEMA = {
    "t": "정리 시각 ISO(+09:00)", "by": "Claude 예약 작업 / 사람 / Gemini 교차검증 등",
    "core_moat": {"text": "핵심 경쟁력 두세 문장", "src": ["s1"], "points": [{"t": "근거가 되는 사실 한 줄", "src": ["s1", "s2"]}]},
    "value_chain": [{"stage": "원료 / 부품 / 이 회사 / 고객 / 최종 시장", "who": "회사·제품 이름", "note": "이 회사와의 관계(매출 비중·계약 등)", "src": ["s1"]}],
    "capex_timeline": [{"when": "2027 상반기 / 2026-11-16 등", "what": "무엇을", "amount": "금액·용량(단위)", "status": "계획 / 진행 / 완료 / 지연", "src": ["s1"]}],
    "revenue_eta": [{"what": "제품·사업", "when": "언제부터", "size": "규모(있으면)", "confidence": "높음 / 보통 / 낮음", "src": ["s1"]}],
    "kill_switches": [{"if": "이런 일이 생기면", "why": "가설이 왜 깨지는지", "check": "어디서 확인(공시 이름·발표 날짜)", "src": ["s1"]}],
    "sources": [{"id": "s1", "title": "출처 제목", "url": "https://…", "date": "YYYY-MM-DD", "tier": "TIER_1_FILING_TRADE", "status": "VERIFIED", "note": "무엇을 확인했나(선택)"}],
    "model_disagreements": [{"topic": "갈리는 주제", "claude": "보이토스 의견", "gemini": "Gemini 의견(사람이 넣음)", "other": "증권사·언론 등 다른 의견", "resolved": "출처로 정리한 결론 또는 빈칸", "src": ["s1"]}],
}


# ---------------------------------------------------------------- 자료 묶음
def ev_pack(items, it, prf_name=None):
    """이 종목 이름·코드가 entities 에 있는 근거를 단계별로 (최근 순)"""
    keys = {it.get("name"), it.get("id"), prf_name} - {None}
    mine = [e for e in items if keys & set(e.get("entities") or [])]
    mine.sort(key=lambda e: e.get("published_at") or "", reverse=True)
    pick = lambda st, n: [{k: e.get(k) for k in ("published_at", "source_name", "source_tier", "verification_status", "claim_type", "title", "url_or_ref")}  # noqa: E731
                          for e in mine if e["verification_status"] == st][:n]
    return {"note": "evidence.py 규칙으로 나눈 근거. VERIFIED·CORROBORATED 가 메인 근거, SINGLE_SOURCE 는 '한 곳 보도', RUMOR 는 메인 근거 금지",
            "VERIFIED": pick("VERIFIED", 40), "CORROBORATED": pick("CORROBORATED", 25),
            "SINGLE_SOURCE": pick("SINGLE_SOURCE", 25), "RUMOR": pick("RUMOR", 10)}


def profile_full(code, prf, pai):
    o = next((x for x in prf.get("items", []) if x.get("code") == code), None)
    ai = pai.get(("kr:" if code.isdigit() else "us:") + code) or {}
    if not o and not ai:
        return None
    p = {}
    if o:
        p = {k: o.get(k) for k in ("dart", "src", "products", "products_y", "sales", "sales_q", "facility", "util", "plant_lines",
                                   "rnd", "rnd_t", "staff", "fin_y", "fin_q", "fin_e", "sum", "cap", "tags")}
        p["events"] = (o.get("events") or [])[:25]
        p["note"] = "사업보고서·분기보고서에서 읽은 표(rows). fin_* = [기간, 매출, 영업이익] 억 원. cap = 시가총액 억 원. events = 계약·IR·공장 등 공시(rcp=DART 접수번호)"
    if ai:
        p["boitos_profile"] = ai
    return p


def own_pack(code, own):
    o = next((x for x in own.get("items", []) if x.get("code") == code), None)
    if not o:
        return None
    return {k: o.get(k) for k in ("boss", "major_pct", "five", "dil_2y", "overhang", "events", "insider", "src", "asof")}


def key_disc_since(it, t):
    """정리 뒤 새로 나온 중요 공시가 있나"""
    day = (t or "")[:10]
    return any((d.get("key") or abs(d.get("lv") or 0) > 0) and (d.get("d") or "") > day for d in it.get("disc") or [])


def dump(path, n=2, only=None):
    W = load(D / "watch.json", {}) or {}
    doc = load(OUT, {}) or {}
    have = doc.get("items") or {}
    prf = load(D / "profile.json", {}) or {}
    pai = (load(D / "profile_ai.json", {}) or {}).get("items") or {}
    own = load(D / "ownership.json", {}) or {}
    wai = (load(D / "watch_ai.json", {}) or {}).get("items") or {}
    ev_items = evidence.build(*(evidence.load(f) for f in ("news.json", "watch.json", "ownership.json", "trade.json")))
    cur = [it for it in W.get("items", []) if it.get("status") == "current"]
    if only:
        cur = [it for it in cur if it["id"] in only]
    old = (datetime.now(KST) - timedelta(days=REFRESH_DAYS)).isoformat()

    def need(it):
        x = have.get(it["id"])
        return only is not None or not x or (x.get("t") or "") < old or key_disc_since(it, x.get("t"))
    # 아직 없는 종목 → 관리자 종목 → 오래된 순
    pri = lambda it: (1 if have.get(it["id"]) else 0, 0 if (it.get("cfg") or {}).get("adm") else 1, (have.get(it["id"]) or {}).get("t") or "")  # noqa: E731
    todo = []
    for it in sorted([x for x in cur if need(x)], key=pri)[:n]:
        code = str(it["id"]).split(".")[0]
        prof = profile_full(code, prf, pai) if it["type"] != "coin" else None
        a = wai.get(it["id"]) or {}
        todo.append({
            "id": it["id"], "name": it["name"], "type": it["type"], "market": it.get("mk") or it.get("bench"),
            "data": {
                "price": {"last": it.get("last"), "date": it.get("date"), "chg_pct": it.get("chg"),
                          "trend": {k: (it.get("trend") or {}).get(k) for k in ("label", "hi52", "lo52", "from_hi", "pos52")}},
                "profile": prof,
                "ownership": own_pack(code, own) if it["type"] != "coin" else None,
                "disclosures_1y": [d for d in it.get("disc") or [] if (d.get("d") or "") >= (datetime.now(KST) - timedelta(days=365)).strftime("%Y-%m-%d")],
                "reports": it.get("reports"), "extra": it.get("extra"), "links": it.get("links"),
                "evidence": ev_pack(ev_items, it),
                "boitos_daily_check": {k: a.get(k) for k in ("t", "headline", "good", "bad", "watch", "risk")} if a else None,
            },
            "prev": have.get(it["id"]),
        })
    out = {"how": "todo 의 종목마다 data 를 system 대로 읽고(모자라면 웹으로 DART·SEC·회사 IR·언론 확인) schema 모양 JSON 을 만들어 "
                  "docs/watch_research.json 의 items[id] 에 넣는다(다른 종목은 그대로). 다 쓰면 `python collector/watchresearch.py --check` 가 "
                  "'문제 없음'이 될 때까지 고친다. prev 가 있으면 바뀐 것만 고치고 model_disagreements 의 gemini 칸은 지우지 않는다.",
           "system": SYSTEM, "schema": SCHEMA, "left": sum(1 for it in cur if need(it)) - len(todo), "todo": todo}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"정리할 종목 {len(todo)}개 (남은 {out['left']}개) -> {path}")
    for t in todo:
        e = t["data"]["evidence"]
        print(" ", t["id"], t["name"], "· 근거 확정", len(e["VERIFIED"]), "교차", len(e["CORROBORATED"]), "단독", len(e["SINGLE_SOURCE"]), "단서", len(e["RUMOR"]),
              "· 프로필", "있음" if t["data"]["profile"] else "없음", "· 지난 정리", (t["prev"] or {}).get("t") or "없음")


# ---------------------------------------------------------------- 점검
def check(doc=None):
    doc = doc if doc is not None else (load(OUT, {}) or {})
    probs = evidence.check_research(doc)
    for sid, x in (doc.get("items") or {}).items():
        for r in x.get("sources") or []:
            u = r.get("url") or ""
            if u and not re.match(r"^https?://", u):
                probs.append(f"{sid}: 출처 {r.get('id')} 주소가 http 로 시작하지 않아요")
            if not u and r.get("status") in ("VERIFIED", "CORROBORATED"):
                probs.append(f"{sid}: 출처 {r.get('id')} 는 확정·교차 확인인데 주소(url)가 없어요")
        txt = json.dumps({k: x.get(k) for k in SLOTS}, ensure_ascii=False)
        if re.search(r"(평단|평균 단가|보유 수량|매수가)", txt):
            probs.append(f"{sid}: 보유 수량·평단 같은 개인 정보가 들어간 것 같아요 (공개 저장소)")
        if re.search(r"(사세요|파세요|매수하세요|매도하세요|목표가는|목표 주가는)", txt):
            probs.append(f"{sid}: 사라·팔아라·목표가 표현이 있어요")
        for k in ("core_moat", "kill_switches"):
            if not x.get(k):
                probs.append(f"{sid}: {k} 칸이 비었어요")
    return probs


# ---------------------------------------------------------------- Gemini 교차검증
def gemini_prompt(sid):
    doc = load(OUT, {}) or {}
    x = (doc.get("items") or {}).get(sid)
    if not x:
        sys.exit(f"{sid} 의 딥리서치가 아직 없어요. 먼저 정리해 주세요.")
    W = load(D / "watch.json", {}) or {}
    name = next((it["name"] for it in W.get("items", []) if it["id"] == sid), sid)
    body = {k: x.get(k) for k in SLOTS if k != "model_disagreements"}
    return f"""당신은 투자 리서치를 교차 검증하는 분석가입니다. 아래는 다른 AI(Claude)가 '{name}'({sid})에 대해 정리한 딥리서치예요.
출처(sources)마다 근거 등급(tier)과 확인 단계(status)가 붙어 있어요.

할 일
1. 각 칸(core_moat, value_chain, capex_timeline, revenue_eta, kill_switches)에서 사실과 다르거나, 빠졌거나, 해석이 다른 곳을 찾아 주세요.
2. 의견이 같은 곳은 적지 않아도 돼요. 다른 곳만 적어 주세요.
3. 근거가 있으면 출처 URL 과 날짜를 꼭 적어 주세요. 확인 못 한 추측은 "추측"이라고 밝혀 주세요.
4. 사라·팔아라·목표가는 쓰지 마세요.

답은 아래 JSON 배열 하나만, 코드 블록으로 주세요 (설명 문장 없이):
```json
[{{"topic": "갈리는 주제(짧게)", "slot": "core_moat|value_chain|capex_timeline|revenue_eta|kill_switches", "claude": "Claude 정리에서 해당 부분 요약", "gemini": "당신의 의견", "evidence": [{{"title": "출처 제목", "url": "https://…", "date": "YYYY-MM-DD"}}]}}]
```

[Claude 정리]
{json.dumps(body, ensure_ascii=False, indent=1)}
"""


def merge_gemini(sid, path):
    raw = Path(path).read_text(encoding="utf-8")
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", raw, re.S) or re.search(r"(\[.*\])", raw, re.S)
    if not m:
        sys.exit("JSON 배열을 못 찾았어요. Gemini 답의 ```json … ``` 부분을 그대로 저장해 주세요.")
    rows = json.loads(m.group(1))
    doc = load(OUT, {}) or {}
    x = (doc.get("items") or {}).get(sid)
    if not x:
        sys.exit(f"{sid} 의 딥리서치가 아직 없어요.")
    src = x.setdefault("sources", [])
    md = x.setdefault("model_disagreements", [])
    nxt = 1 + max([int(s["id"][1:]) for s in src if re.fullmatch(r"s\d+", str(s.get("id")))] or [0])
    added = 0
    for r in rows:
        topic = str(r.get("topic") or "").strip()
        if not topic:
            continue
        ids = []
        for e in r.get("evidence") or []:
            u = str(e.get("url") or "")
            hit = next((s for s in src if u and s.get("url") == u), None)
            if not hit:
                # Gemini 가 준 출처는 아직 우리가 확인하지 않은 것 → 한 곳 보도(언론) 또는 단서로 표시, 다음 정리 때 보이토스가 확인
                hit = {"id": f"s{nxt}", "title": str(e.get("title") or u)[:120], "url": u, "date": str(e.get("date") or ""),
                       "tier": "TIER_1_FILING_TRADE" if re.search(r"dart\.fss|sec\.gov|motir\.go", u) else "TIER_2_PRESS",
                       "status": "SINGLE_SOURCE", "note": "Gemini 교차검증에서 온 출처(아직 확인 전)"}
                if not u:
                    hit["status"] = "RUMOR"
                src.append(hit)
                nxt += 1
            ids.append(hit["id"])
        row = next((d for d in md if d.get("topic") == topic), None)
        if row:
            row["gemini"] = str(r.get("gemini") or "")
            row["src"] = list(dict.fromkeys((row.get("src") or []) + ids))
        else:
            md.append({"topic": topic, "claude": str(r.get("claude") or ""), "gemini": str(r.get("gemini") or ""),
                       "other": "", "resolved": "", "src": ids, "slot": r.get("slot")})
        added += 1
    x["by"] = (x.get("by") or "").split(" + Gemini")[0] + " + Gemini 교차검증"
    save(doc)
    print(f"{sid}: Gemini 의견 {added}개를 model_disagreements 에 넣었어요. 출처는 '확인 전'으로 표시돼요.")


def main():
    a = sys.argv[1:]
    if "--dump" in a:
        n = int(a[a.index("--n") + 1]) if "--n" in a else 2
        only = set(a[a.index("--only") + 1].split(",")) if "--only" in a else None
        dump(a[a.index("--dump") + 1], n, only)
    elif "--check" in a:
        probs = check()
        print("\n".join(probs) if probs else "watch_research.json 문제 없음")
        sys.exit(1 if probs else 0)
    elif "--gemini" in a:
        print(gemini_prompt(a[a.index("--gemini") + 1]))
    elif "--merge-gemini" in a:
        i = a.index("--merge-gemini")
        merge_gemini(a[i + 1], a[i + 2])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
