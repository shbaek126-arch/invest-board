"""남의 글은 제목·짧은 앞부분·원문 링크만 (2026-12-24 사용자 결정). 네트워크 없음.
- 저장하는 앞부분 길이, 제목 되풀이 지우기, 잘린 글의 낱말(kw) 남기기, 두 번 줄여도 같은지
- 텔레그램이 옮겨 온 기사는 언론사 원문으로, 여러 기사를 묶은 글은 텔레그램 글로"""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
try:
    import feedparser  # noqa: F401
except ImportError:
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import collect as C  # noqa: E402
import excerpt as X  # noqa: E402
import insights  # noqa: E402
import watch  # noqa: E402
import xrp  # noqa: E402

LONG = "정부가 내년 예산안을 발표하고 여러 부처의 계획을 함께 설명했다. " * 3 + "이 자리에서 배터리 산업 지원과 SK하이닉스 투자 계획도 나왔고 시장에서는 우려가 커졌다."


def art(**k):
    return {"id": "rss:1", "title": "내년 예산안 발표", "summary": LONG, "url": "https://a", "link": "", "time": "2026-12-24T00:00:00+00:00"} | k


# 1) 길이와 낱말
a = C.trim(art(), "경제")
assert len(a["summary"]) <= X.LIMIT and a["summary"].endswith("…"), a
assert "배터리" in a["kw"] and "우려" in a["kw"] and all(len(w) <= X.WORD_MAX for w in a["kw"]), a["kw"]
assert insights.sectors_of(X.text(a)) == insights.sectors_of(a["title"] + " " + LONG)
assert X.shorten(dict(a)) == a
assert X.clip("내년 예산안 발표 어느신문", "내년 예산안 발표") == ""
assert "저작권자" not in X.clip("짧은 글 <저작권자 (c) 연합인포맥스, 무단전재 및 재배포 금지, AI 학습 및 활용 금지>")

# 2) 분류는 받은 글 전체로 정하고, 줄인 뒤에도 그대로
b = art(title="오늘의 소식", summary="가" * 80 + " 비트코인 이더리움 업비트")
want = C.classify(b, "경제")
assert want == "가상자산" and C.trim(b, "경제")["market"] == want and len(b["summary"]) <= X.LIMIT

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
assert L[1]["url"] == "https://t.me/ch/1" and "tg" not in L[1] and len(L[1]["summary"]) <= X.LIMIT, L[1]
assert L[2]["url"] == "https://t.me/ch/2" and "tg" not in L[2], L[2]
assert len(L[3]["title"]) <= X.TITLE_MAX and L[3]["summary"] == "" and "배터리" in L[3]["kw"], L[3]
assert all(insights.is_tg(i) for i in L)
assert C.press_link(["https://mk.co.kr.evil.com/1"]) == ""

# 4) XRP·감시 자료도 짧게, 판정은 그대로
s = "Bank of America said XRP ledger tests continue. " * 4 + "SEC approved the filing and exchange outflow grew"
n = [{"id": "x", "title": "XRP news", "sum": s, "time": "2026-12-24T00:00:00+00:00"}]
before = xrp.classify("XRP news " + s)
r = xrp.reclassify(n)[0]
assert (r["c"], r["i"], r["e"], r["t"]) == before and len(r["sum"]) <= X.LIMIT
r = xrp.reclassify([r])[0]
assert [sorted(r[k]) for k in "ciet"] == [sorted(v) for v in before], (r, before)

page = (Path(__file__).resolve().parent.parent / "docs/index.html").read_text(encoding="utf-8")
assert page.count("nText(it)") >= 5 and "tgFrom(it)" in page and hasattr(watch, "excerpt")
print("남의 글 짧게 남기기: 모두 통과")
