"""필수 소비재(collector/staples.py) 회귀 테스트 (2026-12-29 사용자 요청).   python3 tests/test_staples.py
--fixture 를 붙이면 화면 테스트(test_staples.mjs)가 쓰는 견본을 글로 내보내요."""
import copy
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
import staples as S  # noqa: E402

NOW = datetime(2026, 12, 29, 10, 0, tzinfo=S.KST)
F, R = S.load(S.FIRMS), S.load(S.REPORTS)
Q = ["202509", "202512", "202603", "202606", "202609"]


def fake(u):
    code = re.search(r"/stock/([^/]+)/", u)[1]
    if code in ("007070", "ELF"):
        raise RuntimeError("막힘")
    us = "api.stock.naver.com" in u
    if u.endswith("/integration"):
        return {"totalInfos": [{"code": "cnsPer", "value": {"004540": "N/A", "278470": "30.00배"}.get(code, "15.00배")}]}
    if u.endswith("/basic"):
        return {"stockItemTotalInfos": [{"code": "per", "value": "25.00배"}]}
    keys = ["202412", "202512", "202612"] if "annual" in u else Q
    k = lambda x: f"{x[:4]}.{x[4:]}.30" if us else x  # noqa: E731
    prof = "EBIT" if us else "영업이익"
    f = {"trTitleList": [{"key": k(x), "isConsensus": "Y" if x == "202612" else "N"} for x in keys],
         "rowList": [{"title": "매출액", "columns": {k(x): {"value": f"{1000 + 10 * i:,}"} for i, x in enumerate(keys)}},
                     {"title": prof, "columns": {k(x): {"value": str(100 + 10 * i)} for i, x in enumerate(keys)}}]}
    return f if us else {"financeInfo": f}


def chart(k, m):
    return [((date(2026, 12, 29) - timedelta(days=d)).isoformat(), 100 + (120 - d) / 10) for d in range(120, -1, -1)]


D = S.build(F, {}, NOW, fake, chart)
if "--fixture" in sys.argv:
    print(json.dumps(D, ensure_ascii=False))
    sys.exit()

# 1) 두 파일이 점검을 통과하고, 잘못된 것은 걸린다
assert S.check_firms(F) == [] and S.check_reports(R) == []
assert len(F["firms"]) == 24 and [s["id"] for s in F["sectors"]] == list(S.SECTORS)
for mk, want in (("us", "PG CHD KO KDP MNST PRMB COCO MDLZ SJM CASY ELF"), ("kr", "051900 090430 004540 005300 097950 004370 271560 003230 282330 007070 192820 161890 278470")):
    assert {k[3:] for k in F["firms"] if k.startswith(mk)} == set(want.split())
real = {"kr": {f["nv"] for f in F["firms"].values()}, "us": {f["nv"] for f in F["firms"].values()} - {"KDP.O"}}
assert any("KDP" in p and "분류 보류" in p for p in S.check_firms(F, real)), "상장 목록에 없는 티커는 막는다"


def bad(fn, base=F, chk=S.check_firms):
    x = copy.deepcopy(base)
    fn(x)
    assert chk(x), "걸려야 해요"


bad(lambda x: x["hold"][0].update(ticker="123456"))
bad(lambda x: x["hold"][0].update(name="농심"))
bad(lambda x: x["category"].update(tag="소비재"))
bad(lambda x: x["firms"]["us:PG"]["off"].update(source_url=""))
bad(lambda x: x["firms"]["us:PG"]["off"]["m"]["vol"].update(v=None))          # 값도 까닭도 없는 칸
bad(lambda x: x["firms"]["us:PG"]["off"]["read"].append("지금 매수하세요"))
bad(lambda x: x["firms"]["us:KO"]["off"]["fact"].append("목표주가 90달러"))

# 2) 판정: 물량·가격, 이익률, 가운데값
g = lambda v, p: S.growth_of({"m": {"vol": {"v": v}, "price": {"v": p}}})  # noqa: E731
assert [g(2, .4), g(.5, 3), g(0, -2), g(None, 1), S.growth_of(None)] == [*S.GROWTH[:3], S.GROWTH[3], S.GROWTH[3]]
fin = {"cur": "억원", "q": [["2025.09", 100, 10], ["2026.09", 100, 12]]}
assert S.profit_of(None, fin) == ("이익률 회복", "영업이익률", 2.0) and S.profit_of({"m": {"gpm": {"chg": -1}}}, fin)[:2] == ("이익률 눌림", "매출총이익률")
assert S.profit_of(None, {"cur": "억원", "q": fin["q"][1:]})[0] == "이익률 확인 전"
pf = lambda c, sh=False: S.profit_of({"m": {"gpm": {"chg": c}}, "mna_or_mix_shift": sh}, None)[0]  # noqa: E731
assert [pf(c) for c in (0.2, -0.2, 0.3, -0.4, 0.5, -0.5, 4)] == ["이익률 비슷"] * 2 + ["이익률 소폭 관찰"] * 2 + ["이익률 회복", "이익률 눌림", "이익률 회복"]
assert pf(-6.3, True) == pf(1.7, True) == "구조변화 포함" and pf(0.1, True) == "이익률 비슷" and pf(-6.3, None) == "이익률 눌림"
assert S.profit_of({"m": {}, "mna_or_mix_shift": True}, fin)[0] == "이익률 회복", "구조변화 표시는 매출총이익률에만 쓴다"
vb = {b: {k[3:] for k, f in F["firms"].items() if S.vol_basis_of(f["off"]) == b} for b in S.VOL_BASIS}
assert vb["vol_mix"] == {"KDP", "MDLZ", "SJM"} and vb["cases_proxy"] == {"MNST"} and vb["vol_pure"] == {"PG", "CHD", "KO", "COCO"} and len(vb["unknown"]) == 16
assert {k[3:] for k, f in F["firms"].items() if (f["off"] or {}).get("mna_or_mix_shift")} == {"KDP", "CHD", "COCO", "PRMB"}
t = D["firms"]["us:KDP"]["tag"]
assert (t["growth"], t["vol_basis"], t["profit"], t["profit_chg"], t["mna_or_mix_shift"]) == ("물량이 이끔", "vol_mix", "구조변화 포함", -6.3, True)
bad(lambda x: x["firms"]["us:PG"]["off"]["m"]["vol"].update(basis="unknown"))
bad(lambda x: x["firms"]["us:MNST"]["off"]["m"]["vol"].update(basis="vol_pure"))      # 계산한 값을 판매량으로
bad(lambda x: x["firms"]["us:KDP"]["off"].update(shift_why=""))
bad(lambda x: x["firms"]["us:KDP"]["off"].pop("mna_or_mix_shift"))

# 2-1) 국내 13곳 공시 대조 목록: 견주기 전에는 미확인, 근거 없이 채우면 걸린다
dc = {k: f["disclosure_check"] for k, f in F["firms"].items() if k.startswith("kr:")}
assert len(dc) == 13 and all(c["status"] == S.KR_TODO and not c["resolved"] and not any(c["items"].values()) for c in dc.values())
kc = lambda x: x["firms"]["kr:004370"]["disclosure_check"]  # noqa: E731
bad(lambda x: kc(x).update(status=S.KR_DONE, resolved=True))
bad(lambda x: (kc(x)["items"].update(price={"v": "값"}), kc(x).update(status=S.KR_PART)))
bad(lambda x: kc(x)["items"].pop("volume"))
bad(lambda x: kc(x).update(order=2))
bad(lambda x: x["firms"]["kr:004370"].update(off=x["firms"]["us:PG"]["off"]))
x = copy.deepcopy(F)
kc(x)["items"]["price"] = {"v": "평균 단가 3% 상승", "ref": "https://dart.fss.or.kr/x", "at": "2026-12-29"}
kc(x)["status"] = S.KR_PART
assert S.check_firms(x) == []
assert S.yoy([["2025.09", 1, 1], ["2026.10", 2, 1]])[1][0] == "2025.09"      # 분기 끝이 하루이틀 밀리는 회사
assert [S.value_of(x, 20) for x in (30, 21, 10, None)] == list(S.VALUE)

# 3) 받기: 전망 칸은 빼고, 못 받은 곳은 비우거나 지난 값을 그대로, 국내 PER 은 추정으로 남긴다
assert D["missing"] == ["kr:007070", "us:ELF"] and len(D["firms"]) == 22 and "us:ELF" not in D["firms"]
pg, ns = D["firms"]["us:PG"], D["firms"]["kr:004370"]
assert pg["q"][-1] == ["2026.09", 1040.0, 140.0] and pg["y"][-1][0] == "2025.12" and ns["y"][-1][0] == "2025.12"
assert pg["per"]["kind"] == "ttm" and pg["per"]["resolved"] and ns["per"]["kind"] == "fwd" and ns["per"]["source_tier"] == "ESTIMATE" and not ns["per"]["resolved"]
assert D["firms"]["kr:004540"]["per"]["v"] is None and D["firms"]["kr:004540"]["tag"]["value"] == "PER 확인 전"
assert pg["px_d"] == "2026-12-28" and pg["m3"] == round((111.9 / 102.8 - 1) * 100, 1)
for x in D["firms"].values():
    assert all(x.get(k) is not None for k in S.FOUR) and all(k in x["per"] for k in S.FOUR)
later = S.build(F, D, NOW + timedelta(hours=30), lambda u: 1 / 0, chart)
assert later["firms"]["us:PG"]["q"] == pg["q"] and later["firms"]["us:PG"]["as_of_timestamp"] == pg["as_of_timestamp"] and "us:PG" in later["missing"]
assert sum(D["link"].values()) == 24 and D["link"]["none"] == 13

# 4) 기관 리포트: 뒤에만 더하고, 달라진 점을 계산하고, 앞 줄을 바꾸면 걸린다
a, b = R["reports"][:2]
assert a["diff_from_prev"] is None and set(b["diff_from_prev"]["added"]) == {"CHD", "ELF", "SJM", "CASY"} and set(b["diff_from_prev"]["removed"]) == {"CL", "STZ"} and b["diff_from_prev"]["same"] == 7
assert b["diff_from_prev"]["reason"] == {"added": "사유 미확인", "removed": "사유 미확인"} and [r["published_at"] for r in (a, b)] == ["2026-11-23", "2026-12-27"] and not (a["resolved"] or b["resolved"] or a["original_read"] or b["original_read"])
was_old = copy.deepcopy(R)
was_old["reports"][1]["diff_from_prev"].pop("reason")
assert S.check_reports(R, was_old) == [], "사유 칸이 없던 옛 줄에 더한 것은 괜찮다"
bad(lambda x: x["reports"][1]["diff_from_prev"]["reason"].update(removed="매력이 줄어서"), R, S.check_reports)
bad(lambda x: x["reports"][1]["diff_from_prev"].pop("reason"), R, S.check_reports)
x = copy.deepcopy(was_old)
x["reports"][1]["report_title"] = "다른 제목"
assert any("지난 리포트 줄" in p for p in S.check_reports(R, x))
for r in R["reports"]:
    assert {"source_org", "report_title", "published_at", "revision_id", "summary_facts", "external_refs_only", "diff_from_prev"} <= set(r)
    assert r["original_read"] or (not r["resolved"] and r["source_tier"] == "media_summary")
new = {"source_org": "BofA", "series": b["series"], "report_title": "시험 발행", "published_at": "2027-03-02", "summary_facts": b["summary_facts"][:1] + ["새 내용이에요."],
       "firms": [x for x in b["firms"] if x != "SJM"] + ["CL"], "external_refs_only": {"memo": "외부 의견이라 옮기지 않아요.", "refs": [{"url": "https://a.example/", "outlet": "시험", "date": "2027-03-02"}]}}
was = json.dumps(R, ensure_ascii=False)
N = S.add_report(R, new, NOW)
assert json.dumps(R, ensure_ascii=False) == was and N["reports"][:-1] == R["reports"], "앞 줄을 건드리지 않는다"
last = N["reports"][-1]
assert last["diff_from_prev"]["added"] == ["CL"] and last["diff_from_prev"]["removed"] == ["SJM"] and last["diff_from_prev"]["facts_added"] == ["새 내용이에요."] and last["revision_id"].endswith("-r3") and not last["resolved"]


def refuse(x, base=N):
    try:
        S.add_report(base, x, NOW)
    except ValueError:
        return
    raise AssertionError("거절해야 해요")


assert last["diff_from_prev"]["reason"]["added"] == "사유 미확인" and S.add_report(R, {**new, "reasons": {"added": "짐작"}}, NOW)["reports"][-1]["diff_from_prev"]["reason"]["added"] == "사유 미확인"
refuse(new)                                                       # 같은 내용을 두 번
refuse({**new, "published_at": "2026-01-01", "firms": ["PG"]})    # 앞선 날짜
refuse({**new, "firms": ["PG", "PG"]}, R)
refuse({**new, "summary_facts": ["목표가 90달러예요"]}, R)
refuse({**new, "external_refs_only": {**new["external_refs_only"], "memo": "목표가 90달러"}}, R)
other = S.add_report(R, {**new, "source_org": "Other Bank"}, NOW)["reports"][-1]
assert other["diff_from_prev"] is None and other["revision_id"].startswith("other-bank-")
bad(lambda x: x["reports"][1]["diff_from_prev"].update(added=[]), R, S.check_reports)
bad(lambda x: x["reports"][1].update(resolved=True), R, S.check_reports)
x = copy.deepcopy(N)
x["reports"][0]["firms"] = ["CL"]
x["reports"][1]["diff_from_prev"] = S.diff_report(x["reports"][0], x["reports"][1])
assert any("지난 리포트 줄" in p for p in S.check_reports(x, R))

# 4-2) 세계 흐름: 출처·합계·풀이가 어긋나면 막는다
bad(lambda x: x["world"]["firms"][0].update(vol=9.0), F, S.check_firms)
bad(lambda x: x["world"]["firms"][3].pop("pend"), F, S.check_firms)
bad(lambda x: x["world"]["costs"].update(source_url=""), F, S.check_firms)
bad(lambda x: x["world"]["insight"].update(flow=[]), F, S.check_firms)
bad(lambda x: x.pop("world"), F, S.check_firms)

# 5) 카테고리 열쇠: 화면·뉴스분야·종목분류·정정 이력·안내가 같은 이름을 쓴다
import corrections  # noqa: E402
import datasync  # noqa: E402
import newsnoise  # noqa: E402
import ownership  # noqa: E402
H, C = (ROOT / "docs/index.html").read_text(encoding="utf-8"), F["category"]
assert C["key"] in corrections.CATS and C["key"] in corrections.PLAN and corrections.CATS[C["key"]] == C["screen"]
assert f'["{C["key"]}","🛒 {C["screen"]}","분석"]' in H and re.search(r'\["산업·수급",\[[^\]]*"staples"\]', H) and re.search(r'const ANA=\[[^\]]*"staples"', H)
assert C["key"] in json.loads((ROOT / "docs/data/about_guide.json").read_text(encoding="utf-8"))["items"]
assert all(datasync.main_only(f"docs/data/staples_{n}.json") for n in ("firms", "reports")) and not datasync.main_only("docs/staples.json")
kr, us, tags = ownership.universe()
assert all(C["tag"] in tags[k[3:]] and k[3:] in (kr if k[:2] == "kr" else us) for k in F["firms"]) and not any(h["name"] in {*kr.values(), *us.values()} for h in F["hold"])
fx = corrections.Facts(date(2026, 12, 29))
for f, fn, *_ in corrections.PLAN[C["key"]]:
    fn(fx, D if f == "staples.json" else F if "firms" in f else R)
assert len(fx.v) > 60

# 6) 뉴스분야 낱말: 걸려야 할 것과 걸리면 안 되는 것
T = json.loads(H[H.index("const TGROUPS=") + 14:H.index("\n  ].map(([n,k,x])")] + "]")
name, kids, rx = next(t for t in T if t[0] == C["news"])
rx = re.compile(rx)
hit = lambda t: bool(rx.search(newsnoise.clean(t, t)))  # noqa: E731
assert kids == ["소비·유통"]
for t in ("생활용품 가격 인상", "코카콜라 음료 판매", "농심 라면 수출 최대", "봉지라면 인기", "새 스낵 출시", "편의점 간편식 경쟁", "인디뷰티 수출", "국제 원당 가격 하락", "코코아 선물 급락", "커피 원두값 상승", "곡물값 안정"):
    assert hit(t), t
for t in ("금리가 오른다면 어떻게", "지금이라면 가능하다", "대학생수 감소", "출생수 반등", "경제과 신설", "스낵컬처 유행", "사과자조금 운영", "고양시 원당역 개통", "원두막 체험"):
    assert not hit(t), t
print("필수 소비재 테스트 통과")
