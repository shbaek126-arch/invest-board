import re, requests
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.naver.com/"}
def txt(t):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S); t = re.sub(r"<[^>]+>", " ", t); return re.sub(r"\s+", " ", t)
paths = set()
for u in ["https://finance.naver.com/sise/sise_trans_style.naver", "https://finance.naver.com/sise/sise_deposit.naver"]:
    t = requests.get(u, headers=NV, timeout=20).content.decode("utf-8", "replace")
    T = txt(t); i = T.find("투자자 동향"); print("==", u, "\n", T[i:i+2500])
    srcs = re.findall(r'<script[^>]+src="([^"]+)"', t); print(" scripts:", srcs[:40])
    inl = re.findall(r"<script[^>]*>(.*?)</script>", t, flags=re.S)
    for s in inl:
        for m in re.findall(r'["\'](/[a-zA-Z\-]*api[^"\']{3,120}|https?://[^"\']*api[^"\']{3,120})["\']', s): paths.add(m)
    for sname in srcs:
        if not sname.startswith("http"): sname = "https://finance.naver.com" + sname if sname.startswith("/") else sname
        try:
            js = requests.get(sname, headers=NV, timeout=20).text
            for m in re.findall(r'["`\'](/?[a-zA-Z0-9\-_/]*(?:deposit|investor|Investor|Deposit|trend|Trend|dealRank|netBuy|pureBuy)[a-zA-Z0-9\-_/{}$.?=&]*)["`\']', js): paths.add(m)
            for m in re.findall(r'https?://[a-z.\-]*(?:naver|pstatic)\.(?:com|net)/[a-zA-Z0-9\-_/]*api[a-zA-Z0-9\-_/]*', js): paths.add(m)
        except Exception as e: print(sname, e)
print("PATHS:", sorted(paths)[:200])
DA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/"}
for u in ["https://finance.daum.net/api/investor/KOSPI/days?page=1&perPage=2&details=true",
          "https://finance.daum.net/api/investor/KOSPI/days?page=1&perPage=2&detail=true&fieldName=pension",
          "https://finance.daum.net/api/investor/KOSPI/ranks?type=FOREIGN&perPage=3",
          "https://finance.daum.net/api/investor/KOSPI/rank?perPage=3",
          "https://finance.daum.net/api/trends/deposits?page=1&perPage=3",
          "https://finance.daum.net/api/market_trend/deposits?page=1&perPage=3",
          "https://finance.daum.net/api/domestic/deposits?page=1&perPage=3"]:
    try: r = requests.get(u, headers=DA, timeout=20); print("==DAUM", u, r.status_code, r.text[:700].replace("\n"," "))
    except Exception as e: print(u, e)
t = requests.get("https://finance.daum.net/domestic/investors", headers=DA, timeout=20).text
print("daum srcs", re.findall(r'<script[^>]+src="([^"]+)"', t)[:20])
for s in re.findall(r'<script[^>]+src="([^"]+)"', t)[:12]:
    if not s.startswith("http"): s = "https://finance.daum.net" + s
    try:
        js = requests.get(s, headers=DA, timeout=20).text
        print("DAUMJS", s, sorted(set(re.findall(r'["`\'](/api/[a-zA-Z0-9_\-/${}.]+)', js)))[:120])
    except Exception as e: print(e)
