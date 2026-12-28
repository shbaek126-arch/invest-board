"""분석 탭 흐름 브리핑 -> docs/briefing.json, docs/briefing_history.json, docs/audio/brief-*.mp3

탭(인사이트·산업 흐름·기관·수급·국내 테마·XRP)마다
1) 오늘·1주·1개월·3개월·6개월·1년 지표, 뉴스 제목, 증권사 리포트를 한 묶음으로 만든다.
2) ANTHROPIC_API_KEY 가 있으면 Claude 가 흐름을 읽고 브리핑(관심 둘 곳, 아직 이른 곳, 위험, 지난번과 달라진 점, 말하듯 읽을 대본)을 쓴다.
   키가 없으면 수치로 만든 간단한 브리핑을 쓴다.
3) edge-tts(마이크로소프트 신경망 음성, 무료)로 대본을 mp3로 만든다.
"""
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from ttsnorm import TTS_NORM_VER, speak  # noqa: E402
import cardswap  # noqa: E402
import industry  # noqa: E402
import tgkeep  # noqa: E402
import themeflow  # noqa: E402
import asyncio
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
OUT = D / "briefing.json"
HIST = D / "briefing_history.json"
AUD = D / "audio"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST)
TODAY = NOW.strftime("%Y-%m-%d")
PERIODS = [("오늘", 1), ("1주", 7), ("1개월", 30), ("3개월", 90), ("6개월", 180), ("1년", 365)]
TD = {"1주": 5, "1개월": 20, "3개월": 60, "6개월": 120, "1년": 250}  # 거래일
TABS = {"insight": "인사이트", "industry": "산업 흐름", "money": "기관·수급", "theme": "국내 테마", "xrp": "코인 추적_1종(XRP)", "trade": "수출입 동향", "crypto": "가상자산 동향"}
MARKETS = ["국내주식", "미국주식", "가상자산"]  # 인사이트 탭의 시장 구분 (화면에서는 미국주식을 해외주식으로 보여 줌)
MODEL = os.environ.get("BRIEF_MODEL", "claude-haiku-5-5")
VOICE = os.environ.get("BRIEF_VOICE", "ko-KR-SunHiNeural")


def load(name, default=None):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def day(off):
    return (NOW - timedelta(days=off)).strftime("%Y-%m-%d")


def r1(v, n=1):
    return None if v is None else round(v, n)


# ---------------- 자료 묶음 ----------------

def research_digest(kinds, per_sub=4, days_recent=21):
    R = load("research.json", {}) or {}
    items = [x for x in R.get("items", []) if x[1] in kinds]
    if not items:
        return {"설명": "증권사 리포트 자료 없음"}
    first = min(x[5] for x in items)
    out = {"자료 시작일": first, "기간별 업종 리포트 수": {}, "최근 리포트 제목": {}}
    for p, n in PERIODS[1:]:
        cur = Counter(x[2] or x[1] for x in items if x[5] >= day(n - 1))
        prev = Counter(x[2] or x[1] for x in items if day(2 * n - 1) <= x[5] < day(n - 1))
        out["기간별 업종 리포트 수"][p] = {k: [v, prev.get(k, 0)] for k, v in cur.most_common(15)}
    rec = defaultdict(list)
    for x in items:
        if x[5] >= day(days_recent):
            k = x[2] or x[1]
            if len(rec[k]) < per_sub:
                rec[k].append(f"{x[5][5:]} {x[4]} · {x[6] + ' · ' if x[6] else ''}{x[3]}")
    out["최근 리포트 제목"] = dict(list(rec.items())[:25])
    out["설명"] = "기간별 업종 리포트 수 값은 [이번 기간, 바로 앞 같은 길이 기간]. 증권사가 많이 다루기 시작한 업종은 관심이 커지는 곳."
    return out


def company_reports(days=30, top=25):
    R = load("research.json", {}) or {}
    c = Counter(x[6] for x in R.get("items", []) if x[1] == "종목" and x[5] >= day(days) and x[6])
    p = Counter(x[6] for x in R.get("items", []) if x[1] == "종목" and day(2 * days) <= x[5] < day(days) and x[6])
    return {k: [v, p.get(k, 0)] for k, v in c.most_common(top)}


def news_heads(markets=None, n=40, hours=36, rx=None):
    N = load("news.json", {}) or {}
    cut = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    out = []
    for it in N.get("items", []):
        if it.get("time", "") < cut:
            continue
        if markets and it.get("market") not in markets:
            continue
        if rx and not re.search(rx, it.get("title", "")):
            continue
        out.append(("[속보] " if it.get("breaking") else "") + it["title"] + f" ({it.get('source', '')})")
        if len(out) >= n:
            break
    return out


# ---------------- 다른 탭의 기초 자료 (투자지표·가상자산 동향·종목 수급) ----------------
WB_P = ["오늘", "1주", "1개월", "3개월", "6개월", "1년"]  # whobuys.json periods [1,5,20,60,120,250] 거래일


def ind_cards(mkts=None, ids=None):
    """📐 투자지표 탭의 지표: 값·기준일·기간 변화·지금 해석·출처."""
    I = load("indicators.json", {}) or {}
    out = []
    for c in I.get("cards", []):
        if (mkts and c.get("mkt") not in mkts) or (ids and c["id"] not in ids):
            continue
        out.append({"지표": c["name"], "값": c.get("vtxt"), "기준일": c.get("date"), "변화(주·달·분기·년)": c.get("chg"),
                    "지금": c.get("now"), "출처": c.get("src")} if c.get("vtxt") else {"지표": c["name"], "값": None, "설명": "이번에 못 받음"})
    return out


def index_today():
    """docs/market/idx.json: 지수·환율 등 지금 값과 하루 등락(10분마다)."""
    R = (load("market/idx.json", {}) or {}).get("rows") or []
    # 하루 등락 칸이 비는 종목(원자재 등)이 있어도 멈추지 않게 (2026-12-18)
    return [f"{r[0]} {r[3]:,} ({'등락 없음' if r[4] is None else f'{r[4]:+}%'}, {str(r[6])[:16].replace('T', ' ')})" for r in R if r[3] is not None][:24]


def watch_item(iid):
    """🔭 종목 감시의 종목 추세(이동평균·52주 위치·RSI·급등락 이유)."""
    it = next((i for i in (load("watch.json", {}) or {}).get("items", []) if i.get("id") == iid), None)
    if not it:
        return None
    t = it.get("trend") or {}
    return {"가격": it.get("last"), "기준일": it.get("date"), "등락%(1일·5일·20일·60일·250일)": it.get("chg"),
            "추세": t.get("label"), "추세 점수": t.get("score"), "RSI": t.get("rsi"), "52주 최고·최저": [t.get("hi52"), t.get("lo52")],
            "52주 최고 대비%": t.get("from_hi"), "52주 최저 대비%": t.get("from_lo"),
            "신호": [x[1] for x in it.get("signals") or []][:6],
            "급등락": [f"{m['d']} {m['r']:+}% 거래량 {m.get('vr')}배 · " + " / ".join(m.get("why") or []) for m in (it.get("moves") or [])[:5]]}


def ind_summary(mkts):
    S = (load("indicators.json", {}) or {}).get("summary") or {}
    return {S[m]["label"]: {"판정": S[m].get("level"), "점수": S[m].get("score"), "좋은 신호": S[m].get("pos"), "부담 신호": S[m].get("neg")}
            for m in mkts if m in S}


def crypto_lines():
    C = load("crypto.json", {}) or {}
    return {"요약(가상자산 동향 탭)": (C.get("summary") or {}).get("lines", [])[:16], "출처": C.get("sources")}


def sector_flows(top=15):
    W = load("whobuys.json", {}) or {}
    if not W.get("sectors"):
        return {"설명": "종목 수급 자료 없음"}
    rows = {}
    for s in sorted(W["sectors"], key=lambda x: -(x.get("cap") or 0))[:top]:
        rows[s["sec"]] = {p: {"외국인": round(s["f"][i]), "기관": round(s["o"][i]), "개인": round(s["i"][i])} for i, p in enumerate(WB_P) if i in (1, 2, 3, 5)}
    return {"기준일": W.get("asof"), "단위": "억원 순매수(+사들임, -팔아치움)", "분야": rows}


def nps_top(n=12):
    N = ((load("whobuys.json", {}) or {}).get("nps") or {})
    return {"기준": N.get("asof"), "자료": N.get("title"),
            "상위": [f"{h[0]} 평가액 {round(h[2])}억원 · 비중 {h[3]}% · 지분율 {h[4]}%" for h in (N.get("hold") or [])[:n]]}


def insight_bundle():
    I = load("insights.json", {}) or {}
    H = load("insight_history.json", {"days": {}}) or {"days": {}}
    P = load("theme_perf.json", {}) or {}
    today = {}
    for k, c in (I.get("cats") or {}).items():
        today[k] = {"최근6시간 기사": c["count6"], "평소 대비": r1(c["count6"] / c["rate_prev"], 2) if c.get("rate_prev") else None,
                    "긍정": c["pos"], "부정": c["neg"], "많이 언급": [f"{t['name']} {t['count']}" for t in c["top"][:10]],
                    "갑자기 늘어난 단어": [w["word"] for w in c["rising"][:10]], "헤드라인": [h["title"] for h in c["headlines"][:6]]}
    per = {}
    ds = sorted(H["days"])
    for p, n in PERIODS[1:]:
        cur = [d for d in ds if d >= day(n - 1)]
        prev = [d for d in ds if day(2 * n - 1) <= d < day(n - 1)]
        row = {}
        for k in ("국내주식", "미국주식", "가상자산"):
            def agg(dd):
                t = {"n": 0, "pos": 0, "neg": 0, "m": Counter()}
                for d in dd:
                    x = H["days"][d].get(k)
                    if x:
                        t["n"] += x["n"]; t["pos"] += x["pos"]; t["neg"] += x["neg"]; t["m"].update(x["m"])
                return t
            a, b = agg(cur), agg(prev)
            si = lambda t: round((t["pos"] - t["neg"]) / (t["pos"] + t["neg"]) * 100) if t["pos"] + t["neg"] else None
            row[k] = {"기록일수": len(cur), "기사": a["n"], "분위기지수": si(a), "앞기간 분위기지수": si(b), "많이 언급": [f"{x} {v}" for x, v in a["m"].most_common(8)]}
        per[p] = row
    return {
        "설명": "뉴스 분위기지수 = (긍정-부정)/(긍정+부정)×100. 뉴스 기록은 " + (ds[0] if ds else "최근") + "부터라 긴 기간은 아직 일부만 있음.",
        "지수 기간 수익률(%)": {"기간": P.get("periods"), **(P.get("bench") or {})},
        "지금 지수·환율(하루 등락)": index_today(),
        "오늘(최근 6시간)": today, "기간별 뉴스 분위기": per,
        "증권사 시황·전략·경제 리포트": research_digest({"투자전략", "경제", "시황", "채권"}, per_sub=6, days_recent=10),
        "많이 다뤄진 종목 리포트(최근 30일, [이번,앞 30일])": company_reports(),
        "시장 지표(투자지표 탭)": {"시장별 판정": ind_summary(["kr", "us", "coin"]), "지표": ind_cards()},
        "가상자산 핵심 4코인(비트코인·이더리움·XRP·솔라나)": core_coins(),
    }


def core_coins():
    """crypto.json 의 핵심 4코인 묶음 (가격·김프·ETF·선물·기사). 가상자산 분석 때 늘 함께 본다"""
    C = load("crypto.json", {}) or {}
    out = {"전체": (C.get("summary") or {}).get("lines", [])[:6]}
    for x in C.get("core") or []:
        out[x["n"]] = {"한줄": x.get("line"), "24시간%": x.get("d1"), "7일%": x.get("d7"), "30일%": x.get("d30"), "김프%": x.get("kimp"),
                      "ETF(백만달러)": x.get("etf"), "펀딩비 연%": x.get("fund_y"), "롱숏": x.get("ls"), "옵션 변동성": x.get("dvol"),
                      "기사 7일 갈래": x.get("kinds"), "주요 기사": [h["t"] for h in x.get("heads") or []]}
    return out


def industry_bundle():
    I = (load("insights.json", {}) or {}).get("industry") or {}
    S = load("sector_history.json", {"days": {}}) or {"days": {}}
    P = load("theme_perf.json", {}) or {}
    ds = sorted(S["days"])
    per = {}
    for p, n in PERIODS[1:]:
        cur = [d for d in ds if d >= day(n - 1)]
        prev = [d for d in ds if day(2 * n - 1) <= d < day(n - 1)]
        def agg(dd):
            t, c = 0, Counter()
            for d in dd:
                t += S["days"][d]["total"]; c.update(S["days"][d]["s"])
            return t, c
        ta, ca = agg(cur); tb, cb = agg(prev)
        per[p] = {"기록일수": len(cur), "분야 비중(%)·앞기간": {k: [r1(v / ta * 100), r1(cb.get(k, 0) / tb * 100) if tb else None] for k, v in ca.most_common(18)}}
    today = [{"분야": s["name"], "24시간 기사": s["n24"], "비중%": s["share"], "평소 대비": s.get("change"), "기관 기사": s.get("inst"),
              "헤드라인": [h["title"] for h in s.get("headlines", [])[:3]]} for s in (I.get("sectors") or [])[:18]]
    groups = {g: {"기간": P.get("periods"), "평균수익률%": v["r"], "앞기간%": v["p"], "오른 종목 비율%": v["b"]} for g, v in (P.get("groups") or {}).items()}
    return {
        "산업 진단(보이토스 조사)": industry.digest(),
        "전체 흐름·테마 형성(단계는 주가로 잰 관심이고 산업이 커진다는 근거가 아님)": themeflow.digest(),
        "설명": "분야 비중 = 투자 뉴스 중 그 분야가 차지한 몫. 뉴스 기록은 " + (ds[0] if ds else "최근") + "부터. 주가로 확인하려면 테마 분야 수익률(1년치 있음)과 증권사 업종 리포트(1년치)를 같이 볼 것.",
        "오늘(최근 24시간) 분야": today, "기간별 분야 비중": per,
        "국내 테마 분야 기간 수익률": groups, "지수 기간 수익률(%)": {"기간": P.get("periods"), **(P.get("bench") or {})},
        "세계 금융기관 기사(7일)": [f"{x['name']} {x['count']}건 ({', '.join(x['sectors'][:3])})" for x in (I.get("inst") or [])[:12]],
        "기관 기사 제목": [f"{h['inst']}: {h['title']}" for h in (I.get("inst_heads") or [])[:15]],
        "증권사 산업 리포트": research_digest({"산업"}, per_sub=4, days_recent=21),
        "분야별 외국인·기관 순매수(억원)": sector_flows(),
        "산업 관련 지표": ind_cards(ids={"export", "semi", "sox", "wti", "usdkrw"}),
    }


def money_bundle():
    F = load("flows.json", {}) or {}
    Hd = load("holdings.json", {}) or {}
    inv = {}
    for m, rows in (F.get("investors") or {}).items():
        x = {}
        for p, n in TD.items():
            r = rows[-n:]
            x[p] = {nm: round(sum((q[c] or 0) for q in r)) for nm, c in (("개인", 1), ("외국인", 2), ("기관", 3), ("연기금", 4))}
        def streak(c):
            s, k = 0, 0
            for q in reversed(rows):
                v = q[c] or 0
                g = (v > 0) - (v < 0)
                if not g or (s and g != s):
                    break
                s, k = g, k + 1
            return k * s
        x["연속(+매수/-매도 일수)"] = {nm: streak(c) for nm, c in (("개인", 1), ("외국인", 2), ("기관", 3), ("연기금", 4))}
        x["최근일"] = rows[-1][0] if rows else None
        inv[m] = x
    dep = F.get("deposit") or []
    depo = {}
    if dep:
        z = dep[-1]
        for p, n in TD.items():
            a = dep[-min(n, len(dep))]
            depo[p] = {"예탁금 변화%": r1((z[1] / a[1] - 1) * 100) if a[1] else None, "신용융자 변화%": r1((z[3] / a[3] - 1) * 100) if a[3] else None,
                       "주식형펀드 변화%": r1((z[5] / a[5] - 1) * 100) if a[5] else None}
        depo["현재(억원)"] = {"예탁금": z[1], "신용융자": z[3], "주식형펀드": z[5], "채권형펀드": z[6]}
    top = {}
    for k, v in (F.get("top") or {}).items():
        if k.endswith("-DAY") or k.endswith("-MONTH") or k.endswith("-THREE_MONTH"):
            # 기준일이 최근 거래일보다 앞선 '오늘' 목록은 종목을 넘기지 않는다(어제 값을 오늘 값으로 읽는 사고 방지, 2026-12-22)
            if k.endswith("-DAY") and v.get("status") == "PENDING_SOURCE":
                top[k] = {"상태": f"최근 거래일({F.get('top_last') or '?'}) 값이 아직 안 나왔어요. 오늘 값으로 쓰지 마세요", "지난 값 기준일": v.get("asof") or "미확인"}
                continue
            top[k] = {"기준일": v.get("asof") or "미확인", **({"주의": "장중 추정치"} if v.get("est") else {}), "순매수 상위": [x[1] for x in v.get("buy", [])[:8]], "순매도 상위": [x[1] for x in v.get("sell", [])[:8]]}
    filers = []
    for f in Hd.get("filers", []):
        filers.append({"기관": f["name"], "기준": f["period"], "상위": [f"{h.get('kr') or h['issuer']} {h.get('weight')}%" for h in f["holds"][:6]],
                       "새로 담음": [h.get("kr") or h["issuer"] for h in f["holds"] if h.get("chg") == "신규"][:5],
                       "늘림": [h.get("kr") or h["issuer"] for h in f["holds"] if h.get("chg") == "늘림"][:5],
                       "줄임": [h.get("kr") or h["issuer"] for h in f["holds"] if h.get("chg") == "줄임"][:5],
                       "모두 팖": [h.get("kr") or h["issuer"] for h in f.get("sold", [])][:5]})
    common = [f"{c.get('kr') or c['issuer']}({c.get('sector')}) 보유 {len(c['who'])}곳, 새로/늘림 {len(c['new'])}곳" for c in (Hd.get("common") or [])[:15]]
    return {"설명": "금액 단위 억원, 순매수 합계. 기간은 거래일 기준(1주=5일, 1개월=20일, 3개월=60일, 6개월=120일, 1년=250일). 13F는 1~3개월 늦은 미국 주식 보유 공시.",
            "투자자별 순매수": inv, "증시 자금": depo, "외국인·기관 순매수 상위 종목": top, "세계 기관 13F": filers, "여러 기관이 함께 담은 종목": common,
            "증권사 투자전략 리포트": research_digest({"투자전략"}, per_sub=6, days_recent=10),
            "분야별 외국인·기관 순매수(억원)": sector_flows(), "국민연금 보유 상위": nps_top(),
            "돈 흐름 관련 지표": ind_cards(ids={"usdkrw", "foreign", "deposit", "credit", "kr10y", "us10y", "dollar", "vix"})}


def theme_bundle():
    T = load("themes.json", {}) or {}
    P = load("theme_perf.json", {}) or {}
    per = P.get("periods") or []
    themes = [(g["name"], t) for g in T.get("groups", []) for t in g["themes"]]
    out = {"설명": "수익률 = 테마에 속한 종목들의 기간 수익률 평균(%). 오른 종목 비율 = 기간 동안 오른 종목 몫(%). 앞기간 = 바로 앞 같은 길이 기간.",
           "지수": {"기간": per, **(P.get("bench") or {})},
           "오늘 강한 테마": [f"{t['name']}({g}) {t['chg']}%" for g, t in sorted(themes, key=lambda x: -(x[1]["chg"] or -99))[:12]],
           "오늘 약한 테마": [f"{t['name']}({g}) {t['chg']}%" for g, t in sorted(themes, key=lambda x: (x[1]["chg"] or 99))[:6]],
           "분야 기간 수익률": {g: {"수익률": v["r"], "앞기간": v["p"], "오른비율": v["b"]} for g, v in (P.get("groups") or {}).items()}}
    pt = P.get("themes") or {}
    for i, p in enumerate(per):
        ranked = sorted([(g, t) for g, t in themes if pt.get(str(t["no"])) and pt[str(t["no"])]["r"][i] is not None], key=lambda x: -pt[str(x[1]["no"])]["r"][i])
        prevr = {str(t["no"]): k for k, (g, t) in enumerate(sorted([(g, t) for g, t in themes if pt.get(str(t["no"])) and pt[str(t["no"])]["p"][i] is not None], key=lambda x: -pt[str(x[1]["no"])]["p"][i]))}
        top = [f"{t['name']}({g}) {pt[str(t['no'])]['r'][i]}% 오른비율{pt[str(t['no'])]['b'][i]}%" for g, t in ranked[:10]]
        up = sorted(((prevr[str(t['no'])] - k, t["name"], g) for k, (g, t) in enumerate(ranked[:40]) if str(t["no"]) in prevr), reverse=True)[:6]
        out[f"{p} 상위 테마"] = top
        out[f"{p} 순위 급상승"] = [f"{n}({g}) +{d}계단" for d, n, g in up if d >= 15]
    out["증권사 종목 리포트 많이 나온 종목(30일, [이번,앞])"] = company_reports()
    out["증권사 산업 리포트"] = research_digest({"산업"}, per_sub=3, days_recent=14)
    out["분야별 외국인·기관 순매수(억원)"] = sector_flows(10)
    return out


def xrp_more(m):
    """에스크로 일정·RLUSD·선물·비트코인 대비 (xrpmore.py). 기준 시각을 함께 넘겨 오래된 값을 지금 값처럼 쓰지 않게."""
    today, out = day(0), {}
    if m.get("supply"):
        s = m["supply"]
        out["발행량"] = {"전체": s["total"], "에스크로": s["escrow"], "유통량(전체-에스크로)": round(s["total"] - s["escrow"]) if s.get("escrow") else None, "기준": s["as_of_timestamp"]}
    if m.get("unlock"):
        out["다음 에스크로 풀림(원장 기록, [한국 날짜, XRP])"] = {"일정": [r for r in m["unlock"]["rows"] if r[0] >= today][:3], "기준": m["unlock"]["as_of_timestamp"],
                                                 "읽는 법": "풀린 양이 모두 팔리는 것은 아니고, 리플은 대부분을 다시 묶어 왔어요"}
    if m.get("rlusd"):
        s = m["rlusd"]
        out["RLUSD"] = {"전체 발행량": s["rows"][-1], "30일 전": s["rows"][-31] if len(s["rows"]) > 30 else None, "XRP 원장 위": (s.get("xrpl") or [None])[-1], "기준": s["as_of_timestamp"]}
    if m.get("deriv"):
        s = m["deriv"]
        out["선물(OKX)"] = {"펀딩비 연 환산%": s["year"], "미결제약정(달러)": s["oi"][-1:], "30일 전 미결제약정": s["oi"][-31:-30], "롱숏 계정 비율": s["ls"][-1:], "기준": s["as_of_timestamp"]}
    if m.get("rel"):
        R = m["rel"]["rows"]
        out["비트코인보다 더 오르거나 내린 폭(%p)"] = {p: round((R[-1][1] / R[-1 - n][1] - R[-1][2] / R[-1 - n][2]) * 100, 1) for p, n in (("1주", 7), ("1개월", 30), ("3개월", 90)) if len(R) > n}
    return out


def xrp_bundle():
    X = load("xrp.json", {}) or {}
    M = X.get("market") or []
    Dd = (X.get("chain") or {}).get("days") or {}
    ds = sorted(Dd)
    tot = lambda d: sum((Dd[d].get("exb") or {}).values())
    kr = lambda d: sum(v for k, v in (Dd[d].get("exb") or {}).items() if k in (X.get("kr_ex") or []))
    E = (X.get("etf") or {}).get("totals") or []
    N = [x for x in X.get("news") or [] if not x.get("g")]  # 같은 소식을 쓴 기사는 처음 것 하나만
    own = lambda d: (Dd[d].get("rb") or 0) + Dd[d]["escrow"] if Dd[d].get("escrow") else None  # noqa: E731  리플 지갑+에스크로(다시 묶은 양은 판 것이 아님)
    more = X.get("more") or {}
    per = {}
    for p, n in PERIODS[1:]:
        f = day(n - 1)
        m = [r for r in M if r[0] >= f]
        m0 = ([r for r in M if r[0] < f] or [None])[-1] or (m[0] if m else None)
        c = [d for d in ds if d >= f]
        c0 = ([d for d in ds if d < f] or [None])[-1] or (c[0] if c else None)
        e = [r for r in E if r[0] >= f]
        news = [x for x in N if x["time"][:10] >= f]
        cnt = lambda fld: dict(Counter(t for x in news for t in x.get(fld, [])).most_common(8))
        per[p] = {"가격 변화%": r1((M[-1][1] / m0[1] - 1) * 100) if m0 and M else None,
                  "OBV 변화": round(M[-1][3] - m0[3]) if m0 and M else None,
                  "평균 김프%": r1(statistics.mean([r[7] for r in m if r[7] is not None]), 2) if [r for r in m if r[7] is not None] else None,
                  "거래소 보유 변화(XRP)": round(tot(ds[-1]) - tot(c0)) if c0 and ds and c0 != ds[-1] else None,
                  "한국 거래소 변화": round(kr(ds[-1]) - kr(c0)) if c0 and ds and c0 != ds[-1] else None,
                  "리플 지갑+에스크로 변화": round(own(ds[-1]) - own(c0)) if c0 and ds and c0 != ds[-1] and own(ds[-1]) is not None and own(c0) is not None else None,
                  "ETF 순유입(달러)": round(sum(r[4] or 0 for r in e)) if e else None,
                  "기사 수": len(news), "사건": cnt("e"), "나라": cnt("c"), "금융권": cnt("i"), "주제": cnt("t")}
    return {"설명": "거래소 보유 감소=거래소 밖으로 빠짐(매집 쪽). ETF 순유입+=기관 매수. 리플 지갑+에스크로가 줄면 리플이 밖으로 내보낸 것(에스크로가 풀리기만 한 것은 변화 없음). 기사 분류는 제목 기반, 같은 소식은 한 건. 시세 전망 기사는 주제 '시세·전망'.",
            "현재": {"가격$": M[-1][1] if M else None, "CMF20": M[-1][4] if M else None, "ETF 보유 XRP": E[-1][1] if E else None,
                   "에스크로": Dd[ds[-1]].get("escrow") if ds else None},
            "보완 자료": xrp_more(more), "이번에 못 받은 자료": X.get("missing") or [],
            "기간별": per,
            "최근 기사(시세 전망 제외)": [f"{x['time'][5:10]} {x['title']} [{','.join(x.get('c', []) + x.get('i', []) + x.get('e', []))}]" for x in N if "시세·전망" not in x.get("t", [])][:35],
            "가상자산 시장(가상자산 동향 탭)": crypto_lines(), "코인 지표": ind_cards(mkts={"coin"}),
            "XRP 추세(종목 감시 탭)": watch_item("XRP")}


def trade_bundle():
    T = load("trade.json", {}) or {}
    M = [m for m in T.get("months") or [] if m.get("exp") is not None]
    return {"설명": "산업통상부 월 수출입 동향(관세청 통관 잠정치). 금액 단위 억 달러, 증감률은 1년 전 같은 달 대비 %. 매달 1일 발표라 한 달에 한 번 바뀜.",
            "월별(최근 25개월)": [{k: m.get(k) for k in ("ym", "exp", "exp_yoy", "imp", "imp_yoy", "bal")} for m in M[-25:]],
            "품목": [{k: x.get(k) for k in ("name", "last", "last_ym", "yoy", "yoy3", "yoy3p", "streak", "s12", "trend", "tags", "share")} for x in T.get("items") or []],
            "지역": [{k: r.get(k) for k in ("name", "last", "yoy", "s12")} for r in T.get("regions") or []],
            "규칙으로 뽑은 해석": [f"{x['h']}: {x['t']}" for x in T.get("insight") or []],
            "증권사 경제·시황 리포트": research_digest({"경제", "시황", "투자전략"}, per_sub=4, days_recent=14),
            "수출 관련 지표": ind_cards(ids={"export", "semi", "usdkrw", "sox"})}


def crypto_bundle():
    """🪙 가상자산 동향 탭: crypto.json 의 시장·ETF·파생·온체인·국내·기사 갈래를 기간별로"""
    C = load("crypto.json", {}) or {}
    Dd = C.get("days") or {}
    ds = sorted(Dd)

    def at(n, k):
        f = day(n)
        v = [Dd[d][k] for d in ds if d <= f and Dd[d].get(k) is not None]
        return v[-1] if v else None

    def last(k):
        v = [Dd[d][k] for d in ds if Dd[d].get(k) is not None]
        return v[-1] if v else None

    def ser_ago(ser, n):
        f = day(n)
        v = [r[1] for r in ser or [] if r[0] <= f]
        return v[-1] if v else None
    N = C.get("news") or []
    ids = {x["id"] for x in N}
    N = N + [x for x in (load("crypto_news.json", {}) or {}).get("news") or [] if x["id"] not in ids]  # 30일치 지난 기사 (기사 수를 셀 때만, 제목은 최근 것만 골라 글 길이는 그대로)
    first = min((x["time"] for x in N), default="")
    per = {}
    for p, n in PERIODS[:3]:
        f = (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()
        g = (datetime.now(timezone.utc) - timedelta(days=2 * n)).isoformat()
        cur = [x for x in N if x["time"] >= f]
        prv = [x for x in N if g <= x["time"] < f]
        cnt = lambda L, fld: dict(Counter(t for x in L for t in x.get(fld, [])).most_common(8))  # noqa: E731
        st = C.get("stable") or []
        per[p] = {"시가총액 변화%(보드 기록)": r1((last("mcap") / at(n, "mcap") - 1) * 100) if at(n, "mcap") and last("mcap") else None,
                  "비트코인 도미넌스 (그때→지금)": [at(n, "dom"), last("dom")],
                  "김치 프리미엄% (그때→지금)": [at(n, "kimp"), last("kimp")],
                  "스테이블코인 공급 변화(억 달러)": round((st[-1][1] - ser_ago(st, n)) * 10) if st and ser_ago(st, n) else None,
                  "공포·탐욕 (그때→지금)": [ser_ago([[r[0], r[1]] for r in C.get("fng") or []], n), (C.get("fng") or [[0, None]])[-1][1]],
                  "기사 수 (이번, 앞 기간)": [len(cur), len(prv) if first <= g else None], "기사 갈래": cnt(cur, "k"), "앞 기간 기사 갈래": cnt(prv, "k") if first <= g else None,
                  **({"기사 기록": f"{first[:10]}부터라 이 기간을 다 채우지 못함"} if first > f else {}),
                  "법안": cnt(cur, "law"), "규제 나라": cnt(cur, "nat"), "운영사": cnt(cur, "ops"), "코인별 기사": cnt(cur, "coin")}
    lg = C.get("long") or {}
    E = {}
    for k, e in (C.get("etf") or {}).items():
        R = [r for r in e.get("rows") or [] if r[1] is not None]
        if not R:
            continue
        fs = {}
        for r in R[-20:]:
            for f2, v in (r[2] or {}).items():
                fs[f2] = round(fs.get(f2, 0) + v, 1)
        E[k] = {"출처": e.get("src"), "단위": "백만 달러", "마지막 거래일": R[-1][0], "하루": R[-1][1],
                "5거래일": round(sum(r[1] for r in R[-5:]), 1), "20거래일": round(sum(r[1] for r in R[-20:]), 1), "60거래일": round(sum(r[1] for r in R[-60:]), 1),
                "펀드별 20거래일": fs, "펀드별 누적(출시부터)": e.get("cum"), "XRP 펀드 보유": e.get("hold")}
    pick = lambda kind, n=12: [f"{x['time'][5:16].replace('T', ' ')} {x['title']} [{','.join(x.get('coin', []) + x.get('law', []) + x.get('nat', []) + x.get('ops', []))}]"  # noqa: E731
                                for x in N if kind in x["k"]][:n]
    net = C.get("net") or {}
    hs = net.get("hash") or []
    return {"설명": "단위: ETF 백만 달러, 스테이블코인·DEX 억 달러, 펀딩비 연 환산 %. 날마다 쌓은 기록(시가총액·도미넌스·김프·코인베이스 프리미엄)은 "
                    + (ds[0] if ds else "최근") + "부터라 이 값들과 기사 수는 1개월 넘는 비교를 못 함. 3개월·6개월·1년은 '긴 기간' 자료(가격·ETF·스테이블코인·공포탐욕)로만 비교. 기사 갈래는 제목 낱말 규칙으로 나눈 것.",
            "자동 요약·신호": {"요약": (C.get("summary") or {}).get("lines"), "신호": (C.get("summary") or {}).get("signals"),
                          "종합": (C.get("summary") or {}).get("level")},
            "핵심 4코인": core_coins(),
            "시장": {"전체": C.get("global"), "분야별 24시간(강한·약한·큰 분야)": C.get("sectors"),
                   "상위 코인": [{k: c.get(k) for k in ("s", "p", "h1", "d1", "d7", "d30", "ath", "mc")} for c in (C.get("coins") or [])[:15]],
                   "많이 찾는 코인": C.get("trending")},
            "기간별": per,
            "긴 기간": {"기준": lg.get("as_of_timestamp"), **{p: {"4코인 등락%": v.get("px"), "ETF 순유입(백만 달러)": v.get("etf"), "스테이블코인 공급 변화(억 달러)": v.get("stable"),
                                                           "공포·탐욕 (그때, 지금)": v.get("fng"), "문장": v.get("text")} for p, v in (lg.get("periods") or {}).items()}},
            "ETF": E,
            "파생·옵션": {"선물(OKX)": {k: {x: v.get(x) for x in ("fund", "fund_y", "oi")} | {"롱숏 최근": (v.get("ls") or [[None, None]])[-1]}
                                      for k, v in (C.get("deriv") or {}).items()},
                       "옵션 변동성 DVOL (최근, 30일 전)": {k: [v[-1][1] if v else None, ser_ago(v, 30)] for k, v in (C.get("dvol") or {}).items()},
                       "코인베이스 프리미엄%": (C.get("cbp") or {}).get("pct")},
            "비트코인 네트워크": {"해시레이트 EH/s (지금, 30일 전)": [hs[-1][1] if hs else None, ser_ago(hs, 30)], "난이도 조정": net.get("adj"),
                           "수수료": net.get("fee"), "대기 거래": net.get("mempool")},
            "돈의 흐름": {"스테이블코인 종류별(억 달러, 7일·30일 증감)": C.get("stables"), "DEX": {k: v for k, v in ((C.get("defi") or {}).get("dex") or {}).items() if k != "ser"},
                      "체인별 예치금(억 달러)": (C.get("defi") or {}).get("chains")},
            "보유처(비트코인)": {"갈래": (C.get("bitbo") or {}).get("cats"), "나라": (C.get("bitbo") or {}).get("govs"),
                          "상장사(CoinGecko)": {k: {"합계": v.get("total"), "상위": [(c.get("n"), c.get("h")) for c in (v.get("top") or [])[:6]]}
                                             for k, v in (C.get("treasury") or {}).items()}},
            "국내": {"김치 프리미엄": C.get("kimchi"), "업비트 24시간 거래대금(억원)": (C.get("kr") or {}).get("total"),
                   "빗썸 24시간 거래대금(억원)": (C.get("bithumb") or {}).get("total"),
                   "업비트 거래대금 상위": (C.get("kr") or {}).get("top", [])[:8], "투자 유의 종목": (C.get("kr") or {}).get("warn"),
                   "최근 유의 지정·해제": (C.get("kr") or {}).get("events", [])[:15]},
            "갈래별 최근 기사": {k: pick(k) for k in ("법안·규제", "ETF", "운영사 동향", "기관·기업", "스테이블코인", "해킹·사고", "상장·상장폐지", "업그레이드·일정", "거시")},
            "수집 실패": C.get("errors")}


BUNDLES = {"insight": insight_bundle, "industry": industry_bundle, "money": money_bundle, "theme": theme_bundle, "xrp": xrp_bundle, "trade": trade_bundle,
           "crypto": crypto_bundle}

FOCUS = {
    "insight": "국내주식·미국주식·가상자산 시장 전체의 분위기와 흐름. 뉴스 분위기, 언급 종목 변화, 지수 흐름, 증권사 시황·전략 리포트를 엮어서 지금 시장이 어떤 국면인지.",
    "industry": "산업 분야별 흐름. 어느 분야로 관심과 돈이 몰리고 빠지는지, 기간별(오늘·1주·1개월·3개월·6개월·1년) 흐름, 증권사 업종 리포트가 늘어나는 분야, 주가(테마 분야 수익률)로 확인되는지. 실적·수주로 이어지는 분야와 아직 기대만 있는(생태계가 더 필요한) 분야를 구분.",
    "money": "돈의 흐름. 외국인·기관·연기금·개인 수급의 기간별 방향과 연속성, 증시 대기자금(예탁금)과 빚투(신용융자), 외국인·기관이 사고파는 종목, 세계 큰손(13F)의 포지션 변화.",
    "theme": "국내 테마 흐름. 기간별로 주도 테마가 어떻게 바뀌는지, 지수보다 강한 테마, 오른 종목 비율로 본 폭넓은 상승인지 일부 종목만인지, 새로 뜨는 테마와 식는 테마, 증권사 리포트가 받쳐주는지.",
    "trade": "수출입 흐름. 월별 수출·수입·무역수지의 방향과 속도, 한 품목(반도체 등)에 쏠린 정도와 그 품목을 뺀 나머지 수출, 뜨는·식는·살아나는 품목이 주식시장의 어느 업종과 이어지는지, 나라·지역별 변화, 다음 발표에서 확인할 점. 월 자료라 periods 의 오늘·1주는 '최근 발표 달' 기준으로 쓰고, 1주는 자료가 없다고 써도 돼.",
    "crypto": "가상자산 시장 전체 흐름. 비트코인·이더리움·XRP·솔라나(핵심 4코인)를 빠짐없이 하나씩, 그리고 시장 전체 돈의 흐름(현물 ETF·스테이블코인·선물 펀딩비·코인베이스·김치 프리미엄), 분야별 흐름, 운영사(거래소·발행사·보유 기업) 동향, 법안·규제(한국·미국 등), 이벤트(상장·해킹·업그레이드). 가격과 실제 돈의 흐름이 같은 방향인지, 기사(관심)만 많은지 구분.",
    "xrp": "XRP 흐름. 온체인(거래소 보유량, 리플 지갑), 현물 ETF 자금, 가격·거래량 지표, 나라·금융권 도입 기사를 엮어 매집인지 분산인지, 실제 도입이 진행되는지 기대만 있는지.",
}

SYSTEM = """너는 개인 투자자의 대시보드에 들어가는 '흐름 브리핑'을 쓰는 시장 분석가야.
받는 사람은 비전문가라서 어려운 용어는 쉬운 말로 풀어 줘. 주어진 자료에 있는 숫자와 사실만 근거로 쓰고, 자료에 없는 수치는 지어내지 마.
뉴스 기록처럼 기간이 짧은 자료는 짧다고 솔직히 말해. 매수·매도 지시는 하지 말고 '관심 가져볼 만한 곳', '아직 이른 곳'처럼 관찰 관점으로 써.
script 필드는 소리 내어 읽을 대본이야. 아나운서 말투가 아니라 옆자리 동료가 커피 마시며 설명해 주듯 자연스러운 구어체(~요)로, 숫자는 꼭 필요한 것만 반올림해서 말해.
기호(%, $, ·, 괄호, 화살표)는 대본에 쓰지 말고 말로 풀어 써(예: 3.2퍼센트, 2억 달러). 대본은 900~1500자.
대본은 귀로 한 번만 들어도 알아듣게 써. 한 문장에는 한 가지 이야기만 담고 50자 안팎으로 끊어. '올랐고, …'처럼 길게 잇지 말고 '올랐어요. …'로 나눠.
'도는 몫', '묶어 두던 제도'처럼 귀로 들으면 헷갈리는 말은 쓰지 말고 '차지하는 비중', '배당을 제한하던 제도'처럼 뜻이 바로 오는 말로 써. 영어 이름은 읽는 소리로 써(예: 클라리티법, 지니어스법).
'서명할지 말하지 않았어요'처럼 '…할지 …하지 않았어요'로 '지'가 겹치면 '서명하지'로 잘못 들려. '서명 여부를 아직 밝히지 않았어요'처럼 '여부'로 바꿔 써.
숫자를 '24시간 -1.1%·7일 -13.8%, 김프 +0.8%, ETF 5일 -5백만 달러'처럼 쉼표로 늘어놓지 마. summary·periods·대본 모두
'24시간 동안 1.1퍼센트 내렸고, 7일 동안 13.8퍼센트 내렸어요. 김치 프리미엄은 0.8퍼센트예요. ETF는 5일 동안 5백만 달러 순유출이에요.
뉴스 기사는 24시간 동안 9건이 확인됐어요.'처럼 무엇이·얼마 동안·얼마나·어느 방향(올랐어요/내렸어요, 순유입/순유출, 늘었어요/줄었어요)인지 문장으로 풀어 말해.
자료 묶음 안의 한 줄 요약이 짧게 줄인 꼴이어도 그대로 옮기지 말고 이렇게 풀어 써.
김치 프리미엄·펀딩비처럼 부호가 뜻인 값은 '마이너스 1퍼센트'처럼 말로 쓰고, 마이너스 기호 뒤 퍼센트를 '하락'으로 바꾸지 마.
짧은 표기는 뜻까지 풀어 써. '4.00~4.25퍼센트로 0.25퍼센트포인트 인상(12대 0)'으로 끝내지 말고
'기준금리를 0.25퍼센트포인트 올려 4.00~4.25퍼센트가 됐어요. 투표한 위원 12명이 모두 찬성해서 방향이 쉽게 뒤집히기 어려워요.'처럼 써.
사실 한 줄을 적었으면 그것이 무엇을 의미하는지, 어떤 흐름을 봐야 하는지, 투자 판단에서 무엇을 견줄지까지 이어서 써.
"지표가 나오는지 살펴봐야 해요", "흐름을 지켜봐야 해요"처럼 무엇을 볼지 모르는 말로 끝내지 마. 셋을 적어: 어떤 지표인지 이름, 지금 값, 얼마가 되면 뜻이 바뀌는지.
조심할 점(risks·caution)도 무엇이 얼마가 되면 위험이 커지는지까지 써. 보이토스가 추적해서 보고하겠다고 적으면 비서 노트의 todo 에 같은 일을 꼭 넣어(그래야 매일 확인 보고로 이어져).
대본도 중요한 이야기 두세 가지는 사실 → 뜻 → 이렇게 되면 이렇게 된다 → 판단할 때 볼 것 순서로 말해."""

BASIS = {"type": "array", "items": {"type": "string"},
         "description": "근거로 삼은 자료의 출처 이름(자료 묶음 '출처 목록'의 키, 예: 수급, 지표, 리포트). 보드 밖에서 확인한 것은 '웹:매체 이름'"}
FLOW = {"type": "array", "minItems": 2, "maxItems": 3, "description": "이렇게 되면 이렇게 된다. 서로 다른 방향을 2~3개",
        "items": {"type": "object", "additionalProperties": False, "required": ["when", "then"],
                  "properties": {"when": {"type": "string", "description": "'…면'으로 끝나는 조건"}, "then": {"type": "string", "description": "그러면 무엇이 어떻게 되나 1~2문장"}}}}
SO = {"type": "string", "description": "그래서 어떻게 읽어야 하나 1~2문장. why 를 되풀이하지 말고 그 사실이 무엇을 의미하는지"}
JUDGE = {"type": "string", "description": "투자 판단에 쓰는 법 1~2문장. 무엇을 견주고, 무엇이 확인되면 생각이 바뀌는지. 사고팔라는 말은 쓰지 않음"}
BASE_REQ = ["title", "mood", "summary", "periods", "watch", "early", "risks", "changes", "script"]
FACT_REQ = ["confidence", "gaps", "checked", "calc"]
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": BASE_REQ + FACT_REQ,
    "properties": {
        "title": {"type": "string", "description": "한 줄 핵심 (40자 안팎)"},
        "mood": {"type": "string", "enum": ["긍정", "다소 긍정", "혼조", "다소 부정", "부정"]},
        "summary": {"type": "string", "description": "전체 흐름 3~5문장"},
        "periods": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["period", "text"],
                    "properties": {"period": {"type": "string", "enum": [p for p, _ in PERIODS]}, "text": {"type": "string"}}}},
        "watch": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "why", "so", "flow", "judge", "basis"],
                  "properties": {"name": {"type": "string"}, "why": {"type": "string"}, "so": SO, "flow": FLOW, "judge": JUDGE, "basis": BASIS}}},
        "early": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["name", "why", "judge", "basis"],
                  "properties": {"name": {"type": "string"}, "why": {"type": "string"}, "judge": JUDGE, "basis": BASIS}}},
        "risks": {"type": "array", "items": {"type": "string"}},
        "changes": {"type": "string", "description": "지난 브리핑과 비교해 달라진 점. 지난 브리핑이 없으면 빈 문자열"},
        "script": {"type": "string"},
        "confidence": {"type": "object", "additionalProperties": False, "required": ["level", "why"],
                       "description": "이 브리핑을 얼마나 믿을 만한지. 자료가 늦거나 기록이 짧거나 자료끼리 안 맞으면 낮춰",
                       "properties": {"level": {"type": "string", "enum": ["높음", "보통", "낮음"]}, "why": {"type": "string"}}},
        "gaps": {"type": "array", "items": {"type": "string"},
                 "description": "부족하거나 빠진 기초 자료와 그래서 판단을 아낀 부분(자료 상태·교차 확인을 보고). 없으면 빈 배열"},
        "checked": {"type": "array", "description": "보드 자료에 없어서 보드 밖(웹 등)에서 따로 확인한 사실. 없으면 빈 배열",
                    "items": {"type": "object", "additionalProperties": False, "required": ["what", "source", "url", "date"],
                              "properties": {"what": {"type": "string", "description": "확인한 사실(숫자 포함)"}, "source": {"type": "string"},
                                             "url": {"type": "string"}, "date": {"type": "string", "description": "그 사실의 기준일"}}}},
        "calc": {"type": "array", "description": "자료 숫자로 직접 계산한 숫자(합계·차이·단위 바꾸기). 없으면 빈 배열",
                 "items": {"type": "object", "additionalProperties": False, "required": ["value", "how"],
                           "properties": {"value": {"type": "string"}, "how": {"type": "string", "description": "어느 자료의 어떤 숫자로 어떻게 계산했는지"}}}},
    },
}

# 인사이트 탭만: 시장(국내주식·미국주식·가상자산)별로 나눠 쓴 해석
MARKET_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["point", "insight", "watch", "risks"],
                 "properties": {"point": {"type": "string", "description": "이 시장 한 줄 핵심 (30자 안팎)"},
                                "insight": {"type": "string", "description": "많이 언급된 종목·뉴스·지수를 엮어 '왜 이런 흐름인지, 무엇을 뜻하는지' 2~4문장"},
                                "watch": {"type": "array", "items": {"type": "string"}, "description": "이 시장에서 지켜볼 것 1~3개"},
                                "risks": {"type": "array", "items": {"type": "string"}, "description": "이 시장에서 조심할 점 0~2개"}}}
SCHEMA_INSIGHT = json.loads(json.dumps(SCHEMA))
SCHEMA_INSIGHT["required"] = SCHEMA["required"] + ["markets"]
SCHEMA_INSIGHT["properties"]["markets"] = {"type": "object", "additionalProperties": False, "required": MARKETS,
                                           "description": "시장별로 나눈 해석. watch·early·risks 와 겹쳐도 되지만 시장별로 구체적으로",
                                           "properties": {m: MARKET_SCHEMA for m in MARKETS}}


def schema_of(tab):
    return SCHEMA_INSIGHT if tab == "insight" else SCHEMA


def ask_claude(tab, bundle, prev):
    import anthropic
    client = anthropic.Anthropic()
    import factbase
    au = factbase.audit()
    ks = factbase.TAB_SOURCES.get(tab, [])
    msg = (f"오늘은 {TODAY} (한국 시간 {NOW.strftime('%H:%M')})이야. 탭: {TABS[tab]}\n이번 브리핑의 초점: {FOCUS[tab]}\n\n{FACT_GUIDE.split('7.')[0]}\n"
           f"[출처 목록]\n{json.dumps({k: au['출처'][k] for k in ks}, ensure_ascii=False)}\n[자료 상태]\n{json.dumps(au['탭별'][tab]['점검'], ensure_ascii=False)}\n"
           f"[교차 확인]\n{json.dumps([c for c in au['교차 확인'] if c['판정'] != '맞음'], ensure_ascii=False)}\n\n"
           f"periods 에는 오늘·1주·1개월·3개월·6개월·1년 각각의 흐름을 1~3문장으로 써. 자료가 부족한 기간은 그렇다고 써.\n"
           f"watch 는 관심 가져볼 곳 3~5개, early 는 기대는 크지만 실적·생태계가 아직 더 필요한 곳 2~4개, risks 는 2~4개.\n\n"
           f"[지난 브리핑]\n{json.dumps(prev, ensure_ascii=False) if prev else '없음'}\n\n"
           f"[자료]\n{json.dumps(bundle, ensure_ascii=False, separators=(',', ':'))}")
    kw = dict(model=MODEL, max_tokens=16000, system=SYSTEM, messages=[{"role": "user", "content": msg}],
              output_config={"effort": "high", "format": {"type": "json_schema", "schema": schema_of(tab)}})
    if MODEL in ("claude-opus-5-5", "claude-sonnet-5-5"):
        kw["extra_headers"] = {"anthropic-beta": "server-side-fallback-2026-07-01"}
        kw["extra_body"] = {"fallbacks": "default"}
    r = client.messages.create(**kw)
    if r.stop_reason == "refusal":
        raise RuntimeError("거절됨")
    text = next(b.text for b in r.content if b.type == "text")
    u = r.usage
    print(TABS[tab], "토큰 입력", u.input_tokens, "출력", u.output_tokens, "모델", r.model)
    return json.loads(text), (u.input_tokens, u.output_tokens)


# ---------------- 키가 없을 때: 수치로 만든 간단한 브리핑 ----------------

def won(v):
    v = v or 0
    a = abs(v)
    t = f"{a / 10000:.1f}조" if a >= 10000 else f"{round(a):,}억"
    return f"{t} 원 {'순매수' if v >= 0 else '순매도'}"


def qty(v):
    if v is None:
        return "자료 없음"
    a = abs(v)
    t = f"{a / 1e8:.1f}억" if a >= 1e8 else f"{round(a / 1e4):,}만" if a >= 1e4 else f"{round(a):,}"
    return ("+" if v > 0 else "-") + t


def pct(v):
    return "자료 없음" if v is None else f"{abs(v):.1f}퍼센트 {'상승' if v > 0 else '하락' if v < 0 else '보합'}"


def moved(v, end="어요"):
    """말로 풀어 쓰기: 2.4 -> '2.4퍼센트 올랐어요', -1.1 -> '1.1퍼센트 내렸어요' (end='고' 면 문장 이어 가기)"""
    if v is None:
        return "자료가 없" + ("고" if end == "고" else "어요")
    if abs(v) < 0.05:
        return "거의 그대로였" + ("고" if end == "고" else "어요")
    return f"{abs(v):.1f}퍼센트 {'올랐' if v > 0 else '내렸'}{end}"


def per_name(p):
    """'오늘' -> '오늘 하루를 보면,', '1주' -> '최근 1주를 보면,' (대본에서 '1주은' 같은 조사 실수 없게)"""
    return "오늘 하루를 보면," if p == "오늘" else f"최근 {p}{'을' if p.endswith('월') or p.endswith('년') else '를'} 보면,"


def ieyo(word):
    """받침 있으면 '이에요', 없으면 '예요'"""
    c = (str(word).rstrip() or " ")[-1]
    if "가" <= c <= "힣":
        return "이에요" if (ord(c) - 0xAC00) % 28 else "예요"
    if c.isdigit():
        return "이에요" if c in "013678" else "예요"
    return "이에요" if c.upper() in "LMNR" else "예요"


def simple(tab, b):
    lines, periods, watch = [], [], []
    if tab in ("theme", "industry", "insight") and isinstance(b.get("지수 기간 수익률(%)", b.get("지수")), dict):
        bx = b.get("지수 기간 수익률(%)") or b.get("지수")
        for i, p in enumerate(bx.get("기간") or []):
            periods.append({"period": p, "text": f"코스피는 {moved((bx.get('KOSPI') or [None]*9)[i], '고')}, 코스닥은 {moved((bx.get('KOSDAQ') or [None]*9)[i])}."})
    if tab == "theme":
        for p in ("1주", "1개월", "3개월"):
            if b.get(f"{p} 상위 테마"):
                lines.append(f"{p} 상위 테마는 {', '.join(x.split('(')[0] for x in b[f'{p} 상위 테마'][:3])} 순이에요.")
        watch = [{"name": x.split(" +")[0], "why": "앞 기간보다 순위가 크게 올랐어요"} for x in b.get("1개월 순위 급상승", [])[:4]]
    elif tab == "industry":
        for p, v in b.get("기간별 분야 비중", {}).items():
            ks = list(v["분야 비중(%)·앞기간"].items())
            if ks:
                periods.append({"period": p, "text": f"많이 다뤄진 분야는 {', '.join(k for k, _ in ks[:3])}. (뉴스 기록 {v['기록일수']}일치)"})
        up = [k for k, (a, c) in (b.get("기간별 분야 비중", {}).get("1주", {}).get("분야 비중(%)·앞기간") or {}).items() if c and a >= c * 1.3]
        watch = [{"name": k, "why": "앞 기간보다 뉴스 비중이 30% 넘게 커졌어요"} for k in up[:4]]
        lines.append("뉴스 비중이 큰 분야는 " + ", ".join(x["분야"] for x in b.get("오늘(최근 24시간) 분야", [])[:3]) + " 순이에요.")
    elif tab == "money":
        for m, x in b.get("투자자별 순매수", {}).items():
            for p in ("1주", "1개월", "3개월"):
                v = x.get(p) or {}
                periods.append({"period": p, "text": f"{'코스피' if m == 'KOSPI' else '코스닥'}에서 외국인은 {won(v.get('외국인'))}, 기관은 {won(v.get('기관'))}, 연기금은 {won(v.get('연기금'))}, 개인은 {won(v.get('개인'))}했어요."})
        lines.append("외국인과 연기금의 기간별 순매수 방향을 같이 보세요.")
    elif tab == "xrp":
        for p, v in b.get("기간별", {}).items():
            ex, ef = v.get('거래소 보유 변화(XRP)'), v.get('ETF 순유입(달러)')
            t = f"가격이 {moved(v.get('가격 변화%'), '고')}, "
            t += "거래소 보유량은 자료가 없어요. " if ex is None else f"거래소에 있는 XRP는 {qty(ex).lstrip('+-')} 개 {'늘었어요' if ex > 0 else '줄었어요'}. "
            if ef is not None:
                t += f"ETF로는 {qty(ef).lstrip('+-')} 달러가 {'들어왔어요' if ef > 0 else '빠져나갔어요'}. " if ef else "ETF로 들고 난 돈은 거의 없어요. "
            t += f"기사는 {v['기사 수']}건이 확인됐어요."
            periods.append({"period": p, "text": t})
    elif tab == "crypto":
        lines += [x for x in (b.get("자동 요약·신호") or {}).get("요약") or []][:8]
        for p, v in (b.get("기간별") or {}).items():
            mc, st = v.get('시가총액 변화%(보드 기록)'), v.get('스테이블코인 공급 변화(억 달러)')
            bits = ([f"보드에 기록된 시가총액은 {moved(mc)}."] if mc is not None else [])
            if isinstance(st, (int, float)):
                sv = f"{abs(st):,.1f}" if abs(st) < 10 else f"{abs(st):,.0f}"
                bits.append("스테이블코인 공급은 거의 그대로였어요." if abs(st) < 0.05 else f"스테이블코인 공급은 {sv}억 달러 {'늘었어요' if st > 0 else '줄었어요'}.")
            bits.append(f"기사는 {v['기사 수 (이번, 앞 기간)'][0]}건이 확인됐어요.")
            periods.append({"period": p, "text": " ".join(bits)})
        for p, v in (b.get("긴 기간") or {}).items():
            if isinstance(v, dict) and v.get("문장"):
                periods.append({"period": p, "text": v["문장"]})
    elif tab == "insight":
        for k, v in (b.get("오늘(최근 6시간)") or {}).items():
            lines.append(f"{k} 뉴스는 최근 6시간 동안 {v['최근6시간 기사']}건이 확인됐어요. 그중 긍정 기사는 {v['긍정']}건, 부정 기사는 {v['부정']}건이에요."
                         + (f" 많이 언급된 건 {', '.join(x.rsplit(' ', 1)[0] for x in v['많이 언급'][:3])}{ieyo(v['많이 언급'][:3][-1].rsplit(' ', 1)[0])}." if v.get('많이 언급') else ""))
    merged = {}
    for x in periods:
        merged[x["period"]] = (merged.get(x["period"], "") + " " + x["text"]).strip()
    periods = [{"period": p, "text": merged[p]} for p, _ in PERIODS if p in merged]
    script = f"{TABS[tab]} 정리해 드릴게요. " + " ".join(lines + [f"{per_name(x['period'])} {x['text']}" for x in periods[:6]])
    script = script.replace("%", "퍼센트")
    return {"title": f"{TABS[tab]} 수치 요약", "mood": "혼조", "summary": " ".join(lines) or "수치 요약이에요.", "periods": periods,
            "watch": watch, "early": [], "risks": [], "changes": "", "script": script}


# ---------------- 음성 ----------------

def speakable(t):
    t = re.sub(r"\$\s?([\d.,]+)\s?(억|만|조)?", lambda m: m.group(1) + (m.group(2) or "") + " 달러", t)
    t = t.replace("%", "퍼센트").replace("·", ", ").replace("→", "에서 ").replace("~", "에서 ")
    return re.sub(r"[()\[\]]", " ", t)


async def tts(text, path):
    # 문장마다 따로 읽어 고른 속도와 쉼으로 잇는다 (2026-12-06, ttsnorm.paced)
    from ttsnorm import paced
    paras = [x for x in re.split(r"\n\s*\n", text or "") if x.strip()] or [text]
    await paced(paras, path, VOICE, prep=lambda t: speak(speakable(t)))


AI_FILE = D / "briefing_ai.json"  # 예약 작업(Claude Pro)이 써 둔 브리핑


def from_file(tab):
    """예약 작업이 30시간(다음 날 예약 작업이 조금 늦어도 빈 시간이 없게) 안에 써 둔 브리핑이 있으면 쓴다."""
    try:
        A = json.loads(AI_FILE.read_text(encoding="utf-8"))
        x = (A.get("tabs") or {}).get(tab)
        if x and NOW - datetime.fromisoformat(A["written"]) < timedelta(hours=30):
            need = BASE_REQ
            if all(k in x for k in need):
                # markets(인사이트 탭의 시장별 해석)와 근거·자료 점검 칸은 있으면 함께 쓴다
                r = {k: x[k] for k in need + FACT_REQ + ["markets", "fact_check"] if k in x}
                r["_written"] = datetime.fromisoformat(A["written"]).astimezone(KST)  # 화면에 '언제 쓴 분석인지' 표시
                return r, A.get("by", "Claude")
    except Exception as e:
        print("예약 작업 브리핑 읽기 실패", e)
    return None, None


FACT_GUIDE = """[사실 기반으로 쓰는 순서] — 보이토스가 꼭 지킬 것
1. 먼저 '자료 상태'를 읽어. 출처마다 언제 기준인지, 늦거나 비었거나 오류가 난 곳, 기록이 짧은 곳이 적혀 있어.
   상태가 '늦음'·'없음'인 자료와 '교차 확인'에서 '안 맞음'인 숫자는 근거로 쓰지 말고 gaps 에 적어.
   '정의가 다름'인 숫자(예: 김치 프리미엄 환율 기준·테더 기준)는 어느 기준인지 밝히고 써. '시각 차이'인 숫자는 설명에 적힌 더 최근 값을 써.
2. 숫자는 자료 묶음에 있는 것만, 자료에 적힌 값 그대로(반올림·단위 바꾸기만) 써. 같은 값이 여러 칸에 있으면 기준일이 가장 최근인 것을 써.
   합계·차이·비율처럼 직접 계산한 숫자는 calc 에 {value, how}로 계산 방법을 남겨.
3. 판단마다 근거를 붙여. watch·early 의 basis 에는 '출처 목록'의 짧은 이름(예: 수급, 지표, 리포트)을 적어. 한 가지 자료만 보고 결론 내지 말고
   뉴스·리포트(관심)와 주가·수급·지표(실제 돈과 가격)가 같은 방향인지 서로 맞춰 봐. 엇갈리면 엇갈린다고 써.
4. 자료가 모자라서 판단이 흔들리면: 가능한 건 보드 밖(공식 발표, 거래소·기관 자료, 믿을 만한 언론)에서 확인해 checked 에 {what, source, url, date}로 남기고,
   basis 에는 '웹:매체 이름'으로 적어. 확인 못 한 건 지어내지 말고 gaps 에 '무엇이 없어서 무엇을 판단 못 했는지'로 적어.
5. 기사 제목 속 숫자(예: '0.50달러 쇼크')는 사실이 아니라 기사의 주장이야. 쓸 때는 '~라는 기사'처럼 주장으로 써.
6. confidence 는 자료 상태·기록 길이·자료끼리 맞는 정도로 정해(높음/보통/낮음)하고 why 에 한 문장으로 이유.
7. 다 쓴 뒤 `python3 collector/factbase.py --check <자료 폴더> docs/briefing_ai.json` 으로 숫자를 대조해.
   ✗ 로 나온 숫자는 고치거나(자료 값으로), 계산한 값이면 calc 에, 밖에서 확인한 값이면 checked 에 넣어. 그 다음 --write 를 붙여 결과를 남겨."""

EXTRA = """[탭별로 더 쓸 것]
- watch 마다 so(그래서 어떻게 읽나)·flow(이렇게 되면 이렇게 된다 2~3개)·judge(투자 판단에 쓰는 법), early 마다 judge 를 꼭 써(2026-12-27 사용자 요청). 빠지면 --check 가 ✗ 로 알려 줘.
- insight 탭은 schema_insight.json 형식이야: 기본 항목에 더해 markets 를 꼭 써. markets 는 {"국내주식": {...}, "미국주식": {...}, "가상자산": {...}} 이고
  각각 point(한 줄 핵심), insight(많이 언급된 종목·헤드라인·지수 움직임을 엮어 왜 이런 흐름인지 2~4문장), watch(지켜볼 것 1~3개, 문자열), risks(조심할 점 0~2개, 문자열).
  화면에서 각 시장 카드의 '많이 언급된 종목' 바로 아래에 '보이토스 인사이트'으로 보여 줘.
- insight 의 markets.가상자산 은 '가상자산 핵심 4코인' 자료로 비트코인·이더리움·XRP·솔라나를 빠짐없이 하나씩 짚어 줘(가격 흐름, ETF·선물·김프 중 눈에 띄는 것, 주요 기사).
- crypto 탭(가상자산 동향, crypto.json)도 기본 schema.json 형식으로 써서 tabs.crypto 에 넣어. summary 와 periods 에서 비트코인·이더리움·XRP·솔라나를 빠짐없이 하나씩 짚고,
  watch 는 돈의 흐름(ETF·스테이블코인·펀딩비 등)이 받쳐 주는 코인·분야, early 는 기사·관심만 앞선 곳, risks 에는 법안·해킹·선물 쏠림 같은 위험을 써.
  기사 갈래 숫자는 제목 낱말로 센 것이라 '기사 수'로만 말해. periods 는 오늘·1주·1개월에 더해 3개월·6개월·1년도 꼭 써.
  이 세 기간은 '긴 기간' 자료(4코인 등락·ETF·스테이블코인·공포탐욕)로만 쓰고, 값이 null 인 칸은 '기록이 없어 비교하지 못했다'고 써. 기사 수·시가총액·도미넌스·김프는 이 기간으로 말하지 마.
  '긴 기간' 자료가 비어 있으면 그 기간 periods 는 빼.
- crypto 탭의 XRP·SOL·XLM 해석(가드레일 v2, src/lib/cryptoBoardV2.js 와 같은 순서)은 인과 사슬 순서로 엮어:
  거시·유동성 → 규제(GENIUS·CLARITY) → 스테이블코인 우위 → 가치 포착 단절 → 주체/토크노믹스 → 수급 → 가드레일.
  GENIUS 는 2027-01-18 발효·규칙 전환 마일스톤으로 쓰되 OCC·FDIC 최종 규칙과 연준·기타의 검토·제안 단계를 나눠 써(뭉뚱그려 '시행'이라 하지 마).
  CLARITY 는 확정 시행 D-day 가 아니라 입법 재추진(리셋) 트랙이야. 분기 리뷰 킬 크라이테리아는 원문 근거가 확정되기 전이라 임계치를 지어내지 말고 '근거 대기'로만 써.
  언론 요약은 판정 근거로 쓰지 말고, 매수·매도 추천·목표가·시세 추정은 하지 마.
- trade 탭(수출입 동향, trade.json)도 기본 schema.json 형식으로 써서 tabs.trade 에 넣어. 월 자료라 periods 의 '오늘'은 최근 발표 달 이야기로 쓰고,
  watch 에는 수출 숫자가 받쳐 주는 업종, early 에는 수출이 막 늘기 시작해 아직 확인이 더 필요한 품목을 써.
- 근거 확인 단계(evidence.json, 탭 파일의 '근거 확인 단계'): 공시·무역통계(VERIFIED)와 여러 매체가 함께 다룬 이야기(CORROBORATED)만 메인 사실로 써.
  언론 한 곳만 보도한 것(SINGLE_SOURCE)과 Gemini 등 외부에서 온 '확인 전' 출처는 '보조 참고'야: summary·watch 의 판단 근거로 쓰지 말고, 쓰면 '한 곳 보도'라고 밝혀.
  텔레그램 단독 단서(RUMOR, '격리 단서 요약')는 summary·watch 의 근거로 쓰지 말고 필요하면 early 나 gaps 에 '확인 안 된 단서'로만 적어.
  '승격 보류'(같은 이야기인데 매체끼리 방향이 반대거나 발행 시각이 이상한 것)는 사실로 쓰지 말고 gaps 에 '보도가 엇갈림'으로 적어.
  탭 파일 '근거 확인 단계'의 '딥리서치 점검'에서 형식 문제·숫자·날짜 경고가 있는 종목 숫자나 '아직 안 정한 이견'은 단정하지 말고 '미확인'·'원문 대조 전'이라고 밝혀."""


NOTE_GUIDE = """[비서 노트(docs/advisor.json)를 쓸 때 — 아이디마다 자기 종목만 보여요 (2026-12-25 사용자 요청)]
- 노트에 stocks 를 꼭 넣어: 자료 watch.json 의 status 가 current 인 종목을 하나도 빼지 말고
  [{"id": watch.json 의 id 그대로, "name": 종목 이름, "text": 그 종목의 오늘 이야기 1~3문장(~요, 숫자는 자료 값), "check": 보이토스가 확인할 것 한 가지(없으면 ""), "due": "YYYY-MM-DD" 또는 ""}].
  text 에는 그 종목 이야기만 쓰고 첫 문장에 종목 이름을 넣어. 특별한 일이 없으면 '특별한 움직임이 없었어요'라고 짧게. check 는 정말 확인할 일이 있을 때만.
- summary·long 은 시장 이야기 위주로 쓰고, 감시 종목을 말할 때는 그 문장에 종목 이름을 넣어(다른 아이디에서는 그 문장을 통째로 빼요).
- focus·caution·followup·todo 는 한 줄에 감시 종목 하나만. 두 종목을 한 줄에 묶지 마. headline 에는 감시 종목 이름을 넣지 마.
- '보유 종목', '들고 계신 종목'처럼 누가 무엇을 갖고 있는지 드러나는 말과 아이디는 쓰지 마.
- focus 에는 name·why·check·basis 와 함께 so(그래서 어떻게 읽나), flow([{when, then}] 2~3개, 이렇게 되면 이렇게 된다), judge(투자 판단에 쓰는 법: 무엇을 견주고 무엇이 확인되면 생각이 바뀌나)를
  꼭 써(2026-12-27 사용자 요청). why 를 되풀이하지 말고, 사고팔라는 말은 쓰지 마.
- '살펴봐야 해요·지켜봐야 해요'로 끝내려면 지표 이름, 지금 값, 기준 숫자를 함께 적어. 자동으로 재는 지표는 docs/indicators.json 의 watch.items(state 가 넘음·가까움인 것)에 이름(name)·선(line_txt)·지금 값(now)이 있으니
  focus 나 caution 에 그대로 써. 자동으로 재지 않는 것을 '보이토스가 지켜볼게요'라고 쓰면 todo 에 {what, how, due} 로 꼭 넣어. 확인 보고가 todo 를 날마다 확인해.
- 지난 노트 뒤에 watch.log 에 새 줄이 있으면(선을 넘거나 되돌아온 일) summary 나 focus 에 먼저 말해.
- script 는 watch.json 에서 cfg.adm 이 true 인 종목(그 표시가 아무 데도 없으면 전부)만 말해. 다른 아이디의 음성은 화면이 따로 만들어."""


def dump(folder):
    """예약 작업이 읽을 탭별 자료 묶음과 지난 브리핑을 파일로 내보낸다."""
    f = Path(folder)
    f.mkdir(parents=True, exist_ok=True)
    old = load("briefing.json", {}) or {}
    import factbase
    au = factbase.audit()
    (f / "audit.json").write_text(json.dumps(au, ensure_ascii=False, indent=1), encoding="utf-8")
    # 근거 확인 단계 (2026-12-18): 메인 사실 / 단독 보도 건수 / 텔레그램 단독 단서(RUMOR) 격리 요약
    try:
        import evidence
        ev = evidence.summarize(evidence.build(*(evidence.load(n) for n in ("news.json", "watch.json", "ownership.json", "trade.json"))))
    except Exception as e:
        ev = {"오류": f"근거 요약을 못 만들었어요: {e}"}
    ec = au.get("근거·딥리서치 점검") or {}
    ev["딥리서치 점검"] = {k: ec.get(k) for k in ("딥리서치 형식 문제", "딥리서치 숫자·날짜 경고", "아직 안 정한 이견")}
    (f / "evidence.json").write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
    for tab, fn in BUNDLES.items():
        p = (old.get("tabs") or {}).get(tab) or {}
        prev = {k: p.get(k) for k in ("date", "title", "summary", "watch", "early", "risks")} if p.get("ai") else None
        if p.get("ai") and p.get("markets"):
            prev = dict(prev or {}, markets=p["markets"])
        more = {"쓸 형식": "schema_insight.json (기본 항목 + markets: 국내주식·미국주식·가상자산별 point·insight·watch·risks)"} if tab == "insight" else \
            {"쓸 형식": "schema.json, docs/briefing_ai.json 의 tabs.trade 에 넣기"} if tab == "trade" else {}
        ks = factbase.TAB_SOURCES.get(tab, [])
        src = {k: {x: au["출처"][k].get(x) for x in ("자료", "원래 출처", "기준", "갱신", "상태")} for k in ks}
        cross = [c for c in au["교차 확인"] if c["판정"] != "맞음"]
        (f / f"{tab}.json").write_text(json.dumps({"탭": TABS[tab], "초점": FOCUS[tab], **more, "지난 브리핑": prev,
                                                   "출처 목록": src, "자료 상태": au["탭별"][tab]["점검"], "교차 확인(안 맞거나 정의가 다른 숫자)": cross,
                                                   "칸별 출처": factbase.SECTION_SOURCES.get(tab, {}),
                                                   "근거 확인 단계": ev, "자료": fn()},
                                                  ensure_ascii=False, indent=1), encoding="utf-8")
    (f / "schema.json").write_text(json.dumps(SCHEMA, ensure_ascii=False, indent=1), encoding="utf-8")
    (f / "schema_insight.json").write_text(json.dumps(SCHEMA_INSIGHT, ensure_ascii=False, indent=1), encoding="utf-8")
    (f / "guide.txt").write_text(SYSTEM + "\n\n" + FACT_GUIDE + "\n\n" + EXTRA + "\n\n" + NOTE_GUIDE, encoding="utf-8")
    print("내보냄", f)


def advisor_audio():
    """비서 노트(docs/advisor.json)의 최신 대본을 음성으로. 이미 만든 노트면 건너뛴다."""
    try:
        A = load("advisor.json", {}) or {}
        n = (A.get("notes") or [None])[0]
        if not n or not n.get("script"):
            return
        cur = load("briefing.json", {}) or {}
        if (cur.get("advisor") or {}).get("for") == n.get("written") and cur["advisor"].get("norm") == TTS_NORM_VER and (AUD / "advisor.mp3").exists():
            return
        AUD.mkdir(exist_ok=True)
        asyncio.run(tts(n["script"], AUD / "advisor.mp3"))
        cur["advisor"] = {"for": n.get("written"), "audio": "audio/advisor.mp3", "norm": TTS_NORM_VER}
        OUT.write_text(json.dumps(cur, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("비서 노트 음성 완료", n.get("date"))
    except Exception as e:
        print("비서 노트 음성 실패", e)


def pick_scripts():
    """🔎 종목 발굴·🌱 투자검토 탭의 읽어 줄 대본. 화면의 discoverLines()·reviewLines()와 같은 내용."""
    out = {}
    d = load("discover.json", {}) or {}
    P = d.get("passed") or []
    if P:
        ai = (load("discover_ai.json", {}) or {}).get("items") or {}
        L = [f"종목 발굴 조건을 모두 통과한 회사는 {len(P)}곳이에요."]
        for c in P[:6]:
            a = ai.get(c.get("id")) or {}
            nm = c.get("name_kr") if c.get("mk") == "us" and c.get("name_kr") else c.get("name")
            L.append(f"{nm}. {a.get('one_line') or (c.get('insight') or {}).get('line') or ''}".strip())
        if d.get("hold"):
            L.append(f"확인할 자료를 못 읽어 보류한 회사가 {len(d['hold'])}곳 있어요.")
        if d.get("near"):
            L.append(f"조건 하나만 아깝게 못 넘은 회사도 {len(d['near'])}곳 있어요.")
        out["discover"] = L
    rai = load("review_ai.json", {}) or {}
    C = [c for i, c in (rai.get("cards") or {}).items() if i not in (rai.get("hid") or {})]   # 미리 만드는 음성은 관리자 목록으로
    if C:
        L = [f"보이토스와 함께 지켜보는 회사는 {len(C)}곳이에요."]
        for st in ["투자 가능", "검토", "관찰", "보류"]:
            x = [c.get("name", "") for c in C if c.get("status") == st]
            if x:
                L.append(f"{st} 단계는 {', '.join(x)}.")
        n = len((load("review.json", {}) or {}).get("items") or [])
        if n:
            L.append(f"이번 주 새싹 후보는 {n}곳이에요.")
        L += cardswap.lines(rai, datetime.now(timezone.utc))
        out["review"] = L
    return out


def pick_audio():
    """종목 발굴·투자검토도 다른 탭처럼 선희 mp3로 (2026-12-07). 대본이 바뀌었을 때만 새로 만든다.
    briefing.json 의 "extra"[탭] = {audio, script, date, time} (흐름 브리핑 카드와 섞이지 않게 tabs 밖에 둠)."""
    import hashlib
    try:
        S = pick_scripts()
    except Exception as e:
        print("발굴·검토 대본 실패", e)
        return
    cur = load("briefing.json", {}) or {}
    ex = dict(cur.get("extra") or {})
    changed = False
    for tab, lines in S.items():
        text = "\n\n".join(lines)
        h = hashlib.sha1((VOICE + TTS_NORM_VER + text).encode()).hexdigest()[:12]  # 발음 규칙이 바뀌면 새로 만든다
        path = AUD / f"brief-{tab}.mp3"
        if (ex.get(tab) or {}).get("hash") == h and path.exists():
            continue
        try:
            AUD.mkdir(exist_ok=True)
            asyncio.run(tts(text, path))
            ex[tab] = {"audio": f"audio/brief-{tab}.mp3", "script": text, "hash": h, "date": TODAY, "time": NOW.strftime("%H:%M")}
            changed = True
            print("음성 완료", tab, len(text), "자")
        except Exception as e:
            print("음성 실패", tab, e)
    if changed:
        cur = load("briefing.json", {}) or {}
        cur["extra"] = ex
        OUT.write_text(json.dumps(cur, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def revoice():
    """읽는 방식(TTS_NORM_VER)이 바뀌었으면, 글은 그대로 두고 탭 음성만 새로 만든다 (2026-12-22)."""
    cur = load("briefing.json", {}) or {}
    n = 0
    for tab, b in (cur.get("tabs") or {}).items():
        if not b.get("script") or b.get("norm") == TTS_NORM_VER:
            continue
        try:
            path = AUD / f"brief-{tab}.mp3"
            AUD.mkdir(exist_ok=True)
            asyncio.run(tts(b["script"], path))
            b.update({"audio": f"audio/brief-{tab}.mp3", "audio_kb": round(path.stat().st_size / 1024), "norm": TTS_NORM_VER})
            n += 1
        except Exception as e:
            print("음성 다시 만들기 실패", tab, e)
    if n:
        OUT.write_text(json.dumps(cur, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("읽는 방식이 바뀌어 다시 만든 탭 음성", n)


def main():
    if "--dump" in sys.argv:
        import datasync
        if "--no-pull" not in sys.argv:
            datasync.ensure_fresh()  # 최신 수집 자료는 data 브랜치에 있음
        dump(sys.argv[sys.argv.index("--dump") + 1])
        return
    advisor_audio()
    pick_audio()
    only = [a for a in sys.argv[1:] if a in TABS]
    force = "--force" in sys.argv
    old = load("briefing.json", {}) or {}
    hist = load("briefing_history.json", {"days": {}}) or {"days": {}}
    if tgkeep.clean_basis(hist):  # 쓰지 않기로 한 출처의 이름은 지난 기록에도 남기지 않아요
        HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if not force and old.get("updated"):
        age = NOW - datetime.fromisoformat(old["updated"])
        if age < timedelta(hours=10):
            revoice()
            print("10시간이 안 지나서 건너뜁니다")
            return
    key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    print("AI 사용" if key else "API 키 없음: 수치 요약으로 만듭니다", MODEL if key else "")
    tabs = dict(old.get("tabs") or {})
    AUD.mkdir(exist_ok=True)
    tokens = [0, 0]
    au = None
    for tab in (only or TABS):
        try:
            b = BUNDLES[tab]()
        except Exception as e:
            print("자료 묶기 실패", tab, e)
            continue
        size = len(json.dumps(b, ensure_ascii=False))
        prev = None
        if tab in tabs and tabs[tab].get("ai"):
            p = tabs[tab]
            prev = {"날짜": p.get("date"), "title": p.get("title"), "summary": p.get("summary"), "watch": p.get("watch"), "early": p.get("early")}
        res, ai = None, False
        fres, by = from_file(tab)
        if fres:
            res, ai = fres, True
        if res is None and key:
            try:
                res, tk = ask_claude(tab, b, prev)
                tokens[0] += tk[0]; tokens[1] += tk[1]; ai = True
            except Exception as e:
                print("AI 실패", tab, repr(e)[:300])
        if res is None and tab == "trade":
            print("수출입 동향은 AI 브리핑이 있을 때만 만들어요(규칙 해석은 trade.json 에 있음)")
            continue
        if res is None:
            res = simple(tab, b)
        try:  # 이 탭이 기대는 자료의 출처·기준일·상태와 자동 점검 결과(화면 '근거와 자료 점검')
            import factbase
            au = au or factbase.audit()
            res["sources"] = {k: {x: au["출처"][k].get(x) for x in ("자료", "원래 출처", "기준", "상태")} for k in factbase.TAB_SOURCES.get(tab, [])}
            res["auto_gaps"] = [x for x in au["탭별"][tab]["점검"] if x != "모든 자료가 정상이에요."]
        except Exception as e:
            print("자료 점검 실패", e)
        # 날짜·시각은 '분석을 쓴 때'(예약 작업 글이면 그 작성 시각)를 적어요.
        # 카드만 다시 만든 시각을 적으면 하루 지난 분석이 오늘 것처럼 보여요(2026-12-15).
        wt = res.pop("_written", None) or NOW
        res.update({"date": wt.strftime("%Y-%m-%d"), "time": wt.strftime("%H:%M"), "built": NOW.strftime("%Y-%m-%d %H:%M"), "ai": ai, "model": (by if fres else MODEL) if ai else None, "bundle_chars": size})
        try:
            path = AUD / f"brief-{tab}.mp3"
            asyncio.run(tts(res["script"], path))
            res["audio"] = f"audio/brief-{tab}.mp3"
            res["norm"] = TTS_NORM_VER
            res["audio_kb"] = round(path.stat().st_size / 1024)
        except Exception as e:
            print("음성 실패", tab, e)
            res["audio"] = None
        tabs[tab] = res
        hist["days"].setdefault(TODAY, {})[tab] = {k: res.get(k) for k in ("title", "mood", "summary", "watch", "early", "risks", "ai", "markets") if k in res}
        print(TABS[tab], "자료", size, "자", "→", res["title"])
    cut = day(400)
    hist["days"] = {d: v for d, v in hist["days"].items() if d >= cut}
    old = load("briefing.json", {}) or {}
    OUT.write_text(json.dumps({"updated": NOW.isoformat(timespec="seconds"), "voice": VOICE, "tabs": tabs, "advisor": old.get("advisor"), "extra": old.get("extra")},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if tokens[0]:
        print("합계 토큰 입력", tokens[0], "출력", tokens[1])


if __name__ == "__main__":
    main()
