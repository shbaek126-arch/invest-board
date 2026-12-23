"""분야 뉴스(topicnews.py): 낱말 규칙, 언론사 거르기, 7일 보관·상한, 화면 ↔ 음성 브리핑 낱말 일치"""
import json
import re
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
try:
    import feedparser
except ImportError:
    feedparser = None
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import news_brief  # noqa: E402
import topicnews as T  # noqa: E402

# 1) 화면과 음성 브리핑의 분야 낱말이 똑같다
page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
block = page[page.index("const TOPICS=[") + len("const TOPICS="):]
js = json.loads(block[:block.index("].map(")] + "]")
assert js == [[n, r] for n, _, r in news_brief.TOPICS], [a for a, b in zip(js, news_brief.TOPICS) if a[1] != b[2]]
assert set(T.TOPICS) <= {n for n, _ in js}

# 2) 낱말 규칙
for title, want in [
    ("정석케미칼, 황화리튬 2028년 연산 500톤 추진", {"2차전지", "전고체 배터리"}),
    ("LG엔솔, 美 ESS 공급 계약", {"2차전지"}), ("현대차 수소차 넥쏘 판매 늘어", {"수소"}), ("플러그파워 수전해 수주", {"수소"}),
    ("SK하이닉스 HBM 증설", {"반도체"}), ("프리마켓 히트맵 반도체", set()), ("코스피, 반도체 급락에 하락", set()),
    ("과산화수소 누출 사고", set()), ("탄화수소 배출 규제", set()), ("SK온스타일 할인전", set()), ("BUSINESS 전략", set()),
    ("Toyota solid-state battery plan", {"2차전지", "전고체 배터리"}),
]:
    assert set(T.topics_of(title, T.DEEP)) == want, (title, T.topics_of(title, T.DEEP))
# 따로 담은 기사는 화면 규칙으로도 그 분야에 잡힌다
rx = dict(js)
for title in ("황화리튬 양산", "수전해 설비", "HBM 증설", "LFP 전환", "유리기판 투자", "퓨얼셀 수주", "solid-state battery", "Semiconductor sales", "Lithium prices", "Chipmaker earnings"):
    for k in T.topics_of(title):
        assert re.search(rx[k], title), (title, k)

# 3) 언론사: 원래 사이트 주소로 가린다
assert T.allowed("https://www.etnews.com") and T.allowed("https://biz.chosun.com")
assert not T.allowed("https://fakemt.co.kr") and not T.allowed("https://sports.example.com") and not T.allowed("")

# 4) 7일 보관, 같은 제목 하나, 분야 상한, 텔레그램 제외
now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
art = lambda n, h, t="반도체 투자": {"id": f"rss:{n}", "time": T.iso(now - timedelta(hours=h)), "title": f"{t} {n}", "source": "전자신문", "url": "https://a.b/", "market": "경제"}  # noqa: E731
got, st = T.merge([art(1, 24 * 6), art(2, 24 * 8)], [art(3, 1), {**art(3, 1), "id": "rss:x"}], now)
assert [i["id"] for i in got] == ["rss:3", "rss:1"] and st["반도체"]["count"] == 2 and not st["반도체"]["full"]
got, st = T.merge([], [art(n, n / 100) for n in range(900)] + [art(5000, 160, "수소 충전소")], now)
assert st["반도체"]["count"] == T.TOPICS["반도체"]["cap"] and st["반도체"]["full"] and st["수소"]["count"] == 1  # 드문 분야는 밀려나지 않는다
assert T.from_board([{**art(1, 1), "id": "tg:1"}, art(2, 1)])[0]["id"] == "rss:2"
assert not T.due({"updated": T.iso(now)}, now + timedelta(minutes=30)) and T.due({"updated": T.iso(now)}, now + timedelta(minutes=60)) and T.due({}, now)

# 5) 구글 뉴스 결과 읽기
if feedparser:
    item = lambda t, s, h: f"<item><title>{t} - {s}</title><link>https://news.google.com/rss/articles/{h}{len(t)}</link><pubDate>Wed, 23 Dec 2026 08:00:00 GMT</pubDate><source url=\"https://{h}\">{s}</source></item>"  # noqa: E731
    xml = "<rss version='2.0'><channel>" + item("전고체 배터리 양산", "전자신문", "www.etnews.com") + item("수소 축제", "동네신문", "local.example") + item("날씨", "연합뉴스", "www.yna.co.kr") + "</channel></rss>"
    sk = {}
    r = T.parse(xml.encode(), sk)
    assert [(i["title"], i["source"]) for i in r] == [("전고체 배터리 양산", "전자신문")] and sk == {"local.example": 1}, (r, sk)

# 6) 업계 전문 매체: 분야 이름, 한 줄 4개까지(넘으면 구글이 기간 조건을 무시), 네 분야 밖은 전문 매체 기사만
press = T.read_press()
assert {k for k, _, _ in press} == {n for n, _ in js} and all(1 <= len(d) <= 4 and l in ("ko", "en") for _, l, d in press)
assert T.allowed("https://www.gasnews.com") and T.topics_of("휴머노이드 로봇 양산", T.DEEP) == []
robot = art(1, 1, "휴머노이드 로봇 양산")
assert T.merge([], [robot], now)[0] == [] and T.merge([], [{**robot, "p": 1}], now)[0][0]["k"] == ["로봇"]
assert all(len(T.words_of(k).get(l) or []) + len(d) <= 9 for k, l, d in press)
u = T.url_of(["수소"], "ko", "when:2d", ["gasnews.com", "h2news.kr"])
assert "site%3Agasnews.com%20OR%20site%3Ah2news.kr" in u and u.index("intitle") < u.index("when%3A2d")

# 7) 한 번에 부르는 검색 수를 지키고, 전문 매체를 다 돈 뒤 지난 기사를 네 분야부터 겹치지 않게 채운다
prev, done, t, seen = {}, set(), now, []
for h in range(60):
    more, left = T.extra_jobs(prev, done, t)
    assert len(more) <= T.EXTRA_MAX
    for j in more:
        if j["name"]:
            prev[j["name"]] = {"okAt": T.iso(t)}
        else:
            assert j["key"] not in done
            done.add(j["key"])
            seen.append(j["k"])
    t += timedelta(hours=1)
assert len(prev) == len(press) and seen and set(seen[:20]) <= set(T.DEEP)
print("분야 뉴스 테스트 통과", f"(60시간 뒤 거슬러 채울 검색 {T.extra_jobs(prev, done, t)[1]}개)")
