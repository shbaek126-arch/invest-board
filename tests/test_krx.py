"""거래소 시장조치 회귀 테스트 (2026-12-31 사용자 요청). 네트워크 없음.   python3 tests/test_krx.py [--fixture]"""
import json
import pathlib
import sys
from datetime import datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import alert  # noqa: E402
import krx as K  # noqa: E402
import trigger as T  # noqa: E402
from boardcheck import DIRECT  # noqa: E402

fails, NOW = [], datetime(2026, 12, 31, 12, 0, tzinfo=K.KST)
TODAY = NOW.date()


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


# 1) 제목 → 종류
for t, want in {"주권매매거래정지해제 (주식병합)": "resume", "주권매매거래정지 (상장적격성 실질심사 사유 발생)": "halt", "매매거래정지및정지해제(중요내용공시)": "pause", "소속부변경": "board",
                "불성실공시법인지정예고 (공시번복)": "unfair_pre", "불성실공시법인지정 (공시불이행)": "unfair", "불성실공시법인미지정": "unfair_no", "조회공시요구(풍문또는보도)": "ask",
                "기타시장안내 (상장적격성 실질심사 대상 결정)": "review", "기타시장안내 (정리매매 개시)": "delist", "기타시장안내 (상장유지결정)": "keep",
                "기타시장안내 (관리종목 지정 우려 예고)": "warn", "기타시장안내 (개선기간 부여)": "review", "권리락 (유상증자)": "ex"}.items():
    check(f"종류 {t}", K.kind(t) == want, K.kind(t))

# 2) 목록 한 쪽
page = '<tr><td>1</td><td><span>코</span> 견본 IR</td><td><a href="/dsaf001/main.do?rcpNo=20261230900001">주권매매거래정지 (주식병합)</a></td><td>코스닥시장본부</td><td>2026.12.30</td><td></td></tr> [1/3] [총 250건]'
check("목록 읽기", K.parse(page) == ([{"r": "20261230900001", "n": "견본", "t": "주권매매거래정지 (주식병합)", "d": "2026-12-30"}], 3), K.parse(page))

# 3) 본문
check("정지 일시", K.read("halt", "3.정지일시 | 2026-12-30 | 4.만료일시 | 신주권 변경상장일 전일까지 | 5.근거") == {"from": "2026-12-30", "until": "신주권 변경상장일 전일까지"})
check("만료 일시를 못 읽으면 비움", K.read("halt", "정지일시 | 2026-12-30 |") is None)

# 4) 지금 걸린 조치
n = [0]


def e(days, k, t):
    n[0] += 1
    d = TODAY - timedelta(days=days)
    return {"r": f"{d:%Y%m%d}9{n[0]:05}", "n": "견본", "t": t, "d": d.isoformat(), "k": k}


def st(ev, B=None):
    return {s["k"]: s for s in K.states(ev, B or {}, TODAY)}


H = e(5, "halt", "주권매매거래정지 (주식병합)")
long = {H["r"]: {"from": "2026-12-26", "until": "변경상장일 전일까지"}}
check("정지 중", st([H], long)["halt"]["until"] == "변경상장일 전일까지" and st([H], long)["halt"]["why"] == "주식병합")
check("본문을 못 읽으면 확인 필요", st([H])["halt"].get("unread") is True)
check("짧은 정지는 상태가 아님", "halt" not in st([H], {H["r"]: {"from": "2026-12-26", "until": "2026-12-26 장종료 시까지"}}))
check("해제되면 지움", "halt" not in st([H, e(1, "resume", "주권매매거래정지해제")], long))
P = e(5, "halt", "주권매매거래정지 (견본1우선주)")
check("우선주 조치는 붙이지 않음", not st([P], {P["r"]: {"from": "2026-12-26", "until": "별도 안내"}}))
R = e(40, "review", "기타시장안내 (상장적격성 실질심사 대상 결정)")
check("날짜로 끝난 정지는 뺌", not st([H], {H["r"]: {"from": "2026-12-26", "until": "2026-12-29"}}))
check("심사 뒤 상장폐지 결정이면 하나만", set(st([R, e(2, "delist", "기타시장안내 (상장폐지결정)")])) == {"delist"})
check("겹친 괄호의 까닭", K.why_of("의무보유 (최대주주) (투자주의 환기종목 지정)") == "투자주의 환기종목 지정" and K.why_of("안내 (심사(2차) 결과)") == "심사(2차) 결과")
check("심사", "review" in st([R]) and "review" not in st([R, e(2, "keep", "기타시장안내 (상장유지결정)")]))
check("정리매매로 해제되면 상장폐지 절차", set(st([H, e(1, "resume", "주권매매거래정지해제 (정리매매 개시)")], long)) == {"delist"})
check("반년 넘은 심사는 이력", st([e(200, "review", "기타시장안내 (개선기간 부여)")])["review"].get("old") is True)
Bd = e(30, "board", "소속부변경")
check("관리종목", "admin" in st([Bd], {Bd["r"]: {"to": "관리종목(소속부없음)", "why": "매출액 미달", "on": "2026-12-02"}}))
A = e(20, "warn", "기타시장안내 (관리종목 지정사유 추가우려) (주가 1,000원 미달)")
check("지정사유 추가 안내는 이미 관리종목", set(st([A])) == {"admin", "warn"})
check("원래 소속으로 돌아오면 없음", not st([Bd], {Bd["r"]: {"to": "중견기업부", "why": "해제", "on": "2026-12-02"}}))
check("오래된 예고·지정은 빼기", not st([e(91, "warn", "우려"), e(366, "unfair", "불성실"), e(31, "ask", "조회")]))

# 5) 전체 자료: 이름 맞추기, 코스피 한계, 출처 칸
W = lambda x, who="코스닥시장본부", nm="견본": {**x, "w": who, "n": nm}  # noqa: E731
rows = [W(H), W(R, nm="심사견본"), W(e(3, "warn", "기타시장안내 (관리종목 지정 우려 예고)"), "유가증권시장본부", "우려견본"), W(e(200, "review", "기타시장안내 (개선기간 부여)"), nm="이력견본"),
        W(e(2, "resume", "주권매매거래정지해제"), nm="남의견본"), W(e(1, "ask", "조회공시요구(풍문또는보도)"), nm="이름없는곳")]
rows += [{**e(1, "etc", "기타시장안내 (연말 휴장 안내)"), "w": "유가증권시장본부", "n": "유가증권시장본부"}]
N = {"견본": "000001", "심사견본": "000002", "우려견본": "000003", "이력견본": "000004", "남의견본": "000005"}
J = K.build(rows, long, N, NOW, {}, NOW.isoformat(timespec="seconds"))
G = json.loads((ROOT / "docs/data/krx_guide.json").read_text(encoding="utf-8"))
check("자료 점검", not K.problems(J, G), K.problems(J, G))
check("코드를 모르는 회사는 따로", J["unmatched"] == 1 and "n:이름없는곳" in J["items"])
check("세는 수", J["count"]["halt"] == 1 and J["count"]["review"] == 1 and J["count"]["warn"] == 1, J["count"])
check("시장 안내", len(J["market"]) == 1 and "코스피" in J["gap"])
if "--fixture" in sys.argv:
    print("@@" + json.dumps(J, ensure_ascii=False) + "@@")
    sys.exit()

# 6) 매수 검토 트리거: 무거운 조치만, 묵은 자료는 쓰지 않음
check("트리거에서 막음", T.krx_of(J, "000001", NOW)[0].startswith("거래소 시장조치: 거래정지 중") and T.blocks({"krx": T.krx_of(J, "000001", NOW)}, None, None, {}, None)[0])
check("예고와 이력은 막지 않음", not T.krx_of(J, "000003", NOW) and not T.krx_of(J, "000004", NOW))
check("묵은 자료는 쓰지 않음", not T.krx_of(J, "000001", NOW + timedelta(days=4)) and not T.krx_of({}, "000001", NOW))
check("보름 안에 새로 나온 것만", T.krx_of(J, "000001", NOW, 15) and not T.krx_of(J, "000002", NOW, 15))
check("알림도 같은 규칙", alert.krx_of is T.krx_of)

# 7) 글: 권유 말투 없음
txt = json.dumps(G, ensure_ascii=False)
check("권유 말투 없음", not DIRECT.search(txt), DIRECT.search(txt))
if fails:
    raise SystemExit("거래소 시장조치 테스트 실패: " + ", ".join(fails))
print("거래소 시장조치 테스트 통과")
