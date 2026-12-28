"""🧭 전체 산업 흐름·테마 형성(collector/themeflow.py, docs/flow_ai.json) 회귀 테스트 (2026-12-28 사용자 요청)"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
import corrections as C  # noqa: E402
import datasync  # noqa: E402
import industry  # noqa: E402
import themeflow as F  # noqa: E402
import themes as T  # noqa: E402

doc, cat = F.load("flow_ai.json"), F.load("industry_ai.json")["catalog"]
page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
tips = (ROOT / "docs/tips.js").read_text(encoding="utf-8")

# 1) 단계 판정: 보통 종목보다 얼마나 더 움직였는지(%p)
for a, want in [((4, 1, 0, 0, 9), "새로 움직임"), ((0, 8, 0, 0, 9), "퍼지는 중"), ((-1, 8, 0, 0, 9), "오른 뒤 쉼"), ((0, 1, 0, 9, 9), "일부 종목만"),
                ((0, -8, 0, 0, 9), "식는 중"), ((0, -1, 12, 0, 9), "식는 중"), ((1, 1, 1, 1, 9), "잠잠"), ((9, 9, 9, 0, 3), "자료 부족"), ((None, 9, 9, 0, 9), "자료 부족")]:
    assert F.stage(*a) == want, (a, want)

# 2) 계산과 기록: 시장이 다 같이 오른 몫은 빠지고, 단계가 바뀐 날만 뒤에 더해요
codes = [f"{i:06d}" for i in range(20)]
themes = {"groups": [{"name": "반도체", "themes": [{"no": 14, "name": "가", "codes": codes[:5]}, {"no": 12, "name": "나", "codes": codes[5:8]}]},
                     {"name": "신규상장·스팩", "themes": [{"no": 1, "name": "스팩", "codes": codes}]}]}
perf = lambda d, w, m: {"asof": d, "stocks": {c: [5 + (w if i < 5 else 0), 5 + (m if i < 5 else 0), 5, None, None] for i, c in enumerate(codes)}}  # noqa: E731
a = F.build(themes, perf("20261224", 1, 9), {})
assert a["themes"]["14"]["st"] == "퍼지는 중" and a["themes"]["14"]["m"] == 9 and a["themes"]["12"]["st"] == "자료 부족" and "1" not in a["themes"] and a["log"] == []
assert a["industries"]["반도체"]["n"] == 8 and a["industries"]["게임"]["st"] == "자료 부족"
b = F.build(themes, perf("20261228", -1, 9), a)
assert [(x["d"], x["id"], x["from"], x["to"]) for x in b["log"] if x["kind"] == "테마"] == [("2026-12-28", "14", "퍼지는 중", "오른 뒤 쉼")]
c = F.build(themes, perf("20261229", -1, 9), b)
assert c["log"] == b["log"] and c["themes"]["14"]["since"] == "2026-12-28" and c["started"] == "2026-12-24"
assert F.build(themes, perf("20261229", 1, 9), c)["log"] == c["log"], "같은 날 자료로 다시 돌면 기록하지 않아요"
assert all(a[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url"))
noon = F.datetime.fromisoformat("2026-12-29T13:27:00+09:00")
assert F.build(themes, perf("20261229", 1, 9), {}, noon)["as_of_timestamp"] == "2026-12-29T13:27:00+09:00", "아직 오지 않은 마감 시각을 적지 않아요"
assert F.midday({"asof": "20261229", "updated": "2026-12-29T04:27:00+00:00"}) and not F.midday({"asof": "20261229", "updated": "2026-12-29T07:10:00+00:00"})
import perf as P  # noqa: E402
at = lambda t: F.datetime.fromisoformat(f"2026-12-28T{t}:00+09:00")  # noqa: E731
assert not P.fresh("2026-12-28T04:48:48+00:00", at("16:03")), "낮에 받았어도 마감 뒤에는 다시 받아요"
assert P.fresh("2026-12-28T07:05:00+00:00", at("16:13")) and P.fresh("2026-12-28T04:48:48+00:00", at("14:00")), "마감 뒤 한 번 받으면 되풀이하지 않아요"
assert set(F.MAP) == {x["id"] for x in cat}, "산업 명단을 바꾸면 MAP 도 함께"

# 3) 소식 인사이트 형식
assert F.check(doc, None, cat) == []


def broken(fn):
    d = copy.deepcopy(doc)
    fn(d["issues"][0], d)
    return "\n".join(F.check(d, doc, cat))


assert "본문을 열지 않은" in broken(lambda x, d: x["sources"]["s1"].update(read="검색 결과만"))
assert "2곳 이상" in broken(lambda x, d: x["fact"].update(src=["s1"]))
assert "'공식 확인'은" in broken(lambda x, d: next(c for c in x["companies"] if not any(i.startswith("d") for i in c["src"])).update(rel="공식 확인"))
assert "권유로 읽힐" in broken(lambda x, d: x["view"].update(text="지금 매수하세요"))
assert "flow(둘 이상)" in broken(lambda x, d: x["invest"].update(flow=x["invest"]["flow"][:1]))
assert "history 줄을" in broken(lambda x, d: x["history"][0].update(note="고침"))
assert "통째로 빠졌" in broken(lambda x, d: d["issues"].pop(1))
assert "음성 문장" in broken(lambda x, d: x["say"].append("늘었어요(30%)"))
assert "번호는" in broken(lambda x, d: d["themes"][0].update(no=14))
assert "넣은 까닭" in broken(lambda x, d: d["themes"][0]["notes"].popitem())
assert {x["group"] for x in doc["issues"]} == {x["group"] for x in cat}, "여섯 산업군마다 소식이 하나는 있어야 해요"
g0 = doc["issues"][0]["group"]   # 한 산업군에 소식이 여럿일 수 있어서 그 산업군의 소식을 모두 빼고 봐요
assert len(F.order(doc, cat)) == 6 and F.order({"issues": [x for x in doc["issues"] if x["group"] != g0]}, cat)[0] == g0

# 4) 보드가 더한 테마: 시세 있는 종목만 넣고, 넷보다 적으면 넣지 않아요
t0 = doc["themes"][0]
S = {c: ["회사", 100, 1.0, 1, 1, "코스닥"] for c in t0["codes"]}
G = {}
assert T.add_board(G, S) >= 1 and G[t0["group"]][0]["by"] == "board" and set(G[t0["group"]][0]["notes"]) == set(G[t0["group"]][0]["codes"])
assert T.add_board({}, dict(list(S.items())[:3])) == 0

# 5) 이어진 곳
assert "docs/flow_ai.json" in datasync.MAIN_ONLY and "docs/theme_flow.json" not in datasync.MAIN_ONLY
worker = (ROOT / "relay/worker.js").read_text(encoding="utf-8")
assert worker.count('"/flow_ai.json"') == 2 and '"/theme_flow.json"' in worker and "|flow_ai|" in page
assert "themeflow.py --build" in (ROOT / ".github/workflows/perf.yml").read_text(encoding="utf-8")
assert any(f[0] == "flow_ai.json" for f in C.PLAN["industry"])
assert f"TF_OLD={F.OLD_DAYS}" in page
for s in F.STAGES + F.VIEWS + F.REACH:
    assert f'"{s}"' in page, s
for s in F.STAGES + F.VIEWS + F.RELS + tuple("파급력 " + r for r in F.REACH):
    assert f'[".idst", /^{s}/' in tips, f"뜻 창에 없음: {s}"
for s, n in (("새로 움직임", "3%p"), ("퍼지는 중", "7%p"), ("일부 종목만", "8%p")):
    assert n in next(x for x in tips.split("\n") if f"/^{s}/" in x) and F.CUT == {"w": 3, "m": 7, "q": 10, "gap": 8}, "기준 숫자를 바꾸면 뜻 창도 함께"
assert json.dumps(F.digest(), ensure_ascii=False) and industry.FIRST
print(f"전체 흐름·테마 형성 테스트 통과 (소식 {len(doc['issues'])}건, 더한 테마 {len(doc['themes'])}개)")
