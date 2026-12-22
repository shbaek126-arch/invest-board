"""📈 RSI·OBV 정량 인사이트(collector/techins.py) 단위 테스트 (2026-12-21).

    python3 tests/test_techins.py

- 플래그: HIGH_VOL_EXTREME(저점권 급등·큰 흔들림), DIVERGENCE_WATCH(RSI 다이버전스·OBV 엇갈림·단발 거래 왜곡), LOW_SAMPLE_CAUTION(n<10)
- 표본 경고: n<10 이면 '통계 유의성 부족, 참고 불가' 문구가 꼭 붙는지
- 출력 형식: 항목마다 fact/trap/next 세 줄, 줄마다 짧게
- 음성: 내부 상태 낱말(HIGH_VOL_EXTREME 등) 없음, 소표본 경고·참고용 한계 포함, 0건→영건 (서버 ttsnorm + 화면 normalizeKoreanTTS)
"""
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import techins  # noqa: E402
from ttsnorm import speak  # noqa: E402

TOKENS = ("HIGH_VOL_EXTREME", "DIVERGENCE_WATCH", "LOW_SAMPLE_CAUTION", "PENDING_SOURCE", "ESTIMATE", "aggregator_api")
fails = []


def check(name, ok, extra=""):
    print(("✓ " if ok else "✗ ") + name + (f"  ({extra})" if extra and not ok else ""))
    if not ok:
        fails.append(name)


def mk(prices, vols=None, start=(2025, 1, 1)):
    rows = []
    for i, p in enumerate(prices):
        d = f"2025-{1 + i // 28 % 12:02d}-{1 + i % 28:02d}" if i < 336 else f"2026-{1 + (i - 336) // 28 % 12:02d}-{1 + (i - 336) % 28:02d}"
        v = vols[i] if vols else 1000
        rows.append([d, round(p, 4), v, round(p * 1.01, 4), round(p * 0.99, 4)])
    return rows


# 1) 잔잔한 사인파: 과매도 진입이 적어 LOW_SAMPLE_CAUTION, 음성에 소표본 경고
calm = [100 + 3 * math.sin(i / 9) for i in range(300)]
t = techins.analyze(mk(calm), "kr", 50, "https://example.com")
check("결과가 나온다", t is not None)
check("LOW_SAMPLE_CAUTION (n<10)", "LOW_SAMPLE_CAUTION" in t["flags"] and t["badges"]["sample"]["n"] < 10)
rsi_item = t["items"][1]
check("소표본이면 '통계 유의성 부족, 참고 불가' 문구", "통계 유의성 부족" in rsi_item["trap"] and "참고 불가" in rsi_item["trap"], rsi_item["trap"])
check("항목은 fact/trap/next 세 줄", all(set(x) >= {"k", "fact", "trap", "next"} for x in t["items"]))
check("줄마다 짧게(160자 이하)", all(len(x[k]) <= 160 for x in t["items"] for k in ("fact", "trap", "next")),
      max((len(x[k]), x[k]) for x in t["items"] for k in ("fact", "trap", "next"))[1])
check("근거 네 칸(as_of·max_age·source_tier·source_url)", all(t.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))
check("음성 문장에 내부 상태 낱말 없음", not any(tok in s for s in t["tts"] for tok in TOKENS), str(t["tts"]))
check("음성에 소표본 경고", any("사례" in s and "참고용" in s for s in t["tts"]), str(t["tts"]))
check("음성에 참고용 한계", any("참고용" in s for s in t["tts"]))
check("매수·매도 추천·목표가 낱말 없음", not any(w in json.dumps(t, ensure_ascii=False) for w in ("매수 추천", "매도 추천", "목표가", "사세요", "파세요")))

# 2) 저점권(1년 하단)에서 20일 급등 + 큰 흔들림 → HIGH_VOL_EXTREME 가 평탄한 요약보다 먼저
down = [200 - i * 0.5 for i in range(260)]
jump = [down[-1] * (1 + 0.02 * k + (0.06 if k % 2 else -0.05)) for k in range(1, 21)]
t2 = techins.analyze(mk(down + jump), "kr", 20, "u")
check("HIGH_VOL_EXTREME (저점권 급등)", "HIGH_VOL_EXTREME" in t2["flags"], f"{t2['flags']} {t2['vol']} ret20={t2['ret20']}")
check("HIGH_VOL_EXTREME 이유에 20일 수익률·흔들림", "20일" in t2["flag_why"].get("HIGH_VOL_EXTREME", "") and "흔들림" in t2["flag_why"].get("HIGH_VOL_EXTREME", ""))
check("음성에선 '변동성 극단'으로 풀어 말함", any("변동성 극단" in s for s in t2["tts"]))

# 3) 가격은 더 높은 고점, RSI 고점은 낮아짐 → DIVERGENCE_WATCH
base = [100 + i * 0.05 for i in range(220)]
p = base[:]
p += [p[-1] + 6 * k for k in range(1, 6)]           # 가파르게 올라 첫 고점 (RSI 높음)
p += [p[-1] - 2 * k for k in range(1, 8)]           # 되돌림
p += [p[-1] + 1.3 * k for k in range(1, 12)]        # 천천히 더 높은 고점 (RSI 낮음)
p += [p[-1] - 1.0, p[-1] - 1.5, p[-1] - 2.0, p[-1] - 2.6]
t3 = techins.analyze(mk(p), "us", 90, "u")
check("RSI 약세 다이버전스 감지", t3["div"] is not None and t3["div"]["kind"] == "bear", str(t3["div"]))
check("DIVERGENCE_WATCH 플래그", "DIVERGENCE_WATCH" in t3["flags"])

# 4) 하루 큰 거래량 상승이 20일 순유입을 다 만든 경우 → 단발 거래 왜곡
pr = [100 + 0.2 * math.sin(i) for i in range(260)]
vol = [1000] * 260
for k in range(20):
    if k == 10:
        pr.append(pr[-1] * 1.07); vol.append(15000)          # 스파이크 하루
    elif k % 2:
        pr.append(pr[-1] * 0.995); vol.append(1200)          # 내린 날 거래가 조금 더 많음
    else:
        pr.append(pr[-1] * 1.004); vol.append(800)
t4 = techins.analyze(mk(pr, vol), "kr", 50, "u")
check("상위 1~2일 빼면 OBV 방향 바뀜(flip)", t4["obv"]["spike"] == "flip", str(t4["obv"]))
check("거래량 상위 2일 비중 계산", t4["obv"]["top2_share"] is not None and t4["obv"]["top2_share"] > 25)

# 4-2) 4국면 판정 + 확인 트리거 + 음성 순서
P4 = ("trend", "shake", "trap", "event")
check("판정은 4국면 중 하나", all(x["read"]["k"] in P4 for x in (t, t2, t3, t4)), str([x["read"]["k"] for x in (t, t2, t3, t4)]))
check("약세 다이버전스 → 상승 함정·분산", t3["read"]["k"] == "trap", str(t3["read"]))
check("스파이크 반전(가격 상승 중) → 상승 함정·분산", t4["read"]["k"] == "trap" and "빼면" in t4["read"]["line"], str(t4["read"]))
check("확인 트리거 한 줄(매매 낱말 없음)", all(x["trigger"]["line"] and "매수" not in x["trigger"]["line"] and "매도" not in x["trigger"]["line"] for x in (t, t2, t3, t4)))
tt = t4["tts"]
check("음성은 실전 해석 3문장만: 국면·위치 → 수급 질·스파이크 → 확인 트리거", len(tt) == 3 and "상승 함정" in tt[0].split(".")[0] and "빼면" in tt[1] and tt[2].startswith("확인 트리거는"), str(tt))
check("음성 끝에 참고용 한계", "참고용" in tt[-1])
check("화면 실전 해석도 3칸(국면·위치/수급 질/확인 트리거)", [b["title"] for b in t4["brief"]] == ["국면·위치", "수급 질", "확인 트리거"])
check("음성에 용어 설명(…란, 뜻)이 없음", all(x["tts"] and not any(("이란" in l or "RSI란" in l or "OBV란" in l) for l in x["tts"]) for x in (t, t2, t3, t4)))
check("음성 날짜는 '12월 8일'꼴(슬래시 없음)", not any("/" in l for x in (t, t2, t3, t4) for l in x["tts"]))

# 이벤트 드리븐: 최근 중요 공시가 있으면 차트보다 원문 확인 먼저
cat = {"key": [{"d": "2026-12-18", "t": "단일판매ㆍ공급계약체결", "u": "https://dart.fss.or.kr/x", "lv": 1}], "bad": 0}
te = techins.analyze(mk(calm), "kr", 50, "u", False, cat)
check("중요 공시 → 이벤트 드리븐", te["read"]["k"] == "event", str(te["read"]))
check("이벤트 트리거는 공시 원문 확인", te["trigger"]["line"].startswith("공시 원문 확인"), te["trigger"]["line"])
surge = mk(calm[:-1] + [calm[-1]], [1000] * 299 + [5000])
check("거래대금 3배 이상 급등 → 이벤트 드리븐", techins.analyze(surge, "kr", 50, "u")["read"]["k"] == "event")

# 개미털기·흔들기: 상승 추세 중 급락·장중 이탈 뒤 회복, OBV 저점 방어, 악재 없음
up = [100 + i * 0.3 for i in range(260)]
dip = [up[-1] * x for x in (0.97, 0.93, 0.90, 0.89, 0.92, 0.94, 0.95, 0.96, 0.97, 0.975)]
sv = [1000] * 260 + [600, 700, 800, 600, 1500, 1600, 1700, 1500, 1400, 1300]
ts = techins.analyze(mk(up + dip, sv), "kr", 80, "u", False, {"key": [], "bad": 0})
check("급락 뒤 회복·OBV 방어·악재 없음 → 개미털기·흔들기", ts["read"]["k"] == "shake", str(ts["read"]))
tb = techins.analyze(mk(up + dip, sv), "kr", 80, "u", False, {"key": [], "bad": 2})
check("같은 모양이라도 악재가 있으면 개미털기 아님", tb["read"]["k"] != "shake", str(tb["read"]))

# 추세 동행·매집: 20·60일선 위 상승 + OBV 같은 방향 + 스파이크 없음
tr_rows = mk([100 + i * 0.4 + (0.6 if i % 2 else -0.5) for i in range(280)], [2000 if i % 2 else 1000 for i in range(280)])
tq = techins.analyze(tr_rows, "kr", 70, "u", False, {"key": [], "bad": 0})
check("상승 추세 + OBV 동행 → 추세 동행·매집", tq["read"]["k"] == "trend", str(tq["read"]))

# 거래 공백은 국면이 아니라 신뢰도 표시 + 트리거 맨 앞 + 음성 경고
thin_rows = mk([100 + 0.1 * math.sin(i) for i in range(200)], [1000] * 199 + [50])
th = techins.analyze(thin_rows, "kr", 50, "u")
check("거래 공백 → thin 표시", th["read"]["thin"] and th["read"]["k"] in P4 + ("thin",))
check("거래 공백이면 핵심 리스크나 확인 조건에 유동성", th["risk"]["k"] == "thin" or "거래대금 1.0배" in th["trigger"]["line"], str(th["risk"]))
check("거래 공백 음성 경고", any("유동성 공백" in x or "믿기 어려워요" in x for x in th["tts"]))
check("장중(partial)이면 마지막 날 거래대금은 빼고 봄", not techins.analyze(thin_rows, "kr", 50, "u", partial=True)["read"]["thin"])

# 2차 고도화: 저유동성 하향 · 레짐 충돌 · 스파이크 방향
lo_rows = mk([100 + i * 0.4 + (0.6 if i % 2 else -0.5) for i in range(279)] + [100 + 279 * 0.4 + 0.6], [2000 if i % 2 else 1000 for i in range(279)] + [150])
tl = techins.analyze(lo_rows, "kr", 70, "u", False, {"key": [], "bad": 0}, "상승 추세")
check("저유동성(RVOL<0.5)이면 '추세 동행'을 '유동성 공백'으로 하향", tl["read"]["k"] == "thin" and "유동성 공백" in tl["read"]["label"], str(tl["read"]))
check("저유동성 플래그 + 확인 조건은 거래대금 1.0배 회복", "LOW_LIQUIDITY" in tl["flags"] and "거래대금 1.0배" in tl["trigger"]["line"], tl["trigger"]["line"])
check("저유동성 경고가 음성에 남음", any("유동성 공백" in x for x in tl["tts"]), str(tl["tts"]))
tr2 = techins.analyze(lo_rows[:-1], "kr", 70, "u", False, {"key": [], "bad": 0}, "상승 추세")
check("거래가 정상이면 같은 모양은 추세 동행 유지", tr2["read"]["k"] == "trend", str(tr2["read"]))

# 레짐 충돌: 배지는 '하락 쪽 기울기'인데 20일 급반등
rb = [200 - i * 0.4 for i in range(260)] + [96 * (1.02 ** k) for k in range(1, 21)]
tg = techins.analyze(mk(rb), "kr", 30, "u", False, {"key": [], "bad": 0}, "하락 쪽 기울기")
check("하락 배지 + 20일 급반등 → 레짐 충돌", tg["regime"] is not None and "REGIME_CONFLICT" in tg["flags"], str(tg.get("regime")))
check("레짐 충돌이 핵심 리스크 1순위", tg["risk"]["k"] == "regime", str(tg["risk"]))
check("레짐 충돌 경고가 음성에 남음(토큰 없이)", any("레짐 충돌" in x for x in tg["tts"]) and not any("REGIME_CONFLICT" in x for x in tg["tts"]))
tn = techins.analyze(tr_rows, "kr", 70, "u", False, {"key": [], "bad": 0}, "상승 추세")
check("배지와 방향이 맞으면 레짐 충돌 없음", tn["regime"] is None)

# 스파이크 방향: 상위 거래량 날의 등락·장대봉 여부
sd = t4["spike_days"]
check("스파이크 날 방향·장대봉 요약", bool(sd) and sd[0]["ret"] > 5 and sd[0]["kind"] == "장대양봉", str(sd))
check("장대양봉 스파이크면 확인 조건은 그날 저가 유지", "장대양봉 저가" in t4["trigger"]["line"], t4["trigger"]["line"])
check("핵심 리스크는 1개, 확인 조건도 1개", isinstance(t4["risk"], dict) and " · " not in t4["trigger"]["line"])

# 3차: 얇은 거래 단서(RVOL 0.5~1.0), 스파이크 성격(등락·거래 배수·매집/반전), 핵심 체크 슬롯, 라벨 사전
mid_rows = lo_rows[:-1] + [lo_rows[-1][:2] + [1050] + list(lo_rows[-1][3:])]
tm = techins.analyze(mid_rows, "kr", 70, "u", False, {"key": [], "bad": 0}, "상승 추세")
check("RVOL<1.0 동행은 라벨 유지 + '얇은 거래 속 동행(확인 필요)' 단서", tm["read"]["k"] == "trend" and "얇은 거래 속 동행(확인 필요)" in (tm["read"].get("caveat") or ""), f"{tm['read']['k']} {tm['tv_ratio']} {tm['read'].get('caveat')}")
check("얇은 거래 단서가 음성에 들어감", any("얇은 거래" in x for x in tm["tts"]))
check("RVOL≥1.0 동행엔 단서 없음", not tr2["read"].get("caveat") or tr2["tv_ratio"] < 1.0, str(tr2["tv_ratio"]))
check("스파이크 날에 거래 배수·성격", sd[0].get("vx") is not None and sd[0]["vx"] >= 1.5 and bool(sd[0].get("char")), str(sd[0]))
up_hold = [["2025-01-01", 100, 1, 101, 99], ["2025-01-02", 110, 5, 110.5, 100], ["2025-01-03", 111, 1, 112, 109]]
check("고가권 마감 양봉·저가 유지 → 매집성", techins.spike_char(up_hold, 1, 10, True, 100, 110.5).startswith("매집성"))
up_rev = up_hold[:2] + [["2025-01-03", 97, 1, 101, 96]]
check("양봉 뒤 저가 이탈 → 반전", techins.spike_char(up_rev, 1, 10, True, 100, 110.5).startswith("반전"))
dn = [["2025-01-01", 100, 1, 101, 99], ["2025-01-02", 88, 5, 99, 87.5], ["2025-01-03", 87, 1, 89, 86]]
check("장대음봉·회복 없음 → 투매성", techins.spike_char(dn, 1, -12, True, 87.5, 99).startswith("투매성"))
check("핵심 체크: 급반등 레짐 충돌 → 중립 상태 표현", tg["check"]["label"] == "단기 급등 후 변동성 확대 구간·거래량 확인 대기", str(tg["check"]))
SRC = "".join((ROOT / f).read_text(encoding="utf-8") for f in ("collector/techins.py", "collector/indicators_guide.py", "docs/index.html"))
check("보드가 쓴 글에 '추격 자제'·'추격 매수'가 없음", not __import__("re").search(r"추격\s*(자제|매수|은 신중)", SRC))
check("핵심 체크: 유동성 공백 → 거래 회복 확인", tl["check"]["k"] == "liquidity", str(tl["check"]))
check("핵심 체크: 깨끗한 동행 → 추세 유지 확인", tr2["check"]["k"] in ("hold", "chase"), str(tr2["check"]))
check("핵심 체크 문구가 리스크·조건 문장과 겹치지 않음", all(x["check"]["label"] not in x["risk"]["line"] + x["trigger"]["line"] for x in (tg, tl, tr2, t4)))
check("핵심 체크가 음성 3번째 문장에 '…이에요/예요'로", "핵심 체크는 거래 회복 확인이에요." in tl["tts"][2], str(tl["tts"]))
html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
gl = html[html.index("const TGLOSS="):html.index("const TGL=")]
need = list(techins.PHASES.values()) + ["유동성 공백(신뢰도 낮음)", "얇은 거래 속 동행", "레짐 충돌", "변동성 극단", "괴리 주의"]
check("라벨 사전이 지금 화면 라벨을 모두 설명", all(f'["{w}"' in gl for w in need), str([w for w in need if f'["{w}"' not in gl]))
tt2 = html[html.index("const TTERMS="):html.index("function wtTerms")]
check("용어 사전에 RVOL·상위 1~2일·1년 범위 위치·레짐 충돌·판정 라벨", all(w in tt2 for w in ("RVOL(상대 거래대금)", "상위 1~2일 제외 민감도·성격", "1년 범위 위치·레짐 충돌", "판정 라벨")))
check("판정 라벨 설명에 옛 이름 4종 대응", all(f"'{w}'" in tt2 for w in ("수급 동행", "스파이크 주의", "괴리 경계", "거래 공백")))
check("RSI란·OBV란 설명 유지", "RSI란</b>" in html and "OBV란</b>" in html)
check("라벨 사전에 옛 이름(수급 동행·스파이크 주의·괴리 경계·거래 공백) 대응", all(w in gl for w in ("수급 동행", "스파이크 주의", "괴리 경계", "거래 공백")))

# 판단 스탠스·무효화 조건·충돌 병기 (2026-12-21)
check("스탠스는 중립 상태 표현 3종 중 하나", all(x["stance"]["label"] in techins.STANCES for x in (t, t2, t3, t4, te, tl, tm, tg)))
check("이벤트 드리븐 → 스탠스 공시 확인 대기 + 음성 원문 우선 경고", te["stance"]["label"] == "공시 확인 대기" and "원문 확인 대기" in te["stance"]["tags"] and any("원문 확인이 먼저" in l for l in te["tts"]), str(te["tts"]))
check("유동성 공백 → 조건 점검 구간 + 유동성 얇음(공시 대기와 따로)", tl["stance"]["label"] == "조건 점검 구간" and tl["stance"]["tags"] == ["유동성 얇음"])
check("상승 함정 → 스탠스 수급 약화 경계", t4["stance"]["label"] == "수급 약화 경계", str(t4["stance"]))
check("RVOL<1.0 동행은 '약한 동행(확인 필요)'으로 격하", tm["read"]["label"] == "약한 동행(확인 필요)" and tm["stage"] == "약한 동행", tm["read"]["label"])
check("무효화 조건은 숫자·기준 포함 1줄", all(x["invalid"]["line"] and "무효" in x["invalid"]["line"] for x in (t, t4, te, tl, tm)))
check("음성에 스탠스·무효화 조건이 빠지지 않음", all(any("판단 스탠스는" in l for l in x["tts"]) and any("무효화 조건은" in l for l in x["tts"]) for x in (t, t2, t3, t4, te, tl, tm, tg)))
check("음성은 여전히 3문장", all(len(x["tts"]) == 3 for x in (t, t4, te, tl, tm)))
mx_up = techins.trend_obv_mix("상승 추세", {"above": False, "run": 4})
mx_dn = techins.trend_obv_mix("하락 쪽 기울기", {"above": True, "run": 18})
check("추세 배지 vs OBV 충돌 사유 한 줄(단기 조정 vs 중기 수급 유지)", mx_dn and mx_dn["line"].startswith("단기 조정 vs 중기 수급 유지") and mx_up and "단기 수급 이탈" in mx_up["line"])
check("배지와 OBV가 같은 방향이면 충돌 사유 없음", techins.trend_obv_mix("상승 추세", {"above": True, "run": 3}) is None)
tt3 = html[html.index("const TTERMS="):html.index("function wtTerms")]
check("용어 사전: 인사이트/국면·위치·이벤트 드리븐·수급 질·확인 트리거·RVOL·상위 1~2일·추세 배지·n=N·스탠스", all(f'["{w}"' in tt3 for w in ("RSI·OBV로 본 인사이트 / 국면·위치", "이벤트 드리븐", "수급 질", "확인 트리거", "RVOL(상대 거래대금)", "상위 1~2일 제외 민감도·성격", "추세 배지", "n=N(참고용)", "판단 스탠스·무효화 조건")))
check("n=N 설명: 표본 수·유의성 낮음·보조 참고", "n=3(참고용)" in tt3 and "유의성" in tt3 and "보조 참고" in tt3)
# 칩 풀이(종목 자료로 생성)·판단 기준 3단계
BAN = ("매수", "매도", "진입", "비중", "추격", "팔", "사세요")
gs = [x["guides"][k] for x in (t, t2, t3, t4, te, tl, tm, tg) for k in ("rsi", "obv")]
check("칩 풀이는 해석·볼 것·스탠스 방향 3칸", all(g["what"] and g["look"] and g["stance"] for g in gs))
check("칩 풀이에 매매 지시 낱말 없음", not any(w in g[f] for g in gs for f in ("what", "look", "stance") for w in BAN), str([g for g in gs if any(w in g["stance"] for w in BAN)][:1]))
check("칩 풀이 스탠스 방향은 중립 상태 표현으로 말함", all(any(w in g["stance"] for w in techins.STANCES) for g in gs))
check("RSI 풀이는 종목 RSI 값마다 달라짐", len({x["guides"]["rsi"]["what"] for x in (t, t2, t3, t4, te, tl, tm, tg)}) >= 2)
r50 = techins.rsi_guide(49, {"event": [{"d": "2026-12-16", "t": "[기재정정] 증권신고서(합병)"}]}, 0.6)
check("RSI 49 + 공시 → 중립·전환 대기, 공시 원문 확인 먼저", "중립" in r50["what"] and "공시 원문" in r50["look"] and r50["stance"].startswith("공시 원문 확인 전엔 판정 보류(공시 확인 대기)"), str(r50))
og = techins.obv_guide({"above": True, "run": 18, "run_avg": 9.2}, 0.6, [{"d": "2026-11-24", "ret": -6.4, "kind": "하락", "char": "하락 뒤 회복(이후 고가 돌파)"}])
check("OBV 위 18일째 → 과거 평균보다 길게, 흔들림 뒤 평균선 사수·RVOL 회복 확인", "18거래일째" in og["what"] and "9.2일" in og["what"] and "11/24" in og["look"] and "1.0배" in og["look"], str(og))
check("판단 기준 3단계 (a) 이벤트 우선 (b) 수급 신뢰도 (c) 스탠스", [s_["title"] for s_ in te["steps"]] == ["이벤트 우선", "수급 신뢰도", "판단 스탠스"] and "원문" in te["steps"][0]["line"])
check("수급 신뢰도: OBV 위라도 RVOL<1.0이면 약한 동행(확인 필요)", "약한 동행(확인 필요)" in tm["steps"][1]["line"], tm["steps"][1]["line"])
check("판단 스탠스 단계에 무효화 조건 포함", all("무효화:" in x["steps"][2]["line"] for x in (t, t4, te, tl, tm)))

# 표본 부족 각주화: 큰 경고 대신 n=4(참고용)
sm = t["badges"]["sample"]
check("표본 부족 표기 n=…(참고용)", sm["label"] == f"n={sm['n']}(참고용)", sm["label"])
check("표본 10건 이상이면 (참고용) 없음", techins.MIN_N == 10 and not sm["ok"])

# 5) 표본 0건이면 음성에 '0건' → 영건, 그리고 화면 정규화도 같게
zero = [s for s in techins.analyze(mk([100 + 0.01 * i for i in range(200)]), "kr", 99, "u")["tts"] if "0건" in s]
check("0건 문장이 있다(사례 없음)", bool(zero), "단조 상승이면 30 아래 사례 0건")
if zero:
    check("서버 정규화: 0건 → 영건", "영건" in speak(zero[0]), speak(zero[0]))
    if shutil.which("node"):
        js = r"""const fs=require("fs"),path=require("path");const root=process.argv[1];const html=fs.readFileSync(path.join(root,"docs/index.html"),"utf8");
const m=html.match(/\/\* TTSNORM-BEGIN[\s\S]*?\/\* TTSNORM-END \*\//);const lex=JSON.parse(fs.readFileSync(path.join(root,"docs/tts_lexicon.json"),"utf8"));
const lines=JSON.parse(fs.readFileSync(0,"utf8"));const run=new Function("lex","lines",m[0]+"\nttsLexSet(lex);return lines.map(l=>normalizeKoreanTTS(l));");
process.stdout.write(JSON.stringify(run(lex,lines)));"""
        r = subprocess.run(["node", "-e", js, str(ROOT)], input=json.dumps(zero), capture_output=True, text=True)
        out = json.loads(r.stdout) if r.returncode == 0 else []
        check("화면 정규화: 0건 → 영건", bool(out) and "영건" in out[0], r.stderr[:200] or str(out))

print(f"\n{len(fails)}개 실패" if fails else "\n모두 통과")
sys.exit(1 if fails else 0)
