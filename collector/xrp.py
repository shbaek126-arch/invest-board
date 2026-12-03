"""XRP 추적 -> docs/xrp.json

세 가지를 날마다 쌓아 1년까지 보관한다.
1) 뉴스 (기사 기반): XRP·리플 도입 기사를 모아 나라·금융권 종류·사건 종류로 분류
2) XRP 원장 (온체인): 이름이 공개된 거래소 지갑 잔고 합계, 리플사 지갑 잔고·에스크로
   - 거래소 잔고가 줄면 개인 지갑으로 빠져나간 것(매집 쪽), 늘면 팔려고 거래소로 들어온 것(매도 쪽)으로 본다
   - 계정 이름: XRPSCAN 공개 목록, 잔고: XRP Ledger 공개 서버(s1.ripple.com, 전체 기록)
   - 처음 한 번은 큰 지갑의 지난 1년치를 1주 간격으로 거꾸로 채운다
3) 시세 (거래소 공개 API): 코인베이스 XRP-USD, 업비트 KRW-XRP·KRW-USDT 일봉
   - OBV·CMF(가격·거래량으로 본 매집/분산 지표), 김치 프리미엄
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

COUNTRIES = [
    ("미국", r"\b(U\.?S\.?|United States|America|SEC|Wall Street|New York|Texas)\b|미국|뉴욕"),
    ("일본", r"\bJapan|Japanese|SBI\b|Tokyo|일본|도쿄"), ("한국", r"\bKorea|Korean|Seoul|Upbit|Bithumb|한국|국내|서울|업비트|빗썸"),
    ("영국", r"\b(UK|U\.K\.|Britain|British|England|London|FCA)\b|영국|런던"), ("EU·유럽", r"\b(EU|Europe|European|MiCA|ECB)\b|유럽"),
    ("아랍에미리트", r"\b(UAE|Dubai|Abu Dhabi|Emirates|DFSA|VARA)\b|두바이|아랍에미리트|UAE"), ("사우디", r"Saudi|사우디"),
    ("바레인", r"Bahrain|바레인"), ("카타르", r"Qatar|카타르"), ("싱가포르", r"Singapore|MAS\b|싱가포르"), ("홍콩", r"Hong Kong|홍콩"),
    ("중국", r"\bChina|Chinese|Beijing|중국"), ("인도", r"\bIndia|Indian|인도"), ("호주", r"Australia|호주"),
    ("브라질", r"Brazil|브라질"), ("멕시코", r"Mexico|Mexican|멕시코"), ("콜롬비아", r"Colombia|콜롬비아"), ("아르헨티나", r"Argentin|아르헨티나"),
    ("태국", r"Thailand|Thai\b|태국"), ("필리핀", r"Philippine|필리핀"), ("베트남", r"Vietnam|베트남"), ("인도네시아", r"Indonesia|인도네시아"),
    ("말레이시아", r"Malaysia|말레이시아"), ("스위스", r"Switzerland|Swiss|스위스"), ("독일", r"German|독일"), ("프랑스", r"France|French|프랑스"),
    ("스페인", r"Spain|Spanish|Santander|스페인"), ("튀르키예", r"Turkey|Türkiye|Turkish|튀르키예|터키"), ("캐나다", r"Canada|Canadian|캐나다"),
    ("아프리카", r"Africa|Nigeria|Kenya|아프리카|나이지리아|케냐"), ("부탄", r"Bhutan|부탄"), ("몬테네그로", r"Montenegro|몬테네그로"),
    ("팔라우", r"Palau|팔라우"), ("조지아", r"Georgia\b|조지아"), ("룩셈부르크", r"Luxembourg|룩셈부르크"), ("아일랜드", r"Ireland|Irish|아일랜드"),
]
INSTS = [
    ("중앙은행·정부", r"central bank|CBDC|government|ministry|regulator|중앙은행|정부|당국|금융위|금감원|monetary authority"),
    ("은행", r"\bbank|banking|Santander|SBI|BBVA|HSBC|Standard Chartered|BNY|Société Générale|은행"),
    ("송금·결제사", r"remittance|cross-border payment|payment provider|payments firm|Tranglo|MoneyGram|Western Union|Wise\b|송금|해외결제|결제사"),
    ("자산운용·ETF", r"\bETF|ETP|asset manager|Grayscale|Bitwise|WisdomTree|Franklin|21Shares|Canary|ProShares|BlackRock|Vanguard|운용사|상장지수"),
    ("거래소", r"exchange|Coinbase|Binance|Kraken|Upbit|Bithumb|Robinhood|Bitstamp|거래소"),
    ("기업 재무", r"treasury|corporate reserve|balance sheet|listed company|Nasdaq-listed|상장사|재무"),
    ("카드·핀테크", r"Visa|Mastercard|fintech|neobank|card|핀테크|카드"),
]
EVENTS = [
    ("도입·제휴", r"partner|partnership|adopt|integrat|launch|rollout|deploy|selects|joins|signs|teams up|도입|제휴|협력|출시|연동|채택"),
    ("시범·테스트", r"pilot|trial|test|sandbox|proof of concept|PoC|시범|테스트|실증"),
    ("인가·규제", r"licen[cs]e|approv|regulat|ruling|lawsuit|SEC|court|charter|인가|승인|라이선스|규제|소송|판결"),
    ("ETF·상품", r"\bETF|ETP|fund|futures|options|상장지수|펀드|선물"),
    ("매집·매수", r"accumulat|buy|bought|purchase|inflow|withdraw.* from exchange|outflow from exchange|whales? (buy|add|scoop)|매집|매수|순유입|사들"),
    ("매도·물량", r"\bsell|sold|dump|offload|unlock|escrow release|inflows? to exchange|deposit.* to exchange|whales? (sell|move|dump)|매도|처분|물량|언락|에스크로 해제"),
]
XRP_RX = re.compile(r"\bXRP\b|Ripple|RLUSD|XRPL|리플", re.I)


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


def collect_news(old_items):
    items = {i["id"]: i for i in old_items}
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
        for n in news:
            if XRP_RX.search(n["title"]):
                got += add_item(items, {"title": n["title"], "url": n.get("url", ""), "source": n.get("source", ""),
                                        "time": n["time"], "summary": n.get("summary", "")})
    except Exception:
        pass
    print("뉴스 새로", got, "실패 검색", fails)
    cut = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    return sorted((i for i in items.values() if i["time"] >= cut), key=lambda i: i["time"], reverse=True)[:6000]


def add_item(items, r):
    title = re.sub(r"\s+", " ", r["title"]).strip()
    if not title or not XRP_RX.search(title + " " + r.get("summary", "")):
        return 0
    key = re.sub(r"[^0-9a-z가-힣]", "", title.lower())[:60]
    iid = hashlib.md5(key.encode()).hexdigest()[:14]
    if iid in items:
        return 0
    text = title + " " + r.get("summary", "")
    items[iid] = {"id": iid, "title": title, "url": r.get("url", ""), "source": r.get("source", ""), "time": r["time"],
                  "c": tags(text, COUNTRIES), "i": tags(text, INSTS), "e": tags(text, EVENTS)}
    return 1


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
    total, marker = 0.0, None
    for _ in range(20):
        p = {"account": acct, "type": "escrow", "limit": 400, "ledger_index": "validated"}
        if marker:
            p["marker"] = marker
        j = rpc("account_objects", p)
        if not j or j.get("error"):
            break
        total += sum(int(o.get("Amount", 0)) for o in j.get("account_objects", []) if isinstance(o.get("Amount"), str)) / 1e6
        marker = j.get("marker")
        if not marker:
            break
    return total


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
    print("거래소 지갑", len(flat), "곳", len(ex), "리플 지갑", len(rip))
    with ThreadPoolExecutor(6) as pool:
        bals = list(pool.map(lambda na: balance(na[1]), flat))
        rbals = list(pool.map(balance, rip))
    if sum(1 for b in bals if b is None) > len(bals) * 0.3:
        print("잔고 조회 실패가 많아 오늘은 기록하지 않습니다")
        return old
    per = Counter()
    for (n, a), b in zip(flat, bals):
        per[n] += b or 0
    with ThreadPoolExecutor(6) as pool:
        esc = sum(pool.map(escrow_total, rip))
    # 1년 비교용 고정 묶음: 처음 기록한 날 잔고가 큰 지갑들 (거래소 200만 XRP 이상, 리플 100만 이상)
    if not old.get("big"):
        old["big"] = [a for (n, a), b in zip(flat, bals) if (b or 0) >= 2_000_000] + [a for a, b in zip(rip, rbals) if (b or 0) >= 1_000_000]
    bigset = set(old["big"])
    exb = Counter()
    for (n, a), b in zip(flat, bals):
        if a in bigset:
            exb[n] += b or 0
    days[today] = {"ex": {k: round(v) for k, v in per.items()}, "ripple": round(sum(b or 0 for b in rbals)), "escrow": round(esc),
                   "exb": {k: round(v) for k, v in exb.items()}, "rb": round(sum(b or 0 for a, b in zip(rip, rbals) if a in bigset)),
                   "n": len(flat)}
    print("오늘", today, "거래소 합계", round(sum(per.values())), "큰 지갑", round(sum(exb.values())), "리플", days[today]["ripple"], "에스크로", round(esc))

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


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        out["news"] = collect_news(old.get("news", []))
    except Exception as e:  # noqa: BLE001
        print("[실패] 뉴스", e)
        out["news"] = old.get("news", [])
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
        cache = chain(cache)
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        out["chain"] = {"days": cache.get("days", {}), "backfilled": cache.get("backfilled"), "big": len(cache.get("big", []))}
    except Exception as e:  # noqa: BLE001
        print("[실패] 원장", e)
        out["chain"] = old.get("chain", {})
    try:
        out["market"] = market()
        print("시세", len(out["market"]), out["market"][-1])
    except Exception as e:  # noqa: BLE001
        print("[실패] 시세", e)
        out["market"] = old.get("market", [])
    out["kr_ex"] = sorted(KR_EX)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", round(OUT.stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
