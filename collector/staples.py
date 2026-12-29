"""🛒 필수 소비재 (2026-12-29 사용자 요청) — AI·열쇠 없음

업체 명단·회사 발표 풀이는 docs/data/staples_firms.json, 기관 리포트 이력은 docs/data/staples_reports.json(둘 다 main 에 직접 커밋)이고,
여기서는 시세·매출·영업이익·PER 만 받아 docs/staples.json(data 브랜치)에 적어요(indicators.yml).
  python collector/staples.py                     받아서 저장
  python collector/staples.py --check             두 파일 점검(게이트)
  python collector/staples.py --add-report 파일   새 기관 리포트를 맨 뒤에 더함. 앞 줄은 고치지 않고 달라진 점을 계산해요

기관의 목표가·투자의견은 외부 의견이라 숫자를 적지 않고 판정에도 쓰지 않아요. 못 받은 값은 추정하지 않고 비워요.
"""
import json
import re
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from commodities import back, fin_rows, fnum, head, load, src

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
FIRMS, REPORTS, OUT = DOCS / "data" / "staples_firms.json", DOCS / "data" / "staples_reports.json", DOCS / "staples.json"
KST = timezone(timedelta(hours=9))
KEY, TAG = "staples", "필수소비재"
SECTORS = ("home", "drink", "food", "store", "beauty")
METRICS = ("sales", "org", "vol", "price", "gpm", "eps")
CORE = METRICS[1:]                  # 회사 발표에서 읽어야 하는 다섯 칸. 모두 있으면 '연동 완료'
FIRM_HOURS = 20
SMALL, MARGIN, NEAR = 0.3, 0.5, 0.10   # 이익률 변화 0.3%포인트부터 소폭 관찰, 0.5%포인트부터 회복·눌림 / PER 가운데값의 ±10% 안은 비슷함
GROWTH = ("물량이 이끔", "값이 이끔", "둘 다 약함", "나눠 보기 전")
PROFIT = ("이익률 회복", "이익률 비슷", "이익률 눌림", "이익률 확인 전", "이익률 소폭 관찰", "구조변화 포함")
# 출하량을 어떻게 잰 숫자인지. 판매량만 / 제품 구성 효과가 섞임 / 회사가 낸 상자 수로 보이토스가 계산 / 확인 전
VOL_BASIS = ("vol_pure", "vol_mix", "cases_proxy", "unknown")
KR_TODO, KR_PART, KR_DONE = "미확인(공시 대조 필요)", "일부 확인", "대조 끝"
NO_REASON = "사유 미확인"
VALUE = ("가운데보다 높음", "가운데와 비슷", "가운데보다 낮음", "PER 확인 전")
REPORT_NEED = ("source_org", "series", "report_title", "published_at", "summary_facts", "external_refs_only", "firms")
ADVICE_NO = re.compile(r"목표\s*(?:주)?가[^가-힣]{0,8}\d|\d[\d,.]*\s*(?:달러|원)[^.]{0,10}목표|price target|(?:매수|매도|비중\s*(?:확대|축소))(?!\s*의견과)", re.I)


# ── 판정(상태 표시) ─────────────────────────────────────
def growth_of(off):
    m = (off or {}).get("m") or {}
    v, p = (m.get("vol") or {}).get("v"), (m.get("price") or {}).get("v")
    if v is None or p is None:
        return GROWTH[3]
    return GROWTH[2] if v <= 0 and p <= 0 else GROWTH[0] if v >= p else GROWTH[1]


def vol_basis_of(off):
    v = ((off or {}).get("m") or {}).get("vol") or {}
    return v.get("basis", "unknown") if v.get("v") is not None else "unknown"


def yoy(rows):
    """마지막 분기와 1년 전 같은 분기. 결산 달이 하루이틀 밀리는 회사가 있어 한 달까지 봐줘요."""
    if not rows:
        return None, None
    n = lambda t: int(t[:4]) * 12 + int(t[5:7])  # noqa: E731
    q = rows[-1]
    return q, next((r for r in rows[:-1] if abs(n(q[0]) - 12 - n(r[0])) <= 1), None)


def profit_of(off, fin):
    """회사 발표의 매출총이익률 변화가 먼저, 없으면 영업이익률 변화. (이름, 무엇으로 쟀는지, 변화 %포인트)
    인수·매각·사업 정리가 매출총이익률에 닿았다고 확인된 분기는 오르든 내리든 회복·눌림으로 부르지 않아요."""
    c = (((off or {}).get("m") or {}).get("gpm") or {}).get("chg")
    by = "매출총이익률"
    if c is None:
        q, p = yoy((fin or {}).get("q"))
        if not (q and p and q[1] and p[1] and q[2] is not None and p[2] is not None):
            return PROFIT[3], None, None
        c, by = round((q[2] / q[1] - p[2] / p[1]) * 100, 1), "영업이익률" if fin.get("cur") == "억원" else "EBIT 이익률"
    if abs(c) < SMALL:
        return PROFIT[1], by, c
    if by == "매출총이익률" and off.get("mna_or_mix_shift") is True:
        return PROFIT[5], by, c
    return PROFIT[4 if abs(c) < MARGIN else 0 if c > 0 else 2], by, c


def value_of(per, mid):
    if not per or not mid:
        return VALUE[3]
    r = per / mid - 1
    return VALUE[0 if r > NEAR else 2 if r < -NEAR else 1]


def link_of(off):
    m = (off or {}).get("m") or {}
    n = sum((m.get(k) or {}).get("v") is not None for k in CORE)
    return "full" if n == len(CORE) else "part" if n else "none"


# ── 받기 ─────────────────────────────────────────────
def us_rows(j, last):
    """미국 재무 응답. 영업이익 대신 EBIT(이자와 세금을 빼기 전 이익)를 써요."""
    f = j.get("financeInfo") or j
    rows = [{**r, "title": "영업이익" if r["title"] == "EBIT" else r["title"]} for r in f.get("rowList") or [] if r["title"] != "영업이익"]
    k6 = lambda k: str(k).replace(".", "")[:6]  # noqa: E731  (2026.09.30 → 202609)
    return fin_rows({"financeInfo": {"trTitleList": [{**t, "key": k6(t["key"])} for t in f.get("trTitleList") or []],
                                     "rowList": [{**r, "columns": {k6(k): v for k, v in (r.get("columns") or {}).items()}} for r in rows]}}, last)


def firm_of(k, meta, now, get_json, chart):
    mk, code = k.split(":")
    kr = mk == "kr"
    out = {"cur": "억원" if kr else "백만달러"}
    base = f"https://m.stock.naver.com/api/stock/{code}/finance/" if kr else f"https://api.stock.naver.com/stock/{meta['nv']}/finance/"
    rows = fin_rows if kr else us_rows
    y, q = rows(get_json(base + "annual"), 3), rows(get_json(base + "quarter"), 6)
    out["y"] = [r[:3] for i, r in enumerate(y) if not any(o[1:3] == r[1:3] for o in y[i + 1:])][-2:]   # 두 해가 똑같이 적혀 오면 앞 해는 믿지 않아요
    out["q"] = [r[:3] for r in q]
    if not out["q"]:
        raise RuntimeError("실적 없음")
    try:
        if kr:
            t = {x.get("code"): x.get("value") for x in get_json(f"https://m.stock.naver.com/api/stock/{code}/integration").get("totalInfos") or []}
            v, kind = fnum(str(t.get("cnsPer")).replace("배", "")), "fwd"
        else:
            t = {x.get("code"): x.get("value") for x in get_json(f"https://api.stock.naver.com/stock/{meta['nv']}/basic").get("stockItemTotalInfos") or []}
            v, kind = fnum(str(t.get("per")).replace("배", "")), "ttm"
        out["per"] = {"v": v if v and v > 0 else None, "kind": kind}
    except Exception:  # noqa: BLE001  (PER 을 못 받아도 실적은 보여요)
        out["per"] = {"v": None, "kind": "fwd" if kr else "ttm"}
    page = f"https://m.stock.naver.com/domestic/stock/{code}/total" if kr else f"https://m.stock.naver.com/worldstock/stock/{meta['nv']}/total"
    out["per"].update(src(now.isoformat(timespec="seconds"), 72, "ESTIMATE" if kr else "aggregator_api", page, out["per"]["v"] is not None))
    if kr:
        out["per"]["resolved"] = False     # 증권사 추정 이익으로 셈한 값이라 확정된 숫자가 아니에요
    p = [r for r in chart(k, meta) if r[0] < now.date().isoformat()]
    if p:
        b = back(p, p[-1][0], 91, 10)
        out.update(px=p[-1][1], px_d=p[-1][0], m3=round((p[-1][1] / b[1] - 1) * 100, 1) if b else None)
    y4, m = map(int, out["q"][-1][0].split("."))
    end = (date(y4 + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat()
    fin = page.replace("/total", "/finance/quarter")
    return {**out, "at": now.isoformat(timespec="seconds"), **src(end + "T00:00:00+09:00", 24 * 175, "aggregator_api", fin)}


def _ts(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def build(F, old, now, get_json, chart):
    prev = (old or {}).get("firms") or {}

    def one(k):
        o = prev.get(k)
        if o and _ts(o.get("at")) and now - _ts(o["at"]) < timedelta(hours=FIRM_HOURS):
            return o, None
        try:
            return firm_of(k, F["firms"][k], now, get_json, chart), None
        except Exception as ex:  # noqa: BLE001  (지난 값과 지난 날짜를 그대로 둬요)
            return o, f"{type(ex).__name__}"
    with ThreadPoolExecutor(4) as pool:
        got = dict(zip(F["firms"], pool.map(one, F["firms"])))
    firms = {k: dict(v[0]) for k, v in got.items() if v[0]}
    mid = {}
    for mk in ("us", "kr"):
        L = [x["per"]["v"] for k, x in firms.items() if k.startswith(mk) and x["per"]["v"]]
        mid[mk] = {"v": round(statistics.median(L), 1) if len(L) >= 5 else None, "n": len(L), "kind": "fwd" if mk == "kr" else "ttm"}
    for k, meta in F["firms"].items():
        x = firms.get(k)
        p, by, c = profit_of(meta["off"], x)
        t = {"growth": growth_of(meta["off"]), "vol_basis": vol_basis_of(meta["off"]), "mna_or_mix_shift": (meta["off"] or {}).get("mna_or_mix_shift"), "profit": p, "profit_by": by, "profit_chg": c, "value": value_of(x and x["per"]["v"], mid[k[:2]]["v"])}
        if x:
            x["tag"] = t
    n = {s: sum(link_of(m["off"]) == s for m in F["firms"].values()) for s in ("full", "part", "none")}
    return {"updated": now.isoformat(timespec="seconds"), "key": KEY, "firms": firms, "mid": mid, "link": n,
            "missing": sorted(k for k, v in got.items() if v[1])}


# ── 기관 리포트 ─────────────────────────────────────────
def diff_report(prev, new):
    """앞 발행과 달라진 점. 처음이면 None. 빠졌다는 것은 이번 명단에 이름이 없다는 뜻이고 기관이 까닭을 밝혔다는 뜻이 아니에요."""
    if not prev:
        return None
    a, b = prev["firms"], new["firms"]
    fa, fb = prev["summary_facts"], new["summary_facts"]
    why = (new.get("reasons") or {}) if new.get("original_read") is True else {}     # 까닭은 원문을 연 때만 적을 수 있어요
    return {"prev": prev["revision_id"], "added": [x for x in b if x not in a], "removed": [x for x in a if x not in b], "same": sum(x in a for x in b),
            "reason": {k: why.get(k) or NO_REASON for k in ("added", "removed")},
            "facts_added": [x for x in fb if x not in fa], "facts_removed": [x for x in fa if x not in fb]}


def last_of(R, x):
    return next((r for r in reversed(R["reports"]) if (r["source_org"], r["series"]) == (x["source_org"], x["series"])), None)


def add_report(R, x, now):
    """새 발행을 맨 뒤에 더한 새 목록을 돌려줘요. 앞 줄은 건드리지 않아요. 같은 내용을 다시 넣거나 앞선 날짜면 거절해요."""
    miss = [k for k in REPORT_NEED if not x.get(k)]
    if miss:
        raise ValueError("빠진 칸: " + ", ".join(miss))
    p = last_of(R, x)
    if p and all(p[k] == x[k] for k in ("firms", "summary_facts", "published_at")):
        raise ValueError("앞 발행과 내용이 같아요")
    if p and x["published_at"] < p["published_at"]:
        raise ValueError("앞 발행보다 이른 날짜예요")
    if len(set(x["firms"])) != len(x["firms"]):
        raise ValueError("같은 회사가 두 번 들어 있어요")
    n = 1 + sum((r["source_org"], r["series"]) == (x["source_org"], x["series"]) for r in R["reports"])
    seen = x.get("original_read") is True
    new = {"names": {}, "published_basis": "보도일", **{k: v for k, v in x.items() if k not in ("diff_from_prev", "revision_id")},
           "revision_id": f"{re.sub(r'[^a-z0-9]+', '-', x['source_org'].lower()).strip('-') or 'org'}-{KEY}-{x['published_at']}-r{n}", "original_read": seen, "added_at": now.isoformat(timespec="seconds"),
           "as_of_timestamp": x["published_at"] + "T00:00:00+09:00", "max_age_hours": 24 * 120, "source_tier": "institution_report" if seen else "media_summary",
           "source_url": x["external_refs_only"]["refs"][0]["url"], "resolved": seen}
    new["diff_from_prev"] = diff_report(p, new)
    out = {**R, "reports": [*R["reports"], new]}
    bad = check_reports(out, R)
    if bad:
        raise ValueError(" / ".join(bad))
    return out


# ── 점검 ─────────────────────────────────────────────
def _strs(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            if k not in ("source_url", "url", "title", "about"):
                yield from _strs(v)


FOUR = ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")


def words(x, who):
    import boardcheck  # noqa: PLC0415
    out = []
    for t in _strs(x):
        m = boardcheck.DIRECT.search(t) or ADVICE_NO.search(t)
        if m:
            out.append(f"{who}: 권유나 목표가로 읽히는 말 '{m[0]}'")
    return out


WORLD_BASIS = ("vol_pure", "vol_mix", "unknown")


def check_world(W):
    """🌐 세계 흐름(2026-12-29 사용자 요청): 숫자마다 출처, 판매량과 가격을 더하면 성장률, 네 가지 풀이가 있어야 해요"""
    if not W:
        return ["세계 흐름(world)이 없어요"]
    out, x = [], W.get("insight") or {}
    if not all(W.get(k) for k in ("checked", "max_age_hours", "period", "take", "regions", "firms", "costs", "more", "next", "gap")):
        out.append("세계 흐름: 빈 칸이 있어요")
    if not all(x.get(k) for k in ("mean", "so", "judge")) or len(x.get("flow") or []) < 2:
        out.append("세계 흐름: 뜻·읽기·흐름·판단 가운데 빈 칸이 있어요")
    for r in (*W["firms"], W["costs"], *W["more"]):
        if any(not r.get(k) for k in FOUR) or not r.get("source_name"):
            out.append(f"세계 흐름 {r.get('name') or r.get('t', '원료값')[:20]}: 출처 네 칸이나 이름이 비었어요")
    for f in W["firms"]:
        v, p = f["vol"], f["price"]
        if f["vol_basis"] not in WORLD_BASIS or (v is None) != bool(f.get("pend")) or (f["vol_basis"] == "unknown") != (v is None):
            out.append(f"세계 흐름 {f['name']}: 판매량과 재는 법이 어긋나요")
        if v is not None and p is not None and abs(v + p - f["org"]) > 0.25:
            out.append(f"세계 흐름 {f['name']}: 판매량과 가격을 더한 값이 성장률과 달라요")
    for r in W["regions"]:
        if not r.get("read") or not r.get("firms"):
            out.append(f"세계 흐름 {r['name']}: 회사나 읽는 법이 없어요")
        if any(q["vol"] is None and not q["note"] for q in r["firms"]):
            out.append(f"세계 흐름 {r['name']}: 숫자가 없는 까닭이 없어요")
    if any(m["kind"] not in ("사실", "전망") or (m["kind"] == "전망") != (m.get("status") == "ESTIMATE" and m.get("resolved") is False) for m in W["more"]):
        out.append("세계 흐름: 사실과 전망을 나눠 적어요")
    return out


def check_firms(F, listed=None):
    out, sec = [], [s["id"] for s in F["sectors"]]
    c = F["category"]
    if (c["key"], c["tag"], c["name"]) != (KEY, TAG, TAG):
        out.append("category: 분석 탭·뉴스분야·종목분류의 열쇠가 어긋나요")
    if tuple(sec) != SECTORS:
        out.append("섹터 다섯 개가 아니에요")
    for s in F["sectors"]:
        x = s["insight"]
        if not all(x.get(k) for k in ("mean", "so", "judge")) or len(x.get("flow") or []) < 2:
            out.append(f"{s['name']}: 뜻·읽기·흐름·판단 가운데 빈 칸이 있어요")
    names, need = {f["name"] for f in F["firms"].values()}, [x["id"] for x in F["kr_check"]["items"]]
    for k, f in F["firms"].items():
        if f["sector"] not in sec or not f.get("biz") or not f.get("ticker") or not f.get("ex"):
            out.append(f"{k}: 빈 칸이 있어요")
        if k != ("us:" if f["ex"] != "KOSPI" and f["ex"] != "KOSDAQ" else "kr:") + f["ticker"]:
            out.append(f"{k}: 티커와 열쇠가 달라요")
        if listed is not None and f["nv"] not in listed[k[:2]]:
            out.append(f"{k}: 상장 종목 목록에 없는 티커예요. hold(분류 보류)로 옮겨요")
        for d in f.get("dates") or []:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", d.get("d", "")) or any(not d.get(q) for q in FOUR):
                out.append(f"{k}: 일정의 날짜나 출처가 비었어요")
        o, c = f["off"], f.get("disclosure_check")
        if k.startswith("kr:"):
            it = (c or {}).get("items") or {}
            n = sum(bool(x) for x in it.values())
            if list(it) != need or not c.get("first") or c.get("status") != (KR_TODO if not n else KR_DONE if n == len(need) else KR_PART) or c.get("resolved") != (n == len(need)):
                out.append(f"{k}: 공시 대조 목록의 칸이나 상태가 어긋나요")
            if any(x and not all(x.get(q) for q in ("v", "ref", "at")) for x in it.values()):
                out.append(f"{k}: 대조한 칸에는 값과 원문 주소, 확인한 날이 있어야 해요")
            if o and not it.get("volume"):
                out.append(f"{k}: 공시를 견주기 전에는 회사 발표 칸을 채우지 않아요")
        if not o:
            if not f.get("watch"):
                out.append(f"{k}: 발표도 확인할 것도 없어요")
            continue
        if any(not o.get(q) for q in FOUR) or not all(o.get(q) for q in ("period", "released", "fact", "read", "check")):
            out.append(f"{k}: 회사 발표의 출처나 사실·해석·점검이 비었어요")
        for q in METRICS:
            m = o["m"].get(q) or {}
            if q == "vol" and (m.get("basis") not in VOL_BASIS or (m["basis"] == "unknown") != (m.get("v") is None) or (m["basis"] == "cases_proxy") != bool(m.get("est"))):
                out.append(f"{k}: 출하량의 산출 방식(basis)이 어긋나요")
            if (m.get("v") is None) != bool(m.get("pend")):
                out.append(f"{k}: {q} 는 값이나 못 적은 까닭 가운데 하나만 있어야 해요")
        if o.get("mna_or_mix_shift", "없음") not in (True, False, None) or not o.get("shift_why"):
            out.append(f"{k}: 이익률의 구조변화 표시나 까닭이 비었어요")
    seq = sorted((f.get("disclosure_check") or {}).get("order", 0) for k, f in F["firms"].items() if k.startswith("kr:"))
    if seq != list(range(1, len(seq) + 1)):
        out.append("공시 대조 차례가 겹치거나 비었어요")
    for h in F["hold"]:
        if h["name"] in names or h.get("resolved") or h.get("tag") != "분류 보류" or not h.get("why") or h.get("ticker"):
            out.append(f"{h['name']}: 분류 보류의 모양이 어긋나요")
    return out + check_world(F.get("world")) + words(F, "staples_firms")


def check_reports(R, prev=None):
    out, seen = [], []
    for r in R["reports"]:
        i = r.get("revision_id")
        miss = [k for k in (*REPORT_NEED, "revision_id", *FOUR) if not r.get(k)]
        if miss or "diff_from_prev" not in r:
            out.append(f"{i}: 빠진 칸 {miss}")
            continue
        if i in {x["revision_id"] for x in seen}:
            out.append(f"{i}: 같은 발행 번호가 있어요")
        if r["diff_from_prev"] != diff_report(last_of({"reports": seen}, r), r):
            out.append(f"{i}: 앞 발행과 달라진 점이 계산과 달라요")
        if r["resolved"] != (r.get("original_read") is True):
            out.append(f"{i}: 원문을 열지 않았으면 resolved 는 false 예요")
        if any(not str(x.get("url")).startswith("https://") for x in r["external_refs_only"].get("refs") or [{}]):
            out.append(f"{i}: 외부 인용의 주소가 없어요")
        seen.append(r)
        out += words({k: v for k, v in r.items() if k != "external_refs_only"}, i)
        out += [f"{i}: 외부 인용 메모에 목표가 숫자가 있어요" for t in _strs(r["external_refs_only"]) if ADVICE_NO.search(t)]
    old = (prev or {}).get("reports") or []
    if len(R["reports"]) < len(old) or any(as_was(n, o) != o for n, o in zip(R["reports"], old)):
        out.append("지난 리포트 줄이 바뀌었어요. 앞 줄은 고치지 않고 뒤에만 더해요")
    return out


def as_was(new, old):
    """2026-12-29 에 사유 칸(diff_from_prev.reason)을 새로 만들었어요. 그 칸이 없던 옛 줄에 더한 것만 고친 것으로 보지 않아요."""
    d, o = new.get("diff_from_prev"), old.get("diff_from_prev")
    return {**new, "diff_from_prev": {k: v for k, v in d.items() if k != "reason"}} if d and o and "reason" not in o else new


def listed_now():
    """보드의 국내·미국 상장 종목 목록. 한쪽이라도 못 읽으면 None(견주지 않음)"""
    kr, us = ({str(r[0]) for r in load(DOCS / "market" / f"{m}.json").get("rows") or []} for m in ("kr", "us"))
    return {"kr": kr, "us": us} if len(kr) > 1000 and len(us) > 1000 else None


def main():
    from indicators import get, naver_rows  # noqa: PLC0415
    now = datetime.now(KST)

    def chart(k, meta):
        kind = "domestic" if k.startswith("kr:") else "foreign"
        try:
            return naver_rows(get(f"https://api.stock.naver.com/chart/{kind}/item/{meta['nv']}/day?startDateTime={now - timedelta(days=130):%Y%m%d}0000&endDateTime={now:%Y%m%d}2359").json())
        except Exception:  # noqa: BLE001
            return []
    D = build(load(FIRMS), load(OUT), now, lambda u: get(u).json(), chart)
    OUT.write_text(json.dumps(D, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"필수소비재 {len(D['firms'])}곳, 회사 발표 칸 {D['link']}, 못 받은 곳 {D['missing']}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        P = check_firms(load(FIRMS), listed_now()) + check_reports(load(REPORTS), head("docs/data/staples_reports.json"))
        print("\n".join("✗ " + p for p in P) if P else "staples_firms.json·staples_reports.json 문제 없음")
        sys.exit(1 if P else 0)
    elif "--add-report" in sys.argv:
        N = add_report(load(REPORTS), load(sys.argv[sys.argv.index("--add-report") + 1]), datetime.now(KST))
        REPORTS.write_text(json.dumps(N, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("더했어요 →", N["reports"][-1]["revision_id"], json.dumps(N["reports"][-1]["diff_from_prev"], ensure_ascii=False))
    else:
        main()
