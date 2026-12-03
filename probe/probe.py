import re, requests
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://stock.naver.com/"}
apis = {}
srcs = set()
for page in ["https://stock.naver.com/market/stock/kr/deposit", "https://stock.naver.com/market/stock/kr/trend/organization", "https://stock.naver.com/market/stock/kr/trend/foreigner", "https://stock.naver.com/market/stock/kr/trend/trader"]:
    t = requests.get(page, headers=NV, timeout=20).text
    srcs |= set(re.findall(r'<script[^>]+src="([^"]+)"', t))
    for m in re.findall(r'(/api/domestic/[A-Za-z0-9/_\-]+)', t): apis.setdefault(m, page)
for s in srcs:
    if not s.startswith("http"): s = "https://stock.naver.com" + s
    try: js = requests.get(s, headers=NV, timeout=20).text
    except Exception: continue
    for m in re.finditer(r'(/api/domestic/[A-Za-z0-9/_\-${}.]+)', js):
        k = m.group(1)
        if k not in apis: apis[k] = js[max(0, m.start()-200): m.start()+250].replace("\n", " ")
for k, v in sorted(apis.items()):
    print("##", k, "::", v[:450])
for u in ["https://stock.naver.com/api/domestic/market/trend/daily?tradeType=KRX&marketType=KOSPI&startIdx=0&pageSize=3"]:
    print("==", u, requests.get(u, headers=NV, timeout=20).text[:1500])
