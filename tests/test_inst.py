"""세계 기관 보유종목: 소개·자산 순위 자료와 13F 단위·지분율 고치기 회귀 테스트 (2026-12-27 사용자 요청)"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
import holdings13f as H  # noqa: E402
from boardcheck import DIRECT  # noqa: E402

J = json.loads((ROOT / "docs/data/inst_profile.json").read_text(encoding="utf-8"))
F, S = J["filers"], {s["id"]: s for s in J["sources"]}
assert set(F) == {n for n, _ in H.FILERS}, "13F 기관과 소개가 짝이 맞아야 해요"
kinds = {k for k, _ in J["kinds"]}
for n, x in F.items():
    assert len(n) <= 10 and 0 < len(x["desc"]) <= 12, f"{n}: 소개는 12자까지 ({x['desc']})"
    assert x["kind"] in kinds and "버핏" not in x["desc"] and "달리오" not in x["desc"], n
    assert not DIRECT.search(x.get("note", "")), n
    if x.get("asset"):
        assert x["asset"]["src"] in S and x["asset"]["v"] > 0 and x["asset"]["what"], n
for s in S.values():
    assert all(s.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")) and isinstance(s["resolved"], bool), s["id"]
    assert s["source_tier"] != "media_summary" or s["resolved"] is False, "언론이 옮긴 값은 확정으로 두지 않아요"
for r in J["ranks"]:
    v = [x[2] for x in r["rows"]]
    assert len(v) == 20 and v == sorted(v, reverse=True) and r["src"] in S and len({x[0] for x in r["rows"]}) == 20, r["id"]

# 천 달러로 낸 공시만 고치고, 두 번 불러도 한 번만
q = lambda px, total: {"total": total, "top": {str(i): [p * 100, 100, "", ""] for i, p in enumerate(px)}}
a = H.fix_unit(H.fix_unit(q([0.4, 0.2, 0.05, 0.9, 0.3], 185)))
assert a["total"] == 185000 and a["top"]["0"][0] == 40000, a
assert H.fix_unit(q([0.4, 0.2, 0.05, 0.9, 0.3], 185000))["total"] == 185000, "합계만 이미 고친 옛 분기"
assert H.fix_unit(q([40, 20, 5, 0.5, 300], 36550))["total"] == 36550

h = lambda c, s, t="X": {"cusip": c, "stake": s, "ticker": t}
R = [{"name": "블랙록", "holds": [h("a", 53.7), h("b", 7.0), h("d", 1.0, "BRK/B")]}, {"name": "버크셔 해서웨이", "holds": [h("a", 1.0), h("c", 45.0), h("e", 300.0)]}]
H.drop_bad_stake(R)
assert [["stake" in x for x in r["holds"]] for r in R] == [[False, True, False], [False, True, False]], R
print(f"세계 기관 소개·자산 순위 테스트 통과 (기관 {len(F)}곳, 순위 {len(J['ranks'])}개)")
