#!/usr/bin/env python3
"""🌱 새싹 후보 보조 점검 → docs/sprout.json (data 브랜치, AI 없음) (2026-12-29 사용자 요청)

review.py 가 고른 새싹 후보마다 더 살펴볼 것을 붙여요. **후보·점수·빼는 규칙은 바꾸지 않아요.** 모두 참고용이에요.
  gpm 매출총이익률 방향 · backlog 수주잔고와 큰 고객 · listing 상장 형태
  dilution 잠재 희석률 · put 12개월 안 조기상환 청구 · ocf 영업현금흐름 추세
  wind 산업·지표 정합성(산업 진단·수출입·지표해석) · disc 공시 이력(정정 반복·내부통제)
값마다 as_of_timestamp·max_age_hours·source_tier·source_url·resolved 를 적고, 원문에서 못 읽은 값은 '미확인'으로 둬요.

  python3 collector/sprout.py --build [--budget 15] [--only kr:476060]
  python3 collector/sprout.py --check
"""
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
OUT = D / "sprout.json"
CACHE = ROOT / "data" / "sprout_cache.json"
KST = timezone(timedelta(hours=9))
V = 1                 # 읽는 법을 바꾸면 올려요. 옛 캐시를 버리고 원문을 다시 읽어요
GPM_BAND = 1.0        # 매출총이익률이 이만큼(%포인트) 넘게 움직여야 개선·악화
OCF_BAND = 0.10       # 영업현금흐름이 10% 넘게 움직여야 개선·악화
DIL_WARN = 10.0       # 잠재 희석률 주의 표시 선(%)
IND_DAYS = 20         # 산업 진단이 이보다 오래되면 순풍·역풍에 넣지 않음(industry.py OLD_DAYS 와 같게)
UNK = "미확인"
FIL, API, AI = "primary_filing", "aggregator_api", "board_summary"
KEYS = ("gpm", "backlog", "listing", "dilution", "put", "ocf", "wind", "disc")
DIRS = ("개선", "비슷", "악화", "혼조", UNK)
WINDS = ("순풍", "역풍", "엇갈림", "중립", "자료 부족")

# 업종 이름(네이버·SEC) → 산업 진단의 산업, 수출 품목, 지표해석 묶음. 위에서부터 처음 맞는 줄
SECTORS = [
    (r"반도체|Semiconductor", "반도체", "반도체", "chip"),
    (r"디스플레이", "디스플레이·전자부품", "디스플레이", "chip"),
    (r"통신장비|Communications Equipment", "통신", "무선통신기기", "chip"),
    (r"건강관리장비|건강관리기술|Electromedical|Medical Lab|Surgical", "의료기기", "바이오헬스", "growth"),
    (r"제약|생물공학|Pharmaceutical|Biological", "바이오·제약", "바이오헬스", "growth"),
    (r"전기장비|전기제품", "전력기기·전력망", "전기기기", "factory"),
    (r"에너지장비", None, None, "factory"),                 # 태양광·풍력·원전 부품이 섞여 있어 산업을 정하지 않음
    (r"우주항공과국방|Guided Missiles|Aircraft", "방산", None, "defense"),
    (r"화장품", "화장품·패션", "화장품", "consumer"),
    (r"게임", "게임", None, "growth"),
    (r"IT서비스|소프트웨어|Software|Computer Processing|Computer Programming", "소프트웨어·보안", None, "growth"),
    (r"양방향미디어|Computer Processing", "엔터·콘텐츠", None, "growth"),
    (r"비철금속|철강", "철강·비철금속", None, "factory"),     # 비철·철강·석유화학 수출은 값이 오르면 금액도 저절로 늘어 넣지 않음
    (r"화학", "정유·화학", None, "factory"),
    (r"건설", "건설·부동산", None, "build"),
    (r"기계", "기계·건설장비", "일반기계", "factory"),
    (r"조선", "조선", "선박", "factory"),
    (r"자동차", "자동차·전기차", "자동차부품", "consumer"),
    (r"운송|항공사|해운", "해운·항공·물류", None, "trade"),
    (r"Gold|Metal Ores|Silver", None, None, "metal"),
    (r"Crude Petroleum|Natural Gas", "정유·화학", None, "oil"),
    (r"Drinks|식품|음료", "식품", "농수산식품", "consumer"),
]
# 지표해석(event_ai.json levels)의 지금 자리 → 섹터에 어떤 쪽인지. 방향은 보드가 정한 읽는 법이라 까닭을 함께 보여요
RATE = "금리가 오르는 쪽이면 먼 미래의 이익을 보는 회사와 돈을 빌려야 하는 회사의 부담이 커져요."
EASE = "금리가 내리는 쪽이면 돈을 빌리는 부담이 줄어요."
EVENTS = {
    "growth": [("fomc", {"high": (-1, RATE), "low": (1, EASE)}), ("bok", {"high": (-1, RATE), "low": (1, EASE)})],
    "build": [("bok", {"high": (-1, "기준금리가 오르면 공사비를 빌리는 비용과 집을 사는 부담이 커져요."), "low": (1, EASE)})],
    "chip": [("kr_export10", {"high": (1, "하루 평균 수출이 크게 늘고 있어요. 한국 수출은 반도체와 정보기술 제품의 몫이 커요."), "low": (-1, "하루 평균 수출이 줄고 있어요.")}),
             ("ism_mfg", {"high": (1, "미국 공장의 주문과 생산이 늘고 있어요."), "low": (-1, "미국 공장의 주문과 생산이 줄고 있어요.")})],
    "factory": [("ism_mfg", {"high": (1, "미국 공장의 주문과 생산이 늘고 있어 설비와 부품 수요에 도움이 될 수 있어요."), "low": (-1, "미국 공장의 주문과 생산이 줄고 있어요.")})],
    "consumer": [("us_retail", {"high": (1, "미국 소비가 늘고 있어 물건을 파는 회사에 도움이 될 수 있어요."), "low": (-1, "미국 소비가 멈췄거나 줄고 있어요.")})],
    "trade": [("kr_export10", {"high": (1, "하루 평균 수출이 크게 늘어 실어 나를 짐이 많아질 수 있어요."), "low": (-1, "하루 평균 수출이 줄고 있어요.")})],
    "metal": [("fomc", {"high": (-1, "금리가 오르는 쪽이면 이자가 없는 금과 은의 매력이 줄 수 있어요."), "low": (1, "금리가 내리는 쪽이면 이자가 없는 금과 은을 보는 눈이 나아질 수 있어요.")})],
    "oil": [("ism_mfg", {"high": (1, "미국 공장이 바빠지면 에너지 수요에 도움이 될 수 있어요."), "low": (-1, "미국 공장이 한가해지면 에너지 수요가 줄 수 있어요.")})],
    "defense": [],
}
IND_SIGN = {"확대": 1, "위축": -1}
KR_IND = {"바이오·제약", "2차전지", "자동차·전기차", "조선", "로봇"}   # 판정이 국내 회사 위주라 미국 회사에는 방향으로 쓰지 않음


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return d


def now_iso():
    return datetime.now(KST).isoformat(timespec="seconds")


def val(asof, hours, tier, url, resolved=True, **k):
    return {**k, "resolved": bool(resolved), **({} if resolved else {"status": "PENDING_SOURCE"}),
            "as_of_timestamp": asof, "max_age_hours": hours, "source_tier": tier, "source_url": url}


def dart(rcp):
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}"


def day_of(rcp):
    return f"{rcp[:4]}-{rcp[4:6]}-{rcp[6:8]}"


# ---------------------------------------------------------------- 표 읽기(시험하기 쉽게 그물망 없이)
def _n(s):
    s = re.sub(r"[\s,]", "", str(s or "")).replace("△", "-").replace("−", "-")
    m = re.fullmatch(r"\((-?[\d.]+)\)|(-?[\d.]+)", s)
    if not m:
        return None
    try:
        return -abs(float(m.group(1))) if m.group(1) else float(m.group(2))
    except ValueError:
        return None


def _lab(s):
    return re.sub(r"[\s\d.ⅠⅡⅢⅣⅤIV()]|\(손실\)|\(유출\)", "", str(s or "")) if s else ""


def two_cols(g):
    """재무제표 격자에서 (이번 기간 열, 1년 전 열, 기간 이름). 누적 칸이 있으면 누적을 봐요."""
    head = [r for r in g[:3] if sum(_n(c) is not None for c in r[1:]) == 0]
    if not head:
        return None
    top = head[0]
    cols, seen = {}, []
    for i, h in enumerate(top[1:], 1):
        if h and h != top[0]:
            if h not in cols:
                seen.append(h)
            cols.setdefault(h, []).append(i)
    if len(seen) < 2:
        return None
    sub = head[1] if len(head) > 1 else []

    def pick(h):
        c = cols[h]
        acc = [i for i in c if i < len(sub) and "누적" in sub[i]]
        return acc[0] if acc else c[0]
    a, b = pick(seen[0]), pick(seen[1])
    return a, b, seen[0], bool(sub and a < len(sub) and "누적" in sub[a])


def row_of(g, rx):
    for r in g:
        if re.search(rx, re.sub(r"\s", "", r[0] or "")) and any(_n(c) is not None for c in r[1:]):
            return r
    return None


REV = r"^([ⅠI1]\.?)?(매출액?|수익|영업수익)(\(.*\))?$|^([ⅠI1]\.?)?수익\(매출액\)"
GP = r"^([ⅠⅡⅢI\d]+\.?)?매출총(이익|손익|손실)"
COGS = r"^([ⅠⅡI\d]+\.?)?매출원가"
OCF = r"영업활동.*현금흐름|영업활동으로인한|영업활동순현금|영업에서창출된현금흐름$"


def read_pl(tables):
    """손익계산서 → 매출총이익률 이번·1년 전. 매출총이익 줄이 없는 회사(서비스·바이오)는 지어내지 않아요."""
    for g in tables:
        c = two_cols(g)
        rev, gp, cg = row_of(g, REV), row_of(g, GP), row_of(g, COGS)
        if not c or not rev or not (gp or cg):
            continue
        a, b, per, acc = c
        cell = lambda r, i: _n(r[i]) if r and i < len(r) else None  # noqa: E731
        out = []
        for i in (a, b):
            r = cell(rev, i)
            x = cell(gp, i) if gp else (r - abs(cell(cg, i)) if r is not None and cell(cg, i) is not None else None)
            out.append(round(x / r * 100, 1) if r and r > 0 and x is not None and abs(x) <= r * 5 else None)
        return {"now": out[0], "prev": out[1], "per": per, "acc": acc}
    return None


def read_cf(tables, unit=""):
    for g in tables:
        c, r = two_cols(g), row_of(g, OCF)
        if c and r:
            a, b, per, _ = c
            v = [_n(r[i]) if i < len(r) else None for i in (a, b)]
            return {"now": v[0], "prev": v[1], "per": per, "unit": unit}
    return None


def read_listing(tables):
    """회사의 개요의 '주권상장 현황 / 일자 / 특례상장 유형'"""
    for g in tables:
        if g and any("상장" in h and "현황" in h for h in g[0]) and any("일자" in h for h in g[0]):
            for r in g[1:]:
                m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", r[1] if len(r) > 1 else "")
                if m:
                    sp = (r[2] if len(r) > 2 else "").strip()
                    return {"market": r[0].strip()[:30], "d": "%s-%02d-%02d" % (m[1], int(m[2]), int(m[3])),
                            "special": "" if re.search(r"해당\s*사항\s*없|^-?$|미해당", sp) else sp[:40]}
    return None


def listing_kind(ls, text):
    """상장 형태. 원문 낱말로만 정하고, 낱말이 없으면 '일반 상장'이라고만 적어요."""
    t = re.sub(r"\s+", " ", text or "")
    if re.search(r"(기업인수목적|스팩|SPAC)[^.。]{0,120}(합병|소멸)|(합병)[^.。]{0,60}(기업인수목적|스팩)", t):
        return "스팩 합병"
    if re.search(r"재\s*상장", (ls or {}).get("market", "") + t):
        return "분할 뒤 재상장"
    if re.search(r"코넥스[^.。]{0,80}이전\s*상장|이전\s*상장", t):
        return "이전 상장"
    if ls and ls["special"]:
        return "특례 상장"
    return "일반 상장" if ls else UNK


BOND = r"전환\s*가능\s*주식\s*수|행사\s*가능\s*주식\s*수|교환\s*가능\s*주식\s*수"


def read_bonds(tables):
    """미상환 전환사채·신주인수권부사채 표 → 바꿀 수 있는 주식 수 합계와 남은 사채 목록"""
    n, L, hit = 0.0, [], False
    for g in tables:
        head = [" ".join(dict.fromkeys(r[i] if i < len(r) else "" for r in g[:2])) for i in range(len(g[0]))]
        ci = next((i for i, h in enumerate(head) if re.search(BOND, h)), None)
        if ci is None:
            continue
        hit = True
        di = next((i for i, h in enumerate(head) if "발행일" in h), None)
        mi = next((i for i, h in enumerate(head) if "만기" in h), None)
        ki = next((i for i, h in enumerate(head) if "회차" in h), None)
        body = [r for r in g[1:] if len(r) > ci and _n(r[ci])]
        tot = next((r for r in body if re.match(r"합\s*계", r[0])), None)
        rows = [r for r in body if not re.match(r"(합|소)\s*계", r[0])]
        n += _n(tot[ci]) if tot else sum(_n(r[ci]) for r in rows)
        for r in rows:
            L.append({"n": _n(r[ci]), "name": re.sub(r"\s+", " ", " ".join(dict.fromkeys(r[:2])))[:60], "no": round_no(m[1] if (m := re.search(r"제\s*(\d+)\s*회", " ".join(r[:2]))) else r[ki] if ki is not None else ""),
                      "d": ymd(r[di]) if di is not None else None, "mat": ymd(r[mi]) if mi is not None else None})
    return {"n": n, "rows": L, "hit": hit}


def ymd(s):
    m = re.search(r"(\d{4})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})", str(s or ""))
    return "%s-%02d-%02d" % (m[1], int(m[2]), int(m[3])) if m else None


def round_no(s):
    m = re.search(r"(\d+)", str(s or ""))
    return int(m[1]) if m and int(m[1]) < 200 else None


def read_put(tables, text=""):
    """사채 발행 결정 본문의 조기상환 청구기간 표 → [(청구 시작, 끝, 상환일)]. 표가 없으면 None(못 읽음)"""
    out = []
    for g in tables:
        h = " ".join(" ".join(r) for r in g[:3])
        if not re.search(r"조기\s*상환", h) or re.search(r"매도\s*청구", h) and not re.search(r"조기\s*상환\s*(청구|지급|율|일)", h):
            continue
        for r in g:
            d = [x for x in (ymd(c) for c in r) if x]
            if len(d) >= 2:
                out.append(d[:3])
    if out:
        return out
    if re.search(r"조기\s*상환\s*청구권[^.]{0,40}(해당\s*사항\s*없|없음|부여하지)", text or ""):
        return []
    return None


def read_backlog(tables):
    """수주상황 표의 합계 줄에서 수주잔고. 합계 줄이 없거나 단위를 못 읽으면 적지 않아요."""
    for unit, g in tables:
        head = [" ".join(dict.fromkeys(r[i] if i < len(r) else "" for r in g[:2])) for i in range(len(g[0]))]
        ci = [i for i, h in enumerate(head) if re.search(r"수주\s*잔고|수주\s*잔액|계약\s*잔액|계약\s*잔고", h)]
        if not ci:
            continue
        amt = next((i for i in ci if "금액" in head[i]), ci[-1])
        m = re.search(r"단위\s*[:：]?\s*(백만원|천원|억원|원)", re.sub(r"\s", "", " ".join(" ".join(q) for q in g[:2])))
        unit = m[1] if m else unit
        r = next((r for r in g if re.match(r"(합|총)\s*계", re.sub(r"\s", "", r[0]))), None)
        if r and amt < len(r) and _n(r[amt]) is not None and unit:
            return {"v": _n(r[amt]), "unit": unit}
    return None


WON = {"원": 1, "천원": 1e3, "백만원": 1e6, "억원": 1e8}


def won(v, unit):
    """국내 금액 → '1,234억 원'. 원화 단위가 아니면 원문 단위 그대로"""
    u = re.sub(r"[\s,].*", "", unit or "")
    if u not in WON:
        return f"{v:,.0f} {u}".strip()
    x = v * WON[u] / 1e8
    return f"{x:,.0f}억 원" if abs(x) >= 1 else f"{x:.1f}억 원"


def step(a, b):
    if a is None or b is None:
        return None
    m = max(abs(a), abs(b))
    return 0 if not m or abs(b - a) <= m * OCF_BAND else 1 if b > a else -1


def ocf_dir(steps):
    s = [x for x in steps if x is not None]
    if not s:
        return UNK
    if 1 in s and -1 in s:
        return "혼조"
    return "개선" if 1 in s else "악화" if -1 in s else "비슷"


def gpm_dir(now, prev):
    if now is None or prev is None:
        return UNK
    d = round(now - prev, 1)
    return "개선" if d >= GPM_BAND else "악화" if d <= -GPM_BAND else "비슷"


def put_state(dates, today, months=12):
    """청구기간 목록 [시작, 끝, (상환일)] 에서 오늘부터 12개월 안에 청구할 수 있는 것. 이미 끝난 기간은 세지 않아요"""
    end = (datetime.fromisoformat(today) + timedelta(days=365 * months // 12)).date().isoformat()
    hit = [d for d in dates or [] if d[0] <= end and d[1] >= today]
    return sorted(hit)


# ---------------------------------------------------------------- 산업·지표 정합성
def sector_of(name, summary=""):
    for rx, ind, exp, grp in SECTORS:
        if name and re.search(rx, name):
            return ind, exp, grp
    return None, None, None


def wind_of(x, J, today):
    """산업 진단·수출입·지표해석이 같은 쪽을 가리키는지. 자료가 두 곳 이상이고 반대 신호가 없을 때만 순풍·역풍이에요."""
    ind, exp, grp = sector_of(x.get("sector"))
    P = []

    def put(k, name, sign, state, why, go, src):
        P.append({"k": k, "name": name, "sign": sign, "state": state, "why": why, "go": go, **src})
    it = ((J["industry"] or {}).get("items") or {}).get(ind) if ind else None
    if not ind:
        put("industry", "산업 흐름", None, "분류 미확인", "이 업종은 여러 산업이 섞여 있거나 이어진 산업 진단이 없어 방향을 정하지 않았어요.", "industry",
            val(None, 24 * IND_DAYS, AI, "https://github.com/shbaek126-arch/invest-board/blob/main/docs/industry_ai.json", False))
    elif not it:
        put("industry", "산업 흐름", None, "조사 전", f"{ind} 산업은 아직 산업 진단을 하지 않았어요.", "industry",
            val(None, 24 * IND_DAYS, AI, "https://github.com/shbaek126-arch/invest-board/blob/main/docs/industry_ai.json", False))
    else:
        t, v = it["updated_at"], it["verdict"]
        old = (datetime.fromisoformat(today + "T00:00:00+09:00") - datetime.fromisoformat(t)).days > IND_DAYS
        loc = x["mk"] == "us" and ind in KR_IND
        u = next((s.get("url") for k, s in (it.get("sources") or {}).items() if k in (v.get("src") or []) and s.get("url")), None)
        s = None if old else None if loc else IND_SIGN.get(v["state"], 0)
        put("industry", "산업 흐름", s, v["state"] + (" · 오래됨" if old else ""),
            f"{ind} 산업 진단은 '{v['state']}'이에요." + (" 국내 회사 위주로 본 판정이라 미국 회사에는 방향으로 쓰지 않았어요." if loc else ""), "industry",
            val(t, 24 * IND_DAYS, AI, u or "https://github.com/shbaek126-arch/invest-board/blob/main/docs/industry_ai.json"))
    tr = next((i for i in (J["trade"] or {}).get("items") or [] if i["name"] == exp), None)
    T = "https://www.motir.go.kr/"
    if x["mk"] == "us":
        put("trade", "수출입", None, "대상 아님", "한국 수출 자료라 미국 회사에는 쓰지 않아요.", "trade", val(None, 24 * 45, FIL, T, False))
    elif not tr:
        put("trade", "수출입", None, "이어진 품목 없음", "이 업종과 바로 이어지는 수출 품목이 없거나, 원자재값에 따라 금액이 저절로 움직이는 품목이라 넣지 않았어요.", "trade", val(None, 24 * 45, FIL, T, False))
    else:
        s = 1 if tr["trend"] == "증가 추세" else -1 if tr["trend"] == "감소 추세" else 0
        put("trade", "수출입", s, tr["trend"], f"{tr['name']} 수출은 최근 3개월 평균이 1년 전보다 {tr['yoy3']:+.1f}%이고, 흐름은 '{tr['trend']}'예요({tr['last_ym']}까지).", "trade",
            val(J["trade"].get("updated"), 24 * 45, FIL, T))
    L = {k.split("|")[0]: (k.split("|")[1], v) for k, v in ((J["event"] or {}).get("levels") or {}).items()}
    R = {(r["id"], r["period"]): r for r in (J["event"] or {}).get("readings") or []}
    names = {i["id"]: i["name"] for i in (J["guide"] or {}).get("items") or []}
    E = [e for e in EVENTS.get(grp or "", []) if not (e[0] == "bok" and x["mk"] == "us") and not (e[0] == "fomc" and x["mk"] == "kr" and grp == "growth" and "bok" in L)]
    done = False
    for eid, sg in E:
        if eid not in L:
            continue
        per, lv = L[eid]
        r = R.get((eid, per))
        if not r:
            continue
        gone = (datetime.fromisoformat(today) - datetime.fromisoformat(r["released"])).days * 24 > (r.get("max_age_hours") or 1080)
        s, why = sg.get(lv, (0, "기준의 가운데 구간이라 어느 쪽으로도 치우치지 않았어요."))
        src = r.get("source_url") or next((q.get("url") for q in (r.get("sources") or []) if isinstance(q, dict) and q.get("url")), None)
        put("event", "지표해석", None if gone else s, f"{names.get(eid, eid)} {per}" + (" · 오래됨" if gone else ""), why, "events",
            val(r["released"], r.get("max_age_hours") or 1080, r.get("source_tier") or AI, src or "https://github.com/shbaek126-arch/invest-board/blob/main/docs/data/event_ai.json"))
        done = True
    if not done:
        put("event", "지표해석", None, "이어진 지표 없음", "이 업종의 방향과 바로 이어 볼 발표 결과가 아직 없어요.", "events",
            val(None, 1080, AI, "https://github.com/shbaek126-arch/invest-board/blob/main/docs/data/event_ai.json", False))
    use = [p for p in P if p["sign"] is not None]
    kinds, pos, neg = {p["k"] for p in use}, any(p["sign"] > 0 for p in use), any(p["sign"] < 0 for p in use)
    tag = ("엇갈림" if pos and neg else "자료 부족" if len(kinds) < 2 else "순풍" if pos else "역풍" if neg else "중립")
    asof = min((p["as_of_timestamp"] for p in use if p["as_of_timestamp"]), default=None)
    return val(asof, 24 * 45, AI, use[0]["source_url"] if use else "https://github.com/shbaek126-arch/invest-board/blob/main/docs/industry_ai.json",
               tag != "자료 부족", tag=tag, ind=ind, n=len(kinds), parts=P)


# ---------------------------------------------------------------- 공시 이력
IC_BAD = r"비적정|부적정|의견\s*거절|한정|효과적.{0,20}(않|못)"
IC_NONE = r"^\W*$|해당\s*(사항)?\s*없|없음|않|아니|미해당|특이\s*사항|^\W*N/?A"


def read_ic(tables, texts=()):
    """사업보고서 '내부통제에 관한 사항' → 문제가 적힌 칸 목록. 의견을 적은 표도 글도 못 찾으면 None.
    '중요한 취약점'·'지적사항'은 칸 제목이라 그 아래 칸에 내용이 있을 때만 문제로 봐요."""
    bad, seen = [], False
    for g in tables:
        h = [re.sub(r"\s", "", c) for c in g[0]]
        opi = [i for i, c in enumerate(h) if re.search(r"평가결론|감사의견|검토결론|검토의견", c)]
        iss = [i for i, c in enumerate(h) if re.search(r"취약점|지적사항", c)]
        if not opi and not iss:
            continue
        seen = True
        for r in g[1:]:
            bad += [r[i] for i in opi if i < len(r) and re.search(IC_BAD, r[i])]
            bad += [r[i] for i in iss if i < len(r) and not re.search(IC_NONE, r[i])]
    if not seen:
        T = [t for t in texts if "내부회계관리제도" in re.sub(r"\s", "", t)]
        if not T:
            return None
        bad = [t for t in T if re.search(r"비적정|부적정|의견\s*거절", t)]
    return list(dict.fromkeys(re.sub(r"\s+", " ", b)[:80] for b in bad))[:3]


def disc_of(x, am, ic, stamp):
    """공시 이력 확인 배지: 정정이 거듭됐거나(정정 이력의 등급), 불성실공시·내부통제 문제가 있을 때만."""
    a = (am or {}).get(x["code"]) or (am or {}).get(x["code"].split(".")[0])
    why, unk = [], []
    if not a or a.get("status") != "확인":
        unk.append("정정 공시 현황을 아직 못 읽었어요.")
    else:
        if a.get("grade") in ("high", "caution"):
            g = next((q for q in a["alerts"] if q["grade"] == a["grade"]), a["alerts"][0])
            why.append({"k": "정정", "t": f"{'고위험 정정' if a['grade'] == 'high' else '다중 정정'}" + (f" {g['round']}차" if g.get("round") else "") + f": {g.get('base') or g['t']}", "u": g["u"], "d": g["d"]})
        elif x["mk"] == "us":
            L = [q for q in a.get("list") or [] if re.match(r"10-[KQ]/A|20-F/A", q["t"])]
            if L:
                why.append({"k": "정정", "t": f"정기 보고서 정정 제출 {len(L)}건(본문 미열람)", "u": L[0]["u"], "d": L[0]["d"]})
        if a.get("unread"):
            unk.append("정정 원문 가운데 못 읽은 부분이 있어요.")
    if any("불성실공시" in c for c in x.get("cautions") or []):
        r = next((q for q in x.get("risk") or [] if q.get("k") == "warn" and "불성실" in q["t"]), None)
        why.append({"k": "공시 의무", "t": "불성실공시 지정 예고 이력(3년)", "u": (r or {}).get("u"), "d": (r or {}).get("d")})
    if ic and ic.get("bad"):
        why.append({"k": "내부통제", "t": "내부회계관리제도 지적: " + ic["bad"][0], "u": ic["u"], "d": ic["d"]})
    if not ic or ic.get("bad") is None:
        unk.append("내부회계관리제도 의견은 아직 읽지 못했어요." if x["mk"] == "kr" else "내부통제 의견은 연간 보고서 본문을 읽지 않아 미확인이에요.")
    url = why[0]["u"] if why and why[0]["u"] else (a or {}).get("source_url") or next((u for n, u in x.get("links") or [] if re.search("DART|SEC", n)), None)
    return val((a or {}).get("as_of_timestamp") or stamp, 48, FIL, url, not unk, flag=bool(why), why=why, unk=unk)


# ---------------------------------------------------------------- 한국: DART 정기보고서 원문
def kr_report(rcp, main_rcp):
    import company as C
    import ownership as O
    N = O.doc_nodes(rcp)

    def node(rx):
        return next((n for n in N if re.search(rx, n["t"])), None)

    def bl(n, r=rcp):
        return C.blocks(O.viewer(r, n)) if n else []
    tabs = lambda b: [v for k, v in b if k == "t"]  # noqa: E731
    text = lambda b: " ".join(v if k == "p" else " ".join(" ".join(r) for r in v) for k, v in b)  # noqa: E731
    unit = lambda b: next((C.unit_of(v) for k, v in b if k == "p" and "단위" in v), "") or C.unit_of(text(b)[:3000])  # noqa: E731
    out = {"d": day_of(rcp), "n_nodes": len(N)}
    a, h = bl(node(r"^1\.\s*회사의 개요")), bl(node(r"회사의 연혁"))
    M = O.doc_nodes(main_rcp) if main_rcp else []
    mnode = lambda rx: next((n for n in M if re.search(rx, n["t"])), None)  # noqa: E731
    ls = read_listing(tabs(a))
    if not ls and main_rcp != rcp:   # 분기 보고서에는 이 칸을 줄여 쓰는 회사가 많아 사업보고서를 봐요
        a, h = bl(mnode(r"^1\.\s*회사의 개요"), main_rcp), bl(mnode(r"회사의 연혁"), main_rcp)
        ls = read_listing(tabs(a))
    out["listing"] = {**(ls or {}), "kind": listing_kind(ls, text(a) + " " + text(h))} if a else None
    fund = node(r"증권의 발행을 통한 자금조달|자금조달에 관한")
    b = bl(fund)
    out["bonds"] = read_bonds(tabs(b)) if fund else None
    if fund and not out["bonds"]["hit"] and re.search(r"기재하지\s*않|생략", text(b)):   # 줄여 쓴 보고서면 사업보고서, 그것도 없으면 미확인
        n = mnode(r"증권의 발행을 통한 자금조달|자금조달에 관한") if main_rcp != rcp else None
        out["bonds"] = {**read_bonds(tabs(bl(n, main_rcp))), "main": True} if n else None
    pl = None
    for rx in (r"연결\s*(포괄)?\s*손익계산서|연결포괄손익", r"^[\d-]+\.?\s*(포괄)?\s*손익계산서|포괄손익계산서"):
        for n in [n for n in N if re.search(rx, n["t"])][:2]:
            pl = pl or read_pl(tabs(bl(n)))
    out["pl"] = pl
    n = node(r"연결\s*현금흐름표") or node(r"현금흐름표")
    b = bl(n)
    out["cf"] = read_cf(tabs(b), unit(b)) if n else None
    if out["cf"] is None and n:
        b = bl(next((m for m in N if re.search(r"현금흐름표", m["t"]) and m is not n), None))
        out["cf"] = read_cf(tabs(b), unit(b))
    b, u, S = bl(node(r"매출 및 수주")), "", []
    for k, v in b:
        if k == "p":
            u = C.unit_of(v) or u
        else:
            S.append((u, v))
    out["backlog"] = read_backlog(S)
    n = mnode(r"내부통제에 관한")
    b = bl(n, main_rcp) if n else []
    out["ic"] = {"bad": read_ic(tabs(b), [v for k, v in b if k == "p"]), "u": dart(main_rcp), "d": day_of(main_rcp)} if n else None
    return out


def kr_put(rcp):
    import company as C
    import ownership as O
    N = O.doc_nodes(rcp)
    if not N:
        return None
    b = C.blocks(O.viewer(rcp, N[0], whole=True))
    t = " ".join(v if k == "p" else " ".join(" ".join(r) for r in v) for k, v in b)
    return {"dates": read_put([v for k, v in b if k == "t"], t), "no": round_no((re.search(r"회\s*차\D{0,8}(\d+)", t) or [0, ""])[1])}


def bond_filings(x, own):
    """남은 사채의 발행 결정 서류: 지분구조 자료 + DART 목록 5년. 정정이 있으면 가장 나중 것부터"""
    import ownership as O
    out = {d["rcp"]: {"d": d["d"], "mat": d.get("mat")} for d in (own.get("deals") or []) if d["k"] in ("cb", "bw", "eb")}
    st = (O.TODAY - timedelta(days=365 * 5)).strftime("%Y%m%d")
    for r in O.search(x["name"], st, types=("B001",), pages=1):
        if re.search(r"(전환사채|신주인수권부사채|교환사채)권?\s*발행\s*결정", r["t"]) and "첨부정정" not in r["t"]:
            out.setdefault(r["rcp"], {"d": r["d"], "mat": None})
    return out


def build_kr(x, own, prof, cache, stamp, today, left):
    src = (prof or {}).get("src") or {}
    q, main = (src.get("q") or {}).get("rcp"), (src.get("main") or {}).get("rcp")
    rcp = max([r for r in (q, main, ((own or {}).get("src") or {}).get("rcp")) if r], default=None)
    R = None
    C = cache.setdefault("rep", {})
    if rcp:
        R = (C.get(rcp) or {}).get("r")
        if R is None and left() <= 0:
            raise RuntimeError("시간이 모자라 다음 실행 때 이어서 읽어요")
        if R is None:
            R = kr_report(rcp, main)
            C[rcp] = {"r": R, "t": today}
        elif R:
            C[rcp]["t"] = today
    R = R or {}
    u, d = dart(rcp) if rcp else None, R.get("d") or None
    F = lambda ok, **k: val(d, 24 * 120, FIL, u, ok, **k)  # noqa: E731
    o = {}
    p = R.get("pl") or {}
    g = gpm_dir(p.get("now"), p.get("prev"))
    o["gpm"] = F(g != UNK, dir=g, now=p.get("now"), prev=p.get("prev"), per=p.get("per"), acc=p.get("acc"),
                 text="" if g != UNK else "보고서 손익계산서에 매출총이익이 따로 없거나 읽지 못했어요.")
    f = x.get("fin") or {}
    Y = [v for v in (f.get("ocf") or [])][-2:]
    c = R.get("cf") or {}
    s = [step(*Y) if len(Y) == 2 else None, step(c.get("prev"), c.get("now"))]
    w = ocf_dir(s)
    o["ocf"] = val(d or today, 24 * 120, FIL if c else API, u or f"https://m.stock.naver.com/domestic/stock/{x['code']}/finance/annual", w != UNK, dir=w, now=won(c["now"], c["unit"]) if c.get("now") is not None else None, prev=won(c["prev"], c["unit"]) if c.get("prev") is not None else None,
                 per=c.get("per"), years=(f.get("years") or [])[-2:], n=sum(z is not None for z in s))
    b, rev = R.get("backlog"), (x.get("g") or {}).get("rev")
    if b and rev and b["v"] * WON.get(b["unit"], 0) > rev * 30:   # 매출의 30배가 넘으면 단위를 잘못 읽은 것으로 보고 적지 않아요
        b = None
    o["backlog"] = F(bool(b), amt=won(b["v"], b["unit"]) if b else None)
    ls = R.get("listing") or {}
    k = ls.get("kind") or UNK
    o["listing"] = F(k != UNK, kind=k, d=ls.get("d"), market=ls.get("market"), special=ls.get("special") or None)
    # 잠재 희석: 보고서에 적힌 미상환 사채 + 보고서 뒤에 나온 발행 결정
    bd, iss = R.get("bonds"), ((own or {}).get("shares") or {}).get("issued") or (round(x["cap"] / x["price"]) if x.get("cap") and x.get("price") else None)
    after = [e for e in (own or {}).get("deals") or [] if e["k"] in ("cb", "bw") and d and e["d"] > d and e.get("n")]
    pct = (round(bd["n"] / iss * 100, 1) if iss else None if bd["n"] else 0.0) if bd else None
    o["dilution"] = F(pct is not None, pct=pct, shares=bd["n"] if bd else None, issued=iss, after=[{"d": e["d"], "pct": e.get("dil"), "u": dart(e["rcp"])} for e in after],
                      basis="미상환 전환사채·신주인수권부사채를 모두 주식으로 바꿀 때 늘어나는 주식 수를 지금 발행주식 수로 나눈 값이에요. 스톡옵션과 전환우선주는 세지 않았어요.")
    # 조기상환 청구
    rows = [r for r in (bd or {}).get("rows") or [] if not r["mat"] or r["mat"] >= today]
    if bd is None:
        o["put"] = F(False, state=UNK, text="정기 보고서에서 남은 사채를 확인하지 못했어요.")
    elif not rows and not after:
        o["put"] = F(True, state="해당 없음", text="보고서에 남은 전환사채·신주인수권부사채가 없어요.")
    else:
        PC, hits, read, bad, fix = cache.setdefault("put", {}), [], 0, 0, {}
        try:
            FL = bond_filings(x, own or {}) if left() > 0 else {}
        except Exception as e:  # noqa: BLE001
            print("  사채 서류 목록 못 받음", x["name"], str(e)[:80])
            FL = {}
        issue = [r["d"] for r in rows if r["d"]] + [e["d"] for e in after]
        oldest = min(issue, default=None)
        nos = {r["no"] for r in rows if r.get("no")} if all(r.get("no") for r in rows) else set()
        for r2, m in sorted(FL.items(), reverse=True):
            # 발행일보다 넉 달 넘게 앞선 서류는 다른 회차, 만기가 지난 것도 제외
            if m["mat"] and m["mat"] < today or oldest and m["d"] < (datetime.fromisoformat(oldest) - timedelta(days=400)).date().isoformat():
                continue
            z = PC.get(r2)
            if z is None and left() > 0:
                try:
                    z = PC[r2] = {"r": kr_put(r2)}
                except Exception as e:  # noqa: BLE001
                    print("  사채 서류 못 읽음", r2, str(e)[:80])
            z = (z or {}).get("r") or {}
            if z.get("no") and nos and z["no"] not in nos and m["d"] <= d:
                continue   # 보고서에 남아 있지 않은 회차(이미 갚았거나 모두 전환)
            L = z.get("dates")
            if L is None:
                bad += 1
                continue
            read += 1
            e = next((e for e in after if e["rcp"] == r2), None)
            w = next((q for q in rows if q.get("no") and q["no"] == z.get("no")), None)
            if e and w:   # 보고서 뒤에 나온 같은 회차의 정정(전환가·주식 수가 바뀜): 새 발행이 아니라 바뀐 주식 수로 다시 셈
                fix[w["no"]] = max(fix.get(w["no"], (0, ""))[0], e["n"]), r2
            hits += [{"from": h[0], "to": h[1], "u": dart(r2), "rcp": r2} for h in put_state(L, today)[:1]]
        hits = sorted({(h["from"], h["to"]): h for h in reversed(hits)}.values(), key=lambda h: h["from"])
        if fix and iss:
            done = {q[1] for q in fix.values()}
            n = bd["n"] + sum(v[0] - next(q["n"] for q in rows if q.get("no") == k) for k, v in fix.items())
            last = max(done)
            o["dilution"] = val(day_of(last), 24 * 120, FIL, dart(last), True, pct=round(n / iss * 100, 1), shares=n, issued=iss, basis=o["dilution"]["basis"] + " 보고서 뒤에 나온 정정의 주식 수로 고쳐 셈했어요.",
                                after=[a for a in o["dilution"]["after"] if a["u"][-14:] not in done])
        need = len({r["name"] for r in rows} | {("새", e["rcp"]) for e in after if e["rcp"] not in {q[1] for q in fix.values()}})
        if hits:
            o["put"] = val(day_of(hits[0]["rcp"]), 24 * 365, FIL, hits[0]["u"], True, state="있음", hits=hits[:4],
                           text="아직 읽지 못한 사채 서류가 더 있어요." if bad or read < need else "")
        elif read >= need and not bad:
            o["put"] = F(True, state="없음", text="남은 사채의 발행 결정 서류에서 12개월 안에 시작하는 청구기간을 찾지 못했어요.")
        else:
            o["put"] = F(False, state=UNK, text="남은 사채는 있지만 발행 결정 서류의 조기상환 청구기간을 모두 읽지는 못했어요.")
    return o, R.get("ic")


# ---------------------------------------------------------------- 미국: SEC 연간 숫자
def us_shape(sub):
    """상장 형태는 SEC 서류 종류로만 어림해요(본문 미열람). 가릴 수 없으면 미확인"""
    rec = (sub.get("filings") or {}).get("recent") or {}
    L = sorted(zip(rec.get("filingDate", []), rec.get("form", []), rec.get("items", [""] * len(rec.get("form", [])))))
    if any(f == "8-K" and "5.06" in (i or "") for _, f, i in L):
        return "스팩 합병", next(d for d, f, i in L if f == "8-K" and "5.06" in (i or ""))
    reg = next((d for d, f, _ in L if f.startswith("8-A12")), None)
    if any(f.startswith("10-12B") for _, f, _ in L):
        return "분할 뒤 재상장", reg
    if reg and any(f in ("424B4", "424B1") and abs((datetime.fromisoformat(d) - datetime.fromisoformat(reg)).days) <= 30 for d, f, _ in L):
        return "공모 상장", reg
    return UNK, None


def us_dilution(F):
    """주당순이익 셈에서 빠진 잠재 주식 수(옵션·워런트·전환사채) ÷ 발행주식 수. 회사가 합계로 낸 값만"""
    def last(tax, k):
        L = [r for v in (((F.get(tax) or {}).get(k) or {}).get("units") or {}).values() for r in v if r.get("val") is not None]
        return max(L, key=lambda r: (r["end"], r["filed"]), default=None)
    a = last("us-gaap", "AntidilutiveSecuritiesExcludedFromComputationOfEarningsPerShareAmount")
    s = last("dei", "EntityCommonStockSharesOutstanding")
    if not a or not s or not s["val"] or (datetime.fromisoformat(s["end"]) - datetime.fromisoformat(a["end"])).days > 200:
        return None
    return {"pct": round(a["val"] / s["val"] * 100, 1), "shares": a["val"], "issued": s["val"], "d": a["end"], "filed": a["filed"]}


def build_us(x, cache, dc, stamp, today, left):
    m = next((re.search(r"CIK=(\d+)", u) for n, u in x.get("links") or [] if "CIK=" in u), None)
    cik = m.group(1) if m else None
    e = (dc.get("us") or {}).get(cik) or {}
    f = e.get("f") or {}
    u = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=10-K" if cik else None
    d = (f.get("ends") or [None])[-1]
    F = lambda ok, **k: val(d, 24 * 480, FIL, u, ok, **k)  # noqa: E731
    pc = [round(g / r * 100, 1) if g is not None and r and r > 0 else None for g, r in zip(f.get("gp") or [], f.get("rev") or [])][-2:]
    now, prev = (pc + [None, None])[1::-1] if len(pc) == 2 else (None, None)
    g = gpm_dir(now, prev)
    yr = (f.get("years") or [])[-1:]
    o = {"gpm": F(g != UNK, dir=g, now=now, prev=prev, per=f"{yr[0]}년" if yr else None, acc=False, text="" if g != UNK else "SEC 자료에 매출총이익이 따로 없어요.")}
    Y = (f.get("ocf") or (x.get("fin") or {}).get("ocf") or [])[-3:]
    s = [step(a, b) for a, b in zip(Y, Y[1:])]
    w = ocf_dir(s)
    money = lambda v: None if v is None else f"{v / 1e8:,.2f}억 {f.get('unit') or '달러'}"  # noqa: E731
    o["ocf"] = F(w != UNK, dir=w, now=money(Y[-1]) if Y else None, prev=money(Y[-2]) if len(Y) > 1 else None, per=f"{yr[0]}년" if yr else None, years=(f.get("years") or [])[-3:], n=sum(z is not None for z in s))
    o["backlog"] = F(False, amt=None)
    S = cache.setdefault("sec", {})
    z = S.get(cik) if cik else None
    if cik and (not z or (datetime.fromisoformat(today) - datetime.fromisoformat(z["t"])).days >= 7) and left() > 0:
        try:
            from screener import us
            k, ld = us_shape(us.submissions(int(cik)))
            z = S[cik] = {"t": today, "kind": k, "ld": ld, "dil": us_dilution(us.facts(int(cik)))}
        except Exception as ex:  # noqa: BLE001
            print("  SEC 못 받음", x["name"], str(ex)[:80])
    z = z or {}
    k = z.get("kind") or UNK
    o["listing"] = val(z.get("t"), 24 * 30, FIL, u, k == "스팩 합병", kind=k, d=z.get("ld") or (str(x["listed"]) if x.get("listed") else None), market=x.get("market"), special=None, by="제출일" if z.get("ld") else None,
                       **({"est": True, "status": "ESTIMATE"} if k not in (UNK, "스팩 합병") else {}))
    q = z.get("dil")
    tot = x["cap"] / x["price"] if x.get("cap") and x.get("price") else None
    if q and not (tot and 0.8 <= q["issued"] / tot <= 1.25):   # 주식 종류가 여럿인 회사는 SEC 자료에 한 종류만 나와요. 전체와 어긋나면 적지 않아요
        q = None
    o["dilution"] = val((q or {}).get("filed"), 24 * 200, FIL, u, bool(q), pct=(q or {}).get("pct"), shares=(q or {}).get("shares"), issued=(q or {}).get("issued"), after=[],
                        basis="적자이거나 행사 가격이 높아 주당순이익 셈에서 뺀 스톡옵션·워런트·전환사채 주식 수를 발행주식 수로 나눈 값이에요. 회사가 합계로 낸 값만 써요.")
    o["put"] = val(None, 24 * 200, FIL, u, False, state=UNK, text="미국 회사의 조기상환 조건은 연간 보고서 본문에 있어 아직 읽지 못했어요.")
    return o, None


# ---------------------------------------------------------------- 묶기
def memo_of(pa):
    """회사 프로필의 고객·물량 메모(보이토스 정리). 수주잔고 문장과 큰 고객만"""
    if not pa:
        return None
    vol = [s.strip() for s in re.split(r"(?<=[다요]\.)\s+", pa.get("volume") or "") if re.search(r"수주|잔고|백로그|backlog", s, re.I)][:2]
    top = [c for c in (pa.get("links") or {}).get("customers") or [] if c.get("share")]
    top = max(top, key=lambda c: _n(str(c["share"]).replace("%", "")) or 0, default=None)
    return {"order": " ".join(vol) or None, "cust": (pa.get("customers") or "").strip() or None,
            "top": {"name": top["name"], "share": top["share"], "basis": top.get("basis")} if top else None, "t": pa.get("t")}


def build(only=None, budget=15):
    t0 = time.time()
    left = lambda: budget * 60 - (time.time() - t0)  # noqa: E731
    rv = load(D / "review.json", {})
    X = [i for i in (rv.get("items") or []) + (rv.get("watch") or []) + (rv.get("hold") or [])]
    if not X:
        raise SystemExit("review.json 이 비어 있어요. 먼저 python3 collector/datasync.py pull")
    lst = lambda f: {f"{i['mk']}:{i['code']}": i for i in (load(D / f, {}) or {}).get("items") or []}  # noqa: E731
    own, prof, pai = lst("ownership.json"), lst("profile.json"), (load(D / "profile_ai.json", {}) or {}).get("items") or {}
    am = (load(D / "amend.json", {}) or {}).get("items") or {}
    dc = load(ROOT / "data" / "discover_cache.json", {}) or {}
    J = {"industry": load(D / "industry_ai.json"), "trade": load(D / "trade.json"), "event": load(D / "data" / "event_ai.json"), "guide": load(D / "data" / "event_guide.json")}
    old = (load(OUT, {}) or {}).get("items") or {}
    cache = load(CACHE, {}) or {}
    if cache.get("v") != V:
        cache = {"v": V}
    stamp, today = now_iso(), datetime.now(KST).date().isoformat()
    items, err = {}, []
    CACHE.parent.mkdir(exist_ok=True)
    for x in X:
        i = x["id"]
        if i in items:
            continue
        if only and i not in only:
            if i in old:
                items[i] = old[i]
            continue
        try:
            o, ic = build_kr(x, own.get(i), prof.get(i), cache, stamp, today, left) if x["mk"] == "kr" else build_us(x, cache, dc, stamp, today, left)
        except Exception as e:  # noqa: BLE001
            err.append(f"{x['name']}: {str(e)[:100]}")
            print("  실패", x["name"], str(e)[:120])
            if i in old:   # 지난 값과 지난 날짜를 그대로 두고 표시
                items[i] = {**old[i], "stale": True}
                continue
            u = next((u for n, u in x.get("links") or [] if re.search("DART|SEC", n)), None)
            o = {k: val(None, 48, FIL, u, False, text="이번에 원문을 받지 못했어요.") for k in KEYS[:6]}
            o["gpm"]["dir"] = o["ocf"]["dir"] = o["put"]["state"] = o["listing"]["kind"] = UNK
            o["backlog"]["amt"] = o["dilution"]["pct"] = None
            o["dilution"]["after"], ic = [], None
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")   # 중간에 멈춰도 읽은 원문은 남게
        m = memo_of(pai.get(i))
        if m:
            o["backlog"]["memo"] = val(m.pop("t"), 24 * 120, AI, o["backlog"]["source_url"] or f"https://dart.fss.or.kr/", False, **m)
        o["wind"] = wind_of(x, J, today)
        o["disc"] = disc_of(x, am, ic, stamp)
        items[i] = {"name": x["name"], "mk": x["mk"], **o}
        print(f"{x['name']}: GPM {o['gpm']['dir']} 상장 {o['listing']['kind']} 희석 {o['dilution']['pct']} 풋 {o['put']['state']} 현금 {o['ocf']['dir']} 바람 {o['wind']['tag']} 공시 {o['disc']['flag']}", flush=True)
    keep = {(prof.get(i) or {}).get("src", {}).get(k, {}).get("rcp") for i in items for k in ("q", "main")}
    cache["rep"] = {k: v for k, v in (cache.get("rep") or {}).items() if v["t"] == today or k in keep}
    M = rv.get("markets") or {}
    out = {"updated": stamp, "as_of_timestamp": stamp, "max_age_hours": 48, "source_tier": API, "source_url": "https://dart.fss.or.kr/",
           "snapshot": {m: (M.get(m) or {}).get("as_of_timestamp") for m in ("kr", "us")}, "n": len(items), "errors": err[:20], "n_errors": len(err),
           "bands": {"gpm": GPM_BAND, "ocf": OCF_BAND * 100, "dil": DIL_WARN}, "items": items}
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    bad = problems(out, rv)
    print(f"새싹 보조 점검 {len(items)}곳 · 실패 {len(err)} · {time.time() - t0:.0f}초" + (f" · 확인할 것 {bad[:5]}" if bad else ""))


def problems(j, rv=None):
    """빠진 칸, 출처 없는 값, 미확인인데 값이 적힌 곳, 스냅샷 날짜 어긋남"""
    out = []
    for i, x in (j.get("items") or {}).items():
        for k in KEYS:
            f = x.get(k)
            if not f:
                out.append(f"{i} {k} 칸이 없어요")
                continue
            miss = [q for q in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved") if q not in f]
            if miss or f["resolved"] and not (f["as_of_timestamp"] and f["source_url"]):
                out.append(f"{i} {k} 출처 칸 {miss or '비어 있음'}")
            if not f["resolved"] and not f.get("status"):
                out.append(f"{i} {k} 미확인 표시가 없어요")
        if x.get("gpm") and x["gpm"].get("dir") not in DIRS or x.get("ocf") and x["ocf"].get("dir") not in DIRS:
            out.append(f"{i} 방향 이름이 정해진 것이 아니에요")
        if x.get("wind") and x["wind"].get("tag") not in WINDS:
            out.append(f"{i} 순풍·역풍 이름이 정해진 것이 아니에요")
        if x.get("dilution") and not x["dilution"]["resolved"] and x["dilution"].get("pct") is not None:
            out.append(f"{i} 희석률이 미확인인데 값이 있어요")
    if rv:
        for m, s in (rv.get("markets") or {}).items():
            if (j.get("snapshot") or {}).get(m) != s.get("as_of_timestamp"):
                out.append(f"{m} 스냅샷 기준일이 새싹 후보와 달라요")
    return out


def main():
    a = sys.argv[1:]
    if "--check" in a:
        j = load(OUT)
        if not j:
            print("sprout.json 이 아직 없어요(첫 수집 전)")
            return
        bad = problems(j)
        print("\n".join(bad) or f"새싹 보조 점검 {len(j['items'])}곳 이상 없음")
        sys.exit(1 if bad else 0)
    arg = lambda k, d: a[a.index(k) + 1] if k in a else d  # noqa: E731
    build(set(arg("--only", "").split(",")) - {""} or None, float(arg("--budget", 15)))


if __name__ == "__main__":
    main()
