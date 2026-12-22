"""공시 정정 묶음·다중 정정 경고 회귀 테스트 (collector/amend.py, 2026-12-21).
알테오젠 2026.12.16 [기재정정] 증권신고서(합병)(제3차 정정)이 보드에 '고위험 정정'으로 잡히는지 확인해요.
원문 견본: tests/fixtures/amend_196170_*.html (DART '정정신고(보고)' 첫 쪽을 줄인 것)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import amend  # noqa: E402

U = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
DISC = [  # watch.json 의 알테오젠 공시 목록(최신순) 중 정정 관련 줄
    {"d": "2026-12-16", "t": "[기재정정] 증권신고서(합병)", "who": "알테오젠", "u": U + "20261216000271"},
    {"d": "2026-12-08", "t": "[첨부정정] 증권신고서(합병)", "who": "알테오젠", "u": U + "20261208000014"},
    {"d": "2026-12-07", "t": "[기재정정] 주요사항보고서(회사합병결정)", "who": "알테오젠", "u": U + "20261207000423"},
    {"d": "2026-12-07", "t": "[기재정정] 증권신고서(합병)", "who": "알테오젠", "u": U + "20261207000414"},
    {"d": "2026-11-20", "t": "[기재정정] 전환주식의전환가액조정", "who": "알테오젠", "u": U + "20261120900596"},
    {"d": "2026-11-20", "t": "전환주식의전환가액조정", "who": "알테오젠", "u": U + "20261120900333"},
    {"d": "2026-11-12", "t": "[기재정정] 주요사항보고서(회사합병결정)", "who": "알테오젠", "u": U + "20261112000210"},
    {"d": "2026-10-28", "t": "정정신고서제출요구 ( 2026.10.19. 제출 증권신고서(합병) )", "who": "금융감독원", "u": U + "20261028100055"},
    {"d": "2026-10-19", "t": "[정정제출요구] [기재정정] 증권신고서(합병)", "who": "알테오젠", "u": U + "20261019000334"},
    {"d": "2026-10-14", "t": "증권신고서(합병)", "who": "알테오젠", "u": U + "20261014000077"},
    {"d": "2026-10-06", "t": "주요사항보고서(회사합병결정)", "who": "알테오젠", "u": U + "20261006000420"},
]
FX = ROOT / "tests" / "fixtures"
fails = []


def check(name, cond):
    print(("ok  " if cond else "FAIL") + " " + name)
    if not cond:
        fails.append(name)


check("base_title 금감원 요구 공시", amend.base_title(DISC[7]["t"]) == "증권신고서(합병)")
check("base_title 여러 꼬리표", amend.base_title(DISC[8]["t"]) == "증권신고서(합병)")

# 1) 제목만(원문 못 읽음)
R = amend.chains(DISC)
a = R[0]["am"]
check("12-16 기재정정 3차", a["amendment_round"] == 3)
check("12-16 다중 정정 경고", a["multi_amend_warning"] is True)
check("12-16 정정요구 이력(10-28 금감원)", a["correction_demand"] is True and any(d["d"] == "2026-10-28" for d in a["demands"]))
check("원문 못 읽으면 빨간 글씨 None(원문 확인 필요)", a["red_bold"] is None and a["resolved"] is False)
check("출처 칸 4개", all(a.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))
check("첨부정정은 차수에 안 셈", R[1]["am"]["amendment_round"] is None and R[1]["am"]["attach_round"] == 1)
check("전환가액조정 1차는 경고 아님", R[4]["am"]["multi_amend_warning"] is False)
check("원래 목록은 그대로", "am" not in DISC[0])
AL = amend.alerts(R, "2026-09-22")
check("경고 목록: 증권신고서 3차 + 주요사항보고서 2차", [(x["base"], x["round"]) for x in AL] == [("증권신고서(합병)", 3), ("주요사항보고서(회사합병결정)", 2)])

# 2) 원문 읽음
p16 = amend.parse_amend((FX / "amend_196170_20261216.html").read_text(encoding="utf-8"))
p07 = amend.parse_amend((FX / "amend_196170_20261207.html").read_text(encoding="utf-8"))
check("원문 연혁: 3차·최초 2026-10-14", p16["round"] == 3 and p16["original_date"] == "2026-10-14")
check("12-16 굵은 빨간색 추가 기재", p16["red_bold"] is True and p16["round_color"] == "굵은 빨간색")
check("12-07 은 굵은 초록색 → 빨강 아님", p07["red_bold"] is False and p07["round_color"] == "굵은 초록색")
check("12-07 정정요구 관련 항목 2개", sum(1 for c in p07["changes"] if c["demand"] == "예") == 2)
check("정정 전→후 글 읽기", any("11월 12일" in c["after"] for c in p07["changes"]))
check("빈 원문은 parsed False", amend.parse_amend("")["parsed"] is False)
R2 = amend.chains(DISC, {"20261216000271": p16, "20261207000414": p07})
check("원문 붙으면 resolved True", R2[0]["am"]["resolved"] is True and R2[0]["am"]["red_bold"] is True)
check("12-07 정정요구 항목 수", R2[3]["am"]["demand_items"] == 2)

# 3) 등급·정정 주체·각주·핵심투자위험 (2026-12-22)
G = amend.grade_of
check("금감원 요구 이력 → 고위험", G(True, False, [])[0] == "high")
CO = lambda item, bf, af, why="": amend.core({"changes": [{"section": "", "item": item, "why": why, "before": bf, "after": af}]})  # noqa: E731
UJ = "유상증자결정(종속회사의주요경영사항)"
check("납입일만 바뀐 종속회사 유상증자 → 주의", G(False, True, CO("9. 납입일", "2026-11-30", "2026-12-31"), UJ)[0] == "caution" and "31일 늦춤" in G(False, True, CO("9. 납입일", "2026-11-30", "2026-12-31"), UJ)[1])
check("납입일과 배당기산일·교부예정일도 주의", G(False, True, CO("납입일", "2026-11-30", "2026-12-31") + CO("신주의 배당기산일", "2026-11-30", "2026-12-31"), UJ)[0] == "caution")
check("납입일만 바뀌었어도 금감원 요구면 고위험", G(True, True, CO("납입일", "2026-11-30", "2026-12-31"), UJ)[0] == "high")
check("발행가액·합병비율·모집규모 변경 → 고위험", all(G(False, True, CO(i, "1", "2"), "주요사항보고서(유상증자결정)")[0] == "high" for i in ("6. 신주 발행가액", "3. 합병비율", "1. 신주의 종류와 수")))
check("일정이 늦춰지면 고위험, 당겨지면 주의", (G(False, True, CO("합병기일", "2026-12-01", "2027-01-05"), "주요사항보고서(회사합병결정)")[0], G(False, True, CO("합병기일", "2027-01-05", "2026-12-01"), "주요사항보고서(회사합병결정)")[0]) == ("high", "caution"))
check("일정이 바뀌었는데 날짜를 못 읽으면 내용 확인 전", G(False, True, CO("합병일정", "(주1)", "(주1)"), "주요사항보고서(회사합병결정)")[0] == "unknown")
NEST = """<BODY><TABLE><TR><TD>항 목</TD><TD>정정사유</TD><TD>정 정 전</TD><TD>정 정 후</TD></TR><TR><TD>6. 신주 발행가액</TD><TD>최종 발행가액 확정</TD><TD><TABLE><TR><TD>확정발행가</TD><TD>보통주식 (원)</TD><TD>-</TD></TR><TR><TD>예정발행가</TD><TD>보통주식 (원)</TD><TD>89,500</TD></TR></TABLE></TD>
<TD><TABLE><TR><TD>확정발행가</TD><TD>보통주식 (원)</TD><TD>%s</TD></TR><TR><TD>예정발행가</TD><TD>보통주식 (원)</TD><TD>-</TD></TR></TABLE></TD></TR></TABLE></BODY>"""
n1, n2 = amend.parse_amend(NEST % "89,500"), amend.parse_amend(NEST % "71,000")
check("칸 안의 표도 정정 전후를 바로 읽음", len(n2["changes"]) == 1 and "89,500" in n2["changes"][0]["before"] and "71,000" in n2["changes"][0]["after"])
check("예정가 그대로 확정이면 발행가액 변경이 아님, 다르면 고위험", (amend.core(n1), G(False, True, amend.core(n2), "주요사항보고서(유상증자결정)")[0]) == ([], "high"))
YD = CO("양도예정일자", "2026-09-30", "-", "영업양도 계약 해지")
check("큰 거래의 해지·철회·중단은 고위험, 큰 결정이 아닌 서류는 주의", [G(False, True, YD, b)[0] for b in ("영업양도결정", "금전대여결정")] == ["high", "caution"] and "거래 해지·철회·중단" in G(False, True, YD, "영업양도결정")[1])
check("청약 철회 절차·주식 소각은 거래 해지가 아님", [x["k"] for w in ("청약 철회 기간 정정", "자기주식 취소에 따른 정정") for x in CO("자금조달의 목적", "1", "2", w)] == [])
check("납입일이 365일 이상 늦춰지면 고위험, 364일은 주의", [G(False, True, CO("납입일", "2026-12-31", a), UJ)[0] for a in ("2027-12-31", "2027-12-30", "2028-12-31")] == ["high", "caution", "high"])
check("시설투자 종료일 456일 지연은 고위험, 금전대여 기간 연장은 주의", [G(False, True, CO("투자기간 - 종료일", "2026-10-01", "2027-12-31"), b)[0] for b in ("신규시설투자등", "금전대여결정(자회사의주요경영사항)")] == ["high", "caution"])
check("1년 이상 지연은 이유에 날짜 수까지", "1년 이상 지연(납입일 731일 늦춤)" in G(False, True, CO("납입일", "2026-12-31", "2028-12-31"), UJ)[1])
check("자금 용도·처분금액처럼 기준에 없는 항목은 주의", G(False, True, CO("자금조달의 목적", "1", "2") + CO("처분예정금액(원)", "1", "2"), "주요사항보고서(자기주식처분결정)")[0] == "caution")
check("서식·기재 보완만 → 주의", G(False, True, [])[0] == "caution")
check("본문을 못 읽으면 주의로 낮추지 않음", G(False, False, [])[0] == "unknown")
ch = lambda item, why: {"changes": [{"section": "", "item": item, "why": why, "before": "가", "after": "나"}]}  # noqa: E731
check("오탈자 사유는 조건 변경이 아님", amend.core(ch("발행가액", "단순 오탈자 정정")) == [])
check("가액 변경은 조건 변경", len(amend.core(ch("발행가액", "가액 확정"))) == 1)
NOTE = """<BODY><TABLE><TR><TD>제출일자</TD><TD>문서명</TD><TD>비고</TD></TR><TR><TD>2025년 09월 30일</TD><TD>증권신고서(지분증권)</TD><TD>최초 제출</TD></TR><TR><TD>2025년 11월 06일</TD><TD>금융감독원 정정신고서 제출 요구</TD><TD>2차</TD></TR><TR><TD>2025년 11월 11일</TD><TD>[정정]증권신고서(지분증권)</TD><TD>3차 정정(굵은 빨간색)</TD></TR></TABLE>
<TABLE><TR><TD>항 목</TD><TD>정정요구ㆍ명령관련 여부</TD><TD>정정사유</TD><TD>정 정 전</TD><TD>정 정 후</TD></TR><TR><TD>1. 공모개요</TD><TD>아니오</TD><TD>기재사항 정정</TD><TD>(주1) 정정 전</TD><TD>(주1) 정정 후</TD></TR></TABLE>
<P>(주1) 정정 전</P><TABLE><TR><TD>청약기일</TD><TD>2025.11.24</TD></TR><TR><TD>수량</TD><TD>100</TD></TR></TABLE><P>(주1) 정정 후</P><TABLE><TR><TD>청약기일</TD><TD>2025.12.09</TD></TR><TR><TD>수량</TD><TD>100</TD></TR></TABLE></BODY>"""
pn = amend.parse_amend(NOTE)
nt = pn["notes"]["1"]
check("각주 본문에서 바뀐 줄만", "11.24" in nt["del"][0] and "12.09" in nt["add"][0] and (nt["n_del"], nt["n_add"]) == (1, 1))
check("각주를 읽었으면 원문 미확인에서 빠짐", not any("각주" in x for x in amend.unread("증권신고서(지분증권)", pn)))
check("금감원 요구 바로 뒤 정정 → 당국 요구", amend.initiator(pn, False) == "당국 요구")
check("근거가 없으면 주체 미확인", amend.initiator({}, False) == "미확인")
check("금감원 요구 줄은 차수에 안 셈", len([h for h in pn["history"] if h.get("fss")]) == 1)
check("바로 앞 서류 참조", R2[0]["am"]["prev"]["u"].endswith("20261208000014") or R2[0]["am"]["prev"]["u"].endswith("20261207000414"))
check("음성에 등급 이름", "고위험" in " ".join(amend.voice(amend.alerts(R2, "2026-09-22"), None)))

# 4) 전체 종목 집계: 빠지는 종목이 없고 못 받은 곳은 보류·미확인
import amend_all as AA  # noqa: E402
from datetime import datetime  # noqa: E402

now = datetime(2026, 12, 22, 9, 0, tzinfo=AA.KST)
rows = AA.related([dict(x, who=x["who"]) for x in DISC])
cache = {"kr": {"196170": {"ok": "2026-12-22T08:00+09:00", "n": 40, "from": "2025-11-17", "rows": rows, "am": {"20261216000271": p16}},
                "000001": {"ok": "2026-12-21T08:00+09:00", "err": "수집 오류(Timeout)", "n": 3, "rows": []},
                "000003": {"ok": "2026-12-22T08:00+09:00", "n": 5, "rows": [{"d": "2026-03-02", "t": "[기재정정] 사업보고서 (2025.12)", "who": "다", "u": U + "20260302000001"}]}},
         "us": {"PLUG": {"ok": "2026-12-22T08:00+09:00", "n": 9, "rows": []}}}
D = AA.build({"196170": "알테오젠", "000001": "가", "000002": "나", "000003": "다"}, {"PLUG": "플러그 파워"}, {"xrp": "XRP"}, {}, cache, now)
S, I = D["summary"], D["items"]
check("등록한 종목 수 = 나온 종목 수", S["all"] == 6 and S["ok"] + S["hold"] + S["unknown"] + S["na"] == 6)
check("못 받은 종목: 지난 값 있으면 보류, 없으면 미확인", (I["000001"]["status"], I["000002"]["status"]) == ("보류", "미확인") and D["pending"] == ["000001", "000002"])
check("코인은 대상 아님", I["xrp"]["status"] == "대상 아님")
check("알테오젠 고위험·기간 외 정정 건수", I["196170"]["grade"] == "high" and I["000003"]["n_out"] == 1 and S["out"] == 1)
check("종목마다 필수 칸", all(k in x for x in I.values() for k in AA.SCHEMA))

# 5) 거래소 양식·여러 계약 (2026-12-22 시험 수집에서 찾은 것)
KX = """<html><body><span>정정신고(보고)</span><table><tr><td>정정일자</td><td>2026-11-20</td></tr></table><table><tr><td>1. 정정관련 공시서류</td><td colspan="2">단일판매ㆍ공급계약체결</td></tr>
<tr><td>2. 정정관련 공시서류제출일</td><td colspan="2">2026-04-14</td></tr><tr><td>3. 정정사유</td><td colspan="2">유보기한 종료에 따른 계약금액 공개</td></tr><tr><td colspan="3">4. 정정사항</td></tr>
<tr><td>정정항목</td><td>정정전</td><td>정정후</td></tr><tr><td>2. 계약내역 - 확정 계약금액</td><td>-</td><td>45,092,340,000</td></tr></table></body></html>"""
pk = amend.parse_amend(KX)
check("거래소 양식 정정 읽기", pk["parsed"] and pk["original_date"] == "2026-04-14" and pk["changes"][0]["after"] == "45,092,340,000" and "유보기한" in pk["changes"][0]["why"])
CT = [{"d": f"2026-1{i % 3}-0{i + 1}", "t": "[기재정정] 단일판매ㆍ공급계약체결", "who": "가", "u": U + f"2026120000000{i}"} for i in range(4)]
rk = amend.chains(sorted(CT, key=lambda x: x["d"], reverse=True))
check("여러 계약의 정정을 한 서류의 차수로 세지 않음", all(x["am"]["amendment_round"] is None and x["am"]["round_note"] for x in rk) and amend.alerts(rk, "2026-01-01") == [])
check("스톡옵션 신고 숫자 변경은 고위험 아님", G(False, True, CO("부여주식 발행금액", "1", "2"), "주식매수선택권부여에관한신고")[0] == "caution")
check("정기보고서도 금감원 요구면 고위험", G(True, True, [], "반기보고서")[0] == "high")

# 6) 같은 제목의 공급계약을 계약별로 (2026-12-22, HD현대마린엔진 2026-09-18 공시 양식을 줄인 것)
def KD(signed, party, name, amt, item="계약기간 종료일", bf="2026-09-26", af="2026-11-15", why="계약기간 종료일 변경"):
    return f"""<html><body><span>정정신고(보고)</span><table><tr><td>2. 정정관련 공시서류제출일</td><td colspan="2">2024-05-10</td></tr><tr><td>3. 정정사유</td><td colspan="2">{why}</td></tr><tr><td>정정항목</td><td>정정전</td><td>정정후</td></tr>
<tr><td>{item}</td><td>{bf}</td><td>{af}</td></tr></table><table><tr><td>- 체결계약명</td><td colspan="2">{name}</td></tr><tr><td rowspan="2">2. 계약내역</td><td>계약금액(원)</td><td>{amt}</td></tr><tr><td>최근매출액(원)</td><td>179,328,152,621</td></tr>
<tr><td>3. 계약상대</td><td colspan="2">{party}</td></tr><tr><td>- 회사와의 관계</td><td colspan="2">-</td></tr><tr><td rowspan="2">5. 계약기간</td><td>시작일</td><td>2023-11-22</td></tr><tr><td>종료일</td><td>{af}</td></tr><tr><td>7. 계약(수주)일자</td><td colspan="2">{signed}</td></tr></table></body></html>"""


def PD(h):
    return {**amend.parse_amend(h), "deal": amend.parse_deal(h), "v": amend.PARSE_VER}


k1 = PD(KD("2023-11-22", "Taizhou Sanfu", "선박엔진 공급계약", "34,407,344,000"))
check("계약 구분 값 읽기, 계약번호는 지어내지 않음", (k1["deal"]["party"], k1["deal"]["amount"], k1["deal"]["signed"], k1["deal"]["end"], k1["deal"]["contract_no"]) == ("Taizhou Sanfu", 34407344000, "2023-11-22", "2026-11-15", None))
DR = [{"d": f"2026-1{i}-05", "t": "[기재정정] 단일판매ㆍ공급계약체결", "who": "가", "u": U + f"2026{i}0000000{i}0"} for i in (2, 1, 0)]
rc = [amend._rcp(x["u"]) for x in DR]
PM = {rc[2]: k1, rc[1]: PD(KD("2025-03-02", "나조선", "선박엔진 공급계약", "9,000,000,000", "3. 계약상대", "가조선", "나조선", "지위 승계")),
      rc[0]: PD(KD("2023-11-22", "Taizhou Sanfu", "선박엔진 공급계약", "30,000,000,000", "계약금액(원)", "34,407,344,000", "30,000,000,000", "계약금액 감액"))}
dg = amend.deals(DR, PM)
check("제목이 같아도 계약별로 묶음: 계약 2개, 같은 계약은 정정 2번", [(g["party"], g["n"]) for g in dg] == [("Taizhou Sanfu", 2), ("나조선", 1)])
check("상대방·금액·기간 변경을 놓치지 않음", [c["k"] for c in dg[0]["changes"]] == ["금액", "계약기간"] and dg[0]["changes"][1]["days"] == 50 and [c["k"] for c in dg[1]["changes"]] == ["상대방"])
PM[rc[0]] = PD(KD("2023-11-22", "Taizhou Sanfu", "선박엔진 공급계약", "30,000,000,000", "계약금액(원)", "50,000,000,000", "30,000,000,000", "계약금액 감액"))
PE = {**k1, "changes": [{"item": "5. 계약기간 종료일", "why": "계약 종료일 변경", "before": "2026-09-26", "after": "2026-11-15"}]}
check("'종료일 변경'은 계약 종료가 아님, '계약종료'는 종료", [c["k"] for c in amend.deal_changes(PE)] == ["계약기간"] and amend.deal_changes({"changes": [{**PE["changes"][0], "why": "계약종료"}]})[0]["k"] == "해지·종료")
check("신주 상장예정일만 바뀐 유상증자는 주의", G(False, True, CO("Ⅰ. 유상증자 / - 16. 신주의 상장예정일", "2026-11-03", "2026-11-04"), "주요사항보고서(유무상증자결정)")[0] == "caution")
check("금액이 이어지지 않으면 묶지 않고 따로", len(amend.deals(DR, PM)) == 3)
check("본문을 못 읽은 계약도 빼지 않고 원문 미확인", len(amend.deals(DR, {})) == 3 and not any(g["resolved"] for g in amend.deals(DR, {})))
check("음성에 바뀐 계약 내용", "금액" in amend.voice([], None, dg)[0] and "Taizhou" in amend.voice([], None, dg)[0])
check("미국은 본문 미열람으로 표시", I["PLUG"]["body"].startswith("본문 미열람") and I["PLUG"]["resolved"] is False)
import cryptoobs as CB  # noqa: E402

check("가상자산 연결 순서 셋, 수집 전에는 미연결·0건", [p["name"] for p in CB.status({})["pipeline"]] == ["공식 발행사·재단 자료", "규제기관·거래소 공지", "현물 집계"] and CB.status({})["collector"] == "미연결" and CB.status({})["n"] == 0)
T0 = datetime(2026, 12, 22, tzinfo=CB.UTC)
SER = lambda f, n=70: [(T0 - CB.timedelta(days=n - i), f(i)) for i in range(n + 1)]  # noqa: E731
check("순공급 압력: 풀리는 속도가 줄면 양수", CB.supply_delta(SER(lambda i: 100 + min(i, 40)))[0] > 0 and CB.supply_delta(SER(lambda i: 100 + max(0, i - 40)))[0] < 0)
check("60일치가 없으면 값을 만들지 않음", CB.supply_delta(SER(lambda i: 100 + i, 40)) is None and CB.supply_delta([]) is None)
check("괴리 = 시가총액 변화 - 스테이블코인 변화", CB.gap(SER(lambda i: 100 if i < 70 else 90), SER(lambda i: 100 if i < 70 else 120))[:3] == (-30.0, -10.0, 20.0))
check("규제 연동 위험은 값 없이 근거 대기", CB.RISK["value"] is None and CB.RISK["status"] == "PENDING_SOURCE" and "regulatory_coupling_risk" in CB.status({})["pending"])

P = AA.px_check([("20260624", 81500, 1), ("20260625", 81600, 1), ("20260626", 40750, 1)], "kr")
check("수정주가 끊김: 무상증자 반토막은 의심", P["gap"]["d"] == "2026-06-26" and AA.px_row({"ev": [{"d": "2026-06-26", "t": "권리락 (무상증자)"}], "px": {**P, "ok": "2026-12-22T08:00+09:00"}}, "x", "kr", now)["status"] == "의심")
check("주식 수 공시가 없으면 의심이 아니라 큰 변동", AA.px_row({"ev": [], "px": {**P, "ok": "2026-12-22T08:00+09:00"}}, "x", "kr", now)["status"] == "큰 변동" and AA.px_row({"ev": [], "px": {**P, "ok": "2026-12-22T08:00+09:00"}}, "x", "kr", now)["cause"] == "원인 미확인(공시·거래소 공지 대조 전)")
check("큰 변동 원인을 짐작하는 문구 없음", not any("시간외 값" in l or "대체거래소" in l for f in ("docs/index.html", "collector/boardcheck.py") for l in (ROOT / f).read_text(encoding="utf-8").splitlines() if "큰 변동" in l))
check("상한가는 의심 아님", "gap" not in AA.px_check([("20260624", 1000, 1), ("20260625", 1300, 1)], "kr"))
check("일봉을 못 받으면 미확인", AA.px_row({}, "x", "kr", now)["status"] == "미확인")

print("정정 경고 테스트", "실패 " + str(len(fails)) if fails else "통과")
sys.exit(1 if fails else 0)
