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

print("정정 경고 테스트", "실패 " + str(len(fails)) if fails else "통과")
sys.exit(1 if fails else 0)
