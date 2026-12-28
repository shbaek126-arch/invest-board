"""분야 낱말의 오해 막기(newsnoise.py): 해운대·조선일보·미결제약정·아파트 화재·이유가·우주소녀·은행 농구단. 네트워크 없음.
- 엉뚱한 분야로 가지 않는지, 진짜 산업 기사는 그대로 잡히는지
- 글을 줄여 저장한 뒤에도 같은 답인지, 화면(index.html)의 규칙이 똑같은지"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import excerpt as X  # noqa: E402
import insights as I  # noqa: E402
import news_brief as N  # noqa: E402
import newsnoise as Z  # noqa: E402


def topics(title, body=""):
    return {n for n, rx in N.TOPIC_RX.items() if rx.search(Z.clean(title + " " + body, title))}


# 1) 산업 흐름: (제목, 본문, 들어가면 안 되는 산업, 꼭 들어가야 하는 산업)
SECTOR = [
    ("성탄절 해운대서 택시 사고…8명 부상", "부산 해운대구 아파트 앞", {"조선·해운", "부동산·리츠"}, set()),
    ("코스피 3100조원 증발", "코스피 3100조원 증발 조선일보", {"조선·해운"}, set()),
    ("비트코인 하락", "미결제약정이 크게 늘었다", {"바이오·제약"}, set()),
    ("성탄 소비 늘었다", "크리스마스가 지나고", {"조선·해운"}, set()),
    ("한 총리, 송파 아파트 화재에 긴급지시", "", {"부동산·리츠"}, set()),
    ("진도 선박 충돌에 범정부 방제", "벙커C유 유출", {"조선·해운"}, set()),
    ("국민연금 거래증권사 판도…키움·메리츠", "", {"부동산·리츠"}, set()),
    ("구리시청서 난동", "", {"금·원자재·유가"}, set()),
    ("‘736g에서 이만큼 컸어요’", "", {"통신"}, set()),
    ("호주, K산업 최전선", "", {"데이터센터·전력망"}, set()),
    ("“잡곡밥은 무조건 소주 넣어라?”…이유가", "", {"금·원자재·유가"}, set()),
    ("부동산 보유가구 늘었다", "우유가 남았다", {"금·원자재·유가"}, set()),
    ("60대 구리서 체포", "", {"금·원자재·유가"}, set()),
    ("제주해경, 확산 방지 총력", "벙커C유가 바다로 흘렀다", {"금·원자재·유가"}, set()),
    ("술자리서 아내 살해한 60대 체포", "경기 구리의 한 주택. 구리경찰서", {"금·원자재·유가"}, set()),
    ("조선대 학생총회 열려", "", {"조선·해운"}, set()),
    ("양구 방산 18.5㎝·화천 평화 16.1㎝ 눈", "", {"방산"}, set()),
    ("조선대형사 수주 회복", "", set(), {"조선·해운"}),
    ("K방산 수출 확대, 방산 3사 실적", "", set(), {"방산"}),
    ("조선 어부 표류기가 오페라로", "", {"조선·해운"}, set()),
    ("칠레 구리 광산 붕괴로 3명 사망", "", set(), {"금·원자재·유가"}),
    ("정유공장 화재에 유가 급등", "", set(), {"금·원자재·유가"}),
    ("우주소녀 설아, 신보 발매", "", {"우주항공"}, set()),
    ("사우디 자잔항에 발사체 공격", "", {"우주항공"}, set()),
    ("여자농구 삼성생명, 신한은행 꺾고 공동 2위 도약", "", {"금융·은행·보험"}, set()),
    ("[스포츠 영상] 삼성생명, 신한은행 상대 12연승!", "신한은행", {"금융·은행·보험"}, set()),
    ("지역균형발전 정책이 진심이라면", "", {"소비재·화장품·식품"}, set()),
    ("보호무역주의, '주권 침해' 새전선", "", {"데이터센터·전력망"}, set()),
    ("공공기관 지방이전 '전선 확대'", "", {"데이터센터·전력망"}, set()),
    ("선박 5~6척 잇단 표류", "", {"조선·해운"}, set()),
    ("고유가 피해지원금 집행", "", set(), {"금·원자재·유가"}),
    ("국제유가 급등", "", set(), {"금·원자재·유가"}),
    ("두바이유가 80달러 돌파", "", set(), {"금·원자재·유가"}),
    ("美 경유가격 5개월만에 하락", "", set(), {"금·원자재·유가"}),
    ("신한은행 3분기 실적 개선", "", set(), {"금융·은행·보험"}),
    ("신한은행, 프로야구 적금 출시", "", set(), {"금융·은행·보험"}),
    ("중국 우주비행사, 우주 체류 기록", "", set(), {"우주항공"}),
    ("재사용 발사체 특허 증가", "", set(), {"우주항공"}),
    ("농심 신라면 해외 매출 증가", "", set(), {"소비재·화장품·식품"}),
    ("대한전선, 초고압 전선 수주", "", set(), {"데이터센터·전력망"}),
    ("해운협회장 “내년 선박 공급 과잉”", "", set(), {"조선·해운"}),
    ("조선업 수주 회복", "", set(), {"조선·해운"}),
    ("한화오션, 마스가 첫 수주", "", set(), {"조선·해운"}),
    ("한미약품 신약 임상 성공", "", set(), {"바이오·제약"}),
    ("비보존제약, 제약 시장 확대", "", set(), {"바이오·제약"}),
    ("서울 아파트 매매 수급 균형", "", set(), {"부동산·리츠"}),
    ("아파트값 4주째 하락", "", set(), {"부동산·리츠"}),
    ("구리 가격 최고치", "", set(), {"금·원자재·유가"}),
    ("송전선로 조기 이설", "", set(), {"데이터센터·전력망"}),
    ("SKT 6G 백서", "", set(), {"통신"}),
]
for title, body, no, yes in SECTOR:
    got = set(I.sectors_of(title + " " + body, title))
    assert not got & no and yes <= got, (title, got)

# 2) 뉴스 분야
TOPIC = [
    ("제네시스 G80 하이브리드 출시", "게임·콘텐츠", False), ("하이브, 신인 그룹 공개", "게임·콘텐츠", True), ("신작 게임 흥행", "게임·콘텐츠", True),
    ("[사진]KT 문정현, '바람보다 빠르게'", "통신·보안", False), ("KT&G 해외 매출 증가", "통신·보안", False), ("KTR, 실증 인프라 구축", "통신·보안", False),
    ("삼성SDI, ESS 1.5GWh 공급", "통신·보안", False), ("KT, 6G 투자 확대", "통신·보안", True), ("KT·LGU+와 제휴", "통신·보안", True), ("통신 3사 경쟁", "통신·보안", True),
    ("조선시대 화첩 공개", "조선·방산", False), ("조선 3사 수주 잔고", "조선·방산", True), ("군산조선소 매각", "조선·방산", True), ("HD현대重 함정 수주", "조선·방산", True),
    ("관세사 시험 부정행위 수사", "금리·정책·규제", False), ("반도체 관세 사태", "금리·정책·규제", True), ("기아대책 구호성금", "자동차·전기차", False), ("기아 EV5 출시", "자동차·전기차", True),
    ("여자농구 삼성생명, 신한은행 꺾고 2위", "금융·핀테크", False), ("프로야구 KIA 3연승", "자동차·전기차", False), ("프로농구 KT, 홈 5연승", "통신·보안", False), ("KT, 프로야구 중계 AI 서비스 출시", "통신·보안", True),
    ("소주 넣어라?…이유가", "원자재·환율", False), ("우주소녀 설아 신보", "우주항공", False),
    ("바나나칩 상자와 112억", "반도체", False), ("현대자동차 공장서 1명 사망", "자동차·전기차", True), ("농림축산식품부 인사", "소비·유통", False), ("식품 수출 최대", "소비·유통", True),
    ("고병원성 AI 확진", "AI", False), ("AI 투자 확대", "AI", True), ("'달리는 흉기' 자동차 해킹", "자동차·전기차", True), ("삼성화재 자동차 보험료 인상", "자동차·전기차", True),
]
for title, k, want in TOPIC:
    assert (k in topics(title)) is want, (title, k, topics(title))

# 3) 줄여서 저장한 뒤에도 같은 답. '조선일보'에서 '조선'만, '미결제약정'에서 '제약'만 남지 않는다
pad = "시장 참가자들은 앞으로의 흐름을 조심스럽게 지켜보고 있다고 여러 관계자가 거듭 설명했다. " * 2
for title, body, _, _ in SECTOR + [("오늘의 시장", "조선일보 보도. 미결제약정 증가. 메리츠증권. 해운대", 0, 0), ("오늘의 산업", "조선 수주와 신약 임상 소식", 0, 0)]:
    it = X.shorten({"title": title, "summary": pad + body})
    a, b = Z.clean(X.text(it), title), Z.clean(title + " " + pad + body, title)
    for n, rx in I.SECTOR_RX + list(N.TOPIC_RX.items()):
        assert bool(rx.search(a)) == bool(rx.search(b)), (title, n, it)
it = X.shorten({"title": "코스피 하락", "summary": "코스피 하락 조선일보"})
assert it["summary"] == "" and it["kw"] == [], it
assert Z.fix_kw({"source": "조선일보 경제", "market": "경제", "kw": ["조선", "우려"]})["kw"] == ["우려"]
assert Z.fix_kw({"source": "코인니스", "market": "가상자산", "kw": ["제약", "청산"]})["kw"] == ["청산"]
assert Z.fix_kw({"source": "KBS", "title": "누출된 벙커C유 확산", "kw": ["유가"]})["kw"] == []
assert Z.fix_kw({"source": "동아일보 문화", "market": "문화·생활", "title": "철종 임금 맞이한 날", "kw": ["조선"]})["kw"] == []
assert Z.fix_kw({"source": "동아일보 사회", "market": "사회", "title": "80여곳 학생총회", "kw": ["조선"]})["kw"] == []
assert Z.fix_kw({"source": "동아일보 사회", "market": "사회", "title": "거제 작업장서 추락", "kw": ["조선"]})["kw"] == ["조선"]
assert Z.fix_kw({"source": "전자신문", "market": "경제", "kw": ["조선", "제약"]})["kw"] == ["조선", "제약"]

# 3-2) 투자·경제에 섞인 경기 기사는 문화·생활로, 돈 이야기는 그대로 (2026-12-28)
mk = lambda t, m="국내주식": Z.fix_market({"title": t, "market": m, "base": m})  # noqa: E731
for t, m in [("한국전력, 현대캐피탈 꺾고 3연승…V리그 선두 탈환", "국내주식"), ("프로농구 정관장, DB 76-71로 꺾고 2연승…단독 1위 올라", "국내주식"),
             ("LG, FA 박동원 보상선수로 내야수 박지훈 지명", "경제"), ("NBA Scores & Daily News | NBA Stats", "미국주식"),
             ("세계 2위 ‘신성’ 안드레예바, 인천서도 웃었다…사발렌카 꺾고 더 식스 정상", "부동산")]:
    assert mk(t, m)["market"] == "문화·생활" and mk(t, m)["base"] == m, t
for t in ["UFC 승부조작 파문 와중에…화이트는 카지노 인수", "코스피, 악재 꺾고 3연승", "삼성전자, 월드컵 특수에 TV 매출 증가", "F&F, MLB 중국 매장 확대", "월드컵대교 인근 재건축 속도",
          "금융감독원, 결승선 앞둔 합병 심사", "증시 꺾이자 자녀 주식계좌 개설도 ‘뚝’", "SOOP, 프로야구 중계권 확보", "NBA rights deal lifts Comcast stock", "외인 돌아오자 코스닥 역전승"]:
    assert mk(t)["market"] == "국내주식", t
assert mk("프로농구 정관장 2연승", "사회")["market"] == "사회"
pic = lambda t, s="조선비즈 증권": Z.photo_only({"title": t, "source": s})  # noqa: E731
assert pic("[사진]아리나 사발렌카,'강력한 서브'") and pic("[사진]유재석,'하트 받으세요'")
assert not pic("[사진] 부동산 상위 1% 기준선 34억") and not pic("[사진]SOOP 다니엘 CEO") and not pic("[사진]안영준, 속공", "뉴시스 증권") and not pic("한국전력 3연승")
src = (ROOT / "collector/collect.py").read_text(encoding="utf-8")
assert "newsnoise.fix_market(it)" in src and "newsnoise.photo_only(i)" in src

# 4) 화면과 같은 규칙, 같은 결과
page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
const = lambda n: json.loads(re.search(rf"^const {n}=(.*);$", page, re.M).group(1))  # noqa: E731
assert const("NOISE") == Z.NOISE and const("ACCIDENT") == Z.ACCIDENT and const("PLACE") == Z.PLACE
assert const("SPORT") == Z.SPORT and const("BIZ") == Z.BIZ and const("TEAM") == Z.TEAM
assert page.count("tText(it)") >= 1 and ".map(tText)" in page and "tClean(x.title,x.title)" in page
if shutil.which("node"):
    cases = [[t + " " + b, t] for t, b, _, _ in SECTOR] + [[t, t] for t, _, _ in TOPIC]
    code = page[page.index("const NOISE="):page.index("const tTextC=")] + f"console.log(JSON.stringify({json.dumps(cases)}.map(([a,b])=>tClean(a,b))))"
    out = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert out == [Z.clean(a, b) for a, b in cases]
print("분야 낱말 오해 막기: 모두 통과")
