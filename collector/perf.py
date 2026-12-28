"""국내 종목·테마의 기간 수익률 -> docs/theme_perf.json

docs/themes.json 의 종목마다 네이버 증권 일봉(최근 1년+)을 받아
1주·1개월·3개월·6개월·1년 수익률과, 바로 앞 같은 기간 수익률(순위 변화용)을 구한다.
테마·분야는 속한 종목의 단순 평균(동일 비중)과, 기간 동안 오른 종목 비율을 낸다.
장 마감 뒤 하루 한 번 돈다 (collect.yml이 perf.yml을 부른다).
같은 일봉으로 종목마다 최근 한 달(거래일 22개) 흐름을 docs/spark.json 에 짧은 글자열로 남긴다
(화면의 '한 달 흐름' 작은 그래프용. 가장 낮은 값 A ~ 가장 높은 값 9, 62단계).
기간(1주~1년)을 고르면 그 기간 흐름을 그리도록, 기간마다 최대 30점으로 줄인 흐름을
docs/spark_long.json 에 같은 글자열로 남긴다 (기간을 고를 때만 화면이 받아 간다).
"""
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import krclose

DOCS = Path(__file__).resolve().parent.parent / "docs"
OUT = DOCS / "theme_perf.json"
SPARK = DOCS / "spark.json"
SPARK_N = 22
SPARK_LONG = DOCS / "spark_long.json"
LONG_MAX = 30
SPARK_A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
KST = timezone(timedelta(hours=9))
PERIODS = [("1주", 5), ("1개월", 21), ("3개월", 63), ("6개월", 126), ("1년", 248)]


def fresh(updated, now=None):
    """다시 받지 않아도 되는지. 15:40(KST) 뒤에는 오늘 마감 뒤에 받은 값만 새것으로 봐요(collect.yml 의 조건과 같게)"""
    now = (now or datetime.now(KST)).astimezone(KST)
    close = now.replace(hour=15, minute=40, second=0, microsecond=0)
    return datetime.fromisoformat(updated) >= (close if now >= close else now - timedelta(hours=12))


def closes(path):
    end = datetime.now(KST)
    url = (f"https://api.stock.naver.com/chart/domestic/{path}/day?startDateTime={(end - timedelta(days=760)).strftime('%Y%m%d')}0000"
           f"&endDateTime={end.strftime('%Y%m%d')}2359")
    for _ in range(3):
        try:
            rows = requests.get(url, headers=H, timeout=20).json()
            if isinstance(rows, dict):
                rows = rows.get("priceInfos") or []
            return [(r["localDate"], float(r["closePrice"])) for r in rows if r.get("closePrice")]
        except Exception:
            continue
    return None


def rets(cl):
    """[기간 수익률들], [바로 앞 같은 길이 기간의 수익률들] (%)"""
    if not cl:
        return None, None
    px = [c for _, c in cl]
    now, cur, prev = px[-1], [], []
    for _, k in PERIODS:
        cur.append(round((now / px[-1 - k] - 1) * 100, 1) if len(px) > k and px[-1 - k] else None)
        prev.append(round((px[-1 - k] / px[-1 - 2 * k] - 1) * 100, 1) if len(px) > 2 * k and px[-1 - 2 * k] else None)
    return cur, prev


def spark(cl, n=SPARK_N, most=None):
    """최근 n+? 거래일 종가 -> 글자열 (높이만 남기고 날짜·값은 버림). most 가 있으면 그 점 수까지 고르게 줄인다(마지막 날은 꼭 넣음)"""
    px = [c for _, c in (cl or [])[-n:]]
    if most and len(px) > most:
        step = (len(px) - 1) / (most - 1)
        px = [px[round(i * step)] for i in range(most)]
    if len(px) < 2:
        return None
    lo, hi = min(px), max(px)
    top = len(SPARK_A) - 1
    return "".join(SPARK_A[round((p - lo) / (hi - lo) * top) if hi > lo else top // 2] for p in px)


def avg(vals):
    v = [x for x in vals if x is not None]
    return round(statistics.fmean(v), 2) if v else None


def summarize(codes, S, P):
    out = {"r": [], "p": [], "b": [], "med": []}
    for i in range(len(PERIODS)):
        cur = [S[c][i] for c in codes if c in S and S[c][i] is not None]
        out["r"].append(avg(cur))
        out["med"].append(round(statistics.median(cur), 2) if cur else None)
        out["p"].append(avg([P[c][i] for c in codes if c in P]))
        out["b"].append(round(sum(1 for x in cur if x > 0) / len(cur) * 100) if cur else None)
    return out


def main():
    th = json.loads((DOCS / "themes.json").read_text(encoding="utf-8"))
    codes = sorted(th["stocks"])
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
        if "--force" not in sys.argv and fresh(old["updated"]):
            print("이미 받은 값이라 건너뜁니다")
            return
    except Exception:
        old = {}
    with ThreadPoolExecutor(8) as ex:
        res = dict(zip(codes, ex.map(lambda c: closes(f"item/{c}"), codes)))
    shut = krclose.load()   # 저녁 거래가 섞이기 전의 정규장 마감 값
    res = {c: krclose.fix_rows(cl, c, shut) if cl else cl for c, cl in res.items()}
    S, P, asof = {}, {}, ""
    for c, cl in res.items():
        cur, prev = rets(cl)
        if cur is None:
            if c in old.get("stocks", {}):
                S[c], P[c] = old["stocks"][c], old.get("prev", {}).get(c, [None] * len(PERIODS))
            continue
        S[c], P[c] = cur, prev
        asof = max(asof, cl[-1][0])
    print("종목", len(S), "/", len(codes), "기준일", asof)
    bench = {}
    for name in ("KOSPI", "KOSDAQ"):
        cur, _ = rets(closes(f"index/{name}"))
        if cur:
            bench[name] = cur
    print("지수", bench)
    themes, groups = {}, {}
    for g in th["groups"]:
        gc = set()
        for t in g["themes"]:
            themes[str(t["no"])] = summarize(t["codes"], S, P)
            gc.update(t["codes"])
        groups[g["name"]] = summarize(gc, S, P)
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "asof": asof,
           "periods": [p for p, _ in PERIODS], "bench": bench, "stocks": S, "prev": P, "themes": themes, "groups": groups}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", round(OUT.stat().st_size / 1024), "KB")
    sp = {c: spark(cl) for c, cl in res.items()}
    try:
        old_sp = json.loads(SPARK.read_text(encoding="utf-8")).get("kr", {})
    except Exception:
        old_sp = {}
    kr = {c: v or old_sp.get(c) for c, v in sp.items() if v or old_sp.get(c)}
    SPARK.write_text(json.dumps({"updated": out["updated"], "asof": asof, "days": SPARK_N, "kr": kr},
                                ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("한 달 흐름", len(kr), "종목", round(SPARK.stat().st_size / 1024), "KB")
    # 기간별 흐름: 기간 시작일(수익률 계산의 기준 종가)부터 오늘까지
    try:
        old_lg = json.loads(SPARK_LONG.read_text(encoding="utf-8")).get("kr", {})
    except Exception:
        old_lg = {}
    lg = {}
    for c, cl in res.items():
        v = [spark(cl, k + 1, LONG_MAX) for _, k in PERIODS] if cl else None
        if v and any(v):
            lg[c] = "|".join(x or "" for x in v)
        elif old_lg.get(c):
            lg[c] = old_lg[c]
    SPARK_LONG.write_text(json.dumps({"updated": out["updated"], "asof": asof, "periods": [p for p, _ in PERIODS], "kr": lg},
                                     ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("기간 흐름", len(lg), "종목", round(SPARK_LONG.stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
