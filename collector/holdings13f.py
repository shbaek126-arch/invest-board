"""세계 금융기관 미국 주식 보유 현황 (SEC 13F 공시, 무료) -> docs/holdings.json

- 13F: 미국 주식을 1억 달러 이상 굴리는 기관이 분기마다 SEC에 내는 보유종목 공시 (분기 끝나고 45일 안에 공개)
- 보유 기간: 최근 공시부터 거꾸로 몇 분기 연속 들고 있었는지
- 포트폴리오 비중: 그 기관 전체 13F 금액 중 비중
- 지분율: 보유 주식 수 / 회사 발행주식 수 (SEC 회사 공시의 발행주식 수 사용)
하루 한 번만 새로 받는다 (--force 로 강제).
"""
import io
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "holdings.json"
CACHE = ROOT / "data" / "13f_cache.json"
META = ROOT / "data" / "sec_meta.json"
UA = {"User-Agent": "InvestBoard research bot admin@investboard-bot.org", "Accept-Encoding": "gzip, deflate"}

FILERS = [  # (표시 이름, CIK). 설명·성격·전체 자산은 docs/data/inst_profile.json 에 적어요
    ("버크셔 해서웨이", 1067983),
    ("블랙록", 2012383),
    ("뱅가드", 2100121),
    ("스테이트 스트리트", 93751),
    ("JP모건", 19617),
    ("골드만삭스", 886982),
    ("모건스탠리", 895421),
    ("노르웨이 국부펀드", 1374170),
    ("국민연금", 1608046),
    ("테마섹", 1021944),
    ("브리지워터", 1350694),
    ("시타델", 1423053),
    ("르네상스", 1037389),
    ("소로스 펀드", 1029160),
    ("퍼싱스퀘어", 1336528),
    ("듀케인 패밀리오피스", 1536411),
    ("사이언", 1649339),
    ("타이거 글로벌", 1167483),
    ("코튜", 1135730),
    ("아크인베스트", 1697748),
]
PROFILE = ROOT / "docs" / "data" / "inst_profile.json"
INDEX = {"블랙록", "뱅가드", "스테이트 스트리트"}  # 지수를 따라 사는 곳. 발행주식 수·상장폐지를 견주는 기준
TOP = 25  # 기관마다 보여줄 종목 수

SIC_GROUPS = [  # (SIC 범위, 분야)
    ((3570, 3579), "IT 하드웨어"), ((3670, 3679), "반도체·전자부품"), ((3600, 3699), "전기·전자"), ((7370, 7379), "소프트웨어·인터넷"),
    ((4800, 4899), "통신·미디어"), ((2830, 2836), "제약·바이오"), ((3840, 3851), "의료기기"), ((8000, 8099), "헬스케어 서비스"),
    ((6000, 6199), "은행·금융"), ((6200, 6299), "증권·자산운용"), ((6300, 6411), "보험"), ((6500, 6553), "부동산"), ((6798, 6798), "리츠"),
    ((6770, 6770), "기타 금융(SPAC)"), ((1300, 1399), "석유·가스"), ((2900, 2999), "석유·가스"), ((4900, 4991), "전력·유틸리티"),
    ((3710, 3716), "자동차"), ((3720, 3729), "항공우주·방산"), ((3760, 3769), "항공우주·방산"), ((3480, 3489), "항공우주·방산"),
    ((5200, 5999), "유통·소매"), ((2000, 2099), "식품·음료"), ((2100, 2199), "담배"), ((2800, 2829), "화학"), ((2840, 2899), "화학·생활용품"),
    ((1000, 1499), "광업·소재"), ((3300, 3399), "철강·금속"), ((4000, 4799), "운송·물류"), ((3500, 3569), "기계·장비"), ((3580, 3599), "기계·장비"),
    ((1500, 1799), "건설"), ((7000, 7999), "서비스"), ((5000, 5199), "도매"), ((2200, 2799), "소비재·제조"), ((3000, 3299), "소비재·제조"),
]


def sic_group(sic, desc):
    try:
        s = int(sic)
    except (TypeError, ValueError):
        return "기타"
    if 6720 <= s <= 6799 and re.search(r"trust|fund|etf", desc or "", re.I):
        return "ETF·펀드"
    for (a, b), g in SIC_GROUPS:
        if a <= s <= b:
            return g
    return "기타"


def get(url, **kw):
    for i in range(4):
        r = requests.get(url, headers=UA, timeout=60, **kw)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 + i * 3)
            continue
        r.raise_for_status()
        time.sleep(0.15)  # SEC 초당 10회 제한
        return r
    r.raise_for_status()
    return r


def load(p, d):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return d


def filings(cik):
    j = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    f = j["filings"]["recent"]
    rows = [(rd, fd, a) for fm, rd, fd, a in zip(f["form"], f["reportDate"], f["filingDate"], f["accessionNumber"]) if fm == "13F-HR"]
    seen, out = set(), []
    for rd, fd, a in sorted(rows, reverse=True):  # 같은 분기 여러 번이면 최신 것
        if rd in seen:
            continue
        seen.add(rd)
        out.append({"period": rd, "filed": fd, "acc": a})
    # 13F-NT: '보유 내역은 다른 회사가 대신 보고한다'는 알림만 낸 분기 (예: 퍼싱스퀘어 2026년 2분기부터)
    nt = sorted(rd for fm, rd in zip(f["form"], f["reportDate"]) if fm.startswith("13F-NT"))
    if out:
        out[0]["nt_after"] = [p for p in nt if p > out[0]["period"]]
    return j.get("name", ""), out


def info_table(cik, acc):
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/"
    idx = get(base + "index.json").json()
    items = [i for i in idx["directory"]["item"] if i["name"].lower().endswith(".xml") and "primary_doc" not in i["name"].lower()]
    if not items:
        raise ValueError("정보표 없음")
    # 정보표가 가장 큰 XML (작은 부속 파일을 잘못 고르지 않도록)
    items.sort(key=lambda i: -int(i.get("size") or 0))
    xmls = [i["name"] for i in items]
    best = {}
    for name in xmls[:4]:  # 정보표가 여러 파일이면 종목이 가장 많은 것
        agg = parse_table(get(base + name).content)
        if len(agg) > len(best):
            best = agg
    return best


def parse_table(raw):
    agg = {}
    for _, el in ET.iterparse(io.BytesIO(raw)):
        if not el.tag.endswith("infoTable"):
            continue
        d = {c.tag.split("}")[-1]: c for c in el.iter()}
        if d.get("putCall") is not None and (d["putCall"].text or "").strip():
            el.clear()
            continue
        typ = (d.get("sshPrnamtType").text if d.get("sshPrnamtType") is not None else "SH").strip()
        cusip = (d["cusip"].text or "").strip().upper()
        val = float(d["value"].text or 0)
        sh = float(d["sshPrnamt"].text or 0) if typ == "SH" else 0.0
        a = agg.setdefault(cusip, [0.0, 0.0, (d["nameOfIssuer"].text or "").strip(), (d["titleOfClass"].text or "").strip()])
        a[0] += val
        a[1] += sh
        el.clear()
    return agg


def fix_unit(q):
    """평가액을 천 달러로 적어 낸 공시를 달러로 고쳐요 (2023년부터 달러로 적어야 하는데 듀케인은 천 달러로 냄, 2026-12-27).
    주식 한 주 값의 가운데 값이 1달러도 안 되면 천 달러로 적은 것으로 봐요. 여러 번 불러도 한 번만 고쳐요."""
    px = sorted(v[0] / v[1] for v in q["top"].values() if v[1])
    if len(px) >= 5 and px[len(px) // 2] < 1:
        small = q["total"] < 1.5 * sum(v[0] for v in q["top"].values())  # 합계도 천 달러 그대로인 분기(2022년 앞은 합계만 이미 고침)
        for v in q["top"].values():
            v[0] *= 1000
        if small:
            q["total"] *= 1000
    return q


def drop_bad_stake(result):
    """발행주식 수를 잘못 받아 지분율이 터무니없는 종목은 모든 기관에서 비워요 (버크셔 B주·폭스·마스터카드, 2026-12-27)."""
    bad = {h["cusip"] for r in result for h in r["holds"] if h.get("stake", 0) > (25 if r["name"] in INDEX else 100)}
    for r in result:
        for h in r["holds"]:
            if h["cusip"] in bad or h.get("ticker", "").startswith("BRK"):
                h.pop("stake", None)


def figi(cusips, meta):
    need = [c for c in cusips if c not in meta or "ticker" not in meta[c] or "stype" not in meta[c]]
    for i in range(0, len(need), 10):
        chunk = need[i:i + 10]
        try:
            r = requests.post("https://api.openfigi.com/v3/mapping", json=[{"idType": "ID_CUSIP", "idValue": c} for c in chunk], timeout=30)
            if r.status_code == 429:
                time.sleep(30)
                r = requests.post("https://api.openfigi.com/v3/mapping", json=[{"idType": "ID_CUSIP", "idValue": c} for c in chunk], timeout=30)
            for c, res in zip(chunk, r.json()):
                data = res.get("data") or []
                us = [x for x in data if x.get("exchCode") == "US"] or data
                meta.setdefault(c, {})["ticker"] = (us[0].get("ticker") if us else "") or ""
                if us:
                    meta[c]["figi_name"] = us[0].get("name", "")
                    meta[c]["stype"] = us[0].get("securityType2") or us[0].get("securityType") or ""
        except Exception as e:  # noqa: BLE001
            print("[FIGI 실패]", e, file=sys.stderr)
        time.sleep(2.6)  # 키 없이 분당 25회


def enrich(cusips, meta, tickers, krnames):
    figi(cusips, meta)
    now = datetime.now(timezone.utc)
    for c in cusips:
        m = meta.setdefault(c, {})
        t = (m.get("ticker") or "").replace("/", ".").upper()
        m["kr"] = krnames.get(t, "")
        cik = tickers.get(t) or tickers.get(t.replace(".", "-"))
        if not cik:
            continue
        fresh = m.get("at") and datetime.fromisoformat(m["at"]) > now - timedelta(days=60)
        if fresh and m.get("cik") == cik:
            continue
        m["cik"] = cik
        try:
            s = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
            m["sic"], m["sicd"] = s.get("sic"), s.get("sicDescription")
            m["sector"] = sic_group(s.get("sic"), s.get("sicDescription"))
        except Exception as e:  # noqa: BLE001
            print("[회사정보 실패]", t, e, file=sys.stderr)
        try:
            u = get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/dei/EntityCommonStockSharesOutstanding.json").json()["units"]["shares"]
            last = max(x["end"] for x in u)
            # 주식 종류가 여러 개면 합산, 같은 날짜 공시가 여러 건이면 하나만
            by_acc = {}
            for x in u:
                if x["end"] == last:
                    by_acc.setdefault(x.get("accn"), 0)
                    by_acc[x.get("accn")] += x["val"]
            m["so"] = max(by_acc.values())
            m["so_date"] = last
        except Exception:
            m.pop("so", None)
        m["at"] = now.isoformat()


def main():
    force = "--force" in sys.argv
    old = load(OUT, {})
    # 목록에 새로 넣거나 바꾼 기관(CIK)이 있으면 오늘 이미 받았어도 다시 받아요
    have = {f.get("cik") for f in old.get("filers", [])}
    new = [n for n, c in FILERS if c not in have]
    if new:
        print("13F: 새 기관", ", ".join(new), "- 다시 받음")
    if not force and not new and old.get("updated") and datetime.fromisoformat(old["updated"]) > datetime.now(timezone.utc) - timedelta(hours=20):
        print("13F: 오늘 이미 받음, 건너뜀")
        return
    cache = load(CACHE, {})
    meta = load(META, {})
    t0 = time.time()
    tickers = {}
    try:
        for v in get("https://www.sec.gov/files/company_tickers.json").json().values():
            tickers.setdefault(v["ticker"].upper(), int(v["cik_str"]))
    except Exception as e:  # noqa: BLE001
        print("[실패] 티커 목록", e, file=sys.stderr)
    krnames = {}
    try:
        for rc, sym, name, *_ in json.loads((ROOT / "docs" / "market" / "us.json").read_text(encoding="utf-8"))["rows"]:
            krnames.setdefault(sym.upper(), name)
    except Exception:
        pass
    result = []
    prof = load(PROFILE, {}).get("filers", {})
    for name, cik in FILERS:
        desc = prof.get(name, {}).get("desc", "")
        if time.time() - t0 > 1500:
            print("시간 제한, 나머지는 다음에")
            break
        try:
            fname, fl = filings(cik)
        except Exception as e:  # noqa: BLE001
            print("[실패] 공시 목록", name, e, file=sys.stderr)
            continue
        if not fl:
            continue
        c = cache.setdefault(str(cik), {})
        big = len(c.get(fl[0]["period"], {}).get("all", "")) > 300 * 9
        want = fl[: (6 if big else 20)]
        for i, f in enumerate(want):
            if big and i >= 6:
                break
            p = f["period"]
            if p in c and c[p].get("acc") == f["acc"] and c[p].get("v") == 2:
                continue
            try:
                agg = info_table(cik, f["acc"])
            except Exception as e:  # noqa: BLE001
                print("[실패] 13F", name, p, e, file=sys.stderr)
                continue
            total = sum(v[0] for v in agg.values())
            if p < "2022-12-31":
                total *= 1000
            topn = sorted(agg.items(), key=lambda kv: -kv[1][0])[:300]
            c[p] = {"v": 2, "acc": f["acc"], "filed": f["filed"], "total": total, "n": len(agg), "all": "".join(sorted(agg)),
                    "top": {k: [round(v[0]), round(v[1]), v[2], v[3]] for k, v in topn}}
            if len(agg) > 300:
                big = True
            print("13F", name, p, len(agg), "종목", round(total / 1e9, 1), "십억$")
        # 오래된 분기 정리
        keep = {f["period"] for f in want[: (6 if big else 20)]}
        for p in list(c):
            if p not in keep:
                c.pop(p)
        maxn = max((v.get("n", 0) for v in c.values()), default=0)
        # 일부 기관(노르웨이 국부펀드 등)은 몇 분기를 빈 공시로 내므로 실제 보유종목이 있는 분기만 사용
        periods = sorted((p for p in c if maxn <= 50 or c[p].get("n", 0) > 5), reverse=True)
        if not periods:
            continue
        for p in periods:
            fix_unit(c[p])
        cur, prev = c[periods[0]], (c[periods[1]] if len(periods) > 1 else None)
        sets = [set(c[p]["all"][i:i + 9] for i in range(0, len(c[p]["all"]), 9)) for p in periods]
        holds = []
        for cu, (val, sh, iname, cls) in list(cur["top"].items())[:TOP]:
            streak = 0
            for s in sets:
                if cu in s:
                    streak += 1
                else:
                    break
            since = periods[streak - 1]
            chg = "신규"
            if prev and cu in prev["top"]:
                ps = prev["top"][cu][1]
                chg = "유지" if ps == sh else ("늘림" if sh > ps else "줄임")
                chg_pct = round((sh / ps - 1) * 100, 1) if ps else None
            elif prev and cu in sets[1]:
                chg, chg_pct = "유지", None
            else:
                chg_pct = None
            holds.append({"cusip": cu, "issuer": iname, "cls": cls, "value": val, "shares": sh,
                          "weight": round(val / cur["total"] * 100, 2) if cur["total"] else None,
                          "streak": streak, "since": since, "capped": streak == len(periods), "chg": chg, "chg_pct": chg_pct})
        sold = []
        if prev:
            for cu, (val, sh, iname, cls) in list(prev["top"].items())[:TOP]:
                if cu not in sets[0]:
                    sold.append({"cusip": cu, "issuer": iname, "value": val})
        result.append({"name": name, "desc": desc, "cik": cik, "sec_name": fname, "period": periods[0], "filed": cur["filed"],
                       "total": cur["total"], "n": cur["n"], "quarters": len(periods), "holds": holds, "sold": sold[:8],
                       **({"nt_after": fl[0]["nt_after"]} if fl[0].get("nt_after") else {})})
    allc = sorted({h["cusip"] for r in result for h in r["holds"]} | {s["cusip"] for r in result for s in r["sold"]})
    enrich(allc, meta, tickers, krnames)
    for r in result:
        sec = {}
        for h in r["holds"] + r["sold"]:
            m = meta.get(h["cusip"], {})
            etf = re.search(r"ETP|ETF|Fund|Trust", m.get("stype", ""), re.I) or re.search(r"\bETF\b|SPDR|ISHARES|INVESCO QQQ|TRUST\b", h["issuer"], re.I)
            h["ticker"], h["kr"] = m.get("ticker", ""), m.get("kr", "")
            h["sector"] = "ETF·펀드" if etf and m.get("sector", "기타") in ("기타", "ETF·펀드") else m.get("sector", "기타")
            if "shares" in h and m.get("so"):
                h["stake"] = round(h["shares"] / m["so"] * 100, 3)
        for h in r["holds"]:
            sec[h["sector"]] = sec.get(h["sector"], 0) + (h["weight"] or 0)
        r["sectors"] = sorted(([k, round(v, 1)] for k, v in sec.items()), key=lambda x: -x[1])
    drop_bad_stake(result)
    # 판 것이 아니라 상장폐지·합병·종목번호 바뀜으로 사라진 종목 (지수를 따라 사는 큰 운용사도 더는 없음)
    idx = "".join(cache.get(str(c), {}).get(r["period"], {}).get("all", "") for n, c in FILERS for r in result if r["name"] == n and n in INDEX)
    held = {idx[i:i + 9] for i in range(0, len(idx), 9)}
    for r in result:
        for s in r["sold"]:
            if held and r["name"] not in INDEX and s["cusip"] not in held:
                s["gone"] = True
    # 여러 기관이 함께 들고 있는 종목
    common = {}
    for r in result:
        for h in r["holds"]:
            k = h["ticker"] or h["issuer"]
            e = common.setdefault(k, {"ticker": h["ticker"], "kr": h["kr"], "issuer": h["issuer"], "sector": h["sector"], "who": [], "new": []})
            e["who"].append(r["name"])
            if h["chg"] in ("신규", "늘림"):
                e["new"].append(r["name"])
    common = sorted(common.values(), key=lambda e: (-len(e["who"]), -len(e["new"])))[:30]
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
    META.write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    OUT.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(), "filers": result, "common": common},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("13F 완료", len(result), "곳", round(time.time() - t0), "초")


if __name__ == "__main__":
    main()
