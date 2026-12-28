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
# 6) 제목·링크·출처만 남기기로 한 곳은 지운 글의 낱말(kw)도 남기지 않는다
import types  # noqa: E402
try:
    import feedparser  # noqa: F401, E402
except ImportError:
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import collect as C  # noqa: E402
LONG = "오늘 시장에서 여러 소식이 나왔다. " * 8 + "반도체와 비트코인 이야기도 우려와 함께 나왔다."
it = lambda u: C.trim({"id": "rss:1", "title": "오늘 소식", "summary": LONG, "url": u, "link": "", "source": "x"}, "가상자산")  # noqa: E731
a, b = it("https://blockchaintoday.co.kr/news/articleView.html?idxno=1"), it("https://a.example/1")
assert a["kw"] == [] and a["summary"] == b["summary"] == "" and a["market"] == "가상자산" and b["kw"], (a, b)
assert P.no_kw("https://www.blockchaintoday.co.kr/x") and not P.no_kw("https://notblockchaintoday.co.kr/x") and not P.no_kw("")
# 7) 시간대 없이 적은 국내 사이트의 시각은 한국 시간, 시간대가 있거나 해외 사이트면 그대로
import time as T  # noqa: E402
p = T.strptime("2026-12-20 09:43:00", "%Y-%m-%d %H:%M:%S")
assert C.when_of("2026-12-20 09:43:00", p, "https://blockchaintoday.co.kr/rss").isoformat() == "2026-12-20T00:43:00+00:00"
assert C.when_of("Sun, 20 Dec 2026 09:43:00 GMT", p, "https://a.co.kr/rss").hour == 9 and C.when_of("2026-12-20 09:43:00", p, "https://a.com/rss").hour == 9
print("ok 허락받은 출처")
