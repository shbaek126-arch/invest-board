"""허락받은 곳의 구글 뉴스 링크를 원문 주소로 바꾸기(collector/origurl.py, 2026-12-28 사용자 요청)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import origurl as O  # noqa: E402

G = "https://news.google.com/rss/articles/CBMi{}?oc=5"
REAL = "https://www.thebionews.net/news/articleView.html?idxno=1"
item = lambda n, s="더바이오", u=None: {"s": s, "t": f"제목 {n}", "u": u or G.format(n)}  # noqa: E731
go = lambda items, ask, **k: O.fix([{"items": items}], ask=ask, pause=0, **k)[0]  # noqa: E731

# 1) 구글 뉴스의 답에서 원문 주소를 읽는다
ANS = ')]}\'\n\n[["wrb.fr","Fbv4je","[\\"garturlres\\",\\"https://www.thebionews.net/news/articleView.html?idxno\\\\u003d1\\",1]",null,null,null,"generic"],["di",15]]'
assert O.read_answer(ANS) == REAL and O.read_answer(")]}'\n\n[[\"er\",null]]") is None and O.read_answer("<html>") is None
# 2) 허락받은 곳만 바꾸고, 다른 매체와 이미 원문인 기사는 묻지도 않는다
asked = []
rows = [item(1), item(2, "다른매체"), item(3, u=REAL)]
assert go(rows, lambda u: asked.append(u) or REAL) == 1 and len(asked) == 1
assert rows[0]["u"] == REAL and "news.google.com" in rows[1]["u"] and rows[2]["u"] == REAL
# 3) 그 언론사 사이트가 아니거나 못 받으면 그대로 두고, 세 번 이어서 실패하면 멈춘다
for bad in ("https://thebionews.net.evil.example/1", "https://notthebionews.net/1", "javascript:alert(1)//thebionews.net", None):
    r = [item(1)]
    assert go(r, lambda u, b=bad: b) == 0 and r[0]["u"] == G.format(1), bad


def boom(u):
    asked.append(u)
    raise OSError("429")


asked.clear()
assert go([item(n) for n in range(9)], boom) == 0 and len(asked) == 3
# 4) 한 번에 정해진 건수까지만
r = [item(n) for n in range(5)]
assert go(r, lambda u: REAL, limit=2) == 2 and sum(x["u"] == REAL for x in r) == 2
# 5) 같은 매체의 같은 제목은 한 번만 묻고, 안쪽의 관련 기사와 다른 모양의 자료(bio_news)도 함께 바꾼다
asked.clear()
w, b = {"news": [{"s": "x", "u": "", "rel": [item(1)]}]}, {"items": [{"source": "더바이오", "title": "제목 1", "source_url": G.format("다름")}]}
assert O.fix([w, b], ask=lambda u: asked.append(u) or REAL, pause=0) == (2, 0) and len(asked) == 1
assert w["news"][0]["rel"][0]["u"] == b["items"][0]["source_url"] == REAL
b["items"].append({"source": "더바이오", "title": "제목 1", "source_url": G.format(7)})
assert O.fix([b], ask=boom, pause=0) == (1, 0)
print("원문 주소 바꾸기 테스트 통과")
