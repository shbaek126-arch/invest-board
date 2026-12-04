"""수출입 동향 -> docs/trade.json (무료, AI 없음)

산업통상부(motir.go.kr) 알림·뉴스 > 보도자료의 'YYYY년 M월 수출입 동향' 보도자료 PDF를 읽어서
월별 총괄(수출·수입·무역수지), 주요 품목별 수출액·증감률, 주요 지역별 수출액·증감률을 모은다.
보도자료 PDF는 한 번 읽으면 data/trade_cache.json에 남겨 다시 받지 않는다.
품목마다 추세(늘어나는 중·줄어드는 중·뜨는 품목 등)를 계산해 화면에 보낸다.
"""
import io
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "trade.json"
CACHE = ROOT / "data" / "trade_cache.json"
BASE = "https://www.motir.go.kr"
BOARD = BASE + "/kor/article/ATCL3f49a5a8c"
H = {"User-Agent": "Mozilla/5.0"}
WANT = 40  # 최근 몇 달까지 모을지
TITLE = re.compile(r"^\s*(?:\(\S+\)\s*)?(20\d\d)년\s*(\d{1,2})월\s*수출입\s*동향\s*$")
REGIONS = ["중국", "미국", "일본", "인도", "아세안", "EU", "EU(27)", "중남미", "중동", "CIS", "베트남", "홍콩", "대만", "호주"]
S = requests.Session()
S.headers.update(H)


def num(t):
    t = t.replace(",", "").replace("△", "-").replace("▲", "").replace("+", "").replace("(", "").replace(")", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def get(url, **k):
    for i in range(3):
        try:
            r = S.get(url, timeout=60, **k)
            r.raise_for_status()
            return r
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(3)


def find_releases(have):
    """보도자료 목록에서 'YYYY년 M월 수출입 동향' 글을 찾는다 (최근 것부터)"""
    found = {}
    empty = 0
    for page in range(1, 120):
        try:
            r = get(BOARD, params={"searchCondition": "1", "searchKeyword": "수출입 동향", "pageIndex": page})
        except Exception as e:  # noqa: BLE001
            print("[목록 실패]", page, e, file=sys.stderr)
            break
        soup = BeautifulSoup(r.text, "html.parser")
        links = soup.select("a[href*='/view']")
        if not links:
            break
        hit = 0
        for a in links:
            m = TITLE.match(a.get_text(" ", strip=True))
            if not m:
                continue
            ym = f"{m[1]}-{int(m[2]):02d}"
            aid = re.search(r"/(\d+)/view", a["href"])
            if aid and ym not in found:
                found[ym] = aid[1]
                hit += 1
        empty = 0 if hit else empty + 1
        if len(found) >= WANT or (empty >= 15 and found):
            break
        if all(k in have for k in found) and len(found) >= 3 and page > 2 and len(have) >= WANT:
            break
        time.sleep(0.5)
    return found


def pdf_text(aid):
    r = get(f"{BOARD}/{aid}/view")
    soup = BeautifulSoup(r.text, "html.parser")
    pdf = None
    for a in soup.select("a[href*='attach/down']"):
        if ".pdf" in a.get_text(" ", strip=True).lower():
            pdf = a["href"]
            break
    if not pdf:
        return None, None
    import pdfplumber
    d = get(pdf if pdf.startswith("http") else BASE + pdf)
    pages = []
    with pdfplumber.open(io.BytesIO(d.content)) as doc:
        for pg in doc.pages[:14]:
            pages.append(pg.extract_text() or "")
    return pages, f"{BOARD}/{aid}/view"


def tables(text):
    """'구 분 이름…' 다음 '수출액 숫자…', '증감률 숫자…' 줄을 짝지어 {이름: [금액, 증감률]}"""
    out = []
    lines = [ln.strip() for ln in text.split("\n")]
    for i, ln in enumerate(lines):
        if not re.match(r"^구\s*분\s", ln):
            continue
        names = ln.split()[2:] if ln.startswith("구 분") else ln.split()[1:]
        amt = yoy = None
        for ln2 in lines[i + 1:i + 6]:
            if ln2.startswith("수출액") and amt is None:
                amt = [num(x) for x in ln2.split()[1:]]
            elif ln2.startswith("증감률") and yoy is None:
                yoy = [num(x) for x in ln2.split()[1:]]
        if amt and len(amt) == len(names) + 1 and "전체" not in names:
            names = names + ["전체"]
        if amt and yoy and len(amt) == len(names):
            out.append({n: [a, yoy[j] if j < len(yoy) else None] for j, (n, a) in enumerate(zip(names, amt))})
    return out


def parse(pages):
    full = "\n".join(pages)
    res = {"items": {}, "regions": {}}
    for t in tables(full):
        keys = [k for k in t if k != "전체"]
        if not keys:
            continue
        if sum(k in REGIONS for k in keys) >= len(keys) / 2:
            res["regions"] = {("EU" if k.startswith("EU") else k): v for k, v in t.items() if k != "전체"}  # 뒤쪽(소수점 있는) 표가 우선
        else:
            res["items"].update({k: v for k, v in t.items() if k != "전체"})
        if "전체" in t:
            res["total"] = t["전체"]
    one = re.sub(r"\s+", " ", full)
    m = re.search(r"수출은?\s*전년\s*동월\s*대비\s*([\d.]+)%\s*(증가|감소)한\s*([\d,.]+)억\s*달러", one)
    if m:
        res["exp"] = num(m[3])
        res["exp_yoy"] = num(m[1]) * (1 if m[2] == "증가" else -1)
    m = re.search(r"수입은?\s*([\d.]+)%\s*(증가|감소)한\s*([\d,.]+)억\s*달러", one)
    if m:
        res["imp"] = num(m[3])
        res["imp_yoy"] = num(m[1]) * (1 if m[2] == "증가" else -1)
    m = re.search(r"무역수지는?\s*([\d,.]+)억\s*달러\s*(흑자|적자)", one)
    if m:
        res["bal"] = num(m[1]) * (1 if m[2] == "흑자" else -1)
    if "exp" not in res and res.get("total"):
        res["exp"], res["exp_yoy"] = res["total"]
    m = re.search(r"일평균\s*수출은?\s*([\d.]+)%\s*(증가|감소)한\s*([\d,.]+)억\s*달러", one)
    if m:
        res["daily"] = num(m[3])
    m = re.search(r"에너지\s*수입은?\s*\(?([\d,.]+)억\s*달러\)?\s*([\d.]+)%\s*(증가|감소)", one)
    if m:
        res["energy_imp"] = [num(m[1]), num(m[2]) * (1 if m[3] == "증가" else -1)]
    return res


def slope(v):
    """마지막 값들의 기울기(%/월, 평균 대비)"""
    v = [x for x in v if x is not None]
    n = len(v)
    if n < 3:
        return None
    mx, my = (n - 1) / 2, sum(v) / n
    den = sum((i - mx) ** 2 for i in range(n)) or 1
    b = sum((i - mx) * (y - my) for i, y in enumerate(v)) / den
    return round(b / (abs(my) or 1) * 100, 1)


def streak(v):
    n, s = 0, 0
    for x in reversed(v):
        if x is None:
            break
        sg = 1 if x > 0 else -1 if x < 0 else 0
        if not sg or (s and sg != s):
            break
        s, n = sg, n + 1
    return s * n


def judge(months, name):
    ser = [(m["ym"], (m["items"].get(name) or [None, None])) for m in months]
    amt = [a for _, (a, _) in ser]
    yoy = [y for _, (_, y) in ser]
    have = [i for i, a in enumerate(amt) if a is not None]
    if len(have) < 3:
        return None
    last = have[-1]
    ma3 = [None if i < 2 or None in amt[i - 2:i + 1] else sum(amt[i - 2:i + 1]) / 3 for i in range(len(amt))]
    up_ma = sum(1 for i in range(len(ma3) - 5, len(ma3)) if i > 0 and ma3[i] is not None and ma3[i - 1] is not None and ma3[i] > ma3[i - 1])
    dn_ma = sum(1 for i in range(len(ma3) - 5, len(ma3)) if i > 0 and ma3[i] is not None and ma3[i - 1] is not None and ma3[i] < ma3[i - 1])
    y3 = [y for y in yoy[-3:] if y is not None]
    y3p = [y for y in yoy[-6:-3] if y is not None]
    a3 = sum(y3) / len(y3) if y3 else None
    a3p = sum(y3p) / len(y3p) if y3p else None
    st = streak(yoy)
    s6, s12 = slope(amt[-6:]), slope(amt[-12:])
    tags = []
    if a3 is not None and a3 >= 20 and (a3p is None or a3 - a3p >= 15):
        tags.append("뜨는 품목")
    if up_ma >= 4:
        tags.append("점점 증가")
    if dn_ma >= 4:
        tags.append("점점 감소")
    if a3 is not None and a3p is not None and a3p > 0 and a3 < 0:
        tags.append("꺾이는 품목")
    if a3 is not None and a3p is not None and a3p < 0 and a3 > 0:
        tags.append("살아나는 품목")
    if st >= 6:
        tags.append(f"{st}개월 연속 증가")
    elif st <= -3:
        tags.append(f"{-st}개월 연속 감소")
    trend = "증가 추세" if (s12 or 0) >= 2 and (a3 or 0) > 0 else "감소 추세" if (s12 or 0) <= -2 and (a3 or 0) < 0 else "보합·혼조"
    return {"name": name, "last": amt[last], "last_ym": ser[last][0], "yoy": yoy[last], "yoy3": round(a3, 1) if a3 is not None else None,
            "yoy3p": round(a3p, 1) if a3p is not None else None, "streak": st, "s6": s6, "s12": s12, "trend": trend, "tags": tags,
            "share": None, "ser": [[ym, a, y] for ym, (a, y) in ser]}


def main():
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    found = find_releases(cache)
    print("보도자료", len(found), sorted(found)[-3:] if found else "", flush=True)
    for ym, aid in sorted(found.items(), reverse=True):
        if ym in cache and cache[ym].get("aid") == aid and cache[ym].get("items"):
            continue
        try:
            pages, url = pdf_text(aid)
            if not pages:
                print("PDF 없음", ym, aid)
                continue
            res = parse(pages)
            res.update({"ym": ym, "aid": aid, "url": url})
            cache[ym] = res
            print(ym, "품목", len(res["items"]), "지역", len(res["regions"]), "수출", res.get("exp"), res.get("exp_yoy"), flush=True)
        except Exception as e:  # noqa: BLE001
            print("[실패]", ym, aid, e, file=sys.stderr)
        time.sleep(1)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    months = sorted((v for v in cache.values() if v.get("items")), key=lambda v: v["ym"])
    names = []
    for m in months[-12:]:
        for k in m["items"]:
            if k not in names:
                names.append(k)
    items = [j for j in (judge(months, n) for n in names) if j]
    tot = months[-1].get("exp") if months else None
    for j in items:
        if tot and j["last"] is not None and j["last_ym"] == months[-1]["ym"]:
            j["share"] = round(j["last"] / tot * 100, 1)
    rnames = []
    for m in months[-12:]:
        for k in m["regions"]:
            if k not in rnames:
                rnames.append(k)
    regions = []
    for n in rnames:
        ser = [[m["ym"]] + (m["regions"].get(n) or [None, None]) for m in months]
        regions.append({"name": n, "ser": ser, "last": ser[-1][1], "yoy": ser[-1][2], "s12": slope([x[1] for x in ser[-12:]])})
    total = [{k: m.get(k) for k in ("ym", "exp", "exp_yoy", "imp", "imp_yoy", "bal", "daily", "url")} for m in months]
    OUT.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": "산업통상부 보도자료 '월 수출입 동향' (관세청 통관 잠정치)",
                               "months": total, "items": items, "regions": regions}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 월", len(months), "품목", len(items), "지역", len(regions))


if __name__ == "__main__":
    main()
