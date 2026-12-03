import re, json, requests
UA = {"User-Agent": "InvestBoard research bot admin@investboard-bot.org"}
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.naver.com/"}
def show(tag, url, h=NV, n=600, enc=None, **kw):
    try:
        r = requests.get(url, headers=h, timeout=20, **kw)
        if enc: r.encoding = enc
        t = r.text
        t = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S)
        t = re.sub(r"<[^>]+>", " ", t); t = re.sub(r"\s+", " ", t)
        print(f"== {tag} {r.status_code} len={len(r.text)}\n{t[:n]}\n")
    except Exception as e:
        print(f"== {tag} ERR {e}\n")
for cik in ["1067983","1364742","2012383","102909","1350694","1423053","1697748","1374170","1608046","19617","886982","895421","1029160","1336528","93751"]:
    try:
        j = requests.get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", headers=UA, timeout=20).json()
        f = j["filings"]["recent"]
        n13 = [(d, a) for fm, d, a in zip(f["form"], f["filingDate"], f["accessionNumber"]) if fm == "13F-HR"]
        print("SEC", cik, j["name"], len(n13), n13[:1])
    except Exception as e:
        print("SEC", cik, "ERR", e)
for q in ["Standard Chartered", "National Pension Service", "BlackRock", "Temasek", "Soros", "Duquesne", "Scion Asset", "Renaissance Technologies", "Tiger Global", "Coatue"]:
    show("EDGAR " + q, "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company=" + q.replace(" ", "+") + "&type=13F-HR&dateb=&owner=include&count=10&output=atom", h=UA, n=0)
    try:
        t = requests.get("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company=" + q.replace(" ", "+") + "&type=13F-HR&dateb=&owner=include&count=10&output=atom", headers=UA, timeout=20).text
        print("  ", re.findall(r"<title>(.*?)</title>", t)[:4], re.findall(r"<cik>(\d+)</cik>|CIK=(\d+)", t)[:4])
    except Exception as e: print(e)
show("deposit", "https://finance.naver.com/sise/sise_deposit.naver", enc="euc-kr", n=1500)
show("dealtrend kospi", "https://finance.naver.com/sise/investorDealTrendDay.naver?bizdate=20261203&sosok=01", enc="euc-kr", n=1200)
show("dealtrend kosdaq", "https://finance.naver.com/sise/investorDealTrendDay.naver?bizdate=20261203&sosok=02", enc="euc-kr", n=500)
for g in ["1000","2000","3000","4000","5000","6000","7000","8000","9000","9999"]:
    show("rank " + g, f"https://finance.naver.com/sise/sise_deal_rank_iframe.naver?sosok=01&investor_gubun={g}&type=buy", enc="euc-kr", n=300)
show("integration", "https://m.stock.naver.com/api/stock/005930/integration", n=200)
try:
    t = requests.get("https://m.stock.naver.com/api/stock/005930/integration", headers=NV, timeout=20).text
    i = t.find("국민연금"); print("NPS in integration:", i, t[max(0,i-300):i+200])
except Exception as e: print(e)
show("m trend", "https://m.stock.naver.com/api/index/KOSPI/trend", n=600)
show("m investor", "https://m.stock.naver.com/api/stock/005930/trend?pageSize=3", n=600)
try:
    r = requests.post("https://api.openfigi.com/v3/mapping", json=[{"idType": "ID_CUSIP", "idValue": "037833100"}], timeout=20)
    print("FIGI", r.status_code, r.text[:300])
except Exception as e: print("FIGI ERR", e)
show("concept", "https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/dei/EntityCommonStockSharesOutstanding.json", h=UA, n=300)
show("tickers", "https://www.sec.gov/files/company_tickers.json", h=UA, n=200)
show("kofia freesis", "https://freesis.kofia.or.kr/", n=200)
