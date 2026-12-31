"""누가 사고 파나: 종목·분야별 외국인·기관·개인 매매 방향 + 국민연금 국내주식 보유·지분 변화 -> docs/whobuys.json, 종목별 하루 기록 docs/inv/<코드>.json

- 종목별 투자자 매매: 네이버 증권 종목 '투자자별 매매동향' (최근 60거래일, 순매수 주식 수 x 그날 종가 = 추정 금액)
  60일보다 앞은 다음 금융 종목 투자자 기록(외국인·기관, 약 300거래일)으로 한 번 채우고 캐시에 쌓는다. 그 기간 개인은 -(외국인+기관) 추정
  대상: 코스피 시총 상위 200 + 코스닥 시총 상위 100 + 국민연금 보유 상위 종목 + 보드가 매주 늘리거나 남겨 둔 국내 종목(grow.json, 표시 g)
- 분야: 네이버 증권 업종(종목별, 캐시) -> 보기 쉬운 분야로 묶음
- 국민연금 전체 보유종목: 공공데이터포털 '국민연금공단_국내주식 투자정보'(연말 기준, 평가액·비중·지분율)
- 국민연금 지분 변화: DART 전자공시 '주식등의대량보유상황보고서'(제출인 국민연금공단, 5% 이상 보유 종목의 1%p 이상 변동)
연기금의 종목별 하루 매매는 한국거래소가 로그인 회원에게만 주므로 쓰지 않는다.
"""
import html
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import krclose

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "whobuys.json"
CACHE = ROOT / "data" / "whobuys_cache.json"
INV = ROOT / "docs" / "inv"  # 종목별 하루 기록(화면 "종목별 매수·매도 추세", 종목마다 파일 하나)
INV_DAYS = 260
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
T0 = time.time()
BUDGET = 25 * 60  # 이 시간 넘으면 남은 공시는 다음 실행에서 읽는다
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
DART = {"User-Agent": "Mozilla/5.0", "Referer": "https://dart.fss.or.kr/dsab007/main.do"}
EOK = 1e8
PERIODS = [1, 5, 20, 60, 120, 250]
KEEP = 300  # 종목별 매매 기록 보관 일수(거래일)
DM = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/"}

# 네이버 업종 이름 -> 보기 쉬운 분야 (위에서부터 먼저 맞는 것)
SECTORS = [
    ("반도체", r"반도체"),
    ("2차전지·전기장비", r"전기제품|전기장비|배터리"),
    ("IT기기·전자부품", r"전자장비|전자제품|디스플레이|핸드셋|컴퓨터|통신장비|사무용|전자"),
    ("자동차", r"자동차"),
    ("조선·방산·기계", r"조선|우주항공|국방|기계|복합기업"),
    ("건설·건자재", r"건설|건축"),
    ("화학·철강·소재", r"화학|철강|금속|광물|종이|목재|포장|비철"),
    ("에너지·전력", r"석유|가스|유틸리티|에너지|전력"),
    ("금융", r"은행|증권|보험|카드|금융|창업투자|부동산|자본시장"),
    ("바이오·헬스케어", r"제약|생물공학|생명과학|건강관리|의료"),
    ("인터넷·소프트웨어·게임", r"소프트웨어|IT서비스|양방향|인터넷|게임"),
    ("통신·미디어·엔터", r"통신|방송|미디어|엔터|광고|출판|영화"),
    ("운송·물류", r"운송|항공사|해운|물류|도로|철도|항만"),
    ("소비재·유통", r"화장품|문구|식품|음료|담배|유통|백화점|소매|판매|섬유|의류|호텔|레저|레스토랑|가정용|가구|교육|생활|다각화된소비자"),
]


def num(v):
    try:
        return float(str(v).replace(",", "").replace("+", "").replace("%", ""))
    except (TypeError, ValueError):
        return None


def get(url, h=NV, **k):
    for i in range(2):
        try:
            r = requests.get(url, headers=h, timeout=15, **k)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            if i == 1:
                raise
            time.sleep(1)


def pmap(fn, items, workers=8):
    """여러 개를 동시에 받는다. 실패한 것은 None"""
    def safe(x):
        try:
            return fn(x)
        except Exception as e:  # noqa: BLE001
            print("실패", x, str(e)[:120], file=sys.stderr)
            return None
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(safe, items))


def sector_of(name):
    for g, rx in SECTORS:
        if name and re.search(rx, name):
            return g
    return "기타"


def market_list():
    """코스피·코스닥 전체 종목(시총 순). 이름->코드 찾기에도 쓴다"""
    jobs = [(mk, p) for mk, n in (("KOSPI", 12), ("KOSDAQ", 20)) for p in range(1, n + 1)]
    pages = pmap(lambda x: get(f"https://m.stock.naver.com/api/stocks/marketValue/{x[0]}?page={x[1]}&pageSize=100").json(), jobs)
    out = []
    for (mk, p), j in zip(jobs, pages):
        for k, s in enumerate((j or {}).get("stocks", [])):
            out.append({"code": s["itemCode"], "name": s["stockName"], "mk": "P" if mk == "KOSPI" else "Q", "end": s.get("stockEndType"),
                        "rank": (p - 1) * 100 + k, "cap": num(s.get("marketValue"))})  # 억원
    return out


def industries():
    names = {}
    j = get("https://m.stock.naver.com/api/stocks/industry?page=1&pageSize=100").json()
    for g in j.get("groups", []):
        names[str(g["no"])] = g["name"]
    return names


def industry_code(code):
    j = get(f"https://m.stock.naver.com/api/stock/{code}/integration").json()
    return str(j.get("industryCode") or "")


SHUT = krclose.load()


def trend(code):
    rows = get(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=60").json()
    out = []
    for r in rows:
        px = num(r.get("closePrice")) or 0
        f, o, i = (num(r.get(k)) or 0 for k in ("foreignerPureBuyQuant", "organPureBuyQuant", "individualPureBuyQuant"))
        out.append([r["bizdate"], round(f * px / EOK, 1), round(o * px / EOK, 1), round(i * px / EOK, 1), num(r.get("foreignerHoldRatio")), px])
    out.sort()
    v = SHUT[0].get(code)
    if v and out and out[-1][0].replace("-", "") == SHUT[1].replace("-", ""):   # 마지막 날 주가는 저녁 거래가 섞이기 전의 정규장 마감 값
        out[-1][5] = v[0]
    return out


def deep(code):
    """다음 금융: 종목별 외국인·기관 순매수(주식 수) 약 300거래일. 개인은 -(외국인+기관)으로 추정"""
    out = []
    for page in (1, 2, 3):
        j = get(f"https://finance.daum.net/api/investor/days?page={page}&perPage=100&symbolCode=A{code}&pagination=true", h=DM).json()
        for r in j.get("data") or []:
            px = num(r.get("tradePrice")) or 0
            f = (num(r.get("foreignStraightPurchaseVolume")) or 0) * px / EOK
            o = (num(r.get("institutionStraightPurchaseVolume")) or 0) * px / EOK
            rate = num(r.get("foreignOwnSharesRate"))
            out.append([r["date"][:10].replace("-", ""), round(f, 1), round(o, 1), round(-(f + o), 1), round(rate * 100, 2) if rate is not None else None, px, 1])
        if page >= (j.get("totalPages") or 1):
            break
        time.sleep(0.3)
    return out


def streak(vals):
    n, s = 0, 0
    for v in reversed(vals):
        sg = 1 if v > 0 else -1 if v < 0 else 0
        if not sg or (s and sg != s):
            break
        s, n = sg, n + 1
    return s * n


def kind_codes():
    """한국거래소 KIND 상장법인 목록 -> {회사명: 종목코드}"""
    r = get("https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13", {"User-Agent": "Mozilla/5.0"})
    t = r.content.decode("euc-kr", "ignore")
    out = {}
    for tr in re.findall(r"<tr>(.*?)</tr>", t, re.S):
        tds = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(tds) >= 3 and re.fullmatch(r"\w{6}", tds[2]):
            out[tds[0]] = tds[2]
    return out


def norm(n):
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", n or "").upper()


def nps_year(cache):
    """공공데이터포털 국민연금 국내주식 투자정보(연말) CSV"""
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    pk = "3070507"
    page = s.get(f"https://www.data.go.kr/data/{pk}/fileData.do", timeout=30).text
    ud = re.search(r"uddi:[0-9a-f-]+", page).group(0)
    title = (re.search(r'og:title" content="([^"]+)"', page) or [None, ""])[1]
    if cache.get("nps_year", {}).get("title") == title and cache["nps_year"].get("rows"):
        return cache["nps_year"]
    j = s.get(f"https://www.data.go.kr/tcs/dss/selectFileDataDownload.do?recommendDataYn=Y&publicDataPk={pk}&publicDataDetailPk={ud}",
              headers={"Referer": f"https://www.data.go.kr/data/{pk}/fileData.do"}, timeout=30).text
    a = re.search(r'"atchFileId"\s*:\s*"([^"]+)"', j).group(1)
    sn = (re.search(r'"fileDetailSn"\s*:\s*"?(\d+)', j) or [None, "1"])[1]
    b = s.get(f"https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={a}&fileDetailSn={sn}", timeout=60).content
    try:
        t = b.decode("utf-8-sig")
    except UnicodeDecodeError:
        t = b.decode("cp949", "ignore")
    rows = []
    for line in t.splitlines()[1:]:
        p = [x.strip() for x in line.split(",")]
        if len(p) >= 5 and p[0].isdigit():
            rows.append([p[1], num(p[2]), num(p[3]), num(p[4])])  # 이름, 평가액(억), 비중%, 지분율%
    asof = (re.search(r"(\d{4})(\d{2})(\d{2})\s*$", title) or re.search(r"(\d{4})년", title))
    d = {"title": title, "asof": f"{asof.group(1)}-12-31" if asof else "", "rows": rows}
    print("국민연금 연말 보유", title, len(rows), flush=True)
    return d


def dart_list(start, end):
    out, page = [], 1
    form = {"maxResults": "100", "maxLinks": "10", "sort": "date", "series": "desc",
            "textPresenterNm": "국민연금공단", "startDate": start, "endDate": end, "publicType": "D001"}
    while page <= 20:
        for i in range(3):
            try:
                r = requests.post("https://dart.fss.or.kr/dsab007/detailSearch.ax", headers=DART, timeout=60, data=dict(form, currentPage=str(page)))
                break
            except Exception as e:  # noqa: BLE001
                if i == 2:
                    raise
                print("DART 목록 재시도", e, flush=True)
                time.sleep(5)
        t = r.text
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
        got = 0
        for tr in rows:
            m = re.search(r"rcpNo=(\d{14})", tr)
            if not m:
                continue
            cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if "국민연금" not in " ".join(cells):
                continue
            name = re.sub(r"^(유|코|넥|기)\s+", "", cells[1]) if len(cells) > 1 else ""
            name = re.sub(r"\s+IR$", "", name)
            out.append({"rcp": m.group(1), "name": name, "title": cells[2] if len(cells) > 2 else "", "filed": cells[4].replace(".", "-") if len(cells) > 4 else ""})
            got += 1
        if got < 100:
            break
        page += 1
        time.sleep(0.5)
    return out


def dart_detail(rcp):
    t = get(f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}", DART).text
    dcm = re.search(r"node1\['dcmNo'\]\s*=\s*\"(\d+)\"", t)
    ele = re.search(r"node1\['eleId'\]\s*=\s*\"(\d+)\"", t)
    if not dcm:
        return None
    v = get(f"https://dart.fss.or.kr/report/viewer.do?rcpNo={rcp}&dcmNo={dcm.group(1)}&eleId={ele.group(1) if ele else 1}&offset=0&length=0&dtd=dart4.xsd", DART).text
    s = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", v))).replace("\xa0", " ")
    d = {}
    m = re.search(r"보고서작성기준일\s*:\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", s)
    if m:
        d["asof"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"회사코드\s*(\w{6})", s)
    if m:
        d["code"] = m.group(1)
    m = re.search(r"보유주식등의 수 및 보유비율.*?직전 보고서\s*([\d,\-]+)\s*([\d.\-]+)\s*이번 보고서\s*([\d,]+)\s*([\d.]+)", s)
    if m:
        d["prev"] = num(m.group(2)) if m.group(2) not in ("-", "") else None
        d["now"] = num(m.group(4))
        d["shares"] = num(m.group(3))
    m = re.search(r"보고사유\s*(.+?)\s*보유목적", s)
    if m:
        d["why"] = m.group(1)[:40]
    m = re.search(r"보유목적\s*(\S+)", s)
    if m:
        d["aim"] = m.group(1)
    return d


def inv_file(code, name, rows):
    """종목 하나의 하루 기록. 줄 = [날짜, 외국인, 기관, 개인, 외국인 보유율, 종가, (1=개인 추정)], 금액은 억원(주식 수 x 종가 추정)"""
    rows = rows[-INV_DAYS:]
    d = rows[-1][0]
    return {"c": code, "n": name, "as_of_timestamp": f"{d[:4]}-{d[4:6]}-{d[6:]}T15:30:00+09:00", "max_age_hours": 96, "source_tier": "aggregator_api",
            "source_url": f"https://m.stock.naver.com/api/stock/{code}/trend", "status": "ESTIMATE", "rows": rows}


def write_inv(uni, hist):
    INV.mkdir(parents=True, exist_ok=True)
    n = 0
    for c, s in uni.items():
        if hist.get(c):
            (INV / f"{c}.json").write_text(json.dumps(inv_file(c, s["name"], hist[c]), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            n += 1
    print("종목별 하루 기록", n, flush=True)


def grown(uni, allst):
    """🌱 grow.py 가 매주 늘리거나 남겨 둔 국내 종목 가운데 위 대상에 없는 것"""
    try:
        G = json.loads((ROOT / "docs" / "grow.json").read_text(encoding="utf-8"))["items"]
    except (OSError, ValueError, KeyError):
        return {}
    at = {s["code"]: s for s in allst}
    return {c: dict(at.get(c) or {"code": c, "name": x["n"], "mk": "", "cap": None}, g=1) for c, x in ((k[3:], x) for k, x in G.items() if k.startswith("kr:")) if c not in uni}


def save_cache(cache):
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    cache.setdefault("ind", {})
    cache.setdefault("dart", {})
    cache.setdefault("hist", {})
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        old = {}

    # 1) 국민연금 연말 보유
    try:
        cache["nps_year"] = nps_year(cache)
    except Exception as e:  # noqa: BLE001
        print("[실패] 국민연금 연말 보유", e, file=sys.stderr)
    try:
        codes = kind_codes()
        cache["kind"] = codes
    except Exception as e:  # noqa: BLE001
        print("[실패] KIND 목록", e, file=sys.stderr)
        codes = cache.get("kind", {})
    by_norm = {norm(k): v for k, v in codes.items()}

    # 2) 대상 종목
    uni, allst = {}, []
    try:
        allst = market_list()
        for s in allst:
            codes.setdefault(s["name"], s["code"])
            by_norm.setdefault(norm(s["name"]), s["code"])
            if s["end"] == "stock" and s["rank"] < (200 if s["mk"] == "P" else 100):
                uni[s["code"]] = s
        print("전체 종목", len(allst), "대상", len(uni), flush=True)
    except Exception as e:  # noqa: BLE001
        print("[실패] 시총 목록", e, file=sys.stderr)
    nps_rows = (cache.get("nps_year") or {}).get("rows", [])
    nps_codes = []
    for nm, val, w, st in nps_rows:
        c = codes.get(nm) or by_norm.get(norm(nm))
        nps_codes.append(c)
        if c and c not in uni and len([x for x in nps_codes if x]) <= 150:
            uni[c] = {"code": c, "name": nm, "mk": "", "cap": None}
    uni.update(grown(uni, allst))

    # 3) 업종
    try:
        ind_names = industries()
        cache["ind_names"] = ind_names
    except Exception as e:  # noqa: BLE001
        print("[실패] 업종 목록", e, file=sys.stderr)
        ind_names = cache.get("ind_names", {})
    need = list(dict.fromkeys(c for c in list(uni) + [c for c in nps_codes if c] if c not in cache["ind"]))
    for c, v in zip(need, pmap(industry_code, need)):
        if v is not None:
            cache["ind"][c] = v
    save_cache(cache)
    print("업종", len(need), "새로 받음", round(time.time() - T0), "초", flush=True)
    print("업종 이름", sorted(set(ind_names.values())), flush=True)

    def sec(c):
        return sector_of(ind_names.get(cache["ind"].get(c, ""), ""))

    # 4) 종목별 투자자 매매
    stocks = []
    got = pmap(trend, list(uni))
    need = [c for c in uni if len(cache["hist"].get(c) or []) < 200 and not (cache.get("deep_done") or {}).get(c)]
    if need:
        cache.setdefault("deep_done", {})
        for c, rows in zip(need, pmap(deep, need, workers=3)):
            if rows:
                old_rows = {r[0]: r for r in cache["hist"].get(c) or []}
                for r in rows:
                    old_rows.setdefault(r[0], r)
                cache["hist"][c] = [old_rows[k] for k in sorted(old_rows)][-KEEP:]
                cache["deep_done"][c] = NOW.strftime("%Y-%m-%d")
        print("1년치 채움", len(need), round(time.time() - T0), "초", flush=True)
    for c, rows in zip(list(uni), got):
        if rows:  # 네이버 60일(개인 실제값)이 다음 추정보다 우선
            h = {r[0]: r for r in cache["hist"].get(c) or []}
            h.update({r[0]: r for r in rows})
            cache["hist"][c] = [h[k] for k in sorted(h)][-KEEP:]
    cache["hist"] = {c: v for c, v in cache["hist"].items() if c in uni}
    save_cache(cache)
    write_inv(uni, cache["hist"])
    for (c, s) in uni.items():
        rows = cache["hist"].get(c) or []
        if not rows:
            continue
        sums = [[round(sum(r[k] for r in rows[-n:]), 1) for n in PERIODS] for k in (1, 2, 3)]
        stk = [streak([r[k] for r in rows]) for k in (1, 2, 3)]
        fr = [rows[-1][4], rows[max(0, len(rows) - 21)][4], rows[max(0, len(rows) - 61)][4], rows[max(0, len(rows) - 250)][4]]
        px = rows[-1][5]
        ch20 = round((px / rows[max(0, len(rows) - 21)][5] - 1) * 100, 1) if rows[max(0, len(rows) - 21)][5] else None
        stocks.append({"c": c, "n": s["name"], "mk": s["mk"], "cap": s["cap"], "sec": sec(c), "ind": ind_names.get(cache["ind"].get(c, ""), ""),
                       "f": sums[0], "o": sums[1], "i": sums[2], "st": stk, "fr": fr, "px": px, "ch20": ch20,
                       "d": rows[-1][0], "days": len(rows), "est": next((i for i, r in enumerate(reversed(rows)) if len(r) > 6), None), "spark": [[r[1], r[2], r[3]] for r in rows[-20:]], **({"g": 1} if s.get("g") else {})})
    print("종목", len(stocks), round(time.time() - T0), "초", flush=True)

    # 5) 분야별 합계
    secs = {}
    for s in stocks:
        g = secs.setdefault(s["sec"], {"sec": s["sec"], "n": 0, "f": [0] * len(PERIODS), "o": [0] * len(PERIODS), "i": [0] * len(PERIODS), "cap": 0})
        g["n"] += 1
        g["cap"] += s["cap"] or 0
        for k in ("f", "o", "i"):
            g[k] = [round(a + b, 1) for a, b in zip(g[k], s[k])]
    sectors = sorted(secs.values(), key=lambda g: -g["cap"])

    # 6) DART 국민연금 5% 공시
    end = datetime.now(KST)
    pending = 0
    try:
        lst = dart_list((end - timedelta(days=400)).strftime("%Y%m%d"), end.strftime("%Y%m%d"))
        print("DART 목록", len(lst), round(time.time() - T0), "초", flush=True)
        todo = [it for it in lst if it["rcp"] not in cache["dart"]]
        new = fails = 0
        for it in todo:  # DART는 빨리 많이 읽으면 막으므로 천천히, 막히면 다음 실행에서 이어서
            if time.time() - T0 > BUDGET or fails >= 5:
                break
            try:
                d = dart_detail(it["rcp"]) or {}
                fails = 0
            except Exception as e:  # noqa: BLE001
                fails += 1
                print("DART 본문 실패", it["rcp"], str(e)[:80], flush=True)
                time.sleep(10)
                continue
            d.update(it)
            cache["dart"][it["rcp"]] = d
            new += 1
            if new % 20 == 0:
                save_cache(cache)
            time.sleep(1.5)
        pending = len(todo) - new
        print("DART 새로 읽음", new, "/", len(todo), round(time.time() - T0), "초", flush=True)
    except Exception as e:  # noqa: BLE001
        print("[실패] DART", e, file=sys.stderr)
    cut = (end - timedelta(days=400)).strftime("%Y-%m-%d")
    cache["dart"] = {k: v for k, v in cache["dart"].items() if (v.get("filed") or "9") >= cut}
    reports = sorted(cache["dart"].values(), key=lambda d: (d.get("asof") or d.get("filed") or "", d["rcp"]), reverse=True)
    for d in reports:
        if not d.get("code"):
            d["code"] = codes.get(d.get("name")) or by_norm.get(norm(d.get("name")))
    need = list({d["code"] for d in reports if d.get("code") and d["code"] not in cache["ind"]})
    for c, v in zip(need, pmap(industry_code, need)):
        if v is not None:
            cache["ind"][c] = v
    rep_out = [[d.get("asof") or "", d.get("filed") or "", d.get("name"), d.get("code"), d.get("prev"), d.get("now"), d.get("why", ""), sec(d.get("code"))]
               for d in reports]

    # 7) 국민연금 보유 (연말) + 분야 + 최신 공시
    latest = {}
    for r in rep_out:
        if r[3] and r[3] not in latest:
            latest[r[3]] = r
    sflow = {s["c"]: s for s in stocks}
    hold = []
    for (nm, val, w, st), c in zip(nps_rows, nps_codes):
        lr = latest.get(c)
        fl = sflow.get(c)
        hold.append([nm, c, val, w, st, sec(c) if c else "기타", lr[5] if lr else None, lr[0] if lr else None, fl["o"] if fl else None])
    nsec = {}
    for h in hold:
        g = nsec.setdefault(h[5], [h[5], 0, 0, 0])
        g[1] += h[2] or 0
        g[2] += h[3] or 0
        g[3] += 1
    nsec = sorted(([g[0], round(g[1]), round(g[2], 2), g[3]] for g in nsec.values()), key=lambda g: -g[1])

    out = {"updated": NOW.isoformat(timespec="seconds"), "periods": PERIODS, "pending": pending,
           "asof": max((s["d"] for s in stocks), default=(old.get("asof") or "")),
           "stocks": stocks, "sectors": sectors,
           "nps": {"title": (cache.get("nps_year") or {}).get("title", ""), "asof": (cache.get("nps_year") or {}).get("asof", ""),
                   "hold": hold, "sectors": nsec, "reports": rep_out}}
    if stocks or not old:
        OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    save_cache(cache)
    print("저장", OUT, len(stocks), len(hold), len(rep_out))


if __name__ == "__main__":
    main()
