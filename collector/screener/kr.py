"""한국(KOSPI·KOSDAQ) 자료 모으기

- 종목 목록·시가총액·거래대금: 네이버 증권 (FinanceDataReader·pykrx 가 쓰는 KRX 정보데이터시스템은 2025년부터 로그인이 필요해 막히는 일이 잦아 네이버를 씀)
- 재무제표(연결·별도)·재무비율(ROIC·유동비율·당좌비율·이자보상배율·회전율): FnGuide 기업 정보 화면
  (FnGuide 가 안 되면 네이버 증권 연간 실적으로 대신)
- 공시 이력(관리종목·불성실공시·CB/BW/EB·유상증자·물적분할·최대주주 변경·상호 변경·정정): DART 전자공시 검색
  DART_API_KEY 환경변수가 있으면 OpenDART(OpenDartReader 와 같은 공식 API)로 5년 감사의견도 확인
- 사업보고서 글(사업의 내용·연구개발·임원 및 직원·주요 고객): DART 사업보고서 본문
"""
import io
import json
import os
import re
import zipfile
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

from .common import DART, KST, NAVER, BROWSER, clean, get, num

EOK = 1e8
DIAG = {"fnguide_ok": 0, "fnguide_empty": 0, "wise_ok": 0, "wise_empty": 0, "naver_only": 0, "ratio_fnguide": 0, "ratio_wise": 0, "ratio_none": 0, "samples": []}
WR = dict(BROWSER, Referer="https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx")


def _sample(src, r):
    if len(DIAG["samples"]) < 6:
        title = re.search(r"<title[^>]*>(.*?)</title>", r.text or "", re.S | re.I)
        DIAG["samples"].append(f"{src} {r.status_code} {len(r.text or '')}자 {clean(title.group(1))[:40] if title else ''} | {clean(r.text or '')[:160]}")
FIN_RX = re.compile(r"은행|증권|보험|금융|카드|캐피탈|창업투자|신탁|저축|리츠|부동산투자")


# ---------------- 종목 목록 ----------------
def universe():
    out = []
    for market in ("KOSPI", "KOSDAQ"):
        page, total = 1, 1
        while (page - 1) * 100 < total and page <= 40:
            j = get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100", NAVER).json()
            total = j.get("totalCount") or 0
            for s in j.get("stocks", []):
                code = s.get("itemCode") or ""
                out.append({"id": "kr:" + code, "mk": "kr", "code": code, "name": s.get("stockName") or code, "market": market,
                            "cap": (num(s.get("marketValue")) or 0) * EOK,            # 네이버 값은 억원
                            "price": num(s.get("closePrice")),
                            "tv1": (num(s.get("accumulatedTradingValue")) or 0) * 1e6,  # 백만원
                            "end_type": s.get("stockEndType") or "",
                            "halt": (s.get("tradeStopType") or {}).get("name") == "HALTED"})
            page += 1
    return out


# ---------------- FnGuide 표 읽기 ----------------
PERIOD = re.compile(r"(\d{4})/(\d{2})")


def _label(th):
    t = th.get_text(" ", strip=True)
    t = t.replace("계산에 참여한 계정 펼치기", "").replace("계산에 참여한 계정 접기", "")
    t = re.sub(r"\(\*\)|\*", "", t)
    return re.sub(r"\s+", "", t)


def fg_tables(html_text, ids=None):
    """FnGuide 화면의 표들을 {행 이름: {'2024/12': 값, ...}} 하나로. 같은 이름은 먼저 나온 표(연간)를 씀.
    추정치(E) 열은 '2025/12E' 처럼 E 를 붙여 따로 둔다."""
    soup = BeautifulSoup(html_text, "html.parser")
    tables = []
    if ids:
        for i in ids:
            d = soup.find(id=i)
            if d is not None:
                tables += d.find_all("table")
    else:
        tables = soup.find_all("table")
    out = {}
    for tb in tables:
        thead = tb.find("thead")
        if not thead:
            continue
        heads = []
        for tr in thead.find_all("tr"):
            cells = tr.find_all("th")
            per = []
            for c in cells:
                tx = c.get_text(" ", strip=True)
                m = PERIOD.search(tx)
                if m:
                    per.append(f"{m.group(1)}/{m.group(2)}" + ("E" if re.search(r"\(E\)|Estimate|추정", tx) else ""))
                else:
                    per.append(None)
            if sum(1 for p in per if p) >= 2:
                heads = per
        if not heads:
            continue
        body = tb.find("tbody") or tb
        for tr in body.find_all("tr"):
            th = tr.find("th")
            tds = tr.find_all("td")
            if not th or not tds:
                continue
            lab = _label(th)
            if not lab or lab in out:
                continue
            h = heads[-len(tds):] if len(heads) >= len(tds) else heads
            row = {}
            for p, td in zip(h, tds):
                if p:
                    row[p] = num(td.get_text(" ", strip=True))
            if row:
                out[lab] = row
    return out


def fg_url(page, code, report=""):
    menu = {"SVD_Main": 101, "SVD_Finance": 103, "SVD_FinanceRatio": 104, "SVD_Invest": 105}[page]
    return (f"https://comp.fnguide.com/SVO2/ASP/{page}.asp?pGB=1&gicode=A{code}&cID=&MenuYn=Y&ReportGB={report}"
            f"&NewMenuID={menu}&stkGb=701")


def fg_main(code):
    r = get(fg_url("SVD_Main", code), dict(BROWSER, Referer="https://comp.fnguide.com/"))
    t = r.text
    hl_con = fg_tables(t, ["highlight_D_Y"])
    hl_sep = fg_tables(t, ["highlight_B_Y"])
    soup = BeautifulSoup(t, "html.parser")
    summ = " ".join(li.get_text(" ", strip=True) for li in soup.select("#bizSummaryContent li"))
    s1 = soup.select_one(".stxt1")
    s2 = soup.select_one(".stxt2")
    sector = re.sub(r"^(KSE|KOSDAQ|KONEX)\s*", "", s1.get_text(" ", strip=True)) if s1 else ""
    fics = re.sub(r"^FICS\s*", "", s2.get_text(" ", strip=True)) if s2 else ""
    if hl_con:
        DIAG["fnguide_ok"] += 1
    else:
        DIAG["fnguide_empty"] += 1
        _sample("FnGuide", r)
    return {"con": hl_con, "sep": hl_sep, "summary": re.sub(r"\s+", " ", summ).strip()[:1200],
            "sector": sector.strip(), "fics": fics.strip(), "src": "fnguide" if hl_con else ""}


def fg_detail(code):
    h = dict(BROWSER, Referer="https://comp.fnguide.com/")
    fin = fg_tables(get(fg_url("SVD_Finance", code, "D"), h).text, ["divSonikY", "divDaechaY", "divCashY"])
    rat = fg_tables(get(fg_url("SVD_FinanceRatio", code, "D"), h).text)
    return fin, rat


# ---------------- 네이버 기업분석(와이즈리포트) — FnGuide 가 막힐 때 ----------------
def wr_main(code):
    url = f"https://navercomp.wisereport.co.kr/v2/company/c1010001.aspx?cmp_cd={code}"
    r = get(url, WR)
    t = r.text
    enc = re.search(r"encparam\s*[:=]\s*['\"]([^'\"]+)['\"]", t)
    cid = re.search(r"\bid\s*[:=]\s*['\"]([^'\"]*)['\"]", t)
    wics = re.search(r"WICS\s*:\s*([^<]+)<", t)
    kse = re.search(r"(?:KOSPI|KOSDAQ|코스피|코스닥)\s*:\s*([^<]+)<", t)
    summ = " ".join(clean(x) for x in re.findall(r"<li[^>]*class=\"dot_cmp\"[^>]*>(.*?)</li>", t, re.S))
    con = {}
    if enc:
        f = get(f"https://navercomp.wisereport.co.kr/v2/company/ajax/cF1001.aspx?cmp_cd={code}&fin_typ=0&freq_typ=Y"
                f"&encparam={enc.group(1)}&id={cid.group(1) if cid else ''}", dict(WR, Referer=url))
        con = fg_tables(f.text)
        if not con:
            _sample("와이즈리포트 cF1001", f)
    else:
        _sample("와이즈리포트", r)
    DIAG["wise_ok" if con else "wise_empty"] += 1
    return {"con": con, "sep": {}, "summary": summ[:1200], "sector": clean(kse.group(1)) if kse else "",
            "fics": clean(wics.group(1)) if wics else "", "enc": enc.group(1) if enc else "", "src": "wise" if con else ""}


def wr_ratio(code, enc):
    out = {}
    for rpt in (1, 3, 4):  # 수익성, 안정성, 활동성
        j = get(f"https://navercomp.wisereport.co.kr/v2/company/cF4002.aspx?cmp_cd={code}&frq=0&rpt={rpt}&finGubun=MAIN"
                f"&frqTyp=0&cn=&encparam={enc}", WR).json()
        per = []
        for y in j.get("YYMM") or []:
            m = PERIOD.search(str(y))
            per.append((f"{m.group(1)}/{m.group(2)}" + ("E" if re.search(r"\(E\)|추정", str(y)) else "")) if m else None)
        for row in j.get("DATA") or []:
            name = re.sub(r"^[.\s·]+", "", re.sub(r"<[^>]+>|\s+", "", str(row.get("ACC_NM") or "")))
            if not name or name in out:
                continue
            vals = [row.get(f"DATA{i}") for i in range(1, len(per) + 1)]
            out[name] = {p: num(v) for p, v in zip(per, vals) if p}
    return out


# ---------------- 네이버 연간 실적 (FnGuide 대신) ----------------
def naver_annual(code, kind="annual"):
    """kind 'quarter' 면 분기 표 (칸 이름 '2026/09')"""
    j = get(f"https://m.stock.naver.com/api/stock/{code}/finance/{kind}", NAVER).json()
    fi = j.get("financeInfo") or j
    keys = []
    for t in fi.get("trTitleList", []):
        k = str(t.get("key") or "")
        if len(k) >= 6:
            keys.append((k, f"{k[:4]}/{k[4:6]}" + ("E" if t.get("isConsensus") == "Y" else "")))
    out = {}
    for row in fi.get("rowList", []):
        lab = re.sub(r"\s+", "", row.get("title") or "")
        cols = row.get("columns") or {}
        out[lab] = {p: num((cols.get(k) or {}).get("value")) for k, p in keys}
    return out


def fin_rows(tab):
    """네이버 표 -> [[기간 '2026.09', 매출, 영업이익]] 억 원, 추정치(E) 빼고"""
    rev, op = pick(tab, "매출액", "영업수익"), pick(tab, "영업이익")
    return [[p.replace("/", "."), rev[p], op.get(p)] for p in sorted(rev) if not p.endswith("E") and rev[p] is not None]


# ---------------- 표준 재무 묶음 ----------------
def pick(tab, *names, contains=False):
    for n in names:
        n2 = re.sub(r"\s+", "", n)
        if n2 in tab:
            return tab[n2]
    if contains:
        for n in names:
            n2 = re.sub(r"\s+", "", n)
            for k, v in tab.items():
                if n2 in k:
                    return v
    return {}


def years_of(*rows):
    """실제 결산 연도(추정치 E 와 분기 누적 열 빼고)"""
    per = set()
    for r in rows:
        per |= {p for p in r if not p.endswith("E")}
    if not per:
        return []
    months = [p[5:7] for p in per]
    fy = max(set(months), key=months.count)
    return sorted(p for p in per if p[5:7] == fy)


def build_fin(main, fin=None, rat=None, naver=None):
    """FnGuide(또는 네이버) 표들을 시장 공통 모양으로: 금액은 원, 비율은 %"""
    hl = main.get("con") or {}
    if not pick(hl, "매출액", "영업수익") and naver:
        hl = naver
    fin, rat = fin or {}, rat or {}
    rev = pick(fin, "매출액", "영업수익") or pick(hl, "매출액", "영업수익")
    yrs = years_of(rev)[-6:]
    S = lambda row, scale=EOK: [None if row.get(y) is None else row.get(y) * scale for y in yrs]  # noqa: E731
    P = lambda row: [row.get(y) for y in yrs]  # noqa: E731
    sep = main.get("sep") or {}
    f = {
        "years": [y[:4] for y in yrs], "unit": "원",
        "rev": S(rev),
        "gp": S(pick(fin, "매출총이익")),
        "op": S(pick(fin, "영업이익") or pick(hl, "영업이익")),
        "ni": S(pick(fin, "당기순이익") or pick(hl, "당기순이익")),
        "ni_owner": S(pick(hl, "지배주주순이익", "당기순이익(지배)", "지배주주순이익(억원)")),
        "op_sep": S(pick(sep, "영업이익")), "ni_sep": S(pick(sep, "당기순이익")),
        "eq": S(pick(fin, "자본") or pick(hl, "자본총계")),
        "eq_owner": S(pick(hl, "지배주주지분", "자본총계(지배)")),
        "debt_ib": S(pick(hl, "이자발생부채")),
        "capital": S(pick(hl, "자본금")),
        "liab": S(pick(fin, "부채") or pick(hl, "부채총계")),
        "ca": S(pick(fin, "유동자산")), "cl": S(pick(fin, "유동부채")),
        "inv": S(pick(fin, "재고자산")), "ar": S(pick(fin, "매출채권및기타유동채권", "매출채권")),
        "cash": S(pick(fin, "현금및현금성자산")),
        "debt": [sum(x for x in t if x is not None) if any(x is not None for x in t) else None
                 for t in zip(S(pick(fin, "단기차입금")), S(pick(fin, "장기차입금")), S(pick(fin, "사채")),
                              S(pick(fin, "유동성장기부채")), S(pick(fin, "유동성장기차입금")))],
        "ocf": S(pick(fin, "영업활동으로인한현금흐름", "영업활동현금흐름") or pick(hl, "영업활동현금흐름", "영업활동으로인한현금흐름")),
        "capex": [None if v is None else abs(v) for v in S(pick(fin, "유형자산의증가", "유형자산의취득") or pick(hl, "CAPEX"))],
        "intang_capex": [None if v is None else abs(v) for v in S(pick(fin, "무형자산의증가", "무형자산의취득"))],
        "da": [None if a is None and b is None else (a or 0) + (b or 0)
               for a, b in zip(S(pick(fin, "감가상각비")), S(pick(fin, "무형자산상각비")))],
        "interest": [None if v is None else abs(v) for v in S(pick(fin, "이자비용"))],
        "buyback": [None if v is None else abs(v) for v in S(pick(fin, "자기주식의취득", "자기주식의취득(처분)"))],
        "div_paid": [None if v is None else abs(v) for v in S(pick(fin, "배당금지급", "배당금의지급"))],
        "rnd": S(pick(fin, "연구개발비", "경상연구개발비", contains=True)),
        "dps": P(pick(hl, "DPS(보통주,현금)(원)", "DPS(원)", "DPS", "주당배당금", contains=True)),
        "eps": P(pick(hl, "EPS(원)", "EPS")),
        "roe": P(pick(rat, "ROE") or pick(hl, "ROE", "ROE(%)")),
        "roic": P(pick(rat, "ROIC")),
        "debt_ratio": P(pick(rat, "부채비율") or pick(hl, "부채비율")),
        "reserve": P(pick(rat, "유보율") or pick(hl, "유보율", "자본유보율")),
        "cr": P(pick(rat, "유동비율")), "qr": P(pick(rat, "당좌비율")),
        "icr": P(pick(rat, "이자보상배율")),
        "gpm": P(pick(rat, "매출총이익율", "매출총이익률")),
        "opm_r": P(pick(rat, "영업이익률")),
        "ar_turn": P(pick(rat, "매출채권회전율")), "inv_turn": P(pick(rat, "재고자산회전율")),
        "per": P(pick(hl, "PER", "PER(배)")), "pbr": P(pick(hl, "PBR", "PBR(배)")),
        "shares": P(pick(hl, "발행주식수(보통주)", "발행주식수")),
    }
    if not any(x is not None for x in f["debt"]) and any(x is not None for x in f["debt_ib"]):
        f["debt"] = f["debt_ib"]
    f["has_ratio_page"] = bool(rat)
    return f


# ---------------- 시세 (평균 거래대금·상장 기간·외국인 지분율) ----------------
def chart(code, days=1200):
    end = datetime.now(KST)
    url = (f"https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={(end - timedelta(days=days)).strftime('%Y%m%d')}0000"
           f"&endDateTime={end.strftime('%Y%m%d')}2359")
    rows = get(url, NAVER).json()
    out = []
    for r in rows:
        c = num(r.get("closePrice"))
        if c:
            out.append((r["localDate"], c, num(r.get("accumulatedTradingVolume")) or 0, num(r.get("foreignRetentionRate"))))
    return out


# ---------------- DART 공시 이력 ----------------
def dart_search(name, years=5):
    end = datetime.now(KST)
    start = (end - timedelta(days=365 * years + 5)).strftime("%Y%m%d")
    out, page, seen_any = [], 1, False
    while page <= 12:
        r = get("https://dart.fss.or.kr/dsab007/detailSearch.ax", DART, method="POST", timeout=60, data={
            "currentPage": str(page), "maxResults": "100", "maxLinks": "10", "sort": "date", "series": "desc",
            "textCrpNm": name, "startDate": start, "endDate": end.strftime("%Y%m%d")})
        got = 0
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.S):
            m = re.search(r"rcpNo=(\d{14})", tr)
            if not m:
                continue
            seen_any = True
            got += 1
            cells = [clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) < 5:
                continue
            corp = re.sub(r"^(유|코|넥|기)\s+", "", cells[1]).replace(" ", "")
            if corp != name.replace(" ", ""):
                continue
            out.append({"d": cells[4].replace(".", "-"), "t": cells[2], "who": cells[3], "rcp": m.group(1)})
        if got < 100:
            break
        page += 1
    return out, seen_any


def dart_text(rcp, want=None, limit=14000):
    """공시 본문. want(정규식)가 있으면 목차에서 그 이름의 장만 골라 {장 이름: 글}"""
    t = get(f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}", DART).text
    nodes = []
    pos = [m.start() for m in re.finditer(r"node\d+\['text'\]\s*=", t)]
    for i, p in enumerate(pos):
        blk = t[p:pos[i + 1] if i + 1 < len(pos) else p + 1500]
        g = lambda k: (re.search(rf"\['{k}'\]\s*=\s*\"([^\"]*)\"", blk) or [None, ""])[1]  # noqa: E731
        nodes.append({"text": clean(g("text")), "dcmNo": g("dcmNo"), "eleId": g("eleId"), "offset": g("offset"), "length": g("length")})
    if not nodes:
        dcm = re.search(r"dcmNo['\"]?\]?\s*=\s*\"(\d+)\"", t)
        if not dcm:
            return {}
        nodes = [{"text": "본문", "dcmNo": dcm.group(1), "eleId": "0", "offset": "0", "length": "0"}]
    out = {}
    for n in nodes:
        if want and not re.search(want, n["text"]):
            continue
        if not n["dcmNo"]:
            continue
        v = get(f"https://dart.fss.or.kr/report/viewer.do?rcpNo={rcp}&dcmNo={n['dcmNo']}&eleId={n['eleId']}"
                f"&offset={n['offset']}&length={n['length']}&dtd=dart4.xsd", DART).text
        out[n["text"]] = clean(v)[:limit]
        if not want:
            break
    return out


DISC = {
    "warn": r"관리종목\s*지정|투자주의\s*환기종목\s*지정|불성실\s*공시\s*법인\s*지정|투자경고\s*종목\s*지정|투자위험\s*종목\s*지정",
    "delist": r"상장적격성\s*실질심사|실질심사\s*대상|상장폐지\s*(사유|결정|우려|실질)|개선기간\s*부여",
    "halt": r"매매거래\s*정지",
    "audit": r"감사의견\s*(거절|부적정|한정)|의견\s*거절|부적정\s*의견|한정\s*의견|계속기업\s*(존속)?\s*불확실|내부회계관리제도.{0,10}(비적정|부적정|중요한\s*취약)",
    "crime": r"횡령|배임|분식|주가\s*조작|시세\s*조종|사기|기소|공소\s*제기|검찰",
    "mezz": r"전환사채권?\s*발행\s*결정|신주인수권부사채권?\s*발행\s*결정|교환사채권?\s*발행\s*결정",
    "rights": r"유상\s*증자\s*결정",
    "split": r"회사\s*분할\s*결정",
    "owner": r"최대주주\s*변경",
    "rename": r"상호\s*변경",
    "biz_purpose": r"정관\s*변경.{0,10}사업\s*목적|사업\s*목적\s*(추가|변경)",
    "related": r"특수관계인.{0,10}(거래|내부거래)|내부거래",
    "buyback": r"자기주식\s*(취득|소각)\s*결정|주식\s*소각\s*결정|자기주식\s*취득\s*신탁계약\s*체결",
    "late": r"공시\s*번복|공시\s*불이행|지연\s*공시",
}
ROUTINE_HALT = r"무상\s*증자|액면\s*(분할|병합)|주식\s*병합|주식\s*분할|합병|분할|주식교환|이전|변경상장|재상장|상호\s*변경|기업\s*분할"


def classify(rows, lookback=3):
    """DART 공시 제목 -> 위험 이력 정리"""
    now = datetime.now(KST).strftime("%Y-%m-%d")
    cut3 = (datetime.now(KST) - timedelta(days=365 * lookback)).strftime("%Y-%m-%d")
    ev = {k: [] for k in DISC}
    total3 = corr3 = 0
    for r in rows:
        t = r["t"]
        corr = bool(re.match(r"\s*\[(기재|첨부|발행조건)?정정\]", t))
        base = re.sub(r"^\s*\[[^\]]*\]\s*", "", t)
        if r["d"] >= cut3:
            total3 += 1
            corr3 += corr
        for k, rx in DISC.items():
            if not re.search(rx, base):
                continue
            if k in ("warn",) and re.search(r"해제", base):
                continue
            if k == "owner" and re.search(r"수반|예정", base):
                continue
            if k == "halt" and re.search(ROUTINE_HALT, base):
                continue
            if k == "late" and not re.search(r"불성실|번복|불이행|지연", base):
                continue
            if corr and k not in ("audit", "crime"):
                continue  # 같은 결정의 정정 공시는 한 번으로
            ev[k].append({"d": r["d"], "t": t, "rcp": r["rcp"], "u": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcp']}"})
    return {"ev": ev, "total3": total3, "corr3": corr3, "cut3": cut3, "today": now}


# ---------------- OpenDART (DART_API_KEY 가 있을 때만) ----------------
_CORP = {}


def opendart_corp(code):
    key = os.getenv("DART_API_KEY")
    if not key:
        return None
    if not _CORP:
        z = zipfile.ZipFile(io.BytesIO(get(f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={key}", BROWSER, timeout=120).content))
        x = z.read(z.namelist()[0]).decode("utf-8", "ignore")
        for m in re.finditer(r"<corp_code>(\d+)</corp_code>.*?<stock_code>\s*(\d{6})?\s*</stock_code>", x, re.S):
            if m.group(2):
                _CORP[m.group(2)] = m.group(1)
    return _CORP.get(code)


def opendart_list(code, years=5):
    """공시 목록을 공식 API 로 (dart_search 와 같은 모양). 키·회사 번호가 없으면 None"""
    key = os.getenv("DART_API_KEY")
    corp = opendart_corp(code) if key else None
    if not corp:
        return None
    end = datetime.now(KST)
    out, page, pages = [], 1, 1
    while page <= min(pages, 20):
        j = get("https://opendart.fss.or.kr/api/list.json", BROWSER, params={
            "crtfc_key": key, "corp_code": corp, "bgn_de": (end - timedelta(days=365 * years + 5)).strftime("%Y%m%d"),
            "end_de": end.strftime("%Y%m%d"), "page_no": str(page), "page_count": "100"}).json()
        st = str(j.get("status"))
        if st == "013":   # 조회된 자료 없음
            break
        if st != "000":
            raise RuntimeError(f"OpenDART 목록 {st}")
        for r in j.get("list") or []:
            d = r.get("rcept_dt") or ""
            out.append({"d": f"{d[:4]}-{d[4:6]}-{d[6:]}", "t": clean(r.get("report_nm")), "who": r.get("flr_nm") or "", "rcp": r["rcept_no"]})
        pages = int(j.get("total_page") or 1)
        page += 1
    if page <= pages:
        raise RuntimeError(f"OpenDART 목록이 너무 길어 끝까지 못 읽음({pages}쪽)")
    return out


def disclosures(code, name, years=5):
    """공시 목록: OpenDART 먼저, 안 되면 DART 웹 검색. (목록, 읽었는가)
    DART 웹은 GitHub 서버의 연결을 자주 끊어서(2026-12-20·22 전부 실패) 공식 API 를 앞에 둬요"""
    try:
        rows = opendart_list(code, years)
        if rows:
            return rows, True
    except Exception as e:  # noqa: BLE001
        # 오류 글에 요청 주소(인증 열쇠)가 들어갈 수 있어 종류만 남겨요
        print(f"  {name} OpenDART 목록 실패({type(e).__name__}) — DART 웹으로", flush=True)
    return dart_search(name, years)


def opendart_audit(code, years=5):
    """최근 5년 감사의견 [(연도, 의견, 강조사항)] — 키가 없으면 None"""
    key = os.getenv("DART_API_KEY")
    corp = opendart_corp(code) if key else None
    if not corp:
        return None
    out = []
    y0 = datetime.now(KST).year - 1
    for y in range(y0 - years + 1, y0 + 1):
        try:
            j = get("https://opendart.fss.or.kr/api/accnutAdtorNmNdAdtOpinion.json", BROWSER,
                    params={"crtfc_key": key, "corp_code": corp, "bsns_year": str(y), "reprt_code": "11011"}).json()
        except Exception:  # noqa: BLE001
            continue
        for it in j.get("list") or []:
            if (it.get("bsns_year") or "").startswith(str(y)) or "당기" in (it.get("bsns_year") or ""):
                out.append((y, it.get("adt_opinion") or "", it.get("emphs_matter") or ""))
                break
    return out


def business_texts(rows):
    """가장 최근 사업보고서에서 4단계 평가에 쓸 장(章)만"""
    rep = next((r for r in rows if re.match(r"^\s*사업보고서", r["t"])), None)
    if not rep:
        return None, {}
    want = r"경영진단|분석의견|영업실적|사업의\s*개요|주요\s*제품|매출\s*및\s*수주|주요\s*계약\s*및\s*연구개발|연구개발\s*활동|임원\s*및\s*직원|직원\s*등의\s*현황|최대주주|주요\s*고객|원재료"
    tx = dart_text(rep["rcp"], want=want, limit=16000)
    for k, v in list(tx.items()):
        if re.search(r"경영진단|분석의견|영업실적", k):  # 앞쪽 '예측정보 주의사항'은 건너뛰고 실적 설명부터
            m = re.search(r"(개요|영업실적|재무상태)", v[300:])
            tx[k] = (v[m.start() + 300:] if m else v)[:9000]
        else:
            tx[k] = v[:9000]
    return rep, tx


def split_kind(rcp):
    """회사분할결정 공시가 물적분할인지"""
    try:
        txt = " ".join(dart_text(rcp, limit=6000).values())
    except Exception:  # noqa: BLE001
        return None
    if "물적분할" in txt:
        return "물적분할"
    if "인적분할" in txt:
        return "인적분할"
    return None


def dump_json(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
