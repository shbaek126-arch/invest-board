"""국내주식 전체 / 미국주식 / 해외지표 시세를 docs/market/*.json 에 저장합니다.

중계 서버가 없을 때 화면이 쓰는 10분 간격 시세이자, 종목명·코드 검색용 목록입니다.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parent.parent / "docs" / "market"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
US_PAGES = {"NASDAQ": 15, "NYSE": 15, "AMEX": 4}   # 시가총액 상위 100개씩 페이지

INDICATORS = [
    # (이름, 그룹, 주소)
    ("코스피", "국내지수", "https://m.stock.naver.com/api/index/KOSPI/basic"),
    ("코스닥", "국내지수", "https://m.stock.naver.com/api/index/KOSDAQ/basic"),
    ("코스피 200", "국내지수", "https://m.stock.naver.com/api/index/KPI200/basic"),
    ("다우존스", "미국지수", "https://api.stock.naver.com/index/.DJI/basic"),
    ("나스닥 종합", "미국지수", "https://api.stock.naver.com/index/.IXIC/basic"),
    ("S&P 500", "미국지수", "https://api.stock.naver.com/index/.INX/basic"),
    ("필라델피아 반도체", "미국지수", "https://api.stock.naver.com/index/.SOX/basic"),
    ("니케이 225", "아시아지수", "https://api.stock.naver.com/index/.N225/basic"),
    ("항셍", "아시아지수", "https://api.stock.naver.com/index/.HSI/basic"),
    ("상해종합", "아시아지수", "https://api.stock.naver.com/index/.SSEC/basic"),
    ("원/달러 환율", "환율", "https://api.stock.naver.com/marketindex/exchange/FX_USDKRW"),
    ("원/엔(100엔) 환율", "환율", "https://api.stock.naver.com/marketindex/exchange/FX_JPYKRW"),
    ("원/유로 환율", "환율", "https://api.stock.naver.com/marketindex/exchange/FX_EURKRW"),
    ("달러 인덱스", "환율", "https://api.stock.naver.com/marketindex/exchange/.DXY"),
    ("미국 국채 10년 금리", "금리", "https://api.stock.naver.com/marketindex/bond/US10YT=RR"),
    ("WTI 유가", "원자재", "https://api.stock.naver.com/marketindex/energy/CLcv1"),
    ("국제 금", "원자재", "https://api.stock.naver.com/marketindex/metals/GCcv1"),
]


def get(url):
    r = requests.get(url, headers=H, timeout=20)
    r.raise_for_status()
    return r.json()


def num(s):
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def kr_page(args):
    market, page = args
    d = get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100")
    return d.get("totalCount", 0), [
        [s["itemCode"], s["stockName"], "P" if market == "KOSPI" else "Q",
         num(s["closePrice"]), num(s["fluctuationsRatio"]), num(s["accumulatedTradingValue"])]
        for s in d.get("stocks", [])
    ]


def kr_all(pool):
    rows = []
    for market in ("KOSPI", "KOSDAQ"):
        total, first = kr_page((market, 1))
        rows += first
        pages = (total + 99) // 100
        for _, r in pool.map(kr_page, [(market, p) for p in range(2, pages + 1)]):
            rows += r
    return rows


def us_page(args):
    ex, page = args
    d = get(f"https://api.stock.naver.com/stock/exchange/{ex}/marketValue?page={page}&pageSize=100")
    return [
        [s["reutersCode"], s.get("symbolCode") or "", s["stockName"], s.get("stockNameEng") or "", ex,
         num(s["closePrice"]), num(s["fluctuationsRatio"]), s.get("accumulatedTradingValueKrwHangeul") or s.get("accumulatedTradingValue") or ""]
        for s in d.get("stocks", [])
    ]


def us_all(pool):
    jobs = [(ex, p) for ex, n in US_PAGES.items() for p in range(1, n + 1)]
    rows = []
    for r in pool.map(us_page, jobs):
        rows += r
    return rows


def indicator(item):
    name, group, url = item
    try:
        d = get(url)
        d = d.get("exchangeInfo") or d.get("result") or d
        chg = d.get("compareToPreviousClosePrice") or d.get("fluctuations")
        return [name, group, url, num(d.get("closePrice")), num(d.get("fluctuationsRatio")), num(chg), d.get("localTradedAt", "")]
    except Exception as e:
        print("[지표 실패]", name, e, file=sys.stderr)
        return [name, group, url, None, None, None, ""]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    with ThreadPoolExecutor(6) as pool:
        for fname, fn in (("kr.json", kr_all), ("us.json", us_all)):
            try:
                rows = fn(pool)
                (OUT / fname).write_text(json.dumps({"updated": now, "rows": rows}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                print(fname, len(rows))
            except Exception as e:
                print("[실패]", fname, e, file=sys.stderr)
        rows = list(pool.map(indicator, INDICATORS))
    try:  # 업비트 원화 마켓 목록 (화면이 업비트에 목록 요청을 따로 안 하도록)
        ms = requests.get("https://api.upbit.com/v1/market/all", timeout=20).json()
        coins = [[m["market"], m["korean_name"], m["english_name"]] for m in ms if m["market"].startswith("KRW-")]
        (OUT / "coins.json").write_text(json.dumps({"updated": now, "rows": coins}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("coins.json", len(coins))
    except Exception as e:
        print("[실패] coins.json", e, file=sys.stderr)
    (OUT / "idx.json").write_text(json.dumps({"updated": now, "rows": rows}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("idx.json", sum(1 for r in rows if r[3] is not None), "/", len(rows))


if __name__ == "__main__":
    main()
