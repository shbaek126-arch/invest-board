"""🔎 새 종목 발굴 스크리닝 -> docs/discover.json  (SPEC.md '종목 발굴 마스터 스펙 v2.0')

순서 (자료 받는 비용이 작은 것부터 거르고, 남은 회사만 공시·사업보고서를 읽어요. 결과는 스펙 순서와 같아요)
  유니버스(KOSPI·KOSDAQ·NYSE·NASDAQ) → 스팩·리츠·우선주·ETF 제외 → 시가총액
  → 3단계 정량(성장·이익률·ROE·부채) → 2단계 재무 질(ROIC·매출총이익·현금흐름·지급능력·회전율·유보율)
  → 1단계 재무 지뢰(자본잠식·연속 적자·이익의 질·비용의 자산화) → 1단계 공시 지뢰(관리종목·감사의견·메자닌·증자·물적분할·최대주주·상호·정정)
  → 거래대금·상장 3년·주주 환원 → 5단계 밸류에이션(PER·PBR 5년 밴드) → 통과
  통과 회사(+ 조건 하나만 아깝게 못 넘은 회사)는 회사 정보·숫자 인사이트·4단계 정성 평가를 붙여요.

  python collector/discover.py               # 한국·미국 모두
  python collector/discover.py --market kr   # 한국만
  python collector/discover.py --limit 50    # 시험: 시가총액 큰 50곳만
"""
import argparse
import json
import re
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from screener import insight, kr, track, us  # noqa: E402
from screener import common as cm  # noqa: E402
from screener.common import ROOT, r1  # noqa: E402
from screener.rules import CORE, Checker, fx_note, money, peer_check, score  # noqa: E402

D = ROOT / "docs"
OUT = D / "discover.json"
AI = D / "discover_ai.json"
TEXTS = ROOT / "data" / "discover_texts.json"
TEXTS_V = 2  # 2: 경영진단·MD&A(실적이 바뀐 이유) 장을 함께 받음
CACHE = ROOT / "data" / "discover_cache.json"
SPEC = Path(__file__).resolve().parent / "screen_spec.yaml"

G3 = {"cap", "rev_cagr", "op_cagr", "opm", "roe", "de"}
G2 = {"roic", "gpm", "ocf", "ni_ocf", "fcf", "fcf_margin", "icr", "cr", "qr", "ar_turn", "inv_turn", "reserve"}
G1F = {"impair", "loss", "earn_q", "capitalize"}
GM = {"tv", "ipo", "sr"}
G5 = {"band"}
STEPS = [("3단계 정량: 성장·이익률·ROE·부채비율", G3), ("2단계 재무 질: ROIC·매출총이익·현금흐름·지급능력·회전율", G2),
         ("1단계 재무 지뢰: 자본잠식·연속 적자·이익의 질·개발비 과다", G1F), ("1단계 공시 지뢰: 관리종목·감사의견·메자닌·증자·분할·최대주주·정정", None),
         ("거래대금·상장 3년 이상·주주 환원", GM), ("5단계 밸류에이션: PER·PBR 5년 밴드 상단 아님", G5)]
LOG = []
ERR = []


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    LOG.append(s)


def load(p, d):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return d


def fails(c, keys=None):
    """keys(검사 묶음) 안에서 탈락한 검사. keys=None 이면 1단계 공시 검사들"""
    out = []
    for ch in c["checks"]:
        inside = (ch["k"] in keys) if keys is not None else (ch["s"] == 1 and ch["k"] not in G1F and ch["k"] != "ipo")
        if not inside:
            continue
        if (ch["hard"] and ch["ok"] is False) or (ch["k"] in CORE and ch["ok"] is None):
            out.append(ch)
    return out


# 단계별 시간 제한(분). 일요일 실행이 2시간 넘게 돌다 취소된 일(2026-12-13)이 있어서,
# 시간이 지나면 새 요청을 멈추고 지난 자료(캐시)로 마무리해요. 전체가 보이토스 점검의 '2시간 멈춤' 기준보다 짧게.
BUDGET = {"kr_core": 20, "kr_deep": 15, "us_core": 25, "us_deep": 15, "texts": 10}


def pmap(fn, items, workers=6, label=""):
    """여러 회사를 동시에. label 이 있으면 100곳마다 진행 상황을 남겨요 (어디서 오래 걸리는지 보이게)"""
    items = list(items)
    t0 = time.time()
    out = []
    with ThreadPoolExecutor(workers) as ex:
        for i, r in enumerate(ex.map(fn, items), 1):
            out.append(r)
            if label and (i % 100 == 0 or i == len(items)):
                log(f"  {label} {i}/{len(items)}곳 {round(time.time() - t0)}초" + (" · 시간 제한으로 지난 자료 사용 중" if cm.out_of_time() else ""))
    return out


def read_ok(c):
    """공시 지뢰 검사를 실제로 했는가. 공시를 못 읽으면 통과가 아니라 보류예요 (2026-12-23)"""
    return any(ch["k"] == "delist" for ch in c["checks"]) and not c.get("blank") and not c.get("fx_unk")


def why_out(c):
    """지난번 통과했던 회사가 이번에 못 넘은 조건 -> (이유, 확실한가)"""
    bad = [ch for _, k in STEPS for ch in fails(c, k)]
    real = [ch for ch in bad if ch["ok"] is False]
    if not real:
        return "이번에 자료를 못 받음", False
    return ", ".join(f"{ch['t']}: {ch['v']} (기준 {ch['need']})" for ch in real[:3]), True


def safe(fn, c, what):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        ERR.append(f"{c['name']} {what}: {str(e)[:160]}")
        return None


def small(U, base, cap_min, mk):
    """지난번 통과한 회사 중 종목 목록에서 바로 빠진 곳의 이유"""
    have = {c["id"]: c for c in U}
    out = {}
    for i in base:
        c = have.get(i)
        if not c:
            out[i] = ("상장 종목 목록에서 찾지 못함", False)
        elif c["cap"] < cap_min:
            out[i] = (f"시가총액 {money(c['cap'], mk)} (기준 {money(cap_min, mk)} 이상)", c["cap"] > 0)
    return out


# ======================= 한국 =======================
def run_kr(spec, limit, cache, base=()):
    F = []
    cm.set_budget(0)   # 종목 목록은 시간 제한 없이 (앞 단계의 제한이 넘어오지 않게)
    U = kr.universe()
    F.append(("상장 종목 전체(KOSPI·KOSDAQ)", len(U)))
    rx = re.compile(spec["universe"]["exclude_names"])
    U = [c for c in U if c["code"].isdigit() and c["code"].endswith("0") and not rx.search(c["name"])
         and not re.search(r"etf|etn|reit", c.get("end_type", ""), re.I)]
    F.append(("스팩·리츠·우선주·ETF 제외", len(U)))
    m = spec["market"]["KR"]
    gone = small(U, base, m["market_cap_min"], "kr")
    U = [c for c in U if c["cap"] >= m["market_cap_min"]]
    U.sort(key=lambda c: -c["cap"])
    if limit:
        U = U[:limit]
    F.append((f"시가총액 {money(m['market_cap_min'], 'kr')} 이상", len(U)))
    log(f"[한국] 재무 자료 받기 {len(U)}곳")
    kc = cache.setdefault("kr", {})
    fresh = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()

    def core(c):
        hit = kc.get(c["code"])
        if hit and (hit.get("t", "") > fresh or cm.out_of_time()) and (hit.get("main") or {}).get("src"):
            main = hit["main"]
        else:
            has = lambda m: m and kr.pick(m.get("con") or {}, "매출액", "영업수익")  # noqa: E731
            main = safe(lambda: kr.fg_main(c["code"]), c, "FnGuide")
            if not has(main):
                wm = safe(lambda: kr.wr_main(c["code"]), c, "와이즈리포트")
                if has(wm):
                    main = dict(wm, summary=(main or {}).get("summary") or wm.get("summary"))
            if not has(main):
                nv = safe(lambda: kr.naver_annual(c["code"]), c, "네이버 실적")
                kr.DIAG["naver_only"] += 1
                main = dict(main or {}, con=nv or {}, src="naver" if nv else "")
            if not main.get("con") and (hit or {}).get("main", {}).get("con"):
                main = hit["main"]   # 이번에 못 받으면 지난 자료
            else:
                kc[c["code"]] = {"t": datetime.now(timezone.utc).isoformat(), "main": main}
        c["main"] = main
        c["sector"] = main.get("fics") or main.get("sector") or ""
        c["peer"] = main.get("sector") or c["sector"]
        c["fin_sector"] = bool(kr.FIN_RX.search((main.get("sector") or "") + " " + (main.get("fics") or "")))
        c["summary"] = main.get("summary", "")
        return c

    cm.set_budget(BUDGET["kr_core"])
    U = pmap(core, U, label="[한국] 재무")
    U = [c for c in U if c.get("main") and c["main"].get("con")]
    F.append(("재무 자료 있음", len(U)))

    def evaluate_fin(c, detail):
        f = kr.build_fin(c["main"], *(detail or (None, None)))
        ck = Checker(spec, "kr")
        ck.financial(c, f, c["fin_sector"])
        c["f"], c["checks"], c["tags"], c["metrics"], c["ck"] = f, ck.out, ck.tags, ck.metrics, ck
        return c

    for c in U:
        evaluate_fin(c, None)
    # 3단계 핵심에서 2개 이상 못 넘은 회사는 여기서 끝 (1개 차이는 '아깝게' 후보로 자세히 봄)
    pre = [c for c in U if len(fails(c, G3)) <= 1]
    log(f"[한국] 자세한 재무비율 받기 {len(pre)}곳")

    def detail(c):
        hit = kc.get(c["code"]) or {}
        if hit.get("rat") and (hit.get("t", "") > fresh or cm.out_of_time()):
            d = (hit.get("fin") or {}, hit["rat"])
        else:
            d = None
            if c["main"].get("src") == "fnguide":
                d = safe(lambda: kr.fg_detail(c["code"]), c, "FnGuide 재무")
            if d and d[1]:
                kr.DIAG["ratio_fnguide"] += 1
            else:
                enc = c["main"].get("enc") or ((safe(lambda: kr.wr_main(c["code"]), c, "와이즈리포트") or {}).get("enc"))
                rat = safe(lambda: kr.wr_ratio(c["code"], enc), c, "와이즈리포트 비율") if enc else None
                kr.DIAG["ratio_wise" if rat else "ratio_none"] += 1
                d = ((d or ({}, {}))[0], rat or {})
            if not d[1] and hit.get("rat"):
                d = (hit.get("fin") or {}, hit["rat"])   # 이번에 못 받으면 지난 자료
            else:
                hit.update(fin=d[0], rat=d[1])
        return evaluate_fin(c, d)

    pre = pmap(detail, pre, label="[한국] 재무비율")
    return finish("kr", spec, U, pre, F, gone)


def kr_deep(c, spec):
    """공시·시세·밸류에이션 (후보만)"""
    ck = c["ck"]
    rows = safe(lambda: kr.chart(c["code"]), c, "시세") or []
    ck.market_data(c, rows, spec["universe"]["min_listed_years"])
    res = safe(lambda: kr.disclosures(c["code"], c["name"], 5), c, "DART")
    cls = None
    if res and res[1]:
        c["dart_rows"] = res[0]
        cls = kr.classify(res[0], spec["exclusion"]["lookback_years"])
        kinds = {e["rcp"]: kr.split_kind(e["rcp"]) for e in cls["ev"]["split"][:3]}
    else:
        kinds = {}
    audit = safe(lambda: kr.opendart_audit(c["code"], spec["exclusion"]["audit_years"]), c, "OpenDART")
    ck.disclosures_kr(cls, audit, kinds)
    ck.valuation(c, c["f"], rows)
    c["risk_ev"] = {k: v[:3] for k, v in (cls or {}).get("ev", {}).items() if v and k not in ("buyback",)}
    return c


# ======================= 미국 =======================
def run_us(spec, limit, cache, base=()):
    F = []
    cm.set_budget(0)   # 종목 목록은 시간 제한 없이 (앞 단계의 제한이 넘어오지 않게)
    U, src = us.universe(cache)
    F.append(("상장 종목 전체(NYSE·NASDAQ)", len(U)))
    rx = re.compile(spec["universe"]["exclude_names"], re.I)
    U = [c for c in U if not rx.search(c["name"]) and not re.search(r"\b(Trust|Fund|Notes?|Depositary Shares? Each|Rights?)\b", c["name"])]
    F.append(("스팩·리츠·우선주·ETF·워런트 제외", len(U)))
    m = spec["market"]["US"]
    keep = us.admit(U, m["market_cap_min"])
    kid = {c["id"] for c in keep}
    gone = {i: w for i, w in small(U, base, m["market_cap_min"], "us").items() if i not in kid}
    U = sorted(keep, key=lambda c: -c["cap"])
    seen = set()
    out = []
    for c in U:
        cik = safe(lambda: us.cik_of(c["code"]), c, "CIK")
        if not cik or cik in seen:  # 같은 회사의 두 번째 주식(A·B주)은 하나만
            continue
        seen.add(cik)
        c["cik"] = cik
        out.append(c)
    U = out[:limit] if limit else out
    at = len(F)
    try:
        us.set_ric_map(load(D / "market" / "us.json", {}).get("rows", []))
    except Exception:  # noqa: BLE001
        pass
    kname = {r[1].upper(): r[2] for r in load(D / "market" / "us.json", {}).get("rows", []) if len(r) > 2 and r[1]}
    uc = cache.setdefault("us", {})
    fresh = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    log(f"[미국] SEC 재무 자료 받기 {len(U)}곳")

    def core(c):
        hit = uc.get(str(c["cik"]))
        if us.fin_fresh(hit, fresh) or (hit and cm.out_of_time()):
            f = hit["f"]
        else:
            fx = safe(lambda: us.facts(c["cik"]), c, "SEC 재무")
            if not fx and not hit:
                return c
            f = us.build_fin(fx) if fx else hit["f"]   # 이번에 못 받으면 지난 자료
        if not hit or hit["f"] is not f:
            uc[str(c["cik"])] = {"t": datetime.now(timezone.utc).isoformat(), "f": f}
        f = c["f"] = us.to_usd(f, cache)
        us.fix_cap(c, f)
        c["name_kr"] = kname.get(c["code"].upper(), "")
        c["peer"] = c.get("industry") or c.get("sector")
        c["fin_sector"] = c.get("sector") in us.FIN_SECTORS
        ck = Checker(spec, "us")
        ck.financial(c, f, c["fin_sector"])
        c["checks"], c["tags"], c["metrics"], c["ck"] = ck.out, ck.tags, ck.metrics, ck
        fx_note(c, f)
        return c

    cm.set_budget(BUDGET["us_core"])
    if src["backup"]:   # 예비 목록에는 업종·상장 연도가 없어서 SEC 자료로 채움. 못 채운 곳은 보류
        info = cache.setdefault("us_sec", {})
        U = pmap(lambda c: us.fill(c, info), U, 4, label="[미국] 업종·상장 시기")
        log(f"[미국] 업종·상장 시기를 못 채운 곳 {sum(bool(c.get('blank')) for c in U)}곳")
    U = pmap(core, U, 4, label="[미국] 재무")
    gone.update(small(U, [i for i in base if i in {c["id"] for c in U}], m["market_cap_min"], "us"))
    U = [c for c in U if c["cap"] >= m["market_cap_min"]]
    F.insert(at, (f"시가총액 {money(m['market_cap_min'], 'us')} 이상(회사 기준)", len(U)))
    U = [c for c in U if c.get("f") and c["f"].get("years")]
    F.append(("재무 자료 있음(SEC XBRL)", len(U)))
    pre = [c for c in U if len(fails(c, G3)) <= 1]
    return dict(finish("us", spec, U, pre, F, gone), src=src)


def us_deep(c, spec):
    ck = c["ck"]
    rows, ric = us.chart(c["code"], c["market"])
    c["ric"] = ric
    ck.market_data(c, rows, spec["universe"]["min_listed_years"])
    sub = safe(lambda: us.submissions(c["cik"]), c, "SEC 공시")
    cls = us.classify(sub, spec["exclusion"]["lookback_years"]) if sub else None
    c["sec"] = cls
    if cls:
        c["sector"] = cls["sicd"] or c.get("industry")
    ck.disclosures_us(cls, c["f"])
    ck.valuation(c, c["f"], rows)
    si = us.short_interest(c["code"])
    sh = c["metrics"].get("shares")
    if si and si[0] and sh:
        r = si[0] / sh * 100
        c["metrics"]["short_ratio"] = r1(r)
        ck.add(5, "short", "공매도 잔고 비율", r <= spec["valuation"]["short_ratio_max_us"], f"{r:.1f}% ({si[1]})", f"≤ {spec['valuation']['short_ratio_max_us']}% 점검", hard=False)
    c["risk_ev"] = {k: v[:3] for k, v in (cls or {}).get("ev", {}).items() if v}
    return c


# ======================= 공통 마무리 =======================
def finish(mk, spec, U, pre, F, gone):
    """단계별 통과 수 세기 + 후보만 공시·시세 자세히"""
    alive = list(U)
    deep_fn = kr_deep if mk == "kr" else us_deep
    # 재무로 보는 앞 세 단계
    for label, keys in STEPS[:3]:
        alive = [c for c in alive if not fails(c, keys)]
        F.append((label, len(alive)))
    # 공시·시세는 남은 회사 + 아깝게 1개 못 넘은 회사만 (요청 수를 줄이려고)
    def nfail(c):
        return sum(len(fails(c, k)) for _, k in STEPS[:3])
    near_pool = sorted([c for c in pre if nfail(c) == 1], key=lambda c: -score(c["metrics"], mk, spec))[:60]
    deep = {id(c): c for c in alive + near_pool}.values()
    deep = list(deep)
    log(f"[{mk}] 공시·시세 확인 {len(deep)}곳")
    cm.set_budget(BUDGET[f"{mk}_deep"])
    pmap(lambda c: safe(lambda: deep_fn(c, spec), c, "공시·시세"), deep, 2 if mk == "kr" else 4, label=f"[{mk}] 공시·시세")
    hold = [c for c in alive if not read_ok(c)]   # 공시를 못 읽은 회사는 통과시키지 않고 보류
    alive = [c for c in alive if read_ok(c)]
    for label, keys in STEPS[3:]:
        alive = [c for c in alive if not fails(c, keys)]
        F.append((label, len(alive)))
    hold = [c for c in hold if not any(fails(c, k) for _, k in STEPS)]   # 다른 조건은 모두 넘은 곳만
    peer_check(deep, spec)
    passed = [c for c in alive if not any(fails(c, k) for _, k in STEPS)]
    pid = {id(c) for c in passed + hold}
    near = [c for c in deep if id(c) not in pid and sum(len(fails(c, k)) for _, k in STEPS) == 1]
    F.append(("최종 통과", len(passed)))
    ev = {c["id"]: c for c in U}
    seen = {id(c) for c in passed + hold + near}
    return {"funnel": F, "passed": passed, "near": near, "hold": hold, "next": closest([c for c in U if id(c) not in seen], mk, spec),
            "why_out": lambda i: gone.get(i) or (why_out(ev[i]) if i in ev else ("재무 자료를 못 받음", False))}


def closest(L, mk, spec, n=120):
    """통과·아깝게 빠진 곳 다음으로 조건에 가까운 회사 (보드 종목 늘리기 grow.py 가 미국 종목을 고르는 순서, 2026-12-31)"""
    out = []
    for c in L:
        if c.get("blank") or c.get("cap_unk") or c.get("fx_unk"):   # 업종·시가총액·환율을 확인하지 못한 곳은 빼요
            continue
        f = [ch["t"] for _, k in STEPS for ch in fails(c, k)]
        out.append({"id": c["id"], "code": c["code"], "name": c["name"], "name_kr": c.get("name_kr", ""), "n": len(f), "fails": f, "score": score(c["metrics"], mk, spec)})
    return sorted(out, key=lambda x: (x["n"], -x["score"]))[:n]


def company_out(c, spec, status):
    f, mk = c["f"], c["mk"]
    keep = ["rev", "op", "ni", "ocf", "fcf_list"]
    fin = {"years": f.get("years", [])[-5:], "unit": "원" if mk == "kr" else "달러"}
    for k in keep:
        fin[k.replace("_list", "")] = (c["metrics"].get("fcf_list") if k == "fcf_list" else f.get(k) or [])[-5:]
    old = us.old_fy(f) if mk == "us" else None
    if old:
        fin["old"] = old
    if c.get("fx_unk"):   # 달러로 못 바꾼 금액은 달러처럼 보이지 않게 비움
        fin.update({k: [None] * len(v) for k, v in fin.items() if isinstance(v, list) and k != "years"})
    fin["opm"] = (c["metrics"].get("opm_list") or [])[-5:]
    fin["roe"] = (c["metrics"].get("roe_list") or [])[-5:]
    fails_all = [ch["t"] for _, k in STEPS for ch in fails(c, k)]
    links = ([("네이버 증권", f"https://m.stock.naver.com/domestic/stock/{c['code']}/total"),
              ("FnGuide 기업정보", f"https://comp.fnguide.com/SVO2/ASP/SVD_Main.asp?pGB=1&gicode=A{c['code']}"),
              ("DART 전자공시", f"https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm={c['name']}")] if mk == "kr" else
             [("네이버 해외주식", f"https://m.stock.naver.com/worldstock/stock/{c.get('ric') or c['code'] + '.O'}/total"),
              ("SEC 공시(EDGAR)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={c.get('cik')}&type=10-K"),
              ("나스닥 기업 정보", f"https://www.nasdaq.com/market-activity/stocks/{c['code'].lower()}")])
    mt = {k: v for k, v in c["metrics"].items() if k not in ("fcf_list",)}
    return {
        "id": c["id"], "mk": mk, "code": c["code"], "name": c["name"], "name_kr": c.get("name_kr", ""), "market": c["market"],
        "sector": c.get("sector") or c.get("industry") or "", "cap": c.get("cap"), "price": c.get("price"),
        **({"cap_list": c["cap_list"]} if c.get("cap_list") else {}), **({"cap_unk": True} if c.get("cap_unk") else {}),
        **({"fx": c["fx"]} if c.get("fx") else {}), **({"fx_unk": c["fx_unk"]} if c.get("fx_unk") else {}),
        "summary": c.get("summary") or "", "status": status, "fails": fails_all, "tags": sorted(set(c.get("tags") or [])),
        "score": score(c["metrics"], mk, spec), "metrics": mt, "fin": fin,
        "checks": [ch for ch in c["checks"]], "insight": insight.numeric(c, spec), "risk": c.get("risk_ev") or {},
        "links": links, **({"blank": True} if c.get("blank") else {}),
    }


def collect_texts(c, old):
    """4단계 정성 평가에 쓸 사업보고서·10-K 글 (일주일 안에 받은 것은 다시 받지 않음)"""
    o = old.get(c["id"])
    if o and o.get("v", 1) >= TEXTS_V and o.get("t", "") > (datetime.now(timezone.utc) - timedelta(days=7)).isoformat():
        return o
    if c["mk"] == "kr":
        rep, tx = kr.business_texts(c.get("dart_rows") or [])
        src = {"t": rep["t"], "u": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rep['rcp']}"} if rep else None
    else:
        if not c.get("sec"):
            return None
        src, tx = us.business_texts(c["sec"])
        if not c.get("summary"):
            c["summary"] = us.profile(c["code"])
    return {"t": datetime.now(timezone.utc).isoformat(), "v": TEXTS_V, "src": src, "texts": tx}


def rule_lines(spec):
    """조건 파일(screen_spec.yaml)을 쉬운 말로 (화면의 '조건 한눈에 보기')"""
    ex, q, v, K, U = spec["exclusion"], spec["quality"], spec["valuation"], spec["market"]["KR"], spec["market"]["US"]
    eok = lambda x: f"{x / 1e8:,.0f}억 원" if x < 1e12 else f"{x / 1e12:,.1f}조 원"  # noqa: E731
    usd = lambda x: f"{x / 1e8:,.0f}억 달러"  # noqa: E731
    return [
        {"g": "0. 대상", "t": [f"한국 코스피·코스닥, 미국 뉴욕증권거래소·나스닥 상장사 전체에서 스팩·리츠·우선주·ETF를 빼요.",
                             f"상장한 지 {spec['universe']['min_listed_years']}년이 넘은 회사만 봐요."]},
        {"g": "1단계 지뢰 제거 (하나라도 걸리면 탈락)", "t": [
            "최근 3년 관리종목·투자경고 지정, 상장폐지 심사, 거래정지 이력이 없어야 해요.",
            f"최근 {ex['audit_years']}년 감사의견이 모두 '적정'이고, 횡령·배임·분식 공시가 없어야 해요.",
            f"최근 3년 CB·BW·EB 발행 {ex['mezzanine_max']}건 이하, 유상증자 {ex['rights_offering_max']}건 이하, 최대주주 변경 {ex['owner_change_max']}회 이하예요.",
            f"영업적자·순손실이 {ex['loss_years_max'] + 1}년 연속이면 탈락이에요.",
            f"벌어들인 이익만큼 현금이 실제로 들어와야 해요 (3년 영업현금 ÷ 순이익 {ex['ocf_to_ni_min']} 이상).",
            "물적분할(쪼개기 상장)·잦은 상호 변경·잦은 정정 공시가 없어야 해요."]},
        {"g": "2단계 재무 질", "t": [
            f"투자한 돈으로 버는 힘(ROIC) {q['roic_min']:g}% 이상, 매출총이익률 {q['gross_margin_min']:g}% 이상(또는 3년 연속 오름)이에요.",
            f"최근 3년 영업현금흐름·잉여현금흐름이 모두 플러스이고, 잉여현금이 매출의 {q['fcf_margin_min']:g}% 이상이에요.",
            f"이자를 낼 힘(이자보상배율) {q['interest_coverage_min']:g}배 이상, 유동비율 {q['current_ratio_min']:g}%·당좌비율 {q['quick_ratio_min']:g}% 이상이에요.",
            f"한국은 유보율 {q['retention_ratio_min_kr']:g}% 이상이에요."]},
        {"g": "3단계 시장별 숫자", "t": [
            f"한국: 시가총액 {eok(K['market_cap_min'])} 이상, 매출·영업이익 3년 연평균 +{K['revenue_cagr_min']:g}% 이상, 영업이익률 {K['op_margin_avg_min']:g}% 이상, ROE 3년 연속 {K['roe_min']:g}% 이상, 부채비율 {K['debt_ratio_max']:g}% 이하, 하루 거래대금 {eok(K['avg_trading_value_min'])} 이상, 3년 연속 배당이나 자사주 매입.",
            f"미국: 시가총액 {usd(U['market_cap_min'])} 이상, 매출·영업이익 3년 연평균 +{U['revenue_cagr_min']:g}% 이상, 영업이익률 {U['op_margin_avg_min']:g}% 이상, ROE {U['roe_min']:g}% 이상, 부채비율 {U['debt_ratio_max']:g}% 이하, 배당 {U['dividend_growth_years']}년 이상 증가나 최근 {U['buyback_years']}년 자사주 매입."]},
        {"g": "4단계 정성 평가 (탈락 없이 점수만)", "t": ["보이토스가 사업보고서·10-K를 읽고 기술력·해자·공급망·지배구조를 19개 항목, 100점 만점으로 채점해요."]},
        {"g": "5단계 밸류에이션", "t": [
            f"지금 PER과 PBR이 둘 다 {v['band_years']}년 중 가장 높은 수준을 넘으면 탈락이에요.",
            f"PEG {v['peg_max']:g} 초과, 같은 업종보다 EV/EBITDA가 {v['ev_ebitda_peer_max']:g}배 넘게 비쌈은 '점검' 표시만 해요."]},
    ]


def ai_dump(path):
    """예약 작업(Claude)이 docs/discover_ai.json 을 채우도록: 채점이 없거나 30일 지난 회사의 글과 형식"""
    d = load(OUT, {})
    tx = load(TEXTS, {})
    ai = load(AI, {"items": {}})
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    todo = []
    for c in (d.get("passed") or []) + (d.get("hold") or []) + (d.get("near") or [])[:10]:
        cur = (ai.get("items") or {}).get(c["id"])
        if cur and cur.get("t", "") > old and (cur.get("story") or {}).get("changes"):
            continue
        todo.append({"id": c["id"], "name": c["name"], "name_kr": c.get("name_kr", ""), "status": c["status"],
                     "prompt": insight.prompt(c, (tx.get(c["id"]) or {}).get("texts")), "source": (tx.get(c["id"]) or {}).get("src")})
    out = {"how": "각 회사의 prompt 를 system 지시대로 읽고 schema 모양 JSON 으로 채점해 docs/discover_ai.json 의 items[id] 에 넣는다 "
                  "(t = 채점 시각 ISO, by = 'scheduled'). story(회사 이야기)도 꼭 채우고, story.changes 에는 숫자가 크게 바뀐 곳마다 왜 바뀌었는지 발췌에 있는 사실로 적는다. updated 도 고친다. 다른 회사의 기존 채점은 그대로 둔다.",
           "system": insight.SYSTEM, "schema": insight.SCHEMA, "todo": todo}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"정성 평가할 회사 {len(todo)}곳 -> {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", default="all", choices=["all", "kr", "us"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-texts", action="store_true")
    ap.add_argument("--ai-dump", metavar="FILE", help="4단계 정성 평가가 필요한 회사의 글·채점 형식을 FILE 에 모아요 (예약 작업용, 스크리닝은 안 함)")
    a = ap.parse_args()
    if a.ai_dump:
        return ai_dump(a.ai_dump)
    spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    cache = load(CACHE, {})
    old = load(OUT, {})
    t0 = time.time()
    res, bad = {}, {}
    now = datetime.now(timezone.utc)
    # 마지막으로 확인된 통과 명단. 기록이 없으면 지난 통과 회사 중 공시까지 읽은 곳
    if not old.get("base"):
        seed = track.first(OUT.name, "passed")
        if seed:
            old["base"], old["updated"] = seed
    base = old.get("base") or track.names([c for c in old.get("passed", []) if read_ok(c)])
    for mk, fn in (("kr", run_kr), ("us", run_us)):
        if a.market not in ("all", mk):
            continue
        try:
            res[mk] = fn(spec, a.limit, cache, base.get(mk) or {})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            ERR.append(f"{mk} 전체 실패: {e}")
            bad[mk] = "종목 목록이나 재무 자료를 받지 못했어요"
    # 단계별 통과 수 (Funnel Report)
    for mk, r in res.items():
        log(f"\n===== {'한국' if mk == 'kr' else '미국'} 단계별 통과 수 =====")
        prev = None
        for label, n in r["funnel"]:
            log(f"  {n:>6,}곳  {label}" + (f"  (−{prev - n:,})" if prev is not None and prev >= n else ""))
            prev = n
    # 회사 정보·인사이트
    texts_old = load(TEXTS, {})
    texts = {}
    cm.set_budget(BUDGET["texts"])
    passed, near, hold = [], [], []
    for mk, r in res.items():
        top = sorted(r["passed"], key=lambda c: -score(c["metrics"], mk, spec))
        nr = sorted(r["near"], key=lambda c: -score(c["metrics"], mk, spec))[:25]
        hd = sorted(r["hold"], key=lambda c: -score(c["metrics"], mk, spec))
        for c in top + hd + nr[:10]:
            if a.no_texts:
                break
            t = safe(lambda: collect_texts(c, texts_old), c, "사업보고서 글")
            if t:
                texts[c["id"]] = t
            elif c["id"] in texts_old:
                texts[c["id"]] = texts_old[c["id"]]   # 이번에 못 받으면 지난 글
        passed += [company_out(c, spec, "pass") for c in top]
        near += [company_out(c, spec, "near") for c in nr]
        hold += [company_out(c, spec, "hold") for c in hd]
    # 들어온 회사·빠진 회사와 이유, 시장별 재검색 상태 (시험 실행 --limit 은 명단을 건드리지 않음)
    markets, changes = dict(old.get("markets") or {}), []
    oldfail = {c["id"]: c.get("fails") or [] for c in old.get("near", [])}
    for mk in bad:
        markets[mk] = track.state(old, mk, False, now, reason=bad[mk])
    for mk, r in res.items():
        markets[mk] = track.state(old, mk, True, now, held=len(r["hold"]), src=r.get("src"), blank=sum(bool(c.get("blank") or c.get("fx_unk")) for c in r["hold"]))
        if a.limit:
            continue
        rows, base[mk] = track.diff(
            mk, base.get(mk) or {}, {c["id"]: c.get("name_kr") or c["name"] for c in r["passed"]}, {c["id"] for c in r["hold"]},
            lambda i: f"지난번에 못 넘은 조건({', '.join(oldfail[i])})까지 모두 통과" if oldfail.get(i) else "모든 조건 통과",
            r["why_out"], now)
        changes += rows
    # 4단계 정성 평가: 키가 있으면 바로, 없으면 예약 작업이 docs/discover_ai.json 을 채움
    ai = load(AI, {"items": {}})
    qcfg = spec.get("qualitative") or {}
    n_ai = 0
    for c in passed + hold + near:
        if n_ai >= qcfg.get("max_companies", 40):
            break
        cur = (ai.get("items") or {}).get(c["id"])
        if cur and cur.get("t", "") > (datetime.now(timezone.utc) - timedelta(days=30)).isoformat():
            continue
        tx = (texts.get(c["id"]) or {}).get("texts")
        r = insight.evaluate(c, tx, qcfg.get("model", "claude-opus-5-5")) if tx is not None else None
        if r:
            r["t"] = datetime.now(timezone.utc).isoformat()
            r["by"] = "auto"
            ai.setdefault("items", {})[c["id"]] = r
            n_ai += 1
    if n_ai:
        ai["updated"] = datetime.now(timezone.utc).isoformat()
        AI.write_text(json.dumps(ai, ensure_ascii=False, indent=1), encoding="utf-8")
    keep_prev = {m: old.get("funnel", {}).get(m) for m in ("kr", "us") if m not in res}
    out = {
        "updated": datetime.now(timezone.utc).isoformat(), "version": spec.get("version"),
        "funnel": {**{m: v for m, v in keep_prev.items() if v}, **{mk: r["funnel"] for mk, r in res.items()}},
        "passed": passed + [c for c in old.get("passed", []) if c["mk"] not in res],
        "near": near + [c for c in old.get("near", []) if c["mk"] not in res],
        "hold": hold + [c for c in old.get("hold", []) if c["mk"] not in res],
        "next": res["us"]["next"] if "us" in res else old.get("next") or [],
        "markets": markets, "base": base, "changes": (changes + (old.get("changes") or []))[:track.KEEP],
        "retry": track.retry(old, track.incomplete(markets), now),
        "items": [k for k, *_ in insight.QUAL_ITEMS],
        "qual_items": [{"k": k, "g": g, "n": n, "d": d} for k, g, n, d in insight.QUAL_ITEMS],
        "rules": rule_lines(spec),
        "errors": ERR[:40], "n_errors": len(ERR), "secs": round(time.time() - t0), "diag": {"kr": kr.DIAG, "skipped": cm.SKIPPED},
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    TEXTS.parent.mkdir(parents=True, exist_ok=True)
    TEXTS.write_text(json.dumps({**{k: v for k, v in texts_old.items() if k in {c["id"] for c in passed + hold + near}}, **texts},
                                ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for x in changes:
        log(f"  {'들어옴' if x['act'] == 'in' else '빠짐'}: {x['name']} — {x['why']}")
    log(f"\n통과 {len(passed)}곳, 공시를 못 읽어 보류 {len(hold)}곳, 아깝게 빠진 곳 {len(near)}곳, 오류 {len(ERR)}건, {out['secs']}초")
    if cm.SKIPPED["time"] or cm.SKIPPED["host"]:
        log(f"  시간 제한으로 건너뛴 요청 {cm.SKIPPED['time']}건, 응답 없는 사이트라 건너뛴 요청 {cm.SKIPPED['host']}건 (그 회사는 지난 자료 사용)")
    for e in ERR[:15]:
        log("  오류:", e)
    log("한국 재무 자료 출처:", {k: v for k, v in kr.DIAG.items() if k != "samples"})
    for x in kr.DIAG["samples"]:
        log("  응답 예:", x)


if __name__ == "__main__":
    main()
