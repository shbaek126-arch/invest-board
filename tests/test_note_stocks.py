"""비서 노트·확인 보고의 종목 나누기 회귀 테스트 (2026-12-25).   python3 tests/test_note_stocks.py"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import briefing  # noqa: E402
import checks  # noqa: E402
import factbase  # noqa: E402

W = {"items": [{"id": "1", "name": "가나전자", "status": "current"}, {"id": "2", "name": "다라바이오", "status": "current"},
               {"id": "005930", "name": "삼성전자", "status": "current"}, {"id": "9", "name": "옛종목", "status": "past"}]}
row = lambda i, n, **k: {"id": i, "name": n, "text": f"{n}는 조용했어요.", "check": "", **k}
good = {"headline": "코스피 상승", "stocks": [row("1", "가나전자", check="가나전자 공시"), row("2", "다라바이오"), row("005930", "삼성전자")],
        "focus": [{"name": "가나전자", "why": "삼성전자와 함께 올랐어요."}]}
assert factbase.note_stocks(good, W) == []
bad = json.loads(json.dumps(good))
bad["stocks"] = [row("1", "가나전자", text="가나전자와 다라바이오가 올랐어요.")]
bad["headline"] = "가나전자 급등"
bad["todo"] = [{"what": "가나전자와 다라바이오 수급"}]
where = [w for w, _ in factbase.note_stocks(bad, W)]
assert where.count("stocks") == 2 and "stocks 가나전자" in where and "headline" in where and "todo" in where, where
assert "stocks" in briefing.NOTE_GUIDE and "한 문장에 한 종목만" in checks.HOW

# 종목별 확인할 것은 가장 최근 노트 것만, check 가 빈 종목은 빼요
with tempfile.TemporaryDirectory() as t:
    D = Path(t)
    day = checks.TODAY.isoformat()
    old = {"date": day, "stocks": [row("1", "가나전자", check="옛 확인"), row("2", "다라바이오", check="옛 확인")]}
    (D / "advisor.json").write_text(json.dumps({"notes": [{"date": day, "todo": [{"what": "환율"}], **good}, old]}, ensure_ascii=False), encoding="utf-8")
    checks.D, checks.OUT = D, D / "checks_ai.json"
    got = [(x["src"], x["ref"], x["ask"]) for x in checks.gather()]
    assert [g for g in got if g[0] == "advisor-stock"] == [("advisor-stock", "1", "가나전자 공시")], got
    assert checks.pick(16)[0][-1]["src"] == "advisor-stock"  # 시장 확인이 먼저
print("비서 노트 종목 나누기 테스트 통과")

# 지켜볼 것마다 뜻·조건·판단이 있어야 해요(2026-12-27 사용자 요청)
full = {"name": "높은 금리", "why": "10년 금리가 높아요.", "so": "이자가 비싸요.", "flow": [{"when": "더 오르면", "then": "부담이 커져요."}, {"when": "내리면", "then": "부담이 줄어요."}], "judge": "빚의 이자를 견줘요."}
assert factbase.thin({"watch": [full], "focus": [full], "early": [{"name": "a", "why": "b", "judge": "c"}]}) == []
assert [w for w, _ in factbase.thin({"watch": [{"name": "금리", "why": "올랐어요."}, dict(full, flow=full["flow"][:1])], "early": [{"name": "로봇", "why": "b"}]})] == ["watch.금리", "watch.높은 금리", "early.로봇"]
import briefing  # noqa: E402
assert briefing.SCHEMA["properties"]["watch"]["items"]["required"] == ["name", "why", "so", "flow", "judge", "basis"]
assert briefing.SCHEMA_INSIGHT["properties"]["early"]["items"]["required"] == ["name", "why", "judge", "basis"] and "focus 에는" in briefing.NOTE_GUIDE
print("ok 뜻·조건·판단 칸")
