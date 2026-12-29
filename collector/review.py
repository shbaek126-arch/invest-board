"""🌱 투자검토: 새싹 후보 찾기 -> docs/review.json (data 브랜치)

종목 발굴(discover.py)은 '이미 검증된 우량 회사'를 거르는 그물이라 상장 3년 미만·적자·작은 회사는 처음부터 빠져요.
여기서는 기준이 다른 그물로, 가능성 있는 새 회사를 찾아요.

  후보가 되는 회사 (하나라도 해당)
    🆕 최근 상장: 상장 3년 안 + 매출이 늘고 있음
    🚀 고성장: 최근 1년 매출 +30% 이상, 또는 3년 연평균 +25% 이상
    🔄 흑자 전환: 지난해 영업적자 → 올해 영업흑자
  그다음 공시·시세를 보고
    빼는 회사: 관리종목·상장폐지 심사·감사의견 문제·횡령/배임·잦은 최대주주 변경 (미국: 상장 유지 미달·파산·재무 정정)
    붙이는 표시: 📝 신사업 공시(공급계약·시설투자·지분 투자·사업목적 추가·기술 계약·임상/허가), ⭐ 우량 조건 직전,
                 ⚠ 주의(잦은 CB·증자, 남은 현금 짧음, 3년 연속 적자)
  보이토스 관찰 카드(docs/review_ai.json 의 cards)에 있는 회사는 조건과 상관없이 매주 숫자·공시를 다시 모아요.

  python collector/review.py                  # 한국·미국
  python collector/review.py --market kr
  python collector/review.py --offline        # 인터넷 없이 data/discover_cache.json 만으로 시험
  python collector/review.py --ai-dump FILE   # 예약 작업(보이토스)이 관찰 카드·분야 지도를 고치도록 자료를 모아요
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
import cardcheck  # noqa: E402
import cardswap  # noqa: E402
from screener import common, kr, track, us  # noqa: E402
from screener.common import KST, ROOT, cagr, r1  # noqa: E402
from screener.rules import money  # noqa: E402

D = ROOT / "docs"
OUT = D / "review.json"
AI = D / "review_ai.json"
DISC = D / "discover.json"
CACHE = ROOT / "data" / "discover_cache.json"
SPEC = Path(__file__).resolve().parent / "screen_spec.yaml"
ERR = []
SRC = {}   # 시장별로 이번에 쓴 종목 목록

# 한국 신사업 공시 (DART 공시 제목)
SIG_KR = [
    ("contract", "공급계약", r"단일\s*판매\s*ㆍ?\s*·?\s*공급\s*계약\s*체결"),
    ("facility", "시설투자", r"신규\s*시설\s*투자"),
    ("stake", "지분 투자·인수", r"타법인\s*주식\s*및\s*출자\s*증권\s*(취득|양수)|영업\s*양수\s*결정"),
    ("purpose", "사업목적 추가", r"정관\s*변경.{0,10}사업\s*목적|사업\s*목적\s*(추가|변경)"),
    ("tech", "기술 계약·특허", r"기술\s*(이전|도입|수출|사용)\s*계약|특허권\s*취득"),
    ("bio", "임상·허가", r"임상\s*시험\s*(계획|결과)|품목\s*허가|신약"),
]
# 미국 8-K 항목
SIG_US = {"1.01": ("contract", "중요 계약 체결"), "2.01": ("stake", "인수·자산 취득")}


def load(p, d):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return d


def safe(fn, name, what):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        ERR.append(f"{name} {what}: {str(e)[:160]}")
        return None


def pmap(fn, items, workers=6):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(fn, items))


def iso_now():
    return datetime.now(timezone.utc).isoformat()


# ---------------- 숫자로 보는 성장 ----------------
def growth(f):
    """연간 매출·영업이익으로 성장 지표. f: build_fin 결과"""
    rev, op, ni, ocf = (f.get(k) or [] for k in ("rev", "op", "ni", "ocf"))
    idx = [i for i, v in enumerate(rev) if v is not None]
    if len(idx) < 2:
        return None
    a, b = idx[-2], idx[-1]
    g = {"year": (f.get("years") or [""])[b], "rev": rev[b]}
    g["rev_yoy"] = r1((rev[b] / rev[a] - 1) * 100) if rev[a] and rev[a] > 0 else None
    first = [i for i in idx if i <= b - 3]
    g["rev_cagr3"] = r1(cagr(rev[first[-1]], rev[b], b - first[-1])) if first else None
    opb = op[b] if b < len(op) else None
    opa = op[a] if a < len(op) else None
    g["op"] = opb
    g["opm"] = r1(opb / rev[b] * 100) if opb is not None and rev[b] else None
    g["op_turn"] = opb is not None and opa is not None and opb > 0 and opa <= 0
    g["loss_narrow"] = opb is not None and opa is not None and opb < 0 and opb > opa and (g["rev_yoy"] or 0) > 0
    gp = f.get("gp") or []
    if b < len(gp) and gp[b] is not None and rev[b]:
        g["gpm"] = r1(gp[b] / rev[b] * 100)
    losses = 0
    for v in reversed([x for x in op[:b + 1] if x is not None]):
        if v < 0:
            losses += 1
        else:
            break
    g["loss_years"] = losses
    # 남은 현금: 현금 ÷ 한 해 현금 유출 (적자 회사만)
    cash = (f.get("cash") or [None] * (b + 1))[b] if len(f.get("cash") or []) > b else None
    burn = ocf[b] if b < len(ocf) else None
    if cash is not None and burn is not None and burn < 0:
        g["runway"] = r1(cash / -burn)
    g["cash"] = cash
    return g


def fin_out(f, mk):
    keep = {"years": (f.get("years") or [])[-5:], "unit": "원" if mk == "kr" else "달러"}
    old = us.old_fy(f) if mk == "us" else None
    if old:
        keep["old"] = old
    if f.get("fx"):
        keep["fx"] = f["fx"]
    if f.get("fx_unk"):   # 달러로 못 바꾼 금액은 달러처럼 보이지 않게 비움
        return dict(keep, fx_unk=f.get("cur"), **{k: [None] * len(keep["years"]) for k in ("rev", "op", "ni", "ocf")})
    for k in ("rev", "op", "ni", "ocf"):
        keep[k] = (f.get(k) or [])[-5:]
    return keep


def score(it):
    g = it["g"]
    s = min(max(g.get("rev_yoy") or 0, 0), 100) * 0.35 + min(max(g.get("rev_cagr3") or 0, 0), 80) * 0.35
    s += 14 if g.get("op_turn") else 0
    s += 6 if g.get("loss_narrow") else 0
    s += 6 if (g.get("opm") or -1) >= 10 else 0
    s += 4 if (g.get("gpm") or 0) >= 40 else 0
    s += 8 if it.get("recent") else 0
    s += 3 * min(sum(x["n"] for x in it.get("signals") or []), 4)
    s -= 8 * len(it.get("cautions") or [])
    return round(max(0, min(100, s)))


def badges(it, rv):
    g, b = it["g"], []
    if it.get("recent"):
        b.append("🆕 최근 상장")
    if (g.get("rev_yoy") or 0) >= rv["rev_yoy_min"] or (g.get("rev_cagr3") or 0) >= rv["rev_cagr_min"]:
        b.append("🚀 고성장")
    if g.get("op_turn"):
        b.append("🔄 흑자 전환")
    elif g.get("loss_narrow"):
        b.append("📉 적자 줄어듦")
    if it.get("signals"):
        b.append("📝 신사업 공시")
    if it.get("near"):
        b.append("⭐ 우량 조건 직전")
    return b


def is_candidate(it, rv, mk):
    g = it["g"]
    if not g or (g.get("rev") or 0) < rv[f"{mk}_rev_min"]:
        return False
    if (g.get("rev_yoy") or 0) < -10:
        return False
    fast = (g.get("rev_yoy") or 0) >= rv["rev_yoy_min"] or (g.get("rev_cagr3") or 0) >= rv["rev_cagr_min"]
    return fast or g.get("op_turn") or (it.get("recent") and (g.get("rev_yoy") or 0) >= rv["ipo_rev_yoy_min"])


def ret_1y(rows):
    if not rows or len(rows) < 30:
        return None
    last = rows[-1][1]
    past = rows[-250][1] if len(rows) >= 250 else rows[0][1]
    return r1((last / past - 1) * 100) if past else None


def first_day(rows, days=None):
    """시세가 시작된 날 = 상장한 날. 받아 온 기간(days)의 맨 앞에서 시작하면 그 전부터 상장한 회사라 날짜를 적지 않아요
    (2026-12-29: 오래된 회사가 모두 '2023-06 상장'으로 보이던 것)"""
    if not rows:
        return None
    d = str(rows[0][0])
    d = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d[:8].isdigit() else d[:10]
    if days and d <= (datetime.now(KST) - timedelta(days=days - 20)).strftime("%Y-%m-%d"):
        return None
    return d


# ======================= 한국 =======================
def run_kr(rv, spec, cache, watch, near_ids, offline, limit):
    F = []
    kc = cache.setdefault("kr", {})
    if offline:
        U = [{"id": "kr:" + k, "mk": "kr", "code": k, "name": k, "market": "", "cap": 0, "price": None} for k in kc]
        names = {c["id"]: c for c in load(DISC, {}).get("passed", []) + load(DISC, {}).get("near", [])}
        mk_names = {r[0]: r[1] for r in load(D / "market" / "kr.json", {}).get("rows", []) if len(r) > 1}
        for c in U:
            c["name"] = mk_names.get(c["code"], c["name"])
            n = names.get(c["id"])
            if n:
                c.update(name=n["name"], cap=n.get("cap") or 0, market=n.get("market", ""))
    else:
        U = kr.universe()
    F.append(("상장 종목 전체(KOSPI·KOSDAQ)", len(U)))
    rx = re.compile(spec["universe"]["exclude_names"])
    U = [c for c in U if c["code"].isdigit() and c["code"].endswith("0") and not rx.search(c["name"])
         and not re.search(r"etf|etn|reit", c.get("end_type", ""), re.I)]
    F.append(("스팩·리츠·우선주·ETF 제외", len(U)))
    caps = {c["id"]: c["cap"] for c in U}
    U = [c for c in U if c["cap"] >= rv["kr_cap_min"] or c["id"] in watch or offline]
    U.sort(key=lambda c: -c["cap"])
    if limit:
        U = U[:limit]
    F.append((f"시가총액 {rv['kr_cap_min'] / 1e8:,.0f}억 원 이상", len(U)))
    fresh = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat()

    def core(c):
        hit = kc.get(c["code"])
        if hit and (hit.get("t", "") > fresh or offline or common.out_of_time()) and (hit.get("main") or {}).get("con"):
            main = hit["main"]
        elif offline:
            return c
        else:
            has = lambda m: m and kr.pick(m.get("con") or {}, "매출액", "영업수익")  # noqa: E731
            main = safe(lambda: kr.wr_main(c["code"]), c["name"], "와이즈리포트")
            if not has(main):
                nv = safe(lambda: kr.naver_annual(c["code"]), c["name"], "네이버 실적")
                main = dict(main or {}, con=nv or {}, src="naver" if nv else "")
            if not main.get("con") and ((hit or {}).get("main") or {}).get("con"):
                main = hit["main"]   # 이번에 못 받으면 지난 자료
            else:
                kc[c["code"]] = {"t": iso_now(), "main": main}
        c["main"] = main
        c["sector"] = main.get("fics") or main.get("sector") or ""
        c["summary"] = main.get("summary", "")
        return c

    U = pmap(core, U)
    U = [c for c in U if (c.get("main") or {}).get("con")]
    U = [c for c in U if not kr.FIN_RX.search((c["main"].get("sector") or "") + " " + (c["main"].get("fics") or "")) or c["id"] in watch]
    F.append(("재무 자료 있음(금융업 제외)", len(U)))
    for c in U:
        c["f"] = kr.build_fin(c["main"])
        c["g"] = growth(c["f"])
        c["near"] = c["id"] in near_ids
    U = [c for c in U if c["g"]]
    # 상장 시기: 매출이 조금이라도 느는 회사만 시세 첫날로 확인 (요청 수 줄이기)
    look = [c for c in U if (c["g"].get("rev_yoy") or 0) >= rv["ipo_rev_yoy_min"] or c["id"] in watch]
    if not offline:
        def chart(c):
            rows = safe(lambda: kr.chart(c["code"], 365 * rv["recent_ipo_years"] + 200), c["name"], "시세") or []
            c["rows"] = rows
            c["listed"] = first_day(rows, 365 * rv["recent_ipo_years"] + 200)
            cut = (datetime.now(KST) - timedelta(days=365 * rv["recent_ipo_years"])).strftime("%Y-%m-%d")
            c["recent"] = bool(c["listed"]) and c["listed"] > cut
            c["ret1y"] = ret_1y(rows)
            return c
        pmap(chart, look, 8)
    cand = [c for c in U if is_candidate(c, rv, "kr")]
    F.append(("빠르게 크는 회사·최근 상장·흑자 전환", len(cand)))
    cand.sort(key=lambda c: -score(c))
    deep = cand[:rv["deep_max"]] + [c for c in U if c["id"] in watch and c not in cand[:rv["deep_max"]]]
    if not offline:
        pmap(lambda c: safe(lambda: kr_deep(c, rv, spec), c["name"], "공시"), deep, 2)
    ok = [c for c in deep if not c.get("drop") or c["id"] in watch]  # 관찰 카드 회사는 위험 공시가 있어도 보여 줘요
    F.append(("위험 공시 없음(관리종목·감사의견·횡령·최대주주 변경 등)", len([c for c in ok if c in cand and not c.get("drop") and not c.get("unread")])))
    return F, ok, cand, reasons(U, cand, deep, rv, "kr", caps)


def reasons(U, cand, deep, rv, mk, caps):
    """후보 명단에서 빠진 회사의 이유를 찾는 함수: id -> (이유, 확실한가)"""
    ev, cs, ds = {c["id"]: c for c in U}, {c["id"] for c in cand}, {c["id"] for c in deep}

    def why(i):
        c = ev.get(i)
        if not c:
            cap, lo = caps.get(i) or 0, rv[f"{mk}_cap_min"]
            if 0 < cap < lo:
                return f"시가총액 {money(cap, mk)} (기준 {money(lo, mk)} 이상)", True
            return "이번에 자료를 못 받음", False
        if c.get("drop"):
            return "위험 공시: " + ", ".join(c["drop"]), True
        if i not in cs:
            return not_cand(c, rv, mk), True
        return f"조건은 맞지만 점수({score(c)}점)가 상위 {rv['show_max']}곳 밖" + ("" if i in ds else "(공시까지 볼 순위 밖)"), True
    return why


def not_cand(c, rv, mk):
    """새싹 후보 조건에 안 맞는 이유 한 줄 (is_candidate 와 같은 잣대)"""
    g = c.get("g") or {}
    if not g:
        return "매출 자료 없음"
    if (g.get("rev") or 0) < rv[f"{mk}_rev_min"]:
        return "최근 매출이 기준보다 작음"
    y, a3 = g.get("rev_yoy"), g.get("rev_cagr3")
    f = lambda v: "자료 없음" if v is None else f"{v:+.1f}%"  # noqa: E731
    return f"매출 성장이 기준 아래: 최근 1년 {f(y)}(기준 +{rv['rev_yoy_min']:.0f}%), 3년 연평균 {f(a3)}(기준 +{rv['rev_cagr_min']:.0f}%)"


def kr_deep(c, rv, spec):
    c["unread"] = True   # 끝까지 읽어야 풀려요. 중간에 실패하면 '보류'로 남아요 (2026-12-23)
    res = kr.disclosures(c["code"], c["name"], 3)
    if not res or not res[1]:
        return c
    rows = res[0]
    cls = kr.classify(rows, 3)
    ev, cut3 = cls["ev"], cls["cut3"]
    in3 = lambda k: [e for e in ev[k] if e["d"] >= cut3]  # noqa: E731
    drop = []
    warn = [e for e in in3("warn") if "예고" not in e["t"]]
    if warn:
        drop.append("관리·투자경고 등 지정 이력")
    if ev["delist"]:
        drop.append("상장폐지 실질심사 이력")
    if ev["audit"]:
        drop.append("감사의견 문제 공시")
    if ev["crime"]:
        drop.append("횡령·배임 등 공시")
    if len(in3("owner")) > rv["owner_change_max"]:
        drop.append(f"최대주주 변경 {len(in3('owner'))}회")
    c["drop"] = drop
    cau = list(c.get("cautions") or [])
    if any("예고" in e["t"] for e in in3("warn")):
        cau.append("불성실공시 지정 예고 이력(3년)")
    if len(in3("mezz")) >= rv["mezzanine_warn"]:
        cau.append(f"3년 안 CB·BW·EB 발행 {len(in3('mezz'))}건")
    if len(in3("rights")) >= rv["rights_warn"]:
        cau.append(f"3년 안 유상증자 {len(in3('rights'))}건")
    if (c["g"].get("loss_years") or 0) >= 3:
        cau.append(f"{c['g']['loss_years']}년 연속 영업적자")
    c["cautions"] = cau
    c["risk"] = [dict(e, k=k) for k in ("warn", "delist", "audit", "crime", "owner", "mezz", "rights") for e in (ev[k] if k in ("delist", "audit", "crime") else in3(k))[:2]]
    c["signals"] = signals_kr(rows, rv["signal_months"])
    c["unread"] = False
    return c


def signals_kr(rows, months):
    cut = (datetime.now(KST) - timedelta(days=31 * months)).strftime("%Y-%m-%d")
    out = []
    for k, label, rx in SIG_KR:
        L = []
        for r in rows:
            if r["d"] < cut or re.match(r"\s*\[(기재|첨부|발행조건)?정정\]", r["t"]):
                continue
            base = re.sub(r"^\s*\[[^\]]*\]\s*", "", r["t"])
            if re.search(rx, base):
                L.append({"d": r["d"], "t": r["t"], "u": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcp']}"})
        if L:
            out.append({"k": k, "label": label, "n": len(L), "ev": L[:3]})
    return out


# ======================= 미국 =======================
def run_us(rv, spec, cache, watch, near_ids, offline, limit):
    F = []
    uc = cache.setdefault("us", {})
    src = None
    if offline:
        disc = {c["code"]: c for c in load(DISC, {}).get("passed", []) + load(DISC, {}).get("near", []) if c["mk"] == "us"}
        U = [{"id": f"us:cik{k}", "mk": "us", "code": f"CIK{k}", "name": f"CIK {k}", "market": "", "cap": 0, "cik": int(k)} for k in uc]
        for c in U:
            for d in disc.values():
                if str(d.get("links", [[None, ""]])[1][1]).endswith(f"CIK={c['cik']}&type=10-K"):
                    c.update(id=d["id"], code=d["code"], name=d["name"], name_kr=d.get("name_kr", ""), cap=d.get("cap") or 0, market=d.get("market", ""))
    else:
        common.set_budget(0)
        U, src = us.universe(cache)
        common.set_budget(12)   # 앞의 국내가 시간을 다 써도 미국 자료를 볼 수 있게 따로 셈
        SRC["us"] = src
    F.append(("상장 종목 전체(NYSE·NASDAQ)", len(U)))
    rx = re.compile(spec["universe"]["exclude_names"], re.I)
    U = [c for c in U if not rx.search(c["name"]) and not re.search(r"\b(Trust|Fund|Notes?|Depositary Shares? Each|Rights?)\b", c["name"])]
    F.append(("스팩·리츠·우선주·ETF·워런트 제외", len(U)))
    caps = {c["id"]: c["cap"] for c in U}
    U = [c for c in U if c["cap"] >= rv["us_cap_min"] or c["id"] in watch or offline]
    yr = datetime.now(KST).year
    if src and src["backup"]:   # 업종·상장 시기를 SEC 자료로 채움 (회사 번호가 먼저 있어야 해요)
        info = cache.setdefault("us_sec", {})

        def fill(c):
            c["cik"] = safe(lambda: us.cik_of(c["code"]), c["name"], "CIK")
            return us.fill(c, info) if c["cik"] else c
        U = pmap(fill, U, 4)
    for c in U:
        c["recent"] = bool(c.get("ipoyear")) and yr - c["ipoyear"] < rv["recent_ipo_years"]
        if c.get("ipoyear"):
            c["listed"] = str(c["ipoyear"])
    if not offline:
        seen, out = set(), []
        for c in sorted(U, key=lambda c: -c["cap"]):
            cik = safe(lambda: us.cik_of(c["code"]), c["name"], "CIK")
            if not cik or cik in seen:
                continue
            seen.add(cik)
            c["cik"] = cik
            out.append(c)
        U = out
    # 재무: 종목 발굴이 이미 받은 회사(시가총액 20억 달러 이상)는 그대로, 그보다 작으면 최근 상장(5년 안) 회사만 새로 받아요
    U = [c for c in U if str(c.get("cik")) in uc or c["id"] in watch or (c.get("ipoyear") and yr - c["ipoyear"] <= 5) or c.get("blank")]
    if limit:
        U = U[:limit]
    F.append((f"시가총액 {rv['us_cap_min'] / 1e6:,.0f}M 달러 이상(작은 회사는 5년 안 상장만)", len(U)))
    fresh = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat()

    def core(c):
        hit = uc.get(str(c["cik"]))
        if hit and (us.fin_fresh(hit, fresh) or offline or common.out_of_time() or (c["cap"] >= 2e9 and hit["f"].get("v") == us.FIN_V)):
            c["f"] = hit["f"]
        elif offline:
            return c
        else:
            fx = safe(lambda: us.facts(c["cik"]), c["name"], "SEC 재무")
            if fx:
                c["f"] = us.build_fin(fx)
                uc[str(c["cik"])] = {"t": iso_now(), "f": c["f"]}
            elif hit:
                c["f"] = hit["f"]   # 이번에 못 받으면 지난 자료
            else:
                return c
        c["f"] = us.to_usd(c["f"], cache)
        if not offline:
            us.fix_cap(c, c["f"])
        c["g"] = growth(c["f"])
        if c["g"] and c["f"].get("fx_unk"):
            c["g"].update(rev=None, op=None, cash=None)
        c["near"] = c["id"] in near_ids
        return c

    U = pmap(core, U, 4)
    U = [c for c in U if c.get("g") and (c.get("sector") not in us.FIN_SECTORS or c["id"] in watch)]
    F.append(("재무 자료 있음(SEC XBRL, 금융업 제외)", len(U)))
    cand = [c for c in U if is_candidate(c, rv, "us")]
    F.append(("빠르게 크는 회사·최근 상장·흑자 전환", len(cand)))
    cand.sort(key=lambda c: -score(c))
    deep = cand[:rv["deep_max"]] + [c for c in U if c["id"] in watch and c not in cand[:rv["deep_max"]]]
    if not offline:
        try:
            us.set_ric_map(load(D / "market" / "us.json", {}).get("rows", []))
        except Exception:  # noqa: BLE001
            pass
        kname = {r[1].upper(): r[2] for r in load(D / "market" / "us.json", {}).get("rows", []) if len(r) > 2 and r[1]}
        for c in deep:
            c["name_kr"] = c.get("name_kr") or kname.get(c["code"].upper(), "")
        pmap(lambda c: safe(lambda: us_deep(c, rv), c["name"], "공시·시세"), deep, 4)
    ok = [c for c in deep if not c.get("drop") or c["id"] in watch]
    F.append(("위험 공시 없음(상장 유지 미달·파산·재무 정정 등)", len([c for c in ok if c in cand and not c.get("drop") and not c.get("unread")])))
    return F, ok, cand, reasons(U, cand, deep, rv, "us", caps)


def us_deep(c, rv):
    c["unread"] = True
    rows, ric = us.chart(c["code"], c["market"], 400)
    c["ric"] = ric
    c["ret1y"] = ret_1y(rows)
    sub = us.submissions(c["cik"])
    cls = us.classify(sub, 3)
    ev = cls["ev"]
    # 같은 날 3.01(상장 이전)과 5.01(지배권 변경)이 함께 나오면 지주회사 만들기·본사 이전 같은 회사 구조 바꾸기라 위험으로 안 봐요
    reorg = {e["d"] for e in ev["delist"]} & {e["d"] for e in ev["control"]}
    if reorg:
        ev = dict(ev, delist=[e for e in ev["delist"] if e["d"] not in reorg], control=[e for e in ev["control"] if e["d"] not in reorg])
    drop = []
    if ev["delist"]:
        drop.append("상장 유지 기준 미달 통지")
    if ev["bankrupt"]:
        drop.append("파산·회생 절차")
    if ev["restate"]:
        drop.append("과거 재무제표 정정")
    if ev["control"]:
        drop.append("경영권 변경")
    c["drop"] = drop
    c["risk"] = [dict(e, k=k) for k in ("delist", "bankrupt", "restate", "control") for e in ev[k][:2]]
    cau = list(c.get("cautions") or [])
    if (c["g"].get("loss_years") or 0) >= 3:
        cau.append(f"{c['g']['loss_years']}년 연속 영업적자")
    rw = c["g"].get("runway")
    if rw is not None and rw < rv["runway_warn_years"]:
        cau.append(f"남은 현금이 한 해 유출의 {rw}배뿐")
    iss = (c["f"].get("stock_iss") or [])[-3:]
    if sum(1 for x in iss if x and c["g"].get("rev") and x > 0.1 * c["g"]["rev"]) >= 2:
        cau.append("최근 3년 중 2년 이상 큰 신주 발행")
    c["cautions"] = cau
    if not c.get("summary"):
        c["summary"] = us.profile(c["code"])
    c["sector"] = c.get("industry") or cls.get("sicd") or c.get("sector") or ""
    # 8-K 신사업 신호 (최근 N개월)
    cut = (datetime.now(KST) - timedelta(days=31 * rv["signal_months"])).strftime("%Y-%m-%d")
    rec = cls["rec"]
    sig = {}
    for form, day, acc, doc, items in zip(rec.get("form", []), rec.get("filingDate", []), rec.get("accessionNumber", []),
                                          rec.get("primaryDocument", []), rec.get("items", [""] * len(rec.get("form", [])))):
        if day < cut or not form.startswith("8-K"):
            continue
        for it in (x.strip() for x in (items or "").split(",")):
            if it in SIG_US:
                k, label = SIG_US[it]
                s = sig.setdefault(k, {"k": k, "label": label, "n": 0, "ev": []})
                s["n"] += 1
                if len(s["ev"]) < 3:
                    s["ev"].append({"d": day, "t": f"8-K {it} {label}",
                                    "u": f"https://www.sec.gov/Archives/edgar/data/{cls['cik']}/{acc.replace('-', '')}/{doc}"})
    c["signals"] = list(sig.values())
    c["unread"] = bool(c.get("blank"))   # 업종·상장 시기를 못 채운 곳도 보류
    return c


def recent(c):
    """최근 분기와 올해 누적 실적(cardcheck.facts 모양). 후보 점수는 연간 실적으로만 매겨서, 자동 교체 전에 따로 봐요 (2026-12-23)"""
    if c["mk"] == "kr":
        p = {"mk": "kr", "fin_q": kr.fin_rows(kr.naver_annual(c["code"], "quarter")), "fin_y": kr.fin_rows(kr.naver_annual(c["code"]))}
    else:
        import company  # noqa: PLC0415  (무거워서 미국 후보가 있을 때만)
        fx = us.facts(c["cik"])
        ry, oy = company.us_series(fx, "rev"), company.us_series(fx, "op")
        p = {"mk": "us", "fin_q": company.us_quarters(fx),
             "fin_y": [[d[:7].replace("-", "."), round(ry[d] / 1e6, 1), None if oy.get(d) is None else round(oy[d] / 1e6, 1)] for d in sorted(ry)]}
    f = cardcheck.facts(p)
    if not f:
        return None
    return dict(f, as_of_timestamp=iso_now(), source_tier="aggregator_api" if c["mk"] == "kr" else "primary_filing",
                source_url=f"https://m.stock.naver.com/domestic/stock/{c['code']}/finance/quarter" if c["mk"] == "kr"
                else f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c['cik']:010d}.json")


# ======================= 마무리 =======================
def links(c):
    if c["mk"] == "kr":
        return [("네이버 증권", f"https://m.stock.naver.com/domestic/stock/{c['code']}/total"),
                ("DART 전자공시", f"https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm={c['name']}")]
    return [("네이버 해외주식", f"https://m.stock.naver.com/worldstock/stock/{c.get('ric') or c['code'] + '.O'}/total"),
            ("SEC 공시(EDGAR)", f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={c.get('cik')}&type=10-K"),
            ("나스닥 기업 정보", f"https://www.nasdaq.com/market-activity/stocks/{c['code'].lower()}")]


def item_out(c, rv):
    g = {k: v for k, v in (c.get("g") or {}).items()}
    return {"id": c["id"], "mk": c["mk"], "code": c["code"], "name": c["name"], "name_kr": c.get("name_kr", ""),
            "market": c.get("market", ""), "sector": (c.get("sector") or "")[:60], "cap": c.get("cap"), "price": c.get("price"),
            "listed": c.get("listed"), "recent": bool(c.get("recent")), "ret1y": c.get("ret1y"),
            "summary": (c.get("summary") or "")[:600], "g": g, "fin": fin_out(c.get("f") or {}, c["mk"]),
            "signals": c.get("signals") or [], "cautions": c.get("cautions") or [], "risk": c.get("risk") or [],
            "drop": c.get("drop") or [], "unread": bool(c.get("unread")), **({"blank": True} if c.get("blank") else {}),
            "cand": is_candidate(c, rv, c["mk"]), "not_cand": None if is_candidate(c, rv, c["mk"]) else not_cand(c, rv, c["mk"]),
            "badges": badges(c, rv), "score": score(c), "links": links(c), **({"q": c["recent_q"]} if c.get("recent_q") else {})}


def ai_dump(path):
    d = load(OUT, {})
    ai = load(AI, {"themes": [], "cards": {}})
    items = {x["id"]: x for x in d.get("items", []) + d.get("watch", [])}
    cards = ai.get("cards") or {}
    carded = []
    # 올해 분기 실적(회사 프로필)과 카드가 어긋난 곳 (2026-12-22: 연간 실적만 보다가 '아직 적자' 같은 옛말이 남았음)
    cf = cardcheck.build()["items"]
    prof = {f"{x['mk']}:{x['code']}": x for x in cardcheck.load("profile.json").get("items") or []}
    for cid, card in cards.items():
        it = items.get(cid)
        new_sig = [e for s in (it or {}).get("signals", []) for e in s["ev"] if e["d"] > (card.get("t") or "")[:10]]
        carded.append({"id": cid, "card": card, "data": it, "new_disclosures": new_sig,
                       "quarter": cf.get(cid), "profile_events": (prof.get(cid) or {}).get("events", [])[:10]})
    past = ai.get("past") or {}
    # 사용자가 보드에서 '＋ 지켜볼 회사 추가'를 누른 회사 (review_req.py, 2026-12-16)
    requested = [{**r, "data": items.get(r["id"])} for r in ai.get("requests") or [] if r.get("id") not in cards]
    fresh = [x for x in d.get("items", []) if x["id"] not in cards and x["id"] not in past][:30]
    themes_old = (ai.get("themes_t") or "") < (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
    out = {
        "how": ("docs/review_ai.json 을 고친다. (1) cards 의 각 회사: data(이번 주 숫자·공시)와 new_disclosures 를 보고 now(지금 상황 1~2문장), "
                "buy_if·quit_if 의 각 조건 met(true/false/null)와 note, status(관찰/검토/투자 가능/보류)를 고치고, 달라진 점이 있으면 log 맨 앞에 "
                "{d: 오늘 날짜, note: 한 문장} 을 넣는다(최대 12개 유지). 상태는 조건이 실제로 확인될 때만 바꾼다. by='scheduled', t=지금. "
                "새 공시가 없는 카드도 빠짐없이 다시 본다. quarter 는 가장 최근 분기 실적과 올해 누적(회사 프로필)이고, quarter.conflicts 는 카드 글과 어긋난 곳이다. "
                "now 와 실적 조건의 note 에는 quarter.q_name(예: 2026년 3분기)의 숫자를 꼭 적는다. 한 분기만 해당하고 누적은 아니면 met=null 로 두고 그 사실을 note 에 적는다. '한 해 더' 조건은 연간 실적이 나오기 전에는 null 이다. "
                "다 쓴 뒤 python collector/cardcheck.py --check 가 통과해야 한다. "
                "(1-1) requested 는 사용자가 보드에서 직접 '지켜보자'고 고른 회사다. 하나도 빠짐없이 새 카드(status '관찰', log 맨 앞 '보드에서 요청해 관찰 카드 시작')를 만들고 "
                "requests 목록에서 그 회사를 지운다. data 가 없으면(새싹 후보 자료가 없는 회사) 공개 자료로 확인한 숫자만 쓰고 나머지는 '확인 필요'로 둔다. theme 은 맞는 분야가 없으면 가장 가까운 분야 id 를 쓴다. "
                "그런 카드에는 pin=true 도 넣는다(사용자가 고른 회사라 자동 교체에서 빠진다). "
                "past(뺀 카드)는 손으로 고치지 않고, 그 회사로 새 카드를 다시 만들지 않는다(아래 교체 계획의 options 에 나온 회사만 예외). "
                "(1-2) 관찰 카드 자동 교체(2026-12-23 사용자 요청): (1)을 저장한 뒤 `python collector/cardswap.py --plan /tmp/swap.json` 을 돌린다. swaps 가 있으면 "
                "각 항목의 options 가운데 분야 지도와 맞고 근거가 뚜렷한 한 곳을 골라 새 카드(status '관찰')를 만들고, swap 파일의 그 항목에 in=회사 id, in_why=왜 이 회사로 바꿨는지 숫자를 넣은 1~2문장(~요 말투)을 적은 뒤 "
                "`python collector/cardswap.py --apply /tmp/swap.json` 을 돌린다(빼기·기록은 이 스크립트가 한다. 카드를 손으로 past 에 옮기지 않는다). 맞는 회사가 없으면 in 을 비워 두면 그 카드는 그대로 남는다. "
                "(2) candidates(이번 주 새싹 후보) 중 분야 지도와 맞고 근거가 뚜렷한 회사를 골라 새 카드(status '관찰')를 만든다. 교체로 들어온 곳까지 합쳐 이번 주 새 카드는 많아야 3곳이다. 카드는 모두 25곳을 넘기지 않는다(사용자 요청 카드와 hid 에 있는 회사는 이 한도와 상관없이 만들고 세지 않는다). "
                "others·others_at·hid 는 아이디마다 다른 목록을 맞추는 칸이라 고치거나 지우지 않는다. hid 의 회사도 카드는 똑같이 매주 다시 쓴다. "
                "(3) themes_due 가 true 면 themes(유망 분야 지도)를 다시 살펴 고치고 themes_t 를 지금으로 바꾼다. updated 도 고친다. "
                "숫자는 data 에 있는 것만 쓰고, 모르는 것은 '확인 필요'라고 쓴다. "
                "매출·영업이익·주가가 크게 바뀌었으면 now 에 '무엇이 얼마나'와 '왜'(공시·실적 발표에 적힌 사실: 어떤 제품·고객·원가·일회성 요인)를 함께 쓰고, 이유를 확인 못 하면 '이유는 확인 필요'라고 밝힌다. 매수·매도 지시는 하지 않는다."),
        "schema": {"card": CARD_SCHEMA, "theme": THEME_SCHEMA},
        "hid": sorted(ai.get("hid") or {}),
        "themes_due": themes_old, "themes": ai.get("themes") or [],
        "cards": carded, "requested": requested, "candidates": fresh,
    }
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"관찰 카드 {len(carded)}곳, 보드 요청 {len(requested)}곳, 새싹 후보 {len(fresh)}곳 -> {path}")


COND = {"type": "object", "required": ["t", "met", "note"], "properties": {
    "t": {"type": "string", "description": "확인할 조건 한 문장 (예: 영업이익 2개 분기 연속 흑자)"},
    "met": {"type": ["boolean", "null"], "description": "true 확인됨 / false 아직 / null 알 수 없음"},
    "note": {"type": "string", "description": "지금 어디까지 왔는지 한 문장"}}}
CARD_SCHEMA = {"type": "object", "required": ["name", "mk", "theme", "status", "why", "now", "buy_if", "quit_if", "log", "t", "by"], "properties": {
    "name": {"type": "string"}, "mk": {"enum": ["kr", "us"]}, "code": {"type": "string"},
    "theme": {"type": "string", "description": "themes 의 id"},
    "status": {"enum": ["관찰", "검토", "투자 가능", "보류"]},
    "why": {"type": "string", "description": "왜 가능성이 있나 2~3문장 (~요 말투)"},
    "now": {"type": "string", "description": "지금 상황 1~2문장"},
    "buy_if": {"type": "array", "items": COND, "description": "무엇이 확인되면 투자할 만한가 (2~4개)"},
    "quit_if": {"type": "array", "items": COND, "description": "무엇이 생기면 포기하나 (2~4개)"},
    "log": {"type": "array", "items": {"type": "object", "properties": {"d": {"type": "string"}, "note": {"type": "string"}}}},
    "pin": {"type": "boolean", "description": "사용자가 직접 고른 회사면 true"},
    "t": {"type": "string"}, "by": {"type": "string"}}}
THEME_SCHEMA = {"type": "object", "required": ["id", "name", "stage", "why", "outlook", "risks", "watch", "companies"], "properties": {
    "id": {"type": "string"}, "name": {"type": "string"}, "icon": {"type": "string"},
    "stage": {"enum": ["싹트는 중", "커지는 중", "자리 잡음"]},
    "why": {"type": "string", "description": "왜 커지는 분야인가"}, "outlook": {"type": "string"},
    "risks": {"type": "string"}, "watch": {"type": "string", "description": "이 분야에서 지켜볼 신호"},
    "companies": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string", "description": "kr:종목코드 또는 us:티커"}, "name": {"type": "string"},
        "role": {"enum": ["대장", "새싹"]}, "note": {"type": "string"}}}}}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", default="all", choices=["all", "kr", "us"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--ai-dump", metavar="FILE")
    a = ap.parse_args()
    if a.ai_dump:
        return ai_dump(a.ai_dump)
    spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
    rv = spec["review"]
    # 시간 제한 15분: 넘으면 새 요청 없이 이미 받은 자료로 마무리 (2026-12-13 일요일 실행이 2시간 넘게 돌다 취소돼서)
    common.set_budget(15)
    cache = load(CACHE, {})
    ai = load(AI, {"cards": {}})
    watch = set((ai.get("cards") or {}).keys()) | {r["id"] for r in ai.get("requests") or [] if r.get("id")}
    disc = load(DISC, {})
    near_ids = {c["id"] for c in disc.get("near", []) if any(re.search(r"상장|적자|ROE|ROIC|이익률|잉여현금|현금흐름|주주 환원|배당|자사주", f) for f in c.get("fails", []))}
    old = load(OUT, {})
    t0 = time.time()
    res, bad = {}, {}
    now = datetime.now(timezone.utc)
    if not old.get("base"):
        seed = track.first(OUT.name, "items")
        if seed:
            old["base"], old["updated"] = seed
    base = old.get("base") or track.names(old.get("items", []))
    for mk, fn in (("kr", run_kr), ("us", run_us)):
        if a.market not in ("all", mk):
            continue
        try:
            res[mk] = fn(rv, spec, cache, watch, near_ids, a.offline, a.limit)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            ERR.append(f"{mk} 전체 실패: {e}")
            bad[mk] = "종목 목록이나 재무 자료를 받지 못했어요"
    items, wl, hold, changes = [], [], [], []
    markets = dict(old.get("markets") or {})
    for mk in bad:
        markets[mk] = track.state(old, mk, False, now, reason=bad[mk])
    for mk, (F, ok, cand, why) in res.items():
        print(f"\n===== {'한국' if mk == 'kr' else '미국'} 새싹 후보 =====")
        for label, n in F:
            print(f"  {n:>6,}곳  {label}")
        cset = {id(c) for c in cand}
        pool = sorted([c for c in ok if id(c) in cset and not c.get("drop")], key=lambda c: -score(c))
        got = [c for c in pool if not c.get("unread")][:rv["show_max"]]
        hd = [c for c in pool if c.get("unread")][:rv["show_max"]]   # 공시를 못 읽은 곳은 후보가 아니라 보류
        if not a.offline:   # 관찰 카드로 들어올 수 있는 앞쪽 후보만 최근 분기를 확인
            def quarter(c):
                c["recent_q"] = safe(lambda: recent(c), c["name"], "최근 분기 실적")
            pmap(quarter, [c for c in got if c["id"] not in watch][:cardswap.LOOK], 4)
        items += [item_out(c, rv) for c in got]
        hold += [item_out(c, rv) for c in hd]
        markets[mk] = track.state(old, mk, True, now, held=len(hd), src=SRC.get(mk), blank=sum(bool(c.get("blank")) for c in hd))
        if not a.limit and not a.offline:
            rows, base[mk] = track.diff(mk, base.get(mk) or {}, {c["id"]: c.get("name_kr") or c["name"] for c in got}, {c["id"] for c in ok if c.get("unread")},
                                        lambda i, by={c["id"]: c for c in got}: " · ".join(badges(by[i], rv)) + f" (점수 {score(by[i])})", why, now)
            changes += rows
        shown = {c["id"] for c in got}
        wl += [item_out(c, rv) for c in ok if c["id"] in watch and c["id"] not in shown]
    items.sort(key=lambda x: (x["mk"], -x["score"]))
    wl += [x for x in old.get("watch", []) if x["mk"] not in res]
    items += [x for x in old.get("items", []) if x["mk"] not in res]
    weak = cardswap.weak(old.get("weak") or {}, {x["id"]: x for x in items + wl if x["mk"] in res}, watch, now)
    out = {
        "updated": iso_now(),
        "funnel": {**{m: v for m, v in (old.get("funnel") or {}).items() if m not in res}, **{mk: r[0] for mk, r in res.items()}},
        "items": items,
        "watch": wl, "hold": hold + [x for x in old.get("hold", []) if x["mk"] not in res],
        "markets": markets, "base": base, "changes": (changes + (old.get("changes") or []))[:track.KEEP], "weak": weak,
        "retry": track.retry(old, track.incomplete(markets), now),
        "rules": rule_lines(rv),
        "errors": ERR[:30], "n_errors": len(ERR), "secs": round(time.time() - t0),
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if not a.offline:
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"\n새싹 후보 {len(items)}곳, 공시를 못 읽어 보류 {len(hold)}곳, 관찰 카드 회사 {len(wl)}곳, 오류 {len(ERR)}건, {out['secs']}초")
    for e in ERR[:15]:
        print("  오류:", e)


def rule_lines(rv):
    return [
        f"시가총액: 한국 {rv['kr_cap_min'] / 1e8:,.0f}억 원 이상, 미국 {rv['us_cap_min'] / 1e6:,.0f}백만 달러 이상 (미국은 20억 달러 아래면 5년 안 상장 회사만)",
        f"매출: 한국 {rv['kr_rev_min'] / 1e8:,.0f}억 원, 미국 {rv['us_rev_min'] / 1e6:,.0f}백만 달러 이상이고 1년 새 10% 넘게 줄지 않은 회사",
        f"후보: 최근 1년 매출 +{rv['rev_yoy_min']:.0f}% 이상 또는 3년 연평균 +{rv['rev_cagr_min']:.0f}% 이상, 또는 영업흑자 전환, "
        f"또는 상장 {rv['recent_ipo_years']}년 안 + 매출 +{rv['ipo_rev_yoy_min']:.0f}% 이상 (적자여도 괜찮아요)",
        f"빼는 회사: 관리종목·투자경고 지정, 상장폐지 심사, 감사의견 문제, 횡령·배임, 3년 안 최대주주 변경 {rv['owner_change_max'] + 1}회 이상 "
        "(미국: 상장 유지 미달 통지, 파산, 재무제표 정정, 경영권 변경)",
        f"주의 표시: 3년 안 CB·BW·EB {rv['mezzanine_warn']}건 이상, 유상증자 {rv['rights_warn']}건 이상, 3년 연속 적자, "
        f"남은 현금이 한 해 유출의 {rv['runway_warn_years']}배 미만",
        f"신사업 공시: 최근 {rv['signal_months']}개월 공급계약·시설투자·지분 투자·사업목적 추가·기술 계약·임상/허가 (미국은 8-K 중요 계약·인수)",
        "금융업(은행·증권·보험 등)은 매출 성장의 뜻이 달라서 빼요",
    ]


if __name__ == "__main__":
    main()
