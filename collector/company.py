"""회사 프로필: 이 회사는 무엇을 만들어 팔고, 얼마나 팔리고, 사람·연구·공장은 어떻게 바뀌나 -> docs/profile.json

국내 (키 없이 DART 전자공시 웹 화면을 읽어요)
- 정기보고서 'II. 사업의 내용'
    2. 주요 제품 및 서비스 : 품목별 매출액·비중 표, 판매 가격 흐름
    3. 원재료 및 생산설비 : 생산능력·생산실적·가동률 표, 설비 신설·증설 계획
    4. 매출 및 수주상황    : 품목별 매출 3년 흐름(내수·수출), 수주 잔고
    6. 주요계약 및 연구개발활동 : 연구개발비와 매출 대비 비율 3년
- 정기보고서 '임원 및 직원 등의 현황' : 직원 수(사업보고서 3년 + 최신 분기), 평균 근속, 1인 평균 급여
- 'IV. 이사의 경영진단 및 분석의견' : 회사가 직접 쓴 실적 변화 이유(보이토스 정리용 글로만)
- 수시공시 제목으로 찾는 회사 소식(3년): 단일판매·공급계약, 신규시설투자·유형자산 취득/처분, 생산 중단,
  인수·합병·분할, 기술이전·임상·품목허가, 기업설명회(IR), 잠정 실적. 계약·투자·IR 공시는 본문에서 금액·내용도 읽어요.
- 연간·분기 실적: 네이버 증권(매출·영업이익·순이익)

미국 (SEC EDGAR)
- XBRL 연간·분기 매출·영업이익·연구개발비·설비투자
- 10-K 'Item 1 Business'(제품·고객·직원)와 'Item 7 MD&A'(실적 변화 이유), 최근 10-K 3개에서 직원 수
- 8-K 항목으로 본 회사 소식: 1.01 주요 계약, 2.01 인수·매각, 2.05 구조조정(축소), 2.02/7.01 실적·IR 발표

보이토스 정리(품목마다 잘 팔리나·새 품목·직원·연구·공장 흐름 한 장 요약)는 매일 예약 작업이
`python collector/company.py --ai-dump FILE` 로 자료를 받아 docs/profile_ai.json(main)에 써요.

공시는 한 번 읽으면 캐시(data/profile_cache.json)에 남겨서 다음부터는 새 보고서·새 공시만 읽어요.
DART_API_KEY 가 있으면 공시 목록·보고서 원문(document.xml)·직원 현황(empSttus)은 OpenDART 공식 API 로 받아요.
DART 웹 화면은 빨리 많이 읽으면 연결을 끊어서 천천히 읽고, 시간이 모자라면 남은 종목은 다음 실행에서 이어서 읽어요(pending).
"""
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
from ownership import DKEY, RCODE, clean, corp_codes, doc_nodes, load, num, od, od_list, search, universe, viewer  # noqa: E402

OUT = ROOT / "docs" / "profile.json"
AI = ROOT / "docs" / "profile_ai.json"
CACHE = ROOT / "data" / "profile_cache.json"
TEXTS = ROOT / "data" / "profile_texts.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
TODAY = datetime.now(KST)
T0 = time.time()
ARGV = sys.argv
BUDGET = float(ARGV[ARGV.index("--budget") + 1]) * 60 if "--budget" in ARGV else 34 * 60
ONLY = ARGV[ARGV.index("--only") + 1].split(",") if "--only" in ARGV else None
B = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
NAVER = dict(B, Referer="https://m.stock.naver.com/")
SEC = {"User-Agent": "InvestBoard research bot admin@investboard-bot.org", "Accept-Encoding": "gzip, deflate"}
REFRESH_DAYS = 7     # 공시 목록을 다시 확인하는 간격(감시 종목은 3일)
YEARS_BACK = 3       # 회사 소식을 찾는 기간(년)
MAX_BODY = 10        # 종목마다 본문을 읽는 투자·IR·인수합병·기술 공시 수(최신순)
MAX_CONTRACT = 30    # 종목마다 본문을 읽는 공급 계약 공시 수(최근 3년, 최신순) — 거래 상대·금액·매출 대비 비율
LINK_V = 1           # 거래 관계(매출처·매입처·주요 계약·특수관계자 거래)를 읽는 방식 판. 바꾸면 최신 보고서를 다시 읽어요
MAX_ROWS, MAX_COLS, MAX_CELL = 36, 12, 90
WEB_FAILS = [0]


# ---------------------------------------------------------------- 표 읽기 (칸 합치기 풀어서 격자로)
def grid(tbl):
    """<table> -> [[칸..], ..]  colspan·rowspan 을 풀어서 같은 열이 같은 위치에 오게"""
    rows, carry = [], {}
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", tbl, re.S | re.I):
        row, col = [], 0
        cells = re.findall(r"<t([dheu])\b([^>]*)>(.*?)</t[dheu]>", tr, re.S | re.I)

        def fill():
            nonlocal col
            while col in carry:
                txt, left = carry[col]
                row.append(txt)
                if left <= 1:
                    del carry[col]
                else:
                    carry[col] = (txt, left - 1)
                col += 1
        for _, attr, body in cells:
            fill()
            txt = clean(body)[:MAX_CELL]
            cs = int((re.search(r"colspan\s*=\s*[\"']?(\d+)", attr, re.I) or [0, 1])[1] or 1)
            rs = int((re.search(r"rowspan\s*=\s*[\"']?(\d+)", attr, re.I) or [0, 1])[1] or 1)
            for _ in range(min(cs, 20)):
                row.append(txt)
                if rs > 1:
                    carry[col] = (txt, rs - 1)
                col += 1
        fill()
        if any(c for c in row):
            rows.append(row)
    return rows


def blocks(h):
    """문서를 차례대로 ('p', 글) / ('t', 격자)"""
    out = []
    for m in re.finditer(r"<table\b.*?</table>|<p\b[^>]*>.*?</p>|<h\d\b[^>]*>.*?</h\d>|<span\b[^>]*class=\"[^\"]*title[^\"]*\"[^>]*>.*?</span>", h, re.S | re.I):
        s = m.group(0)
        if s[:6].lower() == "<table":
            g = grid(s)
            if not g:
                continue
            # 칸 하나짜리 표('(단위 : 백만원)' 같은 것)는 글로
            if len(g) == 1 and len(g[0]) <= 3 and not any(num(x) is not None for x in g[0]) or all(len(set(r)) == 1 for r in g) and len(g) <= 2:
                out.append(("p", " ".join(dict.fromkeys(x for r in g for x in r if x))))
            else:
                out.append(("t", g))
        else:
            tx = clean(s)
            if tx:
                out.append(("p", tx))
    return out


def trim(g):
    """화면용으로 줄이기: 빈 열 빼고, 행·열·글자 수 제한"""
    g = [r[:MAX_COLS] for r in g[:MAX_ROWS]]
    w = max(len(r) for r in g)
    g = [r + [""] * (w - len(r)) for r in g]
    keep = [j for j in range(w) if any(r[j] not in ("", "-") for r in g)]
    return [[r[j] for j in keep] for r in g]


def unit_of(s):
    m = re.search(r"단위\s*[:：]?\s*([^)\]]{1,20})", s or "")
    return re.sub(r"\s+", "", m.group(1)).rstrip(",") if m else ""


def tables_after(bl, want=None, skip=None, n=4):
    """표마다 바로 앞 제목과 단위를 붙여서. want/skip 은 제목(또는 표 머리) 정규식"""
    out, head, unit = [], "", ""
    for kind, v in bl:
        if kind == "p":
            u = unit_of(v)
            if len(v) <= 160 and not (u and len(v) <= 45):
                if re.match(r"^\(?\s*[가-하]\.|^\(\d+\)|^\d+\)|^[①-⑳]|^[-ㆍ·]\s|^<", v) or len(v) <= 60:
                    head = v
            if u:
                unit = u
            continue
        top = " ".join(" ".join(r) for r in v[:2])
        u = unit_of(top) or unit
        key = head + " " + top
        if skip and re.search(skip, key):
            unit = ""
            continue
        if want and not re.search(want, key):
            unit = ""
            continue
        out.append({"h": head[:80], "unit": u, "rows": trim(v)})
        unit = ""
        if len(out) >= n:
            break
    return out


def is_num(s):
    return num(s) is not None or str(s).strip() in ("-", "")


def header_rows(g):
    """맨 위에서 숫자가 없는 줄 수"""
    k = 0
    for r in g:
        if any(num(c) is not None and not re.fullmatch(r"\d{4}|\d{4}\.\d{1,2}|제?\s*\d+\s*기", c.strip()) for c in r[1:]):
            break
        k += 1
    return min(k, 4)


# ---------------------------------------------------------------- 숫자 뽑기
RND_RATIO_RX = r"매출액?\s*(대비|비율|비중)|비\s*율"


def ratio_cell(c):
    """비율 칸 글자 -> 숫자. 보고서 실수 두 가지를 바로잡아요.
    '34,33%'(쉼표를 소수점으로 씀) -> 34.33, '64,39732.07%'(매출액 칸과 비율 칸이 붙음) -> 32.07"""
    s = re.sub(r"\s+", "", str(c or ""))
    m = re.fullmatch(r"(\d{1,3}(?:,\d{3})+)(\d{1,3}(?:\.\d+)?)%?", s)
    if m and "." in m.group(2):
        return float(m.group(2))
    m = re.fullmatch(r"(\d+),(\d{1,2})%?", s)
    if m:
        return float(m.group(1) + "." + m.group(2))
    return num(s)


def parse_rnd(tb):
    """연구개발비 표 -> {"cols": [기간..], "total": [..], "ratio": [..], "unit"}  (칸 자리를 맞춰 빈 칸은 None)"""
    for t in tb:
        g = t["rows"]
        ratio = next((r for r in g if re.search(RND_RATIO_RX, " ".join(r[:2]))), None)
        if not ratio:
            continue
        rest = [r for r in g if r is not ratio]
        total = (next((r for r in rest if re.search(r"연구\s*개발\s*비\s*(용)?\s*(합\s*계|총\s*계|계)|^\s*합\s*계|^\s*총\s*계", " ".join(r[:2]))), None)
                 or next((r for r in rest if re.fullmatch(r"\(?\s*연구\s*개발\s*비\s*(용)?\s*\)?", (r[0] or "").strip())), None))
        # 첫 줄이 '(단위 : 백만원)' 같은 글자뿐이면 기간이 적힌 다음 줄을 머리글로
        hdr = next((r for r in g[:3] if any(re.search(r"\d{4}|제\s*\d+\s*기|당\s*기|전\s*기|분\s*기", c or "") for c in r[1:])), g[0])
        ci = [i for i, c in enumerate(hdr) if i and c and not re.search(r"비\s*고|과\s*목|구\s*분|단\s*위", c)]
        # 왼쪽 항목 칸(두 칸이 같은 글자로 합쳐진 경우)은 건너뛰고 기간 칸만
        ci = [i for i in ci if hdr[i] != hdr[0]][:4]
        cols = [hdr[i] for i in ci]
        rv = [ratio_cell(ratio[i]) if i < len(ratio) else None for i in ci]
        tv = [num(total[i]) if total and i < len(total) else None for i in ci]
        return {"cols": cols, "ratio": rv, "total": tv, "unit": t.get("unit", "")}
    return None


def tenure_of(s):
    """'8.6' '8년 7개월' '7개월' '2.5년' -> 년"""
    s = str(s or "").split("(")[0]
    y = re.search(r"([\d.]+)\s*년", s)
    m = re.search(r"([\d.]+)\s*개월", s)
    if y or m:
        return round((float(y.group(1)) if y else 0) + (float(m.group(1)) / 12 if m else 0), 1)
    v = num(s.strip())
    return v if v is not None and v < 60 else None


def parse_staff(bl):
    """직원 현황 표 -> {"n": 직원 합계, "tenure": 평균 근속(년), "pay": 1인 평균 급여 글자, "unit"}"""
    unit = ""
    for kind, v in bl:
        if kind == "p":
            unit = unit_of(v) or unit
            continue
        g = v
        flat = " ".join(" ".join(r) for r in g[:4])
        if not (re.search(r"직\s*원", flat) and re.search(r"근속|급여", flat)):
            continue
        h = header_rows(g)
        if not h:
            continue
        H = g[:h]
        w = max(len(r) for r in g)
        colname = [" ".join(r[j] if j < len(r) else "" for r in H) for j in range(w)]
        norm = [re.sub(r"\s+", "", c) for c in colname]
        tot = next((j for j, c in enumerate(norm) if "직원" in c and re.search(r"합계|계$", c) and "소속외" not in c), None)
        if tot is None:
            tot = next((j for j, c in enumerate(norm) if re.search(r"합계", c) and "소속외" not in c and "급여" not in c), None)
        ten = next((j for j, c in enumerate(norm) if "근속" in c), None)
        pay = next((j for j, c in enumerate(norm) if re.search(r"1인|평균급여", c)), None)
        body = g[h:]
        lab = lambda r: re.sub(r"\s+", "", " ".join(r[:3]))  # noqa: E731
        sumrow = next((r for r in body if re.search(r"^(합계|총계|계)|합계|총계", lab(r))), None)
        if tot is None:
            continue
        if sumrow and tot < len(sumrow) and num(sumrow[tot]) is not None:
            n = num(sumrow[tot])
            src = sumrow
        else:
            vals = [num(r[tot]) for r in body if tot < len(r) and num(r[tot]) is not None]
            if not vals:
                continue
            n = sum(vals)
            src = body[-1]
        out = {"n": int(n), "unit": unit_of(flat) or unit}
        if ten is not None and ten < len(src):
            out["tenure"] = tenure_of(src[ten])
        if pay is not None and pay < len(src):
            out["pay"] = src[pay]
        return out
    return None


def parse_util(text):
    """'평균 가동률은 89.3%' 같은 문장에서 가동률"""
    vals = [float(m.group(1)) for m in re.finditer(r"가동\s*률[^%\d]{0,30}?(\d{1,3}(?:\.\d+)?)\s*%", text or "") if float(m.group(1)) <= 200]
    return vals[:6]


_NUMRUN = re.compile(r"(?:(?:[\d,.()△\-~%]+|합\s*계|계|-)\s+){2,}(?=[^\d\s,.()△\-])")


def clean_line(s):
    """표가 한 줄로 뭉개져 들어온 부분(' / ' 로 이어진 칸들)은 덜어 내고 문장만 남겨요. 문장이 없으면 빈 글."""
    s = re.sub(r"\s+", " ", s or "").strip()
    if " / " in s:
        s = s.split(" / ")[-1]
        ms = list(_NUMRUN.finditer(s))
        if ms:
            s = s[ms[-1].end():]
        if " / " in s:
            return ""
    s = s.strip(" -/")
    ko, dg = len(re.findall(r"[가-힣]", s)), len(re.findall(r"[\d,]", s))
    if ko < 12 or dg > ko or re.match(r"^\(?단위", s) or (len(s) < 60 and re.search(r"\d{4}\.$", s)):
        return ""
    return s


def pick_lines(text, rx, n=4, w=220):
    """글에서 rx 가 있는 문장만 (공장·증설 같은 낱말이 들어간 곳)"""
    out = []
    for m in re.finditer(rx, text or ""):
        a = max(0, (text.rfind(".", 0, m.start()) + 1) if text.rfind(".", 0, m.start()) > m.start() - w else m.start() - w // 2)
        mb = re.compile(r"\.(?!\d)").search(text, m.end())
        b = mb.start() if mb else -1
        b = b + 1 if 0 <= b < m.end() + w else m.end() + w // 2
        s = clean_line(text[a:b])
        if s and all(s[:40] not in o for o in out):
            out.append(s)
        if len(out) >= n:
            break
    return out


# ---------------------------------------------------------------- DART 정기보고서
SECS = [  # (키, 목차 이름 정규식)
    ("overview", r"사업의\s*개요"),
    ("products", r"주요\s*제품|주요\s*상품|제품\s*및\s*서비스|영업의\s*현황"),
    ("facility", r"원재료\s*및\s*생산\s*설비|생산\s*및\s*설비|생산설비"),
    ("sales", r"매출\s*및\s*수주|매출에\s*관한|판매\s*실적"),
    ("rnd", r"연구\s*개발\s*활동|주요\s*계약\s*및\s*연구"),
    ("staff", r"직원\s*등\s*의?\s*현황|임원\s*및\s*직원\s*등\s*의\s*현황", r"임원\s*및\s*직원"),
    ("mgmt", r"경영진단|분석\s*의견"),
    ("other", r"기타\s*참고\s*사항"),
    ("party", r"대주주\s*등\s*과의\s*거래"),                               # 계열사·대주주와의 영업 거래(매출·매입)
    ("notes", r"연결\s*재무제표\s*주석", r"^\s*\d*\.?\s*재무제표\s*주석"),   # 주석의 특수관계자 거래(회사별 매출·매입)
]


PLANT_RX = (r"신설|증설|착공|준공|완공|신규\s*공장|공장을?\s*(건설|짓|신축|이전|매각|폐쇄)|라인\s*(증설|구축|축소|추가)|생산\s*(중단|능력\s*확대)|"
            r"가동\s*중단|설비\s*투자|CAPA|캐파")


def read_report(rep, full=True):
    """정기보고서 한 개 -> 표·숫자·글. full=False 면 직원 수만"""
    nodes = doc_nodes(rep["rcp"])
    out = {"rcp": rep["rcp"], "t": rep["t"], "d": rep["d"], "per": period_of(rep["t"])}
    texts = {}
    used = set()
    for key, *rxs in SECS:
        if not full and key != "staff":
            continue
        n = None
        for rx in rxs:
            n = n or next((x for x in nodes if re.search(rx, x["t"]) and x["t"] not in used and not re.search(r"^\s*II\.\s*사업의\s*내용\s*$", x["t"])), None)
        if not n:
            continue
        used.add(n["t"])
        try:
            h = viewer(rep["rcp"], n)
        except Exception as e:  # noqa: BLE001
            print("  본문 실패", rep["t"][:20], key, str(e)[:60], flush=True)
            continue
        parse_section(key, blocks(h), out, texts)
    if full:
        finish_report(out, texts)
    return out, texts


# ---------------------------------------------------------------- 거래 관계 (누구에게 팔고 누구에게서 사나)
CUST_RX = r"매출\s*처|발주\s*처|납품\s*처|주요\s*(고객|거래처|판매처)|고객\s*별|거래처\s*별"
SUPP_RX = r"매입\s*처|공급\s*처|구매\s*처|공급\s*업체|공급\s*회사|매입\s*거래처|조달"
DEAL_RX = r"계약\s*상대|상\s*대\s*방|계약\s*(내용|명|금액|기간|체결)|계약\s*당사자|라이선스|기술\s*(이전|도입)"


def sentences(L):
    """표 조각이 아닌 문장만 ('…니다.' 로 끝나는 것)"""
    return [x for x in L if re.search(r"(니다|있음|없음|임|함)\s*\.?\s*$", x)]


def has_num(t):
    return any(num(c) is not None and not re.fullmatch(r"\s*\d{4}\s*", str(c)) for r in t["rows"][1:] for c in r[1:])


def merge_tables(*groups, n=3):
    out, seen = [], set()
    for g in groups:
        for t in g or []:
            k = json.dumps(t["rows"][:3], ensure_ascii=False)
            if k in seen:
                continue
            seen.add(k)
            out.append(t)
    return out[:n]


def related_tables(bl, n=3):
    """재무제표 주석의 '특수관계자' 부분에서 회사별 매출·매입 거래 표만"""
    out, ctx, head, unit = [], 0, "", ""
    for kind, v in bl:
        if kind == "p":
            if re.search(r"특수\s*관계", v):
                ctx = 10
                if len(v) <= 120:
                    head = v
            elif ctx and len(v) <= 80 and re.search(r"거래|매출|매입", v):
                head = v
            unit = unit_of(v) or unit
            ctx = max(0, ctx - 1)
            continue
        if not ctx:
            continue
        ctx = max(0, ctx - 1)
        top = " ".join(" ".join(r) for r in v[:2])
        if not re.search(r"매출|수익|매입|비용", top) or re.search(r"채권|채무|대여|차입|자금\s*거래|지급\s*보증|담보|보상|급여|배당|출자", head + " " + top):
            continue
        if len(v) < 3:
            continue
        out.append({"h": head[:80], "unit": unit_of(top) or unit, "rows": trim(v)})
        if len(out) >= n:
            break
    return out


def parse_section(key, bl, out, texts):
    text = " ".join(v if k == "p" else " / ".join(" ".join(r) for r in v[:40]) for k, v in bl)
    if key in ("products", "sales"):
        out["cust"] = merge_tables(out.get("cust"), [t for t in tables_after(bl, want=CUST_RX, skip=r"매입\s*처|원재료|판매\s*조직|조직|담당|업무\s*(절차|흐름)|판매\s*전략|전략", n=4) if has_num(t)], n=3)
        out["cust_lines"] = (out.get("cust_lines") or []) + [x for x in sentences(pick_lines(text, r"주요\s*(매출처|고객|거래처)|매출처|납품처|에\s*납품|판매\s*계약|공급\s*계약|매출\s*비중", n=6))[:4] if x not in (out.get("cust_lines") or [])]
    if key == "facility":
        out["supp"] = tables_after(bl, want=SUPP_RX, n=2)
        out["supp_lines"] = sentences(pick_lines(text, r"매입\s*처|공급\s*(업체|처|사)|구매\s*처|에서\s*(매입|구매|조달)", n=5))[:3]
    if key == "rnd":
        out["deal"] = tables_after(bl, want=DEAL_RX, skip=r"연구\s*개발\s*비|연구\s*과제|연구\s*실적|연구\s*조직|연구\s*인력", n=4)
        m = re.search(r"연구\s*개발\s*활동", text)
        deal_txt = text[:m.start()] if m and m.start() > 80 else text
        texts["deal"] = deal_txt[:3500]
    if key == "party":
        out["party"] = [t for t in tables_after(bl, want=r"매출|매입|영업\s*거래|거래\s*금액|거래\s*내용|거래\s*종류", skip=r"가지급|대여|담보|보증|출자|자산\s*(양수|양도|매각|매입)|기계\s*장치", n=5) if has_num(t) and len(t["rows"]) >= 2][:3]
        texts["party"] = text[:2500]
        return
    if key == "notes":
        out["rp"] = related_tables(bl, n=2)
        return
    if key == "staff":
        s = parse_staff(bl)
        if s:
            out["staff"] = s
        return
    if key == "products":
        out["products"] = tables_after(bl, skip=r"원재료|매입", n=3)
    elif key == "facility":
        out["facility"] = tables_after(bl, want=r"생산\s*능력|생산\s*실적|가동|신설|증설|투자|생산\s*실적", skip=r"원재료|매입|가격\s*변동|장부\s*가액|생산설비의\s*현황", n=5)
        out["util"] = parse_util(text)
    elif key == "sales":
        out["sales"] = tables_after(bl, want=r"매출\s*실적|매출\s*현황|수주|매출액|판매\s*실적|제품별|품목", skip=r"판매\s*경로|판매\s*방법|판매\s*조건|판매\s*전략|환율", n=4)
    elif key == "rnd":
        tb = tables_after(bl, want=r"연구\s*개발\s*비|연구개발비용", n=2)
        out["rnd"] = parse_rnd(tb)
        out["rnd_t"] = tb[:1]
    if key in ("overview", "products", "facility", "sales", "rnd", "mgmt", "other"):
        lim = {"overview": 6000, "products": 3500, "facility": 4500, "sales": 4500, "rnd": 3000, "mgmt": 9000, "other": 3000}[key]
        if key == "mgmt":  # 앞쪽 '예측정보 주의사항'은 건너뛰고 실적 설명부터
            m = re.search(r"(개요|영업실적|재무상태)", text[300:])
            text = text[m.start() + 300:] if m else text
        if key == "rnd":
            m = re.search(r"연구\s*개발\s*활동", text)
            text = text[m.start():] if m else text
        texts[key] = text[:lim]


def finish_report(out, texts):
    out["plant_lines"] = pick_lines(" ".join(texts.get(k, "") for k in ("overview", "facility", "other", "mgmt")), PLANT_RX, n=6)


# ---------------------------------------------------------------- OpenDART (DART_API_KEY 가 있을 때)
# GitHub 러너에서 DART 웹 화면은 연결이 자주 끊겨요. 공식 API 는 보고서 원문을 zip 한 번으로 주고(document.xml),
# 직원 현황은 표로 바로 줘요(empSttus). 하루 2만 번까지 무료.
def od_doc(rcp):
    """보고서 원문 XML (zip 안의 가장 큰 파일)"""
    import io  # noqa: PLC0415
    import zipfile  # noqa: PLC0415
    raw = od("document.xml", rcept_no=rcp)
    if not raw or raw[:2] != b"PK":
        raise RuntimeError("원문 zip 아님: " + raw[:120].decode("utf-8", "ignore") if raw else "빈 응답")
    z = zipfile.ZipFile(io.BytesIO(raw))
    name = max(z.namelist(), key=lambda n: z.getinfo(n).file_size)
    b = z.read(name)
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "ignore")


def xml_sections(x):
    """<TITLE> 마다 그 장(SECTION-n)이 끝날 때까지의 글 -> [(제목, 내용)]"""
    out = []
    for m in re.finditer(r"<TITLE\b[^>]*>(.*?)</TITLE>", x, re.S | re.I):
        t = clean(m.group(1))
        sec = None
        for sm in re.finditer(r"<SECTION-(\d)\b", x[max(0, m.start() - 400):m.start()], re.I):
            sec = sm.group(1)
        end = x.find(f"</SECTION-{sec}>", m.end()) if sec else -1
        if end < 0:
            nx = re.search(r"<TITLE\b", x[m.end():], re.I)
            end = m.end() + nx.start() if nx else len(x)
        out.append((t, x[m.end():end]))
    return out


def od_staff(cc, rep):
    """직원 현황 API -> {"n", "tenure", "pay"}"""
    m = re.search(r"\((\d{4})\.(\d{2})\)", rep["t"])
    if not m or m.group(2) not in RCODE:
        return None
    rows = od("empSttus.json", corp_code=cc, bsns_year=m.group(1), reprt_code=RCODE[m.group(2)])
    if not rows:
        return None
    tot = [r for r in rows if re.search(r"합\s*계|총\s*계|^\s*계\s*$", (r.get("fo_bbm") or "") + " " + (r.get("sexdstn") or ""))]
    body = [r for r in rows if r not in tot]
    n = None
    if tot:
        n = max((num(r.get("sm")) or 0) for r in tot)
        base = max(tot, key=lambda r: num(r.get("sm")) or 0)
    if not n:
        n = sum(num(r.get("sm")) or 0 for r in body)
        base = max(body, key=lambda r: num(r.get("sm")) or 0) if body else None
    if not n:
        return None
    w = [(tenure_of(r.get("avrg_cnwk_sdytrn")), num(r.get("sm")) or 0) for r in body]
    w = [(t, k) for t, k in w if t is not None and k]
    ten = tenure_of((base or {}).get("avrg_cnwk_sdytrn")) if tot else (round(sum(t * k for t, k in w) / sum(k for _, k in w), 1) if w else None)
    pay = (base or {}).get("jan_salary_am") if tot else None
    if not pay and body:
        tp = sum(num(r.get("fyer_salary_totamt")) or 0 for r in body)
        pay = f"{tp / n:,.0f}" if tp else None
    return {"n": int(n), "tenure": ten, "pay": pay, "unit": "원", "api": 1}


def read_report_api(cc, rep, full=True):
    out = {"rcp": rep["rcp"], "t": rep["t"], "d": rep["d"], "per": period_of(rep["t"]), "api": 1}
    try:
        st = od_staff(cc, rep)
        if st:
            out["staff"] = st
    except Exception as e:  # noqa: BLE001
        print("  직원 API 실패", rep["t"][:20], str(e)[:60], flush=True)
        if "한도" in str(e):
            raise
    if not full:
        return out, {}
    secs = xml_sections(od_doc(rep["rcp"]))
    used = set()
    texts = {}
    for key, *rxs in SECS:
        if key == "staff" and out.get("staff"):
            continue
        hit = None
        for rx in rxs:
            hit = hit or next(((t, h) for t, h in secs if re.search(rx, t) and t not in used and not re.search(r"^\s*II\.\s*사업의\s*내용\s*$", t)), None)
        if not hit:
            continue
        used.add(hit[0])
        parse_section(key, blocks(hit[1]), out, texts)
    finish_report(out, texts)
    return out, texts


def period_of(t):
    m = re.search(r"\((\d{4})\.(\d{2})\)", t or "")
    return f"{m.group(1)}.{m.group(2)}" if m else ""


def latest_reports(name, cc=None):
    """사업보고서 3개 + 그보다 새 분기·반기 보고서 1개 (같은 기간이면 정정본)"""
    start = (TODAY - timedelta(days=365 * 3 + 150)).strftime("%Y%m%d")
    if cc:
        rows = [r for r in od_list(cc, start, "A", 2) if re.search(r"(사업|반기|분기)보고서", r["t"])]
    else:
        rows = search(name, start, ("A001", "A002", "A003"))
    seen, out = set(), []
    for r in rows:  # 최신순
        p = period_of(r["t"])
        if not p or p in seen:
            continue
        seen.add(p)
        out.append(dict(r, kind="annual" if "사업보고서" in r["t"] else "q"))
    annual = [r for r in out if r["kind"] == "annual"][:3]
    q = [r for r in out if r["kind"] == "q" and (not annual or r["d"] > annual[0]["d"])][:1]
    return annual, q


# ---------------------------------------------------------------- 회사 소식(수시공시)
EV = [  # (키, 이름, 제목 정규식)
    ("contract", "📦 공급 계약", r"단일\s*판매|공급\s*계약"),
    ("plant", "🏭 공장·설비", r"신규\s*시설\s*투자|시설\s*투자|유형\s*자산\s*(취득|양수|처분|양도)|생산\s*(중단|재개)|영업\s*정지|공장"),
    ("mna", "🤝 인수·합병·분할", r"타법인\s*주식.{0,10}(취득|양수|처분|양도)|영업\s*(양수|양도)|합병|회사\s*분할|분할\s*합병|자산\s*양수도|주식\s*교환"),
    ("tech", "🧪 기술·임상·허가", r"기술\s*(이전|도입|수출)|특허|임상|품목\s*허가|허가\s*신청|신약|라이선스|투자판단\s*관련\s*주요\s*경영사항"),
    ("ir", "🎤 IR(기업설명회)", r"기업\s*설명회|IR\s*개최"),
    ("result", "📊 실적 발표", r"영업\s*\(?잠정\)?\s*실적|매출액\s*또는\s*손익\s*구조"),
    ("biz", "🆕 사업 변화", r"신규\s*사업|사업\s*목적|중단\s*영업|사업\s*(양수|양도|중단)"),
]
BODY_KEYS = {"contract", "plant", "ir", "mna", "tech"}
KV = [  # 짧은 공시 본문에서 읽을 칸
    ("what", r"(판매|공급)\s*ㆍ?\s*계약\s*(내용|명)|계약\s*내용|투자\s*구분|투자\s*대상|자산\s*(명|구분)|발명의\s*명칭|제목|개최\s*목적|목적$|주요\s*내용|세부\s*내용|대상\s*회사|회사명"),
    ("amount", r"계약\s*금액|확정\s*계약\s*금액|투자\s*금액|취득\s*금액|처분\s*금액|양수\s*금액|양도\s*금액|금액\s*\(원\)"),
    ("ratio", r"매출액\s*대비|자기\s*자본\s*대비|자산\s*총액\s*대비"),
    ("who", r"계약\s*상대|거래\s*상대|상대\s*방|양수인|양도인|발행\s*회사"),
    ("period", r"계약\s*기간|투자\s*기간|시작일|종료일|일시|개최\s*일"),
    ("why", r"투자\s*목적|취득\s*목적|처분\s*목적|양수\s*목적|양도\s*목적|변경\s*사유|중단\s*사유|사유"),
    ("effect", r"기대\s*효과|영향|향후\s*계획"),
]


def short_html(rcp, cc=None):
    """짧은 공시 원문. OpenDART(document.xml) 가 되면 그걸로, 아니면 DART 웹 화면.
    거래소 공시(공급 계약·IR 등)는 웹 뷰어의 dtd 가 'HTML' 이라 목차 화면에서 그 값을 읽어 와야 해요."""
    if DKEY:
        try:
            return od_doc(rcp)
        except Exception as e:  # noqa: BLE001
            if "한도" in str(e):
                raise
            print("  공시 원문 API 실패, 웹으로", rcp, str(e)[:60], flush=True)
    from ownership import dart_req  # noqa: PLC0415
    t = dart_req("GET", f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}").text
    m = re.search(r"viewDoc\(\s*[\"'](\d+)[\"']\s*,\s*[\"'](\d+)[\"']\s*,\s*[\"']?(\d+)[\"']?\s*,\s*[\"']?(\d+)[\"']?\s*,\s*[\"']?(\d+)[\"']?\s*,\s*[\"']([^\"']+)[\"']", t)
    if m:
        return dart_req("GET", f"https://dart.fss.or.kr/report/viewer.do?rcpNo={m.group(1)}&dcmNo={m.group(2)}&eleId={m.group(3)}"
                               f"&offset={m.group(4)}&length={m.group(5)}&dtd={m.group(6)}").text
    nodes = doc_nodes(rcp)
    return viewer(rcp, nodes[0], whole=True) if nodes else ""


def _won(v):
    if v is None:
        return ""
    return f"약 {v / 1e8:,.0f}억원" if abs(v) < 1e12 else f"약 {v / 1e12:,.2f}조원"


def parse_contract(text):
    """단일판매ㆍ공급계약 본문(한 줄로 편 글) -> 계약명·상대방·금액·최근 매출·매출 대비·지역·기간"""
    g = lambda rx: (re.search(rx, text) or [None, None])[1]  # noqa: E731
    out = {"cancel": 1} if re.search(r"계약\s*해지|해지\s*금액|해지\s*사유", text[:400]) else {}
    nm = g(r"체결\s*계약\s*명\s+(.+?)\s+2\.\s*계약\s*내역") or g(r"판매\s*ㆍ?\s*공급\s*계약\s*(?:내용|구분)\s+(.+?)\s+(?:2\.|-\s*체결)")
    if nm:
        out["what"] = nm.strip(" -")[:120]
    amt = num(g(r"(?:확정\s*)?계약\s*금액\s*(?:총액)?\s*\(원\)\s+([\d,]+)"))
    sales = num(g(r"최근\s*매출액\s*\(원\)\s+([\d,]+)"))
    pct = num(g(r"매출액\s*대비\s*\(%\)\s+([\d.,]+)"))
    m = re.search(r"3\.\s*계약\s*상대(?:방)?\s+(.+?)\s+4\.\s", text)
    if m:
        blk = m.group(1)
        # 새 서식: '상대 이름 - 최근 매출액(원) - - 주요사업 … - 회사와의 관계 … - 회사와 최근 3년간 동종계약 이행여부 …'
        who = re.split(r"\s+-?\s*(?:최근\s*매출액|주요\s*사업|회사\s*와의\s*관계|회사\s*와\s*최근)", blk)[0]
        who = re.sub(r"^\s*-\s*|\s+-\s*$", "", who).strip(" -")
        if who and who != "-":
            out["who"] = who[:80]
        rel = (re.search(r"회사\s*와의\s*관계\s+(.+?)(?:\s+-?\s*회사\s*와\s*최근|$)", blk) or [None, ""])[1].strip(" -")
        if rel:
            out["rel"] = rel[:40]
        biz = (re.search(r"주요\s*사업\s+(.+?)(?:\s+-?\s*회사\s*와|$)", blk) or [None, ""])[1].strip(" -")
        if biz:
            out["biz"] = biz[:40]
    reg = g(r"공급\s*지역\s+(.+?)\s+5\.")
    if reg and reg.strip(" -"):
        out["region"] = reg.strip(" -")[:40]
    a, b = g(r"시작일\s+(\d{4}-\d{2}-\d{2})"), g(r"종료일\s+(\d{4}-\d{2}-\d{2})")
    if a or b:
        out["period"] = f"계약 기간: {a or '?'} ~ {b or '?'}"
        out["start"], out["end"] = a, b
    hold = g(r"유보\s*기한\s+(\d{4}-\d{2}-\d{2})")
    if hold:
        out["hold"] = hold
    if amt:
        out["amt"] = amt
        out["amount"] = f"계약 금액: {amt:,.0f}원 ({_won(amt)})"
    if sales:
        out["sales"] = sales
    if pct is not None:
        out["pct"] = pct
        out["ratio"] = f"최근 매출 대비: {pct}%"
    cur = re.search(r"(USD|US\$|EUR|JPY|CNY|달러|유로|엔화|위안)\s*([\d,.]+)", text)
    if cur:
        out["fx"] = f"{cur.group(1)} {cur.group(2)}"
    return out


def read_short(rcp, cc=None, kind=None):
    """짧은 공시 본문 -> {what, amount, ratio, who, period, why, effect} (+ 공급 계약은 amt·pct·sales·rel·region 숫자)"""
    h = short_html(rcp, cc)
    if not h:
        return {"v": 2}
    out = {"v": 2}
    if kind == "contract":
        out.update(parse_contract(clean(re.sub(r"<(style|script)\b.*?</\1>", " ", h, flags=re.S | re.I))))
    for kind_, v in blocks(h):
        if kind_ != "t":
            continue
        for r in v:
            cells = [c for i, c in enumerate(r) if c and (i == 0 or c != r[i - 1])]
            if len(cells) < 2:
                continue
            lab = re.sub(r"^\d+\.\s*|\s+", " ", " ".join(cells[:-1])).strip()
            val = cells[-1]
            if not val or val in ("-",) or len(lab) > 60:
                continue
            for k, rx in KV:
                if k not in out and re.search(rx, lab):
                    out[k] = (lab[-24:] + ": " if k in ("period", "ratio", "amount") else "") + val[:160]
                    v = num(val)
                    if k == "amount" and v and v >= 1e8 and re.search(r"\(원\)|원$", lab + val):
                        out[k] += f" ({_won(v)})"
                    break
    return out


def events_kr(name, c, cc=None):
    start = (TODAY - timedelta(days=365 * YEARS_BACK)).strftime("%Y%m%d")
    if cc:
        rows = od_list(cc, start, "B", 2) + od_list(cc, start, "I", 5)
        rows.sort(key=lambda r: r["d"], reverse=True)
    else:
        rows = search(name, start, ("B001", "I001", "I002", "I003", "I005"), pages=3)
    out = []
    for r in rows:
        base = re.sub(r"^\s*\[[^\]]*\]\s*", "", r["t"])
        for k, lb, rx in EV:
            if re.search(rx, base):
                if k == "plant" and re.search(r"공장\s*등록", base):
                    continue
                out.append({"k": k, "d": r["d"], "t": r["t"][:90], "rcp": r["rcp"], "fix": r["t"].startswith("[")})
                break
    # 같은 날 같은 제목(정정)은 하나로
    seen, uniq = set(), []
    for e in out:
        key = (e["k"], re.sub(r"^\s*\[[^\]]*\]\s*", "", e["t"]), e["d"][:7])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(e)
    return uniq


def naver_fin(code, kind):
    """네이버 연간(annual)·분기(quarter) 실적 -> {"per": [..], "rev": [..], "op": [..], "ni": [..], "opm": [..], "e": [추정 여부]}  (억원)"""
    try:
        j = requests.get(f"https://m.stock.naver.com/api/stock/{code}/finance/{kind}", headers=NAVER, timeout=20).json()
    except Exception as e:  # noqa: BLE001
        print("  네이버 실적 실패", code, kind, str(e)[:60], flush=True)
        return None
    fi = j.get("financeInfo") or j
    keys = []
    for t in fi.get("trTitleList", []) or []:
        k = str(t.get("key") or "")
        if len(k) >= 6:
            keys.append((k, f"{k[:4]}.{k[4:6]}", t.get("isConsensus") == "Y"))
    rows = {}
    for row in fi.get("rowList", []) or []:
        lab = re.sub(r"\s+", "", row.get("title") or "")
        cols = row.get("columns") or {}
        rows[lab] = [num((cols.get(k) or {}).get("value")) for k, _, _ in keys]
    if not keys:
        return None
    g = lambda *ns: next((rows[n] for n in ns if n in rows), [None] * len(keys))  # noqa: E731
    return {"per": [p for _, p, _ in keys], "e": [e for _, _, e in keys], "rev": g("매출액", "영업수익"), "op": g("영업이익"),
            "ni": g("당기순이익", "지배주주순이익"), "opm": g("영업이익률")}


def collect_kr(code, name, c, watch=False, cc=None):
    """c: 이 종목 캐시. 새 보고서·새 공시만 읽어 넣는다. 다 읽었으면 True. cc(DART 고유번호)가 있으면 OpenDART"""
    every = 3 if watch else REFRESH_DAYS
    if not c.get("listed") or (TODAY - datetime.fromisoformat(c["listed"]).replace(tzinfo=KST)).days >= every:
        annual, q = latest_reports(name, cc)
        c["annual"], c["q"] = annual, q
        c["events"] = events_kr(name, c, cc)
        c["listed"] = TODAY.strftime("%Y-%m-%d")
        c["fin"] = {"y": naver_fin(code, "annual"), "q": naver_fin(code, "quarter")}
    c.setdefault("rep", {})
    c.setdefault("body", {})
    jobs = []
    for i, r in enumerate(c.get("annual", [])):
        jobs.append((r, i == 0))
    for r in c.get("q", []):
        jobs.append((r, True))
    for r, full in jobs:
        old = c["rep"].get(r["rcp"])
        if old and (old.get("full") or not full) and not old.get("fail") and (not full or old.get("lv") == LINK_V):
            continue
        if old and old.get("fail", 0) >= 2:
            continue
        if time.time() - T0 > BUDGET:
            return False
        try:
            if cc:
                try:
                    rep, tx = read_report_api(cc, r, full=full)
                except Exception as e:  # noqa: BLE001
                    if "한도" in str(e):
                        raise
                    print("  API 원문 실패, 웹으로", name, r["t"][:20], str(e)[:80], flush=True)
                    rep, tx = read_report(r, full=full)
            else:
                rep, tx = read_report(r, full=full)
            rep["full"] = full
            rep["lv"] = LINK_V
            c["rep"][r["rcp"]] = rep
            if full and tx:
                c.setdefault("texts", {})[r["rcp"]] = tx
        except Exception as e:  # noqa: BLE001
            print("  보고서 실패", name, r["t"][:30], str(e)[:80], flush=True)
            c["rep"][r["rcp"]] = {"rcp": r["rcp"], "t": r["t"], "d": r["d"], "fail": (old or {}).get("fail", 0) + 1}
    # 공급 계약은 거래 상대·금액·매출 대비 비율을 모으려고 3년치를 많이(MAX_CONTRACT) 읽고, 나머지는 최신 MAX_BODY 건
    evs = [e for e in c.get("events", []) if e["k"] in BODY_KEYS and not e.get("fix")]
    want = [e for e in evs if e["k"] == "contract"][:MAX_CONTRACT] + [e for e in evs if e["k"] != "contract"][:MAX_BODY]
    for e in want:
        old_b = c["body"].get(e["rcp"])
        if old_b is not None and (old_b.get("v") or old_b.get("tried", 0) >= 2):
            continue
        if time.time() - T0 > BUDGET:
            return False
        if WEB_FAILS[0] >= 6:  # 웹 화면이 계속 끊기면 이번 실행에서는 공시 본문을 건너뜀(다음에 다시)
            break
        try:
            c["body"][e["rcp"]] = read_short(e["rcp"], cc, e["k"])
            WEB_FAILS[0] = 0
        except Exception as ex:  # noqa: BLE001
            if "한도" in str(ex):
                raise
            print("  공시 본문 실패", name, e["t"][:30], str(ex)[:60], flush=True)
            c["body"][e["rcp"]] = {"tried": (old_b or {}).get("tried", 0) + 1}
            WEB_FAILS[0] += 1
    keep = {r["rcp"] for r in c.get("annual", []) + c.get("q", [])}
    c["rep"] = {k: v for k, v in c["rep"].items() if k in keep}
    c["texts"] = {k: v for k, v in (c.get("texts") or {}).items() if k in keep}
    keep_b = {e["rcp"] for e in c.get("events", [])}
    c["body"] = {k: v for k, v in c["body"].items() if k in keep_b}
    c["done"] = TODAY.strftime("%Y-%m-%d")
    return True


# ---------------------------------------------------------------- 국내: 화면용으로 묶기
def grow(a, b):
    if a is None or b is None or b == 0:
        return None
    return round((a / b - 1) * 100, 1)


def trend_word(vals, up=3.0):
    """[옛 값.., 새 값] -> 늘어남/줄어듦/비슷"""
    v = [x for x in vals if x is not None]
    if len(v) < 2:
        return ""
    g = grow(v[-1], v[0])
    if g is None:
        return ""
    return "늘어남" if g >= up else "줄어듦" if g <= -up else "비슷함"


RND_UNIT = {"원": 1e-8, "천원": 1e-5, "백만원": 1e-2, "억원": 1.0}
RND_Q_RX = r"분기|반기|\d\s*Q|1\s*~\s*(?!12)\d{1,2}\s*월"


def rnd_unit(u):
    u = re.sub(r"[\s,%]|\(.*?\)", "", str(u or ""))
    for k in ("백만원", "천원", "억원", "원"):
        if k in u:
            return [RND_UNIT[k]]
    if re.search(r"USD|달러|\$|EUR|JPY|엔|위안", u):
        return []
    return list(RND_UNIT.values())  # 단위가 안 적혀 있으면 맞는 단위를 찾아봐요


def rnd_fix_candidates(v):
    """이미 숫자로 읽힌 엉터리 비율에서 원래 비율 후보 (예: 6439732.07 -> 32.07, 3433 -> 34.33)"""
    out = []
    if v is None:
        return out
    t = f"{v:.2f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))
    if "." in t:  # 매출액과 붙은 경우: 뒤쪽 1~3자리 정수 + 소수
        a, b = t.split(".")
        out += [float(a[-k:] + "." + b) for k in (1, 2, 3) if len(a) > k]
    else:  # 쉼표 소수점: 뒤 1~2자리가 소수
        out += [float(t[:-k] + "." + t[-k:]) for k in (1, 2) if len(t) > k]
    return out


def check_rnd(rnd, per, ry, rq, is_q=False):
    """연구개발비 표의 비율을 매출액으로 다시 계산해 맞는지 보고, 틀린 칸은 고쳐요.
    돌려주는 값: rnd 복사본 + chk[칸] = ""(맞음) | "고침" | "다름"(회사 값과 계산이 다름) | "?"(대조할 매출 없음)
    + cy[칸] = 그 칸의 연간 여부"""
    if not rnd:
        return rnd
    r = dict(rnd)
    cols = list(r.get("cols") or [])
    ratio = list(r.get("ratio") or [])
    total = list(r.get("total") or [])
    bad = [i for i, c in enumerate(cols) if re.search(r"단\s*위", c)]  # 옛 자료: 단위 글자를 기간 칸으로 읽음
    if bad and len(bad) == len(cols):  # 기간 이름을 못 읽음 -> 보고서 종류로 당기·전기를 붙여요
        m = max(len(ratio), len(total))
        cols = [("당분기" if is_q else "당기") if i == 0 else "전기" if i == 1 else "전전기" if i == 2 else f"{i}년 전" for i in range(m)]
    elif bad:
        keep = [i for i in range(len(cols)) if i not in bad]
        cols = [cols[i] for i in keep]
        if len(ratio) > len(cols):
            ratio = [ratio[i] for i in keep if i < len(ratio)]
        if len(total) > len(cols):
            total = [total[i] for i in keep if i < len(total)]
    n = len(cols)
    if total and total[:n] == ratio[:n]:  # 비율 줄을 합계로 잘못 읽은 경우
        total = []
    # 칸마다 매출(억원): 연간 칸은 연간 실적, 분기 칸은 그 회계연도 누적
    yrs = [p for p, _, _ in ry]
    rev = []
    ann = [p for p in yrs if p <= per] if per else yrs
    k = 0
    for c in cols:
        if re.search(RND_Q_RX, c):
            last_y = max([p for p in yrs if p < per], default="")
            qs = [x for p, x, _ in rq if last_y < p <= per]
            need = ((int(per[:4]) - int(last_y[:4])) * 12 + int(per[5:7]) - int(last_y[5:7])) // 3 if last_y and per else 0
            rev.append(sum(qs) if qs and len(qs) == need else None)
        else:
            y = re.search(r"(20\d\d)", c)
            byy = [p for p in ann if y and p.startswith(y.group(1))]
            p = byy[0] if len(byy) == 1 else (ann[-1 - k] if k < len(ann) and not y else None)
            k += 1
            rev.append(next((x for pp, x, _ in ry if pp == p), None))
    facs = rnd_unit(r.get("unit"))
    if len(facs) > 1:  # 단위가 안 적혀 있으면 칸 대부분이 회사 값과 맞는 단위 하나로 정해요
        def hits(f):
            return sum(1 for i in range(n) if i < len(total) and i < len(ratio) and total[i] is not None and ratio[i] is not None
                       and rev[i] and abs(total[i] * f / rev[i] * 100 - ratio[i]) <= max(0.6, abs(ratio[i]) * 0.25))
        best = max(facs, key=hits)
        if hits(best) >= 1 and sum(1 for f in facs if hits(f) == hits(best)) == 1:
            facs = [best]

    def calc(i):
        t = total[i] if i < len(total) else None
        if t is None or not rev[i] or not facs:
            return None
        cs = [t * f / rev[i] * 100 for f in facs]
        return cs if len(facs) > 1 else cs[:1]

    def near(a, b, tol):
        return a is not None and b is not None and abs(a - b) <= max(0.6, abs(b) * tol)

    if 0 < len([x for x in ratio if x is not None]) and None not in ratio and len(ratio) < n:
        # 옛 자료: 빈 칸을 빼고 읽어 자리가 어긋났을 수 있음 -> 계산 값과 맞는 칸으로 옮기고, 못 맞추면 버려요
        put = [None] * n
        for v in ratio:
            j = next((j for j in range(n) if put[j] is None and calc(j) and any(near(v, c, 0.25) for c in calc(j))), None)
            if j is not None:
                put[j] = v
        if len([x for x in put if x is not None]) == len(ratio):  # 모두 제자리를 찾았을 때만 옮겨요
            ratio = put
    ratio = ratio + [None] * (n - len(ratio))
    out, chk = [], []
    for i in range(n):
        v = ratio[i] if i < len(ratio) else None
        cs = calc(i)
        if not cs:
            out.append(v)
            chk.append("?" if v is not None else "")
            continue
        if len(cs) > 1:  # 단위 모름: 회사 값과 가까운 단위
            c0 = min(cs, key=lambda x: abs(x - v) if v is not None else 0)
            fx = [(x, c) for c in cs for x in rnd_fix_candidates(v) if near(x, c, 0.03)]
            cs = [c0] if v is not None and near(v, c0, 0.25) else [fx[0][1]] if len(fx) == 1 else [x for x in cs if 0.1 <= x <= 5000]
            if len(cs) != 1:
                out.append(v)
                chk.append("?" if v is not None else "")
                continue
        c = cs[0]
        if v is not None and near(v, c, 0.25):
            out.append(v)
            chk.append("")
            continue
        fix = next((x for x in rnd_fix_candidates(v) if near(x, c, 0.03)), None)
        if fix is not None:
            out.append(fix)
            chk.append("고침")
        elif v is None:
            out.append(round(c, 2))
            chk.append("계산")
        else:
            out.append(v)
            chk.append("다름")
    r["cols"], r["ratio"], r["total"], r["chk"] = cols, out, total, chk
    r["calc"] = [None if not calc(i) or len(calc(i)) != 1 else round(calc(i)[0], 2) for i in range(n)]
    r["cy"] = [0 if re.search(RND_Q_RX, c) else 1 for c in cols]
    return r


def rnd_summary(r):
    """한눈에 표 칸: 가장 최근 '연간' 비율(최근 연 매출과 같은 해), 이상한 값은 걸러요"""
    if not r or not r.get("ratio"):
        return None, "", "", ""
    cols, ratio, chk, cy = r["cols"], r["ratio"], r.get("chk") or [], r.get("cy") or []
    idx = [i for i in range(len(cols)) if (cy[i] if i < len(cy) else 1) and i < len(ratio) and ratio[i] is not None]
    if not idx:
        return None, "", "", ""
    i = idx[0]
    v, ck = ratio[i], (chk[i] if i < len(chk) else "")
    c = (r.get("calc") or [None] * len(cols))[i]
    # 대조할 수 없는데 매출의 30배가 넘거나, 다시 계산한 값과 20배 넘게 차이 나면 보여 주지 않아요
    # (별도·연결 매출 차이로 조금 다른 건 회사 값을 그대로 씀)
    if (ck == "?" and v > 3000) or (ck == "다름" and c and abs(v) > 20 * abs(c) and abs(v) > 100):
        return None, "", cols[i], "이상값"
    ck = ck if ck in ("고침", "계산") else ""
    tr = ""
    if len(idx) >= 2 and (chk[idx[1]] if idx[1] < len(chk) else "") != "다름":
        d = v - ratio[idx[1]]
        tr = "늘어남" if d >= 0.5 else "줄어듦" if d <= -0.5 else "비슷함"
    return v, tr, cols[i], ck


def build_kr(code, name, c):
    reps = c.get("rep") or {}
    annual = [reps[r["rcp"]] for r in c.get("annual", []) if r["rcp"] in reps and not reps[r["rcp"]].get("fail")]
    q = [reps[r["rcp"]] for r in c.get("q", []) if r["rcp"] in reps and not reps[r["rcp"]].get("fail")]
    if not annual and not q:
        return None
    main = annual[0] if annual else q[0]
    latest = q[0] if q else main
    # 직원: 사업보고서(옛것부터) + 최신 분기
    staff = [[r["per"], r["staff"]["n"], r["staff"].get("tenure"), r["staff"].get("pay")] for r in reversed(annual) if r.get("staff")]
    if q and q[0].get("staff"):
        staff.append([q[0]["per"], q[0]["staff"]["n"], q[0]["staff"].get("tenure"), q[0]["staff"].get("pay")])
    rsrc = latest if latest.get("rnd") else main
    rnd = rsrc.get("rnd")
    fin = c.get("fin") or {}
    y = fin.get("y") or {}
    qq = fin.get("q") or {}
    ev = []
    for e in c.get("events", []):
        b = (c.get("body") or {}).get(e["rcp"]) or {}
        ev.append(dict({k: v for k, v in e.items() if k != "fix"}, **({"b": b} if b else {})))
    cnt = {}
    y1 = (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")
    for e in ev:
        if e["d"] >= y1:
            cnt[e["k"]] = cnt.get(e["k"], 0) + 1
    # 실적 흐름(실제 값만)
    ry = [(p, r, o) for p, r, o, e in zip(y.get("per", []), y.get("rev", []), y.get("op", []), y.get("e", [])) if not e and r is not None]
    rq = [(p, r, o) for p, r, o, e in zip(qq.get("per", []), qq.get("rev", []), qq.get("op", []), qq.get("e", [])) if not e and r is not None]
    o = {
        "mk": "kr", "code": code, "name": name,
        "dart": f"https://dart.fss.or.kr/dsab007/main.do?textCrpNm={requests.utils.quote(name)}",
        "src": {"main": {"t": main["t"], "rcp": main["rcp"], "d": main["d"]}, **({"q": {"t": q[0]["t"], "rcp": q[0]["rcp"], "d": q[0]["d"]}} if q else {})},
        "products": (latest.get("products") or main.get("products") or [])[:3],
        "products_y": main.get("products") if q and main.get("products") else None,
        "sales": main.get("sales") or [],
        "sales_q": (q[0].get("sales") or [])[:2] if q else [],
        "facility": latest.get("facility") or main.get("facility") or [],
        "util": latest.get("util") or main.get("util") or [],
        "plant_lines": (latest.get("plant_lines") or []) + [x for x in (main.get("plant_lines") or []) if x not in (latest.get("plant_lines") or [])],
        "rnd": check_rnd(rnd, rsrc.get("per") or "", ry, rq, is_q=bool(re.search(r"분기|반기", rsrc.get("t") or ""))), "rnd_t": rsrc.get("rnd_t") or [],
        "staff": staff,
        "fin_y": [[p, r, o2] for p, r, o2 in ry][-5:],
        "fin_q": [[p, r, o2] for p, r, o2 in rq][-8:],
        "fin_e": [[p, r, o2] for p, r, o2, e in zip(y.get("per", []), y.get("rev", []), y.get("op", []), y.get("e", [])) if e][:1],
        "events": ev[:40], "ev_1y": cnt,
    }
    o["plant_lines"] = o["plant_lines"][:6]
    o["links"] = links_kr(main, latest, ev, ry)
    # 한눈에 표 칸
    o["sum"] = {
        "rev": ry[-1][1] if ry else None, "rev_g": grow(ry[-1][1], ry[-2][1]) if len(ry) >= 2 else None,
        "opm": round(ry[-1][2] / ry[-1][1] * 100, 1) if ry and ry[-1][2] is not None and ry[-1][1] else None,
        "q_g": grow(rq[-1][1], rq[-5][1]) if len(rq) >= 5 else None, "q_per": rq[-1][0] if rq else "",
        "staff": staff[-1][1] if staff else None, "staff_tr": trend_word([s[1] for s in staff], 3) if len(staff) >= 2 else "",
        "staff_g": grow(staff[-1][1], staff[0][1]) if len(staff) >= 2 else None,
        "rnd": None, "rnd_tr": "", "rnd_per": "", "rnd_chk": "",
        "plant": cnt.get("plant", 0), "contract": cnt.get("contract", 0), "ir": cnt.get("ir", 0),
        "util": round(sum(o["util"]) / len(o["util"]), 1) if o["util"] else None,
    }
    # 연구개발 비율: 가장 최근 연간 값, 전년과 %p 로 비교
    sv, st_, sp, sc = rnd_summary(o["rnd"])
    o["sum"].update({"rnd": sv, "rnd_tr": st_, "rnd_per": sp, "rnd_chk": sc})
    return o


def links_kr(main, latest, ev, ry):
    """거래 관계: 보고서의 주요 매출처·매입처·주요 계약·대주주 거래·특수관계자 거래 표 + 공급 계약 공시 숫자"""
    pick = lambda k: latest.get(k) or main.get(k) or []  # noqa: E731
    L = {"cust": pick("cust"), "cust_lines": pick("cust_lines")[:4], "supp": pick("supp"), "supp_lines": pick("supp_lines")[:3],
         "deal": pick("deal"), "party": main.get("party") or latest.get("party") or [], "rp": main.get("rp") or latest.get("rp") or [],
         "lv": main.get("lv") or 0, "rp_src": main["t"] if main.get("rp") else (latest["t"] if latest.get("rp") else "")}
    con = []
    for e in ev:
        b = e.get("b") or {}
        if e["k"] != "contract" or not b.get("v"):
            continue
        con.append({"d": e["d"], "rcp": e["rcp"], "t": e["t"], "what": b.get("what", ""), "who": b.get("who", ""), "rel": b.get("rel", ""),
                    "region": b.get("region", ""), "amt": round(b["amt"] / 1e8, 1) if b.get("amt") else None, "pct": b.get("pct"),
                    "sales": round(b["sales"] / 1e8) if b.get("sales") else None, "start": b.get("start"), "end": b.get("end"),
                    "hold": b.get("hold", ""), "fx": b.get("fx", ""), "biz": b.get("biz", ""),
                    "cancel": 1 if b.get("cancel") or "해지" in e["t"] else 0})
    L["contracts"] = con
    con = [x for x in con if not x["cancel"]]  # 합계에서는 해지 공시를 빼요
    y1 = (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")
    rev = ry[-1][1] if ry else None  # 최근 연 매출(억원)

    def tot(rows):
        a = [x["amt"] for x in rows if x["amt"]]
        return {"n": len(rows), "amt": round(sum(a), 1) if a else None, "pct": round(sum(x["pct"] for x in rows if x["pct"] is not None), 1) if rows else None,
                "of_rev": round(sum(a) / rev * 100, 1) if a and rev else None}
    L["c1y"] = tot([x for x in con if x["d"] >= y1])
    L["c3y"] = tot(con)
    # 진행 중인 계약(끝나는 날이 아직 안 온 것)의 금액 합 — 앞으로 매출로 잡힐 수 있는 몫
    live = [x for x in con if x["end"] and x["end"] >= TODAY.strftime("%Y-%m-%d")]
    L["live"] = tot(live)
    L["rev"] = rev
    return L


# ---------------------------------------------------------------- 미국 (SEC)
def sec(url, **k):
    for i in range(3):
        try:
            time.sleep(0.15)
            r = requests.get(url, headers=SEC, timeout=k.get("timeout", 60))
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            if i == 2:
                raise
            print("  SEC 재시도", url[-50:], str(e)[:60], flush=True)
            time.sleep(3 * (i + 1))


_TICK = {}


def cik_of(sym):
    if not _TICK:
        for v in sec("https://www.sec.gov/files/company_tickers.json").json().values():
            _TICK[v["ticker"].upper().replace(".", "-")] = int(v["cik_str"])
    return _TICK.get(sym.upper().replace(".", "-").replace("/", "-"))


US_TAGS = {
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"],
    "op": ["OperatingIncomeLoss"],
    "ni": ["NetIncomeLoss", "ProfitLoss"],
    "rnd": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "emp": [],
}


def us_series(facts, key, quarter=False):
    """{결산일: 값} 연간(330~400일) 또는 분기(80~100일)"""
    out = {}
    g = (facts.get("us-gaap") or {})
    for tag in US_TAGS[key]:
        u = ((g.get(tag) or {}).get("units") or {}).get("USD") or []
        got = {}
        for e in u:
            if not e.get("start") or not e.get("end"):
                continue
            d = (datetime.fromisoformat(e["end"]) - datetime.fromisoformat(e["start"])).days
            if not (80 <= d <= 100 if quarter else 330 <= d <= 400):
                continue
            if e["end"] not in got or e.get("filed", "") >= got[e["end"]][1]:
                got[e["end"]] = (e.get("val"), e.get("filed", ""))
        for end, (v, _) in got.items():
            if v is None:
                continue
            out[end] = max(out.get(end, v), v) if key == "rev" else out.get(end, v)
    return out


def us_quarters(facts):
    """분기 값: 10-Q 의 3개월 값 + (연간 - 앞 세 분기)로 4분기 채우기"""
    rq, oq = us_series(facts, "rev", True), us_series(facts, "op", True)
    ry, oy = us_series(facts, "rev"), us_series(facts, "op")
    for yd, yv in ry.items():
        e = datetime.fromisoformat(yd)
        qs = [k for k in rq if 250 <= (e - datetime.fromisoformat(k)).days <= 290 or 160 <= (e - datetime.fromisoformat(k)).days <= 200
              or 70 <= (e - datetime.fromisoformat(k)).days <= 110]
        if len(qs) == 3 and yd not in rq:
            rq[yd] = yv - sum(rq[k] for k in qs)
            if yd in oy and all(k in oq for k in qs):
                oq[yd] = oy[yd] - sum(oq[k] for k in qs)
    ends = sorted(rq)[-8:]
    return [[e[:7].replace("-", "."), round(rq[e] / 1e6, 1), None if oq.get(e) is None else round(oq[e] / 1e6, 1)] for e in ends]


EMP_RX = re.compile(r"(?:had|employ(?:ed|s)?|approximately|total of|workforce of|team of)\s+(?:approximately\s+|about\s+|over\s+|more than\s+)?"
                    r"([\d,]{2,9})\s+(?:full[- ]time\s+|total\s+|global\s+)?(?:employees|people|team members|associates|colleagues)", re.I)


def emp_of(text):
    for m in EMP_RX.finditer(text):
        n = num(m.group(1))
        if n and n >= 5:
            return int(n)
    return None


def text_of(url):
    t = sec(url, timeout=120).text
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", t, flags=re.S | re.I)
    return clean(t)


def grab(t, start_rx, end_rx, n):
    ms = list(re.finditer(start_rx, t, re.I))
    if not ms:
        return ""
    m = ms[1] if len(ms) > 1 else ms[0]  # 첫 번째는 보통 목차
    rest = t[m.start():]
    e = re.search(end_rx, rest[200:], re.I)
    return rest[: (e.start() + 200) if e else n][:n]


US_EV = {"1.01": ("contract", "📦 주요 계약"), "2.01": ("mna", "🤝 인수·매각 완료"), "2.05": ("plant", "🏭 구조조정·축소"),
         "2.06": ("plant", "🏭 자산 손상"), "2.02": ("result", "📊 실적 발표"), "7.01": ("ir", "🎤 IR·공정공시"), "1.02": ("contract", "📦 계약 해지")}


US_CUST_RX = (r"(?:accounted\s+for|represent(?:ed|s)?|comprised|constitut(?:ed|es))\s+(?:approximately\s+|about\s+|over\s+|more\s+than\s+)?\d{1,3}(?:\.\d+)?\s*%\s+of\s+(?:our\s+|the\s+company.s\s+)?"
              r"(?:total\s+|net\s+|consolidated\s+|gross\s+)*(?:revenues?|net\s+sales|sales|product\s+sales)|(?:largest|significant|major|principal)\s+customers?|customer\s+concentration")
US_SUPP_RX = (r"sole[- ]source|single[- ]source|(?:key|principal|primary|largest|major|third[- ]party)\s+suppliers?|contract\s+manufactur\w+|"
              r"(?:supply|purchase|offtake)\s+agreement")
US_DEAL_RX = r"(?:license|licensing|collaboration|supply|purchase|offtake|master\s+services|distribution|strategic)\s+agreement\s+with|partnership\s+with|agreement\s+with\s+[A-Z]"


US_SKIP = re.compile(r"•|●|table of contents|forward-looking|exhibit\s+\d", re.I)
US_FIN = re.compile(r"\blease\b|warrant|at-the-market|\bATM\b|offering|debenture|credit agreement|indenture|senior notes|underwrit|escrow|"
                    r"employment agreement|severance|registration rights|standby equity|share purchase agreement|cash requirements", re.I)
US_NAMED = re.compile(r"\b[A-Z][\w&.-]+(?:\s+[A-Z][\w&.-]+)*,?\s+(?:Inc|Corp|Corporation|Ltd|LLC|Co\.|Company|S\.A|AG|GmbH|N\.V|plc|Limited)\b|\(“[A-Z][\w ]+”\)|"
                      r"\b(?:Apple|Amazon|Microsoft|Google|Alphabet|Meta|NVIDIA|TSMC|Samsung|SK hynix|Walmart|Tesla|Intel|AMD|Broadcom|Oracle|OpenAI|Sanofi|Roche|Pfizer|Merck|Novartis)\b")


def en_lines(text, rx, n=6, w=420, need_pct=False, fin_ok=False):
    """영문 글에서 rx 가 있는 문장(마침표 기준)만 골라요. 숫자(%)나 회사 이름이 있는 문장을 먼저, 위험 요인 목록·일반론은 뒤로"""
    cand = []
    text = re.sub(r"\s*\d*\s*Table of Contents\s*", " ", text or "", flags=re.I)
    for m in re.finditer(rx, text, re.I):
        a = max(text.rfind(". ", 0, m.start()) + 2, m.start() - w)
        b = text.find(". ", m.end())
        b = b + 1 if 0 <= b < m.end() + w else m.end() + w // 2
        x = re.sub(r"[\s\u200b]+", " ", text[a:b]).strip()
        if len(x) < 40 or sum(ch.isdigit() for ch in x) > len(x) * 0.25 or US_SKIP.search(x) or (not fin_ok and US_FIN.search(x)):
            continue
        sc = (2 if re.search(r"\d\s*%", x) else 0) + (2 if US_NAMED.search(x) else 0) - (2 if re.match(r"(If|Any|There|Such|These)\b", x) else 0) \
            - (1 if re.search(r"\b(may|could)\b", x) else 0)
        if need_pct and not re.search(r"\d\s*%", x):
            sc -= 1
        if any(x[:60] in o[1] or o[1][:60] in x for o in cand):
            continue
        cand.append((sc, x[:600], m.start()))
    good = sorted([c for c in cand if c[0] >= 1], key=lambda c: -c[0])[:n]
    return [c[1] for c in sorted(good, key=lambda c: c[2])]


def k8_body(u):
    """8-K 1.01(주요 계약) 본문 앞부분 — 누구와 어떤 계약인지"""
    t = text_of(u)
    ms = list(re.finditer(r"item\s*1\.0[12]\.?\s*(entry\s+into|termination\s+of)", t, re.I)) or list(re.finditer(r"item\s*1\.0[12]", t, re.I))
    if not ms:
        return {"v": 2}
    x = t[ms[0].start():]
    x = re.sub(r"^item\s*1\.0[12]\.?\s*((entry\s+into|termination\s+of)\s+a\s+material\s+definitive\s+agreement\.?)?", "", x, flags=re.I).strip()
    e = re.search(r"item\s*(1\.0[2-9]|2\.\d\d|3\.\d\d|5\.\d\d|7\.01|8\.01|9\.01)", x, re.I)
    x = x[: e.start()] if e and e.start() > 100 else x
    fin = bool(re.search(r"credit agreement|indenture|senior notes|underwriting agreement|term loan|revolving|at-the-market|sales agreement with .{0,40}(securities|capital|markets)|\blease\b", x[:600], re.I))
    return {"v": 2, "what": x[:700], "fin": fin}


def collect_us(tk, name, c, watch=False):
    every = 3 if watch else REFRESH_DAYS
    if c.get("listed") and (TODAY - datetime.fromisoformat(c["listed"]).replace(tzinfo=KST)).days < every and c.get("o") and c.get("lv") == LINK_V:
        return True
    cik = cik_of(tk)
    if not cik:
        return True
    sub = sec(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    facts = sec(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", timeout=90).json().get("facts") or {}
    rec = (sub.get("filings") or {}).get("recent") or {}
    tenk, events = [], []
    cut = (TODAY - timedelta(days=365 * YEARS_BACK)).strftime("%Y-%m-%d")
    for form, day, acc, doc, items, rd in zip(rec.get("form", []), rec.get("filingDate", []), rec.get("accessionNumber", []), rec.get("primaryDocument", []),
                                             rec.get("items", [""] * len(rec.get("form", []))), rec.get("reportDate", [""] * len(rec.get("form", [])))):
        u = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}"
        if form in ("10-K", "20-F", "40-F") and len(tenk) < 3:
            tenk.append({"u": u, "d": day, "per": (rd or day)[:7].replace("-", "."), "form": form})
        if form.startswith("8-K") and day >= cut:
            for it in [x.strip() for x in (items or "").split(",")]:
                if it in US_EV:
                    k, lb = US_EV[it]
                    events.append({"k": k, "d": day, "t": f"8-K {it} {lb[2:]}", "u": u})
                    break
    c.setdefault("tenk", {})
    if c.get("lv") != LINK_V and tenk:  # 거래 관계 문장을 새로 뽑으려고 최신 10-K 를 다시 읽어요
        c["tenk"].pop(tenk[0]["u"], None)
    for i, t in enumerate(tenk):
        if t["u"] in c["tenk"]:
            continue
        if time.time() - T0 > BUDGET + 6 * 60:
            return False
        try:
            txt = text_of(t["u"])
            body = grab(txt, r"item\s*1\.?\s*business", r"item\s*1a\.?\s*risk\s*factors", 60000)
            rec_ = {"emp": emp_of(body) or emp_of(txt), "per": t["per"], "d": t["d"], "form": t["form"]}
            if i == 0:
                md = grab(txt, r"item\s*7\.?\s*management.?s\s+discussion", r"item\s*7a\.?\s*quantitative", 80000)
                ro = re.search(r"results\s+of\s+operations", md[300:], re.I)
                c["texts"] = {"business": body[:14000], "mdna": (md[ro.start() + 300:] if ro else md)[:12000],
                              "plants": " ".join(pick_lines(txt, r"(new|additional|expand\w*)\s+(manufacturing\s+)?(facility|plant|factory|capacity)|"
                                                                 r"(clos\w+|consolidat\w+|exit\w*)\s+(of\s+)?(our\s+)?(manufacturing\s+)?(facility|plant|factory|site)|restructuring plan", n=6, w=300))}
                c["src"] = t
                c["links"] = {"cust_lines": en_lines(txt, US_CUST_RX, 6, need_pct=True, fin_ok=True), "supp_lines": en_lines(txt, US_SUPP_RX, 5), "deal_lines": en_lines(txt, US_DEAL_RX, 6)}
            c["tenk"][t["u"]] = rec_
        except Exception as e:  # noqa: BLE001
            print("  10-K 실패", tk, str(e)[:80], flush=True)
            c["tenk"][t["u"]] = {"fail": 1, "per": t["per"]}
    c["tenk"] = {k: v for k, v in c["tenk"].items() if k in {t["u"] for t in tenk}}
    # 8-K 1.01 주요 계약 본문(최신 8건): 계약 상대와 내용
    c.setdefault("k8", {})
    for e in [e for e in events if e["t"].startswith("8-K 1.0")][:8]:
        if e["u"] in c["k8"] or time.time() - T0 > BUDGET + 6 * 60:
            continue
        try:
            c["k8"][e["u"]] = k8_body(e["u"])
        except Exception as ex:  # noqa: BLE001
            print("  8-K 실패", tk, str(ex)[:60], flush=True)
    c["k8"] = {k: v for k, v in c["k8"].items() if k in {e["u"] for e in events}}
    for e in events:
        k8 = c["k8"].get(e["u"]) or {}
        if k8.get("what"):
            e["b"] = {"what": k8["what"]}
            if k8.get("fin"):
                e["fin"] = 1
    ser = {k: us_series(facts, k) for k in ("rev", "op", "ni", "rnd", "capex")}
    ends = sorted(ser["rev"])[-5:]
    fy = [[e[:7].replace("-", "."), round(ser["rev"][e] / 1e6, 1), None if ser["op"].get(e) is None else round(ser["op"][e] / 1e6, 1)] for e in ends]
    rnd = [[e[:7].replace("-", "."), None if ser["rnd"].get(e) is None else round(ser["rnd"][e] / 1e6, 1),
            None if ser["rnd"].get(e) is None or not ser["rev"][e] else round(ser["rnd"][e] / ser["rev"][e] * 100, 1)] for e in ends[-3:]]
    capex = [[e[:7].replace("-", "."), None if ser["capex"].get(e) is None else round(ser["capex"][e] / 1e6, 1)] for e in ends[-3:]]
    staff = [[v["per"], v["emp"]] for v in sorted(c["tenk"].values(), key=lambda v: v.get("per", "")) if v.get("emp")]
    c["o"] = {"fin_y": fy, "fin_q": us_quarters(facts), "rnd": rnd, "capex": capex, "staff": staff, "events": events[:40],
              "sic": sub.get("sicDescription") or "", "cik": cik}
    c["listed"] = TODAY.strftime("%Y-%m-%d")
    c["done"] = TODAY.strftime("%Y-%m-%d")
    if c.get("links") is not None or not tenk:
        c["lv"] = LINK_V
    return True


def build_us(tk, name, c):
    o0 = c.get("o")
    if not o0:
        return None
    fy, fq, st, rnd = o0["fin_y"], o0["fin_q"], o0["staff"], o0["rnd"]
    y1 = (TODAY - timedelta(days=365)).strftime("%Y-%m-%d")
    cnt = {}
    for e in o0["events"]:
        if e["d"] >= y1:
            cnt[e["k"]] = cnt.get(e["k"], 0) + 1
    # 연구개발 비율은 최근 연 매출과 같은 해 값만 (그 해 값이 없으면 옛 해 값을 쓰지 않아요)
    ry_ = [x for x in rnd if fy and x[0] == fy[-1][0]]
    rr = [x[2] for x in rnd if x[2] is not None]
    rcur = ry_[0][2] if ry_ else None
    rprev = rnd[-2][2] if rcur is not None and len(rnd) >= 2 and rnd[-1] is ry_[0] else None
    o = dict(o0, mk="us", code=tk, name=name, link=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={o0['cik']}&type=10-K",
             src={"main": {"t": (c.get("src") or {}).get("form", "10-K") + " " + (c.get("src") or {}).get("per", ""), "u": (c.get("src") or {}).get("u", ""),
                           "d": (c.get("src") or {}).get("d", "")}},
             ev_1y=cnt)
    lk = dict(c.get("links") or {})
    lk["contracts"] = [{"d": e["d"], "u": e["u"], "t": e["t"], "what": (e.get("b") or {}).get("what", "")} for e in o0["events"] if e["k"] == "contract" and not e.get("fin")][:20]
    o["links"] = lk
    o["sum"] = {"rev": fy[-1][1] if fy else None, "rev_g": grow(fy[-1][1], fy[-2][1]) if len(fy) >= 2 else None,
                "opm": round(fy[-1][2] / fy[-1][1] * 100, 1) if fy and fy[-1][2] is not None and fy[-1][1] else None,
                "q_g": grow(fq[-1][1], fq[-5][1]) if len(fq) >= 5 else None, "q_per": fq[-1][0] if fq else "",
                "staff": st[-1][1] if st else None, "staff_tr": trend_word([s[1] for s in st], 3) if len(st) >= 2 else "",
                "staff_g": grow(st[-1][1], st[0][1]) if len(st) >= 2 else None,
                "rnd": rcur, "rnd_tr": ("늘어남" if rcur - rprev >= 0.5 else "줄어듦" if rcur - rprev <= -0.5 else "비슷함") if rprev is not None else "",
                "rnd_per": fy[-1][0] if rcur is not None else "", "rnd_chk": "" if rcur is not None or not rr else "없음",
                "plant": cnt.get("plant", 0), "contract": cnt.get("contract", 0), "ir": cnt.get("ir", 0), "util": None}
    return o


# ---------------------------------------------------------------- 연결된 회사 찾기 (보드 안의 다른 종목)
# 국내 보고서에는 미국 회사를 한글로 적는 일이 많아서 큰 회사 몇 곳은 한글 이름도 찾아요.
US_KO = {"AAPL": ["애플"], "TSLA": ["테슬라"], "NVDA": ["엔비디아"], "MSFT": ["마이크로소프트"], "GOOGL": ["구글"], "GOOG": ["구글"], "AMZN": ["아마존"],
         "META": ["메타플랫폼"], "INTC": ["인텔"], "QCOM": ["퀄컴"], "MRK": ["머크", "MSD"], "LLY": ["일라이 릴리", "일라이릴리"], "PFE": ["화이자"],
         "JNJ": ["존슨앤드존슨", "존슨앤존슨", "얀센"], "BA": ["보잉"], "GE": ["제너럴일렉트릭"], "AMGN": ["암젠"], "ABBV": ["애브비"], "MU": ["마이크론"],
         "AVGO": ["브로드컴"], "TSM": ["TSMC"], "GM": ["제너럴모터스", "GM"], "F": ["포드"], "CAT": ["캐터필러"], "LMT": ["록히드마틴"], "PLUG": ["플러그파워", "플러그 파워"],
         "ORCL": ["오라클"], "CSCO": ["시스코"], "AMD": ["AMD"], "WMT": ["월마트"], "COST": ["코스트코"], "NFLX": ["넷플릭스"]}
_SUF = r"(,?\s+(inc|incorporated|corp|corporation|co|company|holdings?|group|ltd|limited|plc|n\.?v|s\.?a|ag|se|class\s+[a-c]|the)\.?)+$"


def aliases(o):
    out = set()
    nm = re.sub(r"\s*\(.*?\)\s*", " ", o["name"] or "").strip()
    if o["mk"] == "kr":
        nm = re.sub(r"^(주식회사|㈜|\(주\))\s*|\s*(주식회사|㈜)$", "", nm)
        if re.search(r"우[A-C]?$|\d우$", nm) and len(nm) > 3:
            return set()
        if len(nm) >= 3 or re.search(r"[A-Za-z]", nm) and len(nm) >= 4:
            out.add(nm)
    else:
        base = re.sub(_SUF, "", nm, flags=re.I).strip(" ,.")
        if len(base) >= 4:
            out.add(base)
        out.update(US_KO.get(o["code"], []))
    return out


KO_ABBR = [("에이치디", "HD"), ("엘지", "LG"), ("에스케이", "SK"), ("케이티", "KT"), ("씨제이", "CJ"), ("지에스", "GS"), ("엘에스", "LS"), ("에이치엘", "HL"),
           ("주식회사", ""), ("㈜", ""), ("(주)", "")]


def link_texts(o):
    """[(종류, 글)] — 이 회사 자료에서 다른 회사 이름을 찾을 곳 ('에이치디현대중공업 주식회사' -> 'HD현대중공업')"""
    out = []
    for k, t in _link_texts(o):
        for a, b in KO_ABBR:
            t = t.replace(a, b)
        out.append((k, re.sub(r"(?<=[가-힣A-Z])\s+(?=[,|)]|$)", "", t)))
    return out


def _link_texts(o):
    L = o.get("links") or {}
    out = []
    for k in ("cust", "supp", "deal", "party", "rp"):
        for t in L.get(k) or []:
            # 첫 칸이 '사업부문·구분' 같은 묶음 이름이면 그 칸은 거래 상대가 아니라서 빼요(LG화학 표의 'LG에너지솔루션' 부문 같은 것)
            seg = bool(t["rows"]) and re.search(r"사업\s*부문|^\s*부\s*문|^\s*구\s*분|사업\s*부|회\s*사\s*명?$|법인", t["rows"][0][0] or "") and k in ("supp", "cust")
            for r in t["rows"][1:]:
                out.append((k, " | ".join(x for x in (r[1:] if seg else r) if x)))
    for k in ("cust_lines", "supp_lines", "deal_lines"):
        for x in L.get(k) or []:
            out.append((k.split("_")[0] + "_l", x))
    for x in L.get("contracts") or []:
        if x.get("cancel"):
            continue
        out.append(("contract", " | ".join(str(v) for v in (x.get("who"), x.get("what"), f"{x['amt']}억원" if x.get("amt") else "", f"매출 대비 {x['pct']}%" if x.get("pct") is not None else "") if v)))
    return out


LINK_KIND = {"cust": "고객(이 회사가 판매)", "supp": "공급사(이 회사가 사 옴)", "deal": "주요 계약 상대", "party": "계열사·대주주 거래",
             "rp": "특수관계자 거래", "contract": "공급 계약 상대"}


def link_graph(items):
    """보드 안 종목끼리 서로의 거래 자료에 이름이 나오면 잇기. o["links"]["out"]=[내 자료에 나온 회사], ["in"]=[나를 적은 회사]"""
    al = {}
    for o in items:
        for a in aliases(o):
            al.setdefault(a, set()).add(o["mk"] + ":" + o["code"])
    names = sorted((a for a, ks in al.items() if len(ks) == 1), key=len, reverse=True)
    if not names:
        return
    # 한글로 끝나는 이름은 뒤에 조사만 붙을 때 인정('HD현대'가 'HD현대중공업' 안에서 잡히지 않게)
    ko_end = r"(?=[^가-힣]|$|(?:에게|에서|에|와|과|의|을|를|은|는|이|가|로|으로|및|등|향|그룹|계열|사)(?![가-힣]))"
    rx = re.compile("|".join((r"(?<![가-힣A-Za-z])" if re.match(r"[A-Za-z]", a) else r"(?<![가-힣])") + re.escape(a)
                             + (r"(?![A-Za-z])" if re.search(r"[A-Za-z]$", a) else ko_end if re.search(r"[가-힣]$", a) else "") for a in names))
    byk = {o["mk"] + ":" + o["code"]: o for o in items}
    for o in items:
        o.setdefault("links", {})["out"], o["links"]["in"] = [], []
    for o in items:
        me = o["mk"] + ":" + o["code"]
        found = {}
        for kind0, txt in link_texts(o):
            line = kind0.endswith("_l")  # 문장에서 찾은 것: 비율(%)은 다른 뜻일 수 있어서 안 붙여요
            kind = kind0[:-2] if line else kind0
            for m in rx.finditer(txt):
                k = next(iter(al[m.group(0)]))
                if k == me:
                    continue
                pct = None
                if kind in ("cust", "supp", "contract") and not line:
                    pm = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", txt[m.end():m.end() + 160])
                    pct = float(pm.group(1)) if pm and float(pm.group(1)) <= 100 else None
                f = found.setdefault((k, kind), {"k": k, "kind": kind, "n": 0, "pct": None, "ex": "", "tbl": 0})
                if not line:
                    f["tbl"] = 1
                f["n"] += 1
                if pct is not None and f["pct"] is None:
                    f["pct"] = pct
                if not f["ex"]:
                    a = max(0, m.start() - 60)
                    f["ex"] = ("…" if a else "") + txt[a:m.end() + 120].strip()
        for f in found.values():
            other = byk[f["k"]]
            o["links"]["out"].append(dict(f, name=other["name"], lab=LINK_KIND.get(f["kind"], f["kind"])))
            other["links"]["in"].append(dict(f, k=me, name=o["name"], lab=LINK_KIND.get(f["kind"], f["kind"])))


# ---------------------------------------------------------------- 보이토스 정리(예약 작업)용
LINKS_SCHEMA = {
    "summary": "누구에게 팔고 누구에게서 사는지, 어떤 계약으로 매출이 생기는지 2~3문장",
    "customers": [{"name": "고객·판매처 이름 (보고서에 'A사'처럼 가려져 있으면 그대로)", "rel": "관계(계열사·해외 고객·정부 등)", "share": "매출 비중(%) 숫자, 모르면 null",
                   "amount": "그 고객 매출액(단위 포함), 없으면 ''", "basis": "근거 표·공시 이름"}],
    "suppliers": [{"name": "공급사·매입처", "rel": "무엇을 사 오는지", "share": "매입 비중(%) 숫자, 모르면 null", "amount": "매입액, 없으면 ''", "basis": "근거"}],
    "contracts": [{"who": "계약 상대(비공개면 '비공개')", "what": "계약 내용", "amount": "금액", "ratio": "매출 대비 %", "period": "기간", "basis": "공시 날짜·이름"}],
    "linked_rev": "연결된 회사들에서 나오는 매출이 어느 정도인지: 주요 매출처 비중 합, 특수관계자·계열사 매출액과 연 매출 대비 %, 최근 1년 공급 계약 금액 합과 연 매출 대비 %를 숫자와 계산식으로. 확인이 안 되면 '확인 어려움'과 이유",
    "gaps": ["거래 관계에서 확인 못 한 것 (상대방 비공개, 매출처 미기재 등)"],
}
SCHEMA = {
    "one_line": "이 회사를 한 문장으로 (무엇을 만들어 누구에게 팔아 돈을 버는지)",
    "what": "어떤 회사인지 2~3문장 (분야, 주력 사업, 위치)",
    "products": [{"name": "품목·사업부 이름", "what": "무엇인지 쉬운 말로", "share": "매출 비중(%) 숫자, 모르면 null",
                  "sales": "매출액과 흐름 (예: 1,815억원, 3년 새 1,069억→1,815억)", "volume": "판매량·생산량·수주 잔고 등 물량 수준, 없으면 ''",
                  "verdict": "잘 팔림 | 늘어나는 중 | 비슷함 | 주춤 | 부진 | 새 품목 | 판단 어려움", "why": "그렇게 본 이유 (근거 숫자)",
                  "profit": "이 품목이 이익에서 차지하는 몫·이익률 (부문별 영업이익이 있으면), 없으면 ''", "basis": "근거가 된 보고서·표 이름"}],
    "new_items": [{"name": "새로 더해진 품목·사업", "when": "언제부터", "status": "지금 판매 상황 (매출·계약·허가 단계)", "basis": "근거"}],
    "volume": "회사 전체로 본 판매량·생산량·가동률·수주 잔고 수준 한두 문장",
    "people": {"trend": "늘어남 | 비슷함 | 줄어듦 | 자료 없음", "text": "직원 수 흐름과 근속·급여 변화, 이유가 있으면"},
    "rnd": {"trend": "늘어남 | 비슷함 | 줄어듦 | 자료 없음", "text": "연구개발비와 매출 대비 비율 흐름, 무엇에 쓰는지"},
    "plants": {"trend": "늘리는 중 | 유지 | 줄이는 중 | 자료 없음", "text": "공장·설비 신설·증설·축소·가동률, 투자 금액과 시기"},
    "customers": "주요 고객·판매처·수출 비중 (있으면)",
    "deals": "최근 1년 공급 계약·인수합병·기술이전 같은 굵직한 일과 크기 (매출 대비 %)",
    "ir": "IR(기업설명회)에서 회사가 강조한 것 또는 최근 IR 일정, 없으면 ''",
    "good": ["좋아지는 점 (숫자 근거)"], "watch": ["지켜볼 점·위험 (숫자 근거)"],
    "gaps": ["자료에 없어서 확인 못 한 것"],
    "links": LINKS_SCHEMA,
}
SYSTEM = ("너는 투자 보드의 비서 '보이토스'다. 아래 자료(DART 사업·분기보고서 표와 글, 수시공시, 실적; 미국은 SEC 10-K·XBRL)만 써서 "
          "회사 프로필을 schema 모양 JSON 으로 쓴다. 자료에 없는 숫자·사실은 만들지 않는다. 숫자는 자료 그대로 옮기고 단위를 붙인다. "
          "품목마다 verdict 는 매출 흐름 숫자(여러 해 표, 분기 비중)로 정하고 why 에 비교한 숫자를 적는다. 확인이 안 되면 '판단 어려움' 과 gaps 에 적는다. "
          "새 품목은 올해 표에 처음 나온 품목, 사업 개요·연구개발 실적·공시에 나온 신제품·신사업을 찾는다. "
          "거래 관계(links)는 data.links 의 주요 매출처·매입처·주요 계약·대주주 거래·특수관계자 거래 표, 공급 계약 공시(contracts: 금액 억원·매출 대비 %), "
          "연결된 보드 종목(out·in), 미국은 10-K 고객·공급사 문장과 8-K 계약으로 쓴다. 비중·금액은 표에 있는 숫자만, 합·비율을 직접 계산했으면 계산식을 적는다. "
          "bio_press(바이오·제약 전문 언론사 기사, TIER_2_PRESS·한 곳 보도)가 있으면 파이프라인·임상·기술이전 흐름의 참고로만 읽고, "
          "프로필 숫자는 보고서 숫자만 쓴다. 기사 내용을 쓰면 '보도 기준'과 매체 이름·source_url 을 적는다. "
          "쉬운 우리말, 존댓말 아닌 짧은 평서문. 매수·매도 권유는 하지 않는다.")


LINKS_N = 15  # 하루에 거래 관계만 따로 정리하는 회사 수


def lsig_of(o):
    L = o.get("links") or {}
    return f"{L.get('lv', 0)}|{len(L.get('contracts') or [])}|{(L.get('contracts') or [{}])[0].get('d', '')}|{len(L.get('in') or [])}"


def tx_of(tx, key):
    return tx.get(key, {})


def ai_dump(path, n=12):
    d = load("docs/profile.json", {}) or {}
    tx = load("data/profile_texts.json", {}) or {}
    ai = (load("docs/profile_ai.json", {}) or {}).get("items") or {}
    import biopress  # noqa: PLC0415  🧬 바이오·제약 전문 언론사 기사 (2026-12-21)
    bio = biopress.load()
    pri = lambda o: (0 if "감시" in o.get("tags", []) else 1 if set(o.get("tags", [])) & {"발굴", "검토"} else 2, -(o.get("cap") or 0))  # noqa: E731
    todo = []
    for o in sorted(d.get("items", []), key=pri):
        key = o["mk"] + ":" + o["code"]
        cur = ai.get(key)
        src = (o.get("src") or {})
        sig = (src.get("main") or {}).get("rcp") or (src.get("main") or {}).get("u") or ""
        sig += "|" + ((src.get("q") or {}).get("rcp") or "")
        if cur and cur.get("sig") == sig:
            continue
        slim = {k: v for k, v in o.items() if k not in ("tags", "sum")}
        todo.append({"id": key, "name": o["name"], "sig": sig, "lsig": lsig_of(o), "data": slim, "texts": tx_of(tx, key),
                     "bio_press": biopress.pack([o["name"]], bio) if bio.get("items") else None})
        if len(todo) >= n:
            break
    # 이미 정리된 회사 중 거래 관계(links)가 아직 없거나, 거래 자료가 새로 읽힌 회사: links 만 따로 채워요(가벼운 자료만)
    ltodo = []
    if len(todo) < n + LINKS_N:
        for o in sorted(d.get("items", []), key=pri):
            key = o["mk"] + ":" + o["code"]
            cur = ai.get(key)
            L = o.get("links") or {}
            if not cur or any(t["id"] == key for t in todo) or not (L.get("lv") or o["mk"] == "us"):
                continue
            lsig = lsig_of(o)
            if (cur.get("links") or {}).get("lsig") == lsig:
                continue
            tk_ = tx_of(tx, key)
            ltodo.append({"id": key, "name": o["name"], "lsig": lsig, "rev": {"fin_y": o.get("fin_y"), "sum": o.get("sum")}, "links": L,
                          "texts": {k: v for k, v in tk_.items() if re.search(r"sales|deal|party|business", k)}})
            if len(ltodo) >= LINKS_N:
                break
    out = {"how": "todo 의 회사마다 data(표·숫자)와 texts(보고서 글)를 system 대로 읽고 schema 모양 JSON 을 만들어 docs/profile_ai.json 의 items[id] 에 "
                  "넣는다 (t = 정리 시각 ISO, by = 'scheduled', sig = todo 의 sig 그대로, links 칸도 schema.links 대로 채우고 links.lsig = todo 의 lsig). "
                  "links_todo 의 회사는 이미 정리돼 있으니 items[id].links 만 links_schema 모양으로 바꿔 넣고(lsig = links_todo 의 lsig 그대로, t = 정리 시각) 다른 칸은 그대로 둔다. "
                  "updated 도 고친다. 다른 회사는 그대로 둔다. 숫자는 data·texts·links 에 있는 것만 쓰고, 쓴 숫자가 그 안에 있는지 스크립트로 확인한다.",
           "system": SYSTEM, "schema": SCHEMA, "links_schema": LINKS_SCHEMA, "left": sum(1 for o in d.get("items", []) if (ai.get(o["mk"] + ":" + o["code"]) or {}).get("sig") is None),
           "todo": todo, "links_todo": ltodo}
    Path(path).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"정리할 회사 {len(todo)}곳, 거래 관계만 정리할 회사 {len(ltodo)}곳 (아직 정리 안 된 회사 {out['left']}곳) -> {path}")


# ---------------------------------------------------------------- 실행
def caps():
    wb = load("docs/whobuys.json", {}) or {}
    return {s["c"]: s.get("cap") or 0 for s in wb.get("stocks", [])}


def main():
    if "--ai-dump" in ARGV:
        from datasync import pull  # noqa: PLC0415
        if not (ROOT / "docs" / "profile.json").exists():
            try:
                pull()
            except Exception as e:  # noqa: BLE001
                print("data 브랜치 받기 실패", e)
        n = int(ARGV[ARGV.index("--n") + 1]) if "--n" in ARGV else 12
        return ai_dump(ARGV[ARGV.index("--ai-dump") + 1], n)
    cache = load("data/profile_cache.json", {}) or {}
    cache.setdefault("kr", {})
    cache.setdefault("us", {})
    kr, us, tags = universe()
    if ONLY:
        kr = {k: v for k, v in kr.items() if k in ONLY}
        us = {k: v for k, v in us.items() if k in ONLY}
    cap = caps()
    cmap = {}
    if DKEY:
        # 고유번호 목록(corpCode.xml, 큰 zip)은 러너에 따라 받기가 끊겨요 -> 지분 구조가 받아 둔 목록을 먼저 씀
        oc = (load("data/ownership_cache.json", {}) or {}).get("corp") or {}
        if oc.get("map") and oc.get("d") and (TODAY - datetime.fromisoformat(oc["d"]).replace(tzinfo=KST)).days < 30:
            cache["corp"] = oc
        for i in range(3):
            try:
                cmap = corp_codes(cache)
                print("OpenDART 사용, 고유번호", len(cmap), flush=True)
                break
            except Exception as e:  # noqa: BLE001
                print("OpenDART 고유번호 실패", i + 1, str(e)[:100], flush=True)
                time.sleep(20)
        if not cmap:
            old = (cache.get("corp") or {}).get("map") or {}
            cmap = old
            print("고유번호 옛 목록", len(old), "개로" if old else "없음, 웹 화면으로", flush=True)
    print("대상 국내", len(kr), "미국", len(us), flush=True)

    def prio(code):
        c = cache["kr"].get(code) or {}
        t = tags[code]
        return (0 if "감시" in t else 1 if t & {"발굴", "검토"} else 2, 0 if not c.get("done") else 1, c.get("done") or "", -cap.get(code, 0))
    pending, n = [], 0
    for code in sorted(kr, key=prio):
        if time.time() - T0 > BUDGET:
            pending.append(code)
            continue
        c = cache["kr"].setdefault(code, {})
        if c.get("done") == TODAY.strftime("%Y-%m-%d"):
            continue
        print("국내", code, kr[code], flush=True)
        try:
            ok = collect_kr(code, kr[code], c, watch="감시" in tags[code], cc=cmap.get(code))
        except Exception as e:  # noqa: BLE001
            print("  실패", code, str(e)[:120], flush=True)
            ok = False
        if not ok:
            pending.append(code)
        n += 1
        if n % 8 == 0:
            CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    for tk in sorted(us, key=lambda t: (0 if "감시" in tags[t] else 1)):
        c = cache["us"].setdefault(tk, {})
        if time.time() - T0 > BUDGET + 8 * 60:
            pending.append(tk)
            continue
        try:
            if not collect_us(tk, us[tk], c, watch="감시" in tags[tk]):
                pending.append(tk)
        except Exception as e:  # noqa: BLE001
            print("  미국 실패", tk, str(e)[:120], flush=True)
    if not ONLY:
        cache["kr"] = {k: v for k, v in cache["kr"].items() if k in kr}
        cache["us"] = {k: v for k, v in cache["us"].items() if k in us}
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    items, texts = [], {}
    for code, name in kr.items():
        c = cache["kr"].get(code)
        if not c:
            continue
        try:
            o = build_kr(code, name, c)
        except Exception as e:  # noqa: BLE001
            print("  묶기 실패", code, str(e)[:100], flush=True)
            o = None
        if o:
            o["tags"] = sorted(tags[code])
            o["cap"] = cap.get(code)
            items.append(o)
            tx = {}
            for r in [o["src"]["main"]] + ([o["src"]["q"]] if o["src"].get("q") else []):
                for k, v in ((c.get("texts") or {}).get(r["rcp"]) or {}).items():
                    tx[f"{r['t']} · {k}"] = v
            texts["kr:" + code] = tx
    for tk, name in us.items():
        c = cache["us"].get(tk)
        if not c:
            continue
        o = build_us(tk, name, c)
        if o:
            o["tags"] = sorted(tags[tk])
            items.append(o)
            texts["us:" + tk] = c.get("texts") or {}
    old = load("docs/profile.json", {}) or {}
    if ONLY:
        keep = {(x["mk"], x["code"]) for x in items}
        items += [x for x in old.get("items", []) if (x["mk"], x["code"]) not in keep]
        tx_old = load("data/profile_texts.json", {}) or {}
        texts = dict(tx_old, **texts)
    link_graph(items)
    out = {"updated": NOW.isoformat(timespec="seconds"), "items": items, "pending": len(pending),
           "n_kr": len(kr), "n_us": len(us),
           "src": ["DART 전자공시 정기보고서(사업의 내용: 주요 제품·매출·생산설비·연구개발, 직원 현황, 경영진단)",
                   "DART 수시공시(공급 계약·시설 투자·인수합병·기술·IR·잠정 실적)", "네이버 증권(연간·분기 실적)",
                   "거래 관계: DART 사업보고서 주요 매출처·매입처·경영상 주요 계약·대주주 등과의 거래·재무제표 주석 특수관계자 거래, 단일판매ㆍ공급계약 공시(상대방·금액·매출 대비)",
                   "미국 SEC EDGAR(10-K 사업 설명·직원·고객 비중·공급사, XBRL 실적·연구개발비·설비투자, 8-K 주요 사건·1.01 계약 본문)"]}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    TEXTS.write_text(json.dumps(texts, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", OUT, len(items), "남은 종목", len(pending), round(time.time() - T0), "초", flush=True)


if __name__ == "__main__":
    main()
