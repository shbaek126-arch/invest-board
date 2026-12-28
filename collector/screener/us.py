"""미국(NYSE·NASDAQ) 자료 모으기

- 종목 목록·시가총액·거래량·업종·상장 연도: 나스닥 종목 검색(nasdaq.com screener). 응답이 없으면 네이버 해외주식 목록 + SEC 업종·상장 서류
- 재무제표: SEC EDGAR XBRL(companyfacts) — 10-K·20-F·40-F 연간 값. yfinance 는 Actions 에서 막히는 일이 잦아 SEC 원자료를 씀
- 공시 이력(8-K 4.01·4.02·5.01·3.01, NT 10-K, 정정 10-K/A, 이전 회사 이름): SEC submissions
- 시세(평균 거래대금·5년 PER/PBR 밴드): 네이버 해외주식 일봉
- 10-K 글(Item 1 Business·Human Capital·고객 집중): SEC 원문
"""
import re
from datetime import datetime, timedelta
from threading import Lock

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
    "ltd": [("us-gaap", "LongTermDebtNoncurrent"), ("us-gaap", "LongTermDebt"), ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
            ("us-gaap", "ConvertibleLongTermNotesPayable"), ("us-gaap", "ConvertibleDebtNoncurrent"), ("us-gaap", "SeniorLongTermNotes"),
            ("us-gaap", "LongTermNotesPayable"), ("us-gaap", "LongTermLoansPayable"), ("us-gaap", "LongTermLineOfCredit"),
            ("us-gaap", "DebtLongtermAndShorttermCombinedAmount"), ("us-gaap", "SeniorNotes"), ("us-gaap", "NotesPayable"),
            ("ifrs-full", "NoncurrentPortionOfNoncurrentBorrowings")],
    "std": [("us-gaap", "LongTermDebtCurrent"), ("us-gaap", "ShortTermBorrowings"), ("us-gaap", "DebtCurrent"),
            ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"), ("us-gaap", "ConvertibleNotesPayableCurrent"), ("us-gaap", "ConvertibleDebtCurrent"),
            ("us-gaap", "NotesPayableCurrent"), ("ifrs-full", "CurrentBorrowings")],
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
    "shb": [("us-gaap", "WeightedAverageNumberOfSharesOutstandingBasic"), ("us-gaap", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")],
    "conv": [("us-gaap", "ProceedsFromConvertibleDebt"), ("us-gaap", "ProceedsFromIssuanceOfConvertibleDebt")],
    "stock_iss": [("us-gaap", "ProceedsFromIssuanceOfCommonStock"), ("ifrs-full", "ProceedsFromIssuingShares")],
    "goodwill_imp": [("us-gaap", "GoodwillImpairmentLoss")],
}
INSTANT = {"eq", "liab", "le", "ca", "cl", "inv", "ar", "cash", "sti", "ltd", "std"}
MAX_OF = {"rev"}  # 매출은 여러 이름 중 큰 값(부분 매출 항목을 고르지 않게)


def _days(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days


def currency(facts):
    """장부를 쓰는 돈(USD·MXN·EUR…). 가장 늦게 낸 연간 보고서에서 값이 가장 많은 단위.
    해외 회사는 최근 한 해만 달러로도 바꿔 적는 일이 있어, 달러가 있다고 달러로 보면 해마다 단위가 섞임"""
    last, cnt = "", {}
    for key in ("rev", "ni", "eq"):
        for tax, name in C[key]:
            for u, L in (((facts.get(tax) or {}).get(name) or {}).get("units") or {}).items():
                if not re.fullmatch(r"[A-Z]{3}", u):
                    continue
                for e in L:
                    if not str(e.get("form", "")).startswith(ANNUAL_FORMS):
                        continue
                    d = e.get("filed", "")
                    if d > last:
                        last, cnt = d, {}
                    if d == last:
                        cnt[u] = cnt.get(u, 0) + 1
    return max(cnt, key=lambda u: (cnt[u], u == "USD")) if cnt else "USD"


def series(facts, key, cur="USD"):
    """{결산일: 값} — 같은 결산일은 가장 늦게 낸 보고서 값(정정 반영). 돈은 모두 cur 한 가지로"""
    out = {}
    for tax, name in C[key]:
        c = (facts.get(tax) or {}).get(name)
        if not c:
            continue
        units = c.get("units") or {}
        if key in ("dps", "eps"):
            u = f"{cur}/shares" if f"{cur}/shares" in units else None
        elif key == "shb":
            u = "shares" if "shares" in units else None
        else:
            u = cur if cur in units else None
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
    cur = currency(facts)
    S = {k: series(facts, k, cur) for k in C}
    ends = sorted(S["rev"]) or sorted(S["ni"])
    # 1년 간격으로 이어지는 결산일만 (중간에 결산월을 바꾼 경우 마지막 흐름)
    keep = []
    for e in ends:
        if keep and not 330 <= _days(keep[-1], e) <= 400:
            keep = [] if _days(keep[-1], e) > 400 else keep[:-1]
        keep.append(e)
    ends = keep[-7:]
    f = {"years": [e[:4] for e in ends], "ends": ends, "unit": "달러", "cur": cur}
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
    f["debt_unk"] = [debt_missing(i, d, c) for i, d, c in zip(f["interest"], f["debt"], f["cash"])]
    f["one_class"], f["dom"] = share_info(facts, ends[-1] if ends else "")
    f["v"] = FIN_V
    return f


FIN_V = 3   # build_fin 이 남기는 칸이 바뀌면 올림(지난 캐시를 다시 받음)


def fin_fresh(hit, since):
    """캐시에 둔 재무 자료를 그대로 써도 되는가"""
    return bool(hit) and hit["f"].get("v") == FIN_V and hit.get("t", "") > since


def debt_missing(interest, debt, cash):
    """이자를 내는데 그만한 빚이 자료에 없으면 True. 회사마다 빚을 적는 이름이 달라 못 찾은 것이라 '빚 없음'으로 보지 않음
    (2026-12-27 헤이코: 빚 24억 달러인데 300만 달러만 잡혀 '순현금 기업'으로 나옴)"""
    return bool(interest and interest > max(0.25 * (debt or 0), 0.005 * (cash or 0)))


def share_info(facts, end):
    """(주식이 한 종류인가, 10-K 를 내는 미국식 회사인가)
    주식이 여러 종류인 회사는 표지의 주식 수를 종류별로 나눠 적어서 companyfacts 에 최근 합계가 없음"""
    one = False
    for L in (((facts.get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}).get("units") or {}).values():
        one = one or any(e.get("val") and end and e.get("end", "") >= end for e in L)
    last = ("", "")
    for name in ("NetIncomeLoss", "ProfitLoss"):
        for L in (((facts.get("us-gaap") or {}).get(name) or {}).get("units") or {}).values():
            for e in L:
                if str(e.get("form", "")).startswith(ANNUAL_FORMS):
                    last = max(last, (e.get("filed", ""), e["form"]))
    return one, last[1].startswith("10-K")


# ---------------- 다른 나라 돈으로 실적을 내는 회사 (2026-12-27: ASR 이 페소 이익과 달러 시가총액을 견줘 PER 0.5배로 나옴) ----------------
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
NV_FX = "https://api.stock.naver.com/marketindex/exchange/FX_{}KRW"
FX_KEEP = 7        # 이번에 못 받으면 이 날수 안에 받은 환율까지만 씀
_FX = {}
_FXL = Lock()


def parse_ecb(xml):
    """유럽중앙은행 기준 환율(1유로 = N) -> (날짜, {통화: 1단위의 달러 값})"""
    day = re.search(r"time=['\"](\d{4}-\d\d-\d\d)", xml)
    R = {c: float(v) for c, v in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([\d.]+)", xml)}
    if not day or not R.get("USD"):
        raise RuntimeError("유럽중앙은행 환율 형식이 다름")
    out = {c: R["USD"] / v for c, v in R.items() if v}
    out.update(USD=1.0, EUR=R["USD"])
    return day.group(1), out


NV_CUR = {"TWD": (0.02, 0.05)}   # 유럽중앙은행에 없어 네이버로 받는 통화와 말이 되는 달러 값. 100단위로 적는 통화를 잘못 읽지 않게 여기 있는 것만


def naver_fx(cur):
    """네이버 원화 환율 둘로 셈한 1단위의 달러 값"""
    def krw(c):
        j = get(NV_FX.format(c), NAVER, tries=1).json()
        return num((j.get("exchangeInfo") or j.get("result") or j).get("closePrice"))
    if cur not in NV_CUR:
        raise RuntimeError("받는 곳이 없는 통화")
    v = krw(cur) / krw("USD")
    if not NV_CUR[cur][0] < v < NV_CUR[cur][1]:
        raise RuntimeError(f"환율이 이상함 {v}")
    return v


def fx_rate(cur, cache):
    """{cur, rate(1단위의 달러 값), date, src}. 유럽중앙은행 → 네이버(대만 달러처럼 없는 통화) → 7일 안에 받은 값. 없으면 None"""
    if cur == "USD":
        return {"cur": cur, "rate": 1.0}
    kept = cache.setdefault("fx", {})
    today = datetime.now(KST).date()
    with _FXL:
        if "ecb" not in _FX:
            try:
                _FX["ecb"] = parse_ecb(get(ECB_URL, tries=2).text)
            except Exception as e:  # noqa: BLE001
                print(f"  [미국] 유럽중앙은행 환율 실패: {str(e)[:120]}", flush=True)
                _FX["ecb"] = ("", {})
        if cur not in _FX:
            day, R = _FX["ecb"]
            got = {"cur": cur, "rate": R[cur], "date": day, "src": ECB_URL} if cur in R else None
            if not got:
                try:
                    got = {"cur": cur, "rate": naver_fx(cur), "date": today.isoformat(), "src": NV_FX.format(cur)}
                except Exception as e:  # noqa: BLE001
                    print(f"  [미국] {cur} 환율 못 받음: {str(e)[:120]}", flush=True)
            old = kept.get(cur)
            if got:
                kept[cur] = got
            elif old and (today - datetime.fromisoformat(old["date"]).date()).days <= FX_KEEP:
                got = old
            _FX[cur] = got
        return _FX[cur]


MONEY = [k for k in C if k != "shb"] + ["debt"]


def to_usd(f, cache):
    """시가총액(달러)과 견줄 수 있게 재무 숫자를 모두 달러로. 해마다 같은 환율(지금)을 곱하므로 성장률·이익률은 그대로.
    환율이 없으면 fx_unk 를 남겨 PER 등을 셈하지 않음. 캐시에 둔 원래 값은 바꾸지 않음"""
    cur = f.get("cur") or "USD"
    if cur == "USD":
        return f
    x = fx_rate(cur, cache)
    if not x:
        return dict(f, fx_unk=True)
    return dict(f, fx=x, **{k: [None if v is None else v * x["rate"] for v in f.get(k) or []] for k in MONEY if k in f})


OLD_FY = 500   # 결산일에서 이만큼 지나면 다음 해 연간 보고서가 이미 나왔을 때(1년 + 20-F 제출 기한 넉 달 + 여유)


def old_fy(f, today=None):
    """SEC 재무 자료에 다음 해 실적이 아직 없는 회사의 표시. {"end": 결산일, "label": "2024년 실적 기준"}, 아니면 None"""
    end = (f.get("ends") or [""])[-1]
    if not end or _days(end, today or datetime.now(KST).strftime("%Y-%m-%d")) <= OLD_FY:
        return None
    y, m = end[:4], int(end[5:7])
    return {"end": end, "label": f"{y}년 실적 기준" if m == 12 else f"{y}년 {m}월 결산 실적 기준"}


# ---------------- 주식이 여러 종류인 회사의 시가총액 ----------------
CAP_UP = (1.1, 10)   # 다시 센 값이 목록 값의 몇 배일 때 고칠지. 10배가 넘으면 주식 병합 같은 다른 까닭일 수 있어 고치지 않음


def siblings(sym):
    """같은 회사의 다른 보통주 종목 코드 (HEI -> HEI-A, GOOGL -> GOOG). 우선주(-PA)·워런트(-WT)는 뺌"""
    k = cik_of(sym)
    me = sym.upper().replace(".", "-")
    if not k:
        return []
    return sorted(t for t, v in _TICK.items() if v == k and t != me and ("-" not in t or re.search(r"-[A-Z]$", t)))


def admit(U, cap_min):
    """한 종류만 세서 기준보다 작아 보일 수 있는 회사(기준의 1/8 이상)도 재무를 볼 때까지 남김"""
    out = []
    for c in U:
        if c["cap"] < cap_min:
            try:
                if c["cap"] < cap_min / 8 or not siblings(c["code"]):
                    continue
            except Exception:  # noqa: BLE001
                continue
        out.append(c)
    return out


def fix_cap(c, f):
    """목록의 시가총액이 주식 한 종류만 센 값이면 모든 종류를 더한 값으로 (값 × 연간 보고서의 기본 가중평균 주식 수).
    고치면 cap_list 에 목록 값을, 고칠 수 없으면 cap_unk 를 남김"""
    cap, px = c.get("cap"), c.get("price")
    if not cap or not px or f.get("one_class") or not f.get("dom") or not siblings(c["code"]):
        return c
    sh = (f.get("shb") or [None])[-1]
    if not sh:
        ni, eps = (f.get("ni") or [None])[-1], (f.get("eps") or [None])[-1]
        sh = ni / eps if ni and eps else None
    r = px * sh / cap if sh and sh > 0 else None
    if r is None or r > CAP_UP[1]:
        c["cap_unk"] = True
        print(f"  [미국] 시가총액 확인 필요 {c['code']}: 목록 {cap / 1e9:.1f}B, 주식 수 {sh}", flush=True)
    elif r > CAP_UP[0]:
        c["cap_list"], c["cap"] = cap, px * sh
        print(f"  [미국] 시가총액 고침 {c['code']}: {cap / 1e9:.1f}B -> {c['cap'] / 1e9:.1f}B", flush=True)
    return c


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
