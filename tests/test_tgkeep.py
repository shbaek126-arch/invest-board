"""수집 목록에서 뺀 텔레그램 채널의 글은 어느 자료에도 남지 않게 (2026-12-24 사용자 요청). 네트워크 없음."""
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
try:
    import feedparser  # noqa: F401
except ImportError:
    sys.modules["feedparser"] = types.ModuleType("feedparser")
import collect  # noqa: E402
import crypto  # noqa: E402
import tgkeep as T  # noqa: E402

on = T.channels()
assert on and all(c == c.lower() and "/" not in c for c in on), on
assert not {T.name_hash(n) for n, _, _ in collect.read_rows("channels.txt")} & T.GONE, "지운 채널이 목록에 다시 들어왔어요"
assert not {T.name_hash(n) for n, _, _ in collect.read_rows("feeds.txt")} & T.GONE, "언론사 이름이 지운 채널로 잡혀요"

live = sorted(on)[0]
yes = [{"id": "rss:1", "source": "어느신문", "url": "https://a.kr/1"},
       {"id": f"tg:{live.upper()}/3", "source": "켜 둔 채널", "url": f"https://t.me/{live}/3"},
       {"id": "ab12", "s": "어느신문", "u": "https://news.example.com/t.me/other/1"}]
no = [{"id": "tg:gone_channel/1", "source": "x", "url": "https://a.kr/1"},
      {"id": "ab12", "source": "x", "url": "https://t.me/gone_channel/1"},
      {"id": "ab12", "s": "x", "u": "https://t.me/s/gone_channel/1"},
      {"id": "ab12", "source": "x", "url": "https://a.kr/1", "tg": "http://t.me/gone_channel/9"}]
assert T.keep(yes + no) == yes
T.GONE.add(T.name_hash("시험 채널"))
assert not T.ok({"id": "ab12", "source": "시험채널", "url": "https://a.kr/1"}), "언론사 원문으로 이은 글은 이름으로 알아봐요"
assert T.keep([{"id": "rss:2", "url": "https://a.kr", "link": "https://t.me/gone_channel"}])[0]["link"] == ""

# 지난 브리핑 기록의 근거 칸에서도 쓰지 않기로 한 출처만 빠져요
old = {"days": {"2026-12-22": {"insight": {"watch": [{"name": "물가", "basis": ["지표", "웹:시험 채널", "웹:어느신문"]}]}}}}
assert T.clean_basis(old) == 1 and T.clean_basis(old) == 0
assert old["days"]["2026-12-22"]["insight"]["watch"][0]["basis"] == ["지표", "웹:어느신문"]

# 쓰지 않기로 한 언론사는 검색으로 섞여 들어와도 빠져요
import topicnews  # noqa: E402
import xrp  # noqa: E402
t0 = datetime.now(timezone.utc).isoformat()
art = lambda s: {"id": "rss:" + s, "time": t0, "title": f"수전해 설비 증설 {s}", "source": s, "url": "https://a.kr"}  # noqa: E731
assert [i["source"] for i in topicnews.merge([art("시험 채널")], [art("시험채널"), art("어느신문")], datetime.now(timezone.utc))[0]] == ["어느신문"]
got = {}
assert not xrp.add_item(got, {"title": "XRP ETF 승인", "source": "시험 채널", "time": t0}) and xrp.add_item(got, {"title": "XRP ETF 승인", "source": "어느신문", "time": t0})

# 지난 기사 파일에서 빠진 글이 있으면 새로 써서, 옛 글이 파일에 남지 않아요
now = datetime.now(timezone.utc)
row = lambda i, url: {"id": i, "title": i, "url": url, "source": "x", "time": (now - timedelta(days=20)).isoformat(), "k": ["법안"]}  # noqa: E731
saved = [row("a", "https://a.kr"), row("b", "https://t.me/gone_channel/1")]
arc = T.keep(saved)
new = crypto.split_news([], arc, now=now, force=len(arc) < len(saved))[1]
assert [x["id"] for x in new] == ["a"], new
print("ok tgkeep")
