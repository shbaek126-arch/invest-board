"""보유 종목 감시 -> docs/watch.json (무료, AI 없음)

감시 목록은 docs/watch_list.json (current = 지금 감시, past = 지난 종목).
종목마다
- 시세: 네이버 증권 일봉(국내·미국), 코인베이스 일봉(XRP). 비교 지수: 코스피/코스닥, 나스닥, 비트코인
- 추세: 5·20·60·120일 이동평균, 기울기, RSI, 52주 고저 -> 단기·중기·장기 판정
- 급등·급락: 평소 움직임보다 크게 오르내린 날을 찾고, 그날 앞뒤 뉴스·공시·시장·수급으로 이유를 추정
- 뉴스: 구글 뉴스 검색(한·영) + 네이버 종목 뉴스(국내) + XRP 추적 뉴스(XRP) -> 호재·악재 낱말 규칙으로 분류
- 공시: DART(국내, 키 없음) / SEC EDGAR(미국)
- 수급: 외국인·기관·개인(국내, 네이버), ETF·거래소 흐름(XRP, xrp.json)
- 증권사 리포트: docs/research.json
- 바이오·제약 전문 언론사 기사: docs/bio_news.json (biopress.py, 종목 이름이 나오는 기사만)
- 감시 신호: 추세 전환, 이동평균 돌파·이탈, 신고가·신저가, 거래량 급증, 악재 공시, 연속 매도 등
"""
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from ttsnorm import speak  # noqa: E402
import voice  # noqa: E402
import amend  # noqa: E402  (공시 정정 묶음·다중 정정 경고, 2026-12-21)
import calendar
import hashlib
import html
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import krclose
import techins
import feedparser
import requests

import excerpt
import tgkeep

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
OUT = D / "watch.json"
CACHE = ROOT / "data" / "watch_cache.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
UA = {"User-Agent": "Mozilla/5.0 (compatible; invest-board/1.0)"}
SEC = {"User-Agent": "InvestBoard research bot admin@investboard-bot.org"}
DART = {"User-Agent": "Mozilla/5.0", "Referer": "https://dart.fss.or.kr/dsab007/main.do"}
KEEP = 400
DISC_SHOW = 40  # 화면에 보내는 최근 공시 수. 그보다 앞선 정정은 amend_out(조회 기간 외 정정)으로 알려요

# ---------------- 호재·악재 낱말 ----------------
GOOD = [
    ("기술이전·계약", r"기술\s?이전|라이선스\s?(아웃|계약)|L/O|공급\s?계약|판매\s?계약|계약\s?(체결|따내|수주)|수주|license (deal|agreement)|licensing|contract|award(ed|s)?|\border(s)? (from|for|worth)|supply (deal|agreement)|signs?\b|secures?\b|wins?\b"),
    ("허가·승인", r"허가|승인|인증 (획득|취득)|지정 (획득|받)|approv|clearance|authoriz|designation|granted"),
    ("임상 성과", r"임상.{0,8}(성공|통과|충족|긍정|개시|진입|돌입|순항)|톱라인|유효성 입증|topline|met (its )?primary|positive (data|results|topline)|phase \d.{0,20}(success|positive)"),
    ("실적 개선", r"흑자\s?전환|사상\s?최대|최대\s?실적|어닝\s?서프라이즈|실적\s?(개선|호조|급증)|매출\s?(급증|증가|성장)|beats?\b|record (revenue|sales|quarter)|raises? (guidance|outlook)|profit(able|ability)? (rise|jump|grow)"),
    ("목표가 상향·추천", r"목표\s?(주가|가)\s?(상향|올려|높여)|투자\s?의견\s?(상향|매수)|매수\s?추천|커버리지 개시|upgrade[sd]?|price target (raised|hike)|raises? (price )?target|outperform|overweight|buy rating"),
    ("주주 환원·내부자 매수", r"자사주.{0,20}(매입|취득|소각)|(CEO|CFO|임원|대표|회장|insider|director)s?.{0,30}(buys?|bought|purchas|매입|매수|사들)|무상\s?증자|배당\s?(확대|증가)|buyback|repurchase|dividend (hike|increase)"),
    ("성장·확장", r"수상|수출의 탑|특허.{0,15}(방어|뒤집|인정)|제네릭.{0,6}(차단|봉쇄)|마일스톤|특허\s?(등록|취득|획득)|증설|진출|확대|선정|편입|협력|제휴|파트너십|MOU|partnership|collaborat|expan|milestone|patent|grant|loan (guarantee|approval)|DOE"),
    ("매수세·강세", r"순매수|러브콜|사들|매집|신고가|급등|강세|상한가|반등|돌파|ETF.{0,10}(유입|승인)|inflow|surge|soar|jump|rall(y|ies)|rebound|all[- ]time high|accumulat"),
]
BAD = [
    ("증자·희석", r"유상\s?증자|전환\s?사채|\bCB\b|신주인수권|\bBW\b|교환\s?사채|주식\s?발행|증권\s?발행|오버행|보호\s?예수 해제|락업 해제|블록딜|offering|dilut|convertible|at-the-market|ATM program|shelf registration|share sale|reverse split|unlock"),
    ("임상·허가 차질", r"임상.{0,8}(실패|중단|지연|미충족|보류|철회)|허가.{0,4}(거절|반려|불발|지연)|보완\s?요구|\bCRL\b|complete response letter|withdr[ae]w\w*.{0,60}(application|filing|submission|MAA|BLA|NDA)|puts? (the )?brakes? on|(신청|허가)\s?(자진\s?)?취하|자진\s?취하|fail(s|ed|ure)? to meet|halt(s|ed)? (trial|study)|clinical hold|reject"),
    ("실적 부진", r"적자\s?(전환|확대|지속)|어닝\s?쇼크|실적\s?(부진|악화|감소)|매출\s?(감소|급감)|영업\s?손실|손실\s?확대|miss(es|ed)? (estimates|expectations)|\bmiss(es|ed)?\b|loss(es)? widen|cuts? (guidance|outlook)|going concern|impairment"),
    ("목표가 하향", r"목표\s?(주가|가)\s?(하향|낮춰|내려)|투자\s?의견\s?(하향|매도|중립)|downgrade[sd]?|price target (cut|lowered)|cuts? (price )?target|underperform|sell rating"),
    ("소송·규제·사고", r"소송|피소|횡령|배임|압수수색|검찰|기소|과징금|제재|불성실\s?공시|관리\s?종목|거래\s?정지|상장\s?폐지|감사의견|해킹|lawsuit|sued|probe|investigation|SEC (charges|sues|lawsuit)|subpoena|fraud|delist|bankrupt|default|hack|exploit|recall|warning letter"),
    ("매도세·약세", r"순매도|대량\s?매도|매도\s?폭탄|차익\s?실현|신저가|급락|폭락|약세|하한가|투매|이탈|ETF.{0,10}유출|outflow|plunge|tumble|slump|sink|crash|sell-?off|dump|tank|slide"),
    ("불확실성", r"붕괴|제동|발목|우려|리스크|경고|불확실|취소|해지|철회|무산|연기|지연|layoff|warns?\b|cancel|terminat|delay|uncertain|concern"),
]
GOOD_RX = [(n, re.compile(r, re.I)) for n, r in GOOD]
BAD_RX = [(n, re.compile(r, re.I)) for n, r in BAD]


def sentiment(text):
    # "분류|기사에서 찾은 낱말" 모양으로 남겨, 화면에서 왜 호재·악재인지 보여 준다
    g = [n + "|" + m.group(0).strip()[:20] for n, rx in GOOD_RX for m in [rx.search(text)] if m]
    b = [n + "|" + m.group(0).strip()[:20] for n, rx in BAD_RX for m in [rx.search(text)] if m]
    # 결과를 직접 말하는 낱말(실패·급락 등)이 '임상' 같은 중립 낱말보다 세다
    s = len(g) - len(b)
    if re.search(r"(실패|중단|폭락|급락|하한가|상장\s?폐지|bankrupt|plunge|crash)", text, re.I):
        s -= 1
    if re.search(r"(승인|허가 획득|기술\s?이전|상한가|급등|approved|surge|soar)", text, re.I):
        s += 1
    return (1 if s > 0 else -1 if s < 0 else 0), g, b


# ---------------- 문맥 판별 (2026-12-04) ----------------
# 1) 제목을 절(쉼표·대시·'하지만'·as/while 등)로 나눠, 감시 종목 이름이 들어 있는 절만 본다
#    -> "비트코인 ETF 유출 속 XRP 유입" 같은 기사에서 다른 자산의 악재를 섞지 않는다
# 2) 악재 낱말 옆에 '대응·대비·강화·해소' 같은 말이 있으면 그 악재 낱말은 뺀다 (위협에 대비 = 악재 아님)
#    호재 낱말 옆에 '불발·무산·철회·실패' 같은 말이 있으면 그 호재 낱말은 뺀다 (승인 불발 = 호재 아님)
# 3) 제목에 종목 이름이 아예 없으면 subj=0 (간접 기사): 화면에 '간접'으로 표시하고 호재·악재 개수에서 뺀다
# 4) 호재·악재 낱말이 함께 남으면 mix=1: 보이토스(LLM)가 매일 우선 읽어 판단한다 (docs/news_why.json)
CLAUSE = re.compile(r"\s*(?:[,;|·…]|\s[-–—]\s|:\s|\.\.\.|(?<=[가-힣])(?:지만|으나|는데|면서|하며)\s|\b(?:as|while|but|after|amid|despite|vs\.?)\b)\s*", re.I)
MITIGATE = re.compile(r"대응|대비|강화|해소|해결|극복|불식|방어|완화|진화|선제|address|counter|prepar|protect|defen[cs]e|mitigat|resolv", re.I)
NEGATE = re.compile(r"불발|무산|철회|취소|실패|좌절|반려|거절|없[다어]|않|못\s|denied|reject|fail|delay|scrap|cancel", re.I)


OTHER_ASSETS = ["비트코인", "Bitcoin", "BTC", "이더리움", "Ethereum", "ETH", "솔라나", "Solana", "SOL", "XRP", "리플", "Ripple",
                "도지", "Dogecoin", "BNB", "Cardano", "에이다", "USDT", "USDC", "스테이블코인", "stablecoin", "RLUSD", "USD1",
                "코스피", "코스닥", "나스닥", "Nasdaq", "S&P", "Dow", "다우"]


def subject_names(it):
    base = it["name"].split(" (")[0]
    names = {base, base.replace(" ", ""), it["id"]}
    names |= set(it.get("q_ko") or []) | set(q for q in (it.get("q_en") or []) if " " not in q or len(q.split()) == 2 and q.split()[1].lower() not in ("crypto", "ripple"))
    if it.get("ticker"):
        names.add(it["ticker"])
    if it["type"] == "coin":
        names |= {"XRP", "리플", "엑스알피", "Ripple", "XRPL"} if it["id"] == "XRP" else set()
        names |= {"솔라나", "Solana", "SOL"} if it["id"] == "SOL" else set()
    names = {n.strip() for n in names if n and len(n.strip()) >= 2}
    return sorted(names, key=len, reverse=True)


# 이름이 겹치는 다른 회사 (2026-12-22): 340570 티앤엘(의료 소재) 검색에 금호석유화학 자회사 '금호티앤엘'(여수 석탄 부두) 기사가 섞여요
NAMESAKE = {"340570": {"other": r"금호\s*티\s*앤\s*엘|금호\s*T&L", "ctx": r"금호석유|금호석화|박찬구|여수|석탄|유연탄|사일로|산단|부두|매몰|중대재해"}}


def namesake(it, title, summ=""):
    """이름만 비슷한 다른 회사 기사면 True. 제목에 우리 회사 이름이 따로 있으면 남겨요"""
    r = NAMESAKE.get(it["id"])
    if not r:
        return False
    own = it["name"].split(" (")[0]
    if own in re.sub(r["other"], " ", title):
        return False
    if re.search(r["other"] + "|" + r["ctx"], title):
        return True
    return bool(re.search(r["other"], summ)) and own not in re.sub(r["other"], " ", summ)


def _has(text, names):
    t = text.lower()
    for n in names:
        if re.fullmatch(r"[A-Za-z0-9.]+", n):
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(n.lower()) + r"(?![A-Za-z0-9])", t):
                return True
        elif n.lower() in t:
            return True
    return False


def sentiment_ctx(title, summ, names):
    raw = [c.strip() for c in CLAUSE.split(title) if c and c.strip()]
    clauses = []
    for c in raw:  # "이더리움, 솔라나, XRP 상승세..." 처럼 이름만 나열된 짧은 조각은 뒤 조각과 붙인다
        if clauses and len(clauses[-1].split()) <= 2:
            clauses[-1] += " " + c
        else:
            clauses.append(c)
    mine = [c for c in clauses if _has(c, names)]
    subj = 1 if mine else 0
    # 종목 이름이 든 조각 + 이름은 없지만 다른 자산 이야기도 아닌 조각(같은 주어가 이어지는 경우)을 본다
    others = [o for o in OTHER_ASSETS if not _has(o, names)]
    keep = [c for c in clauses if _has(c, names) or not _has(c, others)]
    text = " ".join(keep) if mine else (title + " " + summ)
    sent, g, b = sentiment(text)
    # 악재 낱말이 '대응·대비' 문맥이면 빼고, 호재 낱말이 '불발·무산' 문맥이면 뺀다
    zone = text
    if MITIGATE.search(zone):
        b = [x for x in b if x.split("|")[0] not in ("불확실성",)]
    if NEGATE.search(zone):
        g = [x for x in g if x.split("|")[0] not in ("허가·승인", "기술이전·계약", "임상 성과")] if re.search(r"(승인|허가|계약|임상).{0,8}(불발|무산|철회|취소|실패|좌절|반려|거절)|denied|reject", zone, re.I) else g
    m = re.search(r"(승인|허가|계약|임상|출시).{0,8}(불발|무산|철회|좌절|반려|거절|연기)", zone)
    if m:
        b = b + ["임상·허가 차질|" + m.group(0)]
    s = len(g) - len(b)
    if re.search(r"(실패|중단|폭락|급락|하한가|상장\s?폐지|bankrupt|plunge|crash)", zone, re.I) and not MITIGATE.search(zone):
        s -= 1
    if re.search(r"(승인|허가 획득|기술\s?이전|상한가|급등|approved|surge|soar)", zone, re.I) and not re.search(r"(승인|허가).{0,8}(불발|무산|거절|반려)", zone):
        s += 1
    sent = 1 if s > 0 else -1 if s < 0 else 0
    return sent, g, b, subj, (1 if g and b else 0)


# 보이토스가 기사를 직접 읽고 판단한 결과(docs/news_why.json)가 있으면 낱말 규칙보다 먼저 써요 (2026-12-22).
# 화면 목록·신호·음성이 모두 이 값을 써서 호재·악재 개수가 서로 어긋나지 않게 해요.
def read_sent():
    try:
        j = json.loads((D / "news_why.json").read_text(encoding="utf-8"))
        return {x["t"]: x["sent"] for L in (j.get("items") or {}).values() for x in L if x.get("sent") in (-1, 0, 1)}
    except Exception as e:  # noqa: BLE001
        print("news_why.json 읽기 실패(낱말 규칙으로 계속)", e, file=sys.stderr)
        return {}


READ = {}  # main() 에서 채움


def apply_read(reps):
    """묶음 대표 기사 제목이 news_why.json 에 있으면 그 판단으로 바꾸고 원래 규칙 값은 sent_rule 에 남겨요."""
    for n in reps:
        v = READ.get(n["t"])
        if v is not None and v != n["sent"]:
            n["sent_rule"], n["sent"] = n["sent"], v
    return reps


# ---------------- 못 받은 자료 표시 (2026-12-22): 조용히 지난 자료를 쓰지 않고 '보류'로 남겨요 ----------------
MISS = []  # 지금 모으는 종목에서 실패한 것 [(칸, 이유)]


def why_of(e):
    """화면에 보일 이유. 주소·열쇠 값이 섞일 수 있는 원래 오류 글은 싣지 않고 종류만 적어요."""
    return str(e)[:120] if isinstance(e, (str, RuntimeError)) else f"수집 오류({type(e).__name__})"


def miss(field, why):
    MISS.append((field, why_of(why)))


def holds(it, ok_at, used):
    """실패한 칸마다 한 줄: 무엇을 왜 못 받았고 지금 화면 값이 언제 것인지. used: {칸: 지난 자료를 쓰는지}."""
    out, now = {}, datetime.now(KST).isoformat(timespec="minutes")
    L = dict(LINKS[it["type"]](it))
    first, filing = next(iter(L.values())), L.get("DART 전자공시") or L.get("SEC 공시(EDGAR)")
    for f, why in MISS:
        if f in out:
            out[f]["reason"] = (out[f]["reason"] + " · " + why)[:240]
            continue
        out[f] = {"field": f, "status": "보류" if used.get(f) else "미확인", "reason": why, "last_ok": ok_at.get(f), "resolved": False,
                  "as_of_timestamp": now, "max_age_hours": 2, "source_tier": "primary_filing" if f.startswith(("공시", "정정")) else "aggregator_api",
                  "source_url": filing if filing and f.startswith(("공시", "정정")) else first}
    return list(out.values())


# ---------------- 같은 사건 기사 묶기 (2026-12-04) ----------------
def _grams(t, names=()):
    for n in names:  # 종목 이름은 모든 기사에 들어 있어 비교에서 뺀다
        t = re.sub(re.escape(n), " ", t, flags=re.I)
    t = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", t.lower())
    t = re.sub(r"[^0-9a-z가-힣]", "", t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def cluster_news(news, names=(), thr=0.3, days=3):
    """제목 글자쌍(2글자) 겹침이 thr 이상이고 3일 안이면 같은 소식으로 본다. 가장 이른 기사 대신 가장 최근 기사를 대표로."""
    reps = []
    for n in news:  # news 는 최신순
        g = _grams(n["t"], names)
        hit = None
        for r in reps:
            if abs(datetime.fromisoformat(r["time"]) - datetime.fromisoformat(n["time"])) > timedelta(days=days):
                continue
            if any(len(g & h) / (len(g | h) or 1) >= thr for h in r["_gs"]):
                hit = r
                break
        if hit:
            hit["_rel"].append(n)
            hit["_gs"].append(g)
        else:
            reps.append(dict(n, _g=g, _gs=[g], _rel=[]))
    return reps


# 공시 제목
DISC_BAD = r"유상증자|전환사채|신주인수권|교환사채|감자|전환가액.{0,4}조정|불성실|관리종목|소송|횡령|배임|거래정지|상장폐지|감사의견|최대주주.{0,6}변경|주식등의대량보유.{0,10}처분|증권신고서"
DISC_GOOD = r"자기주식.{0,6}(취득|소각)|무상증자|단일판매|공급계약|기술이전|라이선스|특허|마일스톤|현금ㆍ현물배당|배당결정|수주"
DISC_KEY = r"투자판단관련주요경영사항|주요사항보고서|영업\(잠정\)실적|잠정실적|회사합병|분할|임상|품목허가"
SEC_ITEMS = {"1.01": ("계약 체결", 1), "1.02": ("계약 종료", -1), "1.03": ("파산 신청", -1), "2.02": ("실적 발표", 0), "2.05": ("구조조정 비용", -1),
             "2.06": ("자산 손상", -1), "3.01": ("상장 기준 미달 통지", -1), "3.02": ("주식 발행(사모)", -1), "3.03": ("주주 권리 변경", 0),
             "4.01": ("감사인 변경", -1), "4.02": ("재무제표 신뢰 불가", -1), "5.02": ("임원 변경", 0), "5.03": ("정관 변경", 0), "5.07": ("주총 결과", 0),
             "7.01": ("공정공시", 0), "8.01": ("기타 중요사항", 0), "9.01": ("첨부", 0)}
SEC_FORMS = {"424B": ("증권 발행 설명서(증자)", -1), "S-3": ("증권 발행 등록(증자 가능)", -1), "S-1": ("증권 발행 등록", -1), "10-Q": ("분기 보고서", 0),
             "10-K": ("연간 보고서", 0), "144": ("내부자 주식 매도 예정 신고", -1), "DEF 14A": ("주총 안건", 0), "SC 13G": ("5% 이상 보유 신고", 0), "SC 13D": ("5% 이상 보유(경영 참여)", 0), "4": ("임원 주식 거래", 0)}


def num(v):
    try:
        return float(str(v).replace(",", "").replace("+", "").replace("%", ""))
    except (TypeError, ValueError):
        return None


def get(url, h=NV, timeout=25, **k):
    for i in range(3):
        try:
            r = requests.get(url, headers=h, timeout=timeout, **k)
            r.raise_for_status()
            return r
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(2)


# ---------------- 시세 ----------------
def naver_day(path, days=560):
    end = datetime.now(KST)
    url = (f"https://api.stock.naver.com/chart/{path}/day?startDateTime={(end - timedelta(days=days)).strftime('%Y%m%d')}0000"
           f"&endDateTime={end.strftime('%Y%m%d')}2359")
    rows = get(url).json()
    return [[f"{r['localDate'][:4]}-{r['localDate'][4:6]}-{r['localDate'][6:]}", r["closePrice"], r.get("accumulatedTradingVolume") or 0,
             r.get("highPrice"), r.get("lowPrice"), r.get("foreignRetentionRate")] for r in rows if r.get("closePrice")]


def coinbase_day(pid):
    end = int(time.time())
    out = {}
    for k in range(2):
        e = end - k * 300 * 86400
        s = e - 300 * 86400
        for t, lo, hi, op, cl, vol in get(f"https://api.exchange.coinbase.com/products/{pid}/candles?granularity=86400&start={s}&end={e}", UA).json():
            out[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")] = [cl, vol, hi, lo, None]
    return [[d] + out[d] for d in sorted(out)]


def prices(it):
    if it["type"] == "kr":
        return naver_day(f"domestic/item/{it['id']}")
    if it["type"] == "us":
        return naver_day(f"foreign/item/{it['id']}")
    return coinbase_day(f"{it['id']}-USD")


def _quote(j):
    """네이버 공식 시세(화면 시세 표와 같은 값): 종가·전일 대비 등락률·날짜.
    국내는 15:40 뒤 저녁 거래까지 섞여서 one() 이 krclose 의 정규장 마감 값으로 바꾼다 (2026-12-24).
    일봉 차트는 넥스트레이드(NXT) 시간외 값이 섞이고 배당락 기준가를 반영하지 않아 등락률이 화면과 달라진다 (2026-12-18)."""
    try:
        px = float(str(j.get("closePrice")).replace(",", ""))
        r = float(str(j.get("fluctuationsRatio")).replace(",", ""))
        d = str(j.get("localTradedAt") or "")[:10]
        return {"px": px, "r": r, "d": d} if px and d else None
    except Exception:  # noqa: BLE001
        return None


def basic(it):
    if it["type"] == "kr":
        j = get(f"https://m.stock.naver.com/api/stock/{it['id']}/basic").json()
        return {"mk": (j.get("stockExchangeType") or {}).get("code"), "name": j.get("stockName"), "q": _quote(j)}
    if it["type"] == "us":
        j = get(f"https://api.stock.naver.com/stock/{it['id']}/basic").json()
        return {"mk": (j.get("stockExchangeType") or {}).get("code"), "name": j.get("stockName"), "q": _quote(j)}
    return {"mk": "COIN"}


# ---------------- 추세 ----------------
def ma(v, n, i=None):
    i = len(v) - 1 if i is None else i
    if i + 1 < n:
        return None
    return sum(v[i + 1 - n:i + 1]) / n


# RSI 기준선(실무 표준 Wilder 70·30) + 강한 신호선(사용자 기준 80·25). 화면 index.html RSI_BAND 와 같은 값.
RSI_HI, RSI_LO, RSI_HI2, RSI_LO2 = 70, 30, 80, 25


def rsi(v, n=14):
    """Wilder RSI(증권사 HTS·네이버 차트와 같은 지수 평활). 처음 n일은 단순 평균, 그 뒤로 (이전×(n-1)+오늘)/n."""
    if len(v) <= n:
        return None
    d = [b - a for a, b in zip(v[:-1], v[1:])]
    g = sum(max(x, 0) for x in d[:n]) / n
    l = sum(max(-x, 0) for x in d[:n]) / n
    for x in d[n:]:
        g = (g * (n - 1) + max(x, 0)) / n
        l = (l * (n - 1) + max(-x, 0)) / n
    return 100.0 if l == 0 else round(100 - 100 / (1 + g / l), 1)


def rsi_zone(r):
    if r is None:
        return None
    return ("강한 과열" if r >= RSI_HI2 else "과열" if r >= RSI_HI else "강한 과매도" if r <= RSI_LO2
            else "과매도" if r <= RSI_LO else "보통")


def obv(rows, n=20):
    """OBV(On-Balance Volume): 오른 날 거래량 +, 내린 날 −로 쌓은 값.
    정해진 상한·하한이 없어서 기준선 = OBV n일 평균. 위면 매수 쪽 거래량 우세, 아래면 매도 쪽 우세.
    flow = 최근 n일 OBV 변화 ÷ 같은 기간 거래량 합(−100~+100%), div = 가격과 엇갈림."""
    r = [x for x in rows if len(x) > 2 and x[2] is not None and x[1] is not None]
    if len(r) < n + 2:
        return None
    o = [0.0]
    for a, b in zip(r[:-1], r[1:]):
        o.append(o[-1] + (b[2] if b[1] > a[1] else -b[2] if b[1] < a[1] else 0))
    base = sum(o[-n:]) / n
    vs = sum(x[2] for x in r[-n:])
    flow = round((o[-1] - o[-1 - n]) / vs * 100, 1) if vs else None
    pr = pct(r[-1][1], r[-1 - n][1])
    div = None
    if pr is not None and flow is not None:
        if pr > 3 and flow < -5:
            div = "bear"  # 가격은 오르는데 거래량은 빠져나감
        elif pr < -3 and flow > 5:
            div = "bull"  # 가격은 내리는데 거래량은 들어옴
    yr = o[-250:]
    return {"above": o[-1] > base, "flow": flow, "px20": pr, "div": div, "n": n, "as_of": r[-1][0],
            "new_hi": o[-1] >= max(yr), "new_lo": o[-1] <= min(yr)}


def pct(a, b):
    return round((a / b - 1) * 100, 2) if a and b else None


def trend(rows):
    c = [r[1] for r in rows]
    if len(c) < 30:
        return {}
    last = c[-1]
    m = {n: ma(c, n) for n in (5, 20, 60, 120)}
    slope = {n: pct(ma(c, n), ma(c, n, len(c) - 11)) if len(c) > n + 10 else None for n in (20, 60, 120)}  # 2주 전보다 몇 % 올랐나
    yr = c[-250:]
    hi, lo = max(yr), min(yr)

    def judge(n, s):
        mv = m.get(n)
        if mv is None:
            return None
        if last > mv and (s or 0) > 0:
            return "상승"
        if last < mv and (s or 0) < 0:
            return "하락"
        if last > mv:
            return "반등 시도"
        return "눌림"
    short, mid, long_ = judge(20, slope[20]), judge(60, slope[60]), judge(120, slope[120])
    score = sum({"상승": 2, "반등 시도": 1, "눌림": -1, "하락": -2}.get(x, 0) for x in (short, mid, long_))
    if m[20] and m[60] and last > m[20] > m[60] and (slope[60] or 0) > 0:
        label = "상승 추세"
    elif m[20] and m[60] and last < m[20] < m[60] and (slope[60] or 0) < 0:
        label = "하락 추세"
    elif score >= 2:
        label = "상승 쪽 기울기"
    elif score <= -2:
        label = "하락 쪽 기울기"
    else:
        label = "옆걸음(방향 탐색)"
    rets = [b / a - 1 for a, b in zip(c[-21:-1], c[-20:])]
    vol20 = round(math.sqrt(sum(x * x for x in rets) / len(rets)) * 100, 2) if rets else None
    return {"label": label, "score": score, "short": short, "mid": mid, "long": long_, "ma": {k: round(v, 4) if v else None for k, v in m.items()},
            "slope": slope, "rsi": rsi(c), "rsi_zone": rsi_zone(rsi(c)),
            "rsi_band": {"hi": RSI_HI, "lo": RSI_LO, "hi2": RSI_HI2, "lo2": RSI_LO2}, "obv": obv(rows), "hi52": hi, "lo52": lo, "from_hi": pct(last, hi), "from_lo": pct(last, lo), "vol20": vol20,
            "pos52": round((last - lo) / (hi - lo) * 100) if hi > lo else None}


# ---------------- 뉴스 ----------------
def google(q, lang, days=30):
    hl = "hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "hl=en-US&gl=US&ceid=US:en"
    r = get("https://news.google.com/rss/search?q=" + requests.utils.quote(f'"{q}" when:{days}d') + "&" + hl, UA)
    out = []
    for e in feedparser.parse(r.content).entries[:60]:
        t = e.get("published_parsed")
        if not t:
            continue
        title = html.unescape(e.get("title", ""))
        src = ""
        m = re.search(r"\s+-\s+([^-]{2,40})$", title)
        if m:
            src, title = m.group(1).strip(), title[:m.start()].strip()
        out.append({"title": title, "url": e.get("link", ""), "source": src or "구글 뉴스",
                    "time": datetime.fromtimestamp(calendar.timegm(t), timezone.utc).isoformat(timespec="seconds")})
    return out


def naver_news(code, name):
    out = []
    for p in (1, 2):
        j = get(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=20&page={p}").json()
        for g in j:
            for a in g.get("items", []):
                t = html.unescape(a.get("titleFull") or a.get("title") or "")
                body = html.unescape(a.get("body") or "")
                if name not in t and name not in body[:120]:
                    continue  # 시장 전체 기사는 뺀다
                dt = a.get("datetime") or ""
                try:
                    tm = datetime.strptime(dt, "%Y%m%d%H%M").replace(tzinfo=KST).astimezone(timezone.utc).isoformat(timespec="seconds")
                except ValueError:
                    continue
                out.append({"title": t, "url": a.get("mobileNewsUrl") or "", "source": a.get("officeName") or "네이버", "time": tm, "sum": body[:200]})
    return out


def news_for(it, old):
    items = {} if it["id"] == "XRP" else {n["id"]: n for n in tgkeep.keep(old)}
    rows = []
    if it["type"] == "coin" and it["id"] == "XRP":
        try:
            x = json.loads((D / "xrp.json").read_text(encoding="utf-8"))
            cut = (NOW - timedelta(days=60)).isoformat()
            # 가격 전망·예측 기사는 소식이 아니라서 뺀다
            rows += [{"title": n["title"], "url": n.get("url", ""), "source": n.get("source", ""), "time": n["time"], "sum": " ".join(n.get("kw") or [])}
                     for n in x.get("news", []) if n["time"] >= cut and "시세·전망" not in (n.get("t") or [])]
        except Exception as e:  # noqa: BLE001
            print("xrp.json 읽기 실패", e, file=sys.stderr)
            miss("뉴스", "XRP 기사 자료를 읽지 못함")
    else:
        for q in (it.get("q_ko") or [it["name"]]):
            try:
                rows += google(q, "ko")
            except Exception as e:  # noqa: BLE001
                print("구글 뉴스 실패", q, e, file=sys.stderr)
                miss("뉴스", "구글 뉴스 응답 없음")
            time.sleep(1)
        for q in it.get("q_en", []):
            try:
                rows += google(q, "en")
            except Exception as e:  # noqa: BLE001
                print("구글 뉴스 실패", q, e, file=sys.stderr)
                miss("뉴스", "구글 뉴스 응답 없음")
            time.sleep(1)
        if it["type"] == "kr":
            try:
                rows += naver_news(it["id"], it["name"])
            except Exception as e:  # noqa: BLE001
                print("네이버 뉴스 실패", it["name"], e, file=sys.stderr)
                miss("뉴스", "네이버 뉴스 응답 없음")
        # 🧬 바이오·제약 전문 언론사(biopress.py, 2026-12-21): 종목 이름이 나오는 기사를 더해요
        try:
            import biopress  # noqa: PLC0415
            bn = (it.get("q_ko") or []) + (it.get("q_en") or []) + [it["name"].split(" (")[0]]
            rows += [{"title": b["title"], "url": b["source_url"], "source": b["source"], "time": b["time"], "sum": excerpt.text({"summary": b.get("summary"), "kw": b.get("kw")})}
                     for b in biopress.mentions(bn, days=KEEP)]
        except Exception as e:  # noqa: BLE001
            print("바이오 전문지 기사 읽기 실패", it["name"], e, file=sys.stderr)
    for r in rows:
        title = excerpt.headline(r["title"], r.get("source"))
        if not title or tgkeep.gone(r.get("source")) or re.search(r"\.(jpe?g|png|gif|pdf)$", title, re.I):
            continue
        key = re.sub(r"[^0-9a-z가-힣]", "", title.lower())[:50]
        iid = hashlib.md5(key.encode()).hexdigest()[:12]
        if iid in items:
            continue
        items[iid] = {"id": iid, "t": title, "u": r.get("url", ""), "s": r.get("source", ""), "time": r["time"], "sum": r.get("sum") or ""}
    items = {k: n for k, n in items.items() if not re.search(r"\.(jpe?g|png|gif|pdf)$", n["t"], re.I)}
    items = {k: n for k, n in items.items() if n.get("cut") or not namesake(it, n["t"], n.get("sum", ""))}  # 전에 모아 둔 것도 다시 걸러요
    names = subject_names(it)
    for n in items.values():  # 규칙이 바뀌어도 같은 기준이 되도록 매번 다시. 받은 글을 지운 기사(cut)는 글 전체로 정한 처음 판정을 지켜요
        if n.get("cut"):
            n["sum"] = ""  # 전에 남겨 둔 앞부분도 지워요 (2026-12-28)
            continue
        n["sent"], n["g"], n["b"], n["subj"], n["mix"] = sentiment_ctx(n["t"], n.get("sum", ""), names)
        if n.get("sum"):
            n["sum"], n["cut"] = "", 1
    cut = (NOW - timedelta(days=KEEP)).isoformat()
    return sorted((n for n in items.values() if n["time"] >= cut), key=lambda n: n["time"], reverse=True)[:1500]


# ---------------- 공시 ----------------
def dart(name, start):
    out, page = [], 1
    while page <= 5:
        r = None
        for i in range(3):
            try:
                r = requests.post("https://dart.fss.or.kr/dsab007/detailSearch.ax", headers=DART, timeout=60, data={
                    "currentPage": str(page), "maxResults": "100", "maxLinks": "10", "sort": "date", "series": "desc",
                    "textCrpNm": name, "startDate": start, "endDate": datetime.now(KST).strftime("%Y%m%d")})
                break
            except Exception:  # noqa: BLE001
                time.sleep(5)
        if r is None or r.status_code != 200:
            why = "DART 응답 없음" if r is None else f"DART 응답 오류({r.status_code})"
            if page == 1:
                raise RuntimeError(why)
            miss("공시", f"{why} — {page}쪽부터 못 받아 목록이 일부일 수 있음")
            break
        got = 0
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.S):
            m = re.search(r"rcpNo=(\d{14})", tr)
            if not m:
                continue
            cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) < 5:
                continue
            corp = re.sub(r"^(유|코|넥|기)\s+", "", cells[1])
            if name.replace(" ", "") not in corp.replace(" ", ""):
                continue
            title, who, day = cells[2], cells[3], cells[4].replace(".", "-")
            lv = -1 if re.search(DISC_BAD, title) else 1 if re.search(DISC_GOOD, title) else 0
            key = 1 if (lv or re.search(DISC_KEY, title)) else 0
            out.append({"d": day, "t": title, "who": who, "u": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={m.group(1)}", "lv": lv, "key": key})
            got += 1
        if got < 100:
            break
        page += 1
        time.sleep(1)
    return out


# 중요한 공시는 본문 요약도 받아 둬요 (2026-12-15). 보이토스 종합 점검(watch_ai.json)이 전환가액·금액 같은 숫자를 공시 원문에서 확인하려고 써요.
# 화면에는 안 나가고 data/watch_cache.json 의 disc_body 에만 있어요. 한 번 받은 공시는 다시 받지 않아요.
BODY_DAYS, BODY_PER_ITEM, BODY_MAX = 180, 3, [20]


def disc_text(rcp):
    from company import short_html  # noqa: PLC0415  (OpenDART 키가 있으면 공식 API, 없으면 DART 웹)
    h = short_html(rcp)
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h or "")
    h = re.sub(r"(?i)</(td|th|te|tu)>", " | ", h)
    h = re.sub(r"(?i)<(br|/p|/tr|/div|/title)[^>]*>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h)).replace("\u00a0", " ")
    L = []
    for x in t.splitlines():
        x = re.sub(r"\s*\|\s*(\|\s*)*", " | ", re.sub(r"[ \t]+", " ", x)).strip(" |")
        if x:
            L.append(x)
    t = "\n".join(L)
    return re.sub(r"\n{2,}", "\n", t).strip()[:3500]


def disc_bodies(disc, old):
    """key 공시(호재·악재 낱말이나 중요 낱말이 있는 것) 중 최근 BODY_DAYS 일 것의 본문 글."""
    body = dict(old or {})
    cut = (datetime.now(KST) - timedelta(days=BODY_DAYS)).strftime("%Y-%m-%d")
    n = 0
    for x in disc:
        if BODY_MAX[0] <= 0 or n >= BODY_PER_ITEM:
            break
        m = re.search(r"rcpNo=(\d{14})", x.get("u", ""))
        if not m or not x.get("key") or x.get("d", "") < cut or m.group(1) in body or re.search(r"보고서 \(|정정|첨부", x.get("t", "")):
            continue
        n += 1
        BODY_MAX[0] -= 1
        try:
            body[m.group(1)] = disc_text(m.group(1))
        except Exception as e:  # noqa: BLE001
            print("  공시 본문 실패", x.get("t"), str(e)[:80], file=sys.stderr)
        time.sleep(1)
    keep = {re.search(r"rcpNo=(\d{14})", x.get("u", "")).group(1) for x in disc if re.search(r"rcpNo=(\d{14})", x.get("u", "")) and x.get("d", "") >= cut}
    return {k: v for k, v in body.items() if k in keep}


# 정정 공시 원문(정정신고 첫 쪽: 제출·정정 연혁 + 정정사항 표)을 읽어 둬요 (2026-12-21 사용자 요청).
# 예전에는 위 disc_bodies 가 제목에 '정정'이 있으면 건너뛰어서 정정 차수·정정요구·정정 전→후를 볼 수 없었어요.
AMEND_DAYS, AMEND_PER_ITEM, AMEND_MAX = 180, 4, [12]


def amend_bodies(disc, old):
    """[기재정정]·[첨부정정] 공시 중 최근 AMEND_DAYS 일 것의 정정사항을 읽어 {rcp: parse_amend 결과} 로 둬요. 한 번 읽은 것은 다시 받지 않아요."""
    got = dict(old or {})
    cut = (datetime.now(KST) - timedelta(days=AMEND_DAYS)).strftime("%Y-%m-%d")
    n = 0
    for x in disc:
        if AMEND_MAX[0] <= 0 or n >= AMEND_PER_ITEM:
            break
        rcp = amend._rcp(x.get("u"))
        if not rcp or x.get("d", "") < cut or amend.have(got.get(rcp), x) or not re.search(r"\[(기재|첨부)정정\]", x.get("t", "")):
            continue
        n += 1
        AMEND_MAX[0] -= 1
        try:
            p = amend.fetch_one(disc, x)
            if p:  # 화면을 못 받았으면 다음 실행 때 다시
                got[rcp] = p
        except Exception as e:  # noqa: BLE001
            print("  정정 원문 실패", x.get("t"), str(e)[:80], file=sys.stderr)
        time.sleep(1)
    keep = {amend._rcp(x.get("u")) for x in disc if x.get("d", "") >= cut}
    return {k: v for k, v in got.items() if k in keep}


def sec(cik):
    j = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", SEC).json()
    rec = j["filings"]["recent"]
    out = []
    cut = (NOW - timedelta(days=KEEP)).strftime("%Y-%m-%d")
    for form, day, acc, doc, items in zip(rec["form"], rec["filingDate"], rec["accessionNumber"], rec["primaryDocument"], rec.get("items", [""] * len(rec["form"]))):
        if day < cut:
            break
        lv, label = 0, form
        for k, (nm, l) in SEC_FORMS.items():
            if form.startswith(k) and (k != "4" or form == "4"):
                label, lv = f"{form} {nm}", l
                break
        if form.startswith("8-K"):
            parts = [SEC_ITEMS.get(x.strip()) for x in (items or "").split(",") if SEC_ITEMS.get(x.strip())]
            parts = [p for p in parts if p[0] != "첨부"]
            label = "8-K 수시 보고: " + (", ".join(p[0] for p in parts) or "기타")
            lv = min([p[1] for p in parts] + [0]) if any(p[1] < 0 for p in parts) else max([p[1] for p in parts] + [0])
        if form == "4":
            continue  # 임원 거래는 너무 많아서 뺀다
        out.append({"d": day, "t": label, "who": "SEC", "u": f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}", "lv": lv,
                    "key": 1 if lv or form.startswith(("8-K", "10-")) else 0})
    return out


# ---------------- 수급 ----------------
_TICK = {}


def cik_of(ticker):
    """미국 종목 티커 -> SEC CIK"""
    if not _TICK:
        j = get("https://www.sec.gov/files/company_tickers.json", SEC).json()
        for v in j.values():
            _TICK[v["ticker"].upper()] = v["cik_str"]
    return _TICK.get(ticker.upper())


def flows_deep(code):
    """다음 금융 종목 투자자 기록(약 300거래일). 개인은 -(외국인+기관) 추정이라 끝에 1을 붙인다"""
    out = []
    for page in (1, 2, 3):
        j = requests.get(f"https://finance.daum.net/api/investor/days?page={page}&perPage=100&symbolCode=A{code}&pagination=true",
                         headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/"}, timeout=20).json()
        for r in j.get("data") or []:
            px = num(r.get("tradePrice")) or 0
            f = (num(r.get("foreignStraightPurchaseVolume")) or 0) * px / 1e8
            o = (num(r.get("institutionStraightPurchaseVolume")) or 0) * px / 1e8
            rate = num(r.get("foreignOwnSharesRate"))
            out.append([r["date"][:10], round(f, 1), round(o, 1), round(-(f + o), 1), round(rate * 100, 2) if rate is not None else None, 1])
        if page >= (j.get("totalPages") or 1):
            break
    return out


def flows_kr(code, old=None):
    rows = get(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=60").json()
    keep = {r[0]: r for r in old or []}
    if len(keep) < 200:
        try:
            for r in flows_deep(code):
                keep.setdefault(r[0], r)
        except Exception as e:  # noqa: BLE001
            print("1년 수급 실패", code, e, file=sys.stderr)
    out = []
    for r in rows:
        px = num(r.get("closePrice")) or 0
        d = r["bizdate"]
        out.append([f"{d[:4]}-{d[4:6]}-{d[6:]}"] + [round((num(r.get(k)) or 0) * px / 1e8, 1) for k in ("foreignerPureBuyQuant", "organPureBuyQuant", "individualPureBuyQuant")]
                   + [num(r.get("foreignerHoldRatio"))])
    keep.update({r[0]: r for r in out})
    return [keep[k] for k in sorted(keep)][-300:]


_NPS = {}


def nps_of(code):
    """국민연금 보유(공공데이터포털 연말 기준 + 5% 대량보유 보고). whobuys.py 가 만든 docs/whobuys.json 에서 읽는다.
    연기금의 종목별 하루 매매는 한국거래소가 로그인 회원에게만 주므로 넣지 않는다."""
    if not _NPS:
        try:
            n = json.loads((D / "whobuys.json").read_text(encoding="utf-8")).get("nps") or {}
        except Exception:  # noqa: BLE001
            n = {}
        _NPS["asof"] = n.get("asof")
        for h in n.get("hold", []):  # [이름, 코드, 평가액(억), 비중, 연말 지분율, 분야, 최근 5% 보고 지분율, 보고일, ...]
            _NPS[h[1]] = {"pct": h[4], "amt": h[2], "now": h[6], "now_d": h[7], "rep": []}
        for r in n.get("reports", []) or []:  # [기준일, 제출일, 이름, 코드, 직전, 이번, 사유, 분야]
            if isinstance(r, list) and len(r) >= 6:
                _NPS.setdefault(r[3], {"pct": None, "amt": None, "now": r[5], "now_d": r[0], "rep": []})["rep"].append([r[0], r[4], r[5]])
    v = _NPS.get(code)
    if not v:
        return None
    return dict(v, asof=_NPS.get("asof"), rep=sorted(v["rep"])[-4:])


def streak(vals):
    n, s = 0, 0
    for v in reversed(vals):
        sg = 1 if v > 0 else -1 if v < 0 else 0
        if not sg or (s and sg != s):
            break
        s, n = sg, n + 1
    return s * n


def xrp_extra():
    x = json.loads((D / "xrp.json").read_text(encoding="utf-8"))
    tot = [r for r in x.get("etf", {}).get("totals", []) if r[3] is not None]
    days = x.get("chain", {}).get("days", {})
    ds = sorted(days)

    def exb(d):
        return sum((days[d].get("exb") or {}).values()) if d in days else None
    ex_now = exb(ds[-1]) if ds else None

    def back(n):
        """n일 전 기록. 옛 기록은 1주 간격이라 줄 수가 아니라 날짜로 찾는다(그날이 없으면 바로 앞 기록, 일주일 넘게 차이 나면 없음)"""
        day = datetime.fromisoformat(ds[-1]) - timedelta(days=n)
        d = next((x for x in reversed(ds) if x <= day.strftime("%Y-%m-%d")), None) if ds else None
        return exb(d) if d and (day - datetime.fromisoformat(d)).days < 7 else None
    mk = x.get("market", [])
    return {"etf5": round(sum(r[3] for r in tot[-5:])) if tot else None, "etf20": round(sum(r[3] for r in tot[-20:])) if tot else None,
            "etf_days": [[r[0], r[3]] for r in tot[-30:]],
            "exb": ex_now, "exb7": (ex_now - back(7)) if ex_now and back(7) else None, "exb30": (ex_now - back(30)) if ex_now and back(30) else None,
            "prem": mk[-1][7] if mk else None, "cmf": mk[-1][4] if mk else None}


# ---------------- 급등·급락 이유 ----------------
def big_moves(rows, bench, news, disc, flows, typ, name="", aliases=None):
    c = [r[1] for r in rows]
    rets = [None] + [pct(b, a) for a, b in zip(c[:-1], c[1:])]
    vols = [r[2] or 0 for r in rows]
    bmap = {}
    if bench:
        for a, b in zip(bench[:-1], bench[1:]):
            bmap[b[0]] = pct(b[1], a[1])
    fmap = {f[0]: f for f in flows or []}
    out = []
    base = 6.0 if typ != "coin" else 7.0
    for i in range(max(1, len(rows) - 180), len(rows)):
        r = rets[i]
        if r is None:
            continue
        win = [x for x in rets[max(1, i - 60):i] if x is not None]
        sd = math.sqrt(sum(x * x for x in win) / len(win)) if win else 3
        if abs(r) < max(base, 2.5 * sd):
            continue
        d = rows[i][0]
        d0 = (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=3 if datetime.strptime(d, "%Y-%m-%d").weekday() == 0 else 1)).strftime("%Y-%m-%d")
        up = r > 0
        # 뉴스: 전날~그날 (국내 시각 기준. 미국 주식은 한국 시각으로 다음 날 새벽까지)
        end = (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")

        def local_day(n):
            t = datetime.fromisoformat(n["time"])
            t = t.astimezone(KST) if typ == "kr" else t.astimezone(timezone(timedelta(hours=-5))) if typ == "us" else t
            return t.strftime("%Y-%m-%d")
        near = [n for n in news if d0 <= local_day(n) <= d]
        names = [w for w in [name] + (aliases or []) if w]
        intitle = lambda n: any(w.lower() in n["t"].lower() for w in names)  # noqa: E731
        near.sort(key=lambda n: (intitle(n), n["sent"] == (1 if up else -1), abs(n["sent"])), reverse=True)
        # 공시: 움직인 방향과 맞는 것 > 중요 공시 > (나머지는 이유로 쓰지 않음)
        dd = [x for x in disc if d0 <= x["d"] <= end and (x["lv"] == (1 if up else -1) or (x["lv"] == 0 and x["key"]))]
        dd.sort(key=lambda x: (x["lv"] == (1 if up else -1), x["key"]), reverse=True)
        vr = round(vols[i] / (sum(vols[max(0, i - 20):i]) / max(1, len(vols[max(0, i - 20):i]))), 1) if i and sum(vols[max(0, i - 20):i]) else None
        bm = bmap.get(d)
        f = fmap.get(d)
        why = []
        if dd:
            why.append("공시: " + dd[0]["t"][:40])
        same = [n for n in near if n["sent"] == (1 if up else -1) and intitle(n)] or [n for n in near if n["sent"] == (1 if up else -1)]
        if same:
            why.append(("호재" if up else "악재") + " 기사: " + same[0]["t"][:60])
        elif near:
            why.append("관련 기사: " + near[0]["t"][:60])
        if bm is not None and abs(bm) >= 1.5 and (bm > 0) == up:
            why.append(f"시장 전체도 {'+' if bm > 0 else ''}{bm:.1f}% 같은 방향")
        if f:
            big = max(((["외국인", "기관", "개인"][k], f[k + 1]) for k in range(3)), key=lambda x: abs(x[1]))
            if abs(big[1]) >= 10:
                why.append(f"{big[0]} {'순매수' if big[1] > 0 else '순매도'} {abs(big[1]):,.0f}억")
        if vr and vr >= 3:
            why.append(f"거래량 평소의 {vr}배")
        if not dd and not near and not (bm is not None and abs(bm) >= 1.5):
            why.append("뚜렷한 기사·공시 없음 (수급·기대감·테마 움직임으로 추정)")
        out.append({"d": d, "r": r, "px": rows[i][1], "vr": vr, "bm": bm, "why": why,
                    "news": [{"t": n["t"], "u": n["u"], "s": n["s"], "sent": n["sent"]} for n in near[:4]],
                    "disc": [{"t": x["t"], "u": x["u"], "lv": x["lv"]} for x in dd[:3]]})
    return out[::-1]


# ---------------- 감시 신호 ----------------
def signals(rows, tr, news, disc, flows, moves, extra, typ):
    s = []  # [수준(-1 주의, 1 좋음, 0 참고), 문장]
    if not rows or not tr:
        return s
    c = [r[1] for r in rows]
    last = c[-1]
    m = tr["ma"]

    def crossed(n, days=3):
        if len(c) < n + days + 1:
            return 0
        now_above = c[-1] > ma(c, n)
        was_above = c[-1 - days] > ma(c, n, len(c) - 1 - days)
        return 1 if now_above and not was_above else -1 if was_above and not now_above else 0
    for n, nm in ((20, "20일선(한 달 평균)"), (60, "60일선(석 달 평균)"), (120, "120일선(반년 평균)")):
        x = crossed(n)
        if x:
            s.append([x, f"최근 며칠 사이 주가가 {nm} {'위로 올라섰어요' if x > 0 else '아래로 내려갔어요'}."])
    if len(c) > 66:
        a_now, b_now = ma(c, 20), ma(c, 60)
        a_old, b_old = ma(c, 20, len(c) - 6), ma(c, 60, len(c) - 6)
        if a_now and b_now and a_old and b_old:
            if a_old <= b_old and a_now > b_now:
                s.append([1, "20일선이 60일선을 위로 뚫었어요(골든크로스). 중기 흐름이 좋아지는 신호로 많이 봐요."])
            elif a_old >= b_old and a_now < b_now:
                s.append([-1, "20일선이 60일선 아래로 내려갔어요(데드크로스). 중기 흐름이 약해지는 신호로 많이 봐요."])
    if tr.get("from_hi") is not None and tr["from_hi"] >= -1:
        s.append([1, "1년 중 가장 높은 가격 근처예요(신고가 부근)."])
    if tr.get("from_lo") is not None and tr["from_lo"] <= 3:
        s.append([-1, "1년 중 가장 낮은 가격 근처예요(신저가 부근)."])
    if tr.get("rsi") is not None:
        r_ = tr["rsi"]
        if r_ >= RSI_HI2:
            s.append([0, f"RSI {r_:.0f}: 강한 과열 신호선({RSI_HI2})을 넘었어요. 짧은 기간 많이 올라 쉬어 가거나 되돌림이 나오기 쉬워요."])
        elif r_ >= RSI_HI:
            s.append([0, f"RSI {r_:.0f}: 상한({RSI_HI}) 위 과열 구간이에요. 다시 {RSI_HI} 아래로 내려오면 힘이 빠지는 신호로 많이 봐요."])
        elif r_ <= RSI_LO2:
            s.append([0, f"RSI {r_:.0f}: 강한 과매도 신호선({RSI_LO2}) 아래예요. 짧은 기간 많이 빠져 반등이 나오기도 해요."])
        elif r_ <= RSI_LO:
            s.append([0, f"RSI {r_:.0f}: 하한({RSI_LO}) 아래 과매도 구간이에요. 다시 {RSI_LO} 위로 올라오면 반등 신호로 많이 봐요."])
    ob = tr.get("obv") or {}
    if ob.get("div") == "bear":
        s.append([-1, f"OBV: 최근 {ob['n']}일 가격은 {ob['px20']:+.1f}% 올랐는데 거래량 흐름은 빠져나가는 쪽이에요(엇갈림). 오름세 힘이 약할 수 있어요."])
    elif ob.get("div") == "bull":
        s.append([1, f"OBV: 최근 {ob['n']}일 가격은 {ob['px20']:+.1f}% 내렸는데 거래량 흐름은 들어오는 쪽이에요(엇갈림). 아래에서 사 모으는 움직임일 수 있어요."])
    vols = [r[2] or 0 for r in rows]
    if len(vols) > 21 and sum(vols[-21:-1]):
        vr = vols[-1] / (sum(vols[-21:-1]) / 20)
        if vr >= 3:
            s.append([0, f"마지막 거래일 거래량이 평소의 {vr:.1f}배로 크게 늘었어요."])
    for mv in moves[:3]:
        if (datetime.strptime(rows[-1][0], "%Y-%m-%d") - datetime.strptime(mv["d"], "%Y-%m-%d")).days <= 5:
            s.append([1 if mv["r"] > 0 else -1, f"{mv['d'][5:].replace('-', '/')} {'급등' if mv['r'] > 0 else '급락'} {mv['r']:+.1f}%. 아래 '급등·급락 이유'를 확인해 보세요."])
    cut7 = (NOW - timedelta(days=7)).isoformat()
    core = [n for n in news if n.get("subj", 1)]  # news 는 같은 소식을 묶은 대표 기사 목록
    g7 = sum(1 for n in core if n["time"] >= cut7 and n["sent"] > 0)
    b7 = sum(1 for n in core if n["time"] >= cut7 and n["sent"] < 0)
    if b7 >= 3 and b7 > g7 * 1.5:
        s.append([-1, f"최근 7일 악재 소식이 {b7}건으로 호재({g7}건)보다 많아요(같은 소식은 한 건으로)."])
    elif g7 >= 3 and g7 > b7 * 1.5:
        s.append([1, f"최근 7일 호재 소식이 {g7}건으로 악재({b7}건)보다 많아요(같은 소식은 한 건으로)."])
    cut14 = (datetime.now(KST) - timedelta(days=14)).strftime("%Y-%m-%d")
    for x in disc:
        if x["d"] >= cut14 and x["lv"]:
            s.append([x["lv"], f"{x['d'][5:].replace('-', '/')} 공시: {x['t'][:50]}"])
    for a in amend.alerts(disc, (datetime.now(KST) - timedelta(days=90)).strftime("%Y-%m-%d")):
        s.append([-1 if a["high"] else 0, f"{a['d'][5:].replace('-', '/')} {a['base']} " + (f"{a['round']}차 기재정정" if a["round"] else "정정")
                  + (" · 금감원 정정요구·명령 이력" if a["demand"] else "") + f" — {a['label']}({a['why']}). 정정 전후 내용을 원문에서 먼저 확인하세요."])
    if flows:
        for k, nm in ((1, "외국인"), (2, "기관")):
            st = streak([f[k] for f in flows])
            if abs(st) >= 5:
                s.append([1 if st > 0 else -1, f"{nm}이 {abs(st)}일 연속 {'사고' if st > 0 else '팔고'} 있어요."])
    if extra:
        if extra.get("etf5") is not None and abs(extra["etf5"]) >= 1e6:
            s.append([1 if extra["etf5"] > 0 else -1, f"XRP 현물 ETF 최근 5일 {'순유입' if extra['etf5'] > 0 else '순유출'} {abs(extra['etf5']) / 1e6:,.1f}백만 XRP."])
        if extra.get("exb7") is not None and extra.get("exb") and abs(extra["exb7"]) / extra["exb"] >= 0.01:
            s.append([-1 if extra["exb7"] > 0 else 1, f"거래소 지갑 XRP가 1주 동안 {abs(extra['exb7']) / 1e6:,.0f}백만 개 {'늘었어요(팔려는 물량 증가로 봐요)' if extra['exb7'] > 0 else '줄었어요(개인 지갑으로 옮겨 오래 들고 가려는 신호로 봐요)'}."])
        if extra.get("prem") is not None and abs(extra["prem"]) >= 3:
            s.append([0, f"김치 프리미엄 {extra['prem']:+.1f}%: 국내 가격이 해외보다 {'비싸요' if extra['prem'] > 0 else '싸요'}."])
    return s


LINKS = {
    "kr": lambda it: [
        ("네이버 증권 종목", f"https://m.stock.naver.com/domestic/stock/{it['id']}/total"),
        ("네이버 종목 뉴스", f"https://m.stock.naver.com/domestic/stock/{it['id']}/news"),
        ("네이버 종목토론", f"https://m.stock.naver.com/domestic/stock/{it['id']}/discussion"),
        ("투자자별 매매", f"https://m.stock.naver.com/domestic/stock/{it['id']}/investor"),
        ("증권사 리포트", f"https://m.stock.naver.com/domestic/stock/{it['id']}/research"),
        ("재무·실적", f"https://m.stock.naver.com/domestic/stock/{it['id']}/finance/quarter"),
        ("DART 전자공시", f"https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm={requests.utils.quote(it['name'])}"),
        ("KIND 거래소 공시", f"https://kind.krx.co.kr/disclosure/searchdisclosurebycorp.do?method=searchDisclosureByCorpMain&searchCorpName={requests.utils.quote(it['name'])}"),
        ("다음 금융", f"https://finance.daum.net/quotes/A{it['id']}"),
        ("구글 뉴스", f"https://news.google.com/search?q={requests.utils.quote(it['name'])}&hl=ko&gl=KR&ceid=KR:ko"),
    ],
    "us": lambda it: [
        ("네이버 해외주식", f"https://m.stock.naver.com/worldstock/stock/{it['id']}/total"),
        ("Yahoo Finance", f"https://finance.yahoo.com/quote/{it['ticker']}"),
        ("SEC 공시(EDGAR)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={it.get('cik')}&type=&dateb=&owner=include&count=40"),
        ("Finviz 요약·뉴스", f"https://finviz.com/quote.ashx?t={it['ticker']}"),
        ("공매도·기관 보유(Nasdaq)", f"https://www.nasdaq.com/market-activity/stocks/{it['ticker'].lower()}/short-interest"),
        ("StockTwits 토론", f"https://stocktwits.com/symbol/{it['ticker']}"),
        ("회사 IR", "https://www.ir.plugpower.com/" if it["ticker"] == "PLUG" else f"https://www.google.com/search?q={it['ticker']}+investor+relations"),
        ("구글 뉴스(영문)", f"https://news.google.com/search?q={requests.utils.quote(' '.join(it.get('q_en') or [it['ticker']]))}&hl=en-US&gl=US&ceid=US:en"),
        ("구글 뉴스(한글)", f"https://news.google.com/search?q={requests.utils.quote(' '.join(it.get('q_ko') or [it['name']]))}&hl=ko&gl=KR&ceid=KR:ko"),
    ],
    "coin": lambda it: [
        (f"업비트 {it['id']}", f"https://upbit.com/exchange?code=CRIX.UPBIT.KRW-{it['id']}"),
        (f"코인베이스 {it['id']}", f"https://www.coinbase.com/price/{it['name'].split(' ')[0].lower()}"),
        ("구글 뉴스", f"https://news.google.com/search?q={requests.utils.quote(it['id'] + ' ' + it['name'])}&hl=ko&gl=KR&ceid=KR:ko"),
    ] if it["id"] != "XRP" else [
        ("업비트 XRP", "https://upbit.com/exchange?code=CRIX.UPBIT.KRW-XRP"),
        ("코인마켓캡", "https://coinmarketcap.com/currencies/xrp/"),
        ("코인게코", "https://www.coingecko.com/en/coins/xrp"),
        ("XRPSCAN (원장·고래 지갑)", "https://xrpscan.com/"),
        ("XRP 현물 ETF 흐름 (XRP Insights)", "https://xrp-insights.com/"),
        ("리플 공식 소식", "https://ripple.com/insights/"),
        ("XRPL 개발 소식", "https://xrpl.org/blog/"),
        ("코인니스 속보", "https://coinness.com/"),
        ("구글 뉴스(영문)", "https://news.google.com/search?q=XRP%20Ripple&hl=en-US&gl=US&ceid=US:en"),
        ("구글 뉴스(한글)", "https://news.google.com/search?q=%EB%A6%AC%ED%94%8C%20XRP&hl=ko&gl=KR&ceid=KR:ko"),
    ],
}


def bench_for(it, info, cache):
    key = {"kr": "KOSDAQ" if (info.get("mk") == "KQ") else "KOSPI", "us": ".IXIC", "coin": "BTC"}[it["type"]]
    if key in cache:
        return key, cache[key]
    try:
        if key == "BTC":
            rows = coinbase_day("BTC-USD")
        elif key == ".IXIC":
            rows = naver_day("foreign/index/.IXIC")
        else:
            rows = naver_day(f"domestic/index/{key}")
    except Exception as e:  # noqa: BLE001
        print("비교 지수 실패", key, e, file=sys.stderr)
        rows = []
    cache[key] = rows
    return key, rows


COIN_DAYS = {"5d": 7, "20d": 30, "60d": 90, "250d": 365}


def spans(rows, chg, typ):
    """하루·1주·1개월·3개월·1년 등락률. 주식은 거래일 수(5·20·60·250), 쉬는 날이 없는 코인은 달력 날짜(7·30·90·365일)로 견준다"""
    out = {"1d": chg(1)}
    for k, n in COIN_DAYS.items():
        if typ != "coin":
            out[k] = chg(int(k[:-1]))
            continue
        day = (datetime.fromisoformat(rows[-1][0]) - timedelta(days=n)).strftime("%Y-%m-%d") if rows else ""
        base = next((r for r in reversed(rows) if r[0] <= day), None)
        late = base and (datetime.fromisoformat(day) - datetime.fromisoformat(base[0])).days > 3
        out[k] = pct(rows[-1][1], base[1]) if base and not late else None
    return out


def one(it, status, cache, bench_cache):
    iid = it["id"]
    old = cache.get(iid, {})
    MISS.clear()
    ok_at = dict(old.get("ok") or {})
    info = {}
    try:
        info = basic(it)
    except Exception as e:  # noqa: BLE001
        print("기본 정보 실패", iid, e, file=sys.stderr)
        miss("기본 정보", e)
    try:
        rows = prices(it)
        if not rows and old.get("rows"):
            raise RuntimeError("시세 응답이 비어 있음")
    except Exception as e:  # noqa: BLE001
        print("시세 실패", iid, e, file=sys.stderr)
        miss("시세", e)
        rows = old.get("rows", [])
    chg_basis = None
    if it["type"] == "kr":   # 저녁 거래가 섞이기 전의 정규장 마감 값으로 (추세·급등락·등락률 모두 같은 값을 쓰게 맨 앞에서)
        shut = krclose.load()
        rows = krclose.fix_rows(rows, iid, shut)
        v = shut[0].get(iid)
        if v and info.get("q") and info["q"]["d"] == shut[1]:
            info["q"].update(px=v[0], r=v[1])
        chg_basis = "regular_close" if v else krclose.phase()
    news = news_for(it, old.get("news", [])) if status == "current" else old.get("news", [])
    disc = old.get("disc", [])
    try:
        if it["type"] == "kr":
            start = (datetime.now(KST) - timedelta(days=KEEP if not disc else 60)).strftime("%Y%m%d")
            got = dart(it["name"], start)
            if not got and any(x["d"].replace("-", "") >= start for x in disc):
                raise RuntimeError("DART 가 빈 목록을 보냄(지난번에는 있던 공시가 안 옴)")
            seen = {x["u"] for x in got}
            disc = sorted(got + [x for x in disc if x["u"] not in seen], key=lambda x: x["d"], reverse=True)
        elif it["type"] == "us":
            if not it.get("cik"):
                it["cik"] = cik_of(it.get("ticker") or it["id"].split(".")[0])
            if it.get("cik"):
                disc = sec(int(it["cik"]))
    except Exception as e:  # noqa: BLE001
        print("공시 실패", iid, e, file=sys.stderr)
        miss("공시", e)
    flows = []
    if it["type"] == "kr":
        try:
            flows = flows_kr(iid, old.get("flows"))
        except Exception as e:  # noqa: BLE001
            print("수급 실패", iid, e, file=sys.stderr)
            miss("수급", e)
            flows = old.get("flows", [])
    extra = None
    if it["id"] == "XRP":
        try:
            extra = xrp_extra()
        except Exception as e:  # noqa: BLE001
            print("XRP 추가 지표 실패", e, file=sys.stderr)
            miss("XRP 추가 지표", e)
    body = old.get("disc_body", {})
    if it["type"] == "kr" and status == "current":
        try:
            body = disc_bodies(disc, body)
        except Exception as e:  # noqa: BLE001
            print("공시 본문 실패", iid, e, file=sys.stderr)
            miss("공시 본문", e)
    am_body = old.get("disc_amend", {})
    if it["type"] == "kr" and status == "current":
        try:
            am_body = amend_bodies(disc, am_body)
        except Exception as e:  # noqa: BLE001
            print("정정 원문 실패", iid, e, file=sys.stderr)
            miss("정정 원문", e)
    used = {"시세": bool(rows), "뉴스": bool(news), "공시": bool(disc), "수급": bool(flows), "공시 본문": bool(body), "정정 원문": bool(am_body)}
    hold = holds(it, ok_at, used)
    now_ = datetime.now(KST).isoformat(timespec="minutes")
    ok_at.update({f: now_ for f in ("기본 정보", "시세", "뉴스", "공시", "수급") if f not in {m[0] for m in MISS}})
    cache[iid] = {"rows": rows, "news": news, "disc": disc, "flows": flows, "disc_body": body, "disc_amend": am_body, "ok": ok_at}
    am_alert, am_out, am_deals = [], None, []
    if it["type"] == "kr":
        disc = amend.chains(disc, am_body)  # 각 줄에 'am'(정정 차수·정정요구·정정사항) 칸, 캐시에는 원래 목록만
        cut90 = (datetime.now(KST) - timedelta(days=90)).strftime("%Y-%m-%d")
        am_alert, am_deals = amend.alerts(disc, cut90), amend.deals(disc, am_body, cut90)
        if disc:
            am_out = amend.outside(disc, DISC_SHOW, dict(LINKS["kr"](it))["DART 전자공시"])
    bkey, bench = bench_for(it, info, bench_cache)
    tr = trend(rows)
    moves = big_moves(rows, bench, news, disc, flows, it["type"], it["name"].split(" (")[0], it.get("q_ko", []) + it.get("q_en", []) + (["XRP", "리플", "Ripple"] if it["type"] == "coin" else []))
    reps = apply_read(cluster_news(news, subject_names(it)))
    if tr:
        try:  # 📈 RSI·OBV 정량 인사이트 (collector/techins.py)
            src = {"kr": f"https://m.stock.naver.com/domestic/stock/{it['id']}/total", "us": f"https://m.stock.naver.com/worldstock/stock/{it['id']}/total"}.get(
                it["type"], f"https://api.exchange.coinbase.com/products/{it['id']}-USD/candles?granularity=86400")
            nk = datetime.now(KST)
            ny = datetime.now(timezone(timedelta(hours=-5)))  # 뉴욕(겨울 기준, 여름엔 한 시간 일찍 닫혀도 정규장 끝난 뒤라 문제없음)
            partial = bool(rows) and ((it["type"] == "kr" and rows[-1][0] == nk.strftime("%Y-%m-%d") and nk.hour * 60 + nk.minute < 15 * 60 + 40)
                                      or (it["type"] == "us" and rows[-1][0] == ny.strftime("%Y-%m-%d") and ny.hour * 60 + ny.minute < 16 * 60 + 10))
            cut5 = rows[-techins.EVENT_DAYS][0] if len(rows) >= techins.EVENT_DAYS else ""
            key = [{"d": x["d"], "t": x.get("t", ""), "u": x.get("u", ""), "lv": x.get("lv", 0)} for x in disc if x.get("key") and x.get("d", "") >= cut5]
            c7 = (NOW - timedelta(days=7)).isoformat()
            bad7 = sum(1 for n in reps if n.get("subj", 1) and n["time"] >= c7 and n["sent"] < 0) + sum(1 for x in key if x["lv"] < 0)
            tr["tech"] = techins.analyze(rows, it["type"], tr.get("pos52"), src, partial, {"key": key, "bad": bad7, "since": cut5}, tr.get("label"))
        except Exception as e:  # noqa: BLE001
            print("RSI·OBV 인사이트 실패", iid, e, file=sys.stderr)
    sig = signals(rows, tr, reps, disc, flows, moves, extra, it["type"])
    c = [r[1] for r in rows]

    q = info.get("q") if it["type"] in ("kr", "us") else None
    if q and rows and rows[-1][0] == q["d"]:
        # 오늘 종가는 정규장 공식 값으로 (차트 마지막 값은 시간외 거래가 섞임)
        c[-1] = int(q["px"]) if q["px"] == int(q["px"]) else q["px"]
        rows[-1][1] = c[-1]

    def chg(n):
        if n == 1 and q and rows and rows[-1][0] == q["d"]:
            return round(q["r"], 2)  # 화면 시세 표와 같은 공식 등락률(배당락 기준가 반영)
        return pct(c[-1], c[-1 - n]) if len(c) > n else None
    rep = []
    if it["type"] == "kr":
        try:
            R = json.loads((D / "research.json").read_text(encoding="utf-8"))
            rep = [{"d": r[5], "t": r[3], "s": r[4]} for r in R["items"] if r[7] == iid][:15]
        except Exception:  # noqa: BLE001
            pass
    cut7, cut30 = (NOW - timedelta(days=7)).isoformat(), (NOW - timedelta(days=30)).isoformat()
    # 같은 사건은 한 건으로, 종목이 주인공이 아닌 간접 기사는 호재·악재 개수에서 뺀다
    core = [r for r in reps if r.get("subj", 1)]
    bal = {k: [sum(1 for n in core if n["time"] >= cut and n["sent"] > 0), sum(1 for n in core if n["time"] >= cut and n["sent"] < 0),
               sum(1 for n in reps if n["time"] >= cut)] for k, cut in (("d7", cut7), ("d30", cut30))}
    hold_ret = None
    if it.get("since") and c:
        base = next((r[1] for r in rows if r[0] >= it["since"]), None)
        endp = next((r[1] for r in reversed(rows) if r[0] <= it["until"]), None) if it.get("until") else None
        hold_ret = {"since": it["since"], "until": it.get("until"), "from_since": pct(endp or c[-1], base) if base else None,
                "after": pct(c[-1], endp) if endp else None}
    out = {"id": iid, "type": it["type"], "name": it["name"], "status": status, "cfg": it, "memo": it.get("memo", ""), "mk": info.get("mk"), "bench": bkey,
           "last": c[-1] if c else None, "date": rows[-1][0] if rows else None,
           "chg": spans(rows, chg, it["type"]), "chg_basis": chg_basis,
           "trend": tr, "signals": sig, "moves": moves[:25], "hold": hold_ret, "missing": hold,
           "chart": [[r[0], r[1], r[2]] for r in rows[-260:]],
           "news": [dict({k: n.get(k) for k in ("t", "u", "s", "time", "sent", "g", "b", "subj", "mix", "sent_rule")},
                         rel=[{"t": x["t"], "u": x["u"], "s": x["s"]} for x in n["_rel"][:8]], reln=len(n["_rel"])) for n in reps[:120]],
           "bal": bal, "disc": disc[:DISC_SHOW], "reports": rep,
           "amend_alert": am_alert, "amend_out": am_out, "deals": am_deals, "briefing_lines": amend.voice(am_alert, am_out, am_deals),
           "flows": flows[-260:], "nps": nps_of(iid) if it["type"] == "kr" else None, "extra": extra, "links": LINKS[it["type"]](it)}
    out["say"] = voice.watch_say(out, tuple(amend.GRADE_KO.values()))  # 음성용 문장(브리핑·종목 🔊 가 같이 써요)
    print(it["name"], "시세", len(rows), "뉴스", len(news), "공시", len(disc), "급등락", len(moves), "신호", len(sig), tr.get("label"), flush=True)
    return out


def apply_edit(cfg):
    """화면에서 바꾼 목록(WATCH_LIST)을 docs/watch_list.json에 반영. 예전 설정(cik 등)은 이어받는다"""
    raw = os.environ.get("WATCH_LIST", "").strip()
    if not raw:
        return cfg
    try:
        new = json.loads(raw)
    except ValueError:
        print("[목록 무시] JSON이 아님", file=sys.stderr)
        return cfg
    known = {x["id"]: x for s in ("past", "current") for x in cfg.get(s, [])}
    today = datetime.now(KST).strftime("%Y-%m-%d")

    def clean(x, status):
        if not isinstance(x, dict):
            return None
        iid, typ, name = str(x.get("id", ""))[:20], x.get("type"), str(x.get("name", ""))[:40]
        ok = {"kr": r"[0-9A-Z]{6}", "us": r"[A-Z0-9.\-]{1,12}", "coin": r"[A-Z0-9]{2,10}"}.get(typ)
        if not ok or not re.fullmatch(ok, iid) or not name:
            return None
        o = dict(known.get(iid, {}))
        o.pop("adm", None)  # 관리자 목록 표시는 매번 새로 받은 대로
        o.update({k: v for k, v in x.items() if k in ("id", "type", "name", "memo", "q_ko", "q_en", "ticker", "cik", "since", "until", "adm") and v not in (None, "", [])})
        o["since"] = o.get("since") or today
        if status == "current":
            o.pop("until", None)
        else:
            o["until"] = o.get("until") or today
        return o
    # 사용자마다 자기 목록(최대 12개)이 있고, 워커가 모두 합친 종목(최대 30개)을 넘겨 준다 (2026-12-14)
    cur = [c for c in (clean(x, "current") for x in new.get("current", [])) if c][:30]
    ids = {c["id"] for c in cur}
    past = [c for c in (clean(x, "past") for x in new.get("past", [])) if c and c["id"] not in ids][:60]
    cfg = {"start": cfg.get("start", "2026-12-04"), "note": cfg.get("note", ""), "current": cur, "past": past}
    print("목록 바꿈: 감시", [c["name"] for c in cur], "삭제", [c["name"] for c in past], flush=True)
    return cfg


RAW_AUDIO = "https://raw.githubusercontent.com/shbaek126-arch/invest-board/audio-track/track.mp3"
VOICE = os.environ.get("BRIEF_VOICE") or "ko-KR-SunHiNeural"  # 다른 브리핑과 같은 선희 목소리


def brief_script(items):
    """종목 감시 음성 대본 (자연스러운 말투)"""
    L = ["종목 감시 브리핑이에요."]
    cur = [i for i in items if i.get("status") == "current"]
    if any((i.get("cfg") or {}).get("adm") for i in cur):  # 여러 사람 종목이 섞이면 관리자 목록만 (보이토스 브리핑용)
        cur = [i for i in cur if (i.get("cfg") or {}).get("adm")]
    L += [(x.get("say") or voice.watch_say(x, tuple(amend.GRADE_KO.values())))["para"] for x in cur]
    return " ".join(L)


def brief_audio(text):
    """선희 목소리 mp3 -> /tmp/track-audio/track.mp3 (watch.yml이 audio-track 브랜치에 덮어쓴다)"""
    try:
        import asyncio
        import edge_tts
    except Exception:  # noqa: BLE001
        return None
    out = Path("/tmp/track-audio")
    out.mkdir(parents=True, exist_ok=True)
    t = text.replace("%", "퍼센트").replace("·", ", ").replace("→", "에서 ").replace("~", "에서 ")
    t = re.sub(r"\$\s?([\d.,]+)", r"\1 달러", t)
    t = re.sub(r"(\d{1,2})/(\d{1,2})", lambda m: f"{int(m[1])}월 {int(m[2])}일", t)
    t = re.sub(r"-(\d)", r"마이너스 \1", t)
    t = re.sub(r"[()\[\]]", " ", t)
    try:
        from ttsnorm import paced  # 문장마다 고른 속도로 (2026-12-06)
        asyncio.run(paced([x for x in re.split(r"\n\s*\n", t) if x.strip()] or [t], out / "track.mp3", VOICE))
        return RAW_AUDIO
    except Exception as e:  # noqa: BLE001
        print("[실패] 음성", e, file=sys.stderr)
        return None


def main():
    cfg = apply_edit(json.loads((D / "watch_list.json").read_text(encoding="utf-8")))
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        cache = {}
    READ.update(read_sent())
    failed = []
    bench_cache = {}
    items = []
    for status in ("current", "past"):
        for it in cfg.get(status, []):
            try:
                items.append(one(it, status, cache, bench_cache))
            except Exception as e:  # noqa: BLE001
                print("[실패]", it.get("name"), e, file=sys.stderr)
                failed.append({"id": it.get("id"), "name": it.get("name"), "status": "미확인", "reason": why_of(e), "resolved": False,
                               "as_of_timestamp": NOW.isoformat(timespec="seconds"), "max_age_hours": 2, "source_tier": "aggregator_api", "source_url": None})
    (D / "watch_list.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    keep = {it["id"] for s in ("current", "past") for it in cfg.get(s, [])}
    cache = {k: v for k, v in cache.items() if k in keep}
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    script = brief_script(items)
    kst = NOW.astimezone(timezone(timedelta(hours=9)))
    brief = {"script": script, "date": kst.strftime("%Y-%m-%d"), "time": kst.strftime("%H:%M"), "audio": brief_audio(script)}
    OUT.write_text(json.dumps({"updated": NOW.isoformat(timespec="seconds"), "start": cfg.get("start", ""), "items": items, "failed": failed, "brief": brief}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", len(items))


if __name__ == "__main__":
    main()
