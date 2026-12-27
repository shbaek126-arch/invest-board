"""🏢 회사 프로필 항목별 인사이트(profiledeep.py): 빠진 칸·출처·말투 검사, 주가 반응 계산, 채울 순서, 화면·장부·자료 브랜치 연결.
python3 tests/test_profile_deep.py"""
import copy
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import corrections as C  # noqa: E402
import datasync  # noqa: E402
import profiledeep as D  # noqa: E402

assert not D.check()
doc = D.load(D.DIR / "kr_457190.json")


def broken(fn, want):
    d = copy.deepcopy(doc)
    fn(d["sec"]["plants"][0], d)
    bad = D.check_one(d)
    assert any(want in x for x in bad), (want, bad)


def fact(c, k):
    return next(f for f in c["facts"] if f["k"] == k)


broken(lambda c, d: c["facts"].remove(fact(c, "완공 예정")), "'완공 예정' 칸이 없음")
broken(lambda c, d: fact(c, "위치").pop("src"), "출처가 없음")
broken(lambda c, d: fact(c, "위치").update(src=["zz"]), "목록에 없음")
broken(lambda c, d: fact(c, "예상 매출").update(v="아직 몰라요.", resolved=False), "확인 전인데")
broken(lambda c, d: c["out"].pop("holder"), "회사와 주주에게 돌아가는 것")
broken(lambda c, d: c.update(risk=[]), "리스크가 없음")
broken(lambda c, d: c.pop("step"), "공장 단계")
broken(lambda c, d: c["out"].update(expect="지금 사세요."), "권유로 들리는 말")
broken(lambda c, d: d["sec"].pop("people"), "카드가 없음")

# 주가 반응: 발표 전날 종가가 기준. 자료가 모자라면 만들지 않아요
ch = [["2026-01-0%d" % i, v] for i, v in enumerate([100, 100, 110, 105, 90, 95, 120], 1)]
r = D.react(ch, "2026-01-03")
assert r["base"] == ["2026-01-02", 100] and r["after"] == [[1, "2026-01-03", 10.0], [5, "2026-01-07", 20.0]] and r["last"][2] == 20.0, r
assert D.react(ch, "2026-01-01") is None and D.react(ch, "2026-02-01") is None and D.react([], "2026-01-03") is None

# 채울 순서: 감시 종목 먼저, 이미 있고 새 보고서가 없으면 빼요
co = lambda c, *t: {"mk": "kr", "code": c, "name": c, "tags": list(t), "src": {"main": {"rcp": "1"}}, "events": []}  # noqa: E731
items = [co("000001", "큰회사"), co("000002", "발굴"), co("000003", "감시"), co("000004", "감시")]
idx = {"kr:000004": {"t": "2026-12-27T00:00:00+09:00", "sig": D.sig_of(items[3])}}
todo, left = D.pick(items, idx, 2)
assert [x[0] for x in todo] == ["kr:000003", "kr:000002"], todo
idx["kr:000004"]["sig"] = "옛것"
assert "kr:000004" in [x[0] for x in D.pick(items, idx, 4)[0]]

# main 에만 두는 폴더, 정정 장부, 화면의 칸 이름
assert datasync.main_only("docs/profile_deep/kr_457190.json") and not datasync.main_only("docs/profile.json")
assert any(p[0] == "profile_deep/index.json" for p in C.PLAN["profile"])
F = C.Facts(C.datetime.now(C.timezone.utc).date() if hasattr(C, "timezone") else C.datetime.now().date())
C._deep(F, D.load(D.DIR / "index.json"))
assert any("완공 예정" in k for k in F.v)
html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
sec = re.search(r"const PD_SEC=\[(.*?)\];", html).group(1)
assert re.findall(r'\["(\w+)","\S+ ([^"]+)"\]', sec) == [(k, v[0]) for k, v in D.SEC.items()]
assert re.findall(r'\["(\w+)"', re.search(r"const PD_OUT=\[(.*?)\];", html).group(1)) == list(D.OUT)
assert re.findall(r'"([^"]+)"', re.search(r"const PD_STEP=\[(.*?)\];", html).group(1)) == D.STEPS
tips = (ROOT / "docs" / "tips.js").read_text(encoding="utf-8")
for b in set(re.findall(r'class="pdt[^"]*">([^<]+)</i>', html)):
    assert f'[".pdt", /^{b}$/' in tips, b
print("항목별 인사이트 시험 통과")
