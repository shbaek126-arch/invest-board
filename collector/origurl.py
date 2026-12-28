"""구글 뉴스를 거치는 기사 링크를 언론사 원문 주소로 바꾸기 (2026-12-28 사용자 요청, AI·열쇠 없음)

사용을 허락한 곳(docs/permits.json)의 기사는 '원문 주소를 잘 보이게' 하기로 해서, 구글 뉴스로 찾은 기사도 원문으로 바로 열려야 해요.
구글 뉴스에 그 링크가 어디로 가는지만 물어보고, 언론사 사이트는 열지 않아요.

- 답으로 온 주소가 그 언론사의 사이트일 때만 바꿔요. 못 받으면 추정하지 않고 구글 뉴스 링크를 그대로 둬요(다음 수집 때 다시).
- 한 번 바꾼 주소는 자료 파일에 남아서 다시 묻지 않아요. 한 번에 LIMIT 건·BUDGET 초까지만 하고, 세 번 이어서 실패하면 멈춰요(429 막기).
- 구글 뉴스 검색을 방해하지 않게 watch.yml 의 수집(biopress.py·watch.py)이 모두 끝난 뒤에 돌아요.

  python collector/origurl.py
"""
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

import permits

GN = "news.google.com"
ASK = f"https://{GN}/_/DotsSplashUi/data/batchexecute"
UA = "Mozilla/5.0 (compatible; invest-board/1.0)"
LIMIT, BUDGET, PAUSE = 80, 300, 1.5

ROOT = Path(__file__).resolve().parent.parent
SMALL = {"separators": (",", ":")}
# 허락받은 곳의 구글 뉴스 링크가 들어오는 자료와 저장 모양. 화면에 바로 나오는 것부터
FILES = [(ROOT / "docs" / "watch.json", SMALL), (ROOT / "data" / "watch_cache.json", SMALL), (ROOT / "docs" / "bio_news.json", {"indent": 0})]


def host(url):
    return (urlsplit(url or "").hostname or "").lower()


def on_site(url, sites):
    h = host(url)
    return url.startswith(("https://", "http://")) and any(h == s or h.endswith("." + s) for s in sites)


def outlets():
    """허락받은 곳의 {이름: 사이트 목록}. 지금 쓸 수 있는 허락만"""
    now = permits.permitted()
    out = {}
    for it in json.loads(permits.LIST.read_text(encoding="utf-8"))["items"]:
        s = [x.lower() for x in it["sites"] if not x.startswith("tg:") and x.lower() in now]
        if s:
            out[it["name"]] = s
    return out


def read_answer(text):
    """구글 뉴스의 답에서 원문 주소. 없으면 None"""
    for ln in text.splitlines():
        if not ln.startswith("[["):
            continue
        for row in json.loads(ln):
            if row[:2] == ["wrb.fr", "Fbv4je"] and row[2]:
                a = json.loads(row[2])
                return a[1] if a[0] == "garturlres" else None
    return None


def resolve(url):
    """구글 뉴스 기사 링크 하나 → 원문 주소"""
    import requests  # noqa: PLC0415
    m = re.search(r"/articles/([\w-]+)", url)
    if not m:
        return None
    r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
    r.raise_for_status()
    sg, ts = re.search(r'data-n-a-sg="([^"]+)"', r.text), re.search(r'data-n-a-ts="(\d+)"', r.text)
    if not sg or not ts:
        return None
    q = ["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                        "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], m.group(1), int(ts.group(1)), sg.group(1)]
    p = requests.post(ASK, headers={"User-Agent": UA}, data={"f.req": json.dumps([[["Fbv4je", json.dumps(q), None, "generic"]]])}, timeout=25)
    p.raise_for_status()
    return read_answer(p.text)


def rows_in(o):
    """자료 안의 기사 줄 모두: (줄, 주소 칸, 매체, 제목). 관련 기사(rel)처럼 안쪽에 든 것도 찾아요."""
    if isinstance(o, dict):
        for src, link, title in (("s", "u", "t"), ("source", "source_url", "title")):
            if isinstance(o.get(src), str) and isinstance(o.get(link), str):
                yield o, link, o[src], o.get(title) or ""
        for v in o.values():
            yield from rows_in(v)
    elif isinstance(o, list):
        for v in o:
            yield from rows_in(v)


def fix(docs, ask=resolve, limit=LIMIT, budget=BUDGET, pause=PAUSE):
    """docs(화면에 나오는 자료부터) 안에서 허락받은 곳의 구글 뉴스 링크를 원문으로 바꿔요. (바꾼 줄, 남은 줄) 수를 돌려줘요.
    같은 매체의 같은 제목은 한 번만 묻고, 이미 원문을 아는 기사는 묻지 않아요."""
    names, known, todo = outlets(), {}, {}
    for d in docs:
        for row, link, s, t in rows_in(d):
            if s not in names:
                continue
            if host(row[link]) == GN:
                todo.setdefault((s, t), []).append((row, link))
            elif on_site(row[link], names[s]):
                known[(s, t)] = row[link]
    t0, bad, asked, done = time.monotonic(), 0, 0, 0
    for k, rows in todo.items():
        u = known.get(k)
        if not u:
            if bad >= 3 or asked >= limit or time.monotonic() - t0 > budget:
                continue
            asked += 1
            try:
                u = ask(rows[0][0][rows[0][1]])
            except Exception as e:  # noqa: BLE001
                print("원문 주소 받기 실패", str(e)[:80], flush=True)
            if not u or not on_site(u, names[k[0]]):
                bad += 1
                time.sleep(pause * 8 * bad)  # 구글 뉴스가 막으면(429) 조금 쉬었다가
                continue
            bad = 0
            time.sleep(pause)
        for row, link in rows:
            row[link] = u
            done += 1
    return done, sum(map(len, todo.values())) - done


def main():
    docs = {}
    for p, indent in FILES:
        try:
            docs[p] = (json.loads(p.read_text(encoding="utf-8")), indent)
        except Exception as e:  # noqa: BLE001
            print("읽기 실패", p.name, e)
    done, left = fix([d for d, _ in docs.values()])
    print(f"원문 주소로 바꿈 {done}줄, 남은 구글 뉴스 링크 {left}줄")
    if done:
        for p, (d, indent) in docs.items():
            p.write_text(json.dumps(d, ensure_ascii=False, **indent), encoding="utf-8")


if __name__ == "__main__":
    main()
