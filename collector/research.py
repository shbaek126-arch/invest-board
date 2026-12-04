"""증권사 리포트 목록 -> docs/research.json

네이버 증권 리서치(산업·종목·투자전략·경제·채권·시황)의 제목, 증권사, 업종, 날짜를 모은다.
- 처음 실행 때는 1년치를 거꾸로 채운다. 그 뒤에는 새 글만 붙인다.
- 400일보다 오래된 것은 지운다.
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parent.parent / "docs" / "research.json"
API = "https://m.stock.naver.com/front-api/research/list"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
KST = timezone(timedelta(hours=9))
CATS = {"industry": "산업", "company": "종목", "invest": "투자전략", "economy": "경제", "debenture": "채권", "daily": "시황"}
KEEP = 400


def page(cat, p, size):
    for i in range(3):
        try:
            r = requests.get(API, params={"category": cat, "page": p, "pageSize": size}, headers=H, timeout=20)
            r.raise_for_status()
            return r.json().get("result") or []
        except Exception as e:
            print("실패", cat, p, e)
            time.sleep(2 + i * 3)
    return None


def main():
    now = datetime.now(KST)
    old = {}
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        pass
    items = {(x[1], x[0]): x for x in old.get("items", [])}
    oldest = (now - timedelta(days=370)).strftime("%Y-%m-%d")
    filled = set(old.get("filled", []))
    size = 100
    for cat, label in CATS.items():
        known = {k[1] for k in items if k[0] == label}
        target = None if cat in filled else oldest
        added, p = 0, 1
        while p <= 120:
            rs = page(cat, p, size)
            if rs is None:
                break
            if not rs:
                if target:
                    filled.add(cat)
                break
            stop = False
            for r in rs:
                rid = r.get("researchId")
                d = (r.get("writeDate") or "")[:10]
                if rid is None or not d:
                    continue
                if rid in known and not target:
                    stop = True
                    continue
                items[(label, rid)] = [rid, label, r.get("category") or "", (r.get("title") or "").strip(),
                                       r.get("brokerName") or "", d, r.get("itemName") or "", r.get("itemCode") or ""]
                added += 1
            last = (rs[-1].get("writeDate") or "")[:10]
            if target and last and last < target:
                filled.add(cat)
                break
            if stop:
                break
            if len(rs) < size:
                if target:
                    filled.add(cat)
                break
            p += 1
            time.sleep(0.3)
        print(label, "새로", added, "쪽", p)
    cut = (now - timedelta(days=KEEP)).strftime("%Y-%m-%d")
    out = sorted((x for x in items.values() if x[5] >= cut), key=lambda x: (x[5], x[0]), reverse=True)
    OUT.write_text(json.dumps({"updated": now.isoformat(timespec="seconds"), "filled": sorted(filled),
                               "cols": ["id", "종류", "업종", "제목", "증권사", "날짜", "종목", "종목코드"], "items": out},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", len(out), "건", round(OUT.stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
