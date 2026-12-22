"""보드에 있는 전체 종목의 정정 공시 현황 (2026-12-22 사용자 요청: 샘플 종목만이 아니라 전체 종목에 같은 기준)

종목 감시(watch.json)는 감시 종목만 다뤄요. 여기서는 발굴·투자검토·회사 프로필·지분구조·수급에 나오는 모든 종목을 하루 한 번 훑어요.
  국내: OpenDART 공시 목록(최근 400일, 열쇠가 없으면 DART 웹 검색) → amend.chains 로 차수·정정 주체·등급.
        최근 90일에 정정이 거듭된 서류만 원문(정정사항·각주·핵심투자위험)을 읽어요.
        제목이 같은 공급계약 정정은 본문의 계약일자·상대방·계약명·금액으로 계약별로 나눠 실제 바뀐 내용을 남겨요(deals).
  미국: SEC 제출 목록에서 '/A'(정정 제출) 건수만 세요. 원문은 읽지 않아 body 칸이 늘 '본문 미열람'이에요.
  코인: 회사 공시가 없어 '대상 아님'. 가드레일 관측 연결 상태는 crypto 칸(cryptoobs.status).
수정주가 점검(px): 일봉에 하루 제한폭을 넘는 끊김이 있고 그 무렵 무상증자·분할·감자 공시가 있으면 '의심'(확정 아님), 공시가 없으면 '큰 변동'(원인 미확인. 시간외 값인지 실제 급등락인지 짐작하지 않아요), 일봉을 못 받으면 '미확인'.
AI 를 쓰지 않아요. 못 받은 종목은 빼지 않고 '보류'(지난 값 있음)·'미확인'(값 없음)으로 남겨요.

  python collector/amend_all.py [--budget 분] [--only 코드,코드]
결과: docs/amend.json(화면), data/amend_cache.json(읽은 원문) — 둘 다 data 브랜치
"""
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import amend  # noqa: E402
import cryptoobs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT, CACHE = ROOT / "docs" / "amend.json", ROOT / "data" / "amend_cache.json"
KST = amend.timezone(timedelta(hours=9))
DAYS, NEAR = 400, 90       # 조회 기간, 화면에 자세히 보이는 기간(그보다 앞선 정정은 '조회 기간 외'로 건수만)
FRESH_H, MAX_AGE_H = 20, 48
BODY_US = "본문 미열람(SEC 정정 제출 건수만 셈)"
PX_CAUSE = "원인 미확인(공시·거래소 공지 대조 전)"
SCHEMA = ("body", "status", "n_disc", "n_amend", "n_out", "alerts", "unread", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved")


def related(disc):
    """정정과 관계있는 줄(정정·정정요구·그 원래 서류)만 남겨 캐시를 작게."""
    keep = {amend.base_title(x["t"]) for x in disc if amend.tags_of(x["t"]) or amend.is_demand_row(x)}
    return [x for x in disc if amend.base_title(x["t"]) in keep]


def targets(rows, near):
    """원문을 읽을 공시: 경고 대상 서류의 가장 최근 정정."""
    al = {a["u"] for a in amend.alerts(rows, near)}
    return [x for x in rows if x["u"] in al]


def deal_targets(rows, near):
    """계약별로 나눠 볼 공급계약 정정(최근 90일)."""
    return [x for x in rows if x["d"] >= near and amend.DEAL.search(amend.base_title(x["t"])) and "기재정정" in amend.tags_of(x["t"])]


def kr_row(name, c, now):
    """캐시 한 종목 → 화면 한 줄."""
    near = (now - timedelta(days=NEAR)).strftime("%Y-%m-%d")
    rows = amend.chains(c.get("rows") or [], c.get("am") or {})
    A = [x for x in rows if x.get("am")]
    al = amend.alerts(rows, near)
    out = [x for x in A if x["d"] < near]
    unread = [a for a in al if a["unread"]]
    dl = amend.deals(rows, c.get("am") or {}, near)
    dk = {g["u"]: g["key"] for g in dl}
    slim = lambda a: {k: a[k] for k in ("d", "t", "u", "base", "round", "demand", "grade", "label", "why", "by", "prev", "parsed", "items", "unread")}  # noqa: E731
    return {"n_disc": c.get("n"), "from": c.get("from"), "n_amend": len(A), "n_near": len(A) - len(out), "n_out": len(out),
            "out_from": out[-1]["d"] if out else None, "out_to": out[0]["d"] if out else None,
            "grade": next((g for g in ("high", "unknown", "caution") if any(a["grade"] == g for a in al)), None),
            "n_high": sum(a["grade"] == "high" for a in al), "alerts": [slim(a) for a in sorted(al, key=lambda a: a["grade"] != "high")[:8]], "n_alerts": len(al), "unread": len(unread),
            "deals": dl[:40], "n_deals": len(dl), "n_deals_changed": sum(g["changed"] for g in dl), "n_deals_unread": sum(not g["parsed"] for g in dl),
            "n_deals_long": sum(any((ch["days"] or 0) >= amend.LONG_DAYS for ch in g["changes"]) for g in dl),
            "body": "원문 일부 미확인" if unread or any(not g["parsed"] for g in dl) else "읽음" if al or dl else "읽을 서류 없음",
            "list": [{"d": x["d"], "t": x["t"], "u": x["u"], "round": x["am"]["amendment_round"], "by": x["am"]["by"], "parsed": x["am"]["parsed"],
                      "prev": (x["am"]["prev"] or {}).get("u"), **({"deal": dk[x["u"]]} if dk.get(x["u"]) else {})} for x in A[:8]],
            "source_tier": "primary_filing", "source_url": f"https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm={name}"}


def finish(row, c, now):
    """상태(확인/보류/미확인)와 출처 칸. 조용히 빠지는 종목이 없게 모든 줄에 붙여요."""
    ok, err = c.get("ok"), c.get("err")
    st = "미확인" if not ok else "보류" if err or (now - datetime.fromisoformat(ok)).total_seconds() > MAX_AGE_H * 3600 else "확인"
    return {**row, "status": st, "reason": (err or "아직 차례가 오지 않음") if st != "확인" else None, "last_ok": ok,
            "as_of_timestamp": ok or now.isoformat(timespec="minutes"), "max_age_hours": MAX_AGE_H,
            "resolved": st == "확인" and not row.get("unread") and not row.get("n_out") and not row.get("n_deals_unread") and not str(row.get("body")).startswith("본문 미열람")}


PX_LIM = {"kr": (0.698, 1.302), "us": (0.55, 1.8)}  # 국내는 하루 가격제한폭 ±30% 밖, 미국은 제한폭이 없어 거의 반토막·두 배일 때만


CAP_EV = re.compile(r"권리락|무상증자|주식\s*분할|주식\s*병합|액면\s*(분할|병합)|감자|변경상장")


def px_check(rows, mk):
    """일봉에서 하루에 있을 수 없는(미국은 아주 드문) 가격 끊김 찾기. 무상증자·액면분할이 수정주가로 안 이어졌을 때 이렇게 보여요. rows: [(YYYYMMDD, 종가, …)]"""
    lo, hi = PX_LIM[mk]
    R = [(b[0], a[1], b[1], b[1] / a[1]) for a, b in zip(rows, rows[1:]) if a[1] and b[1]]
    bad = [x for x in R if not lo <= x[3] <= hi]
    out = {"n": len(rows), "from": rows[0][0] if rows else None, "to": rows[-1][0] if rows else None}
    if bad:
        d, a, b, k = max(bad, key=lambda x: abs(x[3] - 1))
        out["gap"] = {"d": f"{d[:4]}-{d[4:6]}-{d[6:]}", "before": a, "after": b, "pct": round((k - 1) * 100, 1), "n": len(bad)}
    return out


def px_row(c, code, mk, now):
    """수정주가 점검 칸. '의심'은 확정이 아니라 공시와 견줘 볼 거리예요."""
    p = c.get("px") or {}
    old = not p.get("ok") or (now - datetime.fromisoformat(p["ok"])).total_seconds() > MAX_AGE_H * 3600
    g = p.get("gap")
    # 끊긴 날 앞뒤 14일에 주식 수가 바뀌는 공시가 있으면 '의심', 없으면 '큰 변동'으로 두고 원인은 미확인으로 적어요(짐작 금지).
    near = [e for e in c.get("ev") or [] if g and abs((datetime.fromisoformat(e["d"]) - datetime.fromisoformat(g["d"])).days) <= 14]
    st = "미확인" if old or not p.get("n") else "이상 없음" if not g else "의심" if near else "미확인" if mk == "kr" and "ev" not in c else "큰 변동"
    return {"status": st, "cause": PX_CAUSE if st == "큰 변동" else None, "gap": g, "event": near[0] if near else None, "from": p.get("from"), "to": p.get("to"), "as_of_timestamp": p.get("ok") or now.isoformat(timespec="minutes"),
            "max_age_hours": MAX_AGE_H, "source_tier": "aggregator_api", "resolved": st == "이상 없음",
            "source_url": f"https://m.stock.naver.com/domestic/stock/{code}/price" if mk == "kr" else f"https://m.stock.naver.com/worldstock/stock/{p.get('ric') or code}/price"}


def summary(items):
    V = list(items.values())
    n = lambda f: sum(1 for x in V if f(x))  # noqa: E731
    return {"all": len(V), "kr": n(lambda x: x["mk"] == "kr"), "us": n(lambda x: x["mk"] == "us"), "coin": n(lambda x: x["mk"] == "coin"),
            "ok": n(lambda x: x["status"] == "확인"), "hold": n(lambda x: x["status"] == "보류"), "unknown": n(lambda x: x["status"] == "미확인"),
            "na": n(lambda x: x["status"] == "대상 아님"), "amended": n(lambda x: x.get("n_amend")), "high": n(lambda x: x.get("grade") == "high"), "high_docs": sum(x.get("n_high") or 0 for x in V),
            "caution": n(lambda x: x.get("grade") == "caution"), "unparsed": n(lambda x: x.get("grade") == "unknown"),
            "px_bad": n(lambda x: (x.get("px") or {}).get("status") == "의심"), "px_jump": n(lambda x: (x.get("px") or {}).get("status") == "큰 변동"), "px_unknown": n(lambda x: (x.get("px") or {}).get("status") == "미확인"),
            "unread": n(lambda x: x.get("unread")), "us_unread": n(lambda x: x["mk"] == "us" and x.get("n_amend")),
            "deals": sum(x.get("n_deals") or 0 for x in V), "deals_changed": sum(x.get("n_deals_changed") or 0 for x in V), "deals_unread": sum(x.get("n_deals_unread") or 0 for x in V), "deals_long": sum(x.get("n_deals_long") or 0 for x in V),
            "crypto_obs": cryptoobs.status(cryptoobs.load())["n"], "out": n(lambda x: x.get("n_out"))}


def build(kr, us, coins, tags, cache, now):
    items = {}
    for code, name in kr.items():
        c = cache["kr"].get(code) or {}
        items[code] = {"name": name, "mk": "kr", "tags": sorted(tags.get(code, [])), **finish(kr_row(name, c, now), c, now), "px": px_row(c, code, "kr", now)}
    for tk, name in us.items():
        c = cache["us"].get(tk) or {}
        L = c.get("rows") or []
        near = (now - timedelta(days=NEAR)).strftime("%Y-%m-%d")
        r = {"n_disc": c.get("n"), "from": c.get("from"), "n_amend": len(L), "n_near": sum(x["d"] >= near for x in L), "n_out": sum(x["d"] < near for x in L),
             "grade": None, "alerts": [], "unread": 0, "body": BODY_US, "list": L[:8], "source_tier": "primary_filing",
             "source_url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={c.get('cik') or tk}&type=&dateb=&owner=include&count=40"}
        items[tk] = {"name": name, "mk": "us", "tags": sorted(tags.get(tk, [])), **finish(r, c, now), "px": px_row(c, tk, "us", now)}
    for cid, name in coins.items():
        items[cid] = {"name": name, "mk": "coin", "tags": ["감시"], "n_disc": None, "n_amend": None, "n_out": None, "grade": None, "alerts": [], "unread": 0, "body": "대상 아님", "list": [],
                      "status": "대상 아님", "reason": "회사 공시(DART·SEC)가 없는 가상자산", "resolved": True, "as_of_timestamp": now.isoformat(timespec="minutes"),
                      "max_age_hours": MAX_AGE_H, "source_tier": "board_summary", "source_url": "https://github.com/shbaek126-arch/invest-board/blob/main/collector/amend_all.py"}
    return {"updated": now.isoformat(timespec="seconds"), "days": DAYS, "near": NEAR, "summary": summary(items), "crypto": cryptoobs.status(cryptoobs.load()),
            "pending": [k for k, x in items.items() if x["status"] != "대상 아님" and x["status"] != "확인"],
            "as_of_timestamp": now.isoformat(timespec="minutes"), "max_age_hours": MAX_AGE_H, "source_tier": "primary_filing", "source_url": "https://dart.fss.or.kr/", "items": items}


def _err(e):
    """오류 글에는 주소·열쇠가 섞일 수 있어 종류만."""
    return str(e)[:60] if type(e) is RuntimeError else f"수집 오류({type(e).__name__})"


def main():
    import ownership as O  # noqa: PLC0415
    a = sys.argv
    budget = float(a[a.index("--budget") + 1]) * 60 if "--budget" in a else 25 * 60
    only = a[a.index("--only") + 1].split(",") if "--only" in a else None
    t0 = time.time()
    now = datetime.now(KST)
    cache = O.load("data/amend_cache.json", {}) or {}
    cache.setdefault("kr", {}), cache.setdefault("us", {})
    kr, us, tags = O.universe()
    coins = {x["id"]: x["name"].split(" (")[0] for x in (O.load("docs/watch_list.json", {}) or {}).get("current", []) if x.get("type") == "coin"}
    oc = O.load("data/ownership_cache.json", {}) or {}
    cmap = (oc.get("corp") or {}).get("map") or {}  # 지분구조 수집이 일주일마다 받아 두는 회사 번호표
    if O.DKEY:
        try:
            cmap = O.corp_codes(oc)
        except Exception as e:  # noqa: BLE001
            print("회사 번호표를 새로 못 받아 지난 것으로:", _err(e))
    corp_of = lambda code: cmap.get(code) or cmap.get(code[:-1] + "0")  # noqa: E731  우선주(끝자리가 0이 아님)는 보통주와 같은 회사
    start = (now - timedelta(days=DAYS)).strftime("%Y%m%d")
    near = (now - timedelta(days=NEAR)).strftime("%Y-%m-%d")

    def listing(code, name):
        corp = corp_of(code)
        if not corp or not O.DKEY:
            return O.search(name, start, pages=4, corp=corp)
        L = []
        for p in range(1, 9):
            got = O.od("list.json", corp_code=corp, bgn_de=start, end_de=now.strftime("%Y%m%d"), page_no=p, page_count=100)
            L += [{"rcp": r["rcept_no"], "t": re.sub(r"\s+", " ", r.get("report_nm", "")).strip(), "who": r.get("flr_nm", ""),
                   "d": f"{r['rcept_dt'][:4]}-{r['rcept_dt'][4:6]}-{r['rcept_dt'][6:]}"} for r in got]
            if len(got) < 100:
                break
        return L
    order = lambda D, C: sorted(D, key=lambda k: ("감시" not in tags[k], C.get(k, {}).get("ok") or ""))  # noqa: E731
    stale = lambda c: not c.get("ok") or ("ev" not in c and "cik" not in c) or c.get("err") or (now - datetime.fromisoformat(c["ok"])).total_seconds() > FRESH_H * 3600  # noqa: E731
    todo_us = [k for k in order(us, cache["us"]) if (not only or k in only) and stale(cache["us"].get(k, {}))]
    if todo_us:
        import company as CO  # noqa: PLC0415
        cut = (now - timedelta(days=DAYS)).strftime("%Y-%m-%d")
        for tk in todo_us:
            c = cache["us"].setdefault(tk, {})
            try:
                cik = CO.cik_of(tk)
                if not cik:
                    raise RuntimeError("SEC 회사 번호를 찾지 못함")
                R = CO.sec(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()["filings"]["recent"]
                L = [(f, d, n, doc) for f, d, n, doc in zip(R["form"], R["filingDate"], R["accessionNumber"], R["primaryDocument"]) if d >= cut]
                c.update(ok=now.isoformat(timespec="minutes"), n=len(L), cik=cik, **{"from": L[-1][1] if L else cut}, rows=[
                    {"d": d, "t": f"{f} 정정 제출", "u": f"https://www.sec.gov/Archives/edgar/data/{cik}/{n.replace('-', '')}/{doc}", "round": None, "by": "미확인", "parsed": False, "prev": None}
                    for f, d, n, doc in L if f.endswith("/A")])
                c.pop("err", None)
            except Exception as e:  # noqa: BLE001
                c["err"] = _err(e)
            time.sleep(0.3)

    def over():
        """시간을 다 썼거나 DART 가 연달아 끊으면 그만하고, 남은 종목은 다음 실행 때 이어서(화면엔 보류·미확인)."""
        return time.time() - t0 > budget or O._fails[0] >= 5
    for code in order(kr, cache["kr"]):
        c = cache["kr"].setdefault(code, {})
        if (only and code not in only) or over():
            continue
        if stale(c):
            try:
                L = [{"d": x["d"], "t": x["t"], "who": x["who"], "u": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={x['rcp']}"} for x in listing(code, kr[code])]
                L.sort(key=lambda x: (x["d"], x["u"]), reverse=True)
                if not L and c.get("n"):
                    raise RuntimeError("공시 목록이 비어 있음(지난번에는 있었음)")
                if not L:
                    raise RuntimeError("공시 목록에서 회사를 찾지 못함")
                c.update(ok=now.isoformat(timespec="minutes"), n=len(L), rows=related(L), ev=[{"d": x["d"], "t": x["t"], "u": x["u"]} for x in L if CAP_EV.search(x["t"])][:20], **{"from": L[-1]["d"]})
                c.pop("err", None)
            except Exception as e:  # noqa: BLE001
                c["err"] = _err(e)
                print(" ", code, kr[code], c["err"], flush=True)
                continue
    # 원문 읽기는 목록을 다 훑은 뒤에(시간이 모자라면 목록이 먼저)
    for code in order(kr, cache["kr"]):
        c = cache["kr"].get(code) or {}
        if only and code not in only:
            continue
        am = c.setdefault("am", {})
        rows = amend.chains(c.get("rows") or [], am)
        T = targets(rows, near)
        c["am"] = am = {k: v for k, v in am.items() if any(k in x["u"] for x in c.get("rows") or [])}
        for x in T + [x for x in deal_targets(rows, near) if x not in T]:
            rcp = amend._rcp(x["u"])
            if amend.have(am.get(rcp), x) or over():
                continue
            try:
                p = amend.fetch_one(rows, x)
                if p:
                    am[rcp] = p
            except Exception as e:  # noqa: BLE001
                print("  원문 실패", code, rcp, _err(e), flush=True)
    # 수정주가 점검: 일봉에 하루 제한폭을 넘는 끊김이 있는지(네이버 일봉, 종목당 요청 1번)
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    from screener import kr as SK, us as SU  # noqa: PLC0415

    def px(mk, code):
        c = cache[mk].setdefault(code, {})
        if (only and code not in only) or (c.get("px", {}).get("ok") and (now - datetime.fromisoformat(c["px"]["ok"])).total_seconds() < FRESH_H * 3600):
            return
        try:
            R, ric = (SK.chart(code, DAYS), None) if mk == "kr" else next((x for x in (SU.chart(code, "NASDAQ", DAYS), SU.chart(code, "NYSE", DAYS)) if x[0]), ([], None))
            if R:
                c["px"] = {**px_check(R, mk), "ok": now.isoformat(timespec="minutes"), "ric": ric}
        except Exception as e:  # noqa: BLE001
            print("  일봉 실패", code, _err(e), flush=True)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda a: px(*a), [("kr", k) for k in kr] + [("us", k) for k in us]))
    now = datetime.now(KST)
    D = build(kr, us, coins, tags, cache, now)
    for p, o in ((OUT, D), (CACHE, cache)):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("전체 종목 정정 현황", json.dumps(D["summary"], ensure_ascii=False), f"{time.time() - t0:.0f}초")
    return 0


if __name__ == "__main__":
    sys.exit(main())
