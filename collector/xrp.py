"""XRP 추적 -> docs/xrp.json

세 가지를 날마다 쌓아 1년까지 보관한다.
1) 뉴스 (기사 기반): XRP·리플 도입 기사를 모아 나라·금융권 종류·사건 종류로 분류
2) XRP 원장 (온체인): 이름이 공개된 거래소 지갑 잔고 합계, 리플사 지갑 잔고·에스크로
   - 거래소 잔고가 줄면 개인 지갑으로 빠져나간 것(매집 쪽), 늘면 팔려고 거래소로 들어온 것(매도 쪽)으로 본다
   - 계정 이름: XRPSCAN 공개 목록, 잔고: XRP Ledger 공개 서버(s1.ripple.com, 전체 기록)
   - 처음 한 번은 큰 지갑의 지난 1년치를 1주 간격으로 거꾸로 채운다
3) 시세 (거래소 공개 API): 코인베이스 XRP-USD, 업비트 KRW-XRP·KRW-USDT 일봉
   - OBV·CMF(가격·거래량으로 본 매집/분산 지표), 김치 프리미엄
4) 보완 자료(xrpmore.py): 에스크로 풀림 일정·유통량, RLUSD, 수수료 소각, 선물, 비트코인 대비
"""
import calendar
import hashlib
import html
import json
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import excerpt  # noqa: E402
import tgkeep  # noqa: E402
import xrpmore  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "xrp.json"
CACHE = ROOT / "data" / "xrp_accounts.json"
KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (compatible; invest-board/1.0)"}
RPC = ["https://s1.ripple.com:51234/", "https://xrplcluster.com/", "https://s2.ripple.com:51234/"]
RIPPLE_EPOCH = 946684800
KEEP_DAYS = 400

EXCHANGES = r"^(Coinbase|Binance|Binance US|bitFlyer|Uphold|UPbit|Kraken|KuCoin|Bithumb|HTX|Huobi|BTC Markets|Robinhood|SBI VC|SBI VC Trade|Korbit|WazirX|Bitpanda|Bybit|Coinone|Coins\.ph|Bitkub|Poloniex|Bitstamp|Bitvavo|Crypto\.com|Crypto\.com Exchange|Gate\.io|Gemini|Indodax|bitbank|Bitso|CoinSpot|Coincheck|GMO Coin|Mercado Bitcoin|VALR|BITPoint|Bitfinex|Bitget|Coinhako|Luno|MEXC|OKX|Independent Reserve|eToro|ZebPay|CoinDCX|Bitrue|SwissBorg|Nexo|Deribit|BingX|CoinEx|Firi|Nobitex|PDAX|NDAX|EXMO|HitBTC)$"
SAME = {"Binance US": "Binance", "SBI VC Trade": "SBI VC", "Huobi": "HTX", "Crypto.com Exchange": "Crypto.com", "Coinbase cbXRP": "Coinbase"}
KR_EX = {"UPbit", "Bithumb", "Korbit", "Coinone"}

# ---------------- 뉴스 ----------------
Q_EN = ["Ripple partnership bank", "Ripple Payments adoption", "RippleNet bank", "XRP ETF", "XRP ETF inflows",
        "RLUSD stablecoin", "XRP treasury company", "Ripple central bank CBDC", "XRP Ledger tokenization bank",
        "Ripple license approval", "XRP whales accumulation", "XRP exchange outflows"]
Q_KO = ["리플 XRP 도입", "리플 은행 제휴", "XRP ETF", "리플 송금", "리플 스테이블코인 RLUSD", "XRP 고래"]

# ── 분류 규칙 (정확도 개선판) ──
# 1) 고유명사 사전: 기관 이름을 보면 나라·금융권을 바로 붙인다 (제목에 나라 이름이 없어도)
# 2) 나라: 영어·한글 이름 + 한자 약칭(美·日·中·英·獨), 단어 경계로 오탐 줄임
# 3) 사건: 방향이 중요한 표현(ETF 유입/유출, 거래소 유입/유출)을 먼저 판단하고, 애매한 단어(test·fund·unlock)는 뺀다
# 4) 주제: RLUSD·토큰화·시세 전망 기사 등을 따로 표시 → 시세 전망 기사는 도입 집계에서 빠진다
ENTITIES = [  # (정규식, 나라, 금융권)
    (r"SBI\b|SBI Remit|SBI VC", "일본", "은행"), (r"Santander|산탄데르", "스페인", "은행"), (r"BBVA", "스페인", "은행"),
    (r"Standard Chartered|스탠다드차타드|SC제일", "영국", "은행"), (r"HSBC", "영국", "은행"), (r"Société Générale|SG Forge", "프랑스", "은행"),
    (r"Bank of America|BofA|뱅크오브아메리카", "미국", "은행"), (r"BNY|Bank of New York", "미국", "은행"), (r"JPMorgan|JP모건", "미국", "은행"),
    (r"Citi(group|bank)?\b|씨티", "미국", "은행"), (r"Goldman|골드만", "미국", "은행"), (r"Morgan Stanley|모건스탠리", "미국", "은행"),
    (r"KBank|K bank|케이뱅크", "한국", "은행"), (r"Shinhan|신한", "한국", "은행"), (r"Woori|우리은행", "한국", "은행"), (r"Hana|하나은행", "한국", "은행"),
    (r"전북은행|Jeonbuk|JB금융", "한국", "은행"), (r"광주은행|부산은행|BNK|iM뱅크|카카오뱅크|토스뱅크|NH농협|농협은행", "한국", "은행"),
    (r"KB국민|KB Kookmin", "한국", "은행"), (r"Yap[ıi] Kredi", "튀르키예", "은행"), (r"Garanti", "튀르키예", "은행"),
    (r"Zand|RAKBANK|Emirates NBD", "아랍에미리트", "은행"), (r"Banco Rendimento", "브라질", "은행"), (r"Travelex", "브라질", "송금·결제사"),
    (r"Bitso|비트소", "멕시코", "거래소"), (r"Tranglo", "말레이시아", "송금·결제사"), (r"MoneyGram|머니그램", "미국", "송금·결제사"),
    (r"Western Union", "미국", "송금·결제사"), (r"Pyypl", "아랍에미리트", "송금·결제사"), (r"Novatti", "호주", "송금·결제사"),
    (r"Coins\.ph", "필리핀", "거래소"), (r"Upbit|업비트", "한국", "거래소"), (r"Bithumb|빗썸", "한국", "거래소"), (r"Coinone|코인원", "한국", "거래소"),
    (r"Korbit|코빗", "한국", "거래소"), (r"Coinbase|코인베이스", "미국", "거래소"), (r"Kraken|크라켄", "미국", "거래소"), (r"Robinhood|로빈후드", "미국", "거래소"),
    (r"Binance|바이낸스", "", "거래소"), (r"bitFlyer|bitbank|Coincheck|GMO", "일본", "거래소"), (r"Bitstamp", "룩셈부르크", "거래소"),
    (r"Bitwise|비트와이즈", "미국", "자산운용·ETF"), (r"Canary|캐너리", "미국", "자산운용·ETF"), (r"Grayscale|그레이스케일", "미국", "자산운용·ETF"),
    (r"Franklin|프랭클린", "미국", "자산운용·ETF"), (r"21Shares", "스위스", "자산운용·ETF"), (r"WisdomTree|위즈덤트리", "미국", "자산운용·ETF"),
    (r"ProShares|Teucrium|REX[- ]Osprey|Volatility Shares", "미국", "자산운용·ETF"), (r"VanEck|반에크", "미국", "자산운용·ETF"),
    (r"BlackRock|블랙록", "미국", "자산운용·ETF"), (r"Evernorth|에버노스", "미국", "기업 재무"), (r"VivoPower|Trident|Webus|Wellgistics|Hyperscale", "", "기업 재무"),
    (r"SoFi|소파이", "미국", "카드·핀테크"), (r"Visa\b|비자\b", "미국", "카드·핀테크"), (r"Mastercard|마스터카드", "미국", "카드·핀테크"),
    (r"\bOCC\b|통화감독청", "미국", "중앙은행·정부"), (r"\bSEC\b|증권거래위원회", "미국", "중앙은행·정부"), (r"\bCFTC\b", "미국", "중앙은행·정부"),
    (r"\bFed\b|Federal Reserve|연준", "미국", "중앙은행·정부"), (r"\bFCA\b", "영국", "중앙은행·정부"), (r"\bMAS\b", "싱가포르", "중앙은행·정부"),
    (r"\bDFSA\b|\bVARA\b|\bFSRA\b", "아랍에미리트", "중앙은행·정부"), (r"\bMiCA\b|\bESMA\b", "EU·유럽", "중앙은행·정부"),
    (r"Royal Monetary Authority|Bhutan", "부탄", "중앙은행·정부"), (r"금융위|금감원", "한국", "중앙은행·정부"), (r"CLARITY Act|클래리티", "미국", "중앙은행·정부"),
]
COUNTRIES = [
    ("미국", r"\b(U\.S\.|US|USA|United States|America[n]?|Wall Street|New York|Texas|Washington)\b|미국|美|뉴욕|월가"),
    ("일본", r"\bJapan(ese)?\b|Tokyo|일본|日|도쿄|엔화"), ("한국", r"\b(South )?Korea[n]?\b|Seoul|한국|국내|서울|원화|韓"),
    ("영국", r"\b(UK|U\.K\.|Britain|British|England|London)\b|영국|英|런던"), ("EU·유럽", r"\b(EU|Europe(an)?|EEA|ECB)\b|유럽|EU"),
    ("아랍에미리트", r"\b(UAE|Dubai|Abu Dhabi|Emirates)\b|두바이|아랍에미리트|아부다비"), ("사우디", r"Saudi|사우디"),
    ("바레인", r"Bahrain|바레인"), ("카타르", r"Qatar|카타르"), ("싱가포르", r"Singapore|싱가포르"), ("홍콩", r"Hong Kong|홍콩"),
    ("중국", r"\bChin(a|ese)\b|Beijing|중국|中"), ("인도", r"\bIndia[n]?\b|인도(?!네시아)"), ("호주", r"Australia[n]?|호주"),
    ("브라질", r"Brazil(ian)?|브라질"), ("멕시코", r"Mexic(o|an)|멕시코"), ("콜롬비아", r"Colombia|콜롬비아"), ("아르헨티나", r"Argentin|아르헨티나"),
    ("태국", r"Thailand|\bThai\b|태국"), ("필리핀", r"Philippine|필리핀"), ("베트남", r"Vietnam|베트남"), ("인도네시아", r"Indonesia|인도네시아"),
    ("말레이시아", r"Malaysia|말레이시아"), ("스위스", r"Switzerland|Swiss|스위스"), ("독일", r"German(y)?|독일|獨"), ("프랑스", r"France|French|프랑스"),
    ("스페인", r"Spain|Spanish|스페인"), ("튀르키예", r"Turkey|Türkiye|Turkish|튀르키예|터키"), ("캐나다", r"Canad(a|ian)|캐나다"),
    ("러시아", r"Russia[n]?|러시아"), ("슬로바키아", r"Slovak|슬로바키아"), ("아프리카", r"Africa[n]?|Nigeria|Kenya|아프리카|나이지리아|케냐"),
    ("부탄", r"Bhutan|부탄"), ("몬테네그로", r"Montenegro|몬테네그로"), ("팔라우", r"Palau|팔라우"), ("룩셈부르크", r"Luxembourg|룩셈부르크"),
    ("아일랜드", r"Ireland|Irish|아일랜드"), ("이스라엘", r"Israel|이스라엘"), ("우크라이나", r"Ukrain|우크라이나"),
]
INSTS = [
    ("중앙은행·정부", r"central bank|CBDC|government|ministry|regulator|중앙은행|정부|당국|monetary authority"),
    ("은행", r"\bbank(s|ing)?\b|은행"),
    ("송금·결제사", r"remittance|cross-border payment|payment (provider|firm|company)|송금|해외결제|결제 업체"),
    ("자산운용·ETF", r"\bETFs?\b|\bETPs?\b|asset manager|운용사|상장지수"),
    ("거래소", r"\bexchange[s]?\b(?! rate)|거래소"),
    ("기업 재무", r"treasury (company|firm|stock|strategy)|corporate treasury|balance sheet|상장사.*(매입|보유)|재무 전략"),
    ("카드·핀테크", r"fintech|neobank|핀테크"),
]
# 방향이 있는 사건: 먼저 '유출/유입'의 주체(ETF·거래소)를 보고 판단
STREAK_END = re.compile(r"(los(e|es|ing|t)|end(s|ing|ed)?|snap(s|ped)?|break(s|ing)?).{0,30}inflow streak|inflow streak.{0,15}(end|snap|broke)|순유입 행진.{0,10}(멈|끝)", re.I)
SELL_RX = re.compile(r"(ETF|fund)s?.{0,40}outflow|outflow.{0,25}ETF|ETF(?:(?!거래소).){0,25}(자금 )?(순)?유출|ETF(?:(?!거래소).){0,15}(자금 )?(이탈|빠지)|exchange inflow|inflows? (to|into) exchanges?|거래소 (순)?유입|"
                     r"exodus|거래소 입금|입금 비중|\bsell(s|ing|-off)?\b|\bsold\b|dump|offload|profit[- ]taking|cash(es|ing)? out|exits? (entire )?stake|매도|차익 ?실현|처분|팔자|"
                     r"(escrow|token|XRP) unlock|락업 해제|에스크로 해제|unlocks? \d", re.I)
BUY_RX = re.compile(r"(ETF|fund)s?.{0,40}inflow(?! streak)|inflows?.{0,25}ETF|ETF(?:(?!거래소).){0,25}(순)?유입|exchange outflow|outflows? from exchanges?|거래소 (순)?유출|withdraw(n|als?) from exchanges?|leaves? exchanges?|left exchanges?|XRP withdrawn|거래소 출금|빠져나갔|(snap|end|break)s?.{0,25}outflow streak|"
                    r"accumulat|\bbuy(s|ing)?\b|\bbought\b|purchas|scoop|adds? \d|매집|매수|사들|사 모", re.I)
EVENTS = [
    ("도입·제휴", r"partner(s|ship)?|adds? XRP|lists? XRP|adopt|integrat|launch(es|ed)?|roll(s|ed)? out|deploy|selects|signs|teams up|goes live|도입|제휴|협력|출시|연동|채택|손잡"),
    ("시범·테스트", r"pilot|trial|sandbox|proof[- ]of[- ]concept|\bPoC\b|시범|실증"),
    ("인가·규제", r"licen[cs]e|approv|regulat|ruling|lawsuit|court|charter|bill\b|Act\b|인가(를| 획득| 취득| 받)|승인|라이선스|규제|소송|판결|법안"),
    ("ETF·상품", r"\bETFs?\b|\bETPs?\b|상장지수|futures|선물 상품"),
]
TOPICS = [
    ("RLUSD·스테이블코인", r"RLUSD|stablecoin|스테이블코인|리플달러"), ("토큰화·RWA", r"tokeniz|RWA|real[- ]world asset|토큰화|실물자산"),
    ("고래·온체인", r"whale|고래|on-?chain|온체인|active (accounts|addresses)|계정"), ("기술·보안", r"quantum|양자|upgrade|amendment|protocol|프로토콜|보안|zero-knowledge"),
    ("시세·전망", r"price (prediction|forecast|analysis|target|today)|prediction|forecast|could .{0,30}reach|worth by|\$\d[\d,.]*\s*(target|call)|ATH|"
                r"reach \$|millionaire|worth (by|in)|retire|could (double|recover|pass)|bottom|support|저점|지지[선대]?|바닥|목표가|\[시세\]|달러 (붕괴|지킬까|탈환|넘을까|갇혔|위험)|(가격|시세|목표가|달러).{0,12}전망|전망치|랠리|반등|폭락|급등|하락|상승|청산|징크스|예측"),
]
# '트리플'·'리플레이'·'ripple through(번지다)' 같은 딴 낱말은 뺀다
XRP_RX = re.compile(r"\bXRP\b|RLUSD|XRPL|엑스알피|(?-i:\b(?:Ripple|RIPPLE))(?! ?effects?\b| through\b| across\b)|(?<![가-힣])리플(?!레이|렛|리[가-힣 ])", re.I)


def classify(text):
    c, i = [], []
    for rx, ctry, inst in ENTITIES:
        if re.search(rx, text):  # 고유명사는 대소문자 구분
            if ctry and ctry not in c:
                c.append(ctry)
            if inst and inst not in i:
                i.append(inst)
    for name, rx in COUNTRIES:
        if name not in c and re.search(rx, text):
            c.append(name)
    for name, rx in INSTS:
        if name not in i and re.search(rx, text, re.I):
            i.append(name)
    e = [name for name, rx in EVENTS if re.search(rx, text, re.I)]
    s, b = bool(SELL_RX.search(text)), bool(BUY_RX.search(text))
    if STREAK_END.search(text):  # '순유입 행진이 끝났다'는 유출 쪽 소식
        s, b = True, False
    elif re.search(r"(snap|end|break)s?.{0,25}outflow streak", text, re.I):  # 순유출 행진이 끝남 = 유입 쪽
        s, b = False, True
    if b and not s:
        e.append("매집·매수")
    elif s and not b:
        e.append("매도·물량")
    elif s and b:  # 둘 다 나오면 앞부분(주어 쪽)에 먼저 나온 것을 따른다
        e.append("매집·매수" if BUY_RX.search(text).start() < SELL_RX.search(text).start() else "매도·물량")
    t = [name for name, rx in TOPICS if re.search(rx, text, re.I)]
    if "시세·전망" in t and any(x in e for x in ("도입·제휴", "시범·테스트", "인가·규제")):
        t.remove("시세·전망")  # 실제 사건이 있으면 시세 기사로 보지 않는다
    return c, i, e, t


# classify 가 보는 낱말 전부
CLASS_RX = [re.compile(r[0]) for r in ENTITIES] + [re.compile(rx) for _, rx in COUNTRIES] + [re.compile(rx, re.I) for _, rx in INSTS + EVENTS + TOPICS] \
    + [XRP_RX, BUY_RX, SELL_RX, STREAK_END]


def tags(text, table):
    return [name for name, rx in table if re.search(rx, text, re.I)]


def google(q, lang):
    hl = "hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "hl=en-US&gl=US&ceid=US:en"
    url = "https://news.google.com/rss/search?q=" + requests.utils.quote(q + " when:7d") + "&" + hl
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for e in feedparser.parse(r.content).entries[:40]:
        t = e.get("published_parsed")
        if not t:
            continue
        title = html.unescape(e.get("title", ""))
        src = ""
        m = re.search(r"\s+-\s+([^-]{2,40})$", title)
        if m:
            src, title = m.group(1).strip(), title[:m.start()].strip()
        out.append({"title": title, "url": e.get("link", ""), "source": src or "구글 뉴스",
                    "time": datetime.fromtimestamp(calendar.timegm(t), timezone.utc).isoformat()})
    return out


def collect_news(old_items, missing=None):
    """missing: 검색이 막히면 '뉴스 검색 N곳 중 M곳'을 적어 화면에 보이게 한다 (못 받은 것을 '새 기사 없음'으로 보이지 않게)"""
    items = {i["id"]: i for i in tgkeep.keep(old_items)}  # 수집 목록에서 뺀 텔레그램 채널의 글은 남기지 않아요
    got, fails = 0, 0
    for q in Q_EN:
        try:
            rows = google(q, "en")
        except Exception as e:  # noqa: BLE001
            fails += 1
            print("뉴스 실패", q, e)
            continue
        for r in rows:
            r["q"] = q
            got += add_item(items, r)
        time.sleep(1.5)
    for q in Q_KO:
        try:
            rows = google(q, "ko")
        except Exception as e:  # noqa: BLE001
            fails += 1
            print("뉴스 실패", q, e)
            continue
        for r in rows:
            r["q"] = q
            got += add_item(items, r)
        time.sleep(1.5)
    # 보드가 이미 모으는 코인 뉴스 중 XRP·리플 기사
    try:
        news = json.loads((ROOT / "docs" / "news.json").read_text(encoding="utf-8")).get("items", [])
        for n in tgkeep.keep(news):
            if XRP_RX.search(n["title"]):
                got += add_item(items, {"title": n["title"], "url": n.get("url", ""), "source": n.get("source", ""),
                                        "time": n["time"], "summary": n.get("summary", ""), "kw": n.get("kw")})
    except Exception:
        pass
    print("뉴스 새로", got, "실패 검색", fails)
    if fails * 3 >= len(Q_EN) + len(Q_KO) and missing is not None:  # 한두 개는 다음 수집(지난 7일치를 다시 찾음)에서 메워짐
        missing.append(f"뉴스 검색 {len(Q_EN) + len(Q_KO)}개 중 {fails}개")
    cut = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    return reclassify(sorted((i for i in items.values() if i["time"] >= cut), key=lambda i: i["time"], reverse=True)[:6000])


def add_item(items, r):
    title = re.sub(r"\s+", " ", r["title"]).strip()
    if not title or tgkeep.gone(r.get("source")) or not XRP_RX.search(excerpt.text(r | {"title": title})):
        return 0
    key = re.sub(r"[^0-9a-z가-힣]", "", title.lower())[:60]
    iid = hashlib.md5(key.encode()).hexdigest()[:14]
    if iid in items:
        return 0
    items[iid] = {"id": iid, "title": title, "url": r.get("url", ""), "source": r.get("source", ""), "time": r["time"],
                  "sum": r.get("summary") or "", **({"kw": r["kw"]} if r.get("kw") else {})}
    return 1


def reclassify(items):
    """규칙이 바뀌어도 예전 기사까지 같은 기준이 되도록 매번 다시 분류 (지금 규칙으로 XRP 기사가 아닌 것은 뺌)"""
    full = lambda it: excerpt.text({"title": it["title"], "summary": it.get("sum"), "kw": it.get("kw")})  # noqa: E731
    items = [it for it in items if XRP_RX.search(full(it))]
    for it in items:
        it["c"], it["i"], it["e"], it["t"] = classify(full(it))
        if len(it.get("sum") or "") > excerpt.LIMIT:  # 남의 글은 짧은 앞부분과 분류 낱말만 남겨요 (2026-12-24)
            s = excerpt.clip(it["sum"], it["title"])
            kw = excerpt.words(it["sum"], it["title"] + " " + s, CLASS_RX)
            it["sum"], it["kw"] = s, list(dict.fromkeys(kw + (it.get("kw") or [])))
    return xrpmore.group_news(items)


# ---------------- XRP 원장 ----------------
def rpc(method, params, tries=3):
    for k in range(tries):
        url = RPC[k % len(RPC)]
        try:
            r = requests.post(url, json={"method": method, "params": [params]}, headers=UA, timeout=25)
            j = r.json().get("result", {})
            if j.get("error") in ("actNotFound", "lgrNotFound"):
                return j
            if j.get("status") == "success":
                return j
        except Exception:
            pass
        time.sleep(1 + k)
    return None


def balance(acct, ledger="validated"):
    j = rpc("account_info", {"account": acct, "ledger_index": ledger})
    if not j:
        return None
    if j.get("error") == "actNotFound":
        return 0.0
    try:
        return int(j["account_data"]["Balance"]) / 1e6
    except Exception:
        return None


def escrow_total(acct):
    rows = xrpmore.escrows(rpc, acct)
    return None if rows is None else sum(v for _, v in rows)


def ledger_close(seq):
    j = rpc("ledger", {"ledger_index": seq})
    try:
        return j["ledger"]["close_time"] + RIPPLE_EPOCH
    except Exception:
        return None


def ledger_for(ts, cur_seq, cur_ts, rate):
    seq = int(cur_seq - (cur_ts - ts) / rate)
    for _ in range(3):  # 실제 마감 시각으로 두 번쯤 보정
        t = ledger_close(seq)
        if not t:
            break
        diff = ts - t
        if abs(diff) < 3600:
            break
        seq += int(diff / rate)
    return seq


def accounts():
    j = requests.get("https://api.xrpscan.com/api/v1/names/well-known", headers=UA, timeout=40).json()
    ex, rip = defaultdict(list), []
    for x in j:
        n = SAME.get(x["name"], x["name"])
        if n == "Ripple":
            rip.append(x["account"])
        elif re.match(EXCHANGES, n):
            ex[n].append(x["account"])
    return ex, rip


def chain(old):
    """오늘(한국 날짜) 잔고를 한 번 기록. 처음이면 큰 지갑의 지난 1년을 1주 간격으로 채운다."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    days = old.get("days", {})
    if today in days and "--force" not in sys.argv:
        print("오늘 원장 기록 있음")
        return old
    ex, rip = accounts()
    flat = [(n, a) for n, lst in ex.items() for a in lst]
    # 비교용 큰 지갑의 이름을 기억해 둔다: 공개 목록에서 이름이 빠져도 계속 재서, 물량이 빠져나간 것처럼 보이지 않게
    names = old.setdefault("big_name", {})
    now_name = {**{a: n for n, a in flat}, **{a: "__ripple__" for a in rip}}
    names.update({a: now_name[a] for a in old.get("big") or [] if a in now_name})
    for a, n in names.items():
        if a not in now_name:
            print("목록에서 빠진 큰 지갑", n, a)
            rip.append(a) if n == "__ripple__" else flat.append((n, a))
    print("거래소 지갑", len(flat), "곳", len(ex), "리플 지갑", len(rip))
    with ThreadPoolExecutor(6) as pool:
        bals = list(pool.map(lambda na: balance(na[1]), flat))
        rbals = list(pool.map(balance, rip))
    if sum(1 for b in bals if b is None) > len(bals) * 0.3:
        print("잔고 조회 실패가 많아 오늘은 기록하지 않습니다")
        return old
    # 큰 지갑은 하나만 못 읽어도 0 으로 세면 '빠져나감'으로 보인다 → 한 번 더 읽고, 그래도 안 되면 다음 수집에서 다시
    big0 = set(old.get("big") or [])
    bals = [balance(a) if b is None else b for (n, a), b in zip(flat, bals)]
    rbals = [balance(a) if b is None else b for a, b in zip(rip, rbals)]
    lost = [a for a, b in [*zip((a for _, a in flat), bals), *zip(rip, rbals)] if b is None and (a in big0 or not big0)]
    if lost:
        print("큰 지갑", len(lost), "곳을 못 읽어 오늘 기록을 다음 수집으로 미룹니다")
        raise RuntimeError("큰 지갑 잔고 조회 실패")
    fail = sum(1 for b in [*bals, *rbals] if b is None)
    per = Counter()
    for (n, a), b in zip(flat, bals):
        per[n] += b or 0
    with ThreadPoolExecutor(6) as pool:
        parts = list(pool.map(escrow_total, rip))
    esc = None if any(x is None for x in parts) else round(sum(parts))
    # 1년 비교용 고정 묶음: 처음 기록한 날 잔고가 큰 지갑들 (거래소 200만 XRP 이상, 리플 100만 이상)
    if not old.get("big"):
        old["big"] = [a for (n, a), b in zip(flat, bals) if (b or 0) >= 2_000_000] + [a for a, b in zip(rip, rbals) if (b or 0) >= 1_000_000]
    bigset = set(old["big"])
    exb = Counter()
    for (n, a), b in zip(flat, bals):
        if a in bigset:
            exb[n] += b or 0
    days[today] = {"ex": {k: round(v) for k, v in per.items()}, "ripple": round(sum(b or 0 for b in rbals)), "escrow": esc,
                   "exb": {k: round(v) for k, v in exb.items()}, "rb": round(sum(b or 0 for a, b in zip(rip, rbals) if a in bigset)),
                   "n": len(flat), **({"fail": fail} if fail else {})}
    print("오늘", today, "거래소 합계", round(sum(per.values())), "큰 지갑", round(sum(exb.values())), "리플", days[today]["ripple"], "에스크로", esc)

    if not old.get("backfilled"):
        name = {a: n for n, a in flat}
        big = [(name.get(a, "__ripple__"), a) for a in old["big"]]
        print("지난 1년 채우기: 큰 지갑", len(big))
        info = rpc("ledger", {"ledger_index": "validated"})
        cur_seq, cur_ts = int(info["ledger"]["ledger_index"]), info["ledger"]["close_time"] + RIPPLE_EPOCH
        past = ledger_close(cur_seq - 1_000_000)
        rate = (cur_ts - past) / 1_000_000 if past else 3.9
        now = datetime.now(KST)
        for w in range(1, 53):
            d = (now - timedelta(days=7 * w)).strftime("%Y-%m-%d")
            if d in days:
                continue
            ts = (now - timedelta(days=7 * w)).replace(hour=23, minute=59).timestamp()
            seq = ledger_for(ts, cur_seq, cur_ts, rate)
            with ThreadPoolExecutor(6) as pool:
                bs = list(pool.map(lambda na: balance(na[1], seq), big))
            if sum(1 for b in bs if b is None) > len(bs) * 0.3:
                print("과거 조회 실패", d)
                continue
            pe, rp = Counter(), 0.0
            for (n, a), b in zip(big, bs):
                if n == "__ripple__":
                    rp += b or 0
                else:
                    pe[n] += b or 0
            days[d] = {"exb": {k: round(v) for k, v in pe.items()}, "rb": round(rp)}
            print("  ", d, "큰 지갑 거래소", round(sum(pe.values())))
        old["backfilled"] = today
    keep = sorted(days)[-KEEP_DAYS:]
    old["days"] = {d: days[d] for d in keep}
    return old


def more(cache, old, chain_ok):
    """보완 자료. 원장에서 읽는 것은 하루 한 번, 지난 기록은 처음 몇 번에 나눠 채운다."""
    rip, memo = (lambda: memo.setdefault("rip", accounts()[1])), {}

    def pool_map(fn, xs):
        with ThreadPoolExecutor(6) as pool:
            return list(pool.map(fn, xs))

    miss = [] if chain_ok else ["supply", "unlock", "rlusd"]
    try:
        miss = xrpmore.ledger_daily(cache, rpc, rip, pool_map)
        if len(miss) < 3 and cache.get("days") and not cache["more"].get("backfilled"):
            info = rpc("ledger", {"ledger_index": "validated"})
            seq, ts = int(info["ledger"]["ledger_index"]), info["ledger"]["close_time"] + RIPPLE_EPOCH
            past = ledger_close(seq - 1_000_000)
            rate = (ts - past) / 1_000_000 if past else 3.9
            xrpmore.backfill(cache, rpc, rip, lambda t: ledger_for(t, seq, ts, rate), pool_map)
    except Exception as e:  # noqa: BLE001
        print("[실패] 원장 보완", e)
        have = cache.get("more") or {}
        miss = [k for k, v in (("supply", have.get("coins")), ("unlock", have.get("unlock")), ("rlusd", have.get("rlusd"))) if not v] or miss
    return xrpmore.build(cache, old.get("more") or {}, ROOT / "docs" / "crypto.json", miss)


# ---------------- 시세 ----------------
def market():
    end = int(time.time())
    usd = {}
    for k in range(2):  # 코인베이스: 한 번에 300일
        e = end - k * 300 * 86400
        s = e - 300 * 86400
        url = f"https://api.exchange.coinbase.com/products/XRP-USD/candles?granularity=86400&start={s}&end={e}"
        for row in requests.get(url, headers=UA, timeout=20).json():
            t, lo, hi, op, cl, vol = row
            usd[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")] = (op, hi, lo, cl, vol)

    def upbit(mk):
        out, to = {}, None
        for _ in range(3):
            url = f"https://api.upbit.com/v1/candles/days?market={mk}&count=200" + (f"&to={to}" if to else "")
            rows = requests.get(url, headers=UA, timeout=20).json()
            if not rows:
                break
            for r in rows:
                out[r["candle_date_time_utc"][:10]] = (r["trade_price"], r["candle_acc_trade_price"])
            to = rows[-1]["candle_date_time_utc"].replace("T", " ")
            time.sleep(0.3)
        return out

    krw, usdt = upbit("KRW-XRP"), upbit("KRW-USDT")
    rows, obv, mfv, vols = [], 0.0, [], []
    for d in sorted(usd):
        op, hi, lo, cl, vol = usd[d]
        if rows:
            prev = rows[-1][1]
            obv += vol if cl > prev else -vol if cl < prev else 0
        mf = ((cl - lo) - (hi - cl)) / (hi - lo) * vol if hi > lo else 0
        mfv.append(mf)
        vols.append(vol)
        cmf = sum(mfv[-20:]) / sum(vols[-20:]) if sum(vols[-20:]) else 0
        k = krw.get(d)
        fx = usdt.get(d)
        prem = round((k[0] / (cl * fx[0]) - 1) * 100, 2) if k and fx and cl else None
        rows.append([d, round(cl, 4), round(vol), round(obv), round(cmf, 3), k[0] if k else None, round(k[1] / 1e8) if k else None, prem])
    return rows[-KEEP_DAYS:]


def etf():
    """미국 XRP 현물 ETF 자금 흐름 — XRP Insights(xrp-insights.com) 공개 CSV/JSON, 출처 표시 조건으로 무료"""
    def rows(name):
        j = requests.get(f"https://xrp-insights.com/data/{name}.json", headers=UA, timeout=30).json()
        if isinstance(j, dict):
            for k in ("rows", "data", "items", "records"):
                if isinstance(j.get(k), list):
                    return j[k]
            lists = [v for v in j.values() if isinstance(v, list)]
            return lists[0] if lists else []
        return j
    num = lambda v: float(v) if v not in (None, "") else None  # noqa: E731
    tot = rows("xrp-etf-totals")
    print("ETF 합계 예시", tot[-1] if tot else None)
    totals = [[r["date"], num(r.get("total_xrp_holdings")), num(r.get("total_aum_usd")), num(r.get("net_flow_xrp")),
               num(r.get("net_flow_usd")), r.get("funds_reporting"), r.get("row_status")] for r in tot if r.get("date")]
    fl = rows("xrp-etf-flows")
    print("ETF 펀드 예시", fl[-1] if fl else None)
    funds = defaultdict(list)
    for r in fl:
        if r.get("date") and r.get("ticker"):
            funds[r["ticker"]].append([r["date"], num(r.get("xrp_holdings")), num(r.get("flow_usd")), num(r.get("xrp_flow")),
                                       num(r.get("aum_usd")), r.get("flow_status"), r.get("issuer")])
    totals.sort()
    return {"totals": totals[-KEEP_DAYS:], "funds": {k: sorted(v)[-KEEP_DAYS:] for k, v in funds.items()},
            "source": "XRP Insights (xrp-insights.com)"}


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out, missing, at = {"updated": now}, [], dict(old.get("at") or {})  # at: 묶음마다 마지막으로 받은 시각
    try:
        out["news"] = collect_news(old.get("news", []), missing)
        if not missing:
            at["news"] = now
    except Exception as e:  # noqa: BLE001
        print("[실패] 뉴스", e)
        missing.append("뉴스")
        out["news"] = old.get("news", [])
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    except Exception as e:  # noqa: BLE001
        print("[실패] 원장 기록 파일", e)
        cache = None
    ok = False
    if cache is not None:
        try:
            chain(cache)
            ok = True
            at["chain"] = now
        except Exception as e:  # noqa: BLE001
            print("[실패] 원장", e)
        extra = more(cache, old, ok)
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        out["chain"] = {"days": cache.get("days", {}), "backfilled": cache.get("backfilled"), "big": len(cache.get("big", []))}
        out["more"] = extra
        missing += extra["missing"]
    else:
        out["chain"], out["more"] = old.get("chain", {}), old.get("more", {})
    today = datetime.now(KST).strftime("%Y-%m-%d")
    if not ok or today not in out["chain"].get("days", {}):
        missing.append("거래소·리플 지갑 잔고(오늘)")
    try:
        out["market"] = market()
        at["market"] = now
        print("시세", len(out["market"]), out["market"][-1])
    except Exception as e:  # noqa: BLE001
        print("[실패] 시세", e)
        missing.append("시세")
        out["market"] = old.get("market", [])
    try:
        out["etf"] = etf()
        at["etf"] = now
        print("ETF", len(out["etf"]["totals"]), "일", list(out["etf"]["funds"]))
    except Exception as e:  # noqa: BLE001
        print("[실패] ETF", e)
        missing.append("현물 ETF")
        out["etf"] = old.get("etf", {})
    out["kr_ex"] = sorted(KR_EX)
    out["at"], out["missing"] = at, missing
    if missing:
        print("이번에 못 받은 것:", ", ".join(missing))
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", round(OUT.stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
