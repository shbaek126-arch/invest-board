"""국내 증시 자금·수급 -> docs/flows.json

- 증시 자금: 고객예탁금, 신용융자 잔고, 주식형·채권형·혼합형 펀드 (네이버 증권, 단위 억원)
- 투자자별 순매수: 개인·외국인·기관(연기금·금융투자·보험·투신·사모·은행·기타금융)·기타법인 (다음 금융, 코스피·코스닥, 억원)
- 외국인·기관 순매수 상위 종목: 오늘·1주·1개월·3개월 (네이버 증권)
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

OUT = Path(__file__).resolve().parent.parent / "docs" / "flows.json"
NV = {"User-Agent": "Mozilla/5.0", "Referer": "https://stock.naver.com/"}
DA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.daum.net/"}
KST = timezone(timedelta(hours=9))
EOK = 1e8

DETAIL = [("PENSION_FUND", "연기금"), ("FINANCIAL_INVESTOR", "금융투자"), ("INSURANCE_COMPANIES", "보험"), ("MUTUAL_FUND", "투신"),
          ("PRIVATE_EQUITY_FUND", "사모"), ("BANK", "은행"), ("ETC_FINANCIAL_INSTITUTION", "기타금융"), ("ETC_CORPORATION", "기타법인")]


def n(v):
    try:
        return float(str(v).replace(",", "").replace("+", ""))
    except (TypeError, ValueError):
        return None


def deposits():
    """한 번에 40일치만 주므로 날짜를 거꾸로 옮겨 가며 약 1년치를 모은다"""
    end = datetime.now(KST)
    rows = {}
    for _ in range(8):
        url = ("https://stock.naver.com/api/domestic/market/trendDeposit/chart?startDate=%s&endDate=%s"
               % ((end - timedelta(days=200)).strftime("%Y%m%d"), end.strftime("%Y%m%d")))
        got = requests.get(url, headers=NV, timeout=20).json()
        if not got:
            break
        for r in got:
            rows[r["bizdate"]] = [r["bizdate"], n(r.get("customerDeposit")), n(r.get("customerDepositDiff")), n(r.get("creditLoan")),
                                  n(r.get("creditLoanDiff")), n(r.get("beneficiaryCertificateStock")),
                                  n(r.get("beneficiaryCertificateBond")), n(r.get("beneficiaryCertificateMixing"))]
        first = min(r["bizdate"] for r in got)
        end = datetime.strptime(first, "%Y%m%d").replace(tzinfo=KST) - timedelta(days=1)
        if len(rows) >= 260:
            break
    return sorted(rows.values())


def investors(market):
    url = f"https://finance.daum.net/api/investor/{market}/days?page=1&perPage=260&details=true"
    data = requests.get(url, headers=DA, timeout=20).json()["data"]
    out = []
    for d in data:
        det = d.get("details") or {}
        row = [d["date"][:10].replace("-", ""), round(d["individualStraightPurchasePrice"] / EOK), round(d["foreignStraightPurchasePrice"] / EOK),
               round(d["institutionStraightPurchasePrice"] / EOK)]
        row += [round((det.get(k) or 0) / EOK) for k, _ in DETAIL]
        out.append(row)
    out.sort()
    return out


def pick(d, *keys):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def top(investor, market, period):
    url = (f"https://stock.naver.com/api/domestic/market/trend/trendForeignOrg?investorType={investor}&tradeType=KRX"
           f"&marketType={market}&startIdx=0&pageSize=20&periodType={period}")
    j = requests.get(url, headers=NV, timeout=20).json()
    lists = {}
    # 응답 모양이 바뀌어도 되도록: 순매수/순매도 목록을 찾아서 정리
    def walk(o, path=""):
        if isinstance(o, list) and o and isinstance(o[0], dict) and any(k in o[0] for k in ("itemCode", "itemcode", "code")):
            lists[path] = o
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v, path + "/" + k)
    walk(j)
    res = {}
    for path, items in lists.items():
        side = "sell" if "sell" in path.lower() else "buy"
        rows = []
        for it in items:
            code = pick(it, "itemCode", "itemcode", "code")
            name = pick(it, "itemName", "itemname", "stockName", "name")
            qty = n(pick(it, "accTradeVolume", "netBuyQuant", "pureBuyQuant", "dailyTradeVolume"))
            price = n(pick(it, "nowPrice", "closePrice"))
            amt = n(pick(it, "accTradeAmount", "netBuyPrice", "pureBuyPrice"))
            if not amt and qty and price:
                amt = qty * price  # 추정치: 순매수 수량 x 현재가
            amt = round(amt / EOK, 1) if amt else None  # 억원
            ratio = pick(it, "prevChangeRate", "fluctuationsRatio", "changeRate")
            rows.append([code, name, amt, qty, n(ratio)])
        res[side] = rows
    if not res:
        print("[순매수 상위 응답 모양 확인 필요]", investor, market, period, json.dumps(j, ensure_ascii=False)[:600], file=sys.stderr)
    return res, j


def merge(old, new, keep=400):
    """예전에 받아 둔 날짜도 남겨서 1년 넘게 쌓는다"""
    rows = {r[0]: r for r in (old or [])}
    rows.update({r[0]: r for r in (new or [])})
    return [rows[k] for k in sorted(rows)][-keep:]


def main():
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    out = {"updated": datetime.now(timezone.utc).isoformat(), "detail_names": [v for _, v in DETAIL]}
    try:
        out["deposit"] = merge(old.get("deposit"), deposits())
        print("증시자금", len(out["deposit"]), out["deposit"][-1])
    except Exception as e:  # noqa: BLE001
        print("[실패] 증시자금", e, file=sys.stderr)
        out["deposit"] = old.get("deposit", [])
    out["investors"] = {}
    for m in ("KOSPI", "KOSDAQ"):
        try:
            out["investors"][m] = merge((old.get("investors") or {}).get(m), investors(m))
            print("투자자", m, len(out["investors"][m]), out["investors"][m][-1])
        except Exception as e:  # noqa: BLE001
            print("[실패] 투자자", m, e, file=sys.stderr)
            out["investors"][m] = (old.get("investors") or {}).get(m, [])
    out["top"] = {}
    sample = True
    for inv in ("FOREIGNER", "ORGANIZATION"):
        for m in ("KOSPI", "KOSDAQ"):
            for p in ("DAY", "WEEK", "MONTH", "THREE_MONTH"):
                try:
                    res, raw = top(inv, m, p)
                    out["top"][f"{inv}-{m}-{p}"] = res
                    if sample:
                        print("순매수 상위 예시", json.dumps(raw, ensure_ascii=False)[:900])
                        sample = False
                except Exception as e:  # noqa: BLE001
                    print("[실패] 순매수 상위", inv, m, p, e, file=sys.stderr)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
