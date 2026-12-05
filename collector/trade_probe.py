"""임시: 수출입 동향 보도자료 목록과 PDF를 받아 artifact로 올린다 (점검용)"""
import json, re, time
from pathlib import Path
import requests
from bs4 import BeautifulSoup
BASE = "https://www.motir.go.kr"; BOARD = BASE + "/kor/article/ATCL3f49a5a8c"
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
out = Path("/tmp/probe"); out.mkdir(exist_ok=True)
titles = []
for page in range(1, 40):
    r = S.get(BOARD, params={"searchCondition": "1", "searchKeyword": "수출입 동향", "pageIndex": page}, timeout=60)
    soup = BeautifulSoup(r.text, "html.parser")
    links = soup.select("a[href*='/view']")
    if not links: break
    for a in links:
        aid = re.search(r"/(\d+)/view", a["href"])
        titles.append([a.get_text(" ", strip=True), aid[1] if aid else None])
    time.sleep(0.4)
(out / "titles.json").write_text(json.dumps(titles, ensure_ascii=False, indent=0), encoding="utf-8")
seen = set()
for t, aid in titles:
    if not aid or aid in seen or "수출입" not in t or "ICT" in t: continue
    seen.add(aid)
    try:
        v = S.get(f"{BOARD}/{aid}/view", timeout=60)
        soup = BeautifulSoup(v.text, "html.parser")
        for a in soup.select("a[href*='attach/down']"):
            if ".pdf" in a.get_text(" ", strip=True).lower():
                href = a["href"]; d = S.get(href if href.startswith("http") else BASE + href, timeout=90)
                (out / f"{aid}.pdf").write_bytes(d.content); print(aid, t, len(d.content)); break
        else:
            print("PDF 없음", aid, t, [a.get_text(" ", strip=True) for a in soup.select("a[href*='attach/down']")])
    except Exception as e:
        print("실패", aid, t, e)
    time.sleep(0.8)
