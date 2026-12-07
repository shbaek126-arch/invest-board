"""통과한 회사의 인사이트

1) 숫자 인사이트 (AI 없이, 매번 자동): 강점·살펴볼 점·밸류에이션 한 줄
2) 4단계 정성 평가 (Claude): 사업보고서·10-K 글을 읽고 항목별 100점 채점 + 근거 문장
   - ANTHROPIC_API_KEY 가 있으면 evaluate() 가 바로 채점
   - 키가 없으면 data/discover_texts.json 에 글을 모아 두고, 예약 작업(Claude)이 같은 형식으로 docs/discover_ai.json 을 씀
"""
import json
import os

from .rules import money, pct

QUAL_ITEMS = [
    # (키, 묶음, 이름, 무엇을 보나)
    ("global_top3", "기술력·독점", "세계 점유율 TOP3", "글로벌(또는 특정 니치) 시장 점유율 3위 안인지"),
    ("unique_tech", "기술력·독점", "대체 불가 원천 기술", "직접 대체할 경쟁자가 없는 독보적 원천 기술"),
    ("patents", "기술력·독점", "핵심 특허 방어력", "미국·유럽 등 해외 등록 특허, 특허 분쟁 승소 이력"),
    ("rnd", "기술력·독점", "연구개발 투자", "매출 대비 R&D 5~10% 이상 꾸준히, 연구 인력 비중"),
    ("switching_cost", "사업 해자", "고객 전환 비용(잠금 효과)", "고객이 다른 회사로 바꾸기 어려운 구조"),
    ("recurring", "사업 해자", "반복 매출", "구독료·유지보수·필수 소모품·라이선스 매출 비중(30% 이상 우대)"),
    ("pricing_power", "사업 해자", "가격 결정력", "원가 상승분을 값에 넘겨도 수요가 유지되는지"),
    ("megatrend", "사업 해자", "메가트렌드 부합", "AI·고령화·전력망·자동화 등 구조적 성장 산업"),
    ("defensive", "사업 해자", "경기 방어력", "불황에도 매출이 크게 줄지 않는 필수재 성격"),
    ("roic_moat", "사업 해자", "높은 ROIC 의 지속성", "높은 자본수익률이 해자에서 나와 오래 갈 수 있는지"),
    ("customer_diversity", "공급망·고객", "고객 다변화", "단일 고객 매출 50% 미만, 대기업 하청 의존 위험"),
    ("supply_chain", "공급망·고객", "원자재 공급망 안정", "특정 국가·소수 공급처 100% 의존이 아닌지"),
    ("global_expansion", "공급망·고객", "해외 매출 확장", "수출·해외 매출 비중이 늘어나는지"),
    ("ownership", "지배구조·조직", "대주주 지분 안정", "대주주·창업주 25~50% 내외 책임 경영(10% 미만 위험)"),
    ("insider", "지배구조·조직", "내부자 매도 없음", "대표·등기임원의 대량 장내 매도 이력 부재, 내부자 매입"),
    ("tenure", "지배구조·조직", "근속 연수·낮은 이직", "평균 근속(한국 5~7년 이상), 이직률"),
    ("talent", "지배구조·조직", "핵심 인력 유지", "핵심 R&D 엔지니어·임원 잦은 이탈 부재"),
    ("reviews", "지배구조·조직", "임직원 평가", "블라인드·잡플래닛·글래스도어의 경영진 도덕성·문화·기술력 평가"),
    ("disclosure", "지배구조·조직", "성실 공시", "공시 번복 없이 일관된 IR·공시"),
]

ITEM_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["score", "reason", "evidence"],
               "properties": {"score": {"type": "integer", "description": "0~100. 자료로 확인 못하면 50 근처로 두고 reason 에 '확인 필요'라고 쓴다"},
                              "reason": {"type": "string", "description": "한두 문장, 쉬운 한국어"},
                              "evidence": {"type": "array", "items": {"type": "string"}, "description": "자료에서 그대로 옮긴 근거 문장 0~2개(없으면 빈 배열)"}}}
PART_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["name", "share", "trend", "note"],
               "properties": {"name": {"type": "string", "description": "사업(제품군) 이름"},
                              "share": {"type": "string", "description": "최근 연도 매출 비중, 예: '47%', '약 5%', '확인 필요'"},
                              "trend": {"type": "string", "enum": ["늘어남", "유지", "줄어듦", "확인 필요"],
                                        "description": "최근 2~3년 비중이 늘어나는지, 비슷한지, 줄어드는지"},
                              "note": {"type": "string", "description": "한 문장: 숫자 흐름(예: 2023년 42% → 2025년 47%)이나 무엇을 파는지"}}}
CHANGE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["what", "why", "basis", "source"],
                 "properties": {"what": {"type": "string", "description": "무엇이 언제 얼마나 바뀌었나, 숫자로 (예: 영업이익 2021년 적자 → 2024년 265억 원 흑자)"},
                                "why": {"type": "string", "description": "왜 바뀌었나 1~3문장. 발췌(경영진단·MD&A·사업의 내용·매출 및 수주)에 적힌 사실만: 어떤 제품·고객·가격·원가·환율·공장·인수·일회성 항목 때문인지"},
                                "basis": {"type": "string", "enum": ["공시 확인", "일반 알려진 사실", "확인 필요"],
                                          "description": "공시 확인 = 발췌에 그 이유가 적혀 있음, 일반 알려진 사실 = 발췌엔 없지만 널리 알려진 사실, 확인 필요 = 이유를 확인 못 함"},
                                "source": {"type": "string", "description": "근거: 발췌에서 그대로 옮긴 짧은 문장(80자 이내)과 장 이름. 없으면 빈 문자열"}}}
STORY_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["field", "money", "segments", "why", "demand", "outlook", "new_biz", "flow", "changes"],
    "properties": {
        "field": {"type": "string", "description": "이 회사가 하는 분야를 비전문가에게 설명 2~3문장 (어떤 산업, 제품이 어디에 쓰이는지)"},
        "money": {"type": "string", "description": "무엇 때문에 돈을 벌고 있는지 2~3문장 (누가 왜 돈을 내는지, 이익이 남는 이유)"},
        "segments": {"type": "array", "items": PART_SCHEMA, "description": "사업(제품군)별 매출 비중과 흐름 2~5개, 큰 순서"},
        "why": {"type": "string", "description": "시장이 이 회사에 관심을 가지는 이유 2~3문장 (어떤 흐름·사건 때문에)"},
        "demand": {"type": "object", "additionalProperties": False, "required": ["scope", "reason"],
                   "properties": {"scope": {"type": "string", "enum": ["넓음", "보통", "좁음"],
                                            "description": "이 회사 제품·서비스를 찾는 산업·기업이 많은지(넓음) 몇몇 곳에 국한되는지(좁음)"},
                                  "reason": {"type": "string", "description": "누가 찾는지와 그 판단 이유 1~2문장"}}},
        "outlook": {"type": "string", "description": "이 사업의 앞으로 전망·회사가 밝힌 비전 2~3문장 (기회와 걸림돌을 함께, 매수 권유 없이)"},
        "new_biz": {"type": "array", "items": PART_SCHEMA,
                    "description": "새로 시작했거나 진행 중인 사업과 그 매출 비중·흐름 (없으면 빈 배열, 아직 매출 없으면 share '매출 전')"},
        "flow": {"type": "string", "description": "최근 3~5년 회사 흐름 인사이트 3~4문장: 매출·이익이 어떻게 변했고 왜 그랬는지(무엇이 팔려서·무엇이 줄어서), 지금 어느 국면인지"},
        "changes": {"type": "array", "items": CHANGE_SCHEMA,
                    "description": "숫자가 크게 바뀐 곳(매출·영업이익·이익률·적자↔흑자 전환·사업 비중·신규 사업 매출 등) 2~5개와 그 이유. 가장 큰 변화부터"},
    },
}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["items", "total", "one_line", "business", "strengths", "risks", "verify", "story"],
    "properties": {
        "items": {"type": "object", "additionalProperties": False, "required": [k for k, *_ in QUAL_ITEMS],
                  "properties": {k: ITEM_SCHEMA for k, *_ in QUAL_ITEMS}},
        "total": {"type": "integer", "description": "4단계 종합 점수 0~100"},
        "one_line": {"type": "string", "description": "이 회사를 한 문장으로 (무엇으로 돈을 버는지 + 핵심 해자)"},
        "business": {"type": "string", "description": "사업 설명 3~4문장: 주요 제품·고객·시장 위치"},
        "strengths": {"type": "array", "items": {"type": "string"}, "description": "강점 3~4개"},
        "risks": {"type": "array", "items": {"type": "string"}, "description": "약점·위험 2~4개"},
        "verify": {"type": "array", "items": {"type": "string"}, "description": "투자자가 직접 더 확인해 볼 것 2~4개 (어디서 무엇을)"},
        "story": STORY_SCHEMA,
    },
}

SYSTEM = (
    "너는 가치투자 전문 애널리스트다. 회사의 사업보고서(또는 10-K) 발췌와 재무 숫자를 읽고 '종목 발굴 마스터 스펙 v2.0' 4단계 항목을 "
    "항목마다 100점 만점으로 채점한다. 근거(evidence)는 주어진 글에서 그대로 옮긴 문장만 쓰고, 글에 없으면 빈 배열로 둔다. "
    "글로 확인할 수 없는 항목(임직원 리뷰 등)은 일반적으로 알려진 사실을 조심스럽게 쓰되 '확인 필요'라고 밝히고 점수를 50 근처로 둔다. "
    "story 에는 회사가 하는 분야, 돈을 버는 이유, 사업별 매출 비중과 흐름, 시장이 관심을 갖는 이유, 수요가 넓은지 좁은지, 전망, "
    "신규 사업의 매출 비중과 흐름, 최근 몇 년의 회사 흐름을 정리한다. "
    "숫자가 크게 바뀐 곳(매출·영업이익 급증·급감, 적자·흑자 전환, 이익률, 사업 비중 변화)마다 story.changes 에 '무엇이 얼마나'와 '왜'를 함께 쓴다. "
    "이유는 경영진단 및 분석의견·MD&A·매출 및 수주 등 발췌에 적힌 사실(제품·고객·가격·원가·환율·증설·인수·일회성 비용 등)로 쓰고 근거 문장을 source 에 옮긴다. "
    "발췌에 없으면 널리 알려진 사실만 basis '일반 알려진 사실'로, 그것도 없으면 지어내지 말고 basis '확인 필요'로 둔다. 비중·흐름은 [최근 실적]과 발췌의 숫자로 쓰고, 없으면 '확인 필요'라고 쓴다. "
    "매수·매도를 권하지 말고, 사실과 판단 근거만 쉬운 한국어(~요 말투)로 쓴다. 사용자는 비전문가다."
)


def prompt(c, texts):
    m = c["metrics"]
    nums = {"회사": c["name"], "시장": c["market"], "업종": c.get("sector"), "시가총액": money(c.get("cap"), c["mk"]),
            "매출 3년 연평균 성장률": pct(m.get("rev_cagr")), "영업이익률 3년 평균": pct(m.get("opm")), "ROE": m.get("roe_list"),
            "ROIC": m.get("roic"), "매출총이익률": pct(m.get("gpm")), "FCF 마진": pct(m.get("fcf_margin")),
            "R&D 비율(매출 대비)": pct(m.get("rnd_ratio")), "PER": m.get("per"), "PEG": m.get("peg")}
    items = "\n".join(f"- {k}: [{g}] {n} — {d}" for k, g, n, d in QUAL_ITEMS)
    body = "\n\n".join(f"### {k}\n{v}" for k, v in (texts or {}).items()) or "(사업보고서 글을 받지 못함 — 알려진 사실로만, 확인 필요 표시)"
    f = c.get("fin") or {}
    yrs = f.get("years") or []
    def opm(i):
        r, o = (f.get("rev") or [None] * 9)[i], (f.get("op") or [None] * 9)[i]
        return pct(o / r * 100) if r and o is not None else None
    hist = {y: {"매출": money((f.get("rev") or [None] * 9)[i], c["mk"]), "영업이익": money((f.get("op") or [None] * 9)[i], c["mk"]),
                "영업이익률": opm(i)} for i, y in enumerate(yrs)}
    return (f"[채점 항목]\n{items}\n\n[재무 숫자]\n{json.dumps(nums, ensure_ascii=False)}\n\n"
            f"[최근 실적]\n{json.dumps(hist, ensure_ascii=False)}\n\n[사업보고서·10-K 발췌]\n{body}")


def evaluate(c, texts, model="claude-opus-5-5"):
    """4단계 정성 평가 (Claude). ANTHROPIC_API_KEY 가 없으면 None"""
    if not os.getenv("ANTHROPIC_API_KEY"):
        return None
    import anthropic
    client = anthropic.Anthropic()
    kw = dict(model=model, max_tokens=16000, system=SYSTEM, messages=[{"role": "user", "content": prompt(c, texts)}],
              output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}})
    if model in ("claude-opus-5-5", "claude-sonnet-5-5"):
        kw["extra_headers"] = {"anthropic-beta": "server-side-fallback-2026-07-01"}
        kw["extra_body"] = {"fallbacks": "default"}
    try:
        r = client.messages.create(**kw)
    except anthropic.RateLimitError:
        print("  정성 평가: 요청이 많아 건너뜀")
        return None
    except anthropic.APIStatusError as e:
        print("  정성 평가 실패:", e.status_code, e.message)
        return None
    except anthropic.APIConnectionError:
        print("  정성 평가: 연결 실패")
        return None
    if r.stop_reason == "refusal":
        return None
    text = next((b.text for b in r.content if b.type == "text"), "")
    try:
        return json.loads(text)
    except ValueError:
        return None


# ---------------- 숫자 인사이트 (AI 없음) ----------------
def numeric(c, spec):
    m, mk = c["metrics"], c["mk"]
    t = spec["market"]["KR" if mk == "kr" else "US"]
    good, watch = [], []
    if m.get("rev_cagr") is not None:
        good.append(f"매출이 3년 동안 해마다 평균 {m['rev_cagr']:.1f}% 늘었어요 (기준 {t['revenue_cagr_min']:.0f}%).")
    if m.get("op_cagr") is not None and m.get("rev_cagr") is not None:
        if m["op_cagr"] > m["rev_cagr"]:
            good.append(f"영업이익은 그보다 빠른 연 {m['op_cagr']:.1f}%씩 늘어, 팔수록 남는 몫이 커지고 있어요.")
        else:
            watch.append(f"영업이익 성장(연 {m['op_cagr']:.1f}%)이 매출 성장보다 느려요. 비용이 더 빨리 늘고 있는지 볼 만해요.")
    if m.get("opm") is not None:
        good.append(f"영업이익률 3년 평균 {m['opm']:.1f}%로 기준({t['op_margin_avg_min']:.0f}%)의 {m['opm'] / t['op_margin_avg_min']:.1f}배예요.")
    ol = [x for x in (m.get("opm_list") or []) if x is not None]
    if len(ol) >= 3 and ol[-1] < (sum(ol[-3:]) / 3) - 3:
        watch.append(f"최근 영업이익률({ol[-1]:.1f}%)이 3년 평균보다 낮아졌어요.")
    if m.get("roic") is not None:
        good.append("투자한 자본보다 훨씬 많이 벌어요 (투하자본이 거의 없을 만큼 현금이 많음)." if m["roic"] >= 999
                    else f"ROIC {m['roic']:.1f}%로, 투자한 돈 대비 버는 힘이 강해요.")
    if m.get("fcf_margin") is not None and m["fcf_margin"] >= 10:
        good.append(f"매출의 {m['fcf_margin']:.1f}%가 실제 남는 현금(잉여현금)이에요.")
    if m.get("ocf_ni") is not None:
        if m["ocf_ni"] >= 1:
            good.append(f"장부상 이익보다 들어온 현금이 더 많아요 (영업현금 ÷ 순이익 {m['ocf_ni']:.1f}배). 이익의 질이 좋아요.")
    if m.get("net_cash") and m["net_cash"] > 0:
        good.append(f"갚을 빚보다 현금이 {money(m['net_cash'], mk)} 더 많아요.")
    if m.get("per") and m.get("per_band"):
        lo, hi, av = m["per_band"]
        where = "밴드 아래쪽" if m["per"] < av else "밴드 위쪽"
        (good if m["per"] < av else watch).append(f"지금 PER {m['per']:.1f}배는 지난 5년({lo}~{hi}배, 평균 {av}배) 중 {where}이에요.")
    if m.get("peg"):
        (good if m["peg"] <= 1 else watch if m["peg"] > spec["valuation"]["peg_max"] else good).append(
            f"PEG {m['peg']:.2f} — 이익 성장(연 {m.get('eps_cagr') or 0:.0f}%)에 비해 주가가 " +
            ("싼 편이에요." if m["peg"] <= 1 else "비싼 편이에요." if m["peg"] > spec["valuation"]["peg_max"] else "무난한 편이에요."))
    if m.get("ev_ebitda") and m.get("ev_ebitda_peer") and m["ev_ebitda"] > m["ev_ebitda_peer"] * spec["valuation"]["ev_ebitda_peer_max"]:
        watch.append(f"EV/EBITDA {m['ev_ebitda']:.1f}배로 비교 그룹({m['ev_ebitda_peer']:.1f}배)보다 꽤 높아요.")
    if m.get("rnd_ratio") is not None and m["rnd_ratio"] < 5:
        watch.append(f"매출 대비 연구개발비가 {m['rnd_ratio']:.1f}%로 스펙의 5% 기준보다 낮아요.")
    unk = [ch["t"] for ch in c["checks"] if ch["ok"] is None and ch["hard"]]
    if unk:
        watch.append("자료가 없어 자동으로 확인 못한 조건: " + ", ".join(unk[:5]) + ".")
    soft_fail = [ch["t"] for ch in c["checks"] if ch["ok"] is False and not ch["hard"]]
    if soft_fail:
        watch.append("점검 표시: " + ", ".join(soft_fail[:4]) + ".")
    line = (f"{c['name']}: {c.get('sector') or ''}. 매출 연 {m.get('rev_cagr') or 0:.0f}% 성장, 영업이익률 {m.get('opm') or 0:.0f}%, "
            f"ROE {(m.get('roe_list') or [0])[-1] or 0:.0f}%" + (f", PER {m['per']:.0f}배" if m.get("per") else "") + ".")
    return {"line": line, "good": good[:6], "watch": watch[:6]}
