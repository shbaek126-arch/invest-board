import json,re,urllib.request
URLS=['https://polling.finance.naver.com/api/realtime/domestic/stock/005930,000660', 'https://m.stock.naver.com/api/stocks/marketValue/KOSPI?page=1&pageSize=100', 'https://m.stock.naver.com/api/index/KOSDAQ/basic', 'https://m.stock.naver.com/api/index/KPI200/basic', 'https://api.stock.naver.com/index/.DJI/basic', 'https://api.stock.naver.com/index/.INX/basic', 'https://api.stock.naver.com/index/.SOX/basic', 'https://api.stock.naver.com/index/.N225/basic', 'https://api.stock.naver.com/index/.HSI/basic', 'https://api.stock.naver.com/index/.SSEC/basic', 'https://api.stock.naver.com/marketindex/exchange/FX_JPYKRW', 'https://api.stock.naver.com/marketindex/exchange/FX_EURKRW', 'https://api.stock.naver.com/marketindex/energy/CLcv1', 'https://api.stock.naver.com/marketindex/metals/GCcv1', 'https://api.stock.naver.com/marketindex/bond/US10YT=RR', 'https://api.stock.naver.com/marketindex/exchange/.DXY', 'https://polling.finance.naver.com/api/realtime/worldstock/index/.IXIC', 'https://polling.finance.naver.com/api/realtime/domestic/index/KOSPI', 'https://api.stock.naver.com/stock/exchange/AMEX/marketValue?page=1&pageSize=1']
for u in URLS:
    print("===",u)
    try:
        t=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0"}),timeout=15).read().decode()
        d=json.loads(t)
        if isinstance(d,dict) and "stocks" in d:
            print("totalCount",d.get("totalCount"),"n",len(d["stocks"]),{k:d["stocks"][0].get(k) for k in ("itemCode","stockName","closePrice","fluctuationsRatio","accumulatedTradingValue","marketValue")})
        else:
            s=json.dumps(d,ensure_ascii=False)
            print({k:re.findall('"'+k+'": "?([^,"]*)',s)[:3] for k in ("stockName","indexName","name","closePrice","fluctuationsRatio","compareToPreviousClosePrice","fluctuations","itemCode","reutersCode","localTradedAt")})
    except Exception as e:
        print("ERR",e)
