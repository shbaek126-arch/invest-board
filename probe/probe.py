import re, json, requests
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.naver.com/"}
def raw(url, h=NV, **kw):
    r = requests.get(url, headers=h, timeout=20, **kw); return r
def txt(t): 
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S); t = re.sub(r"<[^>]+>", " ", t); return re.sub(r"\s+", " ", t)
for u in ["https://finance.naver.com/sise/sise_deposit.naver", "https://finance.naver.com/sise/sise_trans_style.naver", "https://finance.naver.com/sise/investorDealTrendTime.naver"]:
    try:
        r = raw(u); t = r.content.decode("utf-8", "replace")
        print("==", u, r.status_code, len(t))
        T = txt(t); i = T.find("예탁"); print(" text@예탁:", T[max(0,i-200):i+900] if i>=0 else T[:400])
        print(" apis:", sorted(set(re.findall(r"https?://[a-z.]*naver\.com/[A-Za-z0-9_/\-.]*api[A-Za-z0-9_/\-.?=&]*", t)))[:30])
        print(" next:", "__NEXT_DATA__" in t, re.findall(r'"(/api/[^"]{3,80})"', t)[:20])
    except Exception as e: print(u, e)
for u in ["https://m.stock.naver.com/api/index/KOSPI/investorTrend", "https://m.stock.naver.com/api/index/KOSPI/trend?pageSize=5", "https://m.stock.naver.com/api/index/KOSPI/investor",
          "https://m.stock.naver.com/front-api/marketIndex/deposit", "https://m.stock.naver.com/api/sise/deposit", "https://m.stock.naver.com/front-api/v1/domestic/deposit",
          "https://api.stock.naver.com/domestic/deposit", "https://m.stock.naver.com/api/stocks/investorTrend/KOSPI/foreign?page=1&pageSize=5",
          "https://m.stock.naver.com/api/stocks/netBuy/KOSPI/foreign?page=1&pageSize=5", "https://m.stock.naver.com/api/stocks/dealRank/KOSPI?investorType=pension"]:
    try: r = raw(u); print("==", u, r.status_code, r.text[:300].replace("\n"," "))
    except Exception as e: print(u, e)
DA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/"}
for u in ["https://finance.daum.net/api/investor/days?page=1&perPage=5&market=KOSPI&pagination=true",
          "https://finance.daum.net/api/investor/KOSPI/days?page=1&perPage=5",
          "https://finance.daum.net/api/trend/deposits?page=1&perPage=5",
          "https://finance.daum.net/api/market_index/deposits?page=1&perPage=5",
          "https://finance.daum.net/api/investor/top?market=KOSPI&investor=PENSION&type=BUY&perPage=5",
          "https://finance.daum.net/api/quotes/A005930/investors/days?perPage=3"]:
    try: r = raw(u, DA); print("==DAUM", u, r.status_code, r.text[:400].replace("\n"," "))
    except Exception as e: print(u, e)
K = {"User-Agent": "Mozilla/5.0", "Referer": "http://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201020301"}
for bld, extra in [("dbms/MDC/STAT/standard/MDCSTAT02203", {"inqTpCd": "1", "trdVolVal": "2", "askBid": "3", "mktId": "STK", "strtDd": "20261126", "endDd": "20261202"}),
                   ("dbms/MDC/STAT/standard/MDCSTAT02401", {"mktId": "STK", "invstTpCd": "6000", "strtDd": "20261126", "endDd": "20261202"})]:
    try:
        r = requests.post("http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd", headers=K, data={"bld": bld, "locale": "ko_KR", **extra}, timeout=20)
        print("==KRX", bld, r.status_code, r.text[:600])
    except Exception as e: print("KRX", e)
