"""🩺 산업 진단(industry.py): 자료 점검, 한 매체로 '주된 까닭'을 세우지 못함, history 는 뒤에만, 화면·장부 연결.
python3 tests/test_industry.py"""
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import industry as I  # noqa: E402
import corrections as C  # noqa: E402
import datasync  # noqa: E402

doc = I.load("industry_ai.json")
assert I.check(doc, I.head()) == [], I.check(doc, I.head())
assert {"수소", "반도체", "2차전지", "전고체 배터리"} <= set(doc["items"])


def broken(fn, want, prev=None):
    d = copy.deepcopy(doc)
    fn(d["items"]["수소"])
    P = I.check(d, prev)
    assert any(want in p for p in P), (want, P)


def one_outlet(it):
    s = next(iter(it["causes"]["infra"]["points"]))["src"]
    it["causes"]["infra"].update(weight="주된 까닭", points=[{"t": "한 곳", "src": s[:1]}])


broken(one_outlet, "2곳 이상")
broken(lambda it: it["causes"].pop("policy"), "여섯 갈래")
broken(lambda it: it["causes"]["cost"].update(points=[]), "근거가 없으면")
broken(lambda it: it["metrics"][0].pop("max_age_hours"), "max_age_hours")
broken(lambda it: it["sources"]["s2"].update(status="VERIFIED"), "VERIFIED")
broken(lambda it: it["sources"]["s2"].update(read="검색 결과만"), "본문을 열지 않은")
broken(lambda it: it["say"].append("값(원)은 이래요."), "음성 문장")
broken(lambda it: it.update(answer="지금 사세요"), "권유")
broken(lambda it: it["history"].insert(0, {"t": "x", "state": "확대", "note": "끼워 넣기"}), "history", doc)
d = copy.deepcopy(doc)
d["items"].pop("수소")
assert any("통째로" in p for p in I.check(d, doc))

page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
for s in I.STATES:   # 화면에 상태·갈래가 모두 있음
    assert f'"{s}":' in page[page.index("const ID_ST="):][:200], s
for c in I.CAUSES:
    assert f"{c}:" in page[page.index("ID_C={"):][:260], c
topics = re.findall(r'\["([^"]+)","', page[page.index("const TOPICS=["):page.index("].map(([n,r])")])
assert all(t in topics for x in doc["items"].values() for t in x["topics"])
assert "docs/industry_ai.json" in datasync.MAIN_ONLY and '"/industry_ai.json"' in (ROOT / "relay/worker.js").read_text(encoding="utf-8")
assert any(f[0] == "industry_ai.json" for f in C.PLAN["industry"])
from datetime import datetime  # noqa: E402
F = C.Facts(datetime(2027, 1, 10))
C._industry(F, doc)
assert any("산업 진단 판정" in k for k in F.v) and any("산업 진단 숫자" in k for k in F.v)
assert set(I.digest()) == set(doc["items"]) and json.dumps(I.digest(), ensure_ascii=False)
print("산업 진단 테스트 통과")
