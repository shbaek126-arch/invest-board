"""허락 → 등록 → 수집 순서(collector/permits.py, 2026-12-24 사용자 요청)"""
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import permits as P  # noqa: E402

B = P.base()
IT = dict(name="새신문", kind="언론사", sites=["new.example"], scope="제목·앞부분·링크", how="메일 답장", granted="2026-12-24")
doc = lambda *a: {"items": [dict(IT, **x) for x in a]}  # noqa: E731

# 1) 지금 저장소가 통과하고, 처음 있던 출처 목록은 늘지 않는다
assert not P.problems(json.loads(P.LIST.read_text(encoding="utf-8")), P.current(), B)
assert any("늘었어요" in x for x in P.problems(doc(), {}, B | {"a.example", "b.example"}))
# 2) 등록하지 않은 새 출처는 막히고, 등록하면 통과한다(아래 주소 포함, 비슷한 이름은 아님)
assert P.problems(doc(), {"new.example": "feeds.txt"}, B) and not P.problems(doc({}), {"news.new.example": "feeds.txt"}, B)
assert P.problems(doc({}), {"notnew.example": "feeds.txt"}, B) and P.problems(doc(), {"tg:newroom": "channels.txt"}, B)
assert not P.problems(doc({"sites": ["tg:newroom"], "kind": "텔레그램"}), {"tg:newroom": "channels.txt"}, B)
assert P.ok("yna.co.kr") and P.ok("tg:coinnesskr") and not P.ok("new.example") and not P.ok("tg:newroom")
# 3) 빈칸·다른 종류·개인 연락처·겹침은 막는다
for x in ({"scope": ""}, {"kind": "블로그"}, {"how": "a@b.co 답장"}, {"how": "010-1234-5678"}, {"granted": "12월"}):
    assert P.problems(doc(x), {}, B), x
assert P.problems(doc({}, {}), {}, B)
# 4) 기한이 지난 허락은 쓰지 않는다
old, P.LIST = P.LIST, Path("/tmp/permits_test.json")
P.LIST.write_text(json.dumps(doc({"until": "2026-12-31"})), encoding="utf-8")
assert P.permitted(date(2026, 12, 31)) == {"new.example"} and not P.permitted(date(2027, 1, 1)) and not P.permitted(date(2026, 12, 23))
P.LIST.unlink()
P.LIST = old
# 5) 주소에서 출처 찾기
assert P.key("https://news.google.com/rss/search?q=site:mt.co.kr+(%EC%A6%9D)+when:1d") == "mt.co.kr"
assert P.key("https://news.google.com/rss/search?q=site:reuters.com/business/x+when:3d") == "reuters.com" and P.key("https://www.a.example/rss") == "a.example"
print("ok 허락받은 출처")
