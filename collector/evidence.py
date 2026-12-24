"""근거 목록 -> docs/evidence.json (무료, AI 없음, 2026-12-18)

수집 자료(news.json, watch.json, ownership.json, trade.json)를 한 모양의 '근거'로 바꾸고
출처 등급과 확인 단계를 붙여요. 규칙은 src/lib/evidenceSchema.js · evidenceAdapters.js 와 같아요
(둘 중 하나를 고치면 다른 쪽도 같이 고쳐 주세요. 맨 아래 --check 로 두 쪽 결과를 비교할 수 있어요).

  출처 등급   TIER_1_FILING_TRADE 공시(DART·SEC)·산업통상부 수출입 / TIER_2_PRESS 언론 / TIER_3_TELEGRAM 텔레그램
  확인 단계   VERIFIED 공시·무역통계 / CORROBORATED 다른 매체 1곳 이상이 같은 이야기 /
              SINGLE_SOURCE 언론 한 곳만 보도 / RUMOR 텔레그램 단독 (메인 사실에서 격리)
  메인 사실   VERIFIED + CORROBORATED 만 (is_main_fact_eligible)

  python collector/evidence.py          만들기 (docs/evidence.json)
  python collector/evidence.py --print  만들고 요약만 보여 주기
  python collector/evidence.py --check-research   docs/watch_research.json 형식 점검 (만들지는 않음)
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
OUT = DOCS / "evidence.json"
VIEW = DOCS / "evidence_view.json"   # 화면용 작은 요약 (종목·이슈별 단계 건수 + 원문 링크)

TIER1, TIER2, TIER3 = "TIER_1_FILING_TRADE", "TIER_2_PRESS", "TIER_3_TELEGRAM"
VERIFIED, CORROBORATED, SINGLE, RUMOR = "VERIFIED", "CORROBORATED", "SINGLE_SOURCE", "RUMOR"
DART_VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="

# ── 비밀값 칸 이름 걸러 내기 (JS 의 SECRET_KEY_NAMES 와 같음) ──
SECRET_KEY_NAMES = {
    "api_key", "apikey", "access_key", "secret_key", "private_key", "client_secret",
    "access_token", "refresh_token", "id_token", "auth_token", "bearer_token", "session_token", "token",
    "secret", "password", "passwd", "pwd", "authorization", "cookie", "set_cookie", "bearer",
}


def normalize_key_name(k):
    n = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(k))
    n = re.sub(r"[^A-Za-z0-9]+", "_", n).strip("_")
    return n.lower()


def is_secret_key(k):
    n = normalize_key_name(k)
    if not n:
        return False
    return n in SECRET_KEY_NAMES or any(n.endswith("_" + s) for s in SECRET_KEY_NAMES)


def sanitize_meta(meta):
    return {k: v for k, v in (meta or {}).items() if not is_secret_key(k)}


def hash_text(s):
    """JS hashText 와 같은 값 (FNV-1a 32비트, UTF-16 글자 단위)"""
    h = 2166136261
    b = s.encode("utf-16-le")
    for i in range(0, len(b), 2):
        h ^= b[i] | (b[i + 1] << 8)
        h = (h * 16777619) & 0xFFFFFFFF
    return format(h, "x")


def is_main_eligible(status):
    return status in (VERIFIED, CORROBORATED)


def usage_of(status):
    """쓰임: main(메인 사실) · support(보조 참고: 단독 보도·확인 전) · lead(격리 단서)"""
    return "main" if is_main_eligible(status) else ("lead" if status == RUMOR else "support")


def js_trim(s):
    """JS String.trim 과 같게 (BOM·줄 바꿈 포함 공백 지우기)"""
    return (s or "").strip(" \t\n\r\v\f\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")


def normalize(raw, observed_at):
    st = (raw.get("sourceType") or "press").lower()
    tier, status = TIER2, (CORROBORATED if raw.get("corroborated") else SINGLE)
    if st in ("dart", "sec", "trade", "customs"):
        tier, status = TIER1, VERIFIED
    elif st in ("telegram", "tg"):
        tier, status = TIER3, (CORROBORATED if raw.get("corroborated") else RUMOR)
    pub = raw.get("publishedAt") or None
    ents = []
    for e in raw.get("entities") or []:
        if e and e not in ents:
            ents.append(e)
    return {
        "id": raw.get("id") or st + ":" + hash_text("|".join([raw.get("url") or "", raw.get("title") or "", pub or ""])),
        "source_tier": tier,
        "source_name": raw.get("sourceName") or st,
        "verification_status": status,
        "published_at": pub,
        "observed_at": observed_at,
        "entities": ents,
        "claim_type": raw.get("claimType") or "general",
        "title": js_trim(raw.get("title")),
        "summary": js_trim(raw.get("summary")),
        "url_or_ref": raw.get("url") or "",
        "is_main_fact_eligible": is_main_eligible(status),
        "usage": usage_of(status),
        "meta": sanitize_meta(raw.get("meta")),
    }


# ── 제목 낱말로 claim_type 추정 (앞에서부터 먼저 맞는 것) ──
CLAIM_RULES = [
    ("rumor", re.compile(r"(찌라시|루머|카더라|미확인|소문|(인수|매각|합병|퇴진|사임|부도|상장|철수|교체|파산)설)")),
    ("filing", re.compile(r"(공시|보고서|신고서|8-K|10-Q|10-K|13F|Form\s?4)", re.I)),
    ("contract", re.compile(r"(수주|공급계약|계약 체결|단일판매|MOU|협약|기술이전|라이선스)", re.I)),
    ("capex", re.compile(r"(증설|신공장|설비투자|공장 건설|CAPEX|투자 결정|라인 구축)", re.I)),
    ("trade", re.compile(r"(수출|수입|무역수지|관세)")),
    ("price", re.compile(r"(급등|급락|상한가|하한가|신고가|주가|목표가|%\s*(상승|하락))")),
]


def guess_claim_type(title):
    for t, rx in CLAIM_RULES:
        if rx.search(title or ""):
            return t
    return "general"


def js_num(v):
    """JS 가 숫자를 글자로 바꾸는 모양과 같게 (25.0 -> '25')"""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# ── 어댑터 ──
def from_news_item(it, watch_names, now):
    is_tg = str(it.get("id", "")).startswith("tg:")
    text = f"{it.get('title') or ''} {it.get('summary') or ''} {' '.join(it.get('kw') or [])}"
    return normalize({
        "id": it.get("id"), "sourceType": "telegram" if is_tg else "press", "sourceName": it.get("source"),
        "publishedAt": it.get("time"), "entities": [n for n in watch_names if n and n in text],
        "claimType": guess_claim_type(it.get("title")), "title": it.get("title"), "summary": it.get("summary"),
        "url": it.get("url"), "corroborated": False,
        "meta": {"market": it.get("market"), "breaking": bool(it.get("breaking")), "linked_url": it.get("link") or ""},
    }, now)


def from_watch_disclosure(s, d, now):
    us = s.get("type") == "us"
    who = d.get("who")
    return normalize({
        "sourceType": "sec" if us else "dart", "sourceName": "SEC EDGAR" if us else "DART",
        "publishedAt": d.get("d"), "entities": [s.get("name"), s.get("id")],
        "claimType": "contract" if guess_claim_type(d.get("t")) == "contract" else "filing",
        "title": d.get("t"), "summary": f"제출인: {who}" if who and who != "SEC" else "", "url": d.get("u"),
        "meta": {"stock_id": s.get("id"), "filer": who, "tone": d.get("lv"), "is_major_filing": bool(d.get("key"))},
    }, now)


def from_watch_news(s, n, now):
    return normalize({
        "sourceType": "press", "sourceName": n.get("s"), "publishedAt": n.get("time") or None,
        "entities": [s.get("name"), s.get("id")], "claimType": guess_claim_type(n.get("t")),
        "title": n.get("t"), "url": n.get("u"),
        "meta": {"stock_id": s.get("id"), "sentiment": n.get("sent"), "about_stock": bool(n.get("subj"))},
    }, now)


def from_ownership_event(co, ev, now):
    us = co.get("mk") == "us"
    return normalize({
        "sourceType": "sec" if us else "dart", "sourceName": "SEC EDGAR" if us else "DART",
        "publishedAt": ev.get("d"), "entities": [co.get("name"), co.get("code")], "claimType": "filing",
        "title": ev.get("t"), "summary": " · ".join(x for x in (ev.get("lb"), ev.get("who") and f"제출인: {ev.get('who')}") if x),
        "url": DART_VIEW + ev["rcp"] if ev.get("rcp") else "",
        "meta": {"stock_id": co.get("code"), "event_kind": ev.get("k"), "rcp_no": ev.get("rcp")},
    }, now)


def from_trade_month(m, now):
    if m.get("exp") is None:
        return None
    y, mo = m["ym"].split("-")
    pct = lambda v: "?" if v is None else f"{'+' if v > 0 else ''}{js_num(v)}%"
    return normalize({
        "sourceType": "trade", "sourceName": "산업통상부 월 수출입 동향(관세청 통관 잠정치)",
        "publishedAt": f"{m['ym']}-01", "claimType": "trade", "title": f"{y}년 {int(mo)}월 수출입 동향",
        "summary": ", ".join(x for x in (
            f"수출 {js_num(m['exp'])}억 달러({pct(m.get('exp_yoy'))})",
            m.get("imp") is not None and f"수입 {js_num(m['imp'])}억 달러({pct(m.get('imp_yoy'))})",
            m.get("bal") is not None and f"무역수지 {js_num(m['bal'])}억 달러") if x),
        "url": m.get("url") or "",
        "meta": {k: m.get(k) for k in ("ym", "exp", "exp_yoy", "imp", "imp_yoy", "bal")},
    }, now)


def from_trade_product(p, url, now):
    return normalize({
        "sourceType": "trade", "sourceName": "산업통상부 월 수출입 동향",
        "publishedAt": f"{p['last_ym']}-01" if p.get("last_ym") else None, "entities": [p.get("name")],
        "claimType": "trade",
        "title": f"{p.get('name')} {p.get('last_ym')} 수출 {js_num(p.get('last'))}억 달러 (1년 전보다 {js_num(p.get('yoy'))}%)",
        "summary": f"최근 3개월 평균 증감률 {js_num(p.get('yoy3'))}%, 흐름 {p.get('trend')}, 수출 비중 {js_num(p.get('share'))}%",
        "url": url,
        "meta": {"product": p.get("name"), "yoy": p.get("yoy"), "yoy3": p.get("yoy3"), "trend": p.get("trend"), "tags": p.get("tags") or []},
    }, now)


# ── 교차 확인 (JS crossCorroborate 와 같은 규칙) ──
STRIP = re.compile(r"[\s\[\]()…·\"'“”‘’.,!?:\-]")


def bigrams(s):
    t = STRIP.sub("", s or "")
    return list(dict.fromkeys(t[i:i + 2] for i in range(len(t) - 1)))


def outlet(name):
    parts = str(name or "").split()
    return parts[0] if parts else ""


def to_ms(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp() * 1000


# 반대 방향 낱말 짝: 같은 이야기로 묶였어도 한쪽은 A, 다른 쪽은 B 면 서로 다른 말을 하는 것 → 승격 보류.
# 한 제목에 양쪽 낱말이 다 있으면(예: '하락 출발 후 상승 전환') 방향을 모른다고 보고 따지지 않아요.
CONFLICT_PAIRS = [
    ("확대", "축소"), ("증가", "감소"), ("상향", "하향"), ("인상", "인하"), ("흑자", "적자"),
    ("호조", "부진"), ("통과", "부결"), ("순매수", "순매도"),
    ("승인|허가", "반려|불허|거절"),
    ("수주|체결", "해지|취소|철회|파기"),
    ("상승|급등|강세", "하락|급락|약세"),
]
CONFLICT_RX = [(re.compile(a), re.compile(b)) for a, b in CONFLICT_PAIRS]
FUTURE_SLACK_MS = 3600e3   # 수집 시각보다 1시간 넘게 뒤인 발행 시각은 믿지 않아요
COPY_MIN = 30              # 요약 글이 30자 넘게 똑같으면 옮겨 실은 글(독립 확인 아님)


def directions(title):
    out = []
    for a, b in CONFLICT_RX:
        ha, hb = bool(a.search(title or "")), bool(b.search(title or ""))
        out.append("A" if ha and not hb else ("B" if hb and not ha else ""))
    return out


def conflicts(da, db):
    return any(x and y and x != y for x, y in zip(da, db))


def cross_corroborate(items, threshold=0.45, window_hours=48, min_sources=2, now=None):
    """같은 이야기를 다른 매체가 했으면 CORROBORATED 로 올려요. 가드레일:
    - 반대 방향 낱말이 부딪히면 올리지 않음(meta.corroboration_hold reason=conflict)
    - 발행 시각이 수집 시각보다 뒤(역전)면 올리지도, 근거로 세지도 않음(reason=time)
    - 발행 시각이 없는 글은 시차를 못 재니 근거로 세지 않음
    - 요약이 똑같은 글(옮겨 실음)은 독립 출처로 세지 않음"""
    grams = [bigrams(e["title"]) for e in items]
    ms = [to_ms(e["published_at"]) for e in items]
    obs = [to_ms(e.get("observed_at")) for e in items]
    if now is not None:
        obs = [to_ms(now)] * len(items)
    future = [m is not None and o is not None and m - o > FUTURE_SLACK_MS for m, o in zip(ms, obs)]
    dirs = [directions(e["title"]) for e in items]
    index = {}
    for j, g in enumerate(grams):
        for b in g:
            index.setdefault(b, []).append(j)
    out = []
    for i, e in enumerate(items):
        needs = (e["source_tier"] == TIER3 and e["verification_status"] == RUMOR) or e["verification_status"] == SINGLE
        if not needs or not grams[i]:
            out.append(e)
            continue
        if future[i]:
            out.append({**e, "meta": {**e["meta"], "corroboration_hold": {"reason": "time"}}})
            continue
        shared = {}
        for b in grams[i]:
            for j in index[b]:
                if j != i:
                    shared[j] = shared.get(j, 0) + 1
        outlets, refs, non_tg, clash = {outlet(e["source_name"])}, [], 0, []
        for j, n in shared.items():
            o = items[j]
            if n / (len(grams[i]) + len(grams[j]) - n) < threshold:
                continue
            if ms[i] is None or ms[j] is None or future[j] or abs(ms[i] - ms[j]) > window_hours * 3600e3:
                continue
            if conflicts(dirs[i], dirs[j]):
                clash.append(o["id"])
                continue
            if outlet(o["source_name"]) in outlets:
                continue
            if o["url_or_ref"] and o["url_or_ref"] == (e["meta"] or {}).get("linked_url"):
                continue  # 텔레그램이 걸어 둔 원문 자체는 독립 확인이 아님
            if len(e["summary"]) >= COPY_MIN and o["summary"] == e["summary"]:
                continue  # 같은 글을 옮겨 실은 것
            outlets.add(outlet(o["source_name"]))
            refs.append(o["id"])
            if o["source_tier"] != TIER3:
                non_tg += 1
        if clash:
            out.append({**e, "meta": {**e["meta"], "corroboration_hold": {"reason": "conflict", "with": clash[:5]}}})
            continue
        if len(outlets) < min_sources or non_tg == 0:
            out.append(e)
            continue
        out.append({**e, "verification_status": CORROBORATED, "is_main_fact_eligible": True, "usage": "main",
                    "meta": {**e["meta"], "corroborated_by": refs[:5]}})
    return out


def build(news, watch, ownership, trade, now=None):
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = []
    stocks = (watch or {}).get("items") or []
    names = [s.get("name") for s in stocks if s.get("name")]
    for it in (news or {}).get("items") or []:
        out.append(from_news_item(it, names, now))
    for s in stocks:
        out += [from_watch_disclosure(s, d, now) for d in s.get("disc") or []]
        out += [from_watch_news(s, n, now) for n in s.get("news") or []]
    for co in (ownership or {}).get("items") or []:
        out += [from_ownership_event(co, ev, now) for ev in co.get("events") or []]
    if trade:
        months = [x for x in (from_trade_month(m, now) for m in trade.get("months") or []) if x]
        out += months
        last = months[-1]["url_or_ref"] if months else ""
        out += [from_trade_product(p, last, now) for p in trade.get("items") or []]
    seen, uniq = set(), []
    for e in out:
        if e["id"] not in seen:
            seen.add(e["id"])
            uniq.append(e)
    return cross_corroborate(uniq, now=now)


def load(name):
    try:
        return json.loads((DOCS / name).read_text(encoding="utf-8"))
    except Exception:
        return None


def summarize(items, watch_names=(), top=15):
    """브리핑·점검용 요약: 등급·단계별 건수, 단독 보도 건수, 격리된 단서(RUMOR) 최근 목록"""
    counts = {}
    for e in items:
        k = f"{e['source_tier']}/{e['verification_status']}"
        counts[k] = counts.get(k, 0) + 1
    rumors = sorted((e for e in items if e["verification_status"] == RUMOR),
                    key=lambda e: e["published_at"] or "", reverse=True)
    by_claim, by_stock = {}, {}
    for e in rumors:
        by_claim[e["claim_type"]] = by_claim.get(e["claim_type"], 0) + 1
        for n in e["entities"]:
            by_stock[n] = by_stock.get(n, 0) + 1
    pick = [e for e in rumors if e["entities"]][:top] or rumors[:top]
    return {
        "건수": {"전체": len(items), "메인 사실(확정+교차 확인)": sum(e["is_main_fact_eligible"] for e in items),
                "확정 VERIFIED": sum(e["verification_status"] == VERIFIED for e in items),
                "교차 확인 CORROBORATED": sum(e["verification_status"] == CORROBORATED for e in items),
                "단독 보도 SINGLE_SOURCE": sum(e["verification_status"] == SINGLE for e in items),
                "격리 단서 RUMOR": len(rumors),
                "승격 보류(반대 방향 충돌)": sum(((e["meta"] or {}).get("corroboration_hold") or {}).get("reason") == "conflict" for e in items),
                "승격 보류(발행 시각 역전)": sum(((e["meta"] or {}).get("corroboration_hold") or {}).get("reason") == "time" for e in items)},
        "쓰임 규칙": "main=메인 사실(확정·교차 확인)만 판단 근거 / support=보조 참고(단독 보도·확인 전, '한 곳 보도'라고 밝히고 보탬으로만) / lead=격리 단서(확인할 거리로만)",
        "등급·단계별": counts,
        "격리 단서 요약": {
            "규칙": "텔레그램 단독(언론·공시 확인 없음)이라 메인 사실로 쓰지 않아요. 확인할 거리로만 써요.",
            "주장 갈래별": dict(sorted(by_claim.items(), key=lambda x: -x[1])),
            "감시 종목별": dict(sorted(by_stock.items(), key=lambda x: -x[1])),
            "최근": [{"시각": e["published_at"], "채널": e["source_name"], "제목": e["title"][:120],
                     "갈래": e["claim_type"], "종목": e["entities"], "주소": e["url_or_ref"]} for e in pick],
        },
    }


CLAIM_KO = {"filing": "공시", "contract": "계약", "capex": "설비투자", "trade": "수출입", "price": "주가", "rumor": "소문", "general": "일반"}


def view(items, watch, per=5):
    """화면(🔬 딥리서치 탭 위 '근거 현황')용: 종목·이슈별 단계 건수와 최근 원문 링크. 전건 목록은 evidence.json"""
    stocks = [s for s in (watch or {}).get("items") or [] if s.get("name")]
    byname = {s["name"]: s["id"] for s in stocks}
    row = lambda e: {"d": (e["published_at"] or "")[:16], "src": e["source_name"], "t": e["title"][:90],  # noqa: E731
                     "u": e["url_or_ref"], "st": e["verification_status"], "c": e["claim_type"],
                     **({"hold": e["meta"]["corroboration_hold"]["reason"]} if (e["meta"] or {}).get("corroboration_hold") else {})}

    def pack(es):
        es = sorted(es, key=lambda e: e["published_at"] or "", reverse=True)
        cnt = {k: sum(e["verification_status"] == k for e in es) for k in (VERIFIED, CORROBORATED, SINGLE, RUMOR)}
        iss = {}
        for e in es:
            c = iss.setdefault(CLAIM_KO.get(e["claim_type"], e["claim_type"]), {VERIFIED: 0, CORROBORATED: 0, SINGLE: 0, RUMOR: 0})
            c[e["verification_status"]] += 1
        return {"counts": cnt, "hold": sum(bool((e["meta"] or {}).get("corroboration_hold")) for e in es),
                "issues": dict(sorted(iss.items(), key=lambda x: -sum(x[1].values()))),
                "main": [row(e) for e in es if e["usage"] == "main"][:per],
                "support": [row(e) for e in es if e["usage"] == "support"][:3],
                "leads": [row(e) for e in es if e["usage"] == "lead"][:3]}
    mine = {sid: [] for sid in byname.values()}
    for e in items:
        for n in e["entities"]:
            if n in byname:
                mine[byname[n]].append(e)
    allp = pack(items)
    return {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rules": "main=메인 사실(확정·교차 확인) / support=보조 참고(단독 보도·확인 전) / lead=격리 단서(텔레그램 단독). "
                     "hold=교차 확인 보류(conflict: 같은 이야기인데 반대 방향 낱말, time: 발행 시각이 수집 시각보다 뒤)",
            "all": {"counts": allp["counts"], "hold": allp["hold"], "issues": allp["issues"]},
            "stocks": {sid: {"name": next(n for n, i in byname.items() if i == sid), **pack(es)} for sid, es in mine.items()}}


RESEARCH_SLOTS = ("core_moat", "value_chain", "capex_timeline", "revenue_eta", "kill_switches", "sources", "model_disagreements")
LIST_SLOTS = ("value_chain", "capex_timeline", "revenue_eta", "kill_switches", "model_disagreements")
# 보조 블록 (2026-12-18, 일곱 칸은 그대로 두고 aux 아래에 선택으로): 경쟁·대체재 / 재무 완충력 / 촉매·일정 위험
AUX_BLOCKS = ("competition", "financial_buffer", "catalysts")
OTHER_KEYS = ("t", "by", "aux", "deep_dive", "schema_version", "ticker", "name", "sector", "updated_at", "data_cutoff")
# 스키마 2.0 (2026-12-19): 일곱 칸은 그대로 두고 deep_dive 아래 18블록 바텀업 리서치
ESTIMATE = "ESTIMATE"  # 출처 없는 추정(시장 규모·로열티율·이익 추정 등) — Pass 3 가 격리 표시
DEEP_BLOCKS = ("1_customer_utility", "2_market_sizing", "3_monetization_unit_econ", "4_competitive_landscape", "5_ip_and_disputes",
               "6_production_margin_bridge", "7_deal_quality", "8_patent_cliff_and_loe", "9_litigation_map", "10_reimbursement_and_workflow",
               "11_supply_chain_redundancy", "12_capital_allocation_dilution", "13_implied_expectations", "14_disclosure_and_alignment",
               "15_macro_sensitivity", "16_scenario_matrix", "17_ai_blind_spots", "18_open_questions")
DEEP_LIST_BLOCKS = ("4_competitive_landscape", "9_litigation_map", "17_ai_blind_spots")
DEEP_LIST = DEEP_LIST_BLOCKS  # 옛 이름


def deep_claims(x):
    """deep_dive 의 (칸 이름, 주장 dict) 목록 — 블록 하나(dict)·표의 줄·3번 파트너 줄·16번 시나리오 칸"""
    dd = x.get("deep_dive") if isinstance(x.get("deep_dive"), dict) else {}
    out = []
    for k in DEEP_BLOCKS:
        v = dd.get(k)
        if isinstance(v, dict):
            out.append((f"deep_dive.{k}", v))
            out += [(f"deep_dive.{k}.partners", p) for p in (v.get("partners") or []) if isinstance(p, dict)]
        elif isinstance(v, list):
            out += [(f"deep_dive.{k}", c) for c in v if isinstance(c, dict)]
    return out


def research_claims(x):
    """딥리서치 한 종목의 (칸 이름, 주장 dict) 목록 — src 를 다는 모든 줄"""
    cm = x.get("core_moat") if isinstance(x.get("core_moat"), dict) else None
    out = [("core_moat", cm)] if cm else []
    out += [("core_moat.points", p) for p in ((cm or {}).get("points") or []) if isinstance(p, dict)]
    out += [(k, c) for k in LIST_SLOTS for c in (x.get(k) or []) if isinstance(c, dict)]
    aux = x.get("aux") if isinstance(x.get("aux"), dict) else {}
    out += [(f"aux.{k}", c) for k in AUX_BLOCKS for c in (aux.get(k) or []) if isinstance(c, dict)]
    return out + deep_claims(x)


def _quarantined(k, c):
    """출처 없이 둬도 되는 줄: Pass 3 가 ESTIMATE 로 격리했거나, 16번 시나리오(본래 추정)·18번 질문"""
    return ESTIMATE in (c.get("status"), c.get("grade")) or k.startswith("deep_dive.16_") or k.startswith("deep_dive.18_")


def check_research(doc):
    """watch_research.json 점검: 칸 이름, 출처 id 연결, 출처 등급·단계, 단서만으로 세운 주장"""
    probs = []
    tiers, stats = {TIER1, TIER2, TIER3}, {VERIFIED, CORROBORATED, SINGLE, RUMOR, ESTIMATE}
    for sid, x in ((doc or {}).get("items") or {}).items():
        for k in x:
            if k not in RESEARCH_SLOTS and k not in OTHER_KEYS:
                probs.append(f"{sid}: 모르는 칸 '{k}'")
        aux = x.get("aux")
        if aux is not None:
            if not isinstance(aux, dict):
                probs.append(f"{sid}: aux 는 {{competition, financial_buffer, catalysts}} 모양이어야 해요")
            else:
                for k in aux:
                    if k not in AUX_BLOCKS:
                        probs.append(f"{sid}: aux 에 모르는 칸 '{k}'")
        dd = x.get("deep_dive")
        if dd is not None:
            if not isinstance(dd, dict):
                probs.append(f"{sid}: deep_dive 는 {{1_customer_utility … 18_open_questions}} 모양이어야 해요")
            else:
                for k, v in dd.items():
                    if k not in DEEP_BLOCKS:
                        probs.append(f"{sid}: deep_dive 에 모르는 칸 '{k}'")
                    elif k in DEEP_LIST_BLOCKS + ("18_open_questions",) and not isinstance(v, list):
                        probs.append(f"{sid}: deep_dive.{k} 는 목록이어야 해요")
                    elif k not in DEEP_LIST_BLOCKS + ("18_open_questions",) and not isinstance(v, dict):
                        probs.append(f"{sid}: deep_dive.{k} 는 {{…}} 모양이어야 해요")
        src = {}
        for r in x.get("sources") or []:
            if not r.get("id"):
                probs.append(f"{sid}: 출처에 id 가 없어요 ({r.get('title')})")
            if r.get("tier") not in tiers:
                probs.append(f"{sid}: 출처 {r.get('id')} 등급(tier)이 비었거나 틀려요")
            if r.get("status") not in stats:
                probs.append(f"{sid}: 출처 {r.get('id')} 확인 단계(status)가 비었거나 틀려요")
            src[r.get("id")] = r
        for k, c in research_claims(x):
            ids = c.get("src") or []
            for i in ids:
                if i not in src:
                    probs.append(f"{sid}: {k} 가 없는 출처 '{i}' 를 가리켜요")
            st = [src[i].get("status") for i in ids if i in src]
            if st and all(v == RUMOR for v in st) and k != "model_disagreements":
                probs.append(f"{sid}: {k} 는 확인 안 된 단서(RUMOR)만 근거예요 — 메인 칸에서 빼고 model_disagreements 나 확인할 거리로 옮기세요")
            body = {a: b for a, b in c.items() if a not in ("src", "partners", "grade") and not (a == "status" and b == ESTIMATE) and not (isinstance(b, dict) and b.get("status") == ESTIMATE)}
            if not ids and k != "model_disagreements" and not _quarantined(k, c) and re.search(r"\d", json.dumps(body, ensure_ascii=False)):
                probs.append(f"{sid}: {k} 에 출처(src) 없는 숫자가 있어요 — 출처를 달거나 '미확인'으로")
        for r in x.get("model_disagreements") or []:
            if not isinstance(r.get("resolved", ""), (str, bool)) or r.get("resolved") is True:
                probs.append(f"{sid}: model_disagreements '{r.get('topic')}' 의 resolved 는 글(정리) 또는 false(아직 안 정함)만 돼요")
    return probs


def main():
    if "--check-research" in sys.argv:
        probs = check_research(load("watch_research.json"))
        print("\n".join(probs) if probs else "watch_research.json 형식 문제 없음")
        sys.exit(1 if probs else 0)
    news, watch, own, trade = load("news.json"), load("watch.json"), load("ownership.json"), load("trade.json")
    if not news:
        print("news.json 이 없어서 건너뛰어요")
        return
    now = None
    if "--now" in sys.argv:  # 시험용: JS 와 같은 수집 시각으로 비교
        now = sys.argv[sys.argv.index("--now") + 1]
    items = build(news, watch, own, trade, now=now)
    # 파일이 너무 커지지 않게 요약 글은 160자까지 (원문은 url_or_ref 로)
    for e in items:
        if len(e["summary"]) > 160:
            e["summary"] = e["summary"][:160] + "…"
    names = [s.get("name") for s in (watch or {}).get("items") or []]
    doc = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "version": 1,
           "rules": "src/lib/evidenceSchema.js 와 같은 규칙 (collector/evidence.py)",
           "summary": summarize(items, names), "items": items}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    VIEW.write_text(json.dumps(view(items, watch), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("근거", len(items), "건 ->", OUT.name, f"{OUT.stat().st_size // 1024}KB")
    if "--print" in sys.argv:
        print(json.dumps(doc["summary"]["건수"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
