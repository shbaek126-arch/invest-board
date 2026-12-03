"""세계 금융기관·큰손 투자 동향 수집 -> docs/institutions.json (최근 14일 보관)

collector/institutions.txt 의 기관별 구글 뉴스 검색 결과를 모은다.
13F(분기 보유종목 공시)·운용사 전망 기사도 같은 방식으로 수집.
"""
import json
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect import rss  # noqa: E402

ROOT = Path(__file__).resolve().parent
OUT = ROOT.parent / "docs" / "institutions.json"


def gnews(q, lang):
    q = urllib.parse.quote(q + " when:7d")
    if lang == "ko":
        return f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8")).get("items", [])
    except Exception:
        old = []
    byid = {i["id"]: i for i in old}
    status = []
    for line in (ROOT / "institutions.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, q, lang = [x.strip() for x in line.split("|")]
        try:
            got = rss(gnews(q, lang), name, "기관")
            for it in got:
                if re.search(r"\((NYSE|NASDAQ|[A-Z.]{1,6})\)\s*$|Stock Quote|Holdings? (Report|Data)$", it["title"]):
                    continue  # 시세·보유종목 페이지 같은 기사 아닌 결과 제외
                it["inst"] = name
                it["lang"] = lang
                it.pop("link", None)
                it.pop("market", None)
                it["summary"] = ""
                byid.setdefault(it["id"], it)
            status.append({"inst": name, "lang": lang, "ok": True, "count": len(got)})
        except Exception as e:  # noqa: BLE001
            status.append({"inst": name, "lang": lang, "ok": False, "error": str(e)[:120]})
    cut = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    junk = re.compile(r"\((NYSE|NASDAQ|[A-Z.]{1,6})\)\s*$|Stock Quote|Holdings? (Report|Data)$")
    items = sorted((i for i in byid.values() if i["time"] >= cut and not junk.search(i["title"])), key=lambda i: i["time"], reverse=True)
    # 같은 제목 중복 제거
    seen, uniq = set(), []
    for i in items:
        k = i["title"][:40].lower()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(i)
    OUT.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(), "status": status, "items": uniq[:1500]},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("기관 동향", len(uniq), "건", [s["inst"] + ("" if s["ok"] else "(실패)") for s in status])


if __name__ == "__main__":
    main()
