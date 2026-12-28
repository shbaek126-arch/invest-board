"""남의 글은 제목·출처·원문 링크만 (2026-12-28 사용자 결정). 네트워크 없음.
- 받은 글을 비우고 낱말(kw)만 남기기, 전에 남긴 앞부분 지우기, 기자 이름표 떼기, 두 번 돌려도 같은지
- 화면이 기사 글을 그리지 않고 제목 낱말로 만든 꼬리표만 붙이는지
- 텔레그램이 옮겨 온 기사는 언론사 원문으로, 여러 기사를 묶은 글은 텔레그램 글로"""
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
try:
    import feedparser  # noqa: F401
except ImportError:
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import collect as C  # noqa: E402
import crypto  # noqa: E402
import excerpt as X  # noqa: E402
import insights  # noqa: E402
import watch  # noqa: E402
import xrp  # noqa: E402

LONG = "정부가 내년 예산안을 발표하고 여러 부처의 계획을 함께 설명했다. " * 3 + "이 자리에서 배터리 산업 지원과 SK하이닉스 투자 계획도 나왔고 시장에서는 우려가 커졌다."


def art(**k):
    return {"id": "rss:1", "title": "내년 예산안 발표", "summary": LONG, "url": "https://a", "link": "", "time": "2026-12-24T00:00:00+00:00"} | k


# 1) 길이와 낱말
a = C.trim(art(), "경제")
assert a["summary"] == "", a
assert "배터리" in a["kw"] and "우려" in a["kw"] and all(len(w) <= X.WORD_MAX for w in a["kw"]), a["kw"]
assert insights.sectors_of(X.text(a)) == insights.sectors_of(a["title"] + " " + LONG)
assert X.shorten(dict(a)) == a
old = X.shorten(art(summary="[멕시코=홍길동 특파원] 배터리 공장을 새로 짓는다고…", kw=["우려"]))  # 전에 남겨 둔 앞부분
assert old["summary"] == "" and "배터리" in old["kw"] and "우려" in old["kw"], old
assert C.trim(art(title="[멕시코=홍길동 특파원] 새 공장 착공"), "경제")["title"] == "새 공장 착공"
for t, src, want in json.loads((Path(__file__).parent / "news_titles.json").read_text(encoding="utf-8")):  # 화면(src/news)과 같은 답
    assert X.headline(t, src) == (want or ""), (t, X.headline(t, src))
bad = X.shorten(art(byline="홍길동 특파원", leadExcerpt=LONG, summaryBullets=[LONG], telegramMirrorText=LONG))
assert not set(bad) & set(X.DROP), bad
assert "저작권자" not in X.clip("짧은 글 <저작권자 (c) 연합인포맥스, 무단전재 및 재배포 금지, AI 학습 및 활용 금지>")

# 2) 분류는 받은 글 전체로 정하고, 줄인 뒤에도 그대로
b = art(title="오늘의 소식", summary="가" * 80 + " 비트코인 이더리움 업비트")
want = C.classify(b, "경제")
assert want == "가상자산" and C.trim(b, "경제")["market"] == want and b["summary"] == ""

# 3) 텔레그램
MSG = '''<div class="tgme_widget_message" data-post="ch/{n}"><div class="tgme_widget_message_text">{body}</div><time datetime="2026-12-24T00:00:00+00:00"></time></div>'''
A = '<a href="https://www.mk.co.kr/news/1">기사</a>'
HTML = "".join(MSG.format(n=n, body=b) for n, b in enumerate([
    "반도체 증설 소식<br>" + LONG + "<br>" + A,
    "오늘의 뉴스 묶음<br>" + LONG + A + '<a href="https://www.yna.co.kr/view/2">둘</a>',
    "제가 본 시장<br>" + LONG + '<a href="https://x.com/abc">x</a>',
    "긴 첫 줄 " + LONG]))


class R:
    text = HTML


C.get = lambda url: R
L = [C.trim(i, "국내주식") for i in C.telegram("ch", "채널", "국내주식")]
assert len(L) == 4
assert L[0]["url"] == "https://www.mk.co.kr/news/1" and L[0]["tg"] == "https://t.me/ch/0" and L[0]["summary"] == "" and "배터리" in L[0]["kw"], L[0]
assert L[1]["url"] == "https://t.me/ch/1" and "tg" not in L[1] and L[1]["summary"] == "" and "배터리" in L[1]["kw"], L[1]
assert L[2]["url"] == "https://t.me/ch/2" and "tg" not in L[2], L[2]
assert len(L[3]["title"]) <= X.TITLE_CUT and L[3]["summary"] == "" and "배터리" in L[3]["kw"], L[3]
assert all(insights.is_tg(i) for i in L)
assert C.press_link(["https://mk.co.kr.evil.com/1"]) == ""

# 4) XRP·코인·감시 자료도 글 없이, 판정은 그대로
s = "Bank of America said XRP ledger tests continue. " * 4 + "SEC approved the filing and exchange outflow grew"
n = [{"id": "x", "title": "XRP news", "sum": s, "time": "2026-12-24T00:00:00+00:00"}]
before = xrp.classify("XRP news " + s)
r = xrp.reclassify(n)[0]
assert (r["c"], r["i"], r["e"], r["t"]) == before and "sum" not in r
r = xrp.reclassify([r])[0]
assert [sorted(r[k]) for k in "ciet"] == [sorted(v) for v in before], (r, before)

page = (Path(__file__).resolve().parent.parent / "docs/index.html").read_text(encoding="utf-8")
assert page.count("nText(it)") >= 5 and hasattr(watch, "excerpt")
crypto.google = lambda q, lang: []
crypto.time.sleep = lambda s: None
crypto.ERR.clear()
now = crypto.datetime.now(crypto.timezone.utc).isoformat()
L = crypto.collect_news([{"id": "z", "title": "오늘의 소식", "url": "https://a.example/z", "source": "x", "time": now, "sum": "미국 상원이 가상자산 법안을 다시 다룬다고…"}])
z = next(i for i in L if i["id"] == "z")
assert all("sum" not in i for i in L) and "법안·규제" in z["k"], z
XN = {"id": "XRP", "type": "coin", "name": "XRP", "q_ko": [], "q_en": []}
assert all(not n["sum"] for n in watch.news_for(XN, []))

# 5) 화면은 기사 글을 그리지 않아요
assert "it.summary?" not in page and "헤드라인 · 요약" not in page and "NewsSafe.renderNewsRowHtml(safe" in page
print("남의 글 남기지 않기: 모두 통과")
