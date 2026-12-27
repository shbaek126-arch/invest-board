"""수출입 동향 -> docs/trade.json (무료, AI 없음)

산업통상부(motir.go.kr) 알림·뉴스 > 보도자료의 'YYYY년 M월 수출입 동향' 보도자료 PDF를 읽어서
월별 총괄(수출·수입·무역수지), 주요 품목별 수출액·증감률, 주요 지역별 수출액·증감률을 모은다.
보도자료 PDF는 한 번 읽으면 data/trade_cache.json에 남겨 다시 받지 않는다.
품목마다 추세(늘어나는 중·줄어드는 중·뜨는 품목 등)를 계산해 화면에 보낸다.
"""
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from ttsnorm import speak  # noqa: E402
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
MAX_READ = 15  # 한 번 실행에 새로 읽을 보도자료 수
TITLE = re.compile(r"^\s*(?:\(\S+\)\s*)?(20\d\d)년\s*(?:연간\s*및\s*|상반기\s*및\s*)?(\d{1,2})월\s*(?:및\s*(?:상반기|연간)\s*)?수출입\s*동향\s*$")
PARSER = 5  # 읽는 방법을 고치면 올려서 예전 보도자료를 다시 읽게 한다
FIX = {"철강제품": "철강", "차부품": "자동차부품", "무선통신": "무선통신기기", "OLED": None, "전기차*": None, "전기차": None, "농수산식품": "농수산식품"}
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
    for kw in ("수출입 동향", "수출입동향"):  # 띄어쓰기 없이 올라온 달도 있다
        _scan(kw, found, have)
    return found


def _scan(kw, found, have):
    empty, start = 0, len(found)
    for page in range(1, 120 if not start else 40):
        try:
            r = get(BOARD, params={"searchCondition": "1", "searchKeyword": kw, "pageIndex": page})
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
        if len(found) - start >= WANT or (empty >= 15 and len(found) > start):
            break
        if not start and all(k in have and have[k].get("v") == PARSER for k in found) and len(found) >= 3 and page > 2 and len(have) >= WANT:
            break
        time.sleep(0.5)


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
    pages, tbs = [], []
    with pdfplumber.open(io.BytesIO(d.content)) as doc:
        for i, pg in enumerate(doc.pages[:40]):
            if i < 14:
                pages.append(pg.extract_text() or "")
            try:
                tbs += pg.extract_tables()
            except Exception:  # noqa: BLE001
                pass
    return (pages, tbs), f"{BOARD}/{aid}/view"


def clean_name(n):
    n = re.sub(r"\s+", "", n or "").replace("*", "")
    return FIX.get(n, n) if n in FIX else n


def series_tables(tbs):
    """부록 '품목명 / 연도 / 월' 표: 품목마다 13개월 수출액(백만 달러)과 증감률 -> {품목: {YYYY-MM: [억 달러, 증감률]}}"""
    best, best_score = {}, 0
    for tb in tbs:
        out = {}
        if not tb or len(tb) < 4 or not tb[0] or "품목" not in str(tb[0][0] or ""):
            continue
        yrow, mrow = tb[0], tb[1]
        cols, year = {}, None
        for j in range(len(mrow)):
            yl = str(yrow[j] or "") if j < len(yrow) else ""
            m = re.search(r"(\d\d)년", yl)
            if m:
                year = 2000 + int(m[1])
            mm = re.match(r"^\s*(\d{1,2})월\s*$", str(mrow[j] or ""))
            if mm and year:
                cols[j] = f"{year}-{int(mm[1]):02d}"
        if len(cols) < 3:
            continue
        r = 2
        while r < len(tb):
            row = tb[r]
            name = clean_name(row[0]) if row and row[0] else ""
            if name and name not in ("합계", "계"):
                yoy = tb[r + 1] if r + 1 < len(tb) and not tb[r + 1][0] else None
                for j, ym in cols.items():
                    a = num(str(row[j] or "")) if j < len(row) else None
                    y = num(str(yoy[j] or "")) if yoy and j < len(yoy) else None
                    if a is not None and name:
                        out.setdefault(name, {})[ym] = [round(a / 100, 1), y]
            r += 1
        # 지역별 부록 표도 같은 모양이라, 반도체 금액이 가장 큰 표(전체 수출 기준)를 고른다
        semi = out.get("반도체") or {}
        score = sum(v[0] for v in semi.values()) / (len(semi) or 1) * min(len(out), 20)
        if score > best_score:
            best, best_score = out, score
    return best


def region_tables(tbs, exp=None):
    """지역 표 후보 중 '전체'가 그달 수출과 맞는 표. 12월·6월에는 '전체' 칸이 없는 연간·상반기 표가 먼저 나와서 그건 피한다"""
    cands = []
    for tb in tbs:
        if not tb or len(tb) < 2 or not tb[0] or not re.match(r"구\s*분", str(tb[0][0] or "")):
            continue
        names = [re.sub(r"\s+", "", str(x or "")) for x in tb[0][1:]]
        if sum(n in REGIONS or n.startswith("EU") for n in names) < 4:
            continue
        res, tot = {}, None
        for n, cell in zip(names, tb[1][1:]):
            parts = str(cell or "").split("\n")
            if not parts or num(parts[0]) is None:
                continue
            if n == "전체":
                tot = num(parts[0])
                continue
            res["EU" if n.startswith("EU") else n] = [num(parts[0]), num(parts[1]) if len(parts) > 1 else None]
        if len(res) >= 4:
            cands.append((tot, res))
    if exp:
        for tot, res in cands:
            if tot and abs(tot - exp) / exp < 0.05:
                return res
    withtot = [c for c in cands if c[0]]
    if withtot:
        return min(withtot, key=lambda c: c[0])[1]
    return cands[0][1] if len(cands) == 1 and not exp else {}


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


# 총괄 문장: '수출 576.6억 달러(+5.1%), 수입 531.8억 달러(△10.8%), 무역수지 44.8억 달러 흑자' 꼴.
# 6월·12월 보도자료에는 상반기·연간 숫자도 같은 꼴로 있어서, 앞 글자에 그달('12월')이 있는 것을 고르고 합계는 버린다.
TOT = re.compile(r"수출\s*(?:은|액은)?\s*(?:전년\s*(?:동월\s*)?대비\s*[+△]?[\d.]+%\s*(?:증가|감소)한\s*)?([\d,]+\.?\d*)\s*억\s*(?:달러|불)\s*\(\s*([+△-]?[\d.]+)\s*%\s*\)"
                 r"[^\d]{0,12}?수입\s*(?:은)?\s*([\d,]+\.?\d*)\s*억\s*(?:달러|불)\s*\(\s*([+△-]?[\d.]+)\s*%\s*\)"
                 r"(?:\D{0,60}?(?:무역)?수지\s*(?:는)?\s*([+△-]?[\d,]+\.?\d*)\s*억\s*(?:달러|불)\s*(흑자|적자)?)?")
def totals(one, mo):
    best=None
    for m in TOT.finditer(one):
        ctx=one[max(0,m.start()-25):m.start()]
        exp,ey,imp,iy=num(m[1]),num(m[2]),num(m[3]),num(m[4])
        bal=num(m[5]) if m[5] else None
        if bal is not None and m[6]=="적자" and bal>0: bal=-bal
        score=0
        if re.search(rf"(?<!\d){mo}\s*월", ctx): score+=3
        if re.search(r"상반기|연간|’\d\d년\)|‘\d\d년\)|'\d\d년\)|누적|1~\d+월", ctx): score-=5
        if exp and exp>1500: score-=5   # 한 달 수출이 1,500억 달러를 넘으면 상반기·연간 합계
        if bal is not None and exp and imp and abs(exp-imp-bal)>2: bal=round(exp-imp,1)
        if bal is None and exp and imp: bal=round(exp-imp,1)
        c=(score,dict(exp=exp,exp_yoy=ey,imp=imp,imp_yoy=iy,bal=bal))
        if best is None or c[0]>best[0]: best=c
    return best[1] if best and best[0]>=0 else None
TOT2 = re.compile(r"수출은\s*전년\s*(?:동월\s*)?대비\s*([+△]?[\d.]+)\s*%\s*(증가|감소)한\s*([\d,]+\.\d)\s*억\s*달러\s*,?\s*수입은\s*(?:전년\s*(?:동월\s*)?대비\s*)?([+△]?[\d.]+)\s*%\s*(증가|감소)한\s*([\d,]+\.\d)\s*억\s*달러")
def totals2(one, mo):
    a = totals(one, mo)
    for m in TOT2.finditer(one):
        ctx = one[max(0, m.start() - 30):m.start()]
        if re.search(r"상반기|연간|년\s*수출", ctx) and not re.search(rf"(?<!\d){mo}\s*월", ctx):
            continue
        ey = num(m[1].replace("△", "")) * (1 if m[2] == "증가" else -1)
        iy = num(m[4].replace("△", "")) * (1 if m[5] == "증가" else -1)
        exp, imp = num(m[3]), num(m[6])
        if exp > 1500: continue
        b = dict(exp=exp, exp_yoy=ey, imp=imp, imp_yoy=iy, bal=round(exp - imp, 1))
        if not a or abs(a["exp"] - exp) / exp < 0.01:  # 같은 달 값이면 소수점 있는 쪽
            return b
    return a


def parse(data, mo=None):
    pages, tbs = data if isinstance(data, tuple) else (data, [])
    full = "\n".join(pages)
    res = {"items": {}, "regions": {}}
    groups, cur = [], {}
    for t in tables(full):
        keys = [k for k in t if k != "전체"]
        if not keys:
            continue
        if sum(k in REGIONS for k in keys) >= len(keys) / 2:
            if "전체" not in t or not res["regions"] or True:
                res.setdefault("_regs", []).append(t)
            continue
        cur.update({k: v for k, v in t.items() if k != "전체"})
        if "전체" in t:
            groups.append((cur, t["전체"]))
            cur = {}
    if cur:
        groups.append((cur, None))
    res["_groups"] = groups
    res["series"] = series_tables(tbs) if tbs else {}
    one = re.sub(r"\s+", " ", full)
    if mo:
        t = totals2(one, mo)
        if t:
            res.update(t)
        m = re.search(r"1\s*~\s*(\d+)\s*월\s*누[적계]\s*수출(?:액은|은)?\s*(?:전년\s*동기\s*대비\s*[+△]?[\d.]+%\s*(?:증가|감소)한\s*)?((?:\d+\s*조\s*)?[\d,]+)\s*억\s*(?:달러|불)"
                      r"(?:\s*,\s*수입\s*((?:\d+\s*조\s*)?[\d,]+)\s*억\s*(?:달러|불))?", one)
        if m and int(m[1]) == mo:
            jo = lambda t: None if not t else sum(float(x.replace(",", "") or 0) * (10000 if "조" in p else 1) for p, x in [(q, re.sub(r"[^\d,]", "", q)) for q in re.findall(r"\d+\s*조|[\d,]+$", t.strip())])
            res["cum_exp"], res["cum_imp"] = jo(m[2]), jo(m[3])
    m = re.search(r"\*\s*수출\s*([\d,.]+)억\s*달러\s*\(([+△-]?[\d.]+)%\),\s*수입\s*([\d,.]+)억\s*달러\s*\(([+△-]?[\d.]+)%\),\s*수지\s*([+△-]?[\d,.]+)억\s*달러", one)
    if m:
        res.update(exp=num(m[1]), exp_yoy=num(m[2]), imp=num(m[3]), imp_yoy=num(m[4]), bal=num(m[5]))
    m = re.search(r"수출은?\s*전년\s*동월\s*대비\s*[+△]?([\d.]+)%\s*(증가|감소)한\s*([\d,.]+)억\s*달러", one)
    if m and "exp" not in res:
        res["exp"] = num(m[3])
        res["exp_yoy"] = num(m[1]) * (1 if m[2] == "증가" else -1)
    m = re.search(r"수입은?\s*[+△]?([\d.]+)%\s*(증가|감소)한\s*([\d,.]+)억\s*달러", one)
    if m and "imp" not in res:
        res["imp"] = num(m[3])
        res["imp_yoy"] = num(m[1]) * (1 if m[2] == "증가" else -1)
    m = re.search(r"무역수지는?\s*[+△-]?([\d,.]+)억\s*달러\s*(흑자|적자)", one)
    if m and "bal" not in res:
        res["bal"] = num(m[1]) * (1 if m[2] == "흑자" else -1)
    if "exp" not in res and res.get("total"):
        res["exp"], res["exp_yoy"] = res["total"]
    m = re.search(r"일평균\s*수출은?\s*([\d.]+)%\s*(증가|감소)한\s*([\d,.]+)억\s*달러", one)
    if m:
        res["daily"] = num(m[3])
    m = re.search(r"에너지\s*수입은?\s*\(?([\d,.]+)억\s*달러\)?\s*([\d.]+)%\s*(증가|감소)", one)
    if m:
        res["energy_imp"] = [num(m[1]), num(m[2]) * (1 if m[3] == "증가" else -1)]
    exp = res.get("exp")
    # 6월·12월 보도자료에는 상반기·연간 표도 있어서, '전체'가 그달 수출과 맞는 표를 고른다
    ok = [g for g, tot in groups if tot and exp and abs(tot[0] - exp) / exp < 0.05]
    if ok:
        res["items"] = ok[-1]
    elif groups and not any(tot for _, tot in groups):
        res["items"] = groups[0][0]
    elif groups and not exp:
        res["items"] = groups[-1][0]
    # 6월·12월 보도자료에는 상반기·연간 지역 표도 있다. '전체'가 그달 수출과 맞는 표를 고르고,
    # 수출액을 못 읽었으면 '전체'가 가장 작은 표(=한 달 표)를 고른다. '전체'가 없는 표는 다른 표가 없을 때만 쓴다.
    regs = res.pop("_regs", [])
    withtot = [t for t in regs if t.get("전체") and t["전체"][0]]
    pick = None
    if withtot:
        if exp:
            ok_r = [t for t in withtot if abs(t["전체"][0] - exp) / exp < 0.05]
            pick = ok_r[-1] if ok_r else None
        else:
            pick = min(withtot, key=lambda t: t["전체"][0])
    if pick:
        res["regions"] = {("EU" if k.startswith("EU") else k): v for k, v in pick.items() if k != "전체"}
    res.pop("_groups", None)
    if not res["regions"] and tbs:
        res["regions"] = region_tables(tbs, exp)
    if not res["regions"] and regs and not withtot:
        pick = min(regs, key=lambda t: sum(v[0] or 0 for v in t.values()))
        res["regions"] = {("EU" if k.startswith("EU") else k): v for k, v in pick.items() if k != "전체"}
    return res


def _near(months, i, get, k=4):
    v = [get(months[j]) for j in range(max(0, i - k), min(len(months), i + k + 1)) if j != i]
    v = sorted(x for x in v if x is not None)
    return v[len(v) // 2] if len(v) >= 3 else None


def sanity(months):
    """보도자료를 잘못 읽어 들어간 값(상반기·연간 합계, 다른 품목 값 등)을 앞뒤 달과 비교해 걸러낸다"""
    for m in months:  # 수출 총액은 주요 품목 합보다 작을 수 없고, 두 배를 넘지도 않는다
        its = [v[0] for v in (m.get("items") or {}).values() if v and v[0] is not None]
        if m.get("exp") is not None and len(its) >= 10 and not (0.95 * sum(its) <= m["exp"] <= 2 * sum(its)):
            print("[걸러냄]", m["ym"], "exp", m["exp"], "품목 합", round(sum(its), 1))
            m["exp"] = m["exp_yoy"] = None
    for key in ("exp", "imp"):
        for i, m in enumerate(months):
            ref = _near(months, i, lambda x: x.get(key))
            if m.get(key) is not None and ref and not (0.6 * ref <= m[key] <= 1.6 * ref):
                print("[걸러냄]", m["ym"], key, m[key], "주변", ref)
                m[key] = m[key + "_yoy"] = None
    for i, m in enumerate(months):
        e, im, b = m.get("exp"), m.get("imp"), m.get("bal")
        if e is not None and im is not None:
            if b is None or abs(e - im - b) > 2:
                m["bal"] = round(e - im, 1)
        elif b is not None:
            ref = _near(months, i, lambda x: x.get("exp"))
            if ref and abs(b) > 0.5 * ref:
                print("[걸러냄]", m["ym"], "bal", b)
                m["bal"] = None
        if m.get("daily") is not None and m.get("exp") and not (0.025 <= m["daily"] / m["exp"] <= 0.06):
            m["daily"] = None
    names = {n for m in months for n in (m.get("regions") or {})}
    for n in names:
        get = lambda x, n=n: ((x.get("regions") or {}).get(n) or [None])[0]
        bad = []
        for i, m in enumerate(months):
            v, ref = get(m), _near(months, i, get)
            if v is not None and ref and not (0.4 * ref <= v <= 2.5 * ref):
                bad.append(i)
        for i in bad:
            print("[걸러냄] 지역", months[i]["ym"], n, months[i]["regions"][n])
            months[i]["regions"] = {k: v for k, v in months[i]["regions"].items() if k != n}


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
    if dn_ma >= 4 and st < 3:  # 1년 전보다 계속 늘고 있으면 '점점 감소'라고 하지 않는다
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


RAW_AUDIO = "https://raw.githubusercontent.com/shbaek126-arch/invest-board/audio-trade/trade.mp3"


def josa(w, a, b):
    c = w[-1]
    return w + (a if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else b)


def brief_script(months, items):
    if not months:
        return ""
    L = months[-1]
    mo = int(L["ym"][5:])
    def amt(v):
        return f"{v:,.0f}억 달러" if v is not None else ""
    def pc(v):
        return f"{abs(v):.1f}퍼센트 {'늘었' if v > 0 else '줄었'}" if v is not None else ""
    def ieyo(w):  # 받침 있으면 '이에요'
        c = w[-1]
        return "이에요" if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else "예요"
    def ga(w):
        c = w[-1]
        return "이" if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else "가"
    out = [f"{mo}월 수출입 동향이에요."]
    if L.get("exp") is not None:
        out.append(f"수출은 {amt(L['exp'])}로 1년 전보다 {pc(L.get('exp_yoy'))}고, 수입은 {amt(L.get('imp'))}로 {pc(L.get('imp_yoy'))}어요.")
    if L.get("bal") is not None:
        out.append(f"무역수지는 {amt(abs(L['bal']))} {'흑자' if L['bal'] >= 0 else '적자'}예요.")
    top = sorted([x for x in items if x["last_ym"] == L["ym"] and x["last"] is not None], key=lambda x: -x["last"])[:3]
    if top:
        out.append("수출이 가장 큰 품목을 보면 " + ", ".join(f"{x['name']}{ga(x['name'])} {amt(x['last'])}" for x in top) + " 순이에요.")
    for tag, say in (("뜨는 품목", "요즘 빠르게 뜨는 품목은"), ("점점 증가", "꾸준히 늘고 있는 품목은"), ("점점 감소", "점점 줄고 있는 품목은"),
                     ("꺾이는 품목", "늘다가 줄기 시작한 품목은"), ("살아나는 품목", "줄다가 다시 늘기 시작한 품목은")):
        a = [x["name"] for x in items if tag in x["tags"]]
        if a:
            out.append(f"{say} {', '.join(a[:4])}{ieyo(a[:4][-1])}.")
    return " ".join(out)


# 품목 -> 주식시장에서 이어지는 업종 (수출 숫자를 주식 흐름과 엮어 읽기 위한 짝)
SECTOR = {"반도체": "반도체", "컴퓨터": "서버·데이터센터 부품", "석유제품": "정유", "전기기기": "전력기기(변압기·전선)",
          "화장품": "화장품", "선박": "조선", "이차전지": "2차전지", "자동차": "자동차", "자동차부품": "자동차부품",
          "바이오헬스": "바이오·제약", "철강": "철강", "석유화학": "화학", "디스플레이": "디스플레이",
          "무선통신기기": "스마트폰 부품", "일반기계": "기계", "비철금속": "비철금속", "농수산식품": "음식료",
          "가전": "가전", "섬유": "섬유·의류", "생활용품": "생활용품", "정밀기기": "정밀기기", "플라스틱제품": "플라스틱"}


def _pf(v):
    return f"{'+' if v > 0 else ''}{v:.1f}%"


def jlist(names, a="은", b="는"):
    """['A', 'B'] -> 'A, B는' (마지막 낱말에 맞는 조사)"""
    names = list(names)
    return ", ".join(names[:-1] + [josa(names[-1], a, b)]) if names else ""


def _avg(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def insights(total, items, regions):
    """숫자를 '무슨 뜻인지'로 풀어 쓴 수출입 인사이트. [{h, t, tone}] (tone: up/down/'')"""
    M = [m for m in total if m.get("exp") is not None]
    if len(M) < 4:
        return []
    L = M[-1]
    lym = L["ym"]
    by = {m["ym"]: m for m in total}
    ya = by.get(f"{int(lym[:4]) - 1}{lym[4:]}") or {}
    out = []
    # 1) 전체 수출 흐름: 최근 3개월과 그 앞 3개월의 증가 폭, 연속 증가
    y3, y3p = _avg([m.get("exp_yoy") for m in M[-3:]]), _avg([m.get("exp_yoy") for m in M[-6:-3]])
    st = streak([m.get("exp_yoy") for m in M])
    if y3 is not None:
        t = f"최근 3개월 수출은 1년 전보다 평균 {_pf(y3)}"
        if y3p is not None:
            gap = y3 - y3p
            t += f"로, 그 앞 3개월({_pf(y3p)})보다 " + ("증가 폭이 더 커졌어요. 수출 경기가 빨라지는 중이에요." if gap >= 5 and y3 > 0 else
                                                     "증가 폭이 줄었어요. 늘고는 있지만 속도는 느려지는 중이에요." if gap <= -5 and y3 > 0 else
                                                     "감소 폭이 커졌어요. 수출 경기가 식는 쪽이에요." if gap <= -5 else
                                                     "감소 폭이 줄었어요. 다음 달 발표에서도 줄어드는 폭이 작아지고 증가율이 0% 위로 올라오면 바닥을 지난 쪽이에요. 다시 커지면 아직 식는 중이에요." if gap >= 5 else "비슷한 속도예요.")
        else:
            t += "예요."
        if abs(st) >= 3:
            t += f" {abs(st)}개월 연속 1년 전보다 {'많아요' if st > 0 else '적어요'}."
        out.append({"h": "수출 흐름", "t": t, "tone": "up" if y3 > 0 else "down"})
    # 2) 한 품목 쏠림: 1위 품목의 비중과, 그 품목을 뺀 나머지 수출의 증감
    cur = sorted([x for x in items if x.get("last_ym") == lym and x.get("last") is not None], key=lambda x: -x["last"])
    if cur and L.get("exp"):
        top = cur[0]
        sh = top["last"] / L["exp"] * 100
        prev_amt = next((a for ym, a, _ in top["ser"] if ym == ya.get("ym")), None)
        if sh >= 25:
            t = f"{josa(top['name'], '이', '가')} {int(lym[5:])}월 수출의 {sh:.0f}%예요."
            if prev_amt and ya.get("exp"):
                psh = prev_amt / ya["exp"] * 100
                t += f" 1년 전 같은 달엔 {psh:.0f}%였어요."
                rest, rest0 = L["exp"] - top["last"], ya["exp"] - prev_amt
                if rest0 > 0:
                    rr = (rest / rest0 - 1) * 100
                    t += f" {josa(top['name'], '을', '를')} 뺀 나머지 수출은 1년 전보다 {_pf(rr)}" + (
                        "라, 전체 수출 증가는 대부분 이 한 품목 덕분이에요." if rr < (L.get("exp_yoy") or 0) / 3 else "로 나머지도 함께 늘고 있어요.")
            t += f" 그래서 수출 숫자는 {SECTOR.get(top['name'], top['name'])} 경기와 함께 움직여요."
            out.append({"h": "한 품목 쏠림", "t": t, "tone": ""})
    # 3) 뜨는 쪽 / 식는 쪽 / 살아나는 쪽 -> 이어지는 업종
    hot = [x for x in items if "뜨는 품목" in x["tags"] or ("점점 증가" in x["tags"] and (x.get("yoy3") or 0) >= 20)]
    hot.sort(key=lambda x: -(x.get("last") or 0))
    if hot:
        nm = [x["name"] for x in hot[:5]]
        sec = [SECTOR.get(n, n) for n in nm]
        out.append({"h": "수출이 받쳐 주는 업종", "t": f"{', '.join(f'{x['name']}({_pf(x['yoy3'])})' for x in hot[:5] if x.get('yoy3') is not None)}, 이 품목들은 최근 3개월 수출이 빠르게 늘고 있어요. "
                    f"주식으로는 {', '.join(dict.fromkeys(sec))} 업종과 이어져요. 기대만이 아니라 실제 수출 숫자가 받쳐 주는 곳이라, 이 업종의 실적 발표와 주가가 수출 흐름을 따라가는지 같이 보면 좋아요.", "tone": "up"})
    cold = [x for x in items if {"꺾이는 품목", "점점 감소"} & set(x["tags"]) or (x.get("streak") or 0) <= -3]
    if cold:
        out.append({"h": "식는 쪽", "t": f"{jlist(x['name'] for x in cold[:5])} 수출이 줄거나 늘다가 꺾였어요"
                    f"({', '.join(SECTOR.get(x['name'], x['name']) for x in cold[:5])} 업종). 일시적인지 보려면 다음 달에도 1년 전보다 줄어드는지 확인해 보세요.", "tone": "down"})
    back = [x for x in items if "살아나는 품목" in x["tags"]]
    if back:
        out.append({"h": "살아나는 쪽", "t": f"{jlist(x['name'] for x in back[:5])} 줄다가 최근 다시 늘기 시작했어요. 아직 한두 달 숫자라, 두세 달 더 늘어야 회복이라고 볼 수 있어요.", "tone": "up"})
    # 4) 지역: 가장 빨리 느는 곳과 줄어드는 곳
    rg = [r for r in regions if r.get("yoy") is not None and r.get("last")]
    if rg:
        big = sorted(rg, key=lambda r: -r["last"])[:3]
        fast = max(rg, key=lambda r: r["yoy"])
        down = [r for r in rg if r["yoy"] < 0]
        t = f"수출이 큰 곳은 {', '.join(f'{r['name']}({_pf(r['yoy'])})' for r in big)} 순이고, " + (f"그중 {josa(fast['name'], '이', '가')} 가장 빨리 늘었어요." if fast in big else f"가장 빨리 늘어난 곳은 {fast['name']}({_pf(fast['yoy'])})예요.")
        if down:
            t += f" {jlist(r['name'] for r in down)} 1년 전보다 줄었어요."
        out.append({"h": "나라·지역", "t": t, "tone": ""})
    # 5) 수입과 무역수지
    if L.get("imp_yoy") is not None and L.get("bal") is not None:
        i3 = _avg([m.get("imp_yoy") for m in M[-3:]])
        t = f"수입은 최근 3개월 평균 {_pf(i3)}로 수출보다 " + ("덜 늘어" if y3 is not None and i3 < y3 else "더 늘어") + \
            f" 무역수지가 {'흑자' if L['bal'] >= 0 else '적자'} {abs(L['bal']):,.0f}억 달러예요."
        if ya.get("bal") is not None:
            t += f" 1년 전 같은 달({'흑자' if ya['bal'] >= 0 else '적자'} {abs(ya['bal']):,.0f}억 달러)보다 " + ("좋아졌어요." if L["bal"] > ya["bal"] else "나빠졌어요.")
        t += " 흑자가 크면 달러가 많이 들어와 원화에는 힘이 되는 쪽이에요."
        out.append({"h": "수입·무역수지", "t": t, "tone": "up" if L["bal"] >= 0 else "down"})
    # 6) 다음 발표에서 볼 것
    if cur:
        top = cur[0]
        if top.get("yoy3") is not None:
            out.append({"h": "다음 달에 볼 것", "t": f"다음 달 1일 발표에서 {top['name']} 증가율이 최근 3개월 평균({_pf(top['yoy3'])})보다 크게 낮아지면, 전체 수출을 끌어올리던 힘이 약해진다는 첫 신호예요. "
                        "작년 숫자가 높았던 달은 증가율이 낮게 나오기 쉬우니, 금액(억 달러)도 같이 보세요.", "tone": ""})
    return out


def brief_audio(text):
    try:
        import asyncio
        import edge_tts
    except Exception:  # noqa: BLE001
        return None
    d = Path("/tmp/trade-audio")
    d.mkdir(parents=True, exist_ok=True)
    voice = __import__("os").environ.get("BRIEF_VOICE") or "ko-KR-SunHiNeural"
    try:
        from ttsnorm import paced  # 문장마다 고른 속도로 (2026-12-06)
        asyncio.run(paced([x for x in re.split(r"\n\s*\n", text) if x.strip()] or [text], d / "trade.mp3", voice))
        return RAW_AUDIO
    except Exception as e:  # noqa: BLE001
        print("[실패] 음성", e, file=sys.stderr)
        return None


def main():
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    found = find_releases(cache)
    print("보도자료", len(found), sorted(found)[-3:] if found else "", flush=True)
    read = 0
    for ym, aid in sorted(found.items(), reverse=True):
        if ym in cache and cache[ym].get("aid") == aid and cache[ym].get("v") == PARSER:
            continue
        if read >= MAX_READ:  # 정부 사이트가 느려서 한 번에 다 읽지 않고 다음 실행에 이어서 읽는다
            print("다음에 이어서 읽음", ym)
            continue
        read += 1
        try:
            pages, url = pdf_text(aid)
            if not pages:
                print("PDF 없음", ym, aid)
                continue
            res = parse(pages, int(ym[5:]))
            res.update({"ym": ym, "aid": aid, "url": url, "v": PARSER})
            cache[ym] = res
            print(ym, "품목", len(res["items"]), "지역", len(res["regions"]), "수출", res.get("exp"), res.get("exp_yoy"), flush=True)
            CACHE.parent.mkdir(exist_ok=True)
            CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            print("[실패]", ym, aid, e, file=sys.stderr)
        time.sleep(1)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # 부록 13개월 표(옛 보도자료부터 차례로 덮어씀) + 그달 보도자료 본표(가장 정확) 합치기
    merged = {}
    for v in sorted(cache.values(), key=lambda v: v["ym"]):
        for name, ser in (v.get("series") or {}).items():
            for ym, av in ser.items():
                merged.setdefault(ym, {})[name] = av
    # 본문 품목 표는 해에 따라 칸이 밀려 읽히는 경우가 있어서(예: 2025년 자동차 칸에 다른 품목 값),
    # 부록 13개월 표(여러 보도자료에 거듭 실려 믿을 만함)를 먼저 쓰고, 본문 표는 부록에 없는 품목만 채운다.
    # 부록과 겹치는 품목 중 값이 다른 게 많으면 그달 본문 표는 통째로 믿지 않는다.
    for v in cache.values():
        own = {clean_name(k): x for k, x in (v.get("items") or {}).items() if clean_name(k)}
        if len(own) < 12:
            continue
        have = merged.setdefault(v["ym"], {})
        both = [k for k in own if k in have and have[k][0] is not None and own[k][0] is not None]
        off = sum(1 for k in both if abs(own[k][0] - have[k][0]) > max(1.0, 0.1 * have[k][0]))
        if both and off >= max(2, len(both) // 4):
            print("본문 품목 표 칸 어긋남, 부록만 씀", v["ym"], off, "/", len(both))
            continue
        for k, x in own.items():
            have.setdefault(k, x)
    months = []
    for ym in sorted(merged):
        base = dict(cache.get(ym) or {"ym": ym, "regions": {}})
        base["items"] = merged[ym]
        base.setdefault("regions", {})
        months.append(base)
    months = [m for m in months if len(m["items"]) >= 8]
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
    sanity(months)
    rnames = []
    for m in months[-12:]:
        for k in m["regions"]:
            if k not in rnames:
                rnames.append(k)
    regions = []
    for n in rnames:
        ser = [[m["ym"]] + (m["regions"].get(n) or [None, None]) for m in months]
        regions.append({"name": n, "ser": ser, "last": ser[-1][1], "yoy": ser[-1][2], "s12": slope([x[1] for x in ser[-12:]])})
    total = [{k: m.get(k) for k in ("ym", "exp", "exp_yoy", "imp", "imp_yoy", "bal", "daily", "cum_exp", "cum_imp", "url")} for m in months]
    script = brief_script(months, items)
    ins = insights(total, items, regions)
    if ins:
        say = " ".join(re.sub(r"\s*\([^)]*\)", "", x["t"]) for x in ins[:4])  # 괄호 속 숫자는 읽지 않는다
        say = re.sub(r"\+([\d.]+)%", r"\1퍼센트", re.sub(r"-([\d.]+)%", r"마이너스 \1퍼센트", say))
        script += " 흐름을 풀어 보면요. " + say
    now = datetime.now(timezone.utc)
    kst = now.astimezone(__import__("datetime").timezone(__import__("datetime").timedelta(hours=9)))
    old_brief = {}
    try:
        old_brief = json.loads(OUT.read_text(encoding="utf-8")).get("brief") or {}
    except Exception:  # noqa: BLE001
        pass
    from ttsnorm import TTS_NORM_VER
    if old_brief.get("script") == script and old_brief.get("audio"):
        brief = old_brief  # 내용이 같으면 음성을 다시 만들지 않는다
        if old_brief.get("norm") != TTS_NORM_VER:  # 읽는 방식이 바뀌었으면 음성만 새로
            au = brief_audio(script)
            brief = {**old_brief, "audio": au, "norm": TTS_NORM_VER} if au else old_brief
    else:
        brief = {"script": script, "date": kst.strftime("%Y-%m-%d"), "time": kst.strftime("%H:%M"), "audio": brief_audio(script) if script else None, "norm": TTS_NORM_VER}
    OUT.write_text(json.dumps({"updated": now.isoformat(timespec="seconds"), "source": "산업통상부 보도자료 '월 수출입 동향' (관세청 통관 잠정치)",
                               "months": total, "items": items, "regions": regions, "insight": ins, "brief": brief}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 월", len(months), "품목", len(items), "지역", len(regions))


if __name__ == "__main__":
    main()
