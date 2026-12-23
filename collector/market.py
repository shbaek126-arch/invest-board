"""국내주식 전체 / 미국주식 / 해외지표 시세를 docs/market/*.json 에 저장합니다.

중계 서버가 없을 때 화면이 쓰는 10분 간격 시세이자, 종목명·코드 검색용 목록입니다.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests

import krclose

OUT = Path(__file__).resolve().parent.parent / "docs" / "market"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
US_PAGES = {"NASDAQ": 15, "NYSE": 15, "AMEX": 4}   # 시가총액 상위 100개씩 페이지

INDICATORS = [
    # (이름, 그룹, [주소 후보들]) — 앞에서부터 되는 주소를 씀
    ('코스피', '국내지수', ['https://m.stock.naver.com/api/index/KOSPI/basic']),
    ('코스닥', '국내지수', ['https://m.stock.naver.com/api/index/KOSDAQ/basic']),
    ('코스피 200', '국내지수', ['https://m.stock.naver.com/api/index/KPI200/basic']),
    ('다우존스', '미국지수', ['https://api.stock.naver.com/index/.DJI/basic']),
    ('나스닥 종합', '미국지수', ['https://api.stock.naver.com/index/.IXIC/basic']),
    ('S&P 500', '미국지수', ['https://api.stock.naver.com/index/.INX/basic']),
    ('나스닥 100', '미국지수', ['https://api.stock.naver.com/index/.NDX/basic']),
    ('필라델피아 반도체', '미국지수', ['https://api.stock.naver.com/index/.SOX/basic']),
    ('VIX 공포지수', '미국지수', ['https://api.stock.naver.com/index/.VIX/basic']),
    ('유로스톡스 50', '유럽지수', ['https://api.stock.naver.com/index/.STOXX50E/basic']),
    ('독일 DAX', '유럽지수', ['https://api.stock.naver.com/index/.GDAXI/basic']),
    ('영국 FTSE 100', '유럽지수', ['https://api.stock.naver.com/index/.FTSE/basic']),
    ('프랑스 CAC 40', '유럽지수', ['https://api.stock.naver.com/index/.FCHI/basic']),
    ('니케이 225', '아시아·태평양지수', ['https://api.stock.naver.com/index/.N225/basic']),
    ('상해종합', '아시아·태평양지수', ['https://api.stock.naver.com/index/.SSEC/basic']),
    ('중국 CSI 300', '아시아·태평양지수', ['https://api.stock.naver.com/index/.CSI300/basic']),
    ('항셍', '아시아·태평양지수', ['https://api.stock.naver.com/index/.HSI/basic']),
    ('대만 가권', '아시아·태평양지수', ['https://api.stock.naver.com/index/.TWII/basic']),
    ('인도 센섹스', '아시아·태평양지수', ['https://api.stock.naver.com/index/.BSESN/basic']),
    ('베트남 VN', '아시아·태평양지수', ['https://api.stock.naver.com/index/.VNI/basic']),
    ('인도네시아 종합', '아시아·태평양지수', ['https://api.stock.naver.com/index/.JKSE/basic']),
    ('호주 S&P/ASX 200', '아시아·태평양지수', ['https://api.stock.naver.com/index/.AXJO/basic']),
    ('브라질 보베스파', '미주·신흥국지수', ['https://api.stock.naver.com/index/.BVSP/basic']),
    ('멕시코 IPC', '미주·신흥국지수', ['https://api.stock.naver.com/index/.MXX/basic']),
    ('원/달러 환율', '환율', ['https://api.stock.naver.com/marketindex/exchange/FX_USDKRW']),
    ('원/엔(100엔) 환율', '환율', ['https://api.stock.naver.com/marketindex/exchange/FX_JPYKRW']),
    ('원/유로 환율', '환율', ['https://api.stock.naver.com/marketindex/exchange/FX_EURKRW']),
    ('원/위안 환율', '환율', ['https://api.stock.naver.com/marketindex/exchange/FX_CNYKRW']),
    ('원/파운드 환율', '환율', ['https://api.stock.naver.com/marketindex/exchange/FX_GBPKRW']),
    ('원/베트남 동(100동) 환율', '환율', ['https://api.stock.naver.com/marketindex/exchange/FX_VNDKRW']),
    ('달러 인덱스', '환율', ['https://api.stock.naver.com/marketindex/exchange/.DXY']),
    ('미국 국채 2년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/US2YT=RR']),
    ('미국 국채 10년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/US10YT=RR']),
    ('미국 국채 30년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/US30YT=RR']),
    ('한국 국채 10년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/KR10YT=RR']),
    ('일본 국채 10년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/JP10YT=RR']),
    ('독일 국채 10년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/DE10YT=RR']),
    ('중국 국채 10년 금리', '금리', ['https://api.stock.naver.com/marketindex/bond/CN10YT=RR']),
    ('WTI 유가', '에너지', ['https://api.stock.naver.com/marketindex/energy/CLcv1']),
    ('브렌트유', '에너지', ['https://api.stock.naver.com/marketindex/energy/LCOcv1']),
    ('천연가스', '에너지', ['https://api.stock.naver.com/marketindex/energy/NGcv1']),
    ('휘발유', '에너지', ['https://api.stock.naver.com/marketindex/energy/RBcv1']),
    ('국제 금', '금속', ['https://api.stock.naver.com/marketindex/metals/GCcv1']),
    ('국제 은', '금속', ['https://api.stock.naver.com/marketindex/metals/SIcv1']),
    ('구리', '금속', ['https://api.stock.naver.com/marketindex/metals/HGcv1']),
    ('백금', '금속', ['https://api.stock.naver.com/marketindex/metals/PLcv1']),
    ('팔라듐', '금속', ['https://api.stock.naver.com/marketindex/metals/PAcv1']),
    ('옥수수', '농산물', ['https://api.stock.naver.com/marketindex/agricultural/Ccv1']),
    ('밀', '농산물', ['https://api.stock.naver.com/marketindex/agricultural/Wcv1']),
    ('대두', '농산물', ['https://api.stock.naver.com/marketindex/agricultural/Scv1']),
    ('커피', '농산물', ['https://api.stock.naver.com/marketindex/agricultural/KCcv1']),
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
    name, group, urls = item
    err = None
    for url in urls:
        try:
            d = get(url)
            d = d.get("exchangeInfo") or d.get("result") or d
            if num(d.get("closePrice")) is None:
                raise ValueError("가격 없음")
            chg = d.get("compareToPreviousClosePrice") or d.get("fluctuations")
            return [name, group, url, num(d.get("closePrice")), num(d.get("fluctuationsRatio")), num(chg), d.get("localTradedAt", "")]
        except Exception as e:  # noqa: BLE001
            err = e
    print("[지표 실패]", name, err, file=sys.stderr)
    return [name, group, urls[0], None, None, None, ""]


def cross_rates(rows):
    """네이버에 없는 해외 통화쌍은 원화 환율로 계산해 환율 그룹 끝에 붙인다"""
    by = {r[0]: r for r in rows}
    def calc(name, a, b, scale=1.0):
        ra, rb = by.get(a), by.get(b)
        if not ra or not rb or ra[3] is None or rb[3] is None:
            return None
        price = ra[3] / rb[3] * scale
        ratio = None
        if ra[4] is not None and rb[4] is not None:
            ratio = round(((1 + ra[4] / 100) / (1 + rb[4] / 100) - 1) * 100, 2)
        return [name, "환율", "", round(price, 4), ratio, None, ra[6]]
    extra = [x for x in (calc("유로/달러 (계산)", "원/유로 환율", "원/달러 환율"),
                         calc("달러/엔 (계산)", "원/달러 환율", "원/엔(100엔) 환율", 100.0),
                         calc("달러/위안 (계산)", "원/달러 환율", "원/위안 환율")) if x]
    last = max(i for i, r in enumerate(rows) if r[1] == "환율")
    return rows[:last + 1] + extra + rows[last + 1:]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    kr, t0, t1 = None, datetime.now(krclose.KST), None
    with ThreadPoolExecutor(6) as pool:
        for fname, fn in (("kr.json", kr_all), ("us.json", us_all)):
            try:
                rows = fn(pool)
                if fname == "kr.json":
                    kr, t1 = rows, datetime.now(krclose.KST)
                (OUT / fname).write_text(json.dumps({"updated": now, "rows": rows}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                print(fname, len(rows))
            except Exception as e:
                print("[실패]", fname, e, file=sys.stderr)
        rows = list(pool.map(indicator, INDICATORS))
    rows = cross_rates(rows)
    try:  # 업비트 원화 마켓 목록 (화면이 업비트에 목록 요청을 따로 안 하도록)
        ms = requests.get("https://api.upbit.com/v1/market/all", timeout=20).json()
        coins = [[m["market"], m["korean_name"], m["english_name"]] for m in ms if m["market"].startswith("KRW-")]
        (OUT / "coins.json").write_text(json.dumps({"updated": now, "rows": coins}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("coins.json", len(coins))
    except Exception as e:
        print("[실패] coins.json", e, file=sys.stderr)
    (OUT / "idx.json").write_text(json.dumps({"updated": now, "rows": rows}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shut = krclose.snapshot(kr, krclose.kospi_day(rows), t0, t1) if kr else None
    if shut:   # 저녁(시간외) 거래가 섞이기 전의 정규장 마감 값
        krclose.OUT.write_text(json.dumps(shut, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("kr_close.json", shut["asof"], len(shut["rows"]))
    print("idx.json", sum(1 for r in rows if r[3] is not None), "/", len(rows))


if __name__ == "__main__":
    main()
