import re, requests
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.naver.com/"}
t = requests.get("https://finance.naver.com/sise/sise_deposit.naver", headers=NV, timeout=20).text
srcs = re.findall(r'<script[^>]+src="([^"]+)"', t)
t2 = requests.get("https://finance.naver.com/sise/sise_trans_style.naver", headers=NV, timeout=20).text
srcs += [s for s in re.findall(r'<script[^>]+src="([^"]+)"', t2) if s not in srcs]
seen = set()
for s in srcs:
    js = requests.get(s, headers=NV, timeout=20).text
    for key in ["customerDeposit", "/trend/daily", "deposit\"", "/deposit", "foreigner", "organization", "pureBuy", "netBuy", "dealRank", "investorType", "front-api"]:
        for m in re.finditer(re.escape(key), js):
            ctx = js[max(0, m.start()-250): m.start()+250]
            h = hash(ctx[200:300])
            if h in seen: continue
            seen.add(h)
            if "api" in ctx or "fetch" in ctx or "url" in ctx.lower():
                print("##", key, s.split("/")[-1], ":", ctx.replace("\n", " "))
base = ["https://m.stock.naver.com/front-api", "https://stock.naver.com", "https://finance.naver.com", "https://m.stock.naver.com"]
for b in base:
    for p in ["/api/domestic/market/trend/daily?marketType=KOSPI", "/api/domestic/market/trend/daily", "/domestic/market/trend/daily?marketType=KOSPI", "/api/domestic/market/deposit", "/domestic/market/deposit"]:
        try:
            r = requests.get(b + p, headers=NV, timeout=15); print("==", b + p, r.status_code, r.text[:250].replace("\n", " "))
        except Exception as e: print(b + p, e)
