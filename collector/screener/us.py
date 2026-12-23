"""미국(NYSE·NASDAQ) 자료 모으기

- 종목 목록·시가총액·거래량·업종·상장 연도: 나스닥 종목 검색(nasdaq.com screener). 응답이 없으면 네이버 해외주식 목록 + SEC 업종·상장 서류
- 재무제표: SEC EDGAR XBRL(companyfacts) — 10-K·20-F·40-F 연간 값. yfinance 는 Actions 에서 막히는 일이 잦아 SEC 원자료를 씀
- 공시 이력(8-K 4.01·4.02·5.01·3.01, NT 10-K, 정정 10-K/A, 이전 회사 이름): SEC submissions
- 시세(평균 거래대금·5년 PER/PBR 밴드): 네이버 해외주식 일봉
- 10-K 글(Item 1 Business·Human Capital·고객 집중): SEC 원문
"""
import re
from datetime import datetime, timedelta

from .common import KST, NASDAQ, NAVER, SEC, clean, get, num

FIN_SECTORS = {"Finance"}
SOFT_RX = re.compile(r"Software|Internet|EDP Services|Computer Communications|Prepackaged|Data Processing|Information Retrieval", re.I)


NQ_URL = "https://www.nasdaq.com/market-activity/stocks/screener"
NV_URL = "https://m.stock.naver.com/worldstock/home/USA/marketValue/NASDAQ"
SRC_NQ = {"name": "나스닥 종목 검색", "url": NQ_URL, "backup": False}
SRC_NV = {"name": "네이버 해외주식", "url": NV_URL, "backup": True}
LIST_H = 3          # 발굴이 받은 목록을 바로 뒤의 투자검토가 다시 쓰는 시간
NV_CAP_MIN = 2.5e8  # 예비 목록은 시가총액 큰 순서라 이 아래(달러)가 나오면 그만 받음


def universe(cache=None):
    """(종목 목록, 어디서 받았는지). 나스닥이 응답하지 않으면 네이버 목록으로 (2026-12-23 나스닥 연속 시간 초과)"""
    cache = {} if cache is None else cache
    now = datetime.now(KST)
    kept = cache.get("us_list") or {}
    if kept.get("t") and (now - datetime.fromisoformat(kept["t"])).total_seconds() < LIST_H * 3600:
        return [dict(r) for r in kept["rows"]], kept["src"]
    try:
        rows, src = nasdaq_list(), SRC_NQ
        if len(rows) < 3000:
            raise RuntimeError(f"나스닥 목록이 {len(rows)}곳뿐")
        # 다음에 예비 목록을 쓸 때 채울 업종·상장 연도를 남겨 둠
        cache["us_info"] = {r["code"]: [r["sector"], r["industry"], r["ipoyear"]] for r in rows if r["cap"] >= NV_CAP_MIN and r["sector"]}
    except Exception as e:  # noqa: BLE001
        print(f"  [미국] 나스닥 목록 실패, 네이버 목록으로: {str(e)[:160]}", flush=True)
        rows, src = naver_list(), SRC_NV
        info = cache.get("us_info") or {}
        for r in rows:
            if r["code"] in info:
                r["sector"], r["industry"], r["ipoyear"] = info[r["code"]]
                r["old"] = not r["ipoyear"]
    cache["us_list"] = {"t": now.isoformat(), "src": src, "rows": rows}
    return [dict(r) for r in rows], src


def usd_unit(rows):
    """네이버 시가총액의 단위(1·천·백만 달러). 애플 주식 수(약 146억 주)로 맞춰 보고, 안 맞으면 쓰지 않음"""
    a = next((r for r in rows if r["code"] == "AAPL"), None)
    if a and a["price"] and a["cap"]:
        for k in (1, 1e3, 1e6):
            if 1.2e10 < a["cap"] * k / a["price"] < 1.8e10:
                return k
    raise RuntimeError("네이버 미국 목록의 시가총액 단위를 확인하지 못함: " + str(a)[:200])


def naver_list():
    out = []
    for ex in ("NASDAQ", "NYSE"):
        unit = None
        for page in range(1, 41):
            j = get(f"https://api.stock.naver.com/stock/exchange/{ex}/marketValue?page={page}&pageSize=100", NAVER).json()
            S = j.get("stocks") or []
            if page == 1:
                x = S[0] if S else {}
                print(f"  [미국] 네이버 {ex} {j.get('totalCount')}곳, 칸: {sorted(x)}", flush=True)
            rows = []
            for r in S:
                sym = (r.get("symbolCode") or "").strip()
                if not sym or re.search(r"[\^/. ]", sym) or (r.get("stockEndType") or "stock") != "stock":
                    continue
                px = num(r.get("closePrice"))
                rows.append({"id": "us:" + sym, "mk": "us", "code": sym, "name": r.get("stockNameEng") or r.get("stockName") or sym, "market": ex,
                             "cap": num(r.get("marketValue")) or 0, "price": px, "tv1": (px or 0) * (num(r.get("accumulatedTradingVolume")) or 0),
                             "sector": "", "industry": "", "country": "", "ipoyear": None})
            if unit is None and ex == "NASDAQ":
                unit = usd_unit(rows)
                naver_list.unit = unit
            for r in rows:
                r["cap"] *= naver_list.unit
            out += rows
            if len(S) < 100 or (rows and rows[-1]["cap"] < NV_CAP_MIN):
                break
    if len(out) < 1500:
        raise RuntimeError(f"네이버 미국 목록이 {len(out)}곳뿐")
    return out


# ---------------- 예비 목록에 없는 업종·상장 시기 (SEC) ----------------
def is_fin(sic):
    """SEC 업종 번호가 금융업인가. 특허 사용료(6794)·리츠(6798)·광물권(6792) 등은 아님"""
    n = int(sic)
    return 6000 <= n < 6500 or (6700 <= n < 6800 and n not in (6792, 6794, 6795, 6798))


def listed_when(sub, today=None):
    """(상장 연도, 오래된 회사인가). 거래소 등록 서류(8-A12B)로 봄. 가릴 수 없으면 (None, False)"""
    today = today or datetime.now(KST).date().isoformat()
    ago = lambda y: f"{int(today[:4]) - y}{today[4:]}"  # noqa: E731
    f = sub.get("filings") or {}
    rec = f.get("recent") or {}
    L = sorted(zip(rec.get("filingDate", []), rec.get("form", [])))
    if not L:
        return None, False
    older = min((x.get("filingFrom") or "9" for x in f.get("files") or []), default="")
    per = next((d for d, k in L if re.match(r"(10-K|10-Q|20-F|40-F)", k)), None)
    reg = next((d for d, k in L if k.startswith("8-A12")), None)
    days = lambda a, b: (datetime.fromisoformat(a) - datetime.fromisoformat(b)).days  # noqa: E731
    if per and per < ago(6):
        return None, True
    if reg and not (per and days(reg, per) > 100):
        # 정기 보고서보다 먼저 등록했으면 그때가 상장. 앞쪽 서류가 잘려 있으면 전부터 상장했을 수도 있어 가리지 않음
        if not older or days(reg, L[0][0]) > 100:
            return int(reg[:4]), False
    if older and older != "9" and older < ago(8) and (L[0][0] < ago(3) or not reg):
        return None, True
    return None, False


def fill(c, info):
    """업종·상장 시기를 SEC 자료로 채움. 둘 중 하나라도 못 채우면 c['blank']=True (통과·후보가 아니라 보류)"""
    if c.get("sector"):
        return c
    k = str(c["cik"])
    v = info.get(k)
    if not v:
        try:
            sub = submissions(c["cik"])
            y, old = listed_when(sub)
            v = [str(sub.get("sic") or ""), sub.get("sicDescription") or "", y, old]
            if v[0] and (y or old):   # 다 채운 것만 남겨 두고, 못 채운 곳은 다음에 다시 봄
                info[k] = v
        except Exception as e:  # noqa: BLE001
            c["blank"], c["blank_why"] = True, str(e)[:80]
            return c
    sic, desc, c["ipoyear"], c["old"] = v
    if sic.isdigit() and int(sic):
        c["sector"], c["industry"] = ("Finance" if is_fin(sic) else desc or "SIC " + sic), desc
    c["blank"] = not c["sector"] or not (c["ipoyear"] or c["old"])
    return c


def nasdaq_list():
    out = []
    for ex in ("nasdaq", "nyse"):
        j = get(f"https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=10000&offset=0&exchange={ex}&download=true",
                NASDAQ, tries=2, timeout=60).json()
        rows = ((j.get("data") or {}).get("rows")) or []
        for r in rows:
            sym = (r.get("symbol") or "").strip()
            if not sym or re.search(r"[\^/ ]", sym):
                continue
            px = num(r.get("lastsale"))
            vol = num(r.get("volume")) or 0
            nm = re.sub(r"\s+(Class [A-C] )?(Common Stock|Common Shares|Ordinary Shares|American Depositary Shares?|Sponsored ADR|ADS)\b.*$", "", (r.get("name") or sym).strip())
            out.append({"id": "us:" + sym, "mk": "us", "code": sym, "name": nm or sym, "market": ex.upper(),
                        "cap": num(r.get("marketCap")) or 0, "price": px, "tv1": (px or 0) * vol,
                        "sector": r.get("sector") or "", "industry": r.get("industry") or "", "country": r.get("country") or "",
                        "ipoyear": int(num(r.get("ipoyear")) or 0) or None})
    return out


_TICK = {}


def cik_of(sym):
    if not _TICK:
        for v in get("https://www.sec.gov/files/company_tickers.json", SEC).json().values():
            _TICK[v["ticker"].upper().replace(".", "-")] = int(v["cik_str"])
    return _TICK.get(sym.upper().replace(".", "-").replace("/", "-"))


# ---------------- XBRL 연간 값 ----------------
ANNUAL_FORMS = ("10-K", "20-F", "40-F", "10-KT")

C = {
    "rev": [("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
            ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"),
            ("us-gaap", "SalesRevenueGoodsNet"), ("us-gaap", "SalesRevenueServicesNet"), ("us-gaap", "RevenuesNetOfInterestExpense"),
            ("ifrs-full", "Revenue"), ("ifrs-full", "RevenueFromContractsWithCustomers")],
    "cogs": [("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("us-gaap", "CostOfGoodsSold"),
             ("us-gaap", "CostOfServices"), ("ifrs-full", "CostOfSales")],
    "gp": [("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit")],
    "op": [("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")],
    "pretax": [("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"),
               ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
               ("ifrs-full", "ProfitLossBeforeTax")],
    "ni": [("us-gaap", "NetIncomeLoss"), ("us-gaap", "ProfitLoss"), ("us-gaap", "NetIncomeLossAvailableToCommonStockholdersBasic"),
           ("ifrs-full", "ProfitLossAttributableToOwnersOfParent"), ("ifrs-full", "ProfitLoss")],
    "eq": [("us-gaap", "StockholdersEquity"), ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
           ("ifrs-full", "EquityAttributableToOwnersOfParent"), ("ifrs-full", "Equity")],
    "liab": [("us-gaap", "Liabilities"), ("ifrs-full", "Liabilities")],
    "le": [("us-gaap", "LiabilitiesAndStockholdersEquity"), ("ifrs-full", "EquityAndLiabilities")],
    "ca": [("us-gaap", "AssetsCurrent"), ("ifrs-full", "CurrentAssets")],
    "cl": [("us-gaap", "LiabilitiesCurrent"), ("ifrs-full", "CurrentLiabilities")],
    "inv": [("us-gaap", "InventoryNet"), ("ifrs-full", "Inventories")],
    "ar": [("us-gaap", "AccountsReceivableNetCurrent"), ("us-gaap", "ReceivablesNetCurrent"), ("ifrs-full", "TradeAndOtherCurrentReceivables")],
    "cash": [("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("us-gaap", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
             ("ifrs-full", "CashAndCashEquivalents")],
    "sti": [("us-gaap", "ShortTermInvestments"), ("us-gaap", "MarketableSecuritiesCurrent"), ("us-gaap", "AvailableForSaleSecuritiesDebtSecuritiesCurrent")],
    "ltd": [("us-gaap", "LongTermDebtNoncurrent"), ("us-gaap", "LongTermDebt"), ("ifrs-full", "NoncurrentPortionOfNoncurrentBorrowings")],
    "std": [("us-gaap", "LongTermDebtCurrent"), ("us-gaap", "ShortTermBorrowings"), ("us-gaap", "DebtCurrent"), ("ifrs-full", "CurrentBorrowings")],
    "ocf": [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("us-gaap", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
            ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")],
    "capex": [("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"), ("us-gaap", "PaymentsToAcquireProductiveAssets"),
              ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"), ("ifrs-full", "PurchaseOfPropertyPlantAndEquipment")],
    "intang_capex": [("us-gaap", "PaymentsToDevelopSoftware"), ("us-gaap", "PaymentsToAcquireIntangibleAssets"),
                     ("ifrs-full", "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities")],
    "da": [("us-gaap", "DepreciationDepletionAndAmortization"), ("us-gaap", "DepreciationAmortizationAndAccretionNet"),
           ("us-gaap", "DepreciationAndAmortization"), ("ifrs-full", "DepreciationAndAmortisationExpense")],
    "interest": [("us-gaap", "InterestExpense"), ("us-gaap", "InterestExpenseNonoperating"), ("us-gaap", "InterestExpenseDebt"),
                 ("us-gaap", "InterestAndDebtExpense"), ("us-gaap", "InterestPaidNet"), ("ifrs-full", "FinanceCosts")],
    "tax": [("us-gaap", "IncomeTaxExpenseBenefit"), ("ifrs-full", "IncomeTaxExpenseContinuingOperations")],
    "div_paid": [("us-gaap", "PaymentsOfDividends"), ("us-gaap", "PaymentsOfDividendsCommonStock"),
                 ("ifrs-full", "DividendsPaidClassifiedAsFinancingActivities"), ("ifrs-full", "DividendsPaid")],
    "dps": [("us-gaap", "CommonStockDividendsPerShareDeclared"), ("us-gaap", "CommonStockDividendsPerShareCashPaid")],
    "buyback": [("us-gaap", "PaymentsForRepurchaseOfCommonStock"), ("ifrs-full", "PaymentsToAcquireOrRedeemEntitysShares")],
    "rnd": [("us-gaap", "ResearchAndDevelopmentExpense"), ("us-gaap", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"),
            ("ifrs-full", "ResearchAndDevelopmentExpense")],
    "eps": [("us-gaap", "EarningsPerShareDiluted"), ("us-gaap", "EarningsPerShareBasic"), ("ifrs-full", "DilutedEarningsLossPerShare")],
    "conv": [("us-gaap", "ProceedsFromConvertibleDebt"), ("us-gaap", "ProceedsFromIssuanceOfConvertibleDebt")],
    "stock_iss": [("us-gaap", "ProceedsFromIssuanceOfCommonStock"), ("ifrs-full", "ProceedsFromIssuingShares")],
    "goodwill_imp": [("us-gaap", "GoodwillImpairmentLoss")],
}
INSTANT = {"eq", "liab", "le", "ca", "cl", "inv", "ar", "cash", "sti", "ltd", "std"}
MAX_OF = {"rev"}  # 매출은 여러 이름 중 큰 값(부분 매출 항목을 고르지 않게)


def _days(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days


def series(facts, key):
    """{결산일: 값} — 같은 결산일은 가장 늦게 낸 보고서 값(정정 반영)"""
    out = {}
    for tax, name in C[key]:
        c = (facts.get(tax) or {}).get(name)
        if not c:
            continue
        units = c.get("units") or {}
        if key in ("dps", "eps"):
            u = next((u for u in units if "/shares" in u), None)
        else:
            u = "USD" if "USD" in units else next((u for u in units if "/" not in u and u != "shares" and u != "pure"), None)
        if not u:
            continue
        got = {}
        for e in units[u]:
            if not str(e.get("form", "")).startswith(ANNUAL_FORMS):
                continue
            end = e.get("end")
            if not end:
                continue
            if key in INSTANT:
                if e.get("start"):
                    continue
            else:
                if not e.get("start") or not 330 <= _days(e["start"], end) <= 400:
                    continue
            if end not in got or e.get("filed", "") >= got[end][1]:
                got[end] = (e.get("val"), e.get("filed", ""))
        for end, (v, _) in got.items():
            if v is None:
                continue
            if key in MAX_OF:
                out[end] = max(out.get(end, v), v)
            else:
                out.setdefault(end, v)
    return out


def near(s, end, tol=25):
    if end in s:
        return s[end]
    for k, v in s.items():
        if abs(_days(k, end)) <= tol:
            return v
    return None


def build_fin(facts):
    S = {k: series(facts, k) for k in C}
    ends = sorted(S["rev"]) or sorted(S["ni"])
    # 1년 간격으로 이어지는 결산일만 (중간에 결산월을 바꾼 경우 마지막 흐름)
    keep = []
    for e in ends:
        if keep and not 330 <= _days(keep[-1], e) <= 400:
            keep = [] if _days(keep[-1], e) > 400 else keep[:-1]
        keep.append(e)
    ends = keep[-7:]
    f = {"years": [e[:4] for e in ends], "ends": ends, "unit": "달러"}
    for k in C:
        f[k] = [near(S[k], e) for e in ends]
    # 영업이익을 따로 안 내는 회사: 세전이익 + 이자비용으로 어림
    f["op_est"] = False
    if all(v is None for v in f["op"]) and any(v is not None for v in f["pretax"]):
        f["op"] = [None if p is None else p + (i or 0) for p, i in zip(f["pretax"], f["interest"])]
        f["op_est"] = True
    if all(v is None for v in f["gp"]):
        f["gp"] = [None if r is None or c is None else r - c for r, c in zip(f["rev"], f["cogs"])]
    f["liab"] = [l if l is not None else (None if le is None or eq is None else le - eq) for l, le, eq in zip(f["liab"], f["le"], f["eq"])]
    f["debt"] = [None if a is None and b is None else (a or 0) + (b or 0) for a, b in zip(f["ltd"], f["std"])]
    f["cash"] = [None if a is None else a + (b or 0) for a, b in zip(f["cash"], f["sti"])]
    return f


def facts(cik):
    return get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", SEC, timeout=90).json().get("facts") or {}


# ---------------- 공시 이력 ----------------
def submissions(cik):
    return get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", SEC).json()


def classify(sub, lookback=3):
    cut3 = (datetime.now(KST) - timedelta(days=365 * lookback)).strftime("%Y-%m-%d")
    cut5 = (datetime.now(KST) - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
    rec = (sub.get("filings") or {}).get("recent") or {}
    ev = {k: [] for k in ("restate", "auditor", "control", "delist", "late", "amend", "rename", "bankrupt")}
    total3 = 0
    cik = int(sub.get("cik") or 0)
    for form, day, acc, doc, items in zip(rec.get("form", []), rec.get("filingDate", []), rec.get("accessionNumber", []),
                                          rec.get("primaryDocument", []), rec.get("items", [""] * len(rec.get("form", [])))):
        if day < cut3:
            continue
        total3 += 1
        u = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
        e = {"d": day, "t": form, "u": u}
        its = {x.strip() for x in (items or "").split(",")}
        if form.startswith("8-K"):
            if "4.02" in its:
                ev["restate"].append(dict(e, t="8-K 4.02 과거 재무제표 신뢰 불가(정정)"))
            if "4.01" in its:
                ev["auditor"].append(dict(e, t="8-K 4.01 회계감사인 변경"))
            if "5.01" in its:
                ev["control"].append(dict(e, t="8-K 5.01 경영권(지배권) 변경"))
            if "3.01" in its:
                ev["delist"].append(dict(e, t="8-K 3.01 상장 유지 기준 미달·상장폐지 통지"))
            if "1.03" in its:
                ev["bankrupt"].append(dict(e, t="8-K 1.03 파산·회생 절차"))
        if form.startswith("NT 10-"):
            ev["late"].append(dict(e, t=f"{form} 정기보고서 늦게 냄"))
        if form in ("10-K/A", "10-Q/A", "20-F/A"):
            ev["amend"].append(dict(e, t=f"{form} 보고서 정정"))
    norm = lambda x: re.sub(r"[^a-z0-9]", "", re.sub(r"\b(inc|corp|corporation|co|ltd|plc|holdings?|group|company|the)\b", "", (x or "").lower()))  # noqa: E731
    for fn in sub.get("formerNames") or []:
        to = (fn.get("to") or "")[:10]
        if to >= cut5 and norm(fn.get("name")) != norm(sub.get("name")):
            ev["rename"].append({"d": to, "t": f"이전 이름: {fn.get('name')}", "u": ""})
    return {"ev": ev, "total3": total3, "sic": sub.get("sic"), "sicd": sub.get("sicDescription") or "",
            "name": sub.get("name") or "", "rec": rec, "cik": cik}


def latest_10k(cls):
    rec = cls["rec"]
    for form, acc, doc in zip(rec.get("form", []), rec.get("accessionNumber", []), rec.get("primaryDocument", [])):
        if form in ("10-K", "20-F", "40-F"):
            return f"https://www.sec.gov/Archives/edgar/data/{cls['cik']}/{acc.replace('-', '')}/{doc}", form
    return None, None


def business_texts(cls):
    url, form = latest_10k(cls)
    if not url:
        return None, {}
    t = clean(get(url, SEC, timeout=120).text)
    out = {}

    def grab(start_rx, end_rx, n):
        ms = list(re.finditer(start_rx, t, re.I))
        if not ms:
            return ""
        m = ms[1] if len(ms) > 1 else ms[0]  # 첫 번째는 보통 목차
        rest = t[m.start():]
        e = re.search(end_rx, rest[200:], re.I)
        return rest[: (e.start() + 200) if e else n][:n]

    out["Item 1. Business (사업의 내용)"] = grab(r"item\s*1\.?\s*business", r"item\s*1a\.?\s*risk\s*factors", 14000)
    md = grab(r"item\s*7\.?\s*management.?s\s+discussion", r"item\s*7a\.?\s*quantitative", 60000)
    ro = re.search(r"results\s+of\s+operations", md[300:], re.I)
    if md:
        out["Item 7. MD&A (실적 변화와 이유)"] = md[ro.start() + 300:][:12000] if ro else md[:12000]
    hc = re.search(r"human\s+capital|employees", out["Item 1. Business (사업의 내용)"], re.I)
    if hc:
        out["Human Capital (직원)"] = out["Item 1. Business (사업의 내용)"][hc.start(): hc.start() + 3000]
    cust = re.search(r".{0,400}(largest customer|significant customer|customer concentration|accounted for (approximately )?\d+%).{0,600}", t, re.I)
    if cust:
        out["주요 고객 집중"] = cust.group(0)
    rd = re.search(r".{0,300}research and development (expense|costs)?.{0,900}", t, re.I)
    if rd:
        out["연구개발"] = rd.group(0)
    return {"u": url, "form": form}, {k: v for k, v in out.items() if v}


# ---------------- 시세 ----------------
_RIC = {}


def set_ric_map(rows):
    for r in rows:
        if len(r) > 1 and r[1]:
            _RIC[r[1].upper()] = r[0]


def chart(sym, market, days=1900):
    end = datetime.now(KST)
    cands = [_RIC.get(sym.upper())] + ([f"{sym}.O"] if market == "NASDAQ" else [f"{sym}.N", sym, f"{sym}.K"])
    for ric in [c for c in cands if c]:
        url = (f"https://api.stock.naver.com/chart/foreign/item/{ric}/day?startDateTime={(end - timedelta(days=days)).strftime('%Y%m%d')}0000"
               f"&endDateTime={end.strftime('%Y%m%d')}2359")
        try:
            rows = get(url, NAVER, tries=1).json()
        except Exception:  # noqa: BLE001
            continue
        out = [(r["localDate"], num(r.get("closePrice")), num(r.get("accumulatedTradingVolume")) or 0, None)
               for r in rows if num(r.get("closePrice"))]
        if out:
            return out, ric
    return [], None


def short_interest(sym):
    """나스닥 공매도 잔고(주식 수). 실패하면 None"""
    try:
        j = get(f"https://api.nasdaq.com/api/quote/{sym}/short-interest?assetClass=stocks", NASDAQ, tries=1).json()
        rows = (((j.get("data") or {}).get("shortInterestTable") or {}).get("rows")) or []
        if rows:
            return num(rows[0].get("interest")), rows[0].get("settlementDate")
    except Exception:  # noqa: BLE001
        pass
    return None


def profile(sym):
    try:
        j = get(f"https://api.nasdaq.com/api/company/{sym}/company-profile", NASDAQ, tries=1).json()
        d = j.get("data") or {}
        return clean(((d.get("CompanyDescription") or {}).get("value")) or "")[:1200]
    except Exception:  # noqa: BLE001
        return ""
