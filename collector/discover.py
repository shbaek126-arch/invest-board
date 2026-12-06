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
from screener import insight, kr, us  # noqa: E402
from screener.common import ROOT, r1  # noqa: E402
from screener.rules import CORE, Checker, money, peer_check, score  # noqa: E402

D = ROOT / "docs"
OUT = D / "discover.json"
AI = D / "discover_ai.json"
TEXTS = ROOT / "data" / "discover_texts.json"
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


def pmap(fn, items, workers=6):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(fn, items))


def safe(fn, c, what):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        ERR.append(f"{c['name']} {what}: {str(e)[:160]}")
        return None


# ======================= 한국 =======================
def run_kr(spec, limit, cache):
    F = []
    U = kr.universe()
    F.append(("상장 종목 전체(KOSPI·KOSDAQ)", len(U)))
    rx = re.compile(spec["universe"]["exclude_names"])
    U = [c for c in U if c["code"].isdigit() and c["code"].endswith("0") and not rx.search(c["name"])
         and not re.search(r"etf|etn|reit", c.get("end_type", ""), re.I)]
    F.append(("스팩·리츠·우선주·ETF 제외", len(U)))
    m = spec["market"]["KR"]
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
        if hit and hit.get("t", "") > fresh and (hit.get("main") or {}).get("src"):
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
            kc[c["code"]] = {"t": datetime.now(timezone.utc).isoformat(), "main": main}
        c["main"] = main
        c["sector"] = main.get("fics") or main.get("sector") or ""
        c["peer"] = main.get("sector") or c["sector"]
        c["fin_sector"] = bool(kr.FIN_RX.search((main.get("sector") or "") + " " + (main.get("fics") or "")))
        c["summary"] = main.get("summary", "")
        return c

    U = pmap(core, U)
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
        if hit.get("rat") and hit.get("t", "") > fresh:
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
            hit.update(fin=d[0], rat=d[1])
        return evaluate_fin(c, d)

    pre = pmap(detail, pre)
    return finish("kr", spec, U, pre, F)


def kr_deep(c, spec):
    """공시·시세·밸류에이션 (후보만)"""
    ck = c["ck"]
    rows = safe(lambda: kr.chart(c["code"]), c, "시세") or []
    ck.market_data(c, rows, spec["universe"]["min_listed_years"])
    res = safe(lambda: kr.dart_search(c["name"], 5), c, "DART")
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
def run_us(spec, limit, cache):
    F = []
    U = us.universe()
    F.append(("상장 종목 전체(NYSE·NASDAQ)", len(U)))
    rx = re.compile(spec["universe"]["exclude_names"], re.I)
    U = [c for c in U if not rx.search(c["name"]) and not re.search(r"\b(Trust|Fund|Notes?|Depositary Shares? Each|Rights?)\b", c["name"])]
    F.append(("스팩·리츠·우선주·ETF·워런트 제외", len(U)))
    m = spec["market"]["US"]
    U = [c for c in U if c["cap"] >= m["market_cap_min"]]
    U.sort(key=lambda c: -c["cap"])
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
    F.append((f"시가총액 {money(m['market_cap_min'], 'us')} 이상(회사 기준)", len(U)))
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
        if hit and hit.get("t", "") > fresh:
            f = hit["f"]
        else:
            fx = safe(lambda: us.facts(c["cik"]), c, "SEC 재무")
            if not fx:
                return c
            f = us.build_fin(fx)
            uc[str(c["cik"])] = {"t": datetime.now(timezone.utc).isoformat(), "f": f}
        c["f"] = f
        c["name_kr"] = kname.get(c["code"].upper(), "")
        c["peer"] = c.get("industry") or c.get("sector")
        c["fin_sector"] = c.get("sector") in us.FIN_SECTORS
        ck = Checker(spec, "us")
        ck.financial(c, f, c["fin_sector"])
        c["checks"], c["tags"], c["metrics"], c["ck"] = ck.out, ck.tags, ck.metrics, ck
        return c

    U = pmap(core, U, 4)
    U = [c for c in U if c.get("f") and c["f"].get("years")]
    F.append(("재무 자료 있음(SEC XBRL)", len(U)))
    pre = [c for c in U if len(fails(c, G3)) <= 1]
    return finish("us", spec, U, pre, F)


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
def finish(mk, spec, U, pre, F):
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
    pmap(lambda c: safe(lambda: deep_fn(c, spec), c, "공시·시세"), deep, 2 if mk == "kr" else 4)
    for label, keys in STEPS[3:]:
        alive = [c for c in alive if not fails(c, keys)]
        F.append((label, len(alive)))
    peer_check(deep, spec)
    passed = [c for c in alive if not any(fails(c, k) for _, k in STEPS)]
    pid = {id(c) for c in passed}
    near = [c for c in deep if id(c) not in pid and sum(len(fails(c, k)) for _, k in STEPS) == 1]
    F.append(("최종 통과", len(passed)))
    return {"funnel": F, "passed": passed, "near": near}


def company_out(c, spec, status):
    f, mk = c["f"], c["mk"]
    keep = ["rev", "op", "ni", "ocf", "fcf_list"]
    fin = {"years": f.get("years", [])[-5:], "unit": "원" if mk == "kr" else "달러"}
    for k in keep:
        fin[k.replace("_list", "")] = (c["metrics"].get("fcf_list") if k == "fcf_list" else f.get(k) or [])[-5:]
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
        "summary": c.get("summary") or "", "status": status, "fails": fails_all, "tags": sorted(set(c.get("tags") or [])),
        "score": score(c["metrics"], mk, spec), "metrics": mt, "fin": fin,
        "checks": [ch for ch in c["checks"]], "insight": insight.numeric(c, spec), "risk": c.get("risk_ev") or {},
        "links": links,
    }


def collect_texts(c, old):
    """4단계 정성 평가에 쓸 사업보고서·10-K 글 (일주일 안에 받은 것은 다시 받지 않음)"""
    o = old.get(c["id"])
    if o and o.get("t", "") > (datetime.now(timezone.utc) - timedelta(days=7)).isoformat():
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
    return {"t": datetime.now(timezone.utc).isoformat(), "src": src, "texts": tx}


def ai_dump(path):
    """예약 작업(Claude)이 docs/discover_ai.json 을 채우도록: 채점이 없거나 30일 지난 회사의 글과 형식"""
    d = load(OUT, {})
    tx = load(TEXTS, {})
    ai = load(AI, {"items": {}})
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    todo = []
    for c in (d.get("passed") or []) + (d.get("near") or [])[:10]:
        cur = (ai.get("items") or {}).get(c["id"])
        if cur and cur.get("t", "") > old and cur.get("story"):
            continue
        todo.append({"id": c["id"], "name": c["name"], "name_kr": c.get("name_kr", ""), "status": c["status"],
                     "prompt": insight.prompt(c, (tx.get(c["id"]) or {}).get("texts")), "source": (tx.get(c["id"]) or {}).get("src")})
    out = {"how": "각 회사의 prompt 를 system 지시대로 읽고 schema 모양 JSON 으로 채점해 docs/discover_ai.json 의 items[id] 에 넣는다 "
                  "(t = 채점 시각 ISO, by = 'scheduled'). story(회사 이야기)도 꼭 채운다. updated 도 고친다. 다른 회사의 기존 채점은 그대로 둔다.",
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
    res = {}
    for mk, fn in (("kr", run_kr), ("us", run_us)):
        if a.market not in ("all", mk):
            continue
        try:
            res[mk] = fn(spec, a.limit, cache)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            ERR.append(f"{mk} 전체 실패: {e}")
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
    passed, near = [], []
    for mk, r in res.items():
        top = sorted(r["passed"], key=lambda c: -score(c["metrics"], mk, spec))
        nr = sorted(r["near"], key=lambda c: -score(c["metrics"], mk, spec))[:25]
        for c in top + nr[:10]:
            if a.no_texts:
                break
            t = safe(lambda: collect_texts(c, texts_old), c, "사업보고서 글")
            if t:
                texts[c["id"]] = t
        passed += [company_out(c, spec, "pass") for c in top]
        near += [company_out(c, spec, "near") for c in nr]
    # 4단계 정성 평가: 키가 있으면 바로, 없으면 예약 작업이 docs/discover_ai.json 을 채움
    ai = load(AI, {"items": {}})
    qcfg = spec.get("qualitative") or {}
    n_ai = 0
    for c in passed + near:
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
        "items": [k for k, *_ in insight.QUAL_ITEMS],
        "qual_items": [{"k": k, "g": g, "n": n, "d": d} for k, g, n, d in insight.QUAL_ITEMS],
        "errors": ERR[:40], "n_errors": len(ERR), "secs": round(time.time() - t0), "diag": {"kr": kr.DIAG},
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    TEXTS.parent.mkdir(parents=True, exist_ok=True)
    TEXTS.write_text(json.dumps({**{k: v for k, v in texts_old.items() if k in {c["id"] for c in passed + near}}, **texts},
                                ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"\n통과 {len(passed)}곳, 아깝게 빠진 곳 {len(near)}곳, 오류 {len(ERR)}건, {out['secs']}초")
    for e in ERR[:15]:
        log("  오류:", e)
    log("한국 재무 자료 출처:", {k: v for k, v in kr.DIAG.items() if k != "samples"})
    for x in kr.DIAG["samples"]:
        log("  응답 예:", x)


if __name__ == "__main__":
    main()
