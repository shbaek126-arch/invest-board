"""새싹 후보 보조 점검(collector/sprout.py) 회귀 테스트 (2026-12-29 사용자 요청).   python3 tests/test_sprout.py
표는 실제 DART 정기보고서·발행 결정 서류의 모양이에요. --fixture 는 화면 테스트가 쓰는 견본을 내보내요."""
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
import sprout as S  # noqa: E402

T = "2026-12-29"
IND = {"items": {"반도체": {"updated_at": "2026-12-26T03:22:00+09:00", "verdict": {"state": "확대", "src": ["s1"]}, "sources": {"s1": {"url": "https://a.example/chip"}}},
                 "바이오·제약": {"updated_at": "2026-12-28T03:22:00+09:00", "verdict": {"state": "확대", "src": []}, "sources": {}}}}
TRADE = {"updated": "2026-12-29T02:00:00+00:00", "items": [{"name": "반도체", "trend": "증가 추세", "yoy3": 262.4, "last_ym": "2026-11"}, {"name": "바이오헬스", "trend": "보합·혼조", "yoy3": 4.1, "last_ym": "2026-11"},
                                                          {"name": "비철금속", "trend": "증가 추세", "yoy3": 33.5, "last_ym": "2026-11"}, {"name": "화장품", "trend": "감소 추세", "yoy3": -5, "last_ym": "2026-11"}]}
RD = lambda i, p, d: {"id": i, "period": p, "released": d, "max_age_hours": 1080, "source_url": f"https://a.example/{i}"}  # noqa: E731
EVENT = {"levels": {"bok|11월": "high", "fomc|12월": "high", "ism_mfg|11월": "high", "us_retail|11월": "mid"},
         "readings": [RD("bok", "11월", "2026-11-26"), RD("fomc", "12월", "2026-12-10"), RD("ism_mfg", "11월", "2026-12-01"), RD("us_retail", "11월", "2026-12-16")]}
J = {"industry": IND, "trade": TRADE, "event": EVENT, "guide": {"items": [{"id": "bok", "name": "한국은행 기준금리 결정"}]}}


def co(sector, mk="kr", **k):
    return {"id": f"{mk}:X", "mk": mk, "code": "X", "name": "견본", "sector": sector, "links": [["DART 전자공시", "https://dart.fss.or.kr/x"]], **k}


def tables():
    pl = [["", "제 29 기 3분기", "제 29 기 3분기", "제 28 기 3분기", "제 28 기 3분기"], ["", "3개월", "누적", "3개월", "누적"],
          ["Ⅰ.매출액", "40", "100", "30", "80"], ["Ⅱ.매출원가", "20", "60", "18", "56"], ["Ⅲ.매출총이익(손실)", "20", "40", "12", "24"]]
    assert S.read_pl([pl]) == {"now": 40.0, "prev": 30.0, "per": "제 29 기 3분기", "acc": True}, "3개월이 아니라 누적으로 견줘요"
    assert S.read_pl([pl[:4]])["now"] == 40.0, "매출총이익 줄이 없으면 매출원가로 계산해요"
    assert S.read_pl([[*pl[:3], ["영업비용", "30", "90", "20", "70"]]]) is None, "매출총이익도 원가도 없으면 지어내지 않아요"
    assert (S.gpm_dir(40, 30), S.gpm_dir(30.9, 30), S.gpm_dir(20, 30), S.gpm_dir(None, 30)) == ("개선", "비슷", "악화", "미확인")
    cf = [["", "제 29 기 3분기", "제 28 기 3분기"], ["영업활동현금흐름", "(1,500)", "2,000"]]
    assert S.read_cf([cf], "원") == {"now": -1500.0, "prev": 2000.0, "per": "제 29 기 3분기", "unit": "원"}
    assert S.ocf_dir([1, 1]) == S.ocf_dir([0, 1]) == "개선" and S.ocf_dir([1, -1]) == "혼조" and S.ocf_dir([-1, None]) == "악화" and S.ocf_dir([None]) == "미확인"
    assert S.step(-100, -50) == 1 and S.step(100, 105) == 0
    ls = [["주권상장 (또는 등록ㆍ지정)현황", "주권상장 (또는 등록ㆍ지정)일자", "특례상장 유형"], ["코스닥시장 상장", "2014년 11월 12일", "해당사항 없음"]]
    got = S.read_listing([ls])
    assert got == {"market": "코스닥시장 상장", "d": "2014-11-12", "special": ""}
    assert S.listing_kind(got, "케이비제4호기업인수목적 주식회사와 2015년 합병") == "스팩 합병"
    assert S.listing_kind(got, "2017년 모기업에서 인적분할하여 설립") == "일반 상장", "분할로 세웠어도 재상장이라는 말이 없으면 넘겨짚지 않아요"
    assert S.listing_kind({**got, "special": "기술성장기업의 코스닥시장 상장"}, "") == "특례 상장" and S.listing_kind(None, "") == "미확인"
    bd = [["종류\\구분", "회차", "발행일", "만기일", "권면(전자등록)총액", "전환가능주식수"], ["제5회 전환사채", "5", "2026.06.26", "2031.06.26", "212", "8,399,366"],
          ["제6회 전환사채", "6", "2026.02.21", "2031.02.21", "100", "1,600,634"], ["합 계", "-", "-", "-", "312", "10,000,000"]]
    r = S.read_bonds([bd])
    assert r["n"] == 1e7 and [q["no"] for q in r["rows"]] == [5, 6] and r["rows"][0]["mat"] == "2031-06-26", "합계 줄을 두 번 세지 않아요"
    assert S.read_bonds([])["hit"] is False
    pt = [["구분", "조기상환 청구기간", "조기상환 청구기간", "조기상환일", "조기상환율"], ["구분", "From", "To", "조기상환일", "조기상환율"],
          ["1차", "2026-11-01", "2026-12-01", "2027-01-05", "100%"], ["2차", "2027년 02월 01일", "2027년 03월 01일", "2027년 04월 05일", "101%"], ["9차", "2029-02-01", "2029-03-01", "2029-04-05", "104%"]]
    L = S.read_put([pt])
    assert [h[0] for h in S.put_state(L, T)] == ["2027-02-01"], "이미 끝난 청구기간과 12개월 뒤는 세지 않아요"
    assert S.read_put([], "조기상환청구권에 관한 사항 없음") == [] and S.read_put([], "사채의 종류") is None, "못 읽은 것과 없는 것을 나눠요"
    bl = [["(단위: 천원)"] * 3, ["구분", "수주총액", "이월계약잔액"], ["합 계", "911,156,482", "587,085,593"]]
    b = S.read_backlog([("백만원", bl)])
    assert b == {"v": 587085593.0, "unit": "천원"} and S.won(b["v"], b["unit"]) == "5,871억 원", "표 안에 적힌 단위가 먼저예요"
    ic = [["사업연도", "평가 결론", "중요한 취약점", "시정조치 계획 등"], ["제12기", "중요성의 관점에서 효과적으로 설계되어 운영되고 있다고 판단", "해당사항 없음", "-"]]
    assert S.read_ic([ic]) == [], "'중요한 취약점'은 칸 제목이라 그것만으로 문제로 보지 않아요"
    assert S.read_ic([[ic[0], ["제12기", "효과적이지 않음", "자금 통제 미비", "-"]]]) == ["효과적이지 않음", "자금 통제 미비"] and S.read_ic([[["이름"], ["값"]]]) is None


def wind():
    w = S.wind_of(co("반도체와반도체장비"), J, T)
    assert w["tag"] == "순풍" and w["ind"] == "반도체" and [p["sign"] for p in w["parts"]] == [1, 1, 1]
    w = S.wind_of(co("제약"), J, T)
    assert w["tag"] == "엇갈림" and any(p["sign"] == -1 and "금리" in p["why"] for p in w["parts"])
    w = S.wind_of(co("Pharmaceutical Preparations", "us"), J, T)
    assert w["tag"] == "자료 부족" and w["parts"][0]["sign"] is None and w["parts"][1]["state"] == "대상 아님", "국내 위주 판정과 한국 수출은 미국 회사에 쓰지 않아요"
    w = S.wind_of(co("비철금속"), J, T)
    assert next(p for p in w["parts"] if p["k"] == "trade")["sign"] is None, "값이 오르면 저절로 느는 품목은 넣지 않아요"
    w = S.wind_of(co("반도체와반도체장비"), J, "2027-01-25")
    assert w["parts"][0]["sign"] is None and "오래됨" in w["parts"][0]["state"], "오래된 산업 진단은 방향에서 빼요"
    assert S.wind_of(co("반도체와반도체장비"), {"industry": None, "trade": None, "event": None, "guide": None}, T)["tag"] == "자료 부족"
    assert S.wind_of(co(""), J, T)["ind"] is None
    ev = {i for L in S.EVENTS.values() for i, _ in L}
    ids = {i["id"] for i in json.loads((ROOT / "docs/data/event_guide.json").read_text(encoding="utf-8"))["items"]}
    cat = {c["id"] for c in json.loads((ROOT / "docs/industry_ai.json").read_text(encoding="utf-8"))["catalog"]}
    assert ev <= ids and {s[1] for s in S.SECTORS if s[1]} <= cat, "지표해석·산업 진단에 있는 이름만 이어요"


def disc():
    am = {"X": {"status": "확인", "grade": "caution", "alerts": [{"grade": "caution", "round": 3, "t": "[기재정정]주요사항보고서", "base": "주요사항보고서(유상증자결정)", "u": "https://dart.fss.or.kr/a", "d": "2026-11-01"}],
                "list": [], "as_of_timestamp": "2026-12-28T21:26+09:00", "source_url": "https://dart.fss.or.kr/l"}}
    ok = {"bad": [], "u": "https://dart.fss.or.kr/m", "d": "2026-03-19"}
    d = S.disc_of(co("제약"), am, ok, T)
    assert d["flag"] and "3차" in d["why"][0]["t"] and d["resolved"]
    clean = {"X": {**am["X"], "grade": None, "alerts": []}}
    assert S.disc_of(co("제약"), clean, ok, T)["flag"] is False
    assert S.disc_of(co("제약"), clean, {**ok, "bad": ["부적정"]}, T)["why"][0]["k"] == "내부통제"
    assert S.disc_of(co("제약", cautions=["불성실공시 지정 예고 이력(3년)"]), clean, ok, T)["flag"]
    d = S.disc_of(co("제약"), {}, None, T)
    assert d["flag"] is False and not d["resolved"] and len(d["unk"]) == 2, "못 읽었으면 이상 없음이 아니라 미확인"
    us = {"X": {**clean["X"], "list": [{"t": "SCHEDULE 13G/A 정정 제출", "u": "u", "d": "d"}]}}
    assert S.disc_of(co("Drugs", "us"), us, None, T)["flag"] is False, "주주가 낸 지분 보고 정정은 회사 공시 문제가 아니에요"
    us["X"]["list"].append({"t": "10-K/A 정정 제출", "u": "https://www.sec.gov/k", "d": "2026-04-01"})
    assert "본문 미열람" in S.disc_of(co("Drugs", "us"), us, None, T)["why"][0]["t"]


def us():
    sub = lambda L: {"filings": {"recent": {"filingDate": [x[0] for x in L], "form": [x[1] for x in L], "items": [x[2] for x in L]}}}  # noqa: E731
    assert S.us_shape(sub([("2024-03-01", "8-K", "2.01,5.06")])) == ("스팩 합병", "2024-03-01")
    assert S.us_shape(sub([("2024-03-19", "8-A12B", ""), ("2024-03-20", "424B4", "")]))[0] == "공모 상장"
    assert S.us_shape(sub([("2024-03-19", "8-A12B", "")]))[0] == "미확인", "직상장인지 가릴 수 없으면 미확인"
    f = lambda v, e: {"units": {"shares": [{"val": v, "end": e, "filed": e}]}}  # noqa: E731
    F = {"us-gaap": {"AntidilutiveSecuritiesExcludedFromComputationOfEarningsPerShareAmount": f(12, "2026-09-30")}, "dei": {"EntityCommonStockSharesOutstanding": f(100, "2026-10-30")}}
    assert S.us_dilution(F)["pct"] == 12.0 and S.us_dilution({}) is None


def first_day():
    import review
    day = lambda n: (datetime.now(review.KST) - timedelta(days=n)).strftime("%Y%m%d")  # noqa: E731
    assert review.first_day([[day(1293)]], 1295) is None, "받아 온 기간의 첫날을 상장일로 적지 않아요"
    assert review.first_day([[day(400)]], 1295).count("-") == 2 and review.first_day([], 1295) is None


def fixture():
    n = S.now_iso()
    V = lambda ok=True, **k: S.val("2026-11-14", 2880, S.FIL, "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261114000001", ok, **k)  # noqa: E731
    full = {"name": "견본전자", "mk": "kr", "gpm": V(dir="개선", now=40.0, prev=30.0, per="제 29 기 3분기", acc=True), "ocf": V(dir="혼조", now="150억 원", prev="200억 원", per="제 29 기 3분기", years=["2024", "2025"], n=2),
            "backlog": V(amt="5,871억 원", memo=S.val("2026-12-01", 2880, S.AI, "https://dart.fss.or.kr/", False, order="수주잔고가 늘었다.", cust="큰 고객은 A사다.", top={"name": "A사", "share": "62.1%"})),
            "listing": V(kind="스팩 합병", d="2014-11-12", market="코스닥시장 상장", special=None), "dilution": V(pct=52.7, shares=31484157, issued=59700000, after=[], basis="주식으로 바꿀 때 늘어나는 주식 수예요."),
            "put": V(state="있음", hits=[{"from": "2027-02-01", "to": "2027-03-01", "u": "https://dart.fss.or.kr/p"}], text=""), "wind": S.wind_of(co("반도체와반도체장비"), J, T),
            "disc": V(flag=True, why=[{"k": "정정", "t": "다중 정정 3차: 유상증자결정", "u": "https://dart.fss.or.kr/a", "d": "2026-11-01"}], unk=[])}
    N = lambda **k: V(False, **k)  # noqa: E731
    none = {"name": "Sample Bio", "mk": "us", "gpm": N(dir="미확인", now=None, prev=None, per=None, text="따로 없어요."), "ocf": N(dir="미확인", now=None, prev=None, per=None, years=[], n=0), "backlog": N(amt=None),
            "listing": N(kind="미확인", d=None, market=None, special=None), "dilution": N(pct=None, shares=None, issued=None, after=[], basis=""), "put": N(state="미확인", text="아직 읽지 못했어요."),
            "wind": S.wind_of(co("Pharmaceutical Preparations", "us"), J, T), "disc": N(flag=False, why=[], unk=["미확인이에요."])}
    return {"updated": n, "as_of_timestamp": n, "max_age_hours": 48, "source_tier": S.API, "source_url": "https://dart.fss.or.kr/", "snapshot": {"kr": "2026-12-28T01:18:47+00:00", "us": "2026-12-28T01:18:47+00:00"},
            "n": 2, "errors": [], "n_errors": 0, "bands": {"gpm": 1.0, "ocf": 10.0, "dil": 10.0}, "items": {"kr:000001": full, "us:SMPL": none}}


def shape():
    from boardcheck import DIRECT
    j = fixture()
    assert S.problems(j) == []
    assert S.problems(j, {"markets": {"kr": {"as_of_timestamp": "다른 날"}}}), "스냅샷 기준일이 어긋나면 찾아요"
    del j["items"]["kr:000001"]["gpm"]["source_url"]
    j["items"]["us:SMPL"]["dilution"]["pct"] = 3
    assert len(S.problems(j)) == 2
    src = (ROOT / "collector/sprout.py").read_text(encoding="utf-8")
    assert not DIRECT.search(src), DIRECT.search(src)
    html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
    ui = html[html.index("새싹 후보 보조 점검 (sprout.json"):html.index("const RST=")]
    assert not DIRECT.search(ui) and "location.href" not in ui, DIRECT.search(ui)
    # 보조 점검은 후보·점수에 손대지 않아요
    assert not re.search(r"sprout", (ROOT / "collector/review.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    if "--fixture" in sys.argv:
        print(json.dumps(fixture(), ensure_ascii=False))
    else:
        for f in (tables, wind, disc, us, first_day, shape):
            f()
        print("새싹 보조 점검 테스트 통과")
