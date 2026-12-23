"""보이토스 종합 분석 (예전 이름 한결) (AI 없이, 무료).

보드에 쌓인 자료(주가·테마, 수급, 증권사 리포트, 뉴스, 세계 기관, XRP)를 한데 묶어
- 시장 온도계
- 산업 순환 지도와 산업 흐름표 (주가·리포트·뉴스 세 렌즈)
- 돈의 흐름
- 증권사 관심 이동 (업종·종목)
- 자료 창고 (무엇이 얼마나 쌓였나)
를 docs/hangyeol.json 으로 만든다. 1시간마다 뉴스 음성 작업과 함께 돈다.
"""
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "docs"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
TODAY = NOW.astimezone(KST).date()

# 테마 분야(14개) ↔ 증권사 산업 리포트 업종 ↔ 뉴스 분야
GMAP = {
    "반도체": (["반도체", "전기전자", "디스플레이"], ["반도체"]),
    "2차전지·전기차": ([], ["2차전지", "전기차·자율주행"]),
    "AI·소프트웨어": (["IT", "인터넷포탈"], ["AI·인공지능", "소프트웨어·보안", "양자컴퓨터"]),
    "로봇·자동화": (["기계"], ["로봇"]),
    "자동차·모빌리티": (["자동차", "자동차부품", "타이어"], ["전기차·자율주행"]),
    "전력·원전·에너지": (["에너지", "유틸리티"], ["원전·SMR", "데이터센터·전력망", "신재생·ESS"]),
    "우주·방산·조선": (["조선", "해운"], ["우주항공", "방산", "조선·해운"]),
    "바이오·헬스케어": (["제약", "바이오"], ["바이오·제약", "헬스케어·의료기기"]),
    "금융·핀테크·코인": (["은행", "증권", "보험", "금융", "지주회사"], ["금융·은행·보험", "스테이블코인·토큰화"]),
    "통신·IT기기": (["통신", "휴대폰"], []),
    "소재·건설·산업재": (["건설", "철강금속", "석유화학"], ["건설·인프라", "금·원자재·유가"]),
    "게임·콘텐츠·레저": (["게임", "미디어", "여행", "항공운송"], ["엔터·콘텐츠·게임"]),
    "소비·유통·농식품": (["음식료", "화장품", "유통", "섬유의류"], ["소비재·화장품·식품"]),
}


def load(name, default=None):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def r1(v, n=1):
    return None if v is None else round(v, n)


def d8(s):
    s = str(s).replace("-", "").replace(".", "")[:8]
    return datetime.strptime(s, "%Y%m%d").date()


# ---------- 산업 ----------
def sectors(perf, research, ins):
    gs = [x["r"] for g, x in perf["groups"].items() if g in GMAP]
    avg = [sum(r[i] for r in gs if r[i] is not None) / max(1, sum(1 for r in gs if r[i] is not None)) for i in range(5)]
    items = research["items"]
    cut90, cut180 = TODAY - timedelta(days=90), TODAY - timedelta(days=180)
    rep_now, rep_prev = Counter(), Counter()
    for it in items:
        if it[1] != "산업":
            continue
        try:
            d = d8(it[5])
        except Exception:
            continue
        if d >= cut90:
            rep_now[it[2]] += 1
        elif d >= cut180:
            rep_prev[it[2]] += 1
    news = {s["name"]: s for s in (ins.get("industry") or {}).get("sectors", [])}
    out = []
    for g, x in perf["groups"].items():
        if g not in GMAP:
            continue
        rk, nk = GMAP[g]
        r = x["r"]
        rel = [None if a is None else a - b for a, b in zip(r, avg)]
        now_c = sum(rep_now[k] for k in rk)
        prev_c = sum(rep_prev[k] for k in rk)
        rep_chg = None if not rk or prev_c < 5 else (now_c / prev_c - 1) * 100
        sh = sum(news[k]["share"] for k in nk if k in news)
        base = sum(news[k]["base"] for k in nk if k in news)
        news_chg = None if not nk or base <= 0 else (sh / base - 1) * 100
        x1, y1 = rel[4], rel[1]  # 1년, 1개월 (전체 분야 평균 대비)
        if x1 is None or y1 is None:
            phase = "판단 보류"
        elif x1 >= 0 and y1 >= 0:
            phase = "주도"
        elif x1 >= 0:
            phase = "쉬어 가는 주도"
        elif y1 >= 0:
            phase = "회복 시도"
        else:
            phase = "소외"
        # 기준을 바꾸면 화면 설명(index.html lensHelp, read_guide.json 렌즈)도 함께 바꿔요
        lens = [
            ("주가", y1 is not None and y1 > 0),
            ("리포트", rep_chg is not None and rep_chg >= 15),
            ("뉴스", news_chg is not None and news_chg >= 15),
        ]
        out.append({
            "name": g, "r": [r1(v) for v in r], "rel": [r1(v) for v in rel], "breadth": x.get("b"),
            "phase": phase, "rep": [now_c, prev_c], "rep_chg": r1(rep_chg, 0), "news_share": r1(sh), "news_chg": r1(news_chg, 0),
            "lens": [k for k, ok in lens if ok],
        })
    for s in out:
        s["say"] = sector_say(s)
    out.sort(key=lambda s: (-(len(s["lens"])), -(s["rel"][1] or -999)))
    return out, [r1(v) for v in avg]


def sector_say(s):
    r, rel = s["r"], s["rel"]
    bits = []
    ph = {"주도": "1년도 1개월도 다른 분야 평균보다 강한 주도 분야예요",
          "쉬어 가는 주도": "1년은 다른 분야보다 강했지만 최근 1개월은 쉬어 가고 있어요",
          "회복 시도": "1년은 약했지만 최근 1개월은 다른 분야보다 강해 회복을 시도하고 있어요",
          "소외": "1년도 1개월도 다른 분야보다 약한 소외 구간이에요"}.get(s["phase"])
    if ph:
        bits.append(ph)
    if s["rep_chg"] is not None and abs(s["rep_chg"]) >= 15:
        bits.append(f"증권사 산업 리포트가 앞 3개월보다 {abs(int(s['rep_chg']))}% {'늘었어요' if s['rep_chg'] > 0 else '줄었어요'}")
    if s["news_chg"] is not None and abs(s["news_chg"]) >= 15:
        bits.append(f"오늘 뉴스 관심은 평소보다 {abs(int(s['news_chg']))}% {'높아요' if s['news_chg'] > 0 else '낮아요'}")
    if len(s["lens"]) == 3:
        bits.append("주가·리포트·뉴스 세 렌즈가 모두 켜졌어요")
    return ". ".join(bits) + "." if bits else ""


# ---------- 돈의 흐름 ----------
def money(flows):
    out = {}
    names = [("외국인", 2), ("기관", 3), ("연기금", 4), ("개인", 1)]
    for m in ("KOSPI", "KOSDAQ"):
        rows = flows["investors"].get(m) or []
        t = {}
        for nm, c in names:
            v = {}
            for lab, n in (("1주", 5), ("1개월", 20), ("3개월", 60), ("6개월", 120), ("1년", 250)):
                rr = rows[-n:]
                v[lab] = round(sum(x[c] for x in rr if x[c] is not None)) if len(rr) >= min(n, 5) else None
            sg, k = 0, 0
            for x in reversed(rows):
                s = 1 if x[c] > 0 else -1 if x[c] < 0 else 0
                if k == 0:
                    sg = s
                if s != sg or s == 0:
                    break
                k += 1
            v["streak"] = k * sg
            t[nm] = v
        out[m] = t
    dep = flows.get("deposit") or []
    dd = {}
    if dep:
        z = dep[-1]
        for lab, n in (("1주", 5), ("1개월", 20), ("3개월", 60), ("6개월", 120), ("1년", 250)):
            if len(dep) > n:
                a = dep[-1 - n]
                dd[lab] = {"예탁금": r1((z[1] / a[1] - 1) * 100) if a[1] else None,
                           "신용": r1((z[3] / a[3] - 1) * 100) if a[3] else None}
        dd["now"] = {"date": z[0], "예탁금": z[1], "신용": z[3]}
        dd["spark"] = [[x[0], x[1], x[3]] for x in dep[-120:]]
    out["deposit"] = dd
    return out


# ---------- 온도계 ----------
def clamp(v):
    return max(0, min(100, round(v)))


def thermo(perf, mon, ih, themes, upto=None, shock=None, bench=None):
    """upto·shock·bench 를 주면 지난 날 온도를 다시 계산할 때 쓴다 (thermo_hist)."""
    b = bench or perf["bench"]["KOSPI"]
    g = []
    # 1 가격 추세: 1주·1개월·3개월 수익률
    trend = 50 + (b[0] or 0) + (b[1] or 0) + (b[2] or 0) * 0.5 + (b[3] or 0) * 0.25
    g.append({"name": "가격 흐름", "v": clamp(trend), "note": f"코스피 1주 {b[0]:+.1f}%, 1개월 {b[1]:+.1f}%, 3개월 {b[2]:+.1f}%, 6개월 {b[3]:+.1f}%"})
    # 2 외국인 수급
    f = mon["KOSPI"]["외국인"]
    fv = 50 + (f["1주"] or 0) / 2500 + (f["1개월"] or 0) / 4000 + max(-5, min(5, f["streak"])) * 2
    g.append({"name": "외국인 수급", "v": clamp(fv), "note": f"1주 {eok(f['1주'])}, 1개월 {eok(f['1개월'])}, {streak_txt(f['streak'])}"})
    # 3 대기 자금
    d = mon["deposit"].get("1개월") or {}
    dv = 50 + (d.get("예탁금") or 0) * 2.5
    g.append({"name": "대기 자금", "v": clamp(dv), "note": f"고객예탁금 1개월 {d.get('예탁금') or 0:+.1f}%"})
    # 4 빚투 과열(낮을수록 건강) → 온도는 높을수록 과열
    cv = 50 + (d.get("신용") or 0) * 2.5
    g.append({"name": "빚투 열기", "v": clamp(cv), "note": f"신용융자 1개월 {d.get('신용') or 0:+.1f}% (높을수록 과열)", "inverse": True})
    # 5 뉴스 분위기 (국내)
    days = sorted(k for k in (ih or {}).get("days", {}) if upto is None or k <= upto)[-3:]
    pos = sum((ih["days"][x].get("국내주식") or {}).get("pos", 0) for x in days)
    neg = sum((ih["days"][x].get("국내주식") or {}).get("neg", 0) for x in days)
    nv = 50 + ((pos - neg) / (pos + neg) * 50 if pos + neg else 0)
    g.append({"name": "뉴스 분위기", "v": clamp(nv), "note": f"최근 {len(days)}일 국내 긍정 {pos}건, 부정 {neg}건"})
    # 6 상승 폭: 1주 오른 테마 비율
    thm = list(perf.get("groups", {}).values())
    br = sum(x["b"][0] for x in thm) / len(thm) if thm else 50
    g.append({"name": "상승 폭", "v": clamp(br), "note": f"분야별 1주 오른 종목 비율 평균 {br:.0f}%"})
    # 7 오늘 시장 충격 (2026-12-04 추가): 지수 하루 등락이 크면 온도에 바로 반영되도록 가중치를 키운다
    try:
        if shock:
            k1, q1, n1, vix = shock
        else:
            rows = {r[0]: r for r in json.loads((D / "market" / "idx.json").read_text(encoding="utf-8"))["rows"]}
            k1, q1, n1 = (rows.get(x, [None] * 5)[4] for x in ("코스피", "코스닥", "나스닥 종합"))
            vix = rows.get("VIX 공포지수", [None] * 4)[3]
        day = (k1 or 0) * 0.5 + (q1 or 0) * 0.3 + (n1 or 0) * 0.2
        sv = clamp(50 + day * 8)
        big = abs(k1 or 0) >= 2 or abs(q1 or 0) >= 2.5
        g.append({"name": "오늘 시장 충격", "v": sv, "w": 3 if big else 1,
                  "note": f"하루 등락 코스피 {k1 or 0:+.2f}%, 코스닥 {q1 or 0:+.2f}%, 나스닥 {n1 or 0:+.2f}%" + (" · 큰 움직임이라 3배로 반영" if big else "")})
        if vix:
            g.append({"name": "변동성(VIX)", "v": clamp(50 - (vix - 18) * 2.5), "note": f"미국 공포지수 VIX {vix:.1f} (20 넘으면 불안, 30 넘으면 공포)"})
    except Exception as e:  # noqa: BLE001
        print("시장 충격 계산 실패", e)
    core = [(x["v"], x.get("w", 1)) for x in g if not x.get("inverse")]
    total = round(sum(v * w for v, w in core) / sum(w for _, w in core))
    word = "뜨거움" if total >= 75 else "따뜻함" if total >= 58 else "보통" if total >= 42 else "서늘함" if total >= 25 else "차가움"
    return {"total": total, "word": word, "gauges": g}


# ---------- 온도 흐름 (주간·월간 꺾은선용, 2026-12-09) ----------
HIST_N = 40  # 거래일 기준으로 남길 개수 (월간 그래프 23개 + 여유)


def index_closes(name):
    """네이버 증권 지수 일봉 [(YYYYMMDD, 종가)] — 실패하면 빈 목록"""
    try:
        import requests
        end = NOW.astimezone(KST)
        url = (f"https://api.stock.naver.com/chart/domestic/index/{name}/day?startDateTime={(end - timedelta(days=330)).strftime('%Y%m%d')}0000"
               f"&endDateTime={end.strftime('%Y%m%d')}2359")
        rows = requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}, timeout=20).json()
        if isinstance(rows, dict):
            rows = rows.get("priceInfos") or []
        return [(str(r["localDate"])[:8], float(r["closePrice"])) for r in rows if r.get("closePrice")]
    except Exception as e:  # noqa: BLE001
        print("지수 일봉 받기 실패", name, e)
        return []


def thermo_hist(cur, perf, flows, ih, themes):
    """지난 거래일마다의 온도 [[날짜, 온도, 실제?]].

    - 실제(1): 그날 보드가 계산해 둔 온도 (이번 실행부터 날마다 쌓임)
    - 다시 계산(0): 실제 기록이 없는 날은 남아 있는 날짜별 자료(코스피 일봉, 외국인 수급, 예탁금, 뉴스 분위기)로
      다시 계산하고, 날짜별 자료가 없는 '상승 폭'·VIX 는 오늘 값을 그대로 쓴다.
    화면은 날짜·값 없이 오르는지 내리는지만 보여 준다.
    """
    old = {h[0]: h for h in (((load("hangyeol.json", {}) or {}).get("thermo") or {}).get("hist") or []) if h[2]}
    kc, qc = index_closes("KOSPI"), index_closes("KOSDAQ")
    today = kc[-1][0] if kc else TODAY.strftime("%Y%m%d")
    vix = next((g for g in cur["gauges"] if g["name"] == "변동성(VIX)"), None)
    vixv = None
    if vix:
        try:
            vixv = 18 + (50 - vix["v"]) / 2.5
        except Exception:  # noqa: BLE001
            vixv = None
    out = {}
    if kc and flows:
        qd = dict(qc)
        qd_prev = {qc[i][0]: qc[i - 1][1] for i in range(1, len(qc))}
        px = [c for _, c in kc]
        for i in range(max(1, len(kc) - HIST_N), len(kc) - 1):
            d = kc[i][0]
            if d in old:
                continue
            ret = lambda k: round((px[i] / px[i - k] - 1) * 100, 1) if i >= k and px[i - k] else 0.0  # noqa: E731
            fl = {"investors": {m: [r for r in (flows.get("investors", {}).get(m) or []) if r[0] <= d] for m in ("KOSPI", "KOSDAQ")},
                  "deposit": [r for r in (flows.get("deposit") or []) if r[0] <= d]}
            if len(fl["investors"]["KOSPI"]) < 5:
                continue
            k1 = (px[i] / px[i - 1] - 1) * 100
            q1 = (qd[d] / qd_prev[d] - 1) * 100 if d in qd and qd_prev.get(d) else 0.0
            dk = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            try:
                t = thermo(perf, money(fl), ih, themes, upto=dk, shock=(k1, q1, 0.0, vixv), bench=[ret(5), ret(21), ret(63), ret(126)])
                out[d] = [d, t["total"], 0]
            except Exception as e:  # noqa: BLE001
                print("지난 온도 계산 실패", d, e)
    out.update(old)
    out[today] = [today, cur["total"], 1]
    return [out[k] for k in sorted(out)][-HIST_N:]


def eok(v):
    if v is None:
        return "-"
    a = abs(v)
    s = f"{a / 10000:.1f}조" if a >= 10000 else f"{a:,.0f}억"
    return ("+" if v > 0 else "-" if v < 0 else "") + s


def streak_txt(k):
    if abs(k) < 2:
        return "연속 흐름 없음"
    return f"{abs(k)}일 연속 {'순매수' if k > 0 else '순매도'}"


# ---------- 증권사 관심 ----------
def broker(research):
    items = research["items"]
    c30, c90 = TODAY - timedelta(days=30), TODAY - timedelta(days=120)
    now, prev, names = Counter(), Counter(), {}
    brokers = Counter()
    for it in items:
        if it[1] != "종목" or not it[6]:
            continue
        try:
            d = d8(it[5])
        except Exception:
            continue
        if d >= c30:
            now[it[7] or it[6]] += 1
            brokers[(it[7] or it[6], it[4])] += 1
        elif d >= c90:
            prev[it[7] or it[6]] += 1
        names[it[7] or it[6]] = it[6]
    rows = []
    for k, n in now.items():
        p = prev[k] / 3  # 앞 90일 월평균
        nb = len({b for (kk, b) in brokers if kk == k})
        if n >= 4:
            rows.append({"name": names[k], "code": k if k != names[k] else "", "n30": n, "avg": r1(p), "x": r1(n / p if p else None), "brokers": nb})
    surge = sorted([r for r in rows if r["x"] is None or r["x"] >= 2], key=lambda r: (-(r["x"] or 99), -r["n30"]))[:12]
    most = sorted(rows, key=lambda r: -r["n30"])[:12]
    # 업종
    ind_now, ind_prev = Counter(), Counter()
    for it in items:
        if it[1] != "산업" or it[2] in ("기타", ""):
            continue
        try:
            d = d8(it[5])
        except Exception:
            continue
        if d >= TODAY - timedelta(days=90):
            ind_now[it[2]] += 1
        elif d >= TODAY - timedelta(days=180):
            ind_prev[it[2]] += 1
    ind = [{"name": k, "now": ind_now[k], "prev": ind_prev[k], "chg": r1((ind_now[k] / ind_prev[k] - 1) * 100, 0) if ind_prev[k] else None}
           for k in set(ind_now) | set(ind_prev) if ind_now[k] + ind_prev[k] >= 10]
    ind.sort(key=lambda x: -(x["chg"] if x["chg"] is not None else 999))
    return {"surge": surge, "most": most, "industry": ind}


# ---------- 자료 창고 ----------
def inventory():
    rows = []

    def add(name, what, n, since, every, unit="건"):
        rows.append({"name": name, "what": what, "n": n, "since": str(since)[:10] if since else None, "every": every, "unit": unit})

    news = load("news.json", {}) or {}
    it = news.get("items", [])
    if it:
        add("뉴스", f"투자·일반 {len(news.get('sources', []))}개 매체", len(it), min(x["time"] for x in it)[:10], "10분마다")
    inst = load("institutions.json", {}) or {}
    if inst.get("items"):
        add("세계 기관 기사", f"{len(inst.get('status', []))}개 기관(블랙록, 아크 등)", len(inst["items"]), min(x["time"] for x in inst["items"])[:10], "10분마다")
    rs = load("research.json", {}) or {}
    if rs.get("items"):
        ds = [x[5] for x in rs["items"] if x[5]]
        add("증권사 리포트", "종목·산업·시황·전략·경제·채권", len(rs["items"]), str(min(ds))[:10], "하루 한 번")
    th = load("themes.json", {}) or {}
    if th.get("groups"):
        add("국내 테마", f"{sum(len(g['themes']) for g in th['groups'])}개 테마, {len(th['groups'])}개 분야", len(th.get("stocks", {})), None, "장중 10분마다", "종목")
    pf = load("theme_perf.json", {}) or {}
    if pf.get("stocks"):
        add("종목 1년 주가", "1주~1년 수익률과 앞 기간 비교", len(pf["stocks"]), None, "하루 한 번", "종목")
    fl = load("flows.json", {}) or {}
    if fl.get("investors"):
        k = fl["investors"]["KOSPI"]
        add("투자자별 수급", "외국인·기관·연기금·개인", len(k), str(k[0][0]), "10분마다", "거래일")
        dp = fl.get("deposit") or []
        if dp:
            add("증시 자금", "고객예탁금·신용융자", len(dp), str(dp[0][0]), "하루 한 번", "거래일")
    hd = load("holdings.json", {}) or {}
    if hd.get("filers"):
        add("세계 큰손 보유 종목", "SEC 13F 공시", sum(f["n"] for f in hd["filers"]), None, "분기마다 (하루 한 번 확인)", "보유 기록")
    xr = load("xrp.json", {}) or {}
    if xr.get("market"):
        add("XRP 시세·거래량", "가격, OBV, CMF", len(xr["market"]), xr["market"][0][0], "3시간마다", "일")
        ch = (xr.get("chain") or {}).get("days") or {}
        if ch:
            add("XRP 거래소 보유량", f"{len(list(ch.values())[-1].get('ex', {}))}개 거래소, 리플·에스크로", len(ch), min(ch), "3시간마다", "번 기록")
        et = (xr.get("etf") or {}).get("totals") or []
        if et:
            add("XRP 현물 ETF", f"{len((xr.get('etf') or {}).get('funds', {}))}개 펀드 자금 흐름", len(et), et[0][0], "3시간마다", "일")
        add("XRP 뉴스", "주제·기관·거래소 분류", len(xr.get("news", [])), None, "3시간마다")
    for f, nm, what in (("insight_history.json", "시장별 뉴스 분위기 기록", "국내·미국·코인"), ("sector_history.json", "산업 분야 뉴스 기록", "24개 분야 비중"),
                        ("briefing_history.json", "흐름 브리핑 기록", "다섯 분석 탭")):
        h = load(f, {}) or {}
        days = sorted((h.get("days") or {}).keys())
        if days:
            add(nm, what, len(days), days[0], "하루 한 번", "일")
    adv = load("advisor.json", {}) or {}
    add("보이토스 브리핑", "매일 장 마감 뒤", len(adv.get("notes", [])), (adv.get("notes") or [{}])[-1].get("date"), "하루 한 번", "개")
    return rows


def main():
    perf = load("theme_perf.json")
    research = load("research.json")
    ins = load("insights.json", {}) or {}
    flows = load("flows.json")
    ih = load("insight_history.json", {})
    themes = load("themes.json", {})
    res = {"updated": NOW.isoformat(timespec="seconds"), "asof": {"perf": perf.get("asof"), "flows": flows.get("updated")}}
    mon = money(flows)
    res["money"] = mon
    res["sectors"], res["sector_avg"] = sectors(perf, research, ins)
    res["thermo"] = thermo(perf, mon, ih, themes)
    try:
        res["thermo"]["hist"] = thermo_hist(res["thermo"], perf, flows, ih, themes)
    except Exception as e:  # noqa: BLE001
        print("온도 흐름 만들기 실패", e)
    res["broker"] = broker(research)
    res["inventory"] = inventory()
    res["bench"] = perf["bench"]
    res["periods"] = perf["periods"]
    (D / "hangyeol.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("보이토스 종합 분석:", res["thermo"]["total"], res["thermo"]["word"], len(res["sectors"]), "분야")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import datasync
    datasync.ensure_fresh()  # 최신 수집 자료는 data 브랜치에 있음 (Actions 안에서는 건너뜀)
    main()
