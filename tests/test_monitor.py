"""분석 묶음·세 항목 읽는 법(monitor_guide.json)·뉴스분야 묶음"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import boardcheck  # noqa: E402
import corrections as C  # noqa: E402
import news_brief as N  # noqa: E402

page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
cut = lambda a, b: page[page.index(a) + len(a):page.index(b, page.index(a))]  # noqa: E731

# 1) 모든 분석 항목이 묶음 하나에만 들어 있다
G = json.loads(cut("const AGRP=", ";\n"))
cats = re.findall(r'\["(\w+)","[^"]+","분석"\]', page)
cats.remove("gls")  # 경제용어는 수집 자료가 아니라 사전 화면이에요
flat = [k for _, L in G for k in L]
assert [g[0] for g in G] == ["거시·해석", "산업·수급", "종목·기업·검증", "디지털자산", "모의투자 연습"]
assert sorted(flat) == sorted(cats + ["gls"]), set(flat) ^ set(cats)
D = dict(G)
assert D["디지털자산"] == ["crypto", "xrp"] and D["모의투자 연습"] == ["vinv", "my_pattern_chart"]  # 모의투자는 따로(2026-12-28), 내패턴_챠트도 여기로(2026-12-31 사용자 요청)
assert set(json.loads(cut("const ANA=", ";"))) == set(cats) | {"gls", "permit"}  # 허락받은 출처(permit)는 분석이 아니라 출처 목록
assert "실제 코인·종목 매매가 아닌 가설 검증·모의투자 연습 도구" in page and "api/vpf" in page
assert "가상" + "투자" not in page.replace("가상투자자", "")  # 이름은 모의투자 하나로만(2026-12-28 사용자 요청)

# 2) 세 항목: 칸이 다 있고, 숫자·권유가 없고, 준비 중은 값 없이 표시
j = json.loads((ROOT / "docs/data/monitor_guide.json").read_text(encoding="utf-8"))
assert [x["id"] for x in j["items"]] == ["liq", "policy", "earn"]
for x in j["items"]:
    assert all(x.get(k) for k in ("name", "ask", "as_of_timestamp", "max_age_hours", "source_tier", "source_url")), x["id"]
    assert len(x["risk"]) >= 3 and all(r["when"].endswith("때") and r["then"] for r in x["risk"]) and len(x["next"]) >= 3
    text = json.dumps([x["ask"], x["risk"], x["next"], [[f.get(k) for k in ("need", "now", "lack", "late")] for f in x["feeds"]]], ensure_ascii=False)
    assert not boardcheck.DIRECT.search(text) and not re.search(r"목표가|\d", text.replace("1년", "")), x["id"]
    for f in x["feeds"]:
        assert f["state"] in ("linked", "planned")
        if f["state"] == "planned":
            assert f["resolved"] is False and f["source_tier"] == "PENDING_SOURCE" and f["need"] and "v" not in f
            assert f["now"].endswith("요.") and f["lack"].endswith("요."), f["id"]   # 지금 상황과 없어서 못 보는 것(2026-12-24 사용자 요청)
    # 짧은 한 줄마다 뜻·이렇게 되면·판단에 쓰는 법(2026-12-27 사용자 요청)
    assert all(len(r.get("judge") or "") >= 20 for r in x["risk"]) and len(x["next_if"]) == len(x["next"]), x["id"]
    two = lambda L: len(L) >= 2 and all(o["when"] and o["then"].endswith("요.") for o in L)  # noqa: E731
    assert all(two(o) for o in x["next_if"])
    R_ = x["reads"]
    for f in x["feeds"]:
        for k in f.get("cards") or ([f.get("rows") or f["id"]] if f["state"] == "linked" else []):
            r = R_[k]
            assert len(r["mean"]) >= 40, k
            if k == "banks":   # 결정마다 풀이가 event_ai.json 에 따로 있어요
                continue
            assert two(r["flow"]) and r["judge"], k
            if f.get("cards"):
                assert set(r["so"]) == set(r["judge"]) == {"high", "mid", "low"}, k
            assert not re.search(r"\d", json.dumps([r.get("so"), r["flow"], r["judge"]], ensure_ascii=False).replace("1년", "")), k
    assert not boardcheck.DIRECT.search(json.dumps([R_, x["next_if"], x.get("take"), x.get("combo"), x.get("docs"), x.get("doc_kinds")], ensure_ascii=False)), x["id"]
    if x.get("take"):
        assert x["take"]["points"] and x["take"]["judge"] and x["take"]["as_of_timestamp"] and x["take"]["max_age_hours"] <= 96
    if x.get("doc_kinds"):
        assert x["doc_kinds"][-1]["rx"] == "." and all(d["t"] and d["mean"] and d["so"] for d in x["doc_kinds"] + list(x["docs"].values()))
    assert x["name"] == C.CATS[x["id"]]
    F = C.Facts(__import__("datetime").date(2026, 12, 23))
    C.PLAN[x["id"]][0][1](F, j)
    T_ = x.get("tracks") or []
    assert len(F.v) == len(x["risk"]) + len(x["feeds"]) + len(T_)
    for t in T_:   # 진행 중인 법안: 출처 네 칸·단계·확인할 점, 끝나기 전에는 확정으로 적지 않는다
        assert all(t.get(k) for k in ("name", "stage", "fact", "what", "korea", "check", "gap", "as_of_timestamp", "max_age_hours", "source_tier")), t["id"]
        assert t["source_url"].startswith("https://") and t["resolved"] is False and two(t["flow"]) and t["judge"] and not boardcheck.DIRECT.search(json.dumps(t, ensure_ascii=False)), t["id"]

# 3) 뉴스분야 묶음: 음성 쪽 낱말과 같고, 있는 분야만 묶는다
T = json.loads(cut("const TGROUPS=", "\n  ].map(([n,k,x])") + "]")
assert [t[0] for t in T] == ["반도체·AI", "배터리·에너지", "수소·모빌리티", "금리·정책·규제", "원자재·환율", "필수소비재·유통"]
assert [[n, x] for n, k, x in T if not k] == [[n, r] for n, _, r in N.GROUPS]
assert {c for _, k, _ in T for c in k} <= {n for n, _, _ in N.TOPICS} and "전고체 배터리" in T[1][1]
assert len({s for _, s, _ in N.TOPICS + N.GROUPS}) == len(N.TOPICS + N.GROUPS)
for title, want in [("한은, 기준금리 동결", {"금리·정책·규제"}), ("원/달러 환율 급등", {"원자재·환율"}), ("美 반도체 관세 검토", {"금리·정책·규제"}),
                    ("국제유가 하락", {"원자재·환율"}), ("유가증권시장 상장", set()), ("유가족 면담", set()), ("관세청 직원 채용", set()),
                    ("주방세제 할인", set()), ("현금값 논란", set()), ("신라면 출시", set()), ("Fed holds interest rate", {"금리·정책·규제"})]:
    assert {n for n, _, _ in N.GROUPS if N.TOPIC_RX[n].search(title)} == want, title
print("ok 분석 묶음·세 항목·뉴스분야")
