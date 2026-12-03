"""국내 종목·테마의 기간 수익률 -> docs/theme_perf.json

docs/themes.json 의 종목마다 네이버 증권 일봉(최근 1년+)을 받아
1주·1개월·3개월·6개월·1년 수익률과, 바로 앞 같은 기간 수익률(순위 변화용)을 구한다.
테마·분야는 속한 종목의 단순 평균(동일 비중)과, 기간 동안 오른 종목 비율을 낸다.
장 마감 뒤 하루 한 번 돈다 (collect.yml이 perf.yml을 부른다).
"""
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

DOCS = Path(__file__).resolve().parent.parent / "docs"
OUT = DOCS / "theme_perf.json"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
KST = timezone(timedelta(hours=9))
PERIODS = [("1주", 5), ("1개월", 21), ("3개월", 63), ("6개월", 126), ("1년", 248)]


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
        if "--force" not in sys.argv and datetime.now(timezone.utc) - datetime.fromisoformat(old["updated"]) < timedelta(hours=12):
            print("12시간 안에 받아서 건너뜁니다")
            return
    except Exception:
        old = {}
    with ThreadPoolExecutor(8) as ex:
        res = dict(zip(codes, ex.map(lambda c: closes(f"item/{c}"), codes)))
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


if __name__ == "__main__":
    main()
