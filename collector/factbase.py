"""보이토스 기초 자료 점검과 숫자 대조 (무료, AI 없음)

보이토스(매일 예약 작업)가 브리핑을 쓰기 전·후에 돌리는 도구예요.

1) 자료 점검  --audit DIR
   탭마다 어떤 자료(출처)를 쓰는지, 각 자료가 언제 기준인지, 늦거나 비었거나 오류가 난 곳,
   기록이 짧아 긴 기간 판단이 어려운 곳, 같은 숫자를 두 곳에서 모을 때 서로 맞는지(교차 확인)를
   DIR/audit.json 으로 적어요. briefing.py --dump 가 자동으로 불러요.
2) 다시 모으기  --refill DIR
   늦은 자료를 모으는 GitHub 작업(workflow)을 다시 돌리고, 끝나면 data 브랜치에서 새 자료를 받아
   DIR 를 다시 만들어요. (클라우드 작업 환경에서는 네이버 등 원래 사이트에 바로 못 가서 GitHub 작업으로 모아요.)
3) 숫자 대조  --check DIR [docs/briefing_ai.json] [--write]
   보이토스가 쓴 브리핑의 숫자가 그 탭 자료 묶음(DIR/<탭>.json)에 실제로 있는지 하나씩 대조해요.
   자료에 없는 숫자는 '확인 안 됨'으로 알려 주고, --write 를 주면 결과를 브리핑 파일의 tabs.<탭>.fact_check 에 적어요.
   보이토스가 직접 계산한 숫자는 calc 에, 보드 밖(웹)에서 확인한 사실은 checked 에 적으면 통과로 봐요.
   대본에 '서명할지 말하지 않았어요'처럼 귀로 들으면 헷갈리는 말이 있어도 알려 줘요.
4) 비서 노트 대조  --check-advisor DIR [docs/advisor.json] [--write]
"""
import json
import os
import re
import subprocess
import sys
import time
from bisect import bisect_left
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
REPO = os.environ.get("GITHUB_REPOSITORY", "shbaek126-arch/invest-board")


def load(name, default=None):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def ts(v):
    """여러 모양의 시각을 UTC datetime 으로."""
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v, timezone.utc)
        s = str(v)
        if re.fullmatch(r"\d{8}", s):
            return datetime.strptime(s, "%Y%m%d").replace(tzinfo=KST)
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=KST)
    except Exception:
        return None


def market_slack():
    """주말·월요일 장 전에는 '장 마감 뒤 하루 한 번' 자료가 금요일 기준이어도 정상이에요."""
    k = NOW.astimezone(KST)
    return 72 if k.weekday() >= 5 or (k.weekday() == 0 and k.hour < 18) else 0


# ---------------- 출처 목록 ----------------
# key: 브리핑에서 근거(basis)로 쓰는 짧은 이름
# every: 이 시간(시간 단위)보다 오래되면 '늦음'.  mkt: 장이 쉬는 날에는 여유를 줌.  wf: 다시 모으는 GitHub 작업

def _asof_flows(d):
    k = (d.get("investors") or {}).get("KOSPI") or []
    dep = d.get("deposit") or []
    org = ((d.get("top") or {}).get("ORGANIZATION-KOSPI-DAY") or {}).get("asof")
    return f"수급 {k[-1][0] if k else '?'} · 예탁금 {dep[-1][0] if dep else '?'}" + (f" · 기관 종목별 {org}" if org else "")


def _asof_ind(d):
    ds = sorted(c["date"] for c in d.get("cards", []) if c.get("date"))
    return f"{ds[0]} ~ {ds[-1]}" if ds else None


def _asof_xrp(d):
    m = d.get("market") or []
    ch = sorted(((d.get("chain") or {}).get("days") or {}))
    et = (d.get("etf") or {}).get("totals") or []
    return f"시세 {m[-1][0] if m else '?'} · 거래소 보유 {ch[-1] if ch else '?'} · ETF {et[-1][0] if et else '?'}"


def _asof_trade(d):
    ms = [m["ym"] for m in d.get("months") or [] if m.get("exp") is not None]
    return f"{ms[-1]} 발표분" if ms else None


def _asof_research(d):
    ds = [x[5] for x in d.get("items", []) if x[5]]
    return f"{max(ds)} 리포트까지" if ds else None


def _asof_holdings(d):
    ps = sorted({f.get("period") for f in d.get("filers", []) if f.get("period")})
    return f"보고 기준 {ps[0]} ~ {ps[-1]}" if ps else None


def _days(d):
    ds = sorted((d.get("days") or {}).keys())
    return f"{len(ds)}일 기록 ({ds[0]}부터)" if ds else None


SOURCES = {
    "뉴스": dict(file="news.json", name="투자·일반 뉴스", origin="국내외 언론 RSS·구글 뉴스", every=1, wf="collect.yml",
               asof=lambda d: f"{len(d.get('items', []))}건, {min(x['time'] for x in d['items'])[:10]}부터" if d.get("items") else None),
    "시세": dict(file="market/idx.json", name="지수·환율 지금 값", origin="네이버 증권", every=1, mkt=True, wf="collect.yml"),
    "뉴스분석": dict(file="insights.json", name="뉴스 분위기·언급 종목·분야 비중", origin="보드 뉴스 집계", every=1, wf="collect.yml"),
    "뉴스기록": dict(file="insight_history.json", name="시장별 뉴스 분위기 기록", origin="보드 뉴스 집계(하루 단위)", every=30, wf="collect.yml", asof=_days),
    "분야기록": dict(file="sector_history.json", name="분야별 뉴스 비중 기록", origin="보드 뉴스 집계(하루 단위)", every=30, wf="collect.yml", asof=_days),
    "기관기사": dict(file="institutions.json", name="세계 금융기관 기사", origin="블랙록·아크 등 기관 뉴스", every=1, wf="collect.yml"),
    "리포트": dict(file="research.json", name="증권사 리포트 제목·건수", origin="네이버 증권 리서치", every=30, wf="briefing.yml", asof=_asof_research),
    "테마": dict(file="themes.json", name="국내 테마 오늘 등락", origin="네이버 증권 테마", every=1, mkt=True, wf="collect.yml",
                off=3),  # 장이 닫힌 시간에는 themes.py 가 3시간마다만 받아요
    "테마수익률": dict(file="theme_perf.json", name="테마·지수 기간 수익률", origin="네이버 증권 일별 시세", every=30, mkt=True, wf="perf.yml",
                  asof=lambda d: f"{d.get('asof')} 종가"),
    "수급": dict(file="flows.json", name="투자자별 순매수·증시 자금", origin="네이버 증권(KRX 집계)·금융투자협회", every=30, mkt=True, wf="collect.yml", asof=_asof_flows),
    "종목수급": dict(file="whobuys.json", name="종목·분야별 외국인·기관 순매수, 국민연금", origin="네이버 증권·국민연금 공개자료", every=30, mkt=True, wf="whobuys.yml",
                 asof=lambda d: f"{d.get('asof')} 장 마감"),
    "지분": dict(file="ownership.json", name="종목별 지분 구조(대주주·5% 주주·임원 매매)", origin="DART 전자공시·나스닥", every=30, wf="ownership.yml",
               asof=lambda d: f"{len(d.get('items', []))}종목" + (f", 남은 {d['pending']}종목" if d.get("pending") else "")),
    "프로필": dict(file="profile.json", name="회사 프로필(제품·매출 비중·거래 관계·직원·연구개발·공장·공시)", origin="DART 전자공시·네이버 증권·SEC EDGAR", every=30, wf="profile.yml",
                asof=lambda d: f"{len(d.get('items', []))}종목" + (f", 남은 {d['pending']}종목" if d.get("pending") else "")),
    "13F": dict(file="holdings.json", name="세계 큰손 보유 종목(13F)", origin="미국 SEC EDGAR", every=30, wf="holdings.yml", asof=_asof_holdings),
    "지표": dict(file="indicators.json", name="투자지표 26개(금리·환율·VIX 등)", origin="네이버 증권·FRED·CoinGecko 등", every=4, wf="indicators.yml", asof=_asof_ind),
    "코인시장": dict(file="crypto.json", name="가상자산 시장·ETF·파생·스테이블코인", origin="CoinGecko·DefiLlama·Farside·OKX·업비트", every=1.5, wf="crypto.yml"),
    "관심코인": dict(file="coin_pool.json", name="관심 코인(보드에서 고른 코인) 시세·선물·기사", origin="CoinGecko·OKX·업비트", every=2, wf="crypto.yml",
                 asof=lambda d: f"{len(d.get('items', {}))}종"),
    "가드레일관측": dict(file="crypto_obs.json", name="가상자산 가드레일 관측(XRP·SOL·XLM)", origin="XRP 원장·솔라나 RPC·스텔라 재단·연방관보·업비트·CoinGecko·DefiLlama", every=8, wf="crypto.yml"),
    "코인추적": dict(file="coin_track.json", name="코인 추적_1종 온도·걸림돌·판정", origin="OKX·CoinGecko·코인베이스·업비트", every=3, wf="crypto.yml"),
    "XRP": dict(file="xrp.json", name="XRP 시세·거래소 보유량·ETF·기사", origin="CoinGecko·XRPL 원장·XRP Insights", every=1.5, wf="xrp.yml", asof=_asof_xrp),
    "수출입": dict(file="trade.json", name="월 수출입 동향", origin="산업통상부 보도자료(관세청 잠정치)", every=30, wf="trade.yml", asof=_asof_trade),
    "종합분석": dict(file="hangyeol.json", name="보이토스 종합 분석(온도계·분야 국면)", origin="보드 자료 계산", every=2, wf="news_audio.yml"),
    "보유감시": dict(file="watch.json", name="보유·감시 종목 시세·기사", origin="네이버 증권·야후·구글 뉴스", every=2, wf="watch.yml"),
}

# 탭마다 쓰는 출처
TAB_SOURCES = {
    "insight": ["시세", "뉴스", "뉴스분석", "뉴스기록", "테마수익률", "리포트", "지표", "코인시장"],
    "industry": ["뉴스분석", "분야기록", "기관기사", "테마수익률", "리포트", "지표", "수출입"],
    "money": ["수급", "종목수급", "13F", "지표", "리포트"],
    "own": ["지분", "종목수급"],
    "profile": ["프로필"],
    "theme": ["테마", "테마수익률", "종목수급", "리포트"],
    "xrp": ["XRP", "코인시장", "지표", "보유감시"],
    "trade": ["수출입", "리포트", "지표"],
    "crypto": ["코인시장", "XRP", "지표"],
    "advisor": ["종합분석", "보유감시", "지표", "수급", "코인시장"],
}

# 투자지표 중 탭마다 실제로 쓰는 지표(이 밖의 지표 문제는 그 탭 점검에 넣지 않음). 없으면 전부
IND_OF = {"industry": {"export", "semi", "sox", "wti", "usdkrw"}, "trade": {"export", "semi", "usdkrw", "sox"},
          "money": {"usdkrw", "foreign", "deposit", "credit", "kr10y", "us10y", "dollar", "vix"},
          "xrp": {"btc", "kimp", "fng", "dom", "stable", "funding", "fedbs"},
          "crypto": {"btc", "kimp", "fng", "dom", "stable", "funding", "fedbs", "dollar", "us10y", "vix"}}

# 탭 자료 묶음의 칸 이름 → 출처 (dump 할 때 '칸별 출처'로 같이 내보냄)
SECTION_SOURCES = {
    "insight": {"지수 기간 수익률(%)": ["테마수익률"], "지금 지수·환율(하루 등락)": ["시세"], "오늘(최근 6시간)": ["뉴스", "뉴스분석"], "기간별 뉴스 분위기": ["뉴스기록"],
                "증권사 시황·전략·경제 리포트": ["리포트"], "많이 다뤄진 종목 리포트(최근 30일, [이번,앞 30일])": ["리포트"],
                "시장 지표(투자지표 탭)": ["지표"], "가상자산 핵심 4코인(비트코인·이더리움·XRP·솔라나)": ["코인시장"]},
    "industry": {"오늘(최근 24시간) 분야": ["뉴스분석"], "기간별 분야 비중": ["분야기록"], "국내 테마 분야 기간 수익률": ["테마수익률"],
                 "지수 기간 수익률(%)": ["테마수익률"], "세계 금융기관 기사(7일)": ["기관기사"], "기관 기사 제목": ["기관기사"],
                 "증권사 산업 리포트": ["리포트"], "분야별 외국인·기관 순매수(억원)": ["종목수급"], "산업 관련 지표": ["지표"]},
    "money": {"투자자별 순매수": ["수급"], "증시 자금": ["수급"], "외국인·기관 순매수 상위 종목": ["수급"], "세계 기관 13F": ["13F"],
              "여러 기관이 함께 담은 종목": ["13F"], "증권사 투자전략 리포트": ["리포트"], "분야별 외국인·기관 순매수(억원)": ["종목수급"],
              "국민연금 보유 상위": ["종목수급"], "돈 흐름 관련 지표": ["지표"]},
    "theme": {"지수": ["테마수익률"], "오늘 강한 테마": ["테마"], "오늘 약한 테마": ["테마"], "분야 기간 수익률": ["테마수익률"],
              "증권사 종목 리포트 많이 나온 종목(30일, [이번,앞])": ["리포트"], "증권사 산업 리포트": ["리포트"],
              "분야별 외국인·기관 순매수(억원)": ["종목수급"]},
    "xrp": {"현재": ["XRP"], "보완 자료": ["XRP"], "이번에 못 받은 자료": ["XRP"], "기간별": ["XRP"], "최근 기사(시세 전망 제외)": ["XRP"], "가상자산 시장(가상자산 동향 탭)": ["코인시장"],
            "코인 지표": ["지표"], "XRP 추세(종목 감시 탭)": ["보유감시"]},
    "crypto": {"자동 요약·신호": ["코인시장"], "핵심 4코인": ["코인시장"], "시장": ["코인시장"], "기간별": ["코인시장"], "긴 기간": ["코인시장", "XRP"], "ETF": ["코인시장", "XRP"],
               "파생·옵션": ["코인시장"], "비트코인 네트워크": ["코인시장"], "돈의 흐름": ["코인시장"], "보유처(비트코인)": ["코인시장"], "국내": ["코인시장"],
               "갈래별 최근 기사": ["코인시장"]},
    "trade": {"월별(최근 25개월)": ["수출입"], "품목": ["수출입"], "지역": ["수출입"], "규칙으로 뽑은 해석": ["수출입"],
              "증권사 경제·시황 리포트": ["리포트"], "수출 관련 지표": ["지표"]},
}


def evening_lag(key, d, now=None):
    """네이버는 기관 종목별 값을 저녁 20시 30~40분대(KST)에 그날 값으로 바꾼다. 20:45 뒤에도 앞 거래일 값이면 '늦음'(다시 모을 작업에 들어감)."""
    if key not in ("수급", "종목수급"):
        return None
    F = d if key == "수급" else load("flows.json", {}) or {}
    last = str(F.get("top_last") or "")
    if not re.fullmatch(r"\d{8}", last):
        return None
    due = datetime.strptime(last + "2045", "%Y%m%d%H%M").replace(tzinfo=KST)
    if (now or NOW) < due:
        return None
    have = [str(d.get("asof") or "")] if key == "종목수급" else [str(t.get("asof") or "") for k, t in (F.get("top") or {}).items() if k.endswith("-DAY")]
    old = [x for x in have if x < last]
    return f"종목별 순매수가 아직 {min(old) or '기준일 미확인'} 값이에요(최근 거래일 {last})" if old else None


def source_info(key):
    s = SOURCES[key]
    d = load(s["file"])
    row = {"출처": key, "자료": s["name"], "원래 출처": s["origin"], "파일": "docs/" + s["file"]}
    if d is None:
        row.update(상태="없음", 문제=["파일이 없거나 읽을 수 없어요"])
        return row
    u = ts(d.get("updated") or d.get("written")) if isinstance(d, dict) else None
    if u is None and isinstance(d, dict) and d.get("days"):
        u = ts(max(d["days"]) + "T23:59:00+09:00")
    age = (NOW - u).total_seconds() / 3600 if u else None
    allow = s["every"] + (market_slack() if s.get("mkt") else 0)
    if s.get("off"):
        k = NOW.astimezone(KST)
        if k.weekday() >= 5 or not (850 <= k.hour * 100 + k.minute <= 1600):
            allow = max(allow, s["off"])
    probs = []
    if age is None:
        probs.append("갱신 시각을 알 수 없어요")
    elif age > allow * 1.5:
        probs.append(f"{age:.0f}시간 전 자료예요(보통 {s['every']:g}시간마다 갱신)")
    errs = d.get("errors") if isinstance(d, dict) else None
    if errs:
        probs += [f"수집 오류 · {k}: {v}" for k, v in (errs.items() if isinstance(errs, dict) else enumerate(errs))][:6]
    if key == "지표":
        nm = {c["id"]: c["name"] for c in d.get("cards", [])}
        probs = [re.sub(r"수집 오류 · (\w+):", lambda m: f"수집 오류 · {nm.get(m.group(1), m.group(1))}[{m.group(1)}]:", x) for x in probs]
    lag = evening_lag(key, d) if isinstance(d, dict) else None
    if lag:
        probs.append(lag)
    asof = None
    try:
        asof = s["asof"](d) if s.get("asof") else None
    except Exception:
        pass
    row.update(갱신=u.astimezone(KST).strftime("%m-%d %H:%M") if u else None, 기준=asof,
               상태="늦음" if lag or any("시간 전 자료" in p for p in probs) else ("일부 오류" if probs else "정상"), 문제=probs)
    return row


def _cpi_gap(last):
    """미국 소비자물가: 다음 달 물가 지수는 나왔는데 1년 전 같은 달 지수가 없어 상승률을 못 구한 경우 그 이유."""
    try:
        h = json.loads((ROOT / "data" / "indicators_hist.json").read_text(encoding="utf-8"))
        raw = {d[:7]: v for d, v in h.get("_raw_cpi") or []}
    except Exception:
        return None
    later = sorted(m for m in raw if m > last[:7])
    for m in later:
        prev = f"{int(m[:4]) - 1}{m[4:]}"
        if prev not in raw:
            return (f"미국 소비자물가 상승률: {last[:7]}까지예요. {m} 물가 지수는 나왔지만 1년 전 {prev} 지수가 "
                    + ("(2025년 미국 정부 업무 중단으로) " if prev == "2025-10" else "") + f"자료에 없어 {m} 상승률은 계산할 수 없어요. 다음 달 발표분부터 다시 이어져요.")
    return None


def coverage_notes():
    """기록 길이가 짧아 긴 기간 판단이 어려운 곳, 항목별로 오래된 곳."""
    out = []
    for f, nm in (("insight_history.json", "시장별 뉴스 분위기"), ("sector_history.json", "분야별 뉴스 비중")):
        h = load(f, {}) or {}
        n = len(h.get("days") or {})
        if n < 30:
            out.append({"출처": "뉴스기록" if f.startswith("insight") else "분야기록",
                        "내용": f"{nm} 기록이 {n}일치뿐이에요. 1개월 이상 기간의 뉴스 흐름은 아직 판단 근거가 약해요(주가·리포트·수급은 1년치 있음)."})
    I = load("indicators.json", {}) or {}
    for c in I.get("cards", []):
        if not c.get("value") and c.get("value") != 0:
            out.append({"출처": "지표", "id": c["id"], "내용": f"{c['name']}: 이번에 값을 못 받았어요."})
            continue
        fq = str(c.get("freq") or "")
        lim = 140 if "분기" in fq else 50 if "매월" in fq or "달" in fq else 12 if "매주" in fq else 5
        dd = ts(c.get("date"))
        if dd and (NOW - dd).days > lim and c["id"] == "cpi" and _cpi_gap(c["date"]):
            out.append({"출처": "지표", "id": c["id"], "내용": _cpi_gap(c["date"])})
        elif dd and (NOW - dd).days > lim:
            out.append({"출처": "지표", "id": c["id"], "내용": f"{c['name']}: {c['date']} 기준이라 {(NOW - dd).days}일 지났어요({c.get('freq', '')} 발표)."})
    H = load("holdings.json", {}) or {}
    for f in H.get("filers", []):
        p = ts(f.get("period"))
        if p and (NOW - p).days > 200:
            if f.get("nt_after"):
                why = f"그 뒤 분기({', '.join(f['nt_after'])})는 보유 내역 대신 '다른 회사가 대신 보고한다'는 알림(13F-NT)만 냈어요"
            elif (NOW - p).days > 320:
                why = "그 뒤로 SEC에 새 13F를 내지 않았어요. 운용을 접었거나 보고 의무가 없어졌을 수 있어요"
            else:
                why = "최근 공시를 못 찾았을 수 있어요"
            out.append({"출처": "13F", "내용": f"{f['name']} 13F 보유 내역이 {f['period']} 기준이라 오래됐어요. {why}."})
    X = load("xrp.json", {}) or {}
    ch = sorted(((X.get("chain") or {}).get("days") or {}))
    if ch:
        first = ts(ch[0] + "T00:00:00+09:00")
        span = (NOW - first).days if first else 0
        if span and len(ch) < span * 0.6:
            out.append({"출처": "XRP", "내용": f"XRP 거래소 보유량 기록이 {span}일 동안 {len(ch)}번뿐이라 중간에 빈 날이 있어요. 기간 비교는 가장 가까운 기록끼리 한 거예요."})
    T = load("trade.json", {}) or {}
    ms = [m["ym"] for m in T.get("months") or [] if m.get("exp") is not None]
    if ms:
        k = NOW.astimezone(KST)
        want = (k.replace(day=1) - timedelta(days=1)).strftime("%Y-%m") if k.day >= 3 else (k.replace(day=1) - timedelta(days=32)).strftime("%Y-%m")
        if ms[-1] < want:
            out.append({"출처": "수출입", "내용": f"수출입 동향이 {ms[-1]}까지예요. {want} 발표분이 아직 안 들어왔어요."})
    return out


def _num(v):
    try:
        return float(v)
    except Exception:
        return None


def crosscheck():
    """같은 숫자를 두 곳에서 모을 때 서로 맞는지. note 는 정의가 원래 달라서 생기는 차이 설명."""
    I = {c["id"]: c for c in (load("indicators.json", {}) or {}).get("cards", [])}
    C = load("crypto.json", {}) or {}
    F = load("flows.json", {}) or {}
    X = load("xrp.json", {}) or {}
    W = load("watch.json", {}) or {}
    coin = {x["s"]: x for x in C.get("coins", [])}
    out = []

    def add(what, a, b, tol, note=""):
        if a[1] is None or b[1] is None:
            return
        diff = abs(a[1] - b[1]) / max(abs(a[1]), abs(b[1]), 1e-9) * 100
        ok = diff <= tol
        out.append({"항목": what, "값": [f"{a[0]} {a[1]:,.4g}", f"{b[0]} {b[1]:,.4g}"], "차이%": round(diff, 1),
                    "판정": "맞음" if ok else (("시각 차이" if note.startswith("오늘 장중") else "정의가 다름") if note else "안 맞음"), **({"설명": note} if note and not ok else {})})

    v = lambda k: _num((I.get(k) or {}).get("value"))
    add("비트코인 가격(달러)", ("투자지표", v("btc")), ("가상자산 동향", _num((coin.get("BTC") or {}).get("p"))), 3)
    fng = C.get("fng") or []
    add("공포·탐욕 지수", ("투자지표", v("fng")), ("가상자산 동향", _num(fng[-1][1]) if fng else None), 10)
    add("비트코인 도미넌스(%)", ("투자지표", v("dom")), ("가상자산 동향", _num((C.get("global") or {}).get("btc_dom"))), 2)
    st = C.get("stable") or []
    add("스테이블코인 시가총액(억 달러)", ("투자지표", v("stable") / 1e8 if v("stable") else None), ("가상자산 동향", _num(st[-1][1]) * 10 if st else None), 3)
    add("김치 프리미엄(%)", ("투자지표(환율 기준)", v("kimp")), ("가상자산 동향(테더 기준)", _num((C.get("kimchi") or {}).get("kimp"))), 25,
        "투자지표는 원/달러 환율로, 가상자산 동향은 업비트 테더(USDT) 값으로 계산해요. 테더 값에 이미 국내 웃돈이 붙어 있어 차이가 나요. 쓸 때 어느 기준인지 밝혀 주세요.")
    add("비트코인 펀딩비(연 환산 %)", ("투자지표(하루 평균)", v("funding")), ("가상자산 동향(지금 8시간 값)", _num(((C.get("deriv") or {}).get("BTC") or {}).get("fund_y"))), 25,
        "투자지표는 하루 평균, 가상자산 동향은 지금 이 순간 8시간 값이라 다를 수 있어요. 쓸 때 어느 값인지 밝혀 주세요.")
    k = (F.get("investors") or {}).get("KOSPI") or []
    # 오늘 줄은 장중에 계속 바뀌어요. 두 자료를 모은 시각이 다르면 '안 맞음'이 아니라 시각 차이로 봐요.
    fnote = ""
    ti, tf = ts(I and (load("indicators.json", {}) or {}).get("updated")), ts(F.get("updated"))
    if k and str(k[-1][0]) == NOW.astimezone(KST).strftime("%Y%m%d") and ti and tf and abs((tf - ti).total_seconds()) > 1800:
        fnote = (f"오늘 장중 값이라 모은 시각에 따라 달라요(투자지표 {ti.astimezone(KST):%H:%M}, 기관·수급 {tf.astimezone(KST):%H:%M}). "
                 "쓸 때는 기관·수급 쪽(더 최근) 값을 쓰세요.")
    add("외국인 코스피 20일 순매수(억원)", ("투자지표", v("foreign")), ("기관·수급", sum((r[2] or 0) for r in k[-20:]) if k else None), 2, fnote)
    dep = F.get("deposit") or []
    add("고객 예탁금(억원)", ("투자지표", v("deposit")), ("기관·수급", _num(dep[-1][1]) if dep else None), 1)
    add("신용융자(억원)", ("투자지표", v("credit")), ("기관·수급", _num(dep[-1][3]) if dep else None), 1)
    m = X.get("market") or []
    wx = next((i for i in W.get("items", []) if i.get("id") == "XRP"), {})
    add("XRP 가격(달러)", ("XRP 추적", _num(m[-1][1]) if m else None), ("가상자산 동향", _num((coin.get("XRP") or {}).get("p"))), 4)
    add("XRP 가격(달러)", ("XRP 추적", _num(m[-1][1]) if m else None), ("종목 감시", _num(wx.get("last"))), 4)
    return out


def evidence_check():
    """근거 확인 단계(evidence.json 요약)와 🔬 딥리서치 숫자·날짜 정합성 (2026-12-18)
    - 건수: 메인 사실·단독 보도(보조 참고)·격리 단서(RUMOR)·교차 확인 보류
    - 딥리서치: 형식 문제(출처 연결·RUMOR 단독 주장·출처 없는 숫자) / 숫자·날짜 경고(날짜 역전, 미확인인데 단정, 공시 본문 금액 미반영) / 아직 안 정한 이견"""
    try:
        import evidence  # noqa: PLC0415
        import watchresearch  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        return {"오류": str(e)}
    ev = load("evidence.json") or {}
    cnt = ((ev.get("summary") or {}).get("건수")) or {}
    doc = load("watch_research.json") or {}
    errs = evidence.check_research(doc)
    warns = watchresearch.warnings(doc, load("filings.json") or {})
    open_md = [f"{sid}: {r.get('topic')}" + (f" — {r['pending']}" if r.get("pending") else "")
               for sid, x in (doc.get("items") or {}).items() for r in x.get("model_disagreements") or []
               if r.get("resolved") is False or not r.get("resolved")]
    return {"근거 단계 건수": cnt, "근거 목록 갱신": ev.get("updated"),
            "격리 단서 요약": {k: ((ev.get("summary") or {}).get("격리 단서 요약") or {}).get(k) for k in ("주장 갈래별", "감시 종목별")},
            "딥리서치 형식 문제": errs, "딥리서치 숫자·날짜 경고": warns, "아직 안 정한 이견": open_md,
            "읽는 법": "형식 문제가 있는 딥리서치 줄과 '아직 안 정한 이견'은 브리핑의 메인 근거로 쓰지 말고, 쓰면 '미확인'·'원문 대조 전'이라고 밝혀요."}


def audit():
    keys = sorted({k for v in TAB_SOURCES.values() for k in v})
    src = {k: source_info(k) for k in keys}
    cov = coverage_notes()
    cross = crosscheck()
    tabs = {}
    for tab, ks in TAB_SOURCES.items():
        ids = IND_OF.get(tab)
        keep = lambda k, txt, cid=None: not (k == "지표" and ids and (cid or (re.search(r"\[(\w+)\]", txt) or [None, None])[1]) not in ids)
        bad = [f"{k}: {p}" for k in ks for p in src[k]["문제"] if keep(k, p)]
        bad += [f"{c['출처']}: {c['내용']}" for c in cov if c["출처"] in ks and keep(c["출처"], c["내용"], c.get("id"))]
        tabs[tab] = {"출처": [k for k in ks], "점검": bad or ["모든 자료가 정상이에요."]}
    stale = sorted({SOURCES[k]["wf"] for k, r in src.items() if r["상태"] in ("늦음", "없음")})
    return {"점검 시각": NOW.astimezone(KST).isoformat(timespec="minutes"), "출처": src, "기록 길이·항목별 점검": cov,
            "교차 확인": cross, "탭별": tabs, "다시 모을 작업": stale, "근거·딥리서치 점검": evidence_check(),
            "읽는 법": "브리핑의 basis 에는 '출처' 칸의 짧은 이름(예: 수급, 지표)을 적어요. 상태가 '늦음'·'없음'인 자료와 '교차 확인'에서 '안 맞음'인 숫자는 "
                    "근거로 쓰지 말고 gaps 에 적어요. '정의가 다름'은 어느 기준인지 밝히고 쓰면 돼요. '시각 차이'는 설명에 적힌 더 최근 값을 쓰세요."}


# ---------------- 다시 모으기 ----------------

def gh(*args):
    return subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=60)


def refill(folder, wait_min=12):
    a = audit()
    wfs = a["다시 모을 작업"]
    if not wfs:
        print("늦은 자료가 없어요. 다시 모을 것 없음.")
        return a
    print("다시 모을 작업:", ", ".join(wfs))
    start = datetime.now(timezone.utc) - timedelta(seconds=30)
    sent = []
    for wf in wfs:
        r = gh("-X", "POST", f"repos/{REPO}/actions/workflows/{wf}/dispatches", "-f", "ref=main")
        if r.returncode == 0:
            sent.append(wf)
        else:
            print("작업 요청 실패", wf, (r.stderr or r.stdout)[:200])
    end = time.time() + wait_min * 60
    left = set(sent)
    while left and time.time() < end:
        time.sleep(30)
        for wf in list(left):
            r = gh(f"repos/{REPO}/actions/workflows/{wf}/runs?per_page=5&event=workflow_dispatch")
            try:
                runs = [x for x in json.loads(r.stdout)["workflow_runs"] if ts(x["created_at"]) >= start]
            except Exception:
                runs = []
            if runs and all(x["status"] == "completed" for x in runs):
                print("끝남", wf, runs[0].get("conclusion"))
                left.discard(wf)
    if left:
        print("아직 안 끝남(기다리기 그만):", ", ".join(sorted(left)))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import datasync
    datasync.pull()
    subprocess.run([sys.executable, str(ROOT / "collector" / "briefing.py"), "--dump", str(folder), "--no-pull"], check=False)
    a2 = audit()
    print("다시 점검:", {k: r["상태"] for k, r in a2["출처"].items() if r["상태"] != "정상"} or "모두 정상")
    return a2


# ---------------- 숫자 대조 ----------------
UNIT = {"조": 1e12, "억": 1e8, "만": 1e4, "천": 1e3}
NUM_RX = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)\s*(조|억|만|천)?")
SKIP_AFTER = re.compile(r"^\s*(월|일|년|개월|주|시간|시|분|초|거래일|분기|번째|위|단계|부|차)")


def numbers_in(obj):
    """자료 묶음 안의 모든 숫자(문자열 속 숫자 포함)."""
    out = []

    def walk(x):
        if isinstance(x, bool) or x is None:
            return
        if isinstance(x, (int, float)):
            out.append(abs(float(x)))
        elif isinstance(x, str):
            for v, *_ in parse_amounts(x, keep_all=True):
                out.append(v)
        elif isinstance(x, dict):
            for k, v in x.items():
                walk(k); walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(obj)
    return sorted(set(out))


def parse_amounts(text, keep_all=False):
    """'1조 272억', '3억 9488만', '52.4퍼센트', '1,313.6원' → (값, 마지막 자리 크기). 날짜·기간 숫자는 뺌."""
    res = []
    toks = list(NUM_RX.finditer(text))
    i = 0
    while i < len(toks):
        m = toks[i]
        raw, unit = m.group(1).replace(",", ""), m.group(2)
        after = text[m.end():m.end() + 4]
        val = abs(float(raw))
        dec = len(raw.split(".")[1]) if "." in raw else 0
        step = 10 ** -dec
        if unit:
            val *= UNIT[unit]; step *= UNIT[unit]
            # '1조 272억', '3억 9488만' 처럼 이어지는 큰 단위 합치기
            j = i + 1
            while j < len(toks) and toks[j].start() - toks[j - 1].end() <= 1 and toks[j].group(2) and UNIT[toks[j].group(2)] < UNIT[toks[j - 1].group(2) or "천"]:
                n2 = toks[j]
                val += abs(float(n2.group(1).replace(",", ""))) * UNIT[n2.group(2)]
                step = UNIT[n2.group(2)]
                j += 1
            i = j
        else:
            i += 1
        if not keep_all:
            if not unit and SKIP_AFTER.match(after):
                continue
            if not unit and dec == 0 and (val <= 10 or 1990 <= val <= 2100):
                continue
        res.append((val, step, bool(unit)))
    return res


def found(val, step, pool, unit=True):
    """자료 숫자 p 를 원·억원·만 단위 등으로 바꿔 봤을 때 반올림 범위 안에 들면 있는 것으로 봐요.
    '억·조·만'이 붙지 않은 숫자는 단위를 바꾸지 않고 그대로만 비교해요(엉뚱한 숫자가 우연히 맞지 않게)."""
    tol = max(step, abs(val) * 0.002)
    for sc in ((1, 1e4, 1e6, 1e8, 1e12) if unit else (1,)):
        lo, hi = (val - tol) / sc, (val + tol) / sc
        k = bisect_left(pool, lo)
        if k < len(pool) and pool[k] <= hi:
            return True
    return False


TEXT_KEYS = ("title", "summary", "changes", "headline", "long")


def texts_of(x, tab=None):
    """대조할 문장들(대본 script 는 이 문장들을 말로 바꾼 것이라 뺌)."""
    out = []
    for k in TEXT_KEYS:
        if isinstance(x.get(k), str):
            out.append((k, x[k]))
    for p in x.get("periods") or []:
        out.append((f"periods.{p.get('period')}", p.get("text") or ""))
    for k in ("watch", "early", "focus"):
        for it in x.get(k) or []:
            if isinstance(it, dict):
                out.append((f"{k}.{it.get('name', '')}", " ".join(str(it.get(f) or "") for f in ("why", "check", "so", "judge")) + " " + " ".join(f"{o.get('when')} {o.get('then')}" for o in it.get("flow") or [])))
            else:
                out.append((k, str(it)))
    for k in ("risks", "caution", "todo"):
        for it in x.get(k) or []:
            # todo 는 2026-12-08부터 {what, how, due} (보이토스가 직접 확인할 일)
            out.append((k, " ".join(str(it.get(f) or "") for f in ("what", "how")) if isinstance(it, dict) else str(it)))
    for f in x.get("followup") or []:
        out.append(("followup", str(f.get("now") or "")))
    for mk, m in (x.get("markets") or {}).items():
        out.append((f"markets.{mk}", " ".join([m.get("point") or "", m.get("insight") or ""] + list(m.get("watch") or []) + list(m.get("risks") or []))))
    return out


# '서명할지 말하지 않았어요'는 귀로 들으면 '서명하지 말하지'처럼 들려요(2026-12-23 사용자 요청) → '서명 여부를 밝히지 않았어요'
HARD_TO_HEAR = re.compile(r"([가-힣]+)지\s+(?:아직\s+)?(?:말하|밝히|말씀하|언급하)지\s+(?:않|못)[가-힣]*")


def hard_to_hear(text):
    """소리로 들으면 헷갈리는 '…ㄹ지 말하지 않았어요' 꼴을 찾아요. '오르지 …'처럼 ㄹ 받침이 없는 말은 빼요."""
    return [m.group(0) for m in HARD_TO_HEAR.finditer(text or "") if (ord(m.group(1)[-1]) - 0xAC00) % 28 == 8]


def spoken_bad(x):
    return [(where, s) for where, t in texts_of(x) + [("script", x.get("script") or "")] for s in hard_to_hear(t)]


def thin(x):
    """사실만 적고 뜻·조건·판단을 빼먹은 줄(2026-12-27 사용자 요청). watch·focus 는 so·flow(둘 이상)·judge, early 는 judge 가 있어야 해요."""
    out = []
    for k, need in (("watch", ("so", "flow", "judge")), ("focus", ("so", "flow", "judge")), ("early", ("judge",))):
        for it in x.get(k) or []:
            if not isinstance(it, dict):
                out.append((k, "이름·뜻·조건·판단으로 나눠 적어 주세요"))
                continue
            miss = [f for f in need if not it.get(f)]
            if "flow" in need and it.get("flow") and (len(it["flow"]) < 2 or not all(o.get("when") and o.get("then") for o in it["flow"])):
                miss.append("flow 둘 이상(when·then)")
            if miss:
                out.append((f"{k}.{it.get('name')}", f"{', '.join(miss)} 칸이 비었어요"))
    return out


# "과열 구간에 들어서는 지표가 나오는지 살펴봐야 해요"처럼 무엇을 볼지 모르는 말(2026-12-27 사용자 요청)
LOOK = re.compile(r"(살펴|지켜|눈여겨|확인|주의|조심|유의|점검|따져)[가-힣]*\s?[가-힣]*\s?(해요|돼요|필요해요|때예요|좋아요|봐요|보세요)[.!]?$")
LOOSE = re.compile(r"지표|신호|변수|종목|업종|흐름|움직임|상황|변동성|분위기|수급|추세|이슈|시장|소식|여부|이어지는지|나오는지")
NAMED = re.compile(r"\d|보이토스|코스피|코스닥|나스닥|S&P|다우|VIX|공포지수|공포·탐욕|금리|환율|달러|물가|고용|실업|수출|유가|스프레드|예탁금|신용융자|외국인|기관|연기금|펀딩비|프리미엄|"
                   r"거래대금|거래량|평균선|RSI|OBV|ETF|FOMC|연준|한국은행|공시|실적|영업이익|매출|임상|계약|법안|관세|삼성전자|하이닉스|엔비디아|비트코인|이더리움|XRP|솔라나|스테이블코인")


def vague(text):
    """이름도 숫자도 없이 '살펴봐야 해요'로 끝나는 문장. 지표 이름과 기준을 적거나, 보이토스가 추적해 언제 어디에 보고하는지 적어야 해요"""
    return [t for t in re.split(r"(?<=[.!?])\s+", text or "") if LOOK.search(t.strip()) and LOOSE.search(t) and not NAMED.search(t)]


def vague_of(x):
    return [(where, s) for where, t in texts_of(x) + [("script", x.get("script") or "")] + [(f"stocks.{q.get('name')}", q.get("text")) for q in x.get("stocks") or [] if isinstance(q, dict)] for s in vague(t)]


def check_one(x, pool, valid_sources):
    extra = []
    for c in x.get("calc") or []:
        if c.get("how"):
            extra += [v for v, *_ in parse_amounts(str(c.get("value", "")), keep_all=True)]
    for c in x.get("checked") or []:
        if c.get("source"):
            extra += [v for v, *_ in parse_amounts(str(c.get("what", "")) + " " + str(c.get("value", "")), keep_all=True)]
    pool = sorted(set(pool) | set(extra))
    n, miss = 0, []
    for where, t in texts_of(x):
        for val, step, un in parse_amounts(t):
            n += 1
            if not found(val, step, pool, un):
                # 문맥 몇 글자
                s = f"{val:,.10g}"
                miss.append({"where": where, "num": s, "text": t[:160]})
    basis_bad = []
    for k in ("watch", "early"):
        for it in x.get(k) or []:
            if not isinstance(it, dict):
                continue
            b = it.get("basis") or []
            if not b:
                basis_bad.append(f"{k}.{it.get('name')}: 근거(basis) 없음")
            for s in b:
                if valid_sources and s not in valid_sources and not str(s).startswith("웹:"):
                    basis_bad.append(f"{k}.{it.get('name')}: '{s}'는 출처 목록에 없음")
    # 같은 숫자 문장이 여러 칸에 나오면 한 번만
    seen, uniq = set(), []
    for m in miss:
        if (m["num"], m["where"]) not in seen:
            seen.add((m["num"], m["where"])); uniq.append(m)
    return {"at": NOW.astimezone(KST).isoformat(timespec="minutes"), "numbers": n, "matched": n - len(miss),
            "unmatched": uniq[:40], "basis_bad": basis_bad[:20],
            "calc": len(x.get("calc") or []), "checked": len(x.get("checked") or []), "gaps": len(x.get("gaps") or [])}


def bundle_pool(folder, tab):
    p = Path(folder) / f"{tab}.json"
    b = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    # 지난 브리핑의 숫자는 빼요(어제 숫자를 오늘 사실처럼 다시 쓰지 않게). 어제와 비교한 숫자는 calc 에 적으면 돼요.
    return numbers_in({k: v for k, v in b.items() if k != "지난 브리핑"}), list(b.get("출처 목록", {}).keys())


def check_briefing(folder, path, write=False):
    path = Path(path)
    A = json.loads(path.read_text(encoding="utf-8"))
    bad = 0
    for tab, x in (A.get("tabs") or {}).items():
        pool, srcs = bundle_pool(folder, tab)
        if not pool:
            print(f"[{tab}] 자료 묶음이 없어 대조를 건너뛰어요")
            continue
        r = check_one(x, pool, srcs)
        bad += len(r["unmatched"]) + len(r["basis_bad"])
        print(f"[{tab}] 숫자 {r['numbers']}개 중 {r['matched']}개가 자료와 맞음 · 계산 {r['calc']} · 웹 확인 {r['checked']} · 빠진 자료 {r['gaps']}")
        for m in r["unmatched"]:
            print(f"   ✗ {m['num']}  ({m['where']}) {m['text']}")
        for m in r["basis_bad"]:
            print(f"   ✗ {m}")
        for where, s in spoken_bad(x):
            bad += 1
            print(f"   ✗ 귀로 들으면 헷갈리는 문장  ({where}) '{s}' → '…할지' 대신 '… 여부를'로 고쳐 주세요")
        for where, s in thin(x):
            bad += 1
            print(f"   ✗ 뜻과 판단 빠짐  ({where}) {s}")
        for where, s in vague_of(x):
            bad += 1
            print(f"   ✗ 무엇을 볼지 없음  ({where}) '{s}' → 지표 이름과 숫자 기준을 적거나, 보이토스가 언제 확인해 어디에 보고할지 적어 주세요")
        if write:
            x["fact_check"] = r
    if write:
        path.write_text(json.dumps(A, ensure_ascii=False, indent=1), encoding="utf-8")
        print("결과를 적었어요:", path)
    print("확인 안 된 것 합계", bad)
    return bad


def note_stocks(n, watch):
    """비서 노트의 종목 이야기가 아이디마다 나뉘는 모양인지(briefing.py NOTE_GUIDE). 틀린 곳을 [(자리, 내용)] 으로."""
    cur = {i["id"]: i["name"].split(" (")[0].strip() for i in (watch or {}).get("items", []) if i.get("status") == "current"}
    rows = n.get("stocks") or []
    have = {s.get("id"): s for s in rows if isinstance(s, dict)}
    out = [("stocks", f"{nm} 이야기가 없어요") for i, nm in cur.items() if not (have.get(i) or {}).get("text")]
    big = {"삼성전자", "SK하이닉스", "엔비디아", "애플", "테슬라", "마이크로소프트", "아마존", "알파벳", "메타", "브로드컴", "TSMC", "비트코인", "이더리움"}  # 화면 NM_BIG
    names = [nm for nm in cur.values() if nm not in big]
    for i, s in have.items():
        more = [nm for nm in names if nm in (s.get("text") or "") and nm != cur.get(i)]
        if more:
            out.append((f"stocks {s.get('name')}", f"다른 종목이 섞였어요: {', '.join(more)}"))
    if any(nm in (n.get("headline") or "") for nm in names):
        out.append(("headline", "감시 종목 이름은 제목에 넣지 않아요"))
    for k in ("focus", "caution", "followup", "todo"):
        for x in n.get(k) or []:
            t = json.dumps(x, ensure_ascii=False)
            two = [nm for nm in names if nm in t]
            if len(two) > 1 and "비트코인" not in t:
                out.append((k, f"한 줄에 종목이 둘 이상이에요: {', '.join(two)}"))
    return out


def check_advisor(folder, path, write=False):
    path = Path(path)
    A = json.loads(path.read_text(encoding="utf-8"))
    notes = A.get("notes") or []
    if not notes:
        print("노트 없음")
        return 0
    n = notes[0]
    pool = []
    for tab in ("insight", "industry", "money", "theme", "xrp", "trade", "crypto"):
        pool += bundle_pool(folder, tab)[0]
    for f in ("hangyeol.json", "watch.json", "indicators.json", "briefing_history.json", "advisor.json", "checks_ai.json"):
        d = load(f)
        if d:
            if f == "advisor.json":
                d = {"notes": (d.get("notes") or [])[1:8]}  # 지난 노트(followup 의 '그때 말한 숫자')
            if f == "watch.json":
                d = {"items": [{k: i.get(k) for k in ("last", "chg", "trend", "signals", "moves", "flows", "disc", "say")} for i in d.get("items", [])]}
            pool += numbers_in(d)
    r = check_one(n, sorted(set(pool)), list(SOURCES))
    print(f"[비서 노트 {n.get('date')}] 숫자 {r['numbers']}개 중 {r['matched']}개가 자료와 맞음")
    for m in r["unmatched"]:
        print(f"   ✗ {m['num']}  ({m['where']}) {m['text']}")
    heard = spoken_bad(n)
    for where, s in heard:
        print(f"   ✗ 귀로 들으면 헷갈리는 문장  ({where}) '{s}' → '…할지' 대신 '… 여부를'로 고쳐 주세요")
    mixed = note_stocks(n, load("watch.json"))
    for where, s in mixed:
        print(f"   ✗ 종목 나누기  ({where}) {s}")
    short = thin(n)
    for where, s in short:
        print(f"   ✗ 뜻과 판단 빠짐  ({where}) {s}")
    loose = vague_of(n)
    for where, s in loose:
        print(f"   ✗ 무엇을 볼지 없음  ({where}) '{s}' → 지표 이름과 숫자 기준을 적거나 todo 에 넣고 보이토스가 확인하겠다고 적어 주세요")
    if write:
        n["fact_check"] = r
        path.write_text(json.dumps(A, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(r["unmatched"]) + len(heard) + len(mixed) + len(short) + len(loose)


def main():
    a = sys.argv[1:]
    write = "--write" in a
    a = [x for x in a if x != "--write"]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, folder = a[0], (a[1] if len(a) > 1 else "/tmp/bund")
    if cmd == "--audit":
        Path(folder).mkdir(parents=True, exist_ok=True)
        r = audit()
        (Path(folder) / "audit.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        for k, s in r["출처"].items():
            print(f"{s['상태']:6} {k:6} {s.get('기준') or s.get('갱신') or ''}  {' / '.join(s['문제'])}")
        for c in r["기록 길이·항목별 점검"]:
            print("  ·", c["출처"], c["내용"])
        for c in r["교차 확인"]:
            if c["판정"] != "맞음":
                print("  ≠", c["항목"], c["값"], c["판정"])
        e = r["근거·딥리서치 점검"]
        print("  근거 단계:", json.dumps(e.get("근거 단계 건수"), ensure_ascii=False))
        for k in ("딥리서치 형식 문제", "딥리서치 숫자·날짜 경고", "아직 안 정한 이견"):
            for x in e.get(k) or []:
                print(f"  [{k}]", x)
    elif cmd == "--refill":
        r = refill(folder)
        (Path(folder) / "audit.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    elif cmd == "--check":
        sys.exit(1 if check_briefing(folder, a[2] if len(a) > 2 else D / "briefing_ai.json", write) else 0)
    elif cmd == "--check-advisor":
        sys.exit(1 if check_advisor(folder, a[2] if len(a) > 2 else D / "advisor.json", write) else 0)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
