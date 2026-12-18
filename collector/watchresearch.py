"""🔬 종목 딥리서치·교차검증 채우기 (2026-12-18)

docs/watch_research.json(main 전용) 의 items[종목 id] 에
  core_moat · value_chain · capex_timeline · revenue_eta · kill_switches · sources · model_disagreements
를 채우는 도구예요. 화면: 🔭 종목 감시 → 종목 상세 → 🔬 딥리서치 탭.

흐름
  1) 예약 작업(보이토스, 하루 1종목, 매일 베트남 03:53):
       python collector/watchresearch.py --dump /tmp/wrs.json [--n 1] [--only 196170,PLUG.O]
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
  원문 대조 전이라 정할 수 없으면 resolved 를 false 로 두고 pending 에 무엇을 확인해야 하는지 쓴다(임의로 하나를 고르지 않는다).
- aux(보조 블록, 선택): 일곱 칸을 보태는 칸. 근거가 있을 때만 채운다.
  · competition: 경쟁사·대체재와 이 회사의 자리(점유율·인증·원가 등 확인된 것만)
  · financial_buffer: 재무 완충력 — 현금성 자산, 차입금, 전환사채(CB)·유상증자 같은 조달·희석 요인(기준일과 금액, 단위)
  · catalysts: 앞으로의 촉매·일정 위험(실적 발표, 임상·인증 결과, CB 전환 청구 시작일, 계약 만료일 등). kind 는 촉매 / 위험 / 둘 다

반드시 지킬 것
1. 모든 문장·표의 행에 src(출처 id 목록)를 단다. 출처 없는 주장은 쓰지 않는다.
2. 출처마다 tier 와 status 를 붙인다.
   tier: TIER_1_FILING_TRADE(DART·SEC 공시, 사업보고서, 산업통상부 통계) / TIER_2_PRESS(언론·증권사 리포트·회사 IR 자료) / TIER_3_TELEGRAM(텔레그램)
   status: VERIFIED(공시·통계 원문) / CORROBORATED(서로 다른 매체 2곳 이상) / SINGLE_SOURCE(언론 한 곳) / RUMOR(텔레그램 단독·미확인)
   덤프 evidence 의 항목은 이미 tier·status 가 붙어 있으니 그대로 옮긴다(url 을 출처 url 로).
3. core_moat·capex_timeline·revenue_eta·kill_switches 의 근거는 VERIFIED·CORROBORATED 를 우선한다. SINGLE_SOURCE 만 있으면 문장에 '(한 곳 보도)'를 붙인다
   (화면에서는 '보조 참고'로 흐리게 보여요. Gemini 가 준 '확인 전' 출처도 같아요).
   RUMOR 만 있는 내용은 메인 칸에 쓰지 않는다(--check 가 실패로 잡아요). 꼭 필요하면 model_disagreements 에 '확인 안 된 단서'로만 둔다.
   금액·규모를 모르면 '미확인'으로 두고, 상태·확신도를 단정하지 않는다(금액 미확인인데 그냥 '완료', 규모 미확인인데 확신도 '높음' 금지 — --check 경고).
   data.capex_filings 에 공시 본문에서 읽은 투자금액이 있으면 그 값을 쓴다(정정 공시는 정정 후 값, 정정 전 값은 note 에).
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
    "model_disagreements": [{"topic": "갈리는 주제", "claude": "보이토스 의견", "gemini": "Gemini 의견(사람이 넣음)", "other": "증권사·언론 등 다른 의견",
                             "resolved": "출처로 정리한 결론, 또는 false(원문 대조 전이라 아직 안 정함)", "pending": "resolved 가 false 일 때 무엇을 확인해야 하나", "src": ["s1"]}],
    "aux": {"competition": [{"who": "경쟁사·대체재", "position": "이 회사와 견준 자리(확인된 것만)", "src": ["s1"]}],
            "financial_buffer": [{"item": "현금성 자산 / 차입금 / CB / 유상증자", "value": "금액(단위)", "asof": "기준일", "note": "희석·만기 등", "src": ["s1"]}],
            "catalysts": [{"when": "날짜·분기", "what": "무슨 일정", "kind": "촉매 / 위험 / 둘 다", "note": "왜 중요한가", "src": ["s1"]}]},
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
    fil = (load(D / "filings.json", {}) or {}).get("items") or {}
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
                "capex_filings": [{k: v for k, v in f.items() if k not in ("lines", "head")} | {"rcp": r}
                                  for r, f in fil.items() if f.get("stock") == it["id"]] or None,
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
UNK = re.compile(r"미확인|확인\s*전|확인\s*안\s*됨|추측|모름")
SURE = re.compile(r"확실히|틀림없|반드시|분명히|확정적으로|100%\s*(?:확실|보장)")
YM = re.compile(r"(20\d\d)[-.](\d{1,2})(?:[-.](\d{1,2}))?")


def _blank(v):
    return not str(v or "").strip() or bool(UNK.search(str(v)))


def _ym(s):
    m = YM.search(str(s or ""))
    return f"{m.group(1)}-{int(m.group(2)):02d}" if m else None


def warnings(doc, filings=None, today=None):
    """규칙으로 찾는 '아마 틀렸을' 곳 (경고, 점검 실패는 아님): 날짜 역전·불일치, 미확인인데 단정한 요약,
    단독 보도만 근거인데 표시 없음, 공시 본문 금액이 있는데 '미확인'으로 남은 칸"""
    today = today or datetime.now(KST).strftime("%Y-%m-%d")
    fil = (filings or {}).get("items") or {}
    out = []
    for sid, x in ((doc or {}).get("items") or {}).items():
        src = {r.get("id"): r for r in x.get("sources") or []}
        for r in src.values():
            d = str(r.get("date") or "")
            if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
                out.append(f"{sid}: 출처 {r.get('id')} 날짜 '{d}' 는 YYYY-MM-DD 모양이 아니에요")
            if d and d > today:
                out.append(f"{sid}: 출처 {r.get('id')} 날짜 {d} 가 오늘({today})보다 뒤예요 (날짜 역전)")
            m = re.search(r"rcpNo=(\d{8})", r.get("url") or "")
            if m and d and d.replace("-", "") != m.group(1):
                out.append(f"{sid}: 출처 {r.get('id')} 날짜 {d} 와 DART 접수번호 날짜 {m.group(1)} 가 달라요")
        for k, c in evidence.research_claims(x):
            ids = c.get("src") or []
            st = [src[i].get("status") for i in ids if i in src]
            body = json.dumps({a: v for a, v in c.items() if a not in ("src",)}, ensure_ascii=False)
            if st and k != "model_disagreements" and all(v == "SINGLE_SOURCE" for v in st) and not re.search(r"한 곳 보도|보조 참고|확인 전", body):
                out.append(f"{sid}: {k} 는 단독 보도·확인 전 출처만 근거예요 — 글에 '(한 곳 보도)'를 붙이거나 보조 참고로 옮기세요")
            if SURE.search(body) and not (st and all(v == "VERIFIED" for v in st)):
                out.append(f"{sid}: {k} 에 단정하는 말({SURE.search(body).group(0)})이 있는데 근거가 공시 원문(VERIFIED)만은 아니에요")
        for c in x.get("capex_timeline") or []:
            what = (c.get("what") or "")[:30]
            amt, stt = c.get("amount"), str(c.get("status") or "")
            if _blank(amt) and not re.search(r"해당\s*없음", str(amt or "")) and stt.strip() == "완료":
                out.append(f"{sid}: capex '{what}' 금액이 비었거나 미확인인데 상태를 그냥 '완료'로 단정했어요 — '완료(투자 결정)'처럼 무엇이 끝났는지 쓰거나 금액에 '해당 없음'")
            w = _ym(c.get("when"))
            if w and re.search(r"완료|안정화", stt) and w > today[:7]:
                out.append(f"{sid}: capex '{what}' 가 '{stt}' 인데 날짜 {c.get('when')} 가 앞으로예요 (날짜 역전)")
            ds = [str(src[i].get("date") or "")[:7] for i in c.get("src") or [] if i in src and src[i].get("date")]
            if w and ds and re.search(r"완료|안정화", stt) and max(ds) < w:
                out.append(f"{sid}: capex '{what}' 는 {c.get('when')} 에 '{stt}' 라는데 근거 출처가 모두 그보다 먼저 나왔어요 (시각 역전)")
            if _blank(amt):
                for i in c.get("src") or []:
                    m = re.search(r"rcpNo=(\d{14})", (src.get(i) or {}).get("url") or "")
                    f = fil.get(m.group(1)) if m else None
                    if f and f.get("amount_eok") is not None:
                        out.append(f"{sid}: capex '{what}' 금액이 미확인인데 공시 본문({i})에서 읽은 투자금액 {f['amount_eok']:,}억 원이 있어요 (docs/filings.json) — 원문 확인 뒤 채우세요")
        for c in x.get("revenue_eta") or []:
            what = (c.get("what") or "")[:30]
            conf = str(c.get("confidence") or "")
            if _blank(c.get("size")) and conf == "높음" and not re.search(r"이미\s*매출", str(c.get("when") or "")):
                out.append(f"{sid}: revenue_eta '{what}' 규모가 비었거나 미확인인데 확신도를 '높음'으로 뒀어요")
            if UNK.search(str(c.get("when") or "")) and conf in ("높음", "보통"):
                out.append(f"{sid}: revenue_eta '{what}' 시점이 미확인인데 확신도를 '{conf}'(으)로 뒀어요")
    return out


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
        txt = json.dumps({k: x.get(k) for k in (*SLOTS, "aux")}, ensure_ascii=False)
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
    body = {k: x.get(k) for k in (*SLOTS, "aux") if k != "model_disagreements" and x.get(k) is not None}
    return f"""당신은 투자 리서치를 교차 검증하는 분석가입니다. 아래는 다른 AI(Claude)가 '{name}'({sid})에 대해 정리한 딥리서치예요.
출처(sources)마다 근거 등급(tier)과 확인 단계(status)가 붙어 있어요.

할 일
1. 각 칸(core_moat, value_chain, capex_timeline, revenue_eta, kill_switches, 있으면 aux 의 competition·financial_buffer·catalysts)에서 사실과 다르거나, 빠졌거나, 해석이 다른 곳을 찾아 주세요.
2. 의견이 같은 곳은 적지 않아도 돼요. 다른 곳만 적어 주세요.
3. 근거가 있으면 출처 URL 과 날짜를 꼭 적어 주세요. 확인 못 한 추측은 "추측"이라고 밝혀 주세요.
4. 사라·팔아라·목표가는 쓰지 마세요.

답은 아래 JSON 배열 하나만, 코드 블록으로 주세요 (설명 문장 없이):
```json
[{{"topic": "갈리는 주제(짧게)", "slot": "core_moat|value_chain|capex_timeline|revenue_eta|kill_switches|aux.competition|aux.financial_buffer|aux.catalysts", "claude": "Claude 정리에서 해당 부분 요약", "gemini": "당신의 의견", "evidence": [{{"title": "출처 제목", "url": "https://…", "date": "YYYY-MM-DD"}}]}}]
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
        n = int(a[a.index("--n") + 1]) if "--n" in a else 1
        only = set(a[a.index("--only") + 1].split(",")) if "--only" in a else None
        dump(a[a.index("--dump") + 1], n, only)
    elif "--check" in a:
        doc = load(OUT, {}) or {}
        probs, warns = check(doc), warnings(doc, load(D / "filings.json", {}))
        print("\n".join(probs) if probs else "watch_research.json 문제 없음")
        if warns:
            print(f"\n경고 {len(warns)}개 (점검 실패는 아니지만 고치는 게 좋아요):")
            print("\n".join("  · " + w for w in warns))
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
