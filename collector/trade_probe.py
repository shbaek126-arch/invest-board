"""임시: 수출입 동향 보도자료 목록 일부와 문제 달 PDF를 받아 artifact로 올린다 (점검용)"""
import json, re, time
from pathlib import Path
import requests
from bs4 import BeautifulSoup
BASE = "https://www.motir.go.kr"; BOARD = BASE + "/kor/article/ATCL3f49a5a8c"
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"
out = Path("/tmp/probe"); out.mkdir(exist_ok=True)
titles = []
for kw in ["8월 수출입 동향", "수출입 동향"]:
    for page in range(1, 4 if kw.startswith("8") else 7):
        try:
            r = S.get(BOARD, params={"searchCondition": "1", "searchKeyword": kw, "pageIndex": page}, timeout=40)
        except Exception as e:
            print("목록 실패", kw, page, e, flush=True); continue
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.select("a[href*='/view']"):
            aid = re.search(r"/(\d+)/view", a["href"])
            titles.append([kw, page, a.get_text(" ", strip=True), aid[1] if aid else None])
        (out / "titles.json").write_text(json.dumps(titles, ensure_ascii=False, indent=0), encoding="utf-8")
        print("목록", kw, page, len(titles), flush=True)
want = ["172476", "171403", "170000", "170672", "169265", "168425", "166259", "171986", "171141"]
want += [aid for kw, p, t, aid in titles if aid and "8월" in t and "수출입 동향" in t and "ICT" not in t]
seen = set()
for aid in want:
    if aid in seen: continue
    seen.add(aid)
    try:
        v = S.get(f"{BOARD}/{aid}/view", timeout=40)
        soup = BeautifulSoup(v.text, "html.parser")
        (out / f"{aid}.html").write_text(v.text, encoding="utf-8")
        for a in soup.select("a[href*='attach/down']"):
            if ".pdf" in a.get_text(" ", strip=True).lower():
                href = a["href"]; d = S.get(href if href.startswith("http") else BASE + href, timeout=90)
                (out / f"{aid}.pdf").write_bytes(d.content); print(aid, len(d.content), flush=True); break
        else:
            print("PDF 없음", aid, [a.get_text(" ", strip=True) for a in soup.select("a[href*='attach/down']")], flush=True)
    except Exception as e:
        print("실패", aid, e, flush=True)
# PDF를 글자·표로 풀어 저장 (점검용)
import pdfplumber, io
for f in sorted(out.glob("*.pdf")):
    pages, tbs = [], []
    try:
        with pdfplumber.open(f) as doc:
            for i, pg in enumerate(doc.pages[:40]):
                pages.append(pg.extract_text() or "")
                try:
                    tbs.append(pg.extract_tables())
                except Exception:
                    tbs.append([])
    except Exception as e:
        print("읽기 실패", f, e)
    (out / (f.stem + ".json")).write_text(json.dumps({"pages": pages, "tables": tbs}, ensure_ascii=False), encoding="utf-8")
