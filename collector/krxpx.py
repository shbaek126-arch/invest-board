"""🏛️ 한국거래소 확정 시세 (2026-12-31 사용자 요청 '한국거래소 내용을 보드 전체에 연결') — 무료, AI 없음

공공데이터포털의 금융위원회 자료(한국거래소가 준 하루 한 번 확정 값, 공공누리 1유형 출처표시)를 받아요. 거래소 누리집은 부르지 않아요.
  python collector/krxpx.py [--budget 분]   docs/krx_px.json(화면), docs/krx_close.json(종목별 확정 종가), data/krx_px_cache.json — 모두 data 브랜치
  python collector/krxpx.py --check         자료 점검

열쇠: 저장소 Secret DATA_GO_KR_KEY. 없으면 조용히 끝나요. 열쇠와 요청 주소는 로그·파일에 적지 않아요(예외 글에도 주소가 들어 있어 종류만 적어요).
자료는 다음 영업일 오후 1시 뒤에 올라와요. 그래서 '오늘' 값이 아니라 늘 기준일(d)을 함께 적어요.
GitHub 서버에서는 접속이 가끔 끊겨서 다시 물어요. 못 받은 묶음은 지난 값과 지난 기준일을 그대로 두고 errors 에 적어요.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT, CLOSE, CACHE = ROOT / "docs" / "krx_px.json", ROOT / "docs" / "krx_close.json", ROOT / "data" / "krx_px_cache.json"
KST = timezone(timedelta(hours=9))
BASE = "https://apis.data.go.kr/1160100/"
PAGE = "https://www.data.go.kr/data/%s/openapi.do"
#  묶음: (서비스/기능, 자료 번호)
API = {"index": ("GetMarketIndexInfoService_V3/getStockMarketIndex_V3", "15094807"), "bond": ("GetMarketIndexInfoService_V3/getBondMarketIndex_V3", "15094807"),
       "etf": ("GetSecuritiesProductInfoService_V3/getETFPriceInfo_V3", "15094806"), "fut": ("GetDerivativeProductInfoService_V3/getStockFuturesPriceInfo_V3", "15094802"),
       "opt": ("GetDerivativeProductInfoService_V3/getOptionsPriceInfo_V3", "15094802"), "gold": ("GetGeneralProductInfoService_V3/getGoldPriceInfo_V3", "15094805"),
       "oil": ("GetGeneralProductInfoService_V3/getOilPriceInfo_V3", "15094805"), "co2": ("GetGeneralProductInfoService_V3/getCertifiedEmissionReductionPriceInfo_V3", "15094805"),
       "stock": ("GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3", "15094808")}
NAMES = {"index": "지수", "bond": "채권지수", "etf": "ETF", "fut": "선물", "opt": "옵션", "gold": "금", "oil": "석유", "co2": "배출권", "stock": "종목 확정 종가"}
SPANS = {"1d": 1, "1w": 5, "1m": 20, "3m": 60, "1y": 250}      # 거래일
KEEP = {"index": 262, "etf": 24, "opt": 62, "fut": 62, "goods": 262}
MAX_AGE_H = 120      # 연휴가 끼면 나흘까지는 새 값이 없는 것이 정상이에요
GAP_PCT, GAP_WON = 1.0, 1e8      # 괴리: ETF 값과 담은 자산값이 이만큼 벌어지고 하루 1억 원 넘게 거래된 것만
SHARE_PCT = 1.0      # 상장주식 수가 이만큼 바뀐 종목
KEY = unquote(os.environ.get("DATA_GO_KR_KEY", "").strip())
HTTP = requests.Session()
DEAD = [0.0]


class Fail(Exception):
    pass


def num(v):
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def call(k, n=1, page=1, **q):
    """한 쪽 → (줄, 모두 몇 줄). 예외에는 요청 주소가 들어 있으니 종류만 올려요"""
    why = "시간이 모자라요"
    for i in range(5):
        if time.time() > DEAD[0]:
            break
        try:
            r = HTTP.get(BASE + API[k][0], params={"serviceKey": KEY, "resultType": "json", "numOfRows": n, "pageNo": page, **q}, timeout=(10, 45))
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                b = (r.json().get("response") or {})
                if (b.get("header") or {}).get("resultCode") == "00":
                    x = (b["body"].get("items") or {}) or {}
                    it = x.get("item") if isinstance(x, dict) else []
                    return ([it] if isinstance(it, dict) else it or []), int(b["body"].get("totalCount") or 0)
                why = "포털 답이 정상이 아니에요"
            else:
                why = "아직 쓸 수 없는 열쇠예요" if r.status_code in (401, 403) else f"HTTP {r.status_code}"
                if r.status_code in (401, 403):
                    break
        except (requests.RequestException, ValueError, KeyError) as e:
            why = type(e).__name__
        time.sleep(2 + 3 * i)
    raise Fail(why)


def rows(k, size=5000, **q):
    out, p = [], 1
    while True:
        x, tot = call(k, size, p, **q)
        out += x
        if not x or len(out) >= tot:
            break
        p += 1
        time.sleep(.3)
    if len(out) < tot:
        raise Fail(f"{tot}줄 가운데 {len(out)}줄만 받음")
    return out


def iso(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def ago(now, n):
    return (now.date() - timedelta(days=n)).strftime("%Y%m%d")


# ---------------------------------------------------------------- 셈(네트워크 없음)
def chg(S, n):
    """날짜순 값 → n거래일 동안의 변화율. 기록이 모자라면 None(메우지 않음)"""
    return round((S[-1] / S[-1 - n] - 1) * 100, 2) if len(S) > n and S[-1 - n] else None


def index_view(H, last):
    """H: {날짜: {묶음|이름: 종가}}, last: 마지막 날의 원래 줄 → 지수마다 기간별 변화와 코스피와의 차이"""
    D, L = sorted(H), {}
    base = [H[d].get("KOSPI시리즈|코스피") for d in D]
    for r in last:
        k = f"{r['idxCsf']}|{r['idxNm']}"
        S = [H[d].get(k) for d in D]
        i = max((j for j, v in enumerate(S) if not v), default=-1) + 1      # 중간에 빈 날이 있으면 그 뒤만 이어진 기록으로 봐요
        T = S[i:]
        if len(T) < 1 or "샤프" in k:
            continue
        hi, lo, v = num(r["yrWRcrdHgst"]), num(r["yrWRcrdLwst"]), T[-1]
        o = {"g": r["idxCsf"], "n": r["idxNm"], "v": v, "c": {s: chg(T, n) for s, n in SPANS.items()}, "ytd": num(r["lsYrEdVsFltRt"]), "cnt": int(num(r["epyItmsCnt"]) or 0),
             "tv": num(r["trPrc"]), "cap": num(r["lstgMrktTotAmt"]), "hi": [hi, iso(r["yrWRcrdHgstDt"])] if hi else None, "lo": [lo, iso(r["yrWRcrdLwstDt"])] if lo else None,
             "pos": round((v - lo) / (hi - lo) * 100) if hi and lo and hi > lo else None, "s": [round(x, 2) for x in T[-60:]]}
        B = base[i:]
        o["ex"] = {s: round(o["c"][s] - chg(B, n), 2) if o["c"][s] is not None and all(B) and chg(B, n) is not None else None for s, n in SPANS.items()}
        L[k] = o
    return {"d": D[-1], "days": len(D), "items": L}


def kind(n):
    """ETF 이름과 기초지수 이름 → 갈래. 위에서부터 먼저 맞는 것"""
    for k, rx in (("인버스", r"인버스"), ("레버리지", r"레버리지|2X"), ("금리·단기자금", r"CD금리|CD\d|KOFR|SOFR|머니마켓|단기채|단기통안|통안|MMF|파킹|단기자금|초단기"),
                  ("채권", r"국채|국고|회사채|은행채|채권|크레딧|국공채|금융채|하이일드|만기|Treasury|Bond"), ("금·원자재", r"골드|금현물|금액티브|금선물|은선물|원유|WTI|구리|원자재|농산물|콩선물|팔라듐|탄소배출"),
                  ("해외주식", r"미국|나스닥|S&P|다우|차이나|중국|항셍|일본|니케이|인도|베트남|유럽|유로|독일|대만|글로벌|테슬라|엔비디아|구글|애플|필라델피아|글로벌|선진국|신흥국|멕시코|브라질|라틴|아시아|Nasdaq|MSCI (?!Korea)|Nifty|China|Global|US ")):
        if re.search(rx, n):
            return k
    return "국내주식"


def etf_view(H, last):
    """H: {날짜: {코드: [담은 자산값, 상장좌수]}} → 드나든 돈(새로 만든 좌수 × 그날 1좌 자산값). 쪼개거나 합친 날은 세지 않아요"""
    D, out, sums, skip = sorted(H), [], {}, 0
    P = {"1d": 1, "1w": 5, "1m": 20}
    for r in last:
        c, nav, px, tv = r["srtnCd"], num(r["nav"]), num(r["clpr"]), num(r["trPrc"]) or 0
        F, split = {}, False
        for s, n in P.items():
            if len(D) <= n:
                F[s] = None
                continue
            W, f, ok = D[-1 - n:], 0.0, True
            for a, b in zip(W, W[1:]):
                x, y = H[a].get(c), H[b].get(c)
                if not y or not y[0]:
                    if x or b == W[-1]:      # 있다가 빠진 날이 있으면 셈하지 않고 비워요. 상장 전이면 그냥 지나가요
                        ok = False
                        break
                    continue
                if not x or not x[0]:      # 이 기간에 새로 상장한 것은 상장 때 모은 돈을 유입으로 세지 않아요
                    f = 0.0
                    continue
                q, m = (y[1] / x[1] if x[1] else 1), y[0] / x[0]
                if (m < .7 or m > 1.4) and abs(q * m - 1) < .3:
                    split = True
                    continue
                f += (y[1] - x[1]) * y[0]
            F[s] = round(f) if ok else None
        g = kind(f"{r['itmsNm']} {r['bssIdxIdxNm']}")
        skip += split
        gap = round((px / nav - 1) * 100, 2) if px and nav and tv > 0 else None
        out.append({"c": c, "n": r["itmsNm"], "g": g, "px": px, "chg": num(r["fltRt"]), "nav": nav, "gap": gap, "tv": tv, "aum": num(r["nPptTotAmt"]), "f": F})
        z = sums.setdefault(g, {"n": 0, "aum": 0, "tv": 0, "f": {s: 0 for s in P}, "miss": 0})
        z["n"] += 1
        z["aum"] += num(r["nPptTotAmt"]) or 0
        z["tv"] += tv
        z["miss"] += F["1m"] is None
        for s in P:
            z["f"][s] = None if len(D) <= P[s] else (z["f"][s] or 0) + (F[s] or 0)
    top = {}
    for s in P:
        A = sorted([x for x in out if x["f"][s]], key=lambda x: -x["f"][s])
        top[s] = {"in": [x["c"] for x in A[:15] if x["f"][s] > 0], "out": [x["c"] for x in A[::-1][:15] if x["f"][s] < 0]}
    gaps = [x["c"] for x in sorted(out, key=lambda x: -abs(x["gap"] or 0)) if x["gap"] is not None and abs(x["gap"]) >= GAP_PCT and x["tv"] >= GAP_WON][:20]
    return {"d": D[-1], "days": len(D), "n": len(out), "sum": sums, "top": top, "gaps": gaps, "split": skip}, {x["c"]: x for x in out}


def fut_view(R):
    """코스피200 선물에서 가장 많이 거래된 달: 선물값과 현물 지수의 차이(베이시스)·미결제약정"""
    L = [r for r in R if re.sub(r"\s", "", r["prdCtg"]) in ("파생선물코스피200(주간)", "파생선물코스피200") and re.match(r"코스피200\s+F\s*\d{6}", r["itmsNm"]) and num(r["clpr"])]
    if not L:
        return None
    r = max(L, key=lambda r: num(r["trqu"]) or 0)
    p, s = num(r["clpr"]), num(r["sptPrc"])
    return {"n": re.sub(r"\s+", " ", r["itmsNm"]).strip(), "v": p, "spot": s, "basis": round(p - s, 2) if s else None, "bp": round((p / s - 1) * 100, 2) if s else None,
            "oi": sum(num(x["opnint"]) or 0 for x in L), "vol": num(r["trqu"])}


def opt_view(R):
    """코스피200 옵션 전체: 풋÷콜(거래대금·미결제약정), 가장 가까운 달에서 약정이 가장 많이 쌓인 행사가"""
    P = []
    for r in R:
        m = re.match(r"코스피200\s+([CP])\s+(\d{6})\s+([\d.,]+)", r["itmsNm"])
        if m and re.sub(r"\s", "", r["prdCtg"]) == "파생옵션코스피200":
            P.append((m[1], m[2], num(m[3]), num(r["trPrc"]) or 0, num(r["opnint"]) or 0, num(r["iptVlty"])))
    if not P:
        return None
    tot = lambda s, i: sum(x[i] for x in P if x[0] == s)  # noqa: E731
    near = min(x[1] for x in P)
    big = lambda s: max((x for x in P if x[0] == s and x[1] == near), key=lambda x: x[4], default=None)  # noqa: E731
    C, U = big("C"), big("P")
    div = lambda a, b: round(a / b, 2) if b else None  # noqa: E731
    return {"near": near, "pcv": div(tot("P", 3), tot("C", 3)), "pco": div(tot("P", 4), tot("C", 4)), "call": [C[2], C[4]] if C else None, "put": [U[2], U[4]] if U else None}


def goods_view(H):
    """H: {이름: {날짜: 값}} → 기간별 변화"""
    out = {}
    for n, S in H.items():
        D = sorted(S)
        V = [S[d] for d in D]
        out[n] = {"d": D[-1], "v": V[-1], "c": {s: chg(V, k) for s, k in SPANS.items()}, "days": len(D), "s": V[-60:]}
    return out


def stock_view(R, old):
    """마지막 날 전 종목의 확정 종가와 시장 폭, 한 달·석 달 전보다 상장주식 수가 바뀐 종목. old: {"1m"|"3m": (날짜, {코드: 주식 수})}"""
    items, br = {}, {}
    for r in R:
        p, f = num(r["clpr"]), num(r["fltRt"])
        items[r["srtnCd"]] = [p, f, num(r["trPrc"]), num(r["lstgStCnt"]), num(r["mrktTotAmt"])]
        if r["mrktCtg"] in ("KOSPI", "KOSDAQ") and num(r["trqu"]):
            b = br.setdefault(r["mrktCtg"], {"up": 0, "same": 0, "down": 0, "tv": 0, "cap": 0})
            b["up" if num(r["vs"]) > 0 else "down" if num(r["vs"]) < 0 else "same"] += 1
            b["tv"] += num(r["trPrc"]) or 0
            b["cap"] += num(r["mrktTotAmt"]) or 0
    names, sh = {r["srtnCd"]: r["itmsNm"] for r in R}, {}
    for s, (d, W) in old.items():
        L = [[c, names[c], round((v[3] / W[c] - 1) * 100, 1)] for c, v in items.items() if W.get(c) and v[3] and abs(v[3] / W[c] - 1) * 100 >= SHARE_PCT]
        sh[s] = {"from": iso(d), "items": sorted(L, key=lambda x: -abs(x[2]))}
    return items, br, sh


# ---------------------------------------------------------------- 받기
def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def dump(p, j):
    p.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def src(k, d, now):
    """출처 네 칸. 기준 시각은 그 거래일의 장 마감(한국 시간)"""
    return {"as_of_timestamp": f"{iso(d)}T15:30:00+09:00", "max_age_hours": MAX_AGE_H, "source_tier": "primary_filing", "source_url": PAGE % API[k][1], "got": now.isoformat(timespec="seconds")}


def newest(k, now):
    x, _ = call(k, 1, beginBasDt=ago(now, 20))
    return x[0]["basDt"] if x else None


def fill(H, k, keep, now, pack, step=30):
    """날짜마다 {…} 로 쌓기: 새 날부터 거꾸로 빈 달력 구간을 받아요. 시간이 모자라면 받은 데까지만"""
    H["lo"] = H.get("lo") or ago(now, -1)
    days = H.setdefault("days", {})
    new = max(days, default=None)
    for r in rows(k, beginBasDt=(datetime.strptime(new, "%Y%m%d") + timedelta(days=1)).strftime("%Y%m%d") if new else ago(now, 12)):
        pack(days.setdefault(r["basDt"], {}), r)
    if not new:
        H["lo"] = ago(now, 12)
    want = ago(now, int(keep * 1.5) + 8)
    while len(days) < keep and H["lo"] > want:
        a = (datetime.strptime(H["lo"], "%Y%m%d") - timedelta(days=step)).strftime("%Y%m%d")
        got = {}
        for r in rows(k, beginBasDt=a, endBasDt=H["lo"]):      # endBasDt 는 그날을 빼고 셈해요. 겹쳐 와도 같은 칸이라 괜찮아요
            pack(got.setdefault(r["basDt"], {}), r)
        for d, v in got.items():
            days.setdefault(d, v)
        H["lo"] = a
    for d in sorted(days)[:-keep]:
        del days[d]


def main():
    if "--check" in sys.argv:
        E = problems(load(OUT), load(CLOSE))
        print("\n".join(E) or "거래소 확정 시세 자료 이상 없음")
        return 1 if E else 0
    if not KEY:
        print("DATA_GO_KR_KEY 가 없어 건너뛰어요")
        return 0
    DEAD[0] = time.time() + 60 * float(sys.argv[sys.argv.index("--budget") + 1] if "--budget" in sys.argv else 4)
    now, C, J, errors = datetime.now(KST), load(CACHE), load(OUT), {}
    J.setdefault("src", {})

    def part(k, f):
        try:
            f()
        except Fail as e:
            errors[NAMES[k]] = str(e)
        except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError) as e:
            errors[NAMES[k]] = f"자료 모양이 달라요({type(e).__name__})"

    def do_index():
        H = C.setdefault("index", {})
        try:
            fill(H, "index", KEEP["index"], now, lambda o, r: o.__setitem__(f"{r['idxCsf']}|{r['idxNm']}", num(r["clpr"])))
        finally:
            if H.get("days"):
                d = max(H["days"])
                if (J.get("index") or {}).get("d") != d or J["index"]["days"] != len(H["days"]):
                    J["index"] = index_view(H["days"], rows("index", 500, basDt=d))
                J["src"]["index"] = src("index", d, now)

    def do_etf():
        H = C.setdefault("etf", {})
        fill(H, "etf", KEEP["etf"], now, lambda o, r: o.__setitem__(r["srtnCd"], [num(r["nav"]), num(r["stLstgCnt"])]), 12)
        d = max(H["days"])
        if (J.get("etf") or {}).get("d") != d or J["etf"]["days"] != len(H["days"]):
            J["etf"], items = etf_view(H["days"], rows("etf", 5000, basDt=d))
            J["etf"]["items"] = items
        J["src"]["etf"] = src("etf", d, now)

    def do_deriv(k, view, extra):
        H = C.setdefault(k, {})
        d = newest(k, now)
        D = [x for x in sorted((C.get("index") or {}).get("days") or {}, reverse=True)[:KEEP[k]] if x <= (d or "")] or ([d] if d else [])
        try:
            for x in D:      # 하루 치가 커서 새 날부터 하루씩. 시간이 모자라면 다음 번에 이어 받아요
                if x not in H:
                    v = view(rows(k, 10000, basDt=x, **extra))
                    if not v:            # 줄은 왔는데 코스피200 이 없으면 이름이 바뀐 것. 날마다 헛되이 다시 받지 않아요
                        raise Fail("코스피200 줄을 찾지 못했어요")
                    H[x] = v
        finally:
            for x in sorted(H)[:-KEEP[k]]:
                del H[x]
            if H:
                m = max(H)
                J[k] = {"d": m, "now": H[m], "log": [[iso(x), H[x]] for x in sorted(H)]}
                J["src"][k] = src(k, m, now)

    def do_goods():
        H = C.setdefault("goods", {})
        for k, name in (("gold", lambda r: "금 1kg" if r["srtnCd"] == "04020000" else None), ("oil", lambda r: r["oilCtg"]), ("co2", lambda r: r["itmsNm"] if re.fullmatch(r"KAU\d\d", r["itmsNm"]) else None)):
            try:
                G = H.setdefault(k, {})
                last = max((max(s) for s in G.values() if s), default=None)
                for r in rows(k, beginBasDt=last or ago(now, 400)):
                    n = name(r)
                    v = num(r["wtAvgPrcDisc"]) or num(r["wtAvgPrcCptn"]) if k == "oil" else num(r["clpr"]) if num(r["trqu"]) or k != "co2" else None
                    if n and v:
                        G.setdefault(n, {})[r["basDt"]] = v
                for s in G.values():
                    for d in sorted(s)[:-KEEP["goods"]]:
                        del s[d]
            except Fail as e:
                errors[NAMES[k]] = str(e)
        A = {k: goods_view(H[k]) for k in H if H.get(k)}
        if A.get("co2"):      # 배출권은 그해 것 가운데 가장 최근까지 거래된 하나만
            n = max(A["co2"], key=lambda n: (A["co2"][n]["d"], A["co2"][n]["days"]))
            A["co2"] = {n: A["co2"][n]}
        J["goods"] = A
        for k, g in A.items():
            J["src"][k] = src(k, max(x["d"] for x in g.values()), now)

    def do_bond():
        H = C.setdefault("bond", {})
        last = max(H, default=None)
        for r in rows("bond", beginBasDt=last or ago(now, 400)):
            H.setdefault(r["basDt"], {})[r["idxNm"]] = [num(r["totBnfIdxClpr"]), num(r["ytm"]), num(r["durt"])]
        for d in sorted(H)[:-KEEP["index"]]:
            del H[d]
        D, m = sorted(H), max(H)
        J["bond"] = {"d": m, "items": {n: {"v": v[0], "ytm": v[1], "dur": v[2], "c": {s: chg([H[d][n][0] for d in D if n in H[d]], k) for s, k in SPANS.items()},
                                           "y": [H[d][n][1] for d in D if n in H[d]][-60:]} for n, v in H[m].items()}}
        J["src"]["bond"] = src("bond", m, now)

    def do_stock():
        d = newest("stock", now)
        old = load(CLOSE)
        if not d or old.get("d") == d:
            return
        D = sorted((C.get("index") or {}).get("days") or {})
        W = {}
        for s in ("1m", "3m"):
            if len(D) > SPANS[s]:
                x = D[-1 - SPANS[s]]
                W[s] = (x, {r["srtnCd"]: num(r["lstgStCnt"]) for r in rows("stock", basDt=x)})
        items, br, sh = stock_view(rows("stock", basDt=d), W)
        z = src("stock", d, now)
        dump(CLOSE, {"d": d, **z, "resolved": True, "cols": ["종가", "등락률", "거래대금", "상장주식 수", "시가총액"], "items": items})
        J["breadth"], J["shares"] = {"d": d, **br}, sh
        J["src"]["stock"] = z

    part("index", do_index)
    part("stock", do_stock)
    part("etf", do_etf)
    part("gold", do_goods)
    part("bond", do_bond)
    part("fut", lambda: do_deriv("fut", fut_view, {}))
    part("opt", lambda: do_deriv("opt", opt_view, {}))
    dump(CACHE, C)
    if not J["src"]:
        print("한 묶음도 못 받아 지난 결과를 그대로 둬요", errors)
        return 0
    t = max(x["as_of_timestamp"] for x in J["src"].values())
    J.update({"updated": now.isoformat(timespec="seconds"), "as_of_timestamp": t, "max_age_hours": MAX_AGE_H, "source_tier": "primary_filing", "source_url": PAGE % "15094808",
              "resolved": not errors, "errors": errors, "credit": "금융위원회·한국거래소, 공공데이터포털"})
    E = problems(J, load(CLOSE))
    if E:
        print("\n".join(E), file=sys.stderr)
        return 1
    dump(OUT, J)
    print("저장 docs/krx_px.json", {k: x["as_of_timestamp"][:10] for k, x in J["src"].items()}, "못 받은 것", errors)
    return 0


def problems(j, c):
    E = []
    if not j:
        return E
    E += [f"{k}: 출처 칸이 비었어요" for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url") if not j.get(k)]
    E += [f"{k}: 출처 칸이 비었어요" for k, x in j["src"].items() if not all(x.get(f) for f in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url"))]
    if re.search(r"serviceKey", json.dumps(j["errors"])):
        E.append("요청 주소가 자료에 들어 있어요")
    for k, x in ((j.get("index") or {}).get("items") or {}).items():
        if x["pos"] is not None and not -1 <= x["pos"] <= 101:
            E.append(f"{k}: 올해 범위를 벗어났어요")
    if c and len(c.get("items") or {}) < 2000:
        E.append("종목 확정 종가가 너무 적어요")
    return E


if __name__ == "__main__":
    sys.exit(main())
