"""지분 구조: 종목마다 누가 얼마나 가졌고, 늘리는지·줄이는지 -> docs/ownership.json

국내 (키 없이 DART 전자공시 웹 화면을 읽어요)
- 정기보고서(사업·반기·분기) 'VII. 주주에 관한 사항'
    최대주주와 특수관계인 표(기초·기말 지분율), 5% 이상 주주, 우리사주조합, 소액주주 비율, 최대주주 변동 내역
- 정기보고서 'I-4. 주식의 총수 등' : 발행주식·자기주식·유통주식 (분기보고서엔 없어서 반기·사업보고서에서)
- 임원ㆍ주요주주특정증권등소유상황보고서 : 임원·10% 주주가 장내에서 사고판 주식 수와 값
- 주식등의대량보유상황보고서 : 5% 이상 주주의 지분 변화, 보유 목적(경영권/단순투자/일반투자), 주식담보 등 계약
- 그 밖에 제목으로 찾는 지분 관련 공시: 자기주식 취득·처분·소각, 최대주주 변경, 유상·무상증자, 전환사채·전환청구 등
- 외국인 지분율·외국인/기관 순매수 흐름: whobuys 캐시(네이버·다음 금융), 없으면 그 자리에서 받음
- 국민연금 지분율: docs/whobuys.json 의 국민연금 자료

미국 (나스닥 공개 API)
- 기관 보유 비율, 늘린·줄인·새로 산·모두 판 기관 수, 큰 기관 보유 변화
- 내부자(임원·이사·10% 주주) 3개월·12개월 매수·매도 건수와 주식 수, 최근 거래

대상: 종목 감시 + 종목 발굴(통과·아깝게 탈락) + 투자검토 + 누가 사고 파나(시총 상위) 종목.
공시는 한 번 읽으면 캐시(data/ownership_cache.json)에 남겨서 다음부터는 새 공시만 읽어요.
DART 는 빨리 많이 읽으면 연결을 끊어서 천천히 읽고, 시간이 모자라면 남은 종목은 다음 실행에서 이어서 읽어요(pending).
"""
import html
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
OUT = ROOT / "docs" / "ownership.json"
CACHE = ROOT / "data" / "ownership_cache.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
TODAY = datetime.now(KST)
T0 = time.time()
BUDGET = float(sys.argv[sys.argv.index("--budget") + 1]) * 60 if "--budget" in sys.argv else 32 * 60
ONLY = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else None
B = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
DART = dict(B, Referer="https://dart.fss.or.kr/dsab007/main.do")
NQ = dict(B, Accept="application/json, text/plain, */*", Origin="https://www.nasdaq.com", Referer="https://www.nasdaq.com/")
GAP = 1.2           # DART 요청 사이 쉬는 시간(초)
KEEP_REPORTS = 5    # 종목마다 읽는 정기보고서 수(약 1년 반)
MAX_INSIDER = 20    # 종목마다 읽는 임원·주요주주 보고서 수(최근 1년 중 최신순)
MAX_BIG = 15        # 종목마다 읽는 대량보유 보고서 수(최근 2년)
REFRESH_DAYS = 3    # 공시 목록을 다시 확인하는 간격(감시 종목은 매번)
TRAIL = 120         # 외국인 지분율 등 하루 기록 보관(거래일)

_last = [0.0]
_fails = [0]
SESS = requests.Session()
SESS.headers.update(DART)


def num(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("%", "").replace("+", "").strip()
    s = s.replace("△", "-").replace("(", "-").replace(")", "") if re.fullmatch(r"[△(]?[\d.]+\)?", s) else s
    try:
        return float(s)
    except ValueError:
        return None


def first_num(s):
    m = re.search(r"-?[\d,]+(?:\.\d+)?", str(s or ""))
    return num(m.group(0)) if m else None


def clean(s):
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s).replace("\xa0", " ")).strip()


def norm_name(s):
    s = re.sub(r"\(주\)|㈜|주식회사|\s|\.|,", "", str(s or ""))
    return s.upper()


STATS = {"retry": 0, "fail": 0}


def dart_req(method, url, **k):
    """DART 는 빨리 읽으면 끊으니 간격을 두고, 끊기면 쉬었다가 다시"""
    # 연결을 하나로 이어 쓰고(keep-alive), 끊기면 점점 길게 쉬어요. 여러 번 이어서 끊기면 DART 가 잠시 막은 것이라 더 오래 쉬어요.
    for i in range(4):
        wait = GAP + min(_fails[0], 6) * 2 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = SESS.request(method, url, timeout=(10, 40), **k)
            _last[0] = time.time()
            r.raise_for_status()
            _fails[0] = max(0, _fails[0] - 1)
            return r
        except Exception as e:  # noqa: BLE001
            _last[0] = time.time()
            _fails[0] += 1
            STATS["retry"] += 1
            if i == 3:
                STATS["fail"] += 1
                raise
            print("  DART 재시도", str(e)[:60], flush=True)
            SESS.close()
            time.sleep(min(120, 15 * (2 ** i) + 10 * min(_fails[0], 6)))


# ---------------------------------------------------------------- DART 목록·문서
def search(name, start, types=(), pages=1, end=None, corp=None):
    """회사 이름으로 공시 목록. 이름이 정확히 같은 회사만. corp(DART 고유번호)를 주면 그 회사만 찾아서 이름은 견주지 않아요."""
    out, cik = [], corp
    for page in range(1, pages + 1):
        data = [("currentPage", str(page)), ("maxResults", "100"), ("maxLinks", "10"), ("sort", "date"), ("series", "desc"),
                ("textCrpNm", name), ("textCrpCik", cik or ""), ("startDate", start), ("endDate", end or TODAY.strftime("%Y%m%d"))]
        data += [("publicType", t) for t in types]
        t = dart_req("POST", "https://dart.fss.or.kr/dsab007/detailSearch.ax", data=data).text
        got = 0
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            m = re.search(r"rcpNo=(\d{14})", tr)
            if not m:
                continue
            cells = [clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) < 5:
                continue
            got += 1
            corp = re.sub(r"^(유|코|넥|기)\s+", "", cells[1])
            if not cik and norm_name(corp) != norm_name(name):
                continue
            out.append({"rcp": m.group(1), "t": re.sub(r"\s+", " ", cells[2]), "who": cells[3], "d": cells[4].replace(".", "-")})
        if got < 100:
            break
    return out


def doc_nodes(rcp):
    t = dart_req("GET", f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}").text
    out = []
    for m in re.finditer(r"node\d+\['text'\]\s*=\s*\"([^\"]*)\";.*?node\d+\['dcmNo'\]\s*=\s*\"(\d+)\";.*?node\d+\['eleId'\]\s*=\s*\"(\d+)\";"
                         r".*?node\d+\['offset'\]\s*=\s*\"(\d+)\";.*?node\d+\['length'\]\s*=\s*\"(\d+)\";", t, re.S):
        out.append({"t": clean(m.group(1)), "dcm": m.group(2), "ele": m.group(3), "off": m.group(4), "len": m.group(5)})
    if not out:  # 목차가 없는 짧은 문서
        dcm = re.search(r"node1\['dcmNo'\]\s*=\s*\"(\d+)\"", t) or re.search(r"dcmNo=(\d+)", t)
        if dcm:
            out.append({"t": "", "dcm": dcm.group(1), "ele": "0", "off": "0", "len": "0"})
    return out


def viewer(rcp, n, whole=False):
    off, ln = ("0", "0") if whole else (n["off"], n["len"])
    return dart_req("GET", f"https://dart.fss.or.kr/report/viewer.do?rcpNo={rcp}&dcmNo={n['dcm']}&eleId={n['ele']}"
                           f"&offset={off}&length={ln}&dtd=dart4.xsd").text


def blocks(h):
    """문서를 차례대로 ('p', 글) / ('t', [[칸..], ..]) 로"""
    out = []
    for m in re.finditer(r"<table\b.*?</table>|<p\b[^>]*>.*?</p>|<h\d\b[^>]*>.*?</h\d>", h, re.S | re.I):
        s = m.group(0)
        if s[:6].lower() == "<table":
            rows = []
            for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", s, re.S | re.I):
                cells = [clean(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
                if cells:
                    rows.append(cells)
            if rows:
                out.append(("t", rows))
        else:
            tx = clean(s)
            if tx:
                out.append(("p", tx))
    return out


def ymd(s):
    m = re.search(r"(\d{4})\s*[년.\-]\s*(\d{1,2})\s*[월.\-]\s*(\d{1,2})", str(s or ""))
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


KINDS = re.compile(r"^(보통주|우선주|종류주|의결권|.*우선주|기타)")


# ---------------------------------------------------------------- 정기보고서 읽기
def parse_holders(bl):
    """'VII. 주주에 관한 사항' -> 최대주주 표·5% 주주·소액주주·최대주주 변동"""
    d = {"major": [], "five": [], "changes": []}
    sec = ""
    for kind, v in bl:
        if kind == "p":
            if re.search(r"최대주주\s*및.*특수관계인.*(주식|소유)", v):
                sec = "major"
            elif re.search(r"최대주주\s*변동", v):
                sec = "chg"
            elif re.search(r"주식\s*소유\s*현황|주식의\s*분포", v):
                sec = "five"
            elif re.search(r"소액주주", v):
                sec = "minor"
            elif re.search(r"최대주주의\s*(주요경력|개요)|최대주주\s*관련|주가\s*및\s*주식거래", v):
                sec = ""
            continue
        rows = v
        flat = " ".join(" ".join(r) for r in rows)
        if not d.get("asof"):
            m = re.search(r"기준일\s*:?\s*\|?\s*(\d{4}년\s*\d{1,2}월\s*\d{1,2}일)", " | ".join(" | ".join(r) for r in rows))
            if m:
                d["asof"] = ymd(m.group(1))
        if (sec == "major" or re.search(r"관\s*계", flat) and re.search(r"기\s*말", flat)) and not d["major"]:
            last = None
            for r in rows:
                r0 = r[0].replace(" ", "")
                if r0 in ("계", "합계") and len(r) >= 6:
                    k = r[1]
                    if "보통" in k or k in ("-", ""):
                        d["tot"] = [num(r[2]), num(r[3]), num(r[4]), num(r[5])]
                    continue
                if r0 == "우선주" and d.get("tot") and len(r) >= 5:
                    continue
                if len(r) >= 7 and KINDS.match(r[2]) and num(r[5]) is not None:
                    last = (r[0], r[1])
                    d["major"].append([r[0], r[1], r[2], num(r[3]), num(r[4]), num(r[5]), num(r[6]), (r[7] if len(r) > 7 else "")[:40]])
                elif len(r) >= 5 and KINDS.match(r[0]) and last and num(r[3]) is not None:  # 이름 칸이 합쳐진 줄
                    d["major"].append([last[0], last[1], r[0], num(r[1]), num(r[2]), num(r[3]), num(r[4]), (r[5] if len(r) > 5 else "")[:40]])
                elif len(r) == 5 and KINDS.match(r[2]) and num(r[4]) is not None:  # 기말만 있는 양식
                    d["major"].append([r[0], r[1], r[2], None, None, num(r[3]), num(r[4]), ""])
            if d["major"]:
                sec = ""
            continue
        if sec == "chg" and re.search(r"변동일|변동\s*일자", flat) and not d["changes"]:
            for r in rows:
                dt = ymd(r[0]) if r else None
                if dt and len(r) >= 3:
                    d["changes"].append([dt, r[1], num(r[2]) if len(r) > 2 else None, num(r[3]) if len(r) > 3 else None, (r[4] if len(r) > 4 else "")[:60]])
            continue
        if re.search(r"5\s*%\s*이상\s*주주|우리사주", flat) and not d["five"]:
            for r in rows:
                c = [x for x in r if x != ""]
                if c and re.search(r"5\s*%\s*이상", c[0]):
                    c = c[1:]
                if not c:
                    continue
                if "우리사주" in c[0]:
                    if len(c) >= 3 and num(c[1]) is not None:
                        d["esop"] = [num(c[1]), num(c[2])]
                    elif len(c) >= 4 and num(c[2]) is not None:
                        d["esop"] = [num(c[2]), num(c[3])]
                    continue
                if len(c) >= 3 and num(c[1]) is not None and num(c[2]) is not None and num(c[2]) <= 100 and not re.search(r"주주명|구\s*분", c[0]):
                    d["five"].append([c[0], num(c[1]), num(c[2])])
            continue
        if re.search(r"소액주주", flat) and "minor" not in d:
            for r in rows:
                if r and r[0].replace(" ", "").startswith("소액주주") and len(r) >= 7 and num(r[1]) is not None:
                    d["minor"] = {"holders": num(r[1]), "all_holders": num(r[2]), "hp": num(r[3]), "shares": num(r[4]), "total": num(r[5]), "sp": num(r[6])}
    return d


def parse_shares(bl):
    """'주식의 총수 등' -> 발행·자기·유통 주식 (보통주)"""
    d = {}
    for kind, v in bl:
        if kind != "t":
            continue
        for r in v:
            if not r:
                continue
            k = re.sub(r"[\sⅠ-Ⅹ.]", "", r[0])
            val = num(r[1]) if len(r) > 1 else None
            if val is None:
                continue
            if k.startswith("발행주식의총수"):
                d["issued"] = val
            elif k.startswith("자기주식수"):
                d["treasury"] = val
            elif k.startswith("유통주식수"):
                d["float"] = val
            elif k.startswith("자기주식보유비율"):
                d["tp"] = val
        if d.get("issued") and "treasury" in d:
            break
    return d


def read_periodic(rep):
    nodes = doc_nodes(rep["rcp"])
    out = {"rcp": rep["rcp"], "t": rep["t"], "d": rep["d"]}
    n7 = next((n for n in nodes if re.search(r"주주에\s*관한\s*사항", n["t"])), None)
    if n7:
        out.update(parse_holders(blocks(viewer(rep["rcp"], n7))))
    n4 = next((n for n in nodes if re.search(r"주식의\s*총수", n["t"])), None)
    if n4 and "분기보고서" not in rep["t"]:
        out["shares"] = parse_shares(blocks(viewer(rep["rcp"], n4)))
    return out


# ---------------------------------------------------------------- 임원·주요주주 / 대량보유 보고서
def cat_reason(r, delta):
    if re.search(r"장내\s*매수", r):
        return "buy"
    if re.search(r"장내\s*매도", r):
        return "sell"
    if re.search(r"주식매수선택권|스톡옵션", r):
        return "option"
    if re.search(r"신규|선임|취임", r):
        return "new"
    if re.search(r"증여|상속", r):
        return "gift"
    if re.search(r"퇴임|해소|사임", r):
        return "leave"
    if re.search(r"상여|성과|보상|우리사주|배정", r):
        return "pay"
    if re.search(r"유상|무상|전환|신주|주식배당|분할|합병|감자|병합", r):
        return "corp"
    if re.search(r"시간외|장외|블록|매매|매수|매도", r):
        return "otc_buy" if (delta or 0) > 0 else "otc_sell"
    return "etc"


def read_insider(rep):
    nodes = doc_nodes(rep["rcp"])
    if not nodes:
        return None
    bl = blocks(viewer(rep["rcp"], nodes[0], whole=True))
    d = {"rcp": rep["rcp"], "d": rep["d"], "who": rep["who"], "tx": []}
    detail = False
    for kind, v in bl:
        if kind == "p":
            if re.search(r"세부\s*변동\s*내역", v) and not re.search(r"의결권", v):
                detail = True
            elif re.search(r"의결권의\s*세부", v):
                detail = False
            continue
        for r in v:
            r0 = r[0].replace(" ", "") if r else ""
            if r0 == "발행회사와의관계" and len(r) >= 5:
                d["reg"], d["pos"] = r[2], r[4]
            elif r0 == "주요주주" and len(r) >= 2 and r[1] not in ("-", ""):
                d["major"] = r[1]
            elif r0 in ("직전보고서", "이번보고서") and len(r) >= 4 and "pct" not in d.get(r0, {}):
                d[r0] = {"n": num(r[2]), "pct": num(r[3])}
            elif detail and len(r) >= 6 and ymd(r[1]) and not r0.startswith("합"):
                delta = num(r[4])
                if delta is None:
                    continue
                d["tx"].append([ymd(r[1]), r[0][:30], r[2][:12], delta, num(r[5]), first_num(r[6]) if len(r) > 6 else None, cat_reason(r[0], delta)])
        if d["tx"] and detail:
            detail = False
    pr, nw = d.pop("직전보고서", {}), d.pop("이번보고서", {})
    d["pct"] = [pr.get("pct"), nw.get("pct")]
    d["after"] = nw.get("n")
    return d


def read_big(rep):
    nodes = doc_nodes(rep["rcp"])
    if not nodes:
        return None
    bl = blocks(viewer(rep["rcp"], nodes[0]))
    d = {"rcp": rep["rcp"], "d": rep["d"], "who": rep["who"], "brief": "약식" in rep["t"]}
    label = ""
    for kind, v in bl:
        if kind == "p":
            if "약식" in v:
                d["brief"] = True
            continue
        for r in v:
            c = [x for x in r if x != ""]
            if not c:
                continue
            c0 = c[0].replace(" ", "")
            if c0 == "보고자:" and len(c) > 1 and not d.get("name"):
                d["name"] = re.sub(r"\s*위\s*대리인.*$", "", c[1])[:40]
            for i, x in enumerate(c):
                if x.replace(" ", "") == "발행회사와의관계" and i + 1 < len(c):
                    d["rel"] = c[i + 1][:20]
                if x.replace(" ", "") == "보고의무발생일:" and i + 1 < len(c):
                    d["event"] = ymd(c[i + 1])
            if c0 == "보고구분" and len(c) > 1:
                d["kind"] = c[1][:20]
            elif c0.startswith("보유주식등의수"):
                label = "hold"
            elif c0.startswith("주요계약체결주식등"):
                label = "pledge"
            elif c0.startswith("주요계약체결의결권"):
                label = "pvote"
            elif c0.startswith("의결권의수"):
                label = "vote"
            elif c0 in ("직전보고서", "이번보고서") and label and len(c) >= 3:
                d.setdefault(label, [None, None, None, None])
                j = 0 if c0 == "직전보고서" else 2
                d[label][j], d[label][j + 1] = num(c[1]), num(c[2])
            elif c0 == "보고사유" and len(c) > 1:
                d["why"] = c[1][:120]
            elif c0 == "보유목적" and len(c) > 1:
                d["aim"] = c[1][:20]
    if not d.get("aim"):
        d["aim"] = "단순투자" if d["brief"] else "경영권 영향"
    d.pop("pvote", None)
    return d


# ---------------------------------------------------------------- 지분 관련 공시 제목
EVENTS = [
    ("treasury_buy", "자사주 취득", r"자기주식\s*취득\s*(결정|신탁)|자기주식취득결과|자기주식\s*취득"),
    ("treasury_sell", "자사주 처분", r"자기주식\s*처분|자기주식처분"),
    ("burn", "자사주 소각", r"소각"),
    ("major_change", "최대주주 변경", r"최대주주\s*(의\s*)?변경|최대주주변경"),
    ("major_move", "최대주주 등 주식 변동", r"최대주주등\s*소유주식\s*변동|최대주주등소유주식변동"),
    ("pledge", "주식 담보·질권", r"담보|질권"),
    ("rights", "유상증자", r"유상증자"),
    ("bonus", "무상증자", r"무상증자"),
    ("cb_buyback", "전환사채 되사기", r"만기\s*전\s*(사채\s*)?취득|만기전취득"),
    ("cb", "전환사채·신주인수권", r"전환사채|신주인수권부사채|교환사채|전환청구권|신주인수권행사|전환가액"),
    ("option", "주식매수선택권", r"주식매수선택권"),
    ("lockup", "의무보유·보호예수", r"보호예수|의무보유|매각제한"),
    ("tender", "공개매수", r"공개매수"),
    ("plan", "임원·주요주주 거래계획", r"거래계획보고"),
]


def events_of(rows):
    out = []
    for r in rows:
        if re.search(r"대량보유|특정증권등소유상황|사업보고서|반기보고서|분기보고서", r["t"]):
            continue
        for k, lb, rx in EVENTS:
            if re.search(rx, r["t"]):
                out.append({"d": r["d"], "k": k, "lb": lb, "t": r["t"][:80], "who": r["who"][:30], "rcp": r["rcp"]})
                break
    return out


# ---------------------------------------------------------------- 한 종목 모으기 (국내)
def collect_kr(code, name, c, force=False):
    """c: 이 종목 캐시. 새 공시만 읽어 넣는다. 다 읽었으면 True"""
    today = TODAY.strftime("%Y%m%d")
    if force or c.get("listed") != today and (not c.get("listed") or (TODAY - datetime.fromisoformat(c["listed"]).replace(tzinfo=KST)).days >= REFRESH_DAYS):
        per = search(name, (TODAY - timedelta(days=560)).strftime("%Y%m%d"), ("A001", "A002", "A003"))
        dd = search(name, (TODAY - timedelta(days=730)).strftime("%Y%m%d"), ("D001", "D002"), pages=3)
        other = search(name, (TODAY - timedelta(days=730)).strftime("%Y%m%d"), ("B001", "C001", "C002", "E001", "E002", "E003", "E004", "E005",
                                                                                  "E006", "E009", "I001", "I002", "I003", "I004", "I005", "I006"), pages=2)
        c["per_list"] = [r for r in per if not r["t"].startswith("[")][:KEEP_REPORTS] or per[:KEEP_REPORTS]
        c["ins_list"] = [r for r in dd if "특정증권" in r["t"]]
        c["big_list"] = [r for r in dd if "대량보유" in r["t"]]
        c["events"] = events_of(other + [r for r in dd if "거래계획" in r["t"]])
        c["listed"] = TODAY.strftime("%Y-%m-%d")
        c["n_ins_1y"] = sum(1 for r in c["ins_list"] if r["d"] >= (TODAY - timedelta(days=365)).strftime("%Y-%m-%d"))
    c.setdefault("rep", {})
    c.setdefault("ins", {})
    c.setdefault("big", {})
    jobs = [("rep", r, read_periodic) for r in c.get("per_list", []) if r["rcp"] not in c["rep"]]
    y1 = (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")
    jobs += [("big", r, read_big) for r in c.get("big_list", [])[:MAX_BIG] if r["rcp"] not in c["big"]]
    jobs += [("ins", r, read_insider) for r in [x for x in c.get("ins_list", []) if x["d"] >= y1][:MAX_INSIDER] if r["rcp"] not in c["ins"]]
    for key, r, fn in jobs:
        if time.time() - T0 > BUDGET:
            return False
        try:
            c[key][r["rcp"]] = fn(r) or {"rcp": r["rcp"], "fail": 1}
        except Exception as e:  # noqa: BLE001
            print("  읽기 실패", name, r["t"][:30], str(e)[:80], flush=True)
            c[key][r["rcp"]] = {"rcp": r["rcp"], "d": r["d"], "fail": 1}
    keep_r = {r["rcp"] for r in c.get("per_list", [])}
    c["rep"] = {k: v for k, v in c["rep"].items() if k in keep_r}
    keep_b = {r["rcp"] for r in c.get("big_list", [])}
    c["big"] = {k: v for k, v in c["big"].items() if k in keep_b}
    keep_i = {r["rcp"] for r in c.get("ins_list", [])}
    c["ins"] = {k: v for k, v in c["ins"].items() if k in keep_i}
    c["done"] = TODAY.strftime("%Y-%m-%d")
    return True



# ---------------------------------------------------------------- OpenDART (DART_API_KEY 가 있을 때, 2026-12-08)
# GitHub 러너에서 DART 웹 화면은 연결이 자주 끊겨요. 공식 API 는 표를 바로 주고 하루 2만 번까지 무료라
# 키가 있으면 목록·최대주주 표·소액주주·주식 총수·5% 보고·임원 보고를 API 로 받고,
# 임원 보고의 '왜 샀나/팔았나(장내매수·스톡옵션 등)'만 최신 몇 건을 웹 화면에서 읽어요.
DKEY = os.environ.get("DART_API_KEY", "").strip()
OD = "https://opendart.fss.or.kr/api/"
RCODE = {"03": "11013", "06": "11012", "09": "11014", "12": "11011"}


def od(path, **params):
    for i in range(3):
        try:
            r = requests.get(OD + path, params=dict(params, crtfc_key=DKEY), headers=B, timeout=(10, 60))
            r.raise_for_status()
            STATS["api"] = STATS.get("api", 0) + 1
            if path.endswith(".json"):
                j = r.json()
                st = j.get("status")
                if st == "013":  # 자료 없음
                    return []
                if st == "020":  # 하루 한도 넘음
                    raise RuntimeError("OpenDART 하루 한도")
                if st != "000":
                    raise RuntimeError(f"OpenDART {st} {j.get('message')}")
                return j.get("list") or []
            return r.content
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            if i == 2:
                raise
            print("  OpenDART 재시도", str(e)[:60], flush=True)
            time.sleep(5 * (i + 1))


def corp_codes(cache):
    """종목코드 -> DART 고유번호 (일주일에 한 번 새로 받음)"""
    cc = cache.get("corp") or {}
    if cc.get("d") and (TODAY - datetime.fromisoformat(cc["d"]).replace(tzinfo=KST)).days < 7 and cc.get("map"):
        return cc["map"]
    import io  # noqa: PLC0415
    import zipfile  # noqa: PLC0415
    z = zipfile.ZipFile(io.BytesIO(od("corpCode.xml")))
    x = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    mp = {}
    for blk in re.findall(r"<list>(.*?)</list>", x, re.S):
        cc = re.search(r"<corp_code>\s*(\d+)\s*</corp_code>", blk)
        sc = re.search(r"<stock_code>\s*(\d{6})\s*</stock_code>", blk)
        if cc and sc:
            mp[sc.group(1)] = cc.group(1)
    cache["corp"] = {"d": TODAY.strftime("%Y-%m-%d"), "map": mp}
    return mp


def od_list(cc, start, ty, pages=3):
    out = []
    for p in range(1, pages + 1):
        L = od("list.json", corp_code=cc, bgn_de=start, end_de=TODAY.strftime("%Y%m%d"), pblntf_ty=ty, page_no=p, page_count=100)
        out += [{"rcp": r["rcept_no"], "t": re.sub(r"\s+", " ", r.get("report_nm", "")).strip(), "who": r.get("flr_nm", ""),
                 "d": f"{r['rcept_dt'][:4]}-{r['rcept_dt'][4:6]}-{r['rcept_dt'][6:]}"} for r in L]
        if len(L) < 100:
            break
    return out


def od_periodic(cc, rep):
    m = re.search(r"\((\d{4})\.(\d{2})\)", rep["t"])
    if not m or m.group(2) not in RCODE:
        return None
    y, rc = m.group(1), RCODE[m.group(2)]
    out = {"rcp": rep["rcp"], "t": rep["t"], "d": rep["d"], "major": [], "changes": [], "five": [], "api": 1}
    for r in od("hyslrSttus.json", corp_code=cc, bsns_year=y, reprt_code=rc):
        nm = (r.get("nm") or "").strip()
        out["asof"] = out.get("asof") or (r.get("stlm_dt") or "")[:10] or None
        row = [nm, r.get("relate") or "", r.get("stock_knd") or "", num(r.get("bsis_posesn_stock_co")), num(r.get("bsis_posesn_stock_qota_rt")),
               num(r.get("trmend_posesn_stock_co")), num(r.get("trmend_posesn_stock_qota_rt")), (r.get("rm") or "")[:40]]
        if nm.replace(" ", "") in ("계", "합계", "총계"):
            if "보통" in row[2] or row[2] in ("", "-") or "tot" not in out:
                out["tot"] = row[3:7]
        elif row[5] is not None:
            out["major"].append(row)
    for r in od("hyslrChgSttus.json", corp_code=cc, bsns_year=y, reprt_code=rc):
        if not ymd(r.get("change_on")) and (r.get("mxmm_shrholdr_nm") or "-").strip() in ("-", ""):
            out["nochg"] = 1  # '-' 한 줄 = 이 기간엔 바뀐 적 없음
            continue
        out["changes"].append([ymd(r.get("change_on")) or r.get("change_on"), r.get("mxmm_shrholdr_nm"), num(r.get("posesn_stock_co")), num(r.get("qota_rt")), (r.get("change_cause") or "")[:60]])
    for r in od("mrhlSttus.json", corp_code=cc, bsns_year=y, reprt_code=rc):
        if "소액" in (r.get("se") or ""):
            out["minor"] = {"holders": num(r.get("shrholdr_co")), "all_holders": num(r.get("shrholdr_tot_co")), "hp": num(r.get("shrholdr_rate")),
                            "shares": num(r.get("hold_stock_co")), "total": num(r.get("stock_tot_co")), "sp": num(r.get("hold_stock_rate"))}
    if rc in ("11011", "11012"):
        for r in od("stockTotqySttus.json", corp_code=cc, bsns_year=y, reprt_code=rc):
            if "보통" in (r.get("se") or ""):
                out["shares"] = {"issued": num(r.get("istc_totqy")), "treasury": num(r.get("tesstk_co")), "float": num(r.get("distb_stock_co"))}
                if out["shares"]["issued"] and out["shares"]["treasury"] is not None:
                    out["shares"]["tp"] = round(out["shares"]["treasury"] / out["shares"]["issued"] * 100, 2)
    if not out.get("asof"):
        out["asof"] = f"{y}-{m.group(2)}-{'31' if m.group(2) in ('03', '12') else '30'}"
    return out


def collect_kr_api(code, name, c, cmap, force=False):
    cc = cmap.get(code)
    if not cc:
        return collect_kr(code, name, c, force)
    c["cc"] = cc
    today = TODAY.strftime("%Y-%m-%d")
    if force or c.get("listed") != today and (not c.get("listed") or (TODAY - datetime.fromisoformat(c["listed"]).replace(tzinfo=KST)).days >= REFRESH_DAYS):
        start2 = (TODAY - timedelta(days=730)).strftime("%Y%m%d")
        per = od_list(cc, (TODAY - timedelta(days=560)).strftime("%Y%m%d"), "A", 1)
        dd = od_list(cc, start2, "D", 5)
        other = od_list(cc, start2, "B", 1) + od_list(cc, start2, "I", 3) + od_list(cc, start2, "E", 1) + od_list(cc, start2, "C", 1)
        c["per_list"] = [r for r in per if re.search(r"(사업|반기|분기)보고서", r["t"]) and not r["t"].startswith("[")][:KEEP_REPORTS]
        c["ins_list"] = [r for r in dd if "특정증권" in r["t"]]
        c["big_list"] = [r for r in dd if "대량보유" in r["t"]]
        c["events"] = events_of(other + [r for r in dd if "거래계획" in r["t"]])
        c["n_ins_1y"] = sum(1 for r in c["ins_list"] if r["d"] >= (TODAY - timedelta(days=365)).strftime("%Y-%m-%d"))
        # 5% 보고·임원 보고 숫자는 API 가 한 번에 줌
        c["big_api"] = [{"rcp": r["rcept_no"], "d": ymd(r.get("rcept_dt")) or r.get("rcept_dt"), "who": r.get("repror"), "kind": r.get("report_tp"),
                         "n": num(r.get("stkqy")), "dn": num(r.get("stkqy_irds")), "pct": num(r.get("stkrt")), "dp": num(r.get("stkrt_irds")),
                         "ctr": num(r.get("ctr_stkrt")), "why": (r.get("report_resn") or "")[:120]} for r in od("majorstock.json", corp_code=cc)]
        c["ins_api"] = [{"rcp": r["rcept_no"], "d": ymd(r.get("rcept_dt")) or r.get("rcept_dt"), "who": r.get("repror"), "pos": r.get("isu_exctv_ofcps") or "",
                         "major": r.get("isu_main_shrholdr") or "", "n": num(r.get("sp_stock_lmp_cnt")), "dn": num(r.get("sp_stock_lmp_irds_cnt")),
                         "pct": num(r.get("sp_stock_lmp_rate"))} for r in od("elestock.json", corp_code=cc)
                        if (ymd(r.get("rcept_dt")) or "") >= (TODAY - timedelta(days=730)).strftime("%Y-%m-%d")]
        c["listed"] = today
    c.setdefault("rep", {})
    c.setdefault("ins", {})
    for r in c.get("per_list", []):
        if r["rcp"] not in c["rep"] or c["rep"][r["rcp"]].get("fail"):
            try:
                c["rep"][r["rcp"]] = od_periodic(cc, r) or {"rcp": r["rcp"], "fail": 1}
            except Exception as e:  # noqa: BLE001
                print("  API 실패", name, r["t"][:20], str(e)[:80], flush=True)
                if "한도" in str(e):
                    raise
    keep_r = {r["rcp"] for r in c.get("per_list", [])}
    c["rep"] = {k: v for k, v in c["rep"].items() if k in keep_r}
    # 대량보유 -> 기존 형식(big)으로
    c["big"] = {b["rcp"]: {"rcp": b["rcp"], "d": b["d"], "event": b["d"], "who": b["who"], "name": b["who"], "kind": b["kind"],
                           "hold": [None, round(b["pct"] - (b["dp"] or 0), 2) if b["pct"] is not None else None, b["n"], b["pct"]],
                           "pledge": [None, None, None, b["ctr"]] if b["ctr"] else None, "why": b["why"], "rel": "", "aim": "", "api": 1}
                for b in c.get("big_api", [])}
    # 임원 보고: 최신 몇 건은 웹 화면에서 사고판 이유까지, 나머지는 API 증감만
    y1 = (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")
    for r in [x for x in c.get("ins_list", []) if x["d"] >= y1][:8]:
        if r["rcp"] in c["ins"] and not c["ins"][r["rcp"]].get("fail"):
            continue
        if time.time() - T0 > BUDGET or _fails[0] >= 6:
            break
        try:
            c["ins"][r["rcp"]] = read_insider(r) or {"rcp": r["rcp"], "fail": 1}
        except Exception as e:  # noqa: BLE001
            print("  웹 읽기 실패(API 값으로 대신)", name, str(e)[:60], flush=True)
    for a in c.get("ins_api", []):
        if a["rcp"] not in c["ins"] or c["ins"][a["rcp"]].get("fail"):
            c["ins"][a["rcp"]] = {"rcp": a["rcp"], "d": a["d"], "who": a["who"], "pos": a["pos"], "major": a["major"], "api": 1,
                                  "pct": [None, a["pct"]], "after": a["n"],
                                  "tx": [[a["d"], "보유 증감(사유는 공시 원문)", "", a["dn"], a["n"], None, "net"]] if a["dn"] else []}
    keep_i = {a["rcp"] for a in c.get("ins_api", [])} | {r["rcp"] for r in c.get("ins_list", [])}
    c["ins"] = {k: v for k, v in c["ins"].items() if k in keep_i}
    try:
        collect_dec(c, cc)
    except RuntimeError as e:
        if "한도" in str(e):
            raise
    c["done"] = today
    return True

# ---------------------------------------------------------------- 증자·사채·자사주 결정 공시 (OpenDART 주요사항보고서)
# 공시 제목으로 어떤 결정이 있었는지 보고, 있는 종류만 API 로 숫자(목적·규모·가격)를 받아요.
DEC_API = [
    ("rights", "piicDecsn.json", r"유상증자\s*결정|유상증자결정"),
    ("bonus", "fricDecsn.json", r"무상증자\s*결정|무상증자결정"),
    ("both", "pifricDecsn.json", r"유무상증자\s*결정|유무상증자결정"),
    ("cb", "cvbdIsDecsn.json", r"전환사채권?\s*발행\s*결정|전환사채권발행결정"),
    ("bw", "bdwtIsDecsn.json", r"신주인수권부사채권?\s*발행\s*결정|신주인수권부사채권발행결정"),
    ("eb", "exbdIsDecsn.json", r"교환사채권?\s*발행\s*결정|교환사채권발행결정"),
    ("tbuy", "tsstkAqDecsn.json", r"자기주식\s*취득\s*결정|자기주식취득결정"),
    ("tsell", "tsstkDpDecsn.json", r"자기주식\s*처분\s*결정|자기주식처분결정"),
    ("tbuy_tr", "tsstkAqTrctrCnsDecsn.json", r"자기주식취득\s*신탁계약\s*체결|신탁계약체결\s*결정"),
    ("cut", "crDecsn.json", r"감자\s*결정|감자결정"),
]
FDPP = {"fdpp_fclt": "시설", "fdpp_bsninh": "영업 양수", "fdpp_op": "운영", "fdpp_dtrp": "빚 갚기", "fdpp_ocsa": "다른 회사 주식 사기", "fdpp_etc": "기타"}


def _n(r, *keys):
    for k in keys:
        v = num(r.get(k))
        if v is not None:
            return v
    return None


def _pick(r, rx):
    """이름이 rx 에 맞는 첫 숫자 칸(필드 이름이 조금씩 달라도 읽게)"""
    for k, v in r.items():
        if re.search(rx, k):
            x = num(v)
            if x is not None:
                return x
    return None


def dec_row(kind, r):
    d = r.get("rcept_no", "")[:8]
    o = {"k": kind, "rcp": r.get("rcept_no"), "d": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""}
    use = [[lb, round(num(r.get(k)) / 1e8, 1)] for k, lb in FDPP.items() if (num(r.get(k)) or 0) > 0]
    if use:
        o["use"] = use
    if kind == "both":  # 유무상증자: 유상 몫(piic_*)을 기본 칸으로, 무상 1주당 배정(fric_*)은 per 로
        r = dict(r, **{k[5:]: v for k, v in r.items() if k.startswith("piic_")}, nstk_ascnt_ps_ostk=r.get("fric_nstk_ascnt_ps_ostk"))
        use = [[lb, round(num(r.get(k)) / 1e8, 1)] for k, lb in FDPP.items() if (num(r.get(k)) or 0) > 0]
        if use:
            o["use"] = use
    if kind in ("rights", "bonus", "both"):
        o["n"] = (_n(r, "nstk_ostk_cnt") or 0) + (_n(r, "nstk_estk_cnt") or 0) or None
        o["base"] = _n(r, "bfic_tisstk_ostk")
        if o["n"] and o["base"]:
            o["dil"] = round(o["n"] / o["base"] * 100, 2)
        o["how"] = clean(r.get("ic_mthn") or "")[:30]
        o["per"] = _n(r, "nstk_ascnt_ps_ostk")  # 무상: 1주당 새 주식
        o["amt"] = round(sum(u[1] for u in use), 1) if use else None
        o["px"] = _pick(r, r"^(nstk_)?is(s)?prc|ispr")
    elif kind in ("cb", "bw", "eb"):
        o["amt"] = round((_n(r, "bd_fta") or 0) / 1e8, 1) or None
        o["px"] = _n(r, "cv_prc", "ex_prc", "nstk_isstk_prc") or _pick(r, r"(cv|ex)_?prc$")
        o["n"] = _n(r, "cvisstk_cnt", "nstk_isstk_cnt", "extg_stkcnt")
        o["dil"] = _n(r, "cvisstk_tisstk_vs", "nstk_isstk_tisstk_vs", "extg_tisstk_vs") or _pick(r, r"tisstk_vs$")
        o["how"] = clean(r.get("bdis_mthn") or "")[:20]
        o["rate"] = _n(r, "bd_intr_ex")
        o["ytm"] = _n(r, "bd_intr_sf")
        o["floor"] = _n(r, "act_mktprcfl_cvprc_lwtrsprc", "act_mktprcfl_isprc_lwtrsprc") or _pick(r, r"lwtrsprc$")
        o["from"] = ymd(r.get("cvrqpd_bgd") or r.get("expd_bgd") or r.get("exrqpd_bgd") or "") or ""
        o["mat"] = ymd(r.get("bd_mtd") or "") or ""
        o["what"] = clean(r.get("extg") or "")[:30]
    elif kind in ("tbuy", "tsell", "tbuy_tr"):
        o["n"] = _pick(r, r"^(aq|dp)pln_stk_ostk$")
        o["amt"] = round((_pick(r, r"^(aq|dp)pln_prc_ostk$") or _n(r, "ctr_prc") or 0) / 1e8, 1) or None
        o["why"] = clean(r.get("aq_pp") or r.get("dp_pp") or r.get("ctr_pp") or "")[:80]
        o["how"] = clean(r.get("aq_mth") or r.get("dp_mth") or "")[:30]
    elif kind == "cut":
        o["dil"] = _n(r, "cr_rt_ostk")
        o["why"] = clean(r.get("cr_rs") or "")[:80]
        o["how"] = clean(r.get("cr_mth") or "")[:30]
    return {k: v for k, v in o.items() if v not in (None, "", [])}


def collect_dec(c, cc):
    """이 종목의 결정 공시 숫자. 목록을 새로 본 날에만 다시 받음."""
    if not cc or c.get("dec_d") and c.get("dec_d") == c.get("listed"):
        return
    titles = " / ".join(e.get("t", "") for e in c.get("events", []))
    start = (TODAY - timedelta(days=730)).strftime("%Y%m%d")
    out = []
    for kind, path, rx in DEC_API:
        if not re.search(rx, titles):
            continue
        try:
            rows = od(path, corp_code=cc, bgn_de=start, end_de=TODAY.strftime("%Y%m%d"))
        except RuntimeError as e:
            if "한도" in str(e):
                raise
            print("  결정 공시 API 실패", path, str(e)[:60], flush=True)
            continue
        if rows and not DEC_KEYS.get(path):
            DEC_KEYS[path] = sorted(rows[0].keys())
            print("  필드", path, ",".join(DEC_KEYS[path]), flush=True)
        out += [dec_row(kind, r) for r in rows]
    c["dec"] = sorted(out, key=lambda x: x.get("d", ""), reverse=True)
    c["dec_d"] = c.get("listed")


DEC_KEYS = {}


def dec_insight(x, px_now, issued):
    """결정 하나 -> 왜 했나(목적)·규모·가격 차이·주가에 줄 수 있는 영향(일반적인 경향, 참고용)"""
    k = x["k"]
    why, lv, pts = [], 0, []
    use = x.get("use") or []
    tot = sum(u[1] for u in use) or 0
    main = max(use, key=lambda u: u[1])[0] if use else ""
    if use:
        why.append("자금 쓰임: " + ", ".join(f"{u[0]} {u[1]:,.0f}억({u[1] / tot * 100:.0f}%)" for u in sorted(use, key=lambda u: -u[1])))
    dil = x.get("dil")
    if dil is None and x.get("n") and issued:
        dil = round(x["n"] / issued * 100, 2)
    if k in ("rights", "both"):
        how = x.get("how", "")
        if "제3자" in how:
            pts.append(["±", "제3자배정: 정해진 투자자가 새 주식을 사요. 전략적 투자자(대기업·관련 회사)면 좋은 신호로 보기도 하지만, 보통 1년 보호예수 뒤 팔 수 있는 물량이 돼요."])
        elif "주주배정" in how:
            pts.append(["-", "주주배정: 기존 주주에게 싸게(보통 10~25% 할인) 살 권리를 줘요. 참여하지 않으면 지분이 줄고, 할인 발행가와 권리락 때문에 주가가 눌리기 쉬워요."])
        elif "공모" in how:
            pts.append(["-", "일반공모: 누구나 청약해요. 할인 발행이라 발표 직후 하락 압력이 큰 편이에요."])
        if main in ("빚 갚기", "운영"):
            pts.append(["-", f"주된 목적이 '{main} 자금'이에요. 돈이 모자라 메우는 것으로 읽히면 시장 반응이 나쁜 편이에요."])
        elif main in ("시설", "다른 회사 주식 사기", "영업 양수"):
            pts.append(["+", f"주된 목적이 '{main} 자금'이에요. 성장 투자로 보면 시장이 덜 부정적이고, 투자 성과가 나오면 길게는 도움이 돼요."])
    elif k == "bonus":
        pts.append(["±", "무상증자는 회사 돈(잉여금)을 주식으로 바꿔 나눠 주는 것이라 회사 가치는 그대로예요. 주식 수만큼 값이 나뉘어(권리락) 내 재산도 그대로예요."])
        pts.append(["+", "주식 수가 늘어 거래가 쉬워지고, '돈이 넉넉하다'는 신호로 받아들여 발표 뒤 단기간 오르는 일이 많아요. 다만 권리락 뒤 새 주식이 상장되는 날 전후로 다시 빠지는 경우도 흔해요."])
        if x.get("per"):
            why.append(f"1주당 새 주식 {x['per']:g}주")
    elif k in ("cb", "bw", "eb"):
        nm = {"cb": "전환사채(CB)", "bw": "신주인수권부사채(BW)", "eb": "교환사채(EB)"}[k]
        if k == "eb":
            pts.append(["±", f"{nm}는 회사가 이미 가진 주식(자사주 등)으로 바꿔 주는 채권이라 새 주식은 안 생기지만, 바뀐 주식이 시장에 나올 수 있어요."])
        else:
            pts.append(["-", f"{nm}는 나중에 주식으로 바뀔 수 있는 채권이에요. 주가가 바꾸는 가격보다 높아지면 주식으로 바꿔 팔 물량(오버행)이 돼서 오름폭을 누르곤 해요."])
        if "사모" in x.get("how", ""):
            pts.append(["-", "사모 발행: 정해진 몇몇 투자자에게 발행해요. 코스닥 중소형사에서 자금 사정이 넉넉지 않을 때 많이 써요."])
        if x.get("floor") and x.get("px"):
            pts.append(["-", f"주가가 내리면 바꾸는 가격을 최저 {x['floor']:,.0f}원(지금 정한 값의 {x['floor'] / x['px'] * 100:.0f}%)까지 낮출 수 있어요(리픽싱). 낮아지면 바뀌는 주식 수가 늘어요."])
        if x.get("rate") is not None and x.get("ytm") is not None and x["rate"] <= 1 and x["ytm"] <= 3:
            pts.append(["", f"이자가 거의 없어요(표면 {x['rate']:g}%, 만기 {x['ytm']:g}%). 투자자는 이자보다 주가가 올라 주식으로 바꾸는 이익을 노린다는 뜻이에요."])
        if x.get("from"):
            pts.append(["", f"{x['from']}부터 주식으로 바꿀 수 있어요. 이 날짜 전후로 물량 부담이 생길 수 있어요."])
    elif k in ("tbuy", "tbuy_tr"):
        pts.append(["+", "자사주를 사면 시장의 주식이 줄고, 회사가 '지금 주가가 싸다'고 보는 신호로 읽혀 대체로 좋게 받아들여요. 사서 소각까지 하면 효과가 더 커요."])
        if x.get("why"):
            why.append(f"목적: {x['why']}")
    elif k == "tsell":
        pts.append(["-", "자사주를 팔면 시장에 주식이 다시 나와요. 임직원 보상용이면 영향이 작고, 대량으로 팔거나 교환사채에 쓰면 부담이 돼요."])
        if x.get("why"):
            why.append(f"목적: {x['why']}")
    elif k == "cut":
        pts.append(["-", "감자는 주식 수를 줄여요. 손실을 털어 내는 무상감자는 보통 큰 악재로 받아들여요(대개 재무가 어렵다는 뜻)."])
        if x.get("why"):
            why.append(f"이유: {x['why']}")
    # 크기(새로 늘어날 수 있는 주식이 지금 주식의 몇 %인가)
    if dil is not None and k in ("rights", "both", "cb", "bw"):
        lv = 1 if dil < 3 else 2 if dil < 10 else 3 if dil < 20 else 4
        pts.insert(0, ["-" if lv >= 2 else "", f"늘어날 수 있는 주식이 지금 주식의 {dil:.1f}%예요({['', '작은 편', '보통', '큰 편', '아주 큰 편'][lv]})."])
    if x.get("px") and px_now and k in ("rights", "both", "cb", "bw", "eb"):
        gap = (px_now / x["px"] - 1) * 100
        tag = "지금 주가가 더 높아 바꾸거나 판 쪽이 이익을 보는 자리" if gap > 0 else "지금 주가가 더 낮아 당장은 주식으로 바꿀 이유가 적은 자리"
        why.append(f"발행·전환 가격 {x['px']:,.0f}원, 지금 주가 {px_now:,.0f}원({gap:+.0f}%): {tag}")
        if gap > 0 and k in ("cb", "bw", "eb"):
            pts.append(["-", "지금 주가가 바꾸는 가격보다 높아서 언제든 주식으로 바꿔 팔 수 있는 물량이에요."])
    impact = {"rights": "하락 압력", "both": "상황 따라", "bonus": "단기 관심↑", "cb": "하락 압력", "bw": "하락 압력", "eb": "물량 부담",
              "tbuy": "주가 받침", "tbuy_tr": "주가 받침", "tsell": "물량 부담", "cut": "큰 악재"}[k]
    if k in ("rights", "cb", "bw") and lv == 1:
        impact = "영향 작음"
    return {"why": why, "pts": pts, "impact": impact, "lv": lv, "dil": dil}


# ---------------------------------------------------------------- 계산
def month(d):
    return d[:7]


def steady(months, total=12):
    """달마다 +1/-1/0 -> 꾸준한 흐름 판단. 최근 total달 중 같은 쪽 달 수"""
    pos = sum(1 for v in months if v > 0)
    neg = sum(1 for v in months if v < 0)
    return pos, neg


def flow_label(pos, neg, n=12, need=6):
    if pos >= need and pos >= neg * 2:
        return "꾸준히 매수"
    if neg >= need and neg >= pos * 2:
        return "꾸준히 매도"
    if pos >= 3 and neg == 0:
        return "매수 쪽"
    if neg >= 3 and pos == 0:
        return "매도 쪽"
    if pos and not neg:
        return "가끔 매수"
    if neg and not pos:
        return "가끔 매도"
    if pos or neg:
        return "엇갈림"
    return "거래 없음"


def months_back(n):
    y, m = TODAY.year, TODAY.month
    out = []
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def investor_flows(code, hist):
    """whobuys 하루 기록 [날짜, 외국인억, 기관억, 개인억, 외국인지분율, 종가, (추정)] -> 달별 순매수·지분율 흐름"""
    if not hist:
        return None
    by = defaultdict(lambda: [0.0, 0.0, 0.0])
    for r in hist:
        mo = f"{r[0][:4]}-{r[0][4:6]}"
        for k in range(3):
            by[mo][k] += r[k + 1] or 0
    ms = [m for m in months_back(12) if m in by]
    out = {"months": ms, "f": [round(by[m][0], 1) for m in ms], "o": [round(by[m][1], 1) for m in ms], "i": [round(by[m][2], 1) for m in ms]}
    for k, nm in ((0, "f"), (1, "o")):
        p, n = steady([by[m][k] for m in ms])
        out[nm + "_lab"] = flow_label(p, n, len(ms), need=max(4, len(ms) // 2 + 1))
        out[nm + "_pn"] = [p, n]
    fr = [(r[0], r[4]) for r in hist if r[4] is not None]
    if fr:
        out["fr_now"] = fr[-1][1]
        out["fr_trail"] = [[f"{d[:4]}-{d[4:6]}-{d[6:8]}", v] for d, v in fr[-TRAIL:]][::-3][::-1]
        for lb, n in (("1m", 21), ("3m", 63), ("6m", 126), ("1y", 250)):
            if len(fr) > n:
                out["fr_" + lb] = round(fr[-1][1] - fr[-1 - n][1], 2)
    out["days"] = len(hist)
    out["since"] = f"{hist[0][0][:4]}-{hist[0][0][4:6]}-{hist[0][0][6:8]}"
    return out


def build_kr(code, name, c, flows, nps, px_now=None):
    reps = sorted([r for r in c.get("rep", {}).values() if not r.get("fail")], key=lambda r: r.get("asof") or r["d"], reverse=True)
    for r in reps:  # '계' 줄이 비어 있으면(OpenDART 일부 회사) 보통주 줄을 더해서
        if r.get("major") and (not r.get("tot") or r["tot"][3] is None):
            rows = [m for m in r["major"] if not re.search(r"우선|종류", m[2] or "")]
            sm = lambda k: round(sum(m[k] or 0 for m in rows), 2) if any(m[k] is not None for m in rows) else None  # noqa: E731
            r["tot"] = [sm(3), sm(4), sm(5), sm(6)]
    o = {"code": code, "name": name, "mk": "kr"}
    if not reps and not c.get("big") and not c.get("ins"):
        return None
    # 최대주주 지분 흐름: 보고서마다 기말(지금) + 가장 오래된 보고서의 기초
    trend = {}
    for r in reps:
        if r.get("tot") and r.get("asof") and r["tot"][3] is not None:
            trend[r["asof"]] = [r["tot"][3], r["rcp"], "정기보고서"]
            if r["tot"][1] is not None:
                y0 = f"{int(r['asof'][:4]) - 1}-12-31"
                trend.setdefault(y0, [r["tot"][1], r["rcp"], "정기보고서(기초)"])
    latest = next((r for r in reps if r.get("major")), None)
    share_rep = next((r for r in reps if (r.get("shares") or {}).get("issued")), None)
    five_rep = next((r for r in reps if r.get("five") or r.get("minor")), None)
    bigs = sorted([b for b in c.get("big", {}).values() if not b.get("fail")], key=lambda b: b.get("event") or b["d"])
    # API 로 받은 5% 보고는 '발행회사와의 관계'가 없어서, 최대주주 표에 있는 이름이면 최대주주 쪽으로 봐요
    mj_names = {norm_name(m[0]) for m in (latest or {}).get("major", [])}
    boss_nm = next((norm_name(m[0]) for m in (latest or {}).get("major", []) if re.search(r"본인", m[1] or "")), None)
    for b in bigs:
        if b.get("api"):
            # 최대주주 본인 보고만 '최대주주'(특수관계인 각자 보고까지 더하면 같은 변화를 두 번 셈)
            b["rel"] = "최대주주" if boss_nm and norm_name(b.get("who")) == boss_nm else "최대주주 측" if norm_name(b.get("who")) in mj_names else ""
    # 대량보유 보고서 중 최대주주 쪽 보고 -> 지분 흐름 사이사이 점
    # 정기보고서 뒤에 나온 최대주주 쪽 5% 보고만 덧붙여요(보고서마다 잠재주식 포함 여부가 달라 중간 점은 섞지 않음).
    # 주식만 센 '의결권' 비율이 있으면 그것을, 없으면 '주식등' 비율을 써요.
    # 5% 보고는 잠재주식(전환사채 등)까지 세는 등 기준이 달라 값을 그대로 쓰지 않고, 보고서의 '직전 → 이번' 변화만 정기보고서 값에 더해요.
    last_asof = max([d for d in trend] or [""])
    run = trend[last_asof][0] if last_asof else None
    for b in bigs:
        r = b.get("vote") if (b.get("vote") or [None] * 4)[3] is not None and (b.get("vote") or [None] * 4)[1] is not None else b.get("hold") or [None] * 4
        when = b.get("event") or b["d"]
        if re.fullmatch(r"최대주주|최대주주 본인|본인", (b.get("rel") or "").strip()) and run is not None and when > last_asof and r[1] is not None and r[3] is not None:
            run = round(run + r[3] - r[1], 2)
            trend[when] = [run, b["rcp"], f"5% 보고 변화 반영({r[1]}→{r[3]}%)"]
    tr = sorted([[d, v[0], v[1], v[2]] for d, v in trend.items()])
    o["trend"] = tr
    if latest:
        o["asof"] = latest.get("asof")
        o["src"] = {"t": latest["t"], "rcp": latest["rcp"]}
        rows = [m for m in latest["major"] if "보통" in m[2] or not re.search(r"우선|종류", m[2])]
        agg = defaultdict(lambda: [None, 0.0, 0.0, 0.0, 0.0, ""])
        for m in rows:
            a = agg[m[0]]
            a[0] = a[0] or m[1]
            a[1] += m[3] or 0
            a[2] += m[4] or 0
            a[3] += m[5] or 0
            a[4] += m[6] or 0
            a[5] = a[5] or m[7]
        o["major"] = sorted([[k, v[0], round(v[3]), round(v[4], 2), round(v[4] - v[2], 2) if v[1] or v[2] else None, v[5]] for k, v in agg.items()],
                            key=lambda x: -x[3])
        boss = next((m for m in latest["major"] if re.search(r"본인", m[1])), latest["major"][0] if latest["major"] else None)
        o["boss"] = boss[0] if boss else None
        tot = latest.get("tot")
        if tot:
            o["major_pct"] = tot[3]
            o["major_ytd"] = round(tot[3] - tot[1], 2) if tot[1] is not None else None
        elif o["major"]:
            o["major_pct"] = round(sum(m[3] for m in o["major"]), 2)
        o["changes"] = latest.get("changes") or (five_rep or {}).get("changes") or []
        o["nochg"] = 1 if not o["changes"] and (latest.get("nochg") or (five_rep or {}).get("nochg")) else None
    if five_rep:
        o["five"] = five_rep.get("five") or []
        o["esop"] = five_rep.get("esop")
        o["minor"] = five_rep.get("minor")
        o["five_asof"] = five_rep.get("asof")
    if not o.get("five") and bigs:  # API 만 쓸 때: 5% 보고 기준 보고자별 최신 비율
        last = {}
        for bb in bigs:
            last[norm_name(bb.get("who"))] = bb
        o["five"] = [[bb.get("who"), (bb.get("hold") or [None] * 4)[2], (bb.get("hold") or [None] * 4)[3]] for bb in last.values()
                     if ((bb.get("hold") or [None] * 4)[3] or 0) >= 5]
        o["five_src"] = "5% 보고"
    if share_rep:
        s = share_rep["shares"]
        o["shares"] = s
        o["shares_asof"] = share_rep.get("asof")
        if s.get("issued") and s.get("treasury") is not None:
            o["treasury_pct"] = round(s["treasury"] / s["issued"] * 100, 2)
    # 1년 변화
    if len(tr) >= 2:
        last = tr[-1]
        base = next((t for t in tr if t[0] >= (datetime.fromisoformat(last[0]) - timedelta(days=380)).strftime("%Y-%m-%d")), tr[0])
        o["chg_1y"] = round(last[1] - base[1], 2)
        o["chg_from"] = base[0]
        o["dir"] = "증가" if o["chg_1y"] >= 0.3 else "감소" if o["chg_1y"] <= -0.3 else "유지"
    # 5% 이상 주주 변화(대량보유 보고)
    by_who = defaultdict(list)
    for b in bigs:
        by_who[norm_name(b.get("name") or b["who"])].append(b)
    holders = []
    for k, L in by_who.items():
        L.sort(key=lambda b: b.get("event") or b["d"])
        lastb = L[-1]
        h = lastb.get("hold") or [None] * 4
        ups = sum(1 for b in L if (b.get("hold") or [None] * 4)[3] is not None and (b["hold"][1] or 0) < b["hold"][3])
        downs = sum(1 for b in L if (b.get("hold") or [None] * 4)[3] is not None and b["hold"][1] is not None and b["hold"][1] > b["hold"][3])
        first = L[0].get("hold") or [None] * 4
        who = lastb.get("name") or lastb["who"]
        if re.fullmatch(r"([가-힣] )+[가-힣]", who):
            who = who.replace(" ", "")
        holders.append({"who": who, "rel": lastb.get("rel"), "aim": lastb.get("aim"), "pct": h[3], "prev": h[1],
                        "first": first[1] if first[1] is not None else first[3], "d": lastb.get("event") or lastb["d"], "n": len(L), "up": ups, "down": downs,
                        "why": lastb.get("why"), "pledge": (lastb.get("pledge") or [None] * 4)[3], "rcp": lastb["rcp"],
                        "trend": "꾸준히 늘림" if ups >= 2 and downs == 0 else "꾸준히 줄임" if downs >= 2 and ups == 0 else "늘림" if ups > downs else "줄임" if downs > ups else "유지"})
    o["big"] = sorted(holders, key=lambda h: (h["d"] or ""), reverse=True)
    pl = [h for h in holders if h.get("pledge")]
    if pl:
        o["pledge"] = [{"who": h["who"], "pct": h["pledge"], "d": h["d"], "rcp": h["rcp"]} for h in pl]
    # 임원·주요주주 장내 매매
    ins = [i for i in c.get("ins", {}).values() if not i.get("fail")]
    tx = []
    for i in ins:
        for t in i.get("tx", []):
            tx.append({"d": t[0], "who": i.get("who"), "pos": i.get("pos") or i.get("major") or "", "why": t[1], "n": t[3], "after": t[4], "px": t[5], "k": t[6], "rcp": i["rcp"]})
    tx.sort(key=lambda t: t["d"], reverse=True)
    # 사유까지 읽은 보고는 시장 매매만, 사유를 못 읽은 보고(API 증감만)는 증감 전체를 세요(스톡옵션 등 포함될 수 있음)
    mk = [t for t in tx if t["k"] in ("buy", "sell", "otc_buy", "otc_sell", "net")]
    by_m = defaultdict(float)
    sumb = defaultdict(float)
    for t in mk:
        by_m[month(t["d"])] += t["n"]
        for lb, n in (("3m", 92), ("1y", 365)):
            if t["d"] >= (TODAY - timedelta(days=n)).strftime("%Y-%m-%d"):
                sumb[lb + ("b" if t["n"] > 0 else "s")] += abs(t["n"])
                if t["px"]:
                    sumb[lb + ("bv" if t["n"] > 0 else "sv")] += abs(t["n"]) * t["px"] / 1e8
    ms = months_back(12)
    p, n = steady([by_m.get(m, 0) for m in ms])
    buyers = len({t["who"] for t in mk if t["n"] > 0 and t["d"] >= (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")})
    sellers = len({t["who"] for t in mk if t["n"] < 0 and t["d"] >= (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")})
    o["insider"] = {"lab": flow_label(p, n, need=4), "pn": [p, n], "months": ms, "m": [round(by_m.get(m, 0)) for m in ms],
                    "sum": {k: round(v, 1) for k, v in sumb.items()}, "buyers": buyers, "sellers": sellers,
                    "read": sum(1 for i in ins if not i.get("api")), "net_n": sum(1 for t in mk if t["k"] == "net"), "filed_1y": c.get("n_ins_1y", 0), "tx": tx[:40]}
    # 이벤트(자사주·증자·전환사채 등)
    ev = c.get("events", [])
    o["events"] = ev[:40]
    cnt = defaultdict(int)
    for e in ev:
        if e["d"] >= (TODAY - timedelta(days=365)).strftime("%Y-%m-%d"):
            cnt[e["k"]] += 1
    o["ev_1y"] = dict(cnt)
    # 결정 공시 숫자 + 해석(왜 했나·규모·주가 영향)
    issued = ((share_rep or {}).get("shares") or {}).get("issued")
    deals = []
    for x in c.get("dec", [])[:24]:
        try:
            deals.append(dict(x, **dec_insight(x, px_now, issued)))
        except Exception as e:  # noqa: BLE001
            print("  해석 실패", name, x.get("k"), str(e)[:60], flush=True)
    if deals:
        o["deals"] = deals
        y2 = [d for d in deals if d["k"] in ("rights", "both", "cb", "bw") and d.get("dil")]
        o["dil_2y"] = round(sum(d["dil"] for d in y2), 1) if y2 else None
        o["overhang"] = [d["rcp"] for d in deals if d["k"] in ("cb", "bw") and d.get("px") and px_now and px_now > d["px"]]
    if px_now:
        o["px"] = px_now
    # 외국인·기관·국민연금
    if flows:
        o["flows"] = flows
    if nps:
        o["nps"] = nps
    # 유통 가능 비율(대략): 100 - 최대주주등 - 자사주 - (최대주주 쪽이 아닌 5% 주주)
    if o.get("major_pct") is not None:
        others = sum(f[2] for f in o.get("five", []) if not any(norm_name(f[0]) == norm_name(m[0]) for m in o.get("major", [])))
        o["free_pct"] = round(max(0.0, 100 - o["major_pct"] - (o.get("treasury_pct") or 0) - others), 1)
    o["notes"] = notes_kr(o)
    o["dart"] = f"https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm={requests.utils.quote(name)}"
    return o


def _both(a, n, b, m):
    """0건은 빼고 말해요: ('취득', 1, '소각', 0) -> '취득 1건'."""
    return "과 ".join(f"{k} {v}건" for k, v in ((a, n), (b, m)) if v)


def notes_kr(o):
    """보이토스 한 줄 해석 (사실에서 바로 나오는 것만)"""
    L = []
    mp = o.get("major_pct")
    if mp is not None:
        lvl = ("지분율이 높아 경영권은 안정적인 편이에요" if mp >= 40 else "지분율은 보통 수준이에요" if mp >= 20
               else "지분율이 낮은 편이라 경영권 다툼이나 지분 변화에 민감할 수 있어요")
        L.append(f"최대주주와 특수관계인이 {mp:.1f}%를 가지고 있고, {lvl}.")
    if o.get("dir"):
        how = {"증가": "늘었어요", "감소": "줄었어요"}.get(o["dir"], "거의 그대로예요")
        L.append(f"최대주주 쪽 지분은 {o['chg_from']} 대비 {o['chg_1y']:+.2f}%p로 {how}.")
    tr = o.get("trend") or []
    if tr and tr[-1][3].startswith("5% 보고") and mp is not None and abs(tr[-1][1] - mp) >= 0.5:
        L.append(f"정기보고서 뒤 {tr[-1][0]} 5% 보고를 반영하면 최대주주 쪽 지분은 약 {tr[-1][1]:.1f}%예요.")
    ins = o.get("insider") or {}
    if ins.get("lab") in ("꾸준히 매수", "매수 쪽"):
        L.append(f"임원·주요주주가 최근 1년 {ins['pn'][0]}개월에 걸쳐 장내에서 샀고, 산 사람은 {ins.get('buyers', 0)}명이에요.")
    elif ins.get("lab") in ("꾸준히 매도", "매도 쪽"):
        L.append(f"임원·주요주주가 최근 1년 {ins['pn'][1]}개월에 걸쳐 장내에서 팔았고, 판 사람은 {ins.get('sellers', 0)}명이에요.")
    for h in (o.get("big") or [])[:6]:
        if h["trend"] in ("꾸준히 늘림", "꾸준히 줄임") and h.get("pct") is not None:
            w = h["who"]
            w += "은" if w and 0 <= ord(w[-1]) - 0xAC00 < 11172 and (ord(w[-1]) - 0xAC00) % 28 else "는"
            act = "꾸준히 늘려" if h["trend"] == "꾸준히 늘림" else "꾸준히 줄여"
            L.append(f"{w} 5% 보고를 {h['n']}번 내며 지분을 {act}, 지금 {h['pct']}%를 가지고 있어요.")
    f = o.get("flows") or {}
    if f.get("f_lab") in ("꾸준히 매수", "꾸준히 매도"):
        L.append(f"외국인은 최근 {len(f.get('months', []))}개월 중 {f['f_pn'][0] if f['f_lab'] == '꾸준히 매수' else f['f_pn'][1]}개월 {f['f_lab'][-2:]} 우위예요.")
    if f.get("o_lab") in ("꾸준히 매수", "꾸준히 매도"):
        L.append(f"기관은 최근 {len(f.get('months', []))}개월 중 {f['o_pn'][0] if f['o_lab'] == '꾸준히 매수' else f['o_pn'][1]}개월 {f['o_lab'][-2:]} 우위예요.")
    n = o.get("nps") or {}
    if n.get("reports"):
        r = n["reports"][-1]
        tr = n.get("trend") or ""
        how = {"유지": "그대로 유지하고 있어요", "늘림": "늘리고 있어요", "줄임": "줄이고 있어요", "꾸준히 늘림": "꾸준히 늘리고 있어요", "꾸준히 줄임": "꾸준히 줄이고 있어요"}.get(tr, f"흐름은 {tr}{'이에요' if tr and (ord(tr[-1]) - 0xAC00) % 28 else '예요'}")
        L.append(f"국민연금은 {r[0]} 5% 보고 기준 {r[2]}%를 가지고 있고, {how}.")
    elif n.get("pct"):
        L.append(f"국민연금이 {n['asof'][:4]}년 말 기준 {n['pct']}%를 가지고 있어요.")
    if o.get("pledge"):
        L.append("주요 주주 지분에 담보나 대차 같은 계약이 걸려 있어요. 주가가 크게 내리면 담보로 잡힌 주식이 강제로 팔리는 반대매매가 나올 수 있어요. 5% 보고 공시의 담보 계약에서 담보 주식 수와 만기일을 보면 위험이 얼마나 가까운지 알 수 있어요.")
    e = o.get("ev_1y") or {}
    if e.get("treasury_buy") or e.get("burn"):
        L.append(f"최근 1년 동안 자사주 {_both('취득', e.get('treasury_buy'), '소각', e.get('burn'))} 공시가 나왔는데, 주주에게 이익을 돌려주는 주주환원에 해당해요.")
    if e.get("cb") or e.get("rights"):
        L.append(f"최근 1년 동안 {_both('유상증자', e.get('rights'), '전환사채 등', e.get('cb'))} 공시가 나왔는데, 주식 수가 늘어 지분이 묽어질 수 있어요.")
    if o.get("overhang"):
        L.append(f"지금 주가가 주식으로 바꾸는 가격보다 높은 전환사채·BW가 {len(o['overhang'])}건 있는데, 언제든 주식으로 바뀌어 시장에 나올 수 있는 물량이에요.")
    if o.get("dil_2y") and o["dil_2y"] >= 5:
        L.append(f"최근 2년 유상증자·전환사채·BW 결정으로 늘어날 수 있는 주식이 지금 주식의 약 {o['dil_2y']}%예요. 다만 이미 전환되거나 상환된 몫이 섞여 있을 수 있어요.")
    if e.get("major_change"):
        L.append("최근 1년 안에 최대주주가 바뀌었다는 공시가 있어요.")
    if o.get("free_pct") is not None and o["free_pct"] < 25:
        L.append(f"시장에서 실제로 사고팔 수 있는 주식이 대략 {o['free_pct']}%로 적어 값이 크게 출렁일 수 있어요.")
    return L


# ---------------------------------------------------------------- 미국 (나스닥)
NQ_DEAD = [0]   # 나스닥이 연달아 응답하지 않은 요청 수. 6번이면 그날은 그만둠(한 종목에 2분 40초씩 기다려 30분 넘게 쓰던 일, 2026-12-31)


def nq(url):
    for i in range(3):
        try:
            r = requests.get(url, headers=NQ, timeout=25)
            r.raise_for_status()
            NQ_DEAD[0] = 0
            return r.json().get("data") or {}
        except Exception as e:  # noqa: BLE001
            if i == 2:
                NQ_DEAD[0] += 1
                print("  나스닥 실패", url[-60:], str(e)[:80], flush=True)
                return {}
            time.sleep(2)


def rows_of(x):
    return ((x or {}).get("rows") or ((x or {}).get("table") or {}).get("rows") or [])


def build_us(tk, name):
    a = nq(f"https://api.nasdaq.com/api/company/{tk}/institutional-holdings?limit=15&type=TOTAL&sortColumn=marketValue&sortOrder=DESC")
    b = nq(f"https://api.nasdaq.com/api/company/{tk}/insider-trades?limit=30&type=ALL&sortColumn=lastDate&sortOrder=DESC")
    if not a and not b:
        return None
    o = {"code": tk, "name": name, "mk": "us"}
    s = (a or {}).get("ownershipSummary") or {}
    o["inst_pct"] = num((s.get("SharesOutstandingPCT") or {}).get("value"))
    o["shares_m"] = num((s.get("ShareoutstandingTotal") or {}).get("value"))
    pos = {r.get("positions"): [num(r.get("holders")), num(r.get("shares"))] for r in rows_of((a or {}).get("activePositions")) + rows_of((a or {}).get("newSoldOutPositions"))}
    o["inst_pos"] = {"inc": pos.get("Increased Positions"), "dec": pos.get("Decreased Positions"), "held": pos.get("Held Positions"),
                     "total": pos.get("Total Institutional Shares"), "new": pos.get("New Positions"), "out": pos.get("Sold Out Positions")}
    tot = (pos.get("Total Institutional Shares") or [None, None])[1]
    o["inst_top"] = [[r.get("ownerName"), r.get("date"), num(r.get("sharesHeld")), num(r.get("sharesChange")), num(r.get("sharesChangePCT")),
                      round(num(r.get("sharesHeld")) / (o["shares_m"] * 1e6) * 100, 2) if o["shares_m"] and num(r.get("sharesHeld")) else None]
                     for r in rows_of((a or {}).get("holdingsTransactions"))][:15]
    inc, dec = o["inst_pos"]["inc"] or [0, 0], o["inst_pos"]["dec"] or [0, 0]
    if inc[1] or dec[1]:
        net = (inc[1] or 0) - (dec[1] or 0) + ((o["inst_pos"]["new"] or [0, 0])[1] or 0) - ((o["inst_pos"]["out"] or [0, 0])[1] or 0)
        o["inst_net"] = net
        o["inst_lab"] = "기관이 늘리는 쪽" if net > 0 else "기관이 줄이는 쪽" if net < 0 else "비슷"
    nt = {r.get("insiderTrade"): [num(r.get("months3")), num(r.get("months12"))] for r in rows_of((b or {}).get("numberOfTrades"))}
    ns = {r.get("insiderTrade"): [num(str(r.get("months3")).replace("(", "-")), num(str(r.get("months12")).replace("(", "-"))] for r in rows_of((b or {}).get("numberOfSharesTraded"))}
    o["insider"] = {"buys": nt.get("Number of Open Market Buys"), "sells": nt.get("Number of Sells"), "sb": ns.get("Number of Shares Bought"),
                    "ss": ns.get("Number of Shares Sold"), "net": ns.get("Net Activity"),
                    "tx": [{"d": ymd_us(r.get("lastDate")), "who": r.get("insider"), "pos": r.get("relation"), "why": r.get("transactionType"),
                            "n": num(r.get("sharesTraded")) * (-1 if re.search(r"Sell|Disposition", r.get("transactionType") or "", re.I) else 1) if num(r.get("sharesTraded")) else None,
                            "px": num(str(r.get("lastPrice") or "").replace("$", "")), "after": num(r.get("sharesHeld"))}
                           for r in rows_of((b or {}).get("transactionTable"))][:30]}
    bs = o["insider"]["buys"] or [0, 0]
    se = o["insider"]["sells"] or [0, 0]
    mo = defaultdict(int)
    for t in o["insider"]["tx"]:
        if t["d"] and t["n"] and re.search(r"^(Buy|Sell)$|Automatic Sell", t["why"] or ""):
            mo[t["d"][:7]] += 1 if t["n"] > 0 else -1
    p, n = steady([mo.get(m, 0) for m in months_back(12)])
    # 나스닥이 센 장내 매수·매도 건수(3개월·12개월)로 판단. 두 기간 모두 같은 쪽이 2배 넘으면 '꾸준히'
    b3, b12, s3, s12 = bs[0] or 0, bs[1] or 0, se[0] or 0, se[1] or 0
    side = lambda b, s: 1 if b >= 2 and b > 2 * s else -1 if s >= 2 and s > 2 * b else 0  # noqa: E731
    a12, a3 = side(b12, s12), side(b3, s3)
    lab = ("꾸준히 매수" if a3 == 1 else "매수 쪽") if a12 == 1 else ("꾸준히 매도" if a3 == -1 else "매도 쪽") if a12 == -1 else "엇갈림" if b12 + s12 else "거래 없음"
    o["insider"]["lab"] = lab
    o["insider"]["pn"] = [p, n]
    o["notes"] = notes_us(o)
    o["link"] = f"https://www.nasdaq.com/market-activity/stocks/{tk.lower()}/institutional-holdings"
    return o


def ymd_us(s):
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(s or ""))
    return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None


def notes_us(o):
    L = []
    if o.get("inst_pct") is not None:
        L.append(f"기관 투자자가 발행 주식의 {o['inst_pct']:.1f}%를 가지고 있어요.")
    p = o.get("inst_pos") or {}
    if p.get("inc") and p.get("dec"):
        L.append(f"지난 분기에 보유를 늘린 기관은 {int(p['inc'][0] or 0)}곳, 줄인 기관은 {int(p['dec'][0] or 0)}곳이에요. 새로 산 곳은 {int((p.get('new') or [0])[0] or 0)}곳, 모두 판 곳은 {int((p.get('out') or [0])[0] or 0)}곳이에요."
                 + ({"비슷": " 전체로는 늘린 양과 줄인 양이 비슷해요."}.get(o["inst_lab"], f" 전체로는 {o['inst_lab']}이에요.") if o.get("inst_lab") else ""))
    i = o.get("insider") or {}
    if i.get("buys") or i.get("sells"):
        lab = {"엇갈림": "사고판 방향이 엇갈려요", "거래 없음": "뚜렷한 거래는 없어요", "꾸준히 매수": "꾸준히 사는 흐름이에요", "꾸준히 매도": "꾸준히 파는 흐름이에요",
               "매수 쪽": "사는 쪽이 많아요", "매도 쪽": "파는 쪽이 많아요"}.get(i.get("lab"), "")
        L.append(f"임원과 이사, 10% 주주 같은 내부자는 12개월 동안 장내에서 {int((i.get('buys') or [0, 0])[1] or 0)}건을 사고 {int((i.get('sells') or [0, 0])[1] or 0)}건을 팔았어요."
                 + (f" 전체로는 {lab}." if lab else ""))
    return L


# ---------------------------------------------------------------- 대상 종목
def load(p, default=None):
    try:
        return json.loads((ROOT / p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def universe():
    kr, us = {}, {}
    tags = defaultdict(set)
    w = load("docs/watch_list.json", {}) or {}
    for x in w.get("current", []):
        if x.get("type") == "kr":
            kr.setdefault(x["id"], x["name"]); tags[x["id"]].add("감시")
        elif x.get("type") == "us":
            tk = x.get("ticker") or re.sub(r"\.[A-Z]$", "", x["id"])
            us.setdefault(tk, x["name"]); tags[tk].add("감시")
    for f, tg in (("docs/discover.json", "발굴"), ("docs/review.json", "검토")):
        d = load(f, {}) or {}
        L = (d.get("passed") or []) + (d.get("near") or []) + (d.get("hold") or []) + (d.get("items") or []) + (d.get("watch") or [])
        for x in L:
            if not isinstance(x, dict):
                continue
            if x.get("mk") == "kr" and x.get("code"):
                kr.setdefault(x["code"], x.get("name_kr") or x["name"]); tags[x["code"]].add(tg)
            elif x.get("mk") == "us" and x.get("code"):
                us.setdefault(x["code"], x.get("name")); tags[x["code"]].add(tg)
    for k, f in ((load("docs/data/commodity_firms.json", {}) or {}).get("firms") or {}).items():   # 🛢️ 원자재에 연결되는 회사
        mk, code = k.split(":", 1)
        (kr if mk == "kr" else us).setdefault(code, f["name"]); tags[code].add("원자재")
    for k, f in ((load("docs/data/staples_firms.json", {}) or {}).get("firms") or {}).items():   # 🛒 필수소비재(티커가 확인된 곳만)
        mk, code = k.split(":", 1)
        (kr if mk == "kr" else us).setdefault(code, f["name"]); tags[code].add("필수소비재")
    wb = load("docs/whobuys.json", {}) or {}
    for s in sorted(wb.get("stocks", []), key=lambda s: -(s.get("cap") or 0)):
        if not s.get("g"):   # g: 시총 상위가 아니라 아래 grow.json 때문에 수급을 모으는 종목
            kr.setdefault(s["c"], s["n"]); tags[s["c"]].add("수급")
    for k, x in ((load("docs/grow.json", {}) or {}).get("items") or {}).items():   # 🌱 매주 늘린 종목과, 한 번 들어와서 남겨 둔 종목(grow.py)
        mk, code = k.split(":", 1)
        (kr if mk == "kr" else us).setdefault(code, x["n"])
        if x["why"] == "grow":
            tags[code].add("늘림")
        elif not tags[code] - {"감시"}:
            tags[code].add("유지")
    return kr, us, tags


def nps_map():
    wb = load("docs/whobuys.json", {}) or {}
    n = wb.get("nps") or {}
    out = {}
    for h in n.get("hold", []):
        # [이름, 코드, 평가액(억), 비중, 지분율(연말), 분야, 최근 5% 보고 지분율, 보고일, ...]
        out[h[1]] = {"pct": h[4], "asof": n.get("asof"), "now": h[6], "now_d": h[7]}
    for r in n.get("reports", []) or []:
        # [기준일, 제출일, 이름, 코드, 직전 지분율, 이번 지분율, 사유, 분야]
        if isinstance(r, list) and len(r) >= 6:
            out.setdefault(r[3], {"pct": None, "asof": n.get("asof")}).setdefault("reports", []).append([r[0], r[4], r[5], r[6] if len(r) > 6 else ""])
    for v in out.values():
        if v.get("reports"):
            v["reports"].sort()
            ch = [x for x in v["reports"] if x[1] is not None and x[2] is not None]
            up, dn = sum(1 for x in ch if x[2] > x[1]), sum(1 for x in ch if x[2] < x[1])
            v["trend"] = "꾸준히 늘림" if up >= 2 and not dn else "꾸준히 줄임" if dn >= 2 and not up else "늘림" if up > dn else "줄임" if dn > up else "유지"
    return out


def main():
    cache = load("data/ownership_cache.json", {}) or {}
    cache.setdefault("kr", {})
    cache.setdefault("us", {})
    if cache.get("v") != 2:  # 2: 대량보유 보고에서 '의결권' 비율도 읽음 -> 예전에 읽은 대량보유 보고는 다시 읽기
        for c in cache["kr"].values():
            c["big"] = {}
        cache["v"] = 2
    kr, us, tags = universe()
    if ONLY:
        kr = {k: v for k, v in kr.items() if k in ONLY}
        us = {k: v for k, v in us.items() if k in ONLY}
    wbc = load("data/whobuys_cache.json", {}) or {}
    hist = wbc.get("hist") or {}
    nps = nps_map()
    print("대상 국내", len(kr), "미국", len(us), flush=True)
    # 읽는 순서: 감시 -> 발굴·검토 -> 아직 한 번도 안 읽은 종목 -> 오래된 종목
    def prio(code):
        c = cache["kr"].get(code) or {}
        t = tags[code]
        return (0 if "감시" in t else 1 if t & {"발굴", "검토"} else 2, 0 if not c.get("done") else 1, c.get("done") or "")
    cmap = {}
    if DKEY:
        try:
            cmap = corp_codes(cache)
            print("OpenDART 사용: 회사", len(cmap), flush=True)
        except Exception as e:  # noqa: BLE001
            print("OpenDART 못 씀(웹 화면으로)", str(e)[:120], flush=True)
    pending = []
    done_n = 0
    for code in sorted(kr, key=prio):
        if time.time() - T0 > BUDGET:
            pending.append(code)
            continue
        c = cache["kr"].setdefault(code, {})
        fresh = c.get("done") == TODAY.strftime("%Y-%m-%d") and "감시" not in tags[code]
        if fresh:
            if cmap and "dec_d" not in c and c.get("cc"):
                try:
                    collect_dec(c, c["cc"])
                except Exception as e:  # noqa: BLE001
                    print("  결정 공시 실패", code, str(e)[:80], flush=True)
            continue
        print("국내", code, kr[code], flush=True)
        try:
            ok = collect_kr_api(code, kr[code], c, cmap, force="감시" in tags[code]) if cmap else collect_kr(code, kr[code], c, force="감시" in tags[code])
        except Exception as e:  # noqa: BLE001
            print("  실패", code, str(e)[:120], flush=True)
            ok = False
        if not ok:
            pending.append(code)
        done_n += 1
        if done_n % 10 == 0:
            CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    # 감시 종목인데 whobuys 기록이 없으면 그 자리에서 받음
    try:
        from whobuys import deep, trend  # noqa: PLC0415
        for code in [k for k in kr if "감시" in tags[k] or "발굴" in tags[k]]:
            if code not in hist:
                rows = {r[0]: r for r in (deep(code) or [])}
                rows.update({r[0]: r for r in (trend(code) or [])})
                if rows:
                    hist[code] = [rows[k] for k in sorted(rows)]
    except Exception as e:  # noqa: BLE001
        print("수급 기록 받기 실패", str(e)[:100], flush=True)
    for tk in sorted(us, key=lambda t: (cache["us"].get(t) or {}).get("d") or ""):
        c = cache["us"].get(tk) or {}
        if c.get("d") == TODAY.strftime("%Y-%m-%d") and c.get("o"):
            continue
        if NQ_DEAD[0] >= 6 or time.time() - T0 > BUDGET + 4 * 60:
            print("미국 지분 여기까지:", "나스닥 응답 없음" if NQ_DEAD[0] >= 6 else "시간 제한", flush=True)
            break
        o = build_us(tk, us[tk])
        if o:
            cache["us"][tk] = {"d": TODAY.strftime("%Y-%m-%d"), "o": o}
        time.sleep(0.6)
    cache["kr"] = {k: v for k, v in cache["kr"].items() if k in kr or ONLY}
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    items = []
    for code, name in kr.items():
        c = cache["kr"].get(code)
        if not c:
            continue
        hh = hist.get(code) or []
        px_now = next((r[5] for r in reversed(hh) if len(r) > 5 and r[5]), None)
        o = build_kr(code, name, c, investor_flows(code, hh), nps.get(code), px_now)
        if o:
            o["tags"] = sorted(tags[code])
            items.append(o)
    for tk, name in us.items():
        c = cache["us"].get(tk)
        if c and c.get("o"):
            o = dict(c["o"], tags=sorted(tags[tk]))
            o["notes"] = notes_us(o)
            items.append(o)
    old = load("docs/ownership.json", {}) or {}
    if ONLY:  # 일부만 돌렸으면 나머지는 그대로 둔다
        keep = {(x["mk"], x["code"]) for x in items}
        items += [x for x in old.get("items", []) if (x["mk"], x["code"]) not in keep]
    out = {"updated": NOW.isoformat(timespec="seconds"), "items": items, "pending": len(pending), "dart": STATS,
           "n_kr": len(kr), "n_us": len(us), "read_kr": sum(1 for k in kr if (cache["kr"].get(k) or {}).get("done")),
           "src": ["DART 전자공시(정기보고서 주주 현황·임원 소유보고·5% 대량보유·지분 관련 공시)", "네이버·다음 금융(외국인 지분율·투자자별 매매)",
                   "국민연금공단 공개자료", "나스닥(미국 기관 보유·내부자 거래)"]}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", OUT, len(items), "남은 종목", len(pending), round(time.time() - T0), "초", "DART 재시도", STATS, flush=True)


if __name__ == "__main__":
    main()
