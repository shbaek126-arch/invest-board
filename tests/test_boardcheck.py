"""로그인 없는 점검 묶음(collector/boardcheck.py) 회귀 테스트: 인증 정보·개인 값 가림, 로그인 경로 분류, 전수 표 (2026-12-22). 네트워크 없음."""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import boardcheck as B  # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


# 지어낸 값만 써요(저장소가 비밀값으로 잘못 잡지 않게 이어 붙여 만듦)
FAKE = {"이메일": "someone" + "@example.com", "인증 머리글": "Bearer " + "abcdEFGH12345678", "서비스 열쇠": "ghp_" + "A1b2C3d4E5" * 3,
        "비밀값 칸": '"password": "' + "hunter2hunter2" + '"', "휴대전화": "010-" + "1234-5678", "가상투자 값": '"lots": [{"n":"a","q":10,"a":71000}]'}
for k, v in FAKE.items():
    t, n = B.mask(f"앞 {v} 뒤")
    check(f"가림: {k}", n.get(k) and v not in t and B.MASK in t, t)
check("조회 주소 속 열쇠도 가림", "abcdef0123456789" not in B.mask("https://x/y?crtfc_key=" + "abcdef0123456789")[0])
os.environ["BOARDTEST_SECRET"] = "zz-very-private-zz"
check("환경에 있는 비밀값도 가림", "private" not in B.mask("값 zz-very-private-zz")[0])
del os.environ["BOARDTEST_SECRET"]
safe = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261216000271 2026-12-16 종가 183,900원 TTS_NORM_VER 3 source_tier: primary_filing 토큰 3,142,000"
check("공시 주소·숫자·날짜는 그대로", B.mask(safe) == (safe, {}))
check("두 번 가려도 같음", B.mask(B.mask(FAKE["비밀값 칸"])[0])[0] == B.mask(FAKE["비밀값 칸"])[0])

R = B.worker_routes((ROOT / "relay" / "worker.js").read_text(encoding="utf-8"))
check("로그인 경로가 모두 체크리스트에 분류됨", len(R) >= 12 and not [r for r in R if r not in B.ROUTES], str([r for r in R if r not in B.ROUTES]))
md, _ = B.checklist(["투자지표"])
check("못 찍은 탭은 체크리스트에 남음", "- [ ] 가상자산 동향" in md and "- [ ] 투자지표" not in md)

x = {"name": "나", "mk": "kr", "tags": [], "status": "미확인", "reason": "아직", "n_amend": 0, "n_out": 0, "grade": None, "alerts": [], "unread": 0, "as_of_timestamp": "t", "max_age_hours": 48,
     "source_tier": "primary_filing", "source_url": "u", "resolved": False}
row = dict(zip(B.STOCK_HEAD, B.stock_rows({"items": {"000002": x}})[0]))
check("미확인 종목의 건수는 0이 아니라 미확인", row["정정 건수"] == "미확인" and row["수정주가 점검"] == "미확인")
A = {"d": "2026-12-01", "base": "유상증자결정", "u": "u"}
gl = B.grade_log({"items": {"1": {"name": "가", "alerts": [{**A, "grade": "high", "why": "발행가액 관련 정정(신주 발행가액)"}, {**A, "grade": "high", "why": "납입일만 바뀜"}, {**A, "grade": "caution", "why": ""}]}}})
check("등급 사유 검수: 기준에 없는 고위험·빈 이유는 확인 필요", [r[6] == "기준과 맞음" for r in gl] == [True, False, False])
wl = B.word_log("## 가 (TTS_NORM_VER 3)\n\n- 화면 글: 핵심 체크는 추격 자제예요.\n  - 읽는 글: x\n- 화면 글: 가장 최근 증권사 리포트는 '목표가 상향'예요.\n- 화면 글: 외국인은 순매수했어요.\n")
check("권유 표현 검수: 보드 문장과 인용을 나누고 순매수는 뺌", [(r[2], r[3][:2]) for r in wl] == [("추격 자제", "보드"), ("목표가", "인용")])
bad = ["새 매수는 멈추고 비중을 줄이세요", "조금씩 나눠 담으세요", "나눠서 사는 구간", "현금을 챙기고 기다리세요", "공포일 때가 살 기회예요", "이익을 챙기세요"]
check("해설 검수: 지시 말투는 모두 잡음", all(B.text_log("t", {"a": [b]}) for b in bad), str([b for b in bad if not B.text_log("t", b)]))
ok = ["외국인 순매수가 늘면", "미래 이익 비중이 큰 주식", "연기금은 정해진 주식 비중을 맞추려고", "신용융자 잔고도 같이 보세요", "사기 시작하면"]
check("해설 검수: 사실 설명은 걸리지 않음", not B.text_log("t", ok), str(B.text_log("t", ok)))
import indicators_guide as G1  # noqa: E402
import indicators_guide_more as G2  # noqa: E402
import indicators_levels as G3  # noqa: E402
gx = B.text_log("투자지표", [G1.GUIDE, G1.ROUTINE, G2.GUIDE_MORE, G2.ROUTINE_MORE, G3.LEVELS])
check("투자지표 해설에 권유·지시 말투가 없음", not gx, str(gx[:3]))
check("맨 위 한 줄: 미열람·판정 보류·로그인 화면 빠짐을 늘 밝힘", all(w in B.top_line({"us_unread": 67}) for w in ("미국 67곳 본문 미열람", "가상자산 판정 보류", "D1 실서버 반영 여부 별도 확인", "로그인 후 화면 미포함")) and "미국 미확인" in B.top_line(None))
html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
check("투자검토 카드 제목이 중립 표현", "확인 필요 체크리스트" in html and "이게 확인되면 투자 검토" not in html and "이게 생기면 포기" not in html)
gq = B.grade_queue({"items": {"1": {"name": "가", "mk": "kr", "body": "읽음", "alerts": [{**A, "grade": "caution", "why": "x", "unread": ["각주 본문(주1)"]}, {**A, "grade": "unknown", "why": "바뀐 내용 확인", "unread": []}, {**A, "grade": "high", "why": "x", "unread": []}]},
                              "US": {"name": "나", "mk": "us", "body": "본문 미열람(SEC 정정 제출 건수만 셈)", "n_amend": 2, "list": [{"d": "2026-12-01"}], "source_url": "s", "alerts": []}}})
check("등급 미확인 대기열: 못 읽은 것만, 미국은 등급 없음", [(r[0], r[6][:5]) for r in gq] == [("1", "잠정(읽은"), ("1", "등급 없음"), ("US", "본문 미열람"[:5])] and not any(r[-1] for r in gq), str(gq))
from datetime import datetime  # noqa: E402

now = datetime(2026, 12, 22, 9, 0, tzinfo=B.KST)
cats, holds = B.cat_rows(now, lambda f: None)
check("19개 항목 모두 나옴, 자료가 없으면 누락", len(cats) == 19 and all(r[6] == "일부 누락" for r in cats if r[1]) and all(h[2] == "미확인" for h in holds))
check("가상투자는 묶음에서 뺌", next(r for r in cats if r[0].startswith("가상투자"))[6].startswith("대상 아님"))
json.dumps(holds)
print(f"\n{len(fails)}개 실패" if fails else "\n모두 통과")
sys.exit(1 if fails else 0)
