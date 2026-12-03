import re, requests
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://stock.naver.com/"}
t = requests.get("https://stock.naver.com/market/stock/kr/trend/organization", headers=NV, timeout=20).text
for s in re.findall(r'<script[^>]+src="([^"]+)"', t):
    js = requests.get(s, headers=NV, timeout=20).text
    i = js.find('displayName:"개인"')
    if i > 0: print("## VMAP", js[i-150:i+1600].replace("\n", " "))
    j = js.find("trendForeignOrg")
    if j > 0: print("## TFO", js[j-1500:j+200].replace("\n", " "))
    for m in re.finditer(r'investorType:"?([A-Za-z_]+)', js): print("## IT", m.group(0))
B = "https://stock.naver.com/api/domestic/market/"
for u in ["trendDeposit?startIdx=0&pageSize=3", "trendDeposit/chart?startDate=20261101&endDate=20261203"]:
    print("==", u, requests.get(B + u, headers=NV, timeout=20).text[:900])
for it in ["FOREIGN", "ORGAN", "foreign", "organ", "INSTITUTION", "9000", "9999"]:
    for pt in ["DAY", "day", "1"]:
        r = requests.get(B + f"trend/trendForeignOrg?investorType={it}&tradeType=KRX&marketType=KOSPI&startIdx=0&pageSize=3&periodType={pt}", headers=NV, timeout=20)
        print("== TFO", it, pt, r.status_code, r.text[:500])
