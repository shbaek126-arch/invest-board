"""뉴스 흐름 인사이트 (무료, 키워드 통계 기반) -> docs/insights.json

분류(국내주식/미국주식/가상자산)마다:
  - 뉴스량: 최근 6시간 vs 그 전 18시간의 시간당 평균
  - 분위기: 긍정/부정 단어가 들어간 기사 비율
  - 많이 언급된 종목: 종목·코인 이름이 나온 기사 수 (최근 24시간)
  - 떠오르는 키워드: 최근 6시간에 평소보다 많이 나온 단어
  - 주요 헤드라인: 속보·많이 언급된 종목 위주 최신 기사
"""
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import newsnoise
from excerpt import text as full_text

DOCS = Path(__file__).resolve().parent.parent / "docs"
CATS = ["국내주식", "미국주식", "가상자산"]

POS = re.compile(r"상승|급등|강세|반등|돌파|신고가|최고치|사상 최고|순매수|호재|유입|랠리|훈풍|흑자|상향|기대감|회복|"
                 r"\b(surge[sd]?|soar(s|ed)?|rall(y|ies|ied)|gain(s|ed)?|jump(s|ed)?|record high|inflows?|bullish|rebound(s|ed)?)\b", re.I)
NEG = re.compile(r"하락|급락|약세|폭락|하회|우려|순매도|청산|유출|악재|적자|하향|경고|불안|위기|해킹|소송|제재|"
                 r"\b(fall(s|en)?|fell|drop(s|ped)?|slump(s|ed)?|plunge[sd]?|selloff|sell-off|outflows?|bearish|tumble[sd]?|slide[sd]?|hack(ed)?|lawsuit)\b", re.I)
STOP = set("""속보 단독 긴급 기자 뉴스 오늘 내일 어제 지난 이번 관련 대한 위해 통해 대해 따르면 밝혔다 했다 있다 없다 것으로 것이 하는 했다고 있는
이날 전날 현지시간 오전 오후 이상 이하 가운데 가능성 전망 예상 분석 발표 보도 확인 진행 시장 투자 투자자 기업 회사 정부 미국 한국 중국 일본
국내 해외 규모 시간 일시 오늘의 주간 이번주 게시판 종목 증시 주가 주식 코인 가상자산 암호화폐 지수 거래 매수 매도 속보 사진 영상 공시 단독
포인트 달러 억원 조원 만원 퍼센트 기준 대비 전년 전일 최근 현재 올해 내년 작년 주요 일부 계속 다시 사실 모든 가장 매우 이후 이전 동안 함께
the and for with that this from are was were has have its will been after over into amid says said new more than about as at by of on to in is a an""".split())
SUFFIX = re.compile(r"(으로서|으로써|에서는|에서도|으로는|이라는|라는|에게|에서|으로|까지|부터|보다|처럼|이며|이고|하고|에는|에도|와의|과의|은|는|이|가|을|를|의|에|도|로|와|과|만|며)$")
TOKEN = re.compile(r"[가-힣]{2,10}|[A-Za-z][A-Za-z0-9&\-]{2,14}")


def load(name):
    try:
        return json.loads((DOCS / name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def kpat(name):
    """한글 이름은 짧으면 앞뒤가 한글이 아닐 때만, 1글자 이름은 제외"""
    if len(name) < 2:
        return None
    if re.fullmatch(r"[A-Za-z0-9 .&-]+", name):
        return r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])" if len(name) >= 3 else None
    if len(name) <= 2:
        return r"(?<![가-힣])" + re.escape(name) + r"(?![가-힣])"
    return re.escape(name)


def entities():
    """(분류, 표시이름, 키, [정규식 조각들])"""
    ents = []
    kr = load("market/kr.json").get("rows", [])[:400]
    for code, name, *_ in kr:
        if re.search(r"우[A-C]?$|\(.*\)$", name):  # 우선주 제외
            continue
        p = kpat(name)
        if p:
            ents.append(("국내주식", name, "kr:" + code, [p]))
    krnames = {n for _, n, *_ in kr}
    us = load("market/us.json").get("rows", [])[:400]
    for rc, sym, name, *_ in us:
        base = re.sub(r"\s*(ADR|클래스\s*\w|보통주)$", "", name)
        if base in krnames or base in {"나스닥", "가스", "뉴욕"}:
            continue
        pats = [p for p in [kpat(re.sub(r"\s*(ADR|클래스\s*\w|보통주)$", "", name))] if p]
        if len(sym) >= 3 and sym.isupper():
            pats.append(r"(?<![A-Za-z0-9])" + re.escape(sym) + r"(?![A-Za-z0-9])")
        if pats:
            ents.append(("미국주식", name, "us:" + rc, pats))
    for market, kname, ename in load("market/coins.json").get("rows", []):
        sym = market[4:]
        pats = [p for p in [kpat(kname)] if p]
        if len(sym) >= 3:
            pats.append(r"(?<![A-Za-z0-9])" + re.escape(sym) + r"(?![A-Za-z0-9])")
        if len(ename) >= 5:
            pats.append(r"(?i:" + re.escape(ename) + r")")
        if pats:
            ents.append(("가상자산", kname, "coin:" + market, pats))
    return [(c, n, k, re.compile("|".join(p))) for c, n, k, p in ents]


def tokens(text):
    out = set()
    for t in TOKEN.findall(text):
        t = SUFFIX.sub("", t) if re.match(r"[가-힣]", t) else t
        if len(t) >= 2 and t.lower() not in STOP and t not in STOP and not t.isdigit() and not POS.fullmatch(t) and not NEG.fullmatch(t):
            out.add(t)
    return out


# ---------- 산업 흐름 ----------
SECTORS = [
    ("AI·인공지능", r"인공지능|(?<![A-Za-z])AI(?![A-Za-z])|생성형|LLM|챗GPT|ChatGPT|오픈AI|OpenAI|앤트로픽|Anthropic|AI 에이전트|agentic|artificial intelligence"),
    ("반도체", r"반도체|HBM|D램|DRAM|낸드|NAND|파운드리|foundry|semiconductor|chipmaker|(?<![A-Za-z])chips?(?![A-Za-z])|TSMC|GPU"),
    ("데이터센터·전력망", r"데이터센터|data cent(er|re)|전력망|송전|변압기|전력기기|전선|power grid|전력 수요|하이퍼스케일|hyperscaler"),
    ("원전·SMR", r"원전|원자력|SMR|소형모듈원자로|nuclear|우라늄|uranium"),
    ("신재생·ESS", r"태양광|풍력|재생에너지|신재생|solar|wind power|renewable|(?<![A-Za-z])ESS(?![A-Za-z])|에너지저장"),
    ("수소·연료전지", r"수소|연료전지|수전해|넥쏘|암모니아 발전|청정수소|그린수소|블루수소|hydrogen|fuel cell|electrolyz"),
    ("2차전지", r"2차전지|이차전지|배터리|양극재|음극재|리튬|전고체|batter(y|ies)|lithium"),
    ("전기차·자율주행", r"전기차|(?<![A-Za-z])EVs?(?![A-Za-z])|자율주행|로보택시|FSD|robotaxi|autonomous|electric vehicle"),
    ("로봇", r"로봇|휴머노이드|robot|humanoid|옵티머스"),
    ("방산", r"방산|방위산업|미사일|전투기|자주포|레드백|국방비|defen[cs]e (stock|spending|contract|compan)|military|missile|록히드|Lockheed"),
    ("조선·해운", r"조선|선박|LNG선|해운|shipbuild|shipping|마스가|MASGA"),
    ("우주항공", r"우주|위성|발사체|스페이스X|SpaceX|satellite|aerospace|항공우주"),
    ("양자컴퓨터", r"양자|퀀텀|quantum"),
    ("바이오·제약", r"바이오|제약|신약|임상|FDA|비만약|비만치료제|위고비|GLP-?1|항체|biotech|pharma|clinical trial"),
    ("헬스케어·의료기기", r"의료기기|헬스케어|healthcare|medical device"),
    ("금융·은행·보험", r"은행|증권사|보험사|금융지주|밸류업|(?<![A-Za-z])banks?(?![A-Za-z])|insurer|lender"),
    ("스테이블코인·토큰화", r"스테이블코인|stablecoin|토큰화|tokeniz|(?<![A-Za-z])RWA(?![A-Za-z])|토큰증권|원화 코인|비트코인 ETF|현물 ETF|crypto ETF|bitcoin ETF"),
    ("금·원자재·유가", r"금값|금 가격|국제 금|금 시세|구리|은값|원자재|(?<![A-Za-z])gold(?![A-Za-z])|silver|copper|commodit|원유|유가|oil price|crude"),
    ("부동산·리츠", r"부동산|리츠|REIT|아파트|집값|real estate|housing"),
    ("소프트웨어·보안", r"소프트웨어|클라우드|SaaS|cloud|software|사이버보안|cybersecurity|보안 기업"),
    ("엔터·콘텐츠·게임", r"엔터테인먼트|K-?팝|K-?pop|콘텐츠|웹툰|게임주|게임사|신작 게임|video game|gaming|넷플릭스|Netflix|하이브(?!리드)"),
    ("소비재·화장품·식품", r"화장품|K-?뷰티|식품|라면|K-?푸드|소비재|면세|consumer stocks|retail sales"),
    ("건설·인프라", r"건설|인프라|infrastructure|(?<!에코)플랜트"),
    ("통신", r"이동통신|통신3사|통신사업|5G|6G|telecom"),
]
RULES = 2   # 분류 규칙 판. SECTORS 나 newsnoise 를 크게 바꾸면 올려요
SECTOR_RX = [(n, re.compile(p, re.I)) for n, p in SECTORS]
KST = timezone(timedelta(hours=9))


def is_tg(i):
    """텔레그램 글인지. 옮겨 온 기사는 주소가 언론사 원문이라서 id 로 알아봐요."""
    return str(i.get("id", "")).startswith("tg:")


def sectors_of(text, title=None):
    """title 을 안 주면 text 를 제목으로 봐요. 글자만 겹치는 말과 사고 기사의 장소 이름은 newsnoise 가 지워요."""
    s = newsnoise.clean(text, text if title is None else title)
    return [n for n, rx in SECTOR_RX if rx.search(s)]


def sector_stats(news, now):
    t24, t72 = now - timedelta(hours=24), now - timedelta(hours=72)
    hist_path = DOCS / "sector_history.json"
    try:
        hist = json.loads(hist_path.read_text(encoding="utf-8"))
    except Exception:
        hist = {"days": {}}
    # 하루(한국 날짜) 단위 집계: 뉴스 파일에는 최근 72시간만 있으므로 큰 값만 기록해 쌓는다
    day_tot, day_sec = Counter(), defaultdict(Counter)
    tagged = []
    for i in news:
        t = datetime.fromisoformat(i["time"])
        if t < t72 or i.get("market") not in ("국내주식", "미국주식", "가상자산", "경제", "부동산"):
            continue  # 정치·사회 같은 일반 뉴스는 산업 흐름 집계에서 뺀다
        secs = sectors_of(full_text(i), i["title"])
        d = t.astimezone(KST).strftime("%Y-%m-%d")
        day_tot[d] += 1
        for s in secs:
            day_sec[d][s] += 1
        tagged.append((i, t, secs))
    for d, tot in day_tot.items():
        cur = hist["days"].get(d, {"total": 0, "s": {}})
        # 분류 규칙이 바뀐 날에는 기사가 60% 넘게 남아 있는 날만 새 규칙으로 다시 세요(잘못 부푼 값이 평소 비중에 남지 않게)
        if tot >= cur.get("total", 0) * (1 if hist.get("rules") == RULES else 0.6):
            hist["days"][d] = {"total": tot, "s": dict(day_sec[d])}
    keep = sorted(hist["days"])[-400:]
    hist["days"] = {d: hist["days"][d] for d in keep}
    hist["rules"] = RULES
    hist_path.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    days = keep[-14:]
    today = now.astimezone(KST).strftime("%Y-%m-%d")
    recent = [x for x in tagged if x[1] >= t24]
    older = [x for x in tagged if x[1] < t24]
    n_recent, n_older = max(len(recent), 1), max(len(older), 1)

    try:
        inst = json.loads((DOCS / "institutions.json").read_text(encoding="utf-8")).get("items", [])
    except Exception:
        inst = []
    t7 = (now - timedelta(days=7)).isoformat()
    inst = [i for i in inst if i["time"] >= t7]
    inst_tag = [(i, sectors_of(i["title"])) for i in inst]

    out = []
    for name, _ in SECTORS:
        r_items = [i for i, t, s in recent if name in s]
        o_cnt = sum(1 for _, _, s in older if name in s)
        share_r = len(r_items) / n_recent * 100
        past = [hist["days"][d] for d in days if d != today and hist["days"][d]["total"] >= 30]
        if len(past) >= 3:
            share_b = sum(p["s"].get(name, 0) for p in past) / max(sum(p["total"] for p in past), 1) * 100
        else:
            share_b = o_cnt / n_older * 100
        change = round((share_r + 0.2) / (share_b + 0.2), 2)
        press = {i["source"] for i in r_items if not is_tg(i)}
        tele = {i["source"] for i in r_items if is_tg(i)}
        insts = Counter(i["inst"] for i, s in inst_tag if name in s)
        srx = SECTOR_RX[[n for n, _ in SECTORS].index(name)][1]
        heads = sorted(r_items, key=lambda i: (not srx.search(newsnoise.clean(i["title"], i["title"])), is_tg(i), -datetime.fromisoformat(i["time"]).timestamp()))
        seen, hl = set(), []
        for i in heads:
            k = i["title"][:30]
            if k in seen:
                continue
            seen.add(k)
            hl.append({"title": i["title"], "url": i.get("url", ""), "source": i["source"], "time": i["time"]})
            if len(hl) >= 4:
                break
        spark = [round(hist["days"][d]["s"].get(name, 0) / max(hist["days"][d]["total"], 1) * 100, 2) for d in days]
        out.append({"name": name, "n24": len(r_items), "share": round(share_r, 2), "base": round(share_b, 2), "change": change,
                    "press": len(press), "tele": len(tele), "inst": sum(insts.values()),
                    "insts": [k for k, _ in insts.most_common(4)], "spark": spark, "headlines": hl})
    out.sort(key=lambda x: -(x["n24"] * min(x["change"], 4)))

    inst_counts = Counter(i["inst"] for i in inst)
    inst_secs = defaultdict(Counter)
    for i, s in inst_tag:
        for x in s:
            inst_secs[i["inst"]][x] += 1
    inst_list = [{"name": k, "count": c, "sectors": [s for s, _ in inst_secs[k].most_common(3)]} for k, c in inst_counts.most_common()]
    inst_heads = [{"title": i["title"], "url": i.get("url", ""), "inst": i["inst"], "time": i["time"], "sectors": s[:3]}
                  for i, s in inst_tag[:300] if s][:40]
    return {"days": days, "sectors": out, "inst": inst_list, "inst_heads": inst_heads, "inst_total": len(inst)}


def insight_history(news, ents):
    """시장별 하루(한국 날짜) 단위 기록: 뉴스 수, 긍정·부정 수, 종목 언급 수 -> docs/insight_history.json
    뉴스 파일에는 최근 72시간만 있으므로, 날마다 가장 많이 센 값을 남겨 1년치까지 쌓는다."""
    path = DOCS / "insight_history.json"
    try:
        hist = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        hist = {"days": {}}
    agg = defaultdict(lambda: defaultdict(lambda: {"n": 0, "pos": 0, "neg": 0, "m": Counter()}))
    for i in news:
        cat = i.get("market")
        if cat not in CATS:
            continue
        d = datetime.fromisoformat(i["time"]).astimezone(KST).strftime("%Y-%m-%d")
        a = agg[d][cat]
        text = full_text(i)
        p, n = bool(POS.search(text)), bool(NEG.search(text))
        a["n"] += 1
        a["pos"] += p and not n
        a["neg"] += n and not p
        seen = set()
        for ecat, name, key, rx in ents:
            if ecat == cat and name not in seen and rx.search(text):
                seen.add(name)
                a["m"][name] += 1
    for d, cats in agg.items():
        day = hist["days"].setdefault(d, {})
        for cat, a in cats.items():
            if a["n"] >= day.get(cat, {}).get("n", 0):
                day[cat] = {"n": a["n"], "pos": a["pos"], "neg": a["neg"], "m": dict(a["m"].most_common(40))}
    keep = sorted(hist["days"])[-400:]
    hist["days"] = {d: hist["days"][d] for d in keep}
    path.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    news = load("news.json").get("items", [])
    now = datetime.now(timezone.utc)
    t6, t24 = now - timedelta(hours=6), now - timedelta(hours=24)
    ents = entities()
    ent_names = {n for _, n, _, _ in ents}
    result = {"updated": now.isoformat(), "cats": {}}
    for cat in CATS:
        items = [i for i in news if i.get("market") == cat and datetime.fromisoformat(i["time"]) >= t24]
        recent = [i for i in items if datetime.fromisoformat(i["time"]) >= t6]
        older = [i for i in items if datetime.fromisoformat(i["time"]) < t6]
        # 분위기
        pos = neg = 0
        for i in recent:
            text = full_text(i)
            p, n = bool(POS.search(text)), bool(NEG.search(text))
            pos += p and not n
            neg += n and not p
        # 종목 언급
        mention = Counter()
        mention_recent = Counter()
        keys = {}
        for i in items:
            text = full_text(i)
            seen = set()
            for ecat, name, key, rx in ents:
                if ecat != cat or name in seen or not rx.search(text):
                    continue
                seen.add(name)
                mention[name] += 1
                keys[name] = (key, ecat)
                if datetime.fromisoformat(i["time"]) >= t6:
                    mention_recent[name] += 1
        top = [{"name": n, "key": keys[n][0], "kind": keys[n][1], "count": c, "recent": mention_recent[n]}
               for n, c in mention.most_common(10)]
        # 떠오르는 키워드
        rc, oc = Counter(), Counter()
        for i in recent:
            rc.update(tokens(i["title"]))
        for i in older:
            oc.update(tokens(i["title"]))
        rising = []
        for w, c in rc.most_common(200):
            if c < 2 or w in ent_names:
                continue
            base = (oc[w] / 18.0) * 6.0  # 같은 6시간 길이로 환산한 평소 수준
            score = (c + 1) / (base + 1)
            if score >= 1.5:
                rising.append({"word": w, "count": c, "score": round(score, 1)})
        rising.sort(key=lambda x: (-x["score"] * x["count"]))
        # 주요 헤드라인
        topnames = [t["name"] for t in top[:3]]
        cand = sorted(recent, key=lambda i: i["time"], reverse=True)
        cand.sort(key=lambda i: (not i.get("breaking"), not any(n in i["title"] for n in topnames)))
        seen_t, headlines = set(), []
        for i in cand:
            k = i["title"][:30]
            if k in seen_t:
                continue
            seen_t.add(k)
            headlines.append({"title": i["title"], "url": i.get("url", ""), "source": i["source"], "time": i["time"], "breaking": bool(i.get("breaking"))})
            if len(headlines) >= 5:
                break
        result["cats"][cat] = {
            "count6": len(recent),
            "rate_prev": round(len(older) / 18.0 * 6.0, 1),
            "pos": pos, "neg": neg, "neutral": len(recent) - pos - neg,
            "top": top, "rising": rising[:12], "headlines": headlines,
        }
        print(cat, len(recent), "pos", pos, "neg", neg, "top", [t["name"] for t in top[:5]], "rising", [r["word"] for r in rising[:6]])
    insight_history(news, ents)
    result["industry"] = sector_stats(news, now)
    print("산업", [(x["name"], x["n24"], x["change"]) for x in result["industry"]["sectors"][:8]])
    (DOCS / "insights.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
