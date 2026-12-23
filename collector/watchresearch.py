"""🔬 종목 딥리서치·교차검증 채우기 (2026-12-18, 스키마 2.0 = 20단계 엔진 2026-12-19)

docs/watch_research.json(main 전용) 의 items[종목 id] 에
  일곱 칸(하위 호환): core_moat · value_chain · capex_timeline · revenue_eta · kill_switches · sources · model_disagreements
  + deep_dive 18블록(1_customer_utility … 18_open_questions) 바텀업 리서치
를 채우는 도구예요. 화면: 🔭 종목 감시 → 종목 상세 → 🔬 딥리서치 탭(일곱 칸 아래 접이식 카드).

3-Pass 꼬리물기 리서치
  Pass 1 사실 적재   : DART·SEC 공시, 사업·분기보고서 표, 시설투자 본문, 무역통계, 공식 IR 에서 확인된 사실만 TIER_1 로 (pass1())
  Pass 2 빈칸·반론   : deep_dive 의 빈칸·'미확인'·단일 출처·분쟁·현금 부담·반론을 찾아 18_open_questions · 17_ai_blind_spots 에 (pass2())
  Pass 3 엄격 점검   : 출처 없는 숫자·시장 규모·로열티율·이익 추정은 status ESTIMATE 로 격리, 사라·팔아라·목표가 문구 삭제 (pass3())

흐름
  1) 예약 작업(보이토스, 하루 2종목, 매일 베트남 03:53):
       python collector/watchresearch.py --dump /tmp/wrs.json [--n 2] [--only 196170,PLUG.O]
     덤프의 system·schema·pass1(이미 적재한 TIER_1 사실) 대로 종목마다 JSON 을 써서 items[id] 에 넣고
       python collector/watchresearch.py --passes 196170 --write   (Pass 2·3 자동 적용)
     새 종목 초안은 사람이 지정할 때만: python collector/watchresearch.py --new 457190 [--out /tmp/wrs.json]
       (감시 목록 밖 🔎 종목 발굴·🌱 투자검토·회사 프로필 종목도 돼요. 국내는 6자리, 미국은 티커. 덤프의 outside_watch 칸에 표시)
       (settings.queue 에 넣고 그 종목만 덤프. settings.auto_new=false 면 예약 --dump 는 딥리서치가 없는 종목을 새로 고르지 않아요.
        보드 ＋/✕ 는 감시 목록만 바꾸고 딥리서치는 만들지도 지우지도 않아요.)
  2) 점검: python collector/watchresearch.py --check
     미확정 대기열: python collector/watchresearch.py --open  (resolved:false 줄의 watch_for 공시가 새로 나왔는지. 나오면 --dump 가 그 종목을 다시 골라요)
     (칸·출처 연결·RUMOR 단독·src 누락·공시일 역전·금액/규모 공백인데 단정·투자 권유 문구·resolved:false 보호)
  3) 드라이런: python collector/watchresearch.py --dryrun 196170 [--out /tmp/dry.json]
     Pass 1 로 사실을 모으고(지난 정리가 있으면 그 위에) Pass 2·3 을 돌려 요약 리포트만 보여 줘요. docs 는 안 바꿔요.
  4) Gemini 교차검증(사람이 할 때):
       python collector/watchresearch.py --gemini 196170 > /tmp/ask.txt   → Gemini 에 붙여 넣기 (일곱 칸 + deep_dive 18블록)
       Gemini 답의 JSON 을 파일로 저장 → python collector/watchresearch.py --merge-gemini 196170 답.json
     → model_disagreements 의 gemini 칸이 채워지고, Gemini 가 새로 든 출처는 SINGLE_SOURCE · 확인 전으로 들어가요.

원칙: 사라·팔아라·목표가 금지. 숫자·사실은 출처(sources)가 있는 것만, 없으면 '미확인' 또는 ESTIMATE.
텔레그램 단독 단서(RUMOR)는 메인 판단 근거로 쓰지 않아요. resolved:false 인 이견은 원문 대조 전까지 덮어쓰지 않아요.
보유 수량·평단·평가금액은 절대 쓰지 않아요(공개 저장소).
"""
import copy
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import evidence  # noqa: E402
import biopress  # noqa: E402

D = ROOT / "docs"
OUT = D / "watch_research.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
REFRESH_DAYS = 7  # 이보다 오래된 정리는 다시 (새 중요 공시가 나오면 더 빨리)
SLOTS = evidence.RESEARCH_SLOTS
DEEP = evidence.DEEP_BLOCKS
SCHEMA_VERSION = "2.0"
DEEP_TITLE = {
    "1_customer_utility": "고객 효용", "2_market_sizing": "시장 규모·채택률", "3_monetization_unit_econ": "수익화·단위 경제학",
    "4_competitive_landscape": "경쟁사·개발 단계", "5_ip_and_disputes": "기술 해자·분쟁", "6_production_margin_bridge": "자체 생산·마진 브릿지",
    "7_deal_quality": "계약의 질·옵션 함정", "8_patent_cliff_and_loe": "특허 절벽·독점 만료", "9_litigation_map": "국가별 소송 지도",
    "10_reimbursement_and_workflow": "보험·도입 마찰", "11_supply_chain_redundancy": "공급망 단일 장애점", "12_capital_allocation_dilution": "현금 소진·희석 물량",
    "13_implied_expectations": "시총 역산 가정", "14_disclosure_and_alignment": "공시 품질·이해상충", "15_macro_sensitivity": "거시·환율·규제 민감도",
    "16_scenario_matrix": "Bull/Base/Bear 시나리오", "17_ai_blind_spots": "AI 보완 맹점", "18_open_questions": "미확인 질문"}


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def baseline():
    """마지막 커밋(HEAD)의 watch_research.json — resolved:false 보호의 기준"""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "show", "HEAD:docs/watch_research.json"], capture_output=True, text=True, timeout=20)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def guard_open(prev, doc, fix=False):
    """resolved:false(원문 대조 전) 이견이 지워지거나 근거 없이 정해지지 않게 지켜요.
    정하려면 그 줄에 resolved_basis: [VERIFIED 출처 id] 를 달아야 해요. fix=True 면 원래대로 되돌려요."""
    probs = []
    for sid, px in ((prev or {}).get("items") or {}).items():
        x = ((doc or {}).get("items") or {}).get(sid)
        if x is None:
            # 종목 딥리서치 통째 삭제 방지: 감시 목록에서 빼도 딥리서치(이견·resolved:false 이력)는 남겨요
            if px.get("model_disagreements"):
                probs.append(f"{sid}: 의견 차이 이력이 있는 딥리서치가 통째로 지워졌어요 (감시 목록에서 빼도 딥리서치는 보관해요)")
                if fix:
                    doc.setdefault("items", {})[sid] = copy.deepcopy(px)
            continue
        S = {r.get("id"): r for r in x.get("sources") or []}
        md = x.setdefault("model_disagreements", [])
        for old in px.get("model_disagreements") or []:
            if old.get("resolved") is not False:
                continue
            row = next((r for r in md if r.get("topic") == old.get("topic")), None)
            if row is None:
                probs.append(f"{sid}: 아직 안 정한 이견 '{old.get('topic')}' 이(가) 지워졌어요 (resolved:false 보호)")
                if fix:
                    md.append(copy.deepcopy(old))
                continue
            if row.get("resolved") is False:
                if fix and not row.get("pending") and old.get("pending"):
                    row["pending"] = old["pending"]
                continue
            basis = [i for i in row.get("resolved_basis") or [] if (S.get(i) or {}).get("status") == evidence.VERIFIED]
            if not basis:
                probs.append(f"{sid}: 이견 '{old.get('topic')}' 은 원문 대조 전(resolved:false)이었는데 VERIFIED 근거(resolved_basis) 없이 정해졌어요 (resolved:false 보호)")
                if fix:
                    row["resolved"] = False
                    row["pending"] = old.get("pending") or row.get("pending") or ""
    return probs


def save(doc):
    guard_open(load(OUT, {}) or {}, doc, fix=True)
    st = doc.get("settings")
    if isinstance(st, dict) and st.get("queue"):  # 초안이 들어온 종목은 대기열에서 빼요
        st["queue"] = [q for q in st["queue"] if q not in (doc.get("items") or {})]
        st["requested"] = {k: v for k, v in (st.get("requested") or {}).items() if k in st["queue"]}
    doc["schema_version"] = SCHEMA_VERSION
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
   덤프 data.bio_press 는 세계·국내 바이오·제약 전문 언론사(Endpoints·Fierce·STAT·BioSpace·약업신문·데일리팜 등) 기사다.
   바이오·의약 종목의 임상·허가·기술이전·경쟁 약물·업계 흐름의 기초 자료로 먼저 읽고, 쓸 때는 tier TIER_2_PRESS, url 은 source_url,
   status 는 SINGLE_SOURCE(서로 다른 매체 2곳 이상이 같은 내용이면 CORROBORATED). 공시로 확인되기 전 금액·결과는 '보도 기준'으로만 쓴다.
3. core_moat·capex_timeline·revenue_eta·kill_switches 의 근거는 VERIFIED·CORROBORATED 를 우선한다. SINGLE_SOURCE 만 있으면 문장에 '(한 곳 보도)'를 붙인다
   (화면에서는 '보조 참고'로 흐리게 보여요. Gemini 가 준 '확인 전' 출처도 같아요).
   RUMOR 만 있는 내용은 메인 칸에 쓰지 않는다(--check 가 실패로 잡아요). 꼭 필요하면 model_disagreements 에 '확인 안 된 단서'로만 둔다.
   금액·규모를 모르면 '미확인'으로 두고, 상태·확신도를 단정하지 않는다(금액 미확인인데 그냥 '완료', 규모 미확인인데 확신도 '높음' 금지 — --check 경고).
   data.capex_filings 에 공시 본문에서 읽은 투자금액이 있으면 그 값을 쓴다(정정 공시는 정정 후 값, 정정 전 값은 note 에).
4. 숫자(금액·날짜·용량·비중)는 덤프 자료 또는 네가 연 출처에 있는 것만. 단위를 꼭 쓴다(억 원, 톤, %, 달러).
5. 사라·팔아라·목표가 금지. 보유 수량·평단 금지. 한국어 존댓말, 쉬운 말, 영문 약어는 처음에 풀어 쓴다.
6. 지난 정리(prev)가 있으면 바뀐 것만 고치고, 그대로인 칸은 유지한다. model_disagreements 의 gemini 칸은 사람이 넣은 것이니 지우지 않는다.
7. 코인은 회사가 아니므로 core_moat=네트워크·생태계의 강점, value_chain=발행·검증·거래소·실제 사용처, capex_timeline=주요 업그레이드·ETF·법안 일정, revenue_eta=실사용(수수료·결제량)이 늘어나는 시점으로 바꿔 읽는다.
   코인의 deep_dive 는 맞지 않는 블록(임상·보험·특허 등)을 '해당 없음'으로 두고 src 를 비워도 된다.

스키마 2.0 — deep_dive 18블록 (일곱 칸 아래의 바텀업 리서치. 일곱 칸은 그대로 채운다)
 schema 의 deep_dive 모양 그대로, 블록마다 src(출처 id 목록)를 단다. 모르는 칸은 지어내지 말고 "미확인".
 업종에 맞게 읽는다(바이오=임상·허가·로열티, 반도체·화학=고객 인증·설비·단가, 전력기기=수주·증설 등). 맞지 않는 칸은 "해당 없음".
 · 13_implied_expectations 는 '지금 시가총액을 정당화하려면 무엇이 사실이어야 하나'만 쓴다. 목표가·적정 주가는 쓰지 않는다.
 · 16_scenario_matrix 의 financial_effect 는 늘 추정이다(status 는 Pass 3 가 ESTIMATE 로 붙인다). 숫자를 쓰면 계산 근거를 함께.

3-Pass 꼬리물기 리서치 (이 순서로)
 Pass 1 사실 적재: 덤프 todo[].pass1 에 DART·SEC 공시, 사업·분기보고서 표, 시설투자 본문, 무역통계, 공식 IR 에서 뽑은 TIER_1 사실과 출처가 이미 있다.
        그 출처(id 그대로)와 사실을 먼저 칸에 넣는다. 그 위에 언론·리포트(TIER_2)는 보조로만 더한다.
 Pass 2 빈칸·반론: 다 쓴 뒤 `python collector/watchresearch.py --passes <id> --write` 가 빈칸·미확인·단일 출처·분쟁·현금 부담·반론을 찾아
        18_open_questions 와 17_ai_blind_spots 에 자동으로 넣는다. 네가 웹으로 더 확인해 메울 수 있으면 메우고, 못 메우면 그대로 둔다.
 Pass 3 엄격 점검: 같은 명령이 출처 없는 숫자·시장 규모·로열티율·이익 추정을 status "ESTIMATE" 로 격리하고, 사라·팔아라·목표가 문구를 지운다.
        마지막에 `--check` 가 '문제 없음'이 될 때까지 고친다."""

SCHEMA = {
    "schema_version": SCHEMA_VERSION, "ticker": "종목 코드", "name": "종목명", "sector": "바이오 / 반도체 / 정밀화학 / 전력기기 / 코인 …",
    "t": "정리 시각 ISO(+09:00)", "updated_at": "t 와 같은 값", "data_cutoff": "YYYY-MM-DD (이 날까지 나온 자료로 정리)",
    "by": "Claude 예약 작업 / 사람 / Gemini 교차검증 등",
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
    "deep_dive": {
        "1_customer_utility": {"problem_solved": "기존 방식 대비 시간·비용·품질 개선", "quantified_benefit": "미확인", "real_world_efficacy": "실제 사용자·환자·고객사 검증 결과", "src": []},
        "2_market_sizing": {"tam": {"kr": "미확인", "global": "미확인", "status": "ESTIMATE"}, "sam_and_penetration": "실제 전환율·국가·채널·고객사별 채택률", "src": []},
        "3_monetization_unit_econ": {"model": "판매 / 구독 / 로열티 / 수수료", "upfront_milestone_royalty": "선급금·마일스톤·로열티(%) 및 산정 기준",
                                     "partners": [{"name": "", "item": "", "stage": "", "expiry": "미확인", "src": []}], "src": []},
        "4_competitive_landscape": [{"competitor": "", "region": "국내 / 해외", "stage": "전임상 / 1상 / 2상 / 3상 / 허가 / 상용화", "edge_vs_gap": "", "src": []}],
        "5_ip_and_disputes": {"exclusivity": "기술 독보성·대체 장벽", "patent_expiry": "미확인", "active_disputes": "특허 침해·무효심판 유무 및 영향도", "src": []},
        "6_production_margin_bridge": {"current_mode": "자체생산 / CMO / 혼합", "plant_plan": "착공·완공·GMP 일정과 생산 품목", "margin_impact": "내재화 시 원가·이익 변화", "src": []},
        "7_deal_quality": {"headline_vs_cash": "총계약 규모 vs 실제 확정 수취액", "option_and_termination": "옵션 미행사·중도 해지 시 회수 가능 금액·위약 구조", "src": []},
        "8_patent_cliff_and_loe": {"loe_timeline": "독점 만료·연장 기간", "royalty_stepdown": "특허 만료·경쟁 진입 시 로열티 체감 조건", "src": []},
        "9_litigation_map": [{"jurisdiction": "US / EU / DE / UK / NL / KR", "issue": "", "status": "", "cmo_exposed": False, "src": []}],
        "10_reimbursement_and_workflow": {"payer_and_pricing": "보험급여·약가·단가 협상 장벽", "adoption_friction": "도입 시 운영·인력·수가 마찰", "src": []},
        "11_supply_chain_redundancy": {"spof": "원액·핵심 소재·세포주·충전/완제 단일 장애점", "backup_option": "대체 공급선·지역 다변화", "src": []},
        "12_capital_allocation_dilution": {"cash_runway": "현금성 자산 대비 연간 설비투자·연구개발비 소진", "dilution_overhang": "CB/BW·유상증자·스톡옵션 이력과 잔여 물량", "src": []},
        "13_implied_expectations": {"market_cap_note": "기준 시점 시가총액", "required_assumptions": "현 시총을 정당화하는 역산 매출·점유율·로열티 가정(목표가 금지)", "src": []},
        "14_disclosure_and_alignment": {"undisclosed_contract_ratio": "비공개 계약 비중", "restatement_and_insider": "정정공시 빈도·경영진/대주주 지분 변동·주석 괴리", "src": []},
        "15_macro_sensitivity": {"fx_rate_policy": "환율·금리·관세·정부 규제 민감도", "src": []},
        "16_scenario_matrix": {"bull": {"trigger": "", "financial_effect": "추정"}, "base": {"trigger": "", "financial_effect": "추정"}, "bear": {"trigger": "", "financial_effect": "추정"}},
        "17_ai_blind_spots": [{"category": "단일품목 집중도 / 파트너 이탈 / 데이터 부재 / 회계 처리", "finding": "", "check_next": "", "src": []}],
        "18_open_questions": ["다음 Pass 또는 DART·SEC 원문 확인으로 메워야 할 미확인 질문"],
    },
}


def empty_deep_dive():
    """빈 deep_dive (모두 '미확인') — 드라이런·새 종목의 뼈대"""
    U = "미확인"
    dd = copy.deepcopy(SCHEMA["deep_dive"])
    for k, v in dd.items():
        if isinstance(v, dict):
            for a, b in v.items():
                if isinstance(b, str):
                    v[a] = U
                elif isinstance(b, dict):
                    v[a] = {c: (U if c != "status" else d) for c, d in b.items()}
            if "partners" in v:
                v["partners"] = []
        else:
            dd[k] = []
    return dd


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


def universe():
    """감시 목록 밖에서 딥리서치를 할 수 있는 종목 (2026-12-21): 🔎 종목 발굴(통과·아깝게 빠짐)·🌱 투자검토(관찰 카드·새싹 후보)·회사 프로필.
    키는 딥리서치 id — 국내 6자리 코드, 미국 티커(거래소 꼬리표 없이)."""
    U = {}
    def put(xid, name, frm, **kw):
        xid = str(xid or "")
        if ":" in xid:
            mk, code = xid.split(":", 1)
        else:
            mk, code = ("kr" if xid.isdigit() else "us"), xid
        if not re.fullmatch(r"[0-9A-Z][0-9A-Z.\-]{0,11}", code):
            return
        u = U.setdefault(code, {"id": code, "type": mk if mk in ("kr", "us") else "us", "name": name or code, "from": []})
        if name and u["name"] == code:
            u["name"] = name
        if frm not in u["from"]:
            u["from"].append(frm)
        for k, v in kw.items():
            if v is not None and u.get(k) is None:
                u[k] = v
    ds = load(D / "discover.json", {}) or {}
    for grp, lb in (("passed", "종목 발굴"), ("hold", "종목 발굴(보류)"), ("near", "종목 발굴(아깝게 빠짐)")):
        for c in ds.get(grp) or []:
            put(c.get("id"), c.get("name_kr") or c.get("name"), lb, last=c.get("price"), mk=c.get("market"), summary=c.get("summary"))
    rv = load(D / "review.json", {}) or {}
    for c in (rv.get("items") or []) + (rv.get("hold") or []):
        put(c.get("id"), c.get("name_kr") or c.get("name"), "투자검토(새싹 후보)", last=c.get("price"), mk=c.get("market"))
    rai = load(ROOT / "docs" / "review_ai.json", {}) or {}
    for cid, c in (rai.get("cards") or {}).items():
        put(cid, c.get("name"), "투자검토(관찰 카드)")
    for c in (load(D / "profile.json", {}) or {}).get("items") or []:
        if c.get("code"):
            put(f"{c.get('mk') or ''}:{c['code']}" if c.get("mk") else c["code"], c.get("name"), "회사 프로필")
    return U


def pseudo_item(u, prf, own):
    """감시 목록 밖 종목을 덤프용 감시 항목 모양으로 (공시 목록은 회사 프로필·지분구조 수집 공시에서)"""
    code = u["id"]
    o = next((x for x in prf.get("items", []) if x.get("code") == code), None) or {}
    w = next((x for x in own.get("items", []) if x.get("code") == code), None) or {}
    dart = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
    disc = [{"d": e.get("d"), "t": e.get("t"), "u": dart + e["rcp"], "who": u["name"], "lv": 0, "key": 0}
            for e in (o.get("events") or []) + (w.get("events") or []) if e.get("rcp")]
    seen, dd = set(), []
    for d in sorted(disc, key=lambda d: d.get("d") or "", reverse=True):
        if d["u"] not in seen:
            seen.add(d["u"])
            dd.append(d)
    return {"id": code, "name": u["name"], "type": u["type"], "mk": u.get("mk"), "status": "outside", "last": u.get("last"),
            "disc": dd, "links": [["DART 전자공시", o["dart"]]] if o.get("dart") else None, "from": u.get("from"),
            "note": "감시 목록 밖 종목(" + ", ".join(u.get("from") or []) + ") — 시세 추세·수급·호재 기사 분류는 없어요"}


def _disc_key(u):
    """공시 주소에서 서류 번호(DART 접수번호)만. 미국 공시처럼 번호가 따로 없으면 주소 그대로"""
    m = re.search(r"rcpNo=(\d+)", u or "")
    return m.group(1) if m else (u or "").strip()


def is_new_disc(d, day, x):
    """기준일(day) 뒤에 나온 공시인가. 기준일과 같은 날 것은 딥리서치 출처에 아직 없을 때만 새 공시로 봐요.
    (공시 자료에는 날짜만 있고 시각이 없어, 아침에 정리한 뒤 그날 나온 공시를 놓치던 것을 막아요, 2026-12-23)"""
    dd = (d.get("d") or "")[:10]
    if not dd or dd != day:
        return dd > day
    k = _disc_key(d.get("u"))
    return bool(k) and k not in {_disc_key(s.get("url")) for s in (x or {}).get("sources") or []}


def key_disc_since(it, x):
    """정리 뒤 새로 나온 중요 공시가 있나"""
    day = ((x or {}).get("t") or "")[:10]
    return any((d.get("key") or abs(d.get("lv") or 0) > 0) and is_new_disc(d, day, x) for d in it.get("disc") or [])


def open_queue(it, x):
    """미확정 이견 대기열: resolved:false 줄 중 watch_for(공시 제목 낱말)에 맞는 새 원문이 watch_since 뒤에 나왔나.
    새 원문이 있을 때만 그 종목을 다시 정리해요(없으면 그대로 보류)."""
    out = []
    for r in (x or {}).get("model_disagreements") or []:
        if r.get("resolved") is not False:
            continue
        kw = [k for k in r.get("watch_for") or [] if k]
        since = str(r.get("watch_since") or (x.get("t") or ""))[:10]
        # watch_since 가 정리한 날이 아니면 '이미 본 서류의 날짜'로 적은 것이라 같은 날 것은 새 원문으로 보지 않아요
        written = since == ((x or {}).get("t") or "")[:10]
        hits = [{"d": d.get("d"), "t": d.get("t"), "u": d.get("u")} for d in (it or {}).get("disc") or []
                if kw and (is_new_disc(d, since, x) if written else (d.get("d") or "") > since) and any(k in (d.get("t") or "") for k in kw)]
        out.append({"topic": r.get("topic"), "pending": r.get("pending"), "watch_for": kw, "since": since, "new_filings": hits})
    return out


# ---------------------------------------------------------------- Pass 1: 사실 적재 (TIER_1 만)
SECTOR_RULES = (("바이오", r"바이오|의약|임상|항체|히알루로니다제|바이오시밀러|신약"), ("2차전지", r"2차전지|이차전지|배터리|전고체|양극재|리튬"),
                ("반도체", r"반도체|웨이퍼|HBM|메모리"), ("전력기기", r"변압기|전력|배전|송전"), ("정밀화학", r"화학|황화|정유|석유"))
SECTOR_TRADE = {"바이오": "바이오헬스", "2차전지": "이차전지", "반도체": "반도체", "전력기기": "전기기기", "정밀화학": "석유화학"}
DISC_KIND = (("7_deal_quality", r"라이선스|기술이전|공급계약|단일판매|마일스톤|옵션"), ("6_production_margin_bridge", r"시설투자|공장|생산"),
             ("12_capital_allocation_dilution", r"유상증자|무상증자|전환사채|신주인수권|전환가액|주식매수선택권|증권발행"),
             ("14_disclosure_and_alignment", r"정정|합병|소유상황|대량보유|정정신고서제출요구"), ("5_ip_and_disputes", r"특허|소송|가처분|심판"),
             ("4_competitive_landscape", r"품목허가|임상|승인"))


def guess_sector(it, prof):
    if it.get("type") == "coin":
        return "코인"
    bp = (prof or {}).get("boitos_profile") or {}
    txt = " ".join(str(bp.get(k) or "") for k in ("one_line", "what")) + " " + it.get("name", "")
    return next((n for n, rx in SECTOR_RULES if re.search(rx, txt)), "미확인")


def pass1(it, data, trade=None):
    """덤프 자료에서 TIER_1(공시·보고서·통계) 으로 확인된 사실만 뽑아 출처(s1…)와 사실 줄로 — 숫자는 자료에 있는 그대로"""
    srcs, facts = [], []
    def add_src(title, url, date, note=""):
        hit = next((r for r in srcs if r["url"] == url), None)
        if hit:
            return hit["id"]
        r = {"id": f"s{len(srcs) + 1}", "title": title, "url": url, "date": date, "tier": evidence.TIER1, "status": evidence.VERIFIED,
             "note": note or "Pass 1 자동 적재(수집 자료로 확인, 원문 미열람이면 다음 정리 때 원문 대조)"}
        dc = date_check(url, date)
        if dc:
            r["date_check"] = dc
        srcs.append(r)
        return r["id"]
    def fact(block, t, sid):
        facts.append({"block": block, "t": t, "src": [sid]})
    prof = data.get("profile") or {}
    dart = lambda rcp: f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}"  # noqa: E731
    rep = {}
    for k, r in ((prof.get("src") or {}).items()):
        if r and r.get("rcp"):
            rep[k] = add_src(r.get("t") or "정기보고서", dart(r["rcp"]), r.get("d") or "", "사업·분기보고서 표(제품별 매출·재무·계약)를 수집기가 읽은 값")
    rq = rep.get("q") or rep.get("main")
    if rq:
        fy, fq = prof.get("fin_y") or [], prof.get("fin_q") or []
        if fy:
            fact("13_implied_expectations", "연간 매출·영업이익(억 원): " + ", ".join(f"{a} {b:,.0f}/{c:,.0f}" for a, b, c in fy if b is not None and c is not None), rep.get("main") or rq)
        if fq:
            fact("13_implied_expectations", "분기 매출·영업이익(억 원): " + ", ".join(f"{a} {b:,.0f}/{c:,.0f}" for a, b, c in fq[-5:] if b is not None and c is not None), rq)
        for t in (prof.get("products") or [])[:1]:
            rows = [r for r in t.get("rows") or [] if len(r) >= 4 and re.search(r"%", str(r[3])) and not re.search(r"합\s*계", str(r[0]))]
            if rows:
                fact("3_monetization_unit_econ", "품목별 매출 비중(최근 기간): " + ", ".join(f"{r[1] if r[1] != r[0] else r[0]} {r[3]}" for r in rows[:8]), rq)
        bp = prof.get("boitos_profile") or {}
        for c in ((bp.get("links") or {}).get("contracts") or [])[:10]:
            fact("7_deal_quality", f"{c.get('who')}: {c.get('what')} · {c.get('amount') or '금액 미확인'} · 기간 {c.get('period') or '미확인'}", rq)
        st = prof.get("staff") or []
        if st:
            fact("12_capital_allocation_dilution", "직원 수: " + ", ".join(f"{r[0]} {r[1]}명" for r in st if r[1]), rq)
        rd = prof.get("rnd") or {}
        if rd.get("total"):
            fact("12_capital_allocation_dilution", f"연구개발비({rd.get('unit')}): " + ", ".join(f"{a} {b:,.0f}(매출 대비 {c}%)" for a, b, c in zip(rd.get("cols") or [], rd["total"], rd.get("ratio") or []) if b), rq)
    for f in data.get("capex_filings") or []:
        sid = add_src(f"{f.get('t')} ({f.get('d')})", f.get("url") or dart(f.get("rcp")), f.get("d") or "", "공시 본문에서 읽은 투자금액")
        fact("6_production_margin_bridge", f"{f.get('t')}{' (정정)' if f.get('corrected') else ''}: {f.get('amount_eok'):,}억 원, 자기자본 대비 {f.get('equity_pct')}%, "
                                           f"기간 {f.get('start')}~{f.get('end')}, 목적 {f.get('purpose')}", sid)
    for d in data.get("disclosures_1y") or []:
        u = d.get("u") or ""
        if not re.search(r"dart\.fss|sec\.gov", u):
            continue
        blk = next((b for b, rx in DISC_KIND if re.search(rx, d.get("t") or "")), None)
        if not blk and not d.get("key"):
            continue
        sid = add_src(d.get("t") or "", u, d.get("d") or "", "공시 목록(제목·날짜)으로 확인")
        fact(blk or "14_disclosure_and_alignment", f"{d.get('d')} {d.get('t')} ({d.get('who') or ''})", sid)
    own = data.get("ownership") or {}
    for e in (own.get("events") or [])[:12]:
        if e.get("rcp") and dart(e["rcp"]) not in {r["url"] for r in srcs}:
            sid = add_src(e.get("t") or "", dart(e["rcp"]), e.get("d") or "", "지분 공시 목록으로 확인")
            fact("12_capital_allocation_dilution", f"{e.get('d')} {e.get('lb')}: {e.get('t')}", sid)
    if own.get("five"):
        fact("14_disclosure_and_alignment", "5% 이상 주주: " + ", ".join(f"{a} {c}%" for a, b, c in own["five"]) + (f" (기준 {own.get('asof')})" if own.get("asof") else ""),
             rep.get("q") or rep.get("main") or (srcs[0]["id"] if srcs else None))
    if trade and data.get("_sector") in SECTOR_TRADE:
        name = SECTOR_TRADE[data["_sector"]]
        ti = next((x for x in trade.get("items") or [] if x.get("name") == name), None)
        mu = next((m for m in reversed(trade.get("months") or []) if m.get("url") and m.get("ym") == (ti or {}).get("last_ym")), None)
        if ti and mu:
            sid = add_src(f"산업통상부 {mu['ym']} 수출입 동향", mu["url"], f"{mu['ym']}-01", "관세청 통관 잠정치 보도자료")
            fact("15_macro_sensitivity", f"{name} 수출 {ti['last_ym']} {ti.get('last')}억 달러, 1년 전보다 {ti.get('yoy')}% (업종 수출 흐름, 이 회사 수출과 같지 않음)", sid)
    facts = [f for f in facts if f["src"][0]]
    return {"note": "Pass 1: TIER_1(공시·보고서·통계)로 확인된 사실만. 출처 id 는 그대로 써도 되고, 덧붙일 출처는 그 뒤 번호로.",
            "sources": srcs, "facts": facts}


# ---------------------------------------------------------------- Pass 2: 빈칸·반론
UNK_RX = re.compile(r"미확인|확인\s*전|확인\s*안\s*됨|모름")
NA_RX = re.compile(r"해당\s*없음")
EMPTY_RX = re.compile(r"\s*(?:미확인|확인\s*전|모름)?\s*")


def _leaves(v, path=""):
    """블록 안의 글 칸 (경로, 값) — src·status 제외"""
    if isinstance(v, dict):
        for a, b in v.items():
            if a in ("src", "status", "grade", "audit", "by") and not (a == "status" and not str(b).isupper()):
                continue
            yield from _leaves(b, f"{path}.{a}" if path else a)
    elif isinstance(v, list):
        for i, b in enumerate(v):
            yield from _leaves(b, f"{path}[{i}]")
    elif isinstance(v, str):
        yield path, v


def _status_of(ids, S):
    st = [S[i].get("status") for i in ids or [] if i in S]
    return st


def pass2(x):
    """빈칸·미확인·단일 출처·분쟁·현금 부담·반론을 찾아 18_open_questions · 17_ai_blind_spots 에 (자동 줄은 by: pass2, 사람이 쓴 줄은 그대로)"""
    dd = x.setdefault("deep_dive", empty_deep_dive())
    S = {r.get("id"): r for r in x.get("sources") or []}
    qs = [q for q in dd.get("18_open_questions") or [] if isinstance(q, str) and not q.startswith("[자동] ")]
    bs = [b for b in dd.get("17_ai_blind_spots") or [] if isinstance(b, dict) and b.get("by") != "pass2"]
    newq, newb = [], []
    for k in DEEP:
        if k in ("17_ai_blind_spots", "18_open_questions"):
            continue
        v = dd.get(k)
        title = DEEP_TITLE[k]
        if v in (None, [], {}):
            newq.append(f"[자동] {title}: 블록이 비었어요 — 공시·IR 원문으로 채우거나 '해당 없음'")
            continue
        lv = list(_leaves(v))
        blanks = [p for p, t in lv if EMPTY_RX.fullmatch(t)]
        part = [p for p, t in lv if not EMPTY_RX.fullmatch(t) and UNK_RX.search(t) and not NA_RX.search(t)]
        cut = lambda a: ", ".join(a[:4]) + (f" 외 {len(a) - 4}칸" if len(a) > 4 else "")  # noqa: E731
        if blanks:
            newq.append(f"[자동] {title}: {cut(blanks)} 칸이 비었거나 미확인이에요")
        if part:
            newq.append(f"[자동] {title}: {cut(part)} 칸에 미확인 부분이 있어요")
        rows = v if isinstance(v, list) else [v]
        for r in rows:
            if not isinstance(r, dict):
                continue
            st = _status_of(r.get("src"), S)
            if st and all(a in (evidence.SINGLE, evidence.RUMOR) for a in st):
                newb.append({"category": "데이터 부재", "finding": f"{title}: 근거가 단일 출처(한 곳 보도·확인 전)뿐이에요",
                             "check_next": "공시·IR 원문 또는 다른 매체로 교차 확인", "src": list(r.get("src") or []), "by": "pass2"})
                break
    live = [r for r in dd.get("9_litigation_map") or [] if isinstance(r, dict) and r.get("issue") and not re.search(r"종결|확정\s*판결|취하|합의", str(r.get("status") or ""))]
    if live:
        newb.append({"category": "분쟁", "finding": f"진행 중인 분쟁 {len(live)}건({', '.join(str(r.get('jurisdiction')) for r in live)}) — 결과에 따라 매출 가정이 바뀌어요",
                     "check_next": "다음 판결·항소 일정과 회사·파트너 공시", "src": list(dict.fromkeys(i for r in live for i in r.get("src") or [])), "by": "pass2"})
    cap = dd.get("12_capital_allocation_dilution") or {}
    ctext = " ".join(t for _, t in _leaves(cap))
    if re.search(r"유상증자|전환사채|CB|BW|신주|전환가|희석|합병", ctext):
        newq.append("[자동] 현금 부담·희석: 잔여 전환 가능 물량·신주 상장일·자금 사용처를 원문(증권신고서·주요사항보고서)으로 확인")
    if UNK_RX.search(str(cap.get("cash_runway") or "")) or not cap.get("cash_runway"):
        newq.append("[자동] 현금 소진: 현금성 자산과 연간 설비투자·연구개발비를 같은 기준일로 맞춰 확인")
    sc = dd.get("16_scenario_matrix") or {}
    bear = sc.get("bear") if isinstance(sc, dict) else None
    if not bear or not str(bear.get("trigger") or "").strip() or UNK_RX.search(str(bear.get("trigger"))):
        newq.append("[자동] 반론: Bear 시나리오의 방아쇠(무엇이 틀리면 가설이 깨지나)가 비었어요 — kill_switches 와 맞춰 쓰기")
    elif not x.get("kill_switches"):
        newq.append("[자동] 반론: kill_switches 가 비었어요 — Bear 방아쇠를 확인 신호로 옮기기")
    prod = dd.get("3_monetization_unit_econ") or {}
    if len(prod.get("partners") or []) == 1 or re.search(r"단일|한 제품|대부분|집중", " ".join(t for _, t in _leaves(prod))):
        newb.append({"category": "단일품목 집중도", "finding": "매출·수익이 한 품목·한 파트너에 몰린 정도를 수치로 확인해야 해요",
                     "check_next": "정기보고서 주요 매출처·품목별 매출 비중", "src": list(prod.get("src") or []), "by": "pass2"})
    for d in x.get("model_disagreements") or []:
        if d.get("resolved") is False or not d.get("resolved"):
            newq.append(f"[자동] 아직 안 정한 이견: {d.get('topic')}" + (f" — {d['pending']}" if d.get("pending") else ""))
    dd["18_open_questions"] = qs + list(dict.fromkeys(newq))
    seen = set()
    dd["17_ai_blind_spots"] = bs + [b for b in newb if not (b["finding"] in seen or seen.add(b["finding"]))]
    return {"questions": len(newq), "blind_spots": len(newb)}


# ---------------------------------------------------------------- Pass 3: 엄격 점검(격리)
ADVICE_RX = re.compile(r"(사세요|파세요|매수하세요|매도하세요|매수\s*추천|매도\s*추천|강력\s*매수|비중\s*확대\s*하세요|(?:목표\s*주?가|적정\s*주가)(?:는|를|로|은|\s*[\d][\d,.]*\s*(?:원|달러)?))")
EST_FIELDS = ("tam", "quantified_benefit", "upfront_milestone_royalty", "margin_impact", "required_assumptions", "financial_effect", "sam_and_penetration")
NUM_RX = re.compile(r"\d")
ROY_RX = re.compile(r"로열티[^.。]{0,20}?\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*%[^.。]{0,10}로열티")


def _scrub(v, hits):
    if isinstance(v, dict):
        return {a: (b if a in ("src", "status") else _scrub(b, hits)) for a, b in v.items()}
    if isinstance(v, list):
        return [_scrub(b, hits) for b in v]
    if isinstance(v, str) and ADVICE_RX.search(v):
        hits.append(ADVICE_RX.search(v).group(0))
        return ADVICE_RX.sub("[투자 권유 표현 삭제]", v)
    return v


def pass3(x):
    """출처 없는 숫자·시장 규모·로열티율·이익 추정 → status ESTIMATE(격리), 투자 권유 문구 삭제. 고친 곳 목록을 돌려줘요"""
    dd = x.get("deep_dive") or {}
    S = {r.get("id"): r for r in x.get("sources") or []}
    log = []
    for k in DEEP:
        v = dd.get(k)
        if v is None:
            continue
        hits = []
        dd[k] = v = _scrub(v, hits)
        log += [f"{DEEP_TITLE[k]}: 투자 권유 표현 '{h}' 삭제" for h in hits]
        if k == "18_open_questions":
            continue
        rows = v if isinstance(v, list) else [v]
        for r in rows:
            if not isinstance(r, dict):
                continue
            ids = [i for i in r.get("src") or [] if i in S]
            st = _status_of(ids, S)
            leaves = [(p, t) for p, t in _leaves(r) if not UNK_RX.search(t) and not NA_RX.search(t)]
            numeric = [p for p, t in leaves if NUM_RX.search(t)]
            est_hit = [p for p, t in leaves if p.split(".")[0].split("[")[0] in EST_FIELDS and NUM_RX.search(t)]
            # 시장 규모 tam: 숫자가 있고 출처가 TIER_1 확정·교차 확인이 아니면 늘 ESTIMATE
            if k == "2_market_sizing" and isinstance(r.get("tam"), dict):
                tam_num = any(NUM_RX.search(str(r["tam"].get(c) or "")) and not UNK_RX.search(str(r["tam"].get(c))) for c in ("kr", "global"))
                if tam_num and not (st and all(a in (evidence.VERIFIED, evidence.CORROBORATED) for a in st)) and r["tam"].get("status") != evidence.ESTIMATE:
                    r["tam"]["status"] = evidence.ESTIMATE
                    log.append(f"{DEEP_TITLE[k]}: 시장 규모 숫자가 확정 출처 없이 적혀 ESTIMATE 로 격리")
            if k == "16_scenario_matrix":
                if r.get("status") != evidence.ESTIMATE:
                    r["status"] = evidence.ESTIMATE
                    log.append(f"{DEEP_TITLE[k]}: 시나리오는 늘 추정 → ESTIMATE")
                continue
            why = None
            if numeric and not ids:
                why = "출처 없는 숫자"
            elif est_hit and not (st and all(a in (evidence.VERIFIED, evidence.CORROBORATED) for a in st)):
                why = "확정 출처 없는 추정치(" + ", ".join(est_hit[:3]) + ")"
            elif ROY_RX.search(json.dumps(r, ensure_ascii=False)) and not (st and any(a == evidence.VERIFIED for a in st)):
                why = "공시로 확인 안 된 로열티율"
            gk = "grade" if k == "9_litigation_map" else "status"  # 소송 줄의 status 는 진행 상태 글이라 격리 표시는 grade 에
            if why and r.get(gk) != evidence.ESTIMATE:
                r[gk] = evidence.ESTIMATE
                r.setdefault("audit", [])
                if why not in r["audit"]:
                    r["audit"].append(why)
                name = r.get("competitor") or r.get("jurisdiction") or r.get("category") or r.get("name") or ""
                log.append(f"{DEEP_TITLE[k]}{(' · ' + str(name)[:20]) if name else ''}: {why} → ESTIMATE 로 격리")
    # 일곱 칸도 투자 권유 문구는 지움
    for k in SLOTS + ("aux",):
        if x.get(k) is not None and k != "sources":
            hits = []
            x[k] = _scrub(x[k], hits)
            log += [f"{k}: 투자 권유 표현 '{h}' 삭제" for h in hits]
    return log


def run_passes(x, sid=None):
    """Pass 2 → Pass 3 → (Pass 3 가 격리한 곳도 질문으로) Pass 2 다시. 스키마 2.0 머리 칸도 채워요"""
    x.setdefault("schema_version", SCHEMA_VERSION)
    if sid:
        x.setdefault("ticker", sid)
    if x.get("t"):
        x["updated_at"] = x["t"]
    x.setdefault("data_cutoff", (x.get("t") or datetime.now(KST).isoformat())[:10])
    x.setdefault("deep_dive", empty_deep_dive())
    for k, v in empty_deep_dive().items():
        x["deep_dive"].setdefault(k, v)
    p2 = pass2(x)
    log = pass3(x)
    p2 = pass2(x)
    return {"pass2": p2, "pass3": log}


def dump(path, n=2, only=None):
    W = load(D / "watch.json", {}) or {}
    doc = load(OUT, {}) or {}
    have = doc.get("items") or {}
    prf = load(D / "profile.json", {}) or {}
    pai = (load(D / "profile_ai.json", {}) or {}).get("items") or {}
    own = load(D / "ownership.json", {}) or {}
    wai = (load(D / "watch_ai.json", {}) or {}).get("items") or {}
    fil = (load(D / "filings.json", {}) or {}).get("items") or {}
    trade = load(D / "trade.json", {}) or {}
    ev_items = evidence.build(*(evidence.load(f) for f in ("news.json", "watch.json", "ownership.json", "trade.json")))
    bio = biopress.load()  # 🧬 바이오·제약 전문 언론사 기사 (2026-12-21)
    cur = [it for it in W.get("items", []) if it.get("status") == "current"]
    st = doc.get("settings") or {}
    auto_new, queue = bool(st.get("auto_new")), set(st.get("queue") or [])
    # 감시 목록 밖(🔎 종목 발굴·🌱 투자검토) 종목: 요청된 것(queue)과 이미 딥리서치가 있는 것만 (2026-12-21)
    wid = {str(it["id"]) for it in W.get("items", [])} | {str(it["id"]).split(".")[0] for it in W.get("items", [])}
    U = universe()
    for sid in sorted((queue | set(have)) - wid):
        if sid in U:
            cur.append(pseudo_item(U[sid], prf, own))
    if only:
        cur = [it for it in cur if it["id"] in only]
    old = (datetime.now(KST) - timedelta(days=REFRESH_DAYS)).isoformat()

    def need(it):
        x = have.get(it["id"])
        if not x and only is None and not auto_new and it["id"] not in queue:
            return False  # 새 종목 초안은 사람이 종목 코드를 지정할 때만 (settings.auto_new, 2026-12-21)
        return (only is not None or not x or (x.get("t") or "") < old or key_disc_since(it, x)
                or any(q["new_filings"] for q in open_queue(it, x)))
    # 아직 없는 종목 → 관리자 종목 → 오래된 순
    pri = lambda it: (1 if have.get(it["id"]) else 0, 1 if it.get("status") == "outside" else 0, 0 if (it.get("cfg") or {}).get("adm") else 1, (have.get(it["id"]) or {}).get("t") or "")  # noqa: E731
    todo = []
    for it in sorted([x for x in cur if need(x)], key=pri)[:n]:
        code = str(it["id"]).split(".")[0]
        prof = profile_full(code, prf, pai) if it["type"] != "coin" else None
        a = wai.get(it["id"]) or {}
        sector = (have.get(it["id"]) or {}).get("sector") or guess_sector(it, prof)
        todo.append({
            "sector_guess": sector,
            "id": it["id"], "name": it["name"], "type": it["type"], "market": it.get("mk") or it.get("bench"),
            "outside_watch": it.get("note") if it.get("status") == "outside" else None,
            "data": {
                "price": {"last": it.get("last"), "date": it.get("date"), "chg_pct": it.get("chg"),
                          "trend": {k: (it.get("trend") or {}).get(k) for k in ("label", "hi52", "lo52", "from_hi", "pos52", "rsi", "rsi_zone", "rsi_band", "obv")}},
                "profile": prof,
                "ownership": own_pack(code, own) if it["type"] != "coin" else None,
                "disclosures_1y": [d for d in it.get("disc") or [] if (d.get("d") or "") >= (datetime.now(KST) - timedelta(days=365)).strftime("%Y-%m-%d")],
                "reports": it.get("reports"), "extra": it.get("extra"), "links": it.get("links"),
                "evidence": ev_pack(ev_items, it),
                "bio_press": biopress.pack(((it.get("cfg") or {}).get("q_ko") or []) + ((it.get("cfg") or {}).get("q_en") or []) + [it["name"].split(" (")[0]],
                                           bio, sector) if it["type"] != "coin" else None,
                "capex_filings": [{k: v for k, v in f.items() if k not in ("lines", "head")} | {"rcp": r}
                                  for r, f in fil.items() if f.get("stock") == it["id"]] or None,
                "boitos_daily_check": {k: a.get(k) for k in ("t", "headline", "good", "bad", "watch", "risk")} if a else None,
            },
            "prev": have.get(it["id"]),
            "open_queue": open_queue(it, have.get(it["id"])),
        })
        todo[-1]["pass1"] = pass1(it, todo[-1]["data"] | {"_sector": sector}, trade)
    out = {"how": "todo 의 종목마다 Pass 1(pass1 의 TIER_1 사실·출처를 먼저) → data 를 system 대로 읽고(모자라면 웹으로 DART·SEC·회사 IR·언론 확인) "
                  "schema 모양 JSON(일곱 칸 + deep_dive 18블록, schema_version 2.0)을 만들어 docs/watch_research.json 의 items[id] 에 넣는다(다른 종목은 그대로). "
                  "그다음 `python collector/watchresearch.py --passes <id> --write` (Pass 2 빈칸·반론, Pass 3 격리)를 돌리고, "
                  "`python collector/watchresearch.py --check` 가 '문제 없음'이 될 때까지 고친다. prev 가 있으면 바뀐 것만 고치고 "
                  "model_disagreements 의 gemini 칸은 지우지 않으며, resolved:false 인 이견은 VERIFIED 원문(resolved_basis)을 대기 전까지 false 로 둔다.",
           "system": SYSTEM, "schema": SCHEMA, "left": sum(1 for it in cur if need(it)) - len(todo), "todo": todo}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"정리할 종목 {len(todo)}개 (남은 {out['left']}개) -> {path}")
    for t in todo:
        e = t["data"]["evidence"]
        print(" ", t["id"], t["name"], "· 근거 확정", len(e["VERIFIED"]), "교차", len(e["CORROBORATED"]), "단독", len(e["SINGLE_SOURCE"]), "단서", len(e["RUMOR"]),
              "· 프로필", "있음" if t["data"]["profile"] else "없음", "· Pass 1 사실", len(t["pass1"]["facts"]), "출처", len(t["pass1"]["sources"]),
              "· 지난 정리", (t["prev"] or {}).get("t") or "없음")


# ---------------------------------------------------------------- 점검
UNK = re.compile(r"미확인|확인\s*전|확인\s*안\s*됨|추측|모름")
SURE = re.compile(r"확실히|틀림없|반드시|분명히|확정적으로|100%\s*(?:확실|보장)")
YM = re.compile(r"(20\d\d)[-.](\d{1,2})(?:[-.](\d{1,2}))?")


def _blank(v):
    return not str(v or "").strip() or bool(UNK.search(str(v)))


def _ym(s):
    m = YM.search(str(s or ""))
    return f"{m.group(1)}-{int(m.group(2)):02d}" if m else None


def next_bizday(d):
    """다음 영업일(주말만 셈). 공휴일은 몰라서 하루 차이가 더 나면 사람이 확인해요."""
    x = datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)
    while x.weekday() >= 5:
        x += timedelta(days=1)
    return x.strftime("%Y-%m-%d")


def date_check(url, date):
    """DART 접수번호 앞 8자리와 공시 목록의 접수일이 다르면 그 사실과 보류 표시. 같으면 None (2026-12-22, 340570 s17)."""
    m = re.search(r"rcpNo=(\d{4})(\d{2})(\d{2})", url or "")
    no = "-".join(m.groups()) if m else None
    if not no or not date or no == date:
        return None
    return {"filing_no_date": no, "list_date": date, "basis": "DART 공시 목록의 접수일",
            "reason": "접수번호 날짜와 접수일이 " + ("다음 영업일로 " if date == next_bizday(no) else "") + "달라요. 제출 시각은 원문에서 확인하지 못함", "status": "보류", "resolved": False}


def date_held(r):
    """날짜 차이의 사유와 보류 표시를 적어 두었나: 접수번호 날짜 → 접수일이 바로 다음 영업일이고 두 날짜를 그대로 적은 경우만."""
    c, want = r.get("date_check") or {}, date_check(r.get("url"), r.get("date"))
    return bool(want and c.get("reason") and c.get("status") == "보류" and c.get("resolved") is False
                and all(c.get(k) == want[k] for k in ("filing_no_date", "list_date")) and r["date"] == next_bizday(want["filing_no_date"]))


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
            if m and d and d.replace("-", "") != m.group(1) and not date_held(r):
                out.append(f"{sid}: 출처 {r.get('id')} 날짜 {d} 와 DART 접수번호 날짜 {m.group(1)} 가 달라요")
        for k, c in evidence.research_claims(x):
            if c.get("by") == "pass2":  # Pass 2 가 만든 줄은 출처를 옮겨 적은 것
                continue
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
        cut = str(x.get("data_cutoff") or "")
        for r in src.values():
            d = str(r.get("date") or "")
            if cut and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and d > cut:
                out.append(f"{sid}: 출처 {r.get('id')} 날짜 {d} 가 data_cutoff {cut} 보다 뒤예요 (공시일 역전)")
        for k, c in evidence.deep_claims(x):
            if k.startswith(("deep_dive.16_", "deep_dive.18_")) or evidence.ESTIMATE in (c.get("status"), c.get("grade")):
                continue
            filled = [t for _, t in _leaves(c) if t.strip() and not UNK_RX.search(t) and not NA_RX.search(t) and t.strip() not in ("false", "true")]
            if filled and not (c.get("src") or []):
                out.append(f"{sid}: {k} 에 내용이 있는데 src(출처)가 없어요 — 출처를 달거나 '미확인'·ESTIMATE 로")
        for k, c in evidence.research_claims(x):
            blank = [a for a in ("amount", "size", "quantified_benefit", "patent_expiry", "expiry") if a in c and _blank(c.get(a))]
            body = json.dumps({a: v for a, v in c.items() if a not in ("src", "basis", "status")}, ensure_ascii=False)
            m = SURE.search(body) or re.search(r"확정(?!\s*(?:전|안|되지|아님|여부|미확인))|보장|틀림없", body)
            if blank and m:
                out.append(f"{sid}: {k} 는 {'/'.join(blank)} 가 비었거나 미확인인데 '{m.group(0)}' 같은 단정 표현이 있어요")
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
        txt = json.dumps({k: x.get(k) for k in (*SLOTS, "aux", "deep_dive")}, ensure_ascii=False)
        if re.search(r"(평단|평균 단가|보유 수량|매수가)", txt):
            probs.append(f"{sid}: 보유 수량·평단 같은 개인 정보가 들어간 것 같아요 (공개 저장소)")
        if ADVICE_RX.search(txt):
            probs.append(f"{sid}: 사라·팔아라·목표가 표현이 있어요 ('{ADVICE_RX.search(txt).group(0)}') — --passes {sid} --write 로 지워요")
        dd = x.get("deep_dive") or {}
        tam = (dd.get("2_market_sizing") or {}).get("tam") if isinstance(dd.get("2_market_sizing"), dict) else None
        if isinstance(tam, dict) and any(NUM_RX.search(str(tam.get(c) or "")) and not UNK_RX.search(str(tam.get(c))) for c in ("kr", "global")) \
                and tam.get("status") != evidence.ESTIMATE and not (dd["2_market_sizing"].get("src")):
            probs.append(f"{sid}: deep_dive.2_market_sizing 시장 규모 숫자가 출처 없이 확정처럼 적혔어요 — status ESTIMATE 또는 '미확인'")
        for k, c in evidence.deep_claims(x):
            S = {r.get("id"): r for r in x.get("sources") or []}
            st = [S[i].get("status") for i in c.get("src") or [] if i in S]
            if ROY_RX.search(json.dumps(c, ensure_ascii=False)) and evidence.ESTIMATE not in (c.get("status"), c.get("grade")) and not any(v == evidence.VERIFIED for v in st):
                probs.append(f"{sid}: {k} 로열티율(%)이 공시(VERIFIED)로 확인 안 됐는데 확정처럼 적혔어요 — ESTIMATE 또는 '미확인'")
        if x.get("deep_dive") is not None and x.get("schema_version") != SCHEMA_VERSION:
            probs.append(f"{sid}: deep_dive 가 있으면 schema_version 을 '{SCHEMA_VERSION}' 으로 적어요")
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
    name = x.get("name") or next((it["name"] for it in W.get("items", []) if it["id"] == sid), sid)
    body = {k: x.get(k) for k in (*SLOTS, "aux") if k != "model_disagreements" and x.get(k) is not None}
    dd = {k: v for k, v in (x.get("deep_dive") or {}).items() if k != "18_open_questions"}
    if dd:
        body["deep_dive"] = dd
    opened = [{"topic": r.get("topic"), "pending": r.get("pending")} for r in x.get("model_disagreements") or [] if r.get("resolved") is False]
    slots = "|".join(["core_moat", "value_chain", "capex_timeline", "revenue_eta", "kill_switches", "aux.competition", "aux.financial_buffer", "aux.catalysts"]
                     + [f"deep_dive.{k}" for k in DEEP if k != "18_open_questions"])
    return f"""당신은 투자 리서치를 교차 검증하는 분석가입니다. 아래는 다른 AI(Claude)가 '{name}'({sid})에 대해 정리한 딥리서치예요 (스키마 {x.get('schema_version') or '1'}, 자료 기준일 {x.get('data_cutoff') or '미기재'}).
출처(sources)마다 근거 등급(tier)과 확인 단계(status: VERIFIED 공시 원문 / CORROBORATED 두 매체 이상 / SINGLE_SOURCE 한 곳 / RUMOR 단서 / ESTIMATE 추정)가 붙어 있어요.

할 일
1. 일곱 칸(core_moat, value_chain, capex_timeline, revenue_eta, kill_switches, 있으면 aux 의 competition·financial_buffer·catalysts)에서
   사실과 다르거나, 빠졌거나, 해석이 다른 곳을 찾아 주세요.
2. deep_dive 18블록(고객 효용·시장 규모·수익화·경쟁·해자/분쟁·생산/마진·계약의 질·특허 절벽·소송 지도·보험/도입 마찰·공급망·현금/희석·시총 역산 가정·공시 품질·거시 민감도·시나리오·AI 맹점)에서
   (a) 빠진 사실(누락), (b) 출처보다 크게 말한 곳(과장), (c) '미확인'이어야 할 숫자·날짜를 확정처럼 쓴 곳(단정 표현)을 찾아 주세요.
   특히 출처 없는 시장 규모·로열티율·이익 추정, 총계약 규모를 확정 수취액처럼 쓴 곳, 소송·특허 만료 일정을 단정한 곳을 봐 주세요.
3. 의견이 같은 곳은 적지 않아도 돼요. 다른 곳만 적어 주세요.
4. 근거가 있으면 출처 URL 과 날짜를 꼭 적어 주세요(가능하면 DART·SEC·법원·회사 IR 원문). 확인 못 한 추측은 "추측"이라고 밝혀 주세요.
5. 사라·팔아라·목표가·적정 주가는 쓰지 마세요.
{('6. 아래 주제는 원문 대조 전이라 아직 정하지 않았어요. 원문 근거가 있으면 같은 topic 으로 적어 주세요: ' + json.dumps(opened, ensure_ascii=False)) if opened else ''}

답은 아래 JSON 배열 하나만, 코드 블록으로 주세요 (설명 문장 없이):
```json
[{{"topic": "갈리는 주제(짧게)", "slot": "{slots}", "claude": "Claude 정리에서 해당 부분 요약", "gemini": "당신의 의견(누락·과장·단정 중 무엇인지 앞에 적기)", "evidence": [{{"title": "출처 제목", "url": "https://…", "date": "YYYY-MM-DD"}}]}}]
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
                # 공시 주소라도 우리가 원문을 열어 본 게 아니라서 VERIFIED 가 아니라 SINGLE_SOURCE · 확인 전
                hit = {"id": f"s{nxt}", "title": str(e.get("title") or u)[:120], "url": u, "date": str(e.get("date") or ""),
                       "tier": "TIER_1_FILING_TRADE" if re.search(r"dart\.fss|sec\.gov|motir\.go", u) else "TIER_2_PRESS",
                       "status": "SINGLE_SOURCE", "note": "SINGLE_SOURCE · 확인 전 (Gemini 교차검증에서 온 출처)"}
                if not u:
                    hit["status"] = "RUMOR"
                src.append(hit)
                nxt += 1
            ids.append(hit["id"])
        row = next((d for d in md if d.get("topic") == topic), None)
        if row:
            # resolved·pending 은 건드리지 않아요 (resolved:false 는 원문 대조 전까지 그대로)
            row["gemini"] = str(r.get("gemini") or "")
            row["src"] = list(dict.fromkeys((row.get("src") or []) + ids))
        else:
            md.append({"topic": topic, "claude": str(r.get("claude") or ""), "gemini": str(r.get("gemini") or ""),
                       "other": "", "resolved": "", "src": ids, "slot": r.get("slot")})
        added += 1
    x["by"] = (x.get("by") or "").split(" + Gemini")[0] + " + Gemini 교차검증"
    save(doc)
    print(f"{sid}: Gemini 의견 {added}개를 model_disagreements 에 넣었어요. 출처는 '확인 전'으로 표시돼요.")


def report(sid, x, info=None):
    """한 종목 딥리서치 요약 리포트(글)"""
    S = {r.get("id"): r for r in x.get("sources") or []}
    cnt = {}
    for r in S.values():
        cnt[r.get("status")] = cnt.get(r.get("status"), 0) + 1
    dd = x.get("deep_dive") or {}
    if not dd:
        return (f"■ {x.get('name') or sid}({sid}) · 스키마 1 (deep_dive 없음, 일곱 칸만) · 출처 {len(S)}개 · "
                f"아직 안 정한 이견 {sum(1 for r in x.get('model_disagreements') or [] if r.get('resolved') is False or not r.get('resolved'))}개 — 다음 정리 때 2.0 으로 채워요")
    L = [f"■ {x.get('name') or sid}({sid}) · 스키마 {x.get('schema_version') or '1'} · 업종 {x.get('sector') or '미확인'} · 자료 기준일 {x.get('data_cutoff') or '미기재'}",
         "  출처 " + ", ".join(f"{k} {v}" for k, v in sorted(cnt.items(), key=lambda a: str(a[0]))) + f" (총 {len(S)})"]
    filled, unk, est = [], [], []
    for k in DEEP:
        v = dd.get(k)
        if k == "18_open_questions":
            continue
        rows = v if isinstance(v, list) else [v] if v else []
        txt = [t for r in rows for _, t in _leaves(r)]
        if not txt or all(EMPTY_RX.fullmatch(t) for t in txt):
            unk.append(DEEP_TITLE[k])
        else:
            filled.append(DEEP_TITLE[k])
        if any(isinstance(r, dict) and evidence.ESTIMATE in (r.get("status"), r.get("grade")) for r in rows):
            est.append(DEEP_TITLE[k])
    L.append(f"  deep_dive 채움 {len(filled)}/17 블록" + (f" · 비어 있음/미확인: {', '.join(unk)}" if unk else ""))
    L.append(f"  ESTIMATE 격리 블록: {', '.join(est) or '없음'}")
    L.append(f"  AI 보완 맹점 {len(dd.get('17_ai_blind_spots') or [])}개 · 미확인 질문 {len(dd.get('18_open_questions') or [])}개 · "
             f"아직 안 정한 이견 {sum(1 for r in x.get('model_disagreements') or [] if r.get('resolved') is False or not r.get('resolved'))}개")
    if info:
        L.append(f"  Pass 2: 질문 {info['pass2']['questions']}개 · 맹점 {info['pass2']['blind_spots']}개 자동 / Pass 3: 고친 곳 {len(info['pass3'])}개")
        L += ["    - " + a for a in info["pass3"][:12]]
    return "\n".join(L)


def dryrun(sid, out=None):
    """Pass 1(자료에서 TIER_1 사실) → 지난 정리 위에 얹어 Pass 2·3 → 요약 리포트. docs 는 안 바꿔요"""
    tmp = Path("/tmp/_wrs_dry_dump.json")
    dump(tmp, 1, {sid})
    d = json.loads(tmp.read_text(encoding="utf-8"))
    if not d["todo"]:
        sys.exit(f"{sid} 는 감시 종목이 아니에요")
    t = d["todo"][0]
    x = copy.deepcopy(t["prev"]) if t["prev"] else {"t": datetime.now(KST).isoformat(timespec="seconds"), "by": "드라이런(Pass 1 자동)",
                                                    "name": t["name"], "sector": t["sector_guess"], "sources": [], "model_disagreements": []}
    if not t["prev"]:
        x["sources"] = t["pass1"]["sources"]
        dd = x.setdefault("deep_dive", empty_deep_dive())
        by = {}
        for f in t["pass1"]["facts"]:
            by.setdefault(f["block"], []).append(f)
        for blk, fs in by.items():
            v = dd.get(blk)
            if isinstance(v, dict):
                v["pass1_facts"] = [f["t"] for f in fs]
                v["src"] = list(dict.fromkeys(i for f in fs for i in f["src"]))
    info = run_passes(x, sid)
    print(report(sid, x, info))
    if out:
        Path(out).write_text(json.dumps(x, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  → {out}")
    return x


def main():
    a = sys.argv[1:]
    if "--dump" in a:
        n = int(a[a.index("--n") + 1]) if "--n" in a else 1
        only = set(a[a.index("--only") + 1].split(",")) if "--only" in a else None
        dump(a[a.index("--dump") + 1], n, only)
    elif "--passes" in a:
        sid = a[a.index("--passes") + 1]
        doc = load(OUT, {}) or {}
        x = (doc.get("items") or {}).get(sid)
        if not x:
            sys.exit(f"{sid} 의 딥리서치가 아직 없어요.")
        info = run_passes(x, sid)
        print(report(sid, x, info))
        if "--write" in a:
            save(doc)
            print("  → docs/watch_research.json 에 썼어요")
    elif "--dryrun" in a:
        dryrun(a[a.index("--dryrun") + 1], a[a.index("--out") + 1] if "--out" in a else None)
    elif "--check" in a:
        doc = load(OUT, {}) or {}
        probs, warns = check(doc), warnings(doc, load(D / "filings.json", {}))
        probs += guard_open(baseline(), doc)
        print("\n".join(probs) if probs else "watch_research.json 문제 없음")
        if warns:
            print(f"\n경고 {len(warns)}개 (점검 실패는 아니지만 고치는 게 좋아요):")
            print("\n".join("  · " + w for w in warns))
        if "--report" in a:
            print("\n요약 리포트")
            for sid, x in (doc.get("items") or {}).items():
                print(report(sid, x))
        sys.exit(1 if probs else 0)
    elif "--request" in a:
        # 보드 '📝 초안 요청'(research_req.yml): WRS_REQ='{"id":"340570","name":"티앤엘"}' → settings.queue 에만 넣어요 (덤프·초안은 예약 정리가)
        try:
            r = json.loads(os.environ.get("WRS_REQ") or "{}")
        except ValueError:
            sys.exit("요청 JSON 을 못 읽었어요")
        sid = str(r.get("id") or "").strip()
        if not re.fullmatch(r"[0-9A-Z][0-9A-Z.\-]{0,11}", sid):
            sys.exit(f"잘못된 종목 코드: {sid!r}")
        doc = load(OUT, {}) or {}
        st = doc.setdefault("settings", {"auto_new": False, "queue": []})
        q = st.setdefault("queue", [])
        if sid in (doc.get("items") or {}):
            print(f"{sid} 는 이미 딥리서치가 있어요 (대기열에 안 넣음)")
        elif sid in q:
            print(f"{sid} 는 이미 요청돼 있어요")
        else:
            q.append(sid)
            st.setdefault("requested", {})[sid] = {"name": re.sub(r"[<>\"'\\]", "", str(r.get("name") or ""))[:40], "d": datetime.now(KST).strftime("%Y-%m-%d"), "by": "보드 초안 요청"}
            OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"{sid} 초안 요청을 대기열에 넣었어요 (다음 딥리서치 정리 때 만들어요)")
    elif "--new" in a:
        # 새 종목 딥리서치 초안: 사람이 종목 코드를 지정할 때만. queue 에 넣고 그 종목만 덤프
        sid = a[a.index("--new") + 1]
        W = load(D / "watch.json", {}) or {}
        if not any(it.get("id") == sid and it.get("status") == "current" for it in W.get("items", [])) and sid not in universe():
            sys.exit(f"{sid} 는 감시 목록에도, 🔎 종목 발굴·🌱 투자검토·회사 프로필에도 없어요. 보드에서 먼저 넣고 수집 뒤 다시 돌려 주세요.")
        doc = load(OUT, {}) or {}
        st = doc.setdefault("settings", {"auto_new": False, "queue": []})
        if sid not in st.setdefault("queue", []) and sid not in (doc.get("items") or {}):
            st["queue"].append(sid)
            OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        dump(a[a.index("--out") + 1] if "--out" in a else "/tmp/wrs_new.json", 1, {sid})
    elif "--open" in a:
        doc = load(OUT, {}) or {}
        W = {it["id"]: it for it in (load(D / "watch.json", {}) or {}).get("items", [])}
        for sid, x in (doc.get("items") or {}).items():
            for q in open_queue(W.get(sid), x):
                if not q["watch_for"]:
                    continue
                st = f"새 원문 {len(q['new_filings'])}건 → 다시 정리" if q["new_filings"] else "새 원문 없음 → 보류 유지"
                print(f"{sid} · {q['topic']} · {q['since']} 이후 [{', '.join(q['watch_for'])}] · {st}")
                for f in q["new_filings"]:
                    print(f"    {f['d']} {f['t']} {f['u'] or ''}")
    elif "--gemini" in a:
        print(gemini_prompt(a[a.index("--gemini") + 1]))
    elif "--merge-gemini" in a:
        i = a.index("--merge-gemini")
        merge_gemini(a[i + 1], a[i + 2])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
