"""🗓️ 지표해석(이벤트 일정) (2026-12-23 사용자 요청) — 무엇이 언제 발표되고, 나오면 어떻게 읽나

  python3 collector/events.py --build   발표 일정표 docs/data/event_calendar.json 만들기 (아래 SCHED 를 고친 뒤. main 에 커밋)
  python3 collector/events.py           최근 값·지금 국면 docs/events.json 만들기 (indicators.yml, data 브랜치, AI 없음)
  python3 collector/events.py --dump F  결과 풀이가 아직 없는 발표와 쓰는 법 (보이토스가 docs/data/event_ai.json 에 덧붙일 때)
  python3 collector/events.py --verify  일정표 자동 검증: 요일·휴장·겹침·빠진 분기·소관 기관 (--build·--check 도 함께 씀)
  python3 collector/events.py --stamp   결과 풀이마다 원문 확인 배지를 다시 붙이기(event_ai.json 의 badges)
  python3 collector/events.py --check   해석 글·일정·결과 풀이 점검 (게이트)

파일은 넷이에요.
  docs/data/event_guide.json     지표마다 읽는 법 (사람이 고치는 글, main)
  docs/data/event_calendar.json  한국 시간으로 바꾼 일정 (--build 가 만듦, main)
  docs/data/event_ai.json        발표 결과 풀이 (보이토스, main). readings 는 뒤에만 더하고 앞 줄은 고치지 않아요
  docs/events.json               최근 값과 '지금 국면' (수집, data 브랜치)

일정의 근거는 셋으로 나눠요. official 발표 기관 일정표 / media 언론·정리 사이트 / rule 발표 규칙으로 셈한 날(ESTIMATE, 화면 '예상').
국면 기준(LAYERS)의 숫자는 이 보드가 정한 점검선이에요. 바꾸면 화면 설명(why)도 함께 바뀌어요. 삼의 법칙 0.5 만 공식 정의예요.
"""
import csv
import io
import json
import re
import subprocess
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
G = D / "data"
KST = timezone(timedelta(hours=9))
ET, CET = ZoneInfo("America/New_York"), ZoneInfo("Europe/Berlin")

BLS = "https://www.bls.gov/schedule/2027/home.htm"
BEA = "https://www.bea.gov/news/schedule/next-year"
CENSUS = "https://census.gov/retail/release_schedule.html"   # 백악관 예산관리국 2027년 일정표(FY2027-PFEI.pdf)와도 12건 모두 같음(2026-12-23 대조)
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
SBS = "https://biz.sbs.co.kr/amp/article/20000343023"
# 국가데이터처(2025년 10월 통계청에서 이름이 바뀜)가 mods.go.kr 의 임자예요. 이 표는 2026년 발표분까지만 있어요
MODS = "https://www.mods.go.kr/ansk/file/schedule_2026.pdf"
KRX_OPT = "https://global.krx.co.kr/contents/GLB/02/0201/0201040202/GLB0201040202.jsp"
Y27 = 2027


def _md(s):
    """'1.8 2.5 …' -> [date]. 앞에 연도가 있으면(2026.12.30) 그 연도로"""
    out = []
    for x in s.split():
        p = [int(v) for v in x.split(".")]
        out.append(date(*p) if len(p) == 3 else date(Y27, *p))
    return out


M12 = ["2026년 12월"] + [f"2027년 {m}월" for m in range(1, 12)]
M11 = ["2026년 11월"] + M12[:11]
Q4 = ["2026년 4분기", "2027년 1분기", "2027년 2분기", "2027년 3분기"]
QGDP = [f"{q} {k}" for q in Q4 for k in ("속보치", "잠정치", "확정치")]
# 한국 증시 휴장일(목요일 만기일이 휴장이면 앞 거래일로). economybloc.com 2027년 증시 휴장일 정리(2026-12-23 확인)
US_MKT = set(_md("2026.12.25 1.1 1.18 2.15 3.26 5.31 6.18 7.5 9.6 11.25 12.24"))   # 뉴욕증권거래소 2027년 휴장일(ir.theice.com, 2026-12-23 확인)
US_OFF = US_MKT - set(_md("3.26")) | set(_md("10.11 11.11"))                         # 연방 휴일(성금요일은 아님)
KR_OFF = set(_md("1.1 2.8 2.9 3.1 5.3 5.5 5.13 7.19 8.16 9.14 9.15 9.16 10.4 10.11 12.27 12.31"))

# (지표 id, 날짜들, 어느 달 분, 현지 시각, 시간대, 근거, 주소)
SCHED = [
    ("fomc", _md("1.27 3.17 4.28 6.9 7.28 9.15 10.27 11.17"), ["2027년 1월", "2027년 3월 · 점도표", "2027년 4월", "2027년 6월 · 점도표", "2027년 7월", "2027년 9월 · 점도표", "2027년 10월", "2027년 11월 · 점도표"], "14:00", ET, "official", FED),
    ("us_jobs", _md("1.8 2.5 3.5 4.2 5.7 6.4 7.2 8.6 9.3 10.8 11.5 12.3"), M12, "08:30", ET, "official", BLS),
    ("us_cpi", _md("1.13 2.11 3.10 4.13 5.12 6.10 7.14 8.11 9.14 10.14 11.10 12.10"), M12, "08:30", ET, "official", BLS),
    ("us_ppi", _md("1.14 2.12 3.12 4.14 5.13 6.11 7.15 8.10 9.10 10.15 11.12 12.15"), M12, "08:30", ET, "official", BLS),
    ("us_jolts", _md("1.5 2.2 3.9 3.30 5.4 6.2 6.29 8.3 8.31 10.5 11.2 12.1"), M11, "10:00", ET, "official", BLS),
    ("us_pce", _md("2026.12.23 1.28 2.25 3.31 4.29 5.27 6.25 7.29 8.25 9.30 10.28 11.24 12.22"), M11[:1] + M12, "08:30", ET, "official", BEA),
    ("us_gdp", _md("2026.12.23"), ["2026년 3분기 확정치"], "08:30", ET, "official", "https://www.bea.gov/news/schedule"),
    ("us_gdp", _md("1.28 2.25 3.31 4.29 5.27 6.25 7.29 8.25 9.30 10.28 11.24 12.22"), QGDP, "08:30", ET, "official", BEA),
    ("us_retail", _md("1.15 2.17 3.16 4.16 5.14 6.16 7.16 8.16 9.16 10.15 11.16 12.15"), M12, "08:30", ET, "official", CENSUS),
    ("us_umich", _md("1.8 2.12 3.12 4.9 5.7 6.11 7.16 8.13 9.10 10.8 11.5 12.3"), [f"2027년 {m}월 예비치" for m in range(1, 13)], "10:00", ET, "official",
     "https://data.sca.isr.umich.edu/fetchdoc.php?docid=81621"),
    ("ism_mfg", _md("1.5"), M12[:1], "10:00", ET, "official", "https://www.ismworld.org/supply-management-news-and-reports/reports/ism-pmi-reports/pmi/november/"),
    ("ism_mfg", _md("2.1 3.1 4.1 5.3 6.1 7.1 8.2 9.1 10.1 11.1 12.1"), M12[1:], "10:00", ET, "rule", "https://planttopipeline.com/manufacturing-indicators-2027-release-calendar/"),
    ("us_opex", _md("3.19 6.17 9.17 12.17"), ["3월물 · 미국 날짜", "6월물 · 미국 날짜, 18일 휴장이라 하루 앞", "9월물 · 미국 날짜", "12월물 · 미국 날짜"], None, ET, "media", "https://www.cmelitegroup.com/knowledge-hub/options-expiration-calendar/"),
    ("bok", _md("1.14 2.25 4.9 5.27 7.15 8.26 10.15 11.25"), [f"2027년 {m}월" for m in (1, 2, 4, 5, 7, 8, 10, 11)], None, KST, "media", SBS),
    ("kr_cpi", _md("2026.12.31"), M12[:1], "08:00", KST, "official", MODS),
    ("kr_ip", _md("2026.12.30"), M11[:1], "08:00", KST, "official", MODS),
    ("kr_gdp", _md("1.21"), ["2026년 4분기 속보치"], "08:00", KST, "media", "https://newerakorea.com/news/2026/12/bok-6afc01da22ac042f"),
    ("kr_csi", _md("1.26"), ["2027년 1월"], "06:00", KST, "media", "https://newerakorea.com/news/2026/12/bok-6afc01da22ac042f"),
    ("ecb", _md("2.4 3.18 4.29 6.10 7.22 9.9 10.28 12.16"), [f"2027년 {m}월" for m in (2, 3, 4, 6, 7, 9, 10, 12)], "14:15", CET, "official", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
    ("boj", _md("1.22 3.18 4.28 6.11 7.22 9.22 10.29 12.17"), [f"2027년 {m}월" for m in (1, 3, 4, 6, 7, 9, 10, 12)], None, KST, "official", "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"),
    ("us_claims", _md("2026.12.23"), ["지난주 · 성탄 연휴로 하루 앞"], "08:30", ET, "media", "https://www.financecalendar.com/event/us-initial-jobless-claims-december-24-2026/"),
    ("cn_gdp", _md("1.18 4.16 7.15"), ["2026년 4분기", "2027년 1분기", "2027년 2분기"], "11:00", KST, "rule", "https://www.financecalendar.com/china-gdp/"),
    ("msci", _md("2.9 5.10 8.12 11.11"), ["2월 발표", "5월 발표", "8월 발표", "11월 발표"], None, CET, "official", "https://www.msci.com/eqb/pressreleases/archive/ir_dates.pdf"),
    ("samsung", _md("1.8"), ["2026년 4분기 잠정치"], "09:00", KST, "rule", "https://www.knowingasset.com/app/calendar/13581"),
    ("genius", _md("1.18"), None, None, KST, "media", "https://financefeeds.com/genius-act-takes-effect-january-18-with-one-month-remaining-and-key-final-rules-still-pending/"),
]
# 날짜가 아직 안 나와 달까지만 아는 것: (id, [(달, 붙임말)], 근거 주소)
MONTHS = [
    ("kr_cpi", [(m, f"{p}분 · 달 첫 주 무렵") for m, p in zip(range(2, 13), M12[1:])], MODS),
    ("kr_ip", [(m, f"{p}분 · 달 끝 무렵") for m, p in zip(range(1, 13), M12)], MODS),
    ("cn_gdp", [(10, "2027년 3분기 · 달 중순 무렵")], "https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/202512/t20251226_1962154.html"),
    ("nvidia", [(2, "2027 회계연도 4분기 · 2월 하순~3월 초 추정")], "https://leverageshares.com/us/insights/nvidia-q4-fy2027-earnings-date/"),
]


def nth(y, m, wd, n):
    first = date(y, m, 1)
    return first + timedelta(days=(wd - first.weekday()) % 7 + 7 * (n - 1))


def _rules():
    """규칙으로 셈하는 일정: 매주 실업수당, FOMC 의사록(3주 뒤), 수출(1일·11일·21일), 국내 만기일(둘째 목요일), 중국 PMI(말일)"""
    out = []
    d = date(2026, 12, 31)
    while d.year <= Y27:
        x = d - timedelta(days=1) if d in US_OFF else d   # 목요일이 연방 휴일이면 하루 앞(재향군인의 날·추수감사절)
        out.append(("us_claims", x, "지난주", "08:30", ET, "rule", "https://www.dol.gov/ui/data.pdf"))
        d += timedelta(days=7)
    for x in [date(2026, 12, 9)] + SCHED[0][1]:
        out.append(("fomc_min", x + timedelta(days=21), f"{x.month}월 회의", "14:00", ET, "rule", FED))
    for m in range(1, 13):
        out.append(("kr_export", date(Y27, m, 1), M12[m - 1], "09:00", KST, "rule", "https://www.motir.go.kr/"))
        for dd, lab in ((11, "1~10일"), (21, "1~20일")):
            x = date(Y27, m, dd)
            while x.weekday() > 4 or x in KR_OFF:
                x += timedelta(days=1)
            out.append(("kr_export10", x, f"{m}월 {lab}", "09:00", KST, "rule", "https://www.customs.go.kr/"))
        x = nth(Y27, m, 3, 2)
        while x in KR_OFF:
            x -= timedelta(days=1)
        out.append(("kr_opex", x, f"{m}월물" + (" · 선물·옵션 동시" if m % 3 == 0 else " · 옵션"), "15:20", KST, "rule", KRX_OPT))
        out.append(("cn_pmi", date(Y27, m, monthrange(Y27, m)[1]), f"{m}월", "10:30", KST, "rule", "https://www.financecalendar.com/china-pmi/"))
    out.append(("cn_pmi", date(2026, 12, 31), "2026년 12월", "10:30", KST, "media", "https://www.financecalendar.com/event/china-official-pmi-december-2026/"))
    return out


TIER = {"official": "official_schedule", "media": "media_summary", "rule": "ESTIMATE"}
CHECKED = "2026-12-23T22:15:00+09:00"   # SCHED 의 주소를 마지막으로 열어 확인한 때. 일정을 고치면 함께 바꿔요


# 날짜를 정하는 기관의 누리집. 여기 없는 주소로 '공식 일정'이라고 적으면 검증에서 걸려요
OWNER = {"fomc": "federalreserve.gov", "us_jobs": "bls.gov", "us_cpi": "bls.gov", "us_ppi": "bls.gov", "us_jolts": "bls.gov", "us_pce": "bea.gov", "us_gdp": "bea.gov", "us_retail": "census.gov",
         "us_umich": "umich.edu", "ism_mfg": "ismworld.org", "kr_cpi": "mods.go.kr", "kr_ip": "mods.go.kr", "ecb": "ecb.europa.eu", "boj": "boj.or.jp", "msci": "msci.com"}
COVER = {MODS: 2026}      # 이 주소의 일정표가 담은 마지막 해


def _host(u):
    return re.sub(r"^https?://(www\.)?", "", u or "").split("/")[0]


SHIFT = "rule_based_holiday_shift"   # 정해진 요일이 휴일이라 규칙대로 하루 앞당긴 날
BUNDLE = {"us_pce_gdp": ("us_pce", "us_gdp")}   # 같은 시각에 함께 나오는 지표. 읽는 법은 event_guide.json 의 bundles


def verify(rows, now=None):
    """일정표 자동 검증 -> [(줄 열쇠, 종류, 까닭)]. error 날짜·출처가 틀림(게이트를 막음) / unannounced 기관이 그해 일정을 아직 내지 않음('일정 미고시') /
    review 그 밖에 원문으로 확정하지 못함('확인 필요')"""
    now = now or datetime.fromisoformat(CHECKED)
    out, seen, per, by = [], {}, {}, {}

    def bad(r, kind, why):
        out.append((f"{r['id']}|{r['d']}", kind, why))
    for r in rows:
        by.setdefault(r["id"], []).append(r)
        i, k = r["id"], (r["id"], r["d"])
        if k in seen:
            bad(r, "error", "같은 날짜가 두 번 있어요")
        seen[k] = r
        if r["p"] and i != "us_claims":
            if (i, r["p"]) in per:
                bad(r, "error", f"같은 발표({r['p']})가 {per[i, r['p']]}에도 있어요")
            per[i, r["p"]] = r["d"]
        if r["source_tier"] == "official_schedule" and i in OWNER and not ("." + _host(r["source_url"])).endswith("." + OWNER[i]):
            bad(r, "error", f"소관 기관({OWNER[i]})의 주소가 아니에요")
        if COVER.get(r["source_url"], 9999) < int(r["d"][:4]):
            bad(r, "error" if r["resolved"] else "unannounced", f"출처 일정표가 {COVER[r['source_url']]}년까지라 이 날짜는 원문으로 확인하지 못했어요")
        if r["prec"] != "day":
            continue
        d = date.fromisoformat(r["d"])
        if f"{r['d']}T{r['tm'] or '23:59'}" < now.strftime("%Y-%m-%dT%H:%M"):
            bad(r, "error", "일정표를 확인한 때보다 앞선 날짜예요")
        us = date(d.year, int(r["loc"][:2]), int(r["loc"][3:5])) if r.get("loc") else d    # 현지 날짜
        if i.startswith("us_") or i in ("fomc", "fomc_min", "ism_mfg"):
            if us.weekday() > 4 or us in (US_MKT if i == "us_opex" else US_OFF):
                bad(r, "error", "미국 휴일이나 주말이에요")
        if i == "us_opex":
            x = nth(us.year, us.month, 4, 3)
            x -= timedelta(days=x in US_MKT)
            if us != x:
                bad(r, "error", f"셋째 금요일(휴장이면 하루 앞)인 {x} 와 달라요")
        if i == "us_claims":
            t = us + timedelta(days=3 - us.weekday())
            if us.weekday() != 3 and t not in US_OFF and not (t == date(2026, 12, 24) and r["resolved"]):
                bad(r, "error", "목요일이 아닌데 휴일 까닭도 없어요")
            elif us.weekday() != 3 and not r["resolved"]:
                bad(r, "review", "휴일 때문에 하루 앞으로 셈한 날이에요. 노동부 공지로 확인해야 해요")
        if i == "us_jobs" and us.weekday() != 4:
            bad(r, "error", "금요일이 아니에요")
        if i in ("kr_export", "kr_export10", "kr_cpi", "kr_ip", "cn_pmi") and not r["resolved"] and (d.weekday() > 4 or (i[:2] == "kr" and d in KR_OFF)):
            bad(r, "review", "주말이나 휴일이라 발표일이 옮겨질 수 있어요")
    # 빠진 것: 매주 실업수당, 네 분기 GDP, 같은 날 함께 나오는 GDP·PCE
    w = {(lambda x: x - timedelta(days=x.weekday()))(date.fromisoformat(r["d"])) for r in by.get("us_claims") or []}
    d = now.date() - timedelta(days=now.date().weekday())
    while w and d <= max(w):
        if d not in w:
            out.append((f"us_claims|{d}", "error", f"{d} 주의 발표가 빠졌어요"))
        d += timedelta(days=7)
    for i in ("us_gdp", "cn_gdp"):
        P = " ".join(r["p"] for r in by.get(i) or [])
        out += [(f"{i}|{q}", "error", f"{q} 발표가 빠졌어요") for q in Q4 if by.get(i) and q not in P]
    a, b = ({r["d"] for r in by.get(i) or []} for i in ("us_gdp", "us_pce"))
    out += [(f"{'us_pce' if x in a else 'us_gdp'}|{x}", "error", "경제분석국은 GDP 와 PCE 를 같은 날 내는데 한쪽만 있어요") for x in sorted(a ^ b) if a and b]
    out += [(f"cn_gdp|{r['d']}", "unannounced", "중국 국가통계국의 2027년 일정표가 아직 없어요") for r in by.get("cn_gdp") or [] if r["d"] >= "2027" and not r["resolved"]]
    return out


def calendar_rows():
    """한국 시간 날짜로 바꾼 일정. tm 이 없으면 시각은 정해지지 않은 것"""
    R = []

    def add(i, d, p, tm, tz, basis, url, prec="day"):
        loc = None
        if prec == "day" and tm:
            t = datetime(d.year, d.month, d.day, *map(int, tm.split(":")), tzinfo=tz)
            k = t.astimezone(KST)
            d, tm, loc = k.date(), k.strftime("%H:%M"), None if tz is KST else t.strftime("%m-%d %H:%M")
        elif prec == "day" and i == "msci":   # 유럽 밤에 나와 한국은 다음 날 아침
            d, tm = d + timedelta(days=1), None
        R.append({"id": i, "d": d.isoformat() if prec == "day" else d, "tm": tm, "loc": loc, "p": p or "", "prec": prec, "guess": basis == "rule",
                  "resolved": basis != "rule", "source_tier": TIER[basis], "source_url": url, "as_of_timestamp": CHECKED, "max_age_hours": 24 * 60})
    for i, days, per, tm, tz, basis, url in SCHED:
        assert per is None or len(per) == len(days), (i, len(days))
        for n, d in enumerate(days):
            add(i, d, per[n] if per else "", tm, tz, basis, url)
    for r in _rules():
        add(*r)
    for i, L, url in MONTHS:
        for m, p in L:
            add(i, f"{Y27}-{m:02d}", p, None, None, "rule", url, "month")
    R.sort(key=lambda r: (r["d"] if len(r["d"]) > 7 else r["d"] + "-99", r["tm"] or "99", r["id"]))
    why = {}
    for k, kind, w in verify(R):
        why.setdefault(k, []).append((kind, w))
    at = {}
    for r in R:
        at.setdefault((r["d"], r["tm"]), {})[r["id"]] = r
    for b, L in BUNDLE.items():
        for g in at.values():
            if set(L) <= set(g):
                for i in L:
                    g[i]["bundle"] = b
    for r in R:
        w = why.get(f"{r['id']}|{r['d']}")
        if w:
            r.update(needs_review=True, review=" / ".join(x for _, x in w), review_status="unannounced" if any(k == "unannounced" for k, _ in w) else "review", resolved=False)
        us = date(int(r["d"][:4]), int(r["loc"][:2]), int(r["loc"][3:5])) if r["loc"] else None
        if (r["id"] == "us_opex" and date.fromisoformat(r["d"]).weekday() != 4) or (r["id"] == "us_claims" and r["guess"] and us.weekday() != 3):
            r["tags"] = [SHIFT]
    return R


def build():
    R = calendar_rows()
    return {"checked": CHECKED, "needs_review": sum(bool(r.get("needs_review")) for r in R), "unannounced": sum(r.get("review_status") == "unannounced" for r in R), "until": max(r["d"] for r in R if r["prec"] == "day"), "items": R}


# ---------------------------------------------------------------- 최근 값과 지금 국면
def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


# 시리즈: (지표 id, 이름, FRED 번호, 셈법, 단위, 유효 시간)
SERIES = [
    ("us_jobs", "늘어난 일자리", "PAYEMS", "diff", "천 명", 24 * 70),
    ("us_jobs", "시간당 임금(1년 전 대비)", "CES0500000003", "yoy", "%", 24 * 70),
    ("us_cpi", "근원 소비자물가(1년 전 대비)", "CPILFESL", "yoy", "%", 24 * 75),
    ("us_pce", "PCE 물가(1년 전 대비)", "PCEPI", "yoy", "%", 24 * 95),
    ("us_pce", "근원 PCE 물가(1년 전 대비)", "PCEPILFE", "yoy", "%", 24 * 95),
    ("us_ppi", "생산자물가(1년 전 대비)", "PPIFIS", "yoy", "%", 24 * 75),
    ("us_retail", "소매판매(한 달 전 대비)", "RSAFS", "mom", "%", 24 * 80),
    ("us_gdp", "경제성장률(연율)", "GDPC1", "saar", "%", 24 * 215),
    ("us_jolts", "구인 건수", "JTSJOL", "level", "천 건", 24 * 105),
    ("us_umich", "소비자심리", "UMCSENT", "level", "", 24 * 75),
]
# 투자지표(indicators.json)에 이미 있는 값은 다시 받지 않고 이어 써요
FROM_IND = {"us_cpi": ["cpi"], "us_jobs": ["unrate"], "us_claims": ["claims"], "kr_export": ["export", "semi"], "fomc": ["policy", "us10y"], "bok": ["kr3y", "usdkrw"], "boj": ["usdjpy"]}


def calc(rows, how):
    """[(날짜, 값)] -> 셈한 [(날짜, 값)]. 달이 비면(셧다운) 그 자리는 빼요"""
    v = dict(rows)
    out = []

    def back(d, n):
        y, m = divmod(int(d[:4]) * 12 + int(d[5:7]) - 1 - n, 12)
        return v.get(f"{y}-{m + 1:02d}{d[7:]}")
    for d, x in rows:
        p = {"level": 1, "diff": back(d, 1), "mom": back(d, 1), "yoy": back(d, 12), "saar": back(d, 3)}[how]
        if p is None:
            continue
        out.append((d, round({"level": lambda: x, "diff": lambda: x - p, "mom": lambda: (x / p - 1) * 100, "yoy": lambda: (x / p - 1) * 100,
                              "saar": lambda: ((x / p) ** 4 - 1) * 100}[how](), 2)))
    return out


def fetch(prev, now):
    """FRED 시리즈. 못 받으면 지난 값을 'held'(보류)로 남기고 조용히 새 값인 척하지 않아요"""
    from fredcache import get_csv  # noqa: PLC0415
    old = {(s["id"], s["name"]): s for s in prev.get("series") or []}
    out, dead = [], 0
    for i, name, sid, how, unit, age in SERIES:
        s = None
        if dead < 2:   # 두 번 잇달아 막히면 이번 실행은 그만
            try:
                rows = [(r[0], float(r[1])) for r in list(csv.reader(io.StringIO(get_csv(sid, (now.date() - timedelta(days=900)).isoformat()))))[1:] if len(r) > 1 and r[1] not in ("", ".")]
                c = calc(rows, how)
                if c:
                    s = {"id": i, "name": name, "unit": unit, "ser": c[-13:], "v": c[-1][1], "prev": c[-2][1] if len(c) > 1 else None, "at": c[-1][0], "held": False,
                         "as_of_timestamp": c[-1][0] + "T00:00:00+09:00", "max_age_hours": age, "source_tier": "aggregator_api", "source_url": f"https://fred.stlouisfed.org/series/{sid}", "fetched": now.isoformat(timespec="seconds")}
                    dead = 0
            except Exception as e:  # noqa: BLE001
                dead += 1
                print("  못 받음:", name, type(e).__name__)
        if not s and (i, name) in old:
            s = dict(old[(i, name)], held=True)
        out.append(s or {"id": i, "name": name, "unit": unit, "v": None, "held": True, "resolved": False, "as_of_timestamp": now.isoformat(timespec="seconds"), "max_age_hours": age,
                         "source_tier": "PENDING_SOURCE", "source_url": f"https://fred.stlouisfed.org/series/{sid}"})
    return out


def fetch3m(prev, now):
    """미국 10년-3개월 금리 차이(FRED T10Y3M, 날마다). 못 받으면 지난 값을 held 로, 그것도 없으면 빈 값. 10년-2년 판독에는 영향을 주지 않아요"""
    from fredcache import get_csv  # noqa: PLC0415
    base = {"id": "curve3m", "name": "10년-3개월", "unit": "%p", "max_age_hours": 120, "source_url": "https://fred.stlouisfed.org/series/T10Y3M"}
    try:
        y = [(r[0], float(r[1])) for r in list(csv.reader(io.StringIO(get_csv("T10Y3M", (now.date() - timedelta(days=60)).isoformat()))))[1:] if len(r) > 1 and r[1] not in ("", ".")][-20:]
        if len(y) == 20:
            return dict(base, v=y[-1][1], at=y[-1][0], ser=y, inv=sum(x < 0 for _, x in y), held=False, resolved=True, as_of_timestamp=y[-1][0] + "T00:00:00+09:00", source_tier="aggregator_api")
        print("  10년-3개월 값이 모자람:", len(y))
    except Exception as e:  # noqa: BLE001
        print("  못 받음: 10년-3개월", type(e).__name__)
    old = prev.get("curve3m") or {}
    if old.get("v") is not None:
        return dict(old, held=True)
    return dict(base, v=None, held=True, resolved=False, as_of_timestamp=now.isoformat(timespec="seconds"), source_tier="PENDING_SOURCE")


def curve_pair(two, c3, now):
    """10년-2년과 10년-3개월을 나란히. 뒤집힌 날 수로 같은 선(1일·20일)을 써요. 못 받았거나 오래된 쪽만 '미확인'"""
    def one(name, v, inv, at, age, url, held):
        ok = v is not None and now - datetime.fromisoformat(at[:10] + "T00:00:00+09:00") <= timedelta(hours=age)
        return {"name": name, "v": v if ok else None, "vt": f"{v:+.2f}%p" if ok else "미확인", "inv": inv if ok else None, "st": "미확인" if not ok else "경고" if inv >= 20 else "살핌" if inv >= 1 else "정상",
                "held": bool(held), "resolved": ok, "as_of_timestamp": (at[:10] + "T00:00:00+09:00") if at else now.isoformat(timespec="seconds"), "max_age_hours": age, "source_tier": "aggregator_api" if ok else "PENDING_SOURCE", "source_url": url}
    a = one("10년-2년", float(re.search(r"([+-][\d.]+)%p", two[1])[1]), two[0], two[2], two[4], two[3], False) if two else one("10년-2년", None, None, "", 120, None, True)
    c3 = c3 or {}
    b = one("10년-3개월", c3.get("v"), c3.get("inv"), c3.get("at") or "", c3.get("max_age_hours") or 120, c3.get("source_url"), c3.get("held", True))
    say = "10년-3개월은 이번에 못 받아 10년-2년만 보여요." if a["resolved"] and not b["resolved"] else "10년-2년은 이번에 못 받아 10년-3개월만 보여요." if b["resolved"] and not a["resolved"] else "둘 다 이번에 못 받았어요." if not a["resolved"] else \
        "둘 다 뒤집히지 않았어요." if a["v"] >= 0 and b["v"] >= 0 else "둘 다 뒤집혀 있어요." if a["v"] < 0 and b["v"] < 0 else "둘이 엇갈려요. 한쪽만 뒤집힌 때라 다른 쪽도 따라오는지 확인해요."
    return {"pair": [a, b], "pair_note": say}


# 국면 점검표: 값 v 가 w 를 넘으면 '살핌', a 를 넘으면 '경고'. sign -1 은 아래로 내려갈 때
LAYERS = {
    "price": ("주가·변동성", "가격만 흔들리는지"),
    "real": ("일자리·수출", "사람과 공장까지 번졌는지"),
    "credit": ("돈줄·신용", "돈 빌리기가 막히는지"),
    "lead": ("앞날 신호", "몇 분기 뒤를 미리 알리는지, 판정에는 넣지 않아요"),
}
JUDGE = ("price", "real", "credit")   # 국면 판정에 쓰는 층. 금리 역전은 앞날을 알릴 뿐 지금 돈줄이 막혔다는 뜻이 아니라서 빼요
DROP = "고점에서 떨어진 폭"            # '주가는 큰 하락'은 주가지수가 경고일 때만(엔화·변동성만으로는 '단기 흔들림')
RULES = [
    ("price", "S&P 500, 1년 고점에서 떨어진 폭", 10, 20, "%", "10%를 넘으면 조정, 20%를 넘으면 약세장이라고 흔히 불러요"),
    ("price", "코스피, 1년 고점에서 떨어진 폭", 10, 20, "%", "10%를 넘으면 조정, 20%를 넘으면 약세장이라고 흔히 불러요"),
    ("price", "공포지수(VIX)", 25, 35, "", "20 아래가 평온한 때예요. 2024년 8월 급락 날에는 장중 60을 넘었어요"),
    ("price", "원/달러 환율, 한 달 오른 폭", 3, 6, "%", "한 달에 3%를 넘게 오르면 외국인 자금이 빠지는지 함께 봐요"),
    ("real", "미국 실업률, 1년 저점보다 오른 폭", 0.3, 0.5, "%p", "석 달 평균으로 셈해요. 0.5%p 이상이면 경기침체 시작 신호로 보는 '삼의 법칙'이에요"),
    ("real", "미국 새 실업수당 신청, 1년 저점보다 늘어난 폭", 15, 25, "%", "4주 평균이에요. 해고가 늘기 시작하면 실업률보다 먼저 움직여요"),
    ("real", "미국 일자리, 석 달 평균 감소", 0, 100, "천 명", "일자리가 석 달 평균으로 줄기 시작하면 살핌, 한 달 10만 명 넘게 줄면 경고예요"),
    ("real", "한국 수출, 1년 전보다 줄어든 폭", 0, 10, "%", "한국은 수출이 먼저 꺾이고 기업 실적이 뒤따르는 편이에요"),
    ("credit", "하이일드 스프레드", 5, 8, "%p", "부도 위험이 큰 회사가 더 내는 이자예요. 2008년 21.47%p, 2020년 10.87%p까지 벌어졌어요"),
    ("credit", "하이일드 스프레드, 석 달 벌어진 폭", 1.5, 3, "%p", "수준보다 빠르기가 먼저 말해 줄 때가 있어요"),
    ("lead", "미국 장단기 금리 역전, 최근 20거래일", 1, 20, "일", "10년 금리가 2년보다 낮은 날의 수예요. 역전은 침체에 몇 분기 앞서 나타난 적이 많아요. 뉴욕 연은은 2년 대신 3개월 금리와 견줘요"),
    ("price", "엔화, 한 달 강해진 폭", 4, 7, "%", "엔이 급하게 강해지면 싼 엔을 빌려 산 자산이 한꺼번에 팔릴 수 있어요"),
]


SCOPE = "미국·외부 지표 기준이에요. 국내 신용과 고용은 들어 있지 않고, 국내 실물은 수출만 봐요."   # 국면 이름 옆에 늘 보여요
MEMO = {   # 점검표 줄에 붙이는 읽는 법 메모
    10: ("두 가지를 나란히 봐요. 뉴욕 연은 모형은 10년-3개월을 쓰고, 10년-2년은 그보다 일찍 뒤집히는 편이라 결과가 다를 수 있어요. 둘 다 국면 판정에는 넣지 않아요.", "https://www.newyorkfed.org/medialibrary/media/research/capital_markets/ycfaq.pdf"),
    11: ("엔화 강세는 시장이 흔들린다는 신호이지 신용이 막혔다는 뜻이 아니라서 주가·변동성 층에 둬요. 신용으로 번지는지는 하이일드 스프레드에서 따로 봐요.", None),
}
DEEP = 1.5       # 하락 폭이 경고선의 1.5배(30%)를 넘으면 '낙폭 심화' (보드가 정한 선)
LONG = 90        # 고점에서 90일이 넘으면 '석 달 넘게 이어짐' (보드가 정한 선)
ODD = 50         # 1년 전 대비 ±50%를 넘는 값은 '이상치·기저효과 점검' (보드가 정한 선)
ODD_TAG = "이상치·기저효과 점검"


def base_note(trade):
    """수출이 크게 뛴 달: 1년 전 같은 달이 낮았는지, 반도체를 빼면 어떤지. 자료가 없으면 빈 글"""
    M = {m["ym"]: m for m in trade.get("months") or [] if m.get("exp")}
    if not M:
        return ""
    a = max(M)
    b = f"{int(a[:4]) - 1}{a[4:]}"
    o = []
    if (M.get(b) or {}).get("exp_yoy") is not None:
        y = M[b]["exp_yoy"]
        o.append(f"1년 전 같은 달도 {y:+.1f}%라 " + ("낮은 기저만으로는 설명되지 않아요" if y > 0 else "기저효과가 섞여 있을 수 있어요"))
    s = {r[0]: r[1] for r in next((x["ser"] for x in trade.get("items") or [] if x["name"] == "반도체"), [])}
    if b in M and s.get(a) and s.get(b):
        o.append(f"반도체를 뺀 수출은 {((M[a]['exp'] - s[a]) / (M[b]['exp'] - s[b]) - 1) * 100:+.1f}%(보드가 셈한 값)")
    L = sorted(M)[-3:]
    if len(L) == 3 and all(M[m].get("exp_yoy") is not None for m in L):
        o.append("최근 석 달은 " + ", ".join(f"{int(m[5:])}월 {M[m]['exp_yoy']:+.1f}%" for m in L))
    big = len(L) == 3 and all((M[m].get("exp_yoy") or 0) >= ODD for m in L)
    o.append("석 달째 큰 폭이에요. 다음 두세 달에도 이어지는지 확인해요" if big else "한 달 숫자로 추세라고 보지 않고, 두세 달 이어지는지 확인해요")
    return ". ".join(o)


NEG = {3: "오르지 않음", 4: "오르지 않음", 6: "줄지 않음", 7: "줄지 않음", 9: "벌어지지 않음", 11: "강해지지 않음"}   # 값이 음수면 반대쪽이라 숫자 대신 말로


def _dd(rows, now):
    lo = (now.date() - timedelta(days=366)).isoformat()
    v = [(d, x) for d, x in rows if d >= lo and x is not None]
    if len(v) < 60:
        return None
    top = max(v, key=lambda r: r[1])
    return round((1 - v[-1][1] / top[1]) * 100, 1), f"고점 {top[0]} {top[1]:,.0f} → {v[-1][0]} {v[-1][1]:,.0f}", v[-1][0]


def _vals(ind, hist, series, now):
    """RULES 순서대로 (값, 설명, 기준일, 출처) 또는 None"""
    C = {c["id"]: c for c in ind.get("cards") or [] if not c.get("missing")}
    H = {k: [(r[0], r[1]) for r in v] for k, v in hist.items() if isinstance(v, list) and v and isinstance(v[0], (list, tuple))}
    H.update({k: sorted(v.items()) for k, v in hist.items() if isinstance(v, dict)})
    out = {}

    def put(n, v, note, at, cid=None, url=None, age=None):
        c = C.get(cid) or {}
        out[n] = (v, note, at, url or c.get("source_url"), age or c.get("max_age_hours") or 120)
    for n, k in ((0, "sp500"), (1, "kospi")):
        x = _dd(H.get(k) or [], now)
        if x:
            put(n, *x, k)
    if "vix" in C:
        put(2, C["vix"]["value"], "", C["vix"]["date"], "vix")
    for n, k, s in ((3, "usdkrw", 1), (11, "usdjpy", -1)):
        m = ((C.get(k) or {}).get("chgv") or {}).get("m")
        if m is not None:
            put(n, round(m * s, 1), "", C[k]["date"], k)
    u = [x for _, x in H.get("unrate") or []]
    if len(u) >= 15:
        a = [sum(u[i - 2:i + 1]) / 3 for i in range(2, len(u))]
        put(4, round(a[-1] - min(a[-13:-1]), 2), f"최근 실업률 {u[-1]}%", H["unrate"][-1][0], "unrate")
    c = [x for d, x in H.get("claims") or [] if d >= (now.date() - timedelta(days=372)).isoformat()]
    if len(c) >= 40:
        put(5, round((c[-1] / min(c) - 1) * 100, 1), f"최근 {c[-1]:,.0f}명", H["claims"][-1][0], "claims")
    p = next((s for s in series if s["id"] == "us_jobs" and s["name"] == "늘어난 일자리" and s.get("v") is not None and not s.get("held")), None)
    if p and len(p["ser"]) >= 3:
        put(6, round(-sum(x[1] for x in p["ser"][-3:]) / 3, 0), f"석 달 평균 {sum(x[1] for x in p['ser'][-3:]) / 3:+,.0f}천 명", p["at"], url=p["source_url"], age=p["max_age_hours"])
    if "export" in C:
        put(7, round(-C["export"]["value"], 1), f"최근 {C['export']['value']:+.1f}%", C["export"]["date"], "export")
    if "hy" in C:
        put(8, C["hy"]["value"], "", C["hy"]["date"], "hy")
        q = (C["hy"].get("chgv") or {}).get("q")
        if q is not None:
            put(9, round(q, 2), "", C["hy"]["date"], "hy")
    y = (H.get("curve") or [])[-20:]
    if len(y) == 20:
        put(10, sum(x < 0 for _, x in y), f"지금 차이 {y[-1][1]:+.2f}%p", y[-1][0], "curve")
    return out


STATES = {   # 국면: (이름, 톤, 뜻)
    "calm": ("평상시 범위", "g", "점검선을 넘은 지표가 거의 없어요. 발표 하나에 흔들려도 방향을 바꿀 만한 신호는 아직 아니에요."),
    "swing": ("단기 흔들림", "m", "주가와 변동성만 흔들리고, 일자리와 돈줄은 버티고 있어요."),
    "drop": ("주가는 큰 하락, 실물·신용은 버팀", "m", "주가는 크게 떨어졌지만 일자리·수출과 돈줄에서는 위기 모양이 아직 보이지 않아요. 두 층으로 번지는지가 갈림길이에요."),
    "slump": ("장기 하락으로 번지는 모양", "b", "주가만이 아니라 일자리나 수출까지 나빠지고 있어요. 이런 하락은 회복에 오래 걸린 적이 많아요."),
    "credit": ("신용 경고", "b", "회사들이 돈을 빌리기 어려워지는 신호가 켜졌어요. 경기로 번지는지 빠르게 확인할 때예요."),
    "crisis": ("위기 신호가 겹침", "b", "돈줄이 막히는 신호와 일자리·수출이 나빠지는 신호가 함께 켜졌어요. 과거 위기 때 나타난 모양이에요."),
    "hold": ("판독 보류", "m", "자료가 모자라 국면을 말할 수 없어요."),
}


def decide(rows):
    """점검표 -> 국면. 한 층의 자료가 절반도 없으면 판독하지 않아요"""
    n = {k: {"warn": 0, "watch": 0, "na": 0, "all": 0} for k in LAYERS}
    for r in rows:
        n[r["layer"]]["all"] += 1
        n[r["layer"]][{"경고": "warn", "살핌": "watch", "미확인": "na"}.get(r["st"], "all")] += r["st"] != "정상"
    if any(n[k]["na"] * 2 > n[k]["all"] for k in JUDGE):
        return "hold", n
    P, R, C = n["price"], n["real"], n["credit"]
    credit = C["warn"] >= 1 or C["watch"] >= 2
    real = R["warn"] >= 1 or R["watch"] >= 2
    if credit and real:
        return "crisis", n
    if credit:
        return "credit", n
    if real:
        return "slump", n
    if any(r["layer"] == "price" and r["st"] == "경고" and DROP in r["name"] for r in rows):
        return "drop", n
    return ("swing" if P["warn"] or P["watch"] else "calm"), n


def phase(ind, hist, series, now, trade=None, c3=None):
    V, rows = _vals(ind, hist, series, now), []
    for i, (layer, name, w, a, unit, why) in enumerate(RULES):
        x = V.get(i)
        memo = {"memo": MEMO[i][0], "memo_url": MEMO[i][1]} if i in MEMO else {}
        if i == 10:
            memo.update(curve_pair(x, c3, now))
        old = bool(x) and now - datetime.fromisoformat(str(x[2])[:10] + "T00:00:00+09:00") > timedelta(hours=x[4])
        if not x or old:
            rows.append({"layer": layer, "name": name, "v": None, "unit": unit, "w": w, "a": a, "st": "미확인", "why": why, "note": "오래된 값이라 뺐어요" if old else "이번에 못 받았어요", "resolved": False,
                         "as_of_timestamp": (x[2][:10] + "T00:00:00+09:00") if x else now.isoformat(timespec="seconds"), "max_age_hours": x[4] if x else 120, "source_tier": "PENDING_SOURCE", "source_url": x[3] if x else None, **memo})
            continue
        v, note, at, url, age = x
        hit = (lambda t: v > t) if w == 0 else (lambda t: v >= t)
        ex = {}
        if i < 2 and v >= w:
            top = re.search(r"고점 (\S+)", note)[1]
            n = (date.fromisoformat(at[:10]) - date.fromisoformat(top)).days
            ex = {"depth": {"tag": "낙폭 심화" if v >= a * DEEP else "낙폭 확대", "ratio": round(v / a, 1), "peak": top, "days": n, "span": f"고점 뒤 {n}일째" + (", 석 달 넘게 이어짐" if n >= LONG else ", 석 달 안")}}
        if i == 7 and abs(v) >= ODD:
            ex = {"flags": [ODD_TAG], "flag_note": base_note(trade or {})}
        rows.append({"layer": layer, "name": name, "v": v, "vt": f"{v:,g}{unit}" if v >= 0 else NEG.get(i, f"{v:,g}{unit}"), "unit": unit, "w": w, "a": a, "st": "경고" if v >= a else "살핌" if hit(w) else "정상", "why": why, "note": note, "resolved": True,
                     "as_of_timestamp": at[:10] + "T00:00:00+09:00", "max_age_hours": age, "source_tier": "aggregator_api", "source_url": url, **ex, **memo})
    rows.sort(key=lambda r: list(LAYERS).index(r["layer"]))
    k, n = decide(rows)
    name, tone, text = STATES[k]
    return {"state": k, "name": name, "tone": tone, "text": text, "scope": SCOPE, "n": n, "rows": rows}


def collect(now=None):
    now = now or datetime.now(KST)
    ind, hist = load(D / "indicators.json"), load(ROOT / "data" / "indicators_hist.json")
    prev = load(D / "events.json")
    S = fetch(prev, now)
    C = {c["id"]: c for c in ind.get("cards") or [] if not c.get("missing")}
    link = {k: [{"cid": i, "name": C[i]["name"], "vtxt": C[i]["vtxt"], "date": C[i]["date"], "ser": C[i]["ser"][-13:], "as_of_timestamp": C[i]["as_of_timestamp"], "max_age_hours": C[i]["max_age_hours"],
                 "source_tier": C[i]["source_tier"], "source_url": C[i]["source_url"]} for i in v if i in C] for k, v in FROM_IND.items()}
    c3 = fetch3m(prev, now)
    ph = phase(ind, hist, S, now, load(D / "trade.json"), c3)
    for i in ("export", "semi"):
        for x in link.get("kr_export") or []:
            if x["cid"] == i and abs(C[i]["value"]) >= ODD:
                x["flags"] = [ODD_TAG]
    # 국면이 바뀐 날만 덧붙여요. 앞 줄은 고치지 않아요
    H = list(prev.get("history") or [])
    if ph["state"] != "hold" and (not H or H[-1]["state"] != ph["state"]):
        H.append({"t": now.isoformat(timespec="seconds"), "state": ph["state"], "name": ph["name"]})
    return {"updated": now.isoformat(timespec="seconds"), "phase": ph, "layers": {k: {"name": a, "ask": b} for k, (a, b) in LAYERS.items()}, "history": H[-60:], "series": S, "curve3m": c3, "linked": link}


# ---------------------------------------------------------------- 점검
IMPACT = ("영향 작음", "단기 변동", "추세 확인 필요", "추세 변화 신호", "위기 점검")
GUESSY = re.compile(r"멀티플|배수|기대가|매긴 값|에 가까워요|것으로 보여요|때문이에요|탓이에요")   # 사실 칸에 넣지 않는 풀이 말투
READ_NEED = ("id", "event", "period", "released", "actual", "prev", "read", "impact", "why", "next", "sources", "written")


MARKET = re.compile(r"(발표|결정) (뒤|직후|다음 날).*(지수|주가|환율|금리|엔|달러|코스피|나스닥|선물)")   # 이유 칸에 들어오면 안 되는 시장 반응
BADGE = ("공식 확인", "부분 미확인", "미검증")


def rkey(r):
    return f"{r['id']}|{r['period']}"


TRACKS_HOW = ("진행 중인 법안·조치(docs/data/monitor_guide.json 의 정책 tracks). as_of_timestamp 가 이틀 넘게 지났으면 지금 단계를 본문으로 다시 확인해 stage·fact·check 와 "
              "as_of_timestamp 를 고쳐요. 끝난 법안(서명·폐기)도 2주 동안은 결과를 적어 두고 그 뒤에 빼요. 확인하지 못했으면 시각을 새로 찍지 않아요. "
              "조치마다 flow(이렇게 되면 이렇게 돼요 2~3개)와 judge(투자 판단에 쓰는 법)도 단계에 맞게 고쳐요. 같은 항목의 take(지금 이렇게 읽어요: title·points·judge)도 새 금리 결정이나 단계 변화에 맞춰 함께 고치고 시각을 찍어요. "
              "docs/feeds.json 의 관세 문서(items.tariff) 가운데 docs 에 없는 것은 원문이나 초록을 읽고 docs 에 t(한국어 제목)·mean·so 를 더해요.")


def check_insights(ai):
    """짧은 결과 한 줄의 풀이(2026-12-27 사용자 요청): 무슨 뜻(mean) → 어떻게 읽나(so) → 이렇게 되면(flow) → 판단에 쓰는 법(judge)"""
    P, V, R = [], ai.get("insights") or {}, {rkey(r) for r in ai.get("readings") or []}
    P += [f"풀이 {k}: 짝이 되는 결과가 없어요" for k in V if k not in R]
    for k in sorted(R):
        v = V.get(k) or {}
        P += [f"결과 풀이 {k}: insights 에 {f} 를 적어 주세요" for f in ("mean", "so", "judge") if len(v.get(f) or "") < 20]
        if len(v.get("flow") or []) < 2 or not all(x.get("when") and x.get("then") for x in v["flow"]):
            P.append(f"결과 풀이 {k}: insights 의 flow(when·then)가 둘 이상 있어야 해요")
    return P


def check_views(ai):
    """이유(why)·함께 볼 점(extra)·시장 반응(market)은 칸을 나눠 적어요. 나누기 전에 쓴 풀이는 원문을 그대로 두고 views 에 나눠 담은 글만 보여요"""
    P, V = [], ai.get("views") or {}
    R = {rkey(r): r for r in ai.get("readings") or []}
    P += [f"나눠 담은 글 {k}: 짝이 되는 결과 풀이가 없어요" for k in V if k not in R]
    for k, r in R.items():
        v = V.get(k)
        if v is None:
            P += [f"결과 풀이 {k}: {f} 칸이 없어요(없으면 null)" for f in ("extra", "market") if f not in r]
            if MARKET.search(r.get("why") or ""):
                P.append(f"결과 풀이 {k}: 이유 칸에 시장 반응이 섞였어요. market 칸으로 나눠 주세요")
            continue
        if not v.get("read") or not (v.get("reason") or v.get("extra")):
            P.append(f"나눠 담은 글 {k}: read 와 reason·extra 를 확인해 주세요")
        if MARKET.search(v.get("reason") or ""):
            P.append(f"나눠 담은 글 {k}: 이유 칸에 시장 반응이 섞였어요")
        num = re.compile(r"\d[\d.,]*\d|\d")
        new = set(num.findall(" ".join(v.get(f) or "" for f in ("read", "reason", "extra", "market")))) - set(num.findall(r["read"] + " " + r["why"]))
        if new:
            P.append(f"나눠 담은 글 {k}: 원래 풀이에 없는 숫자 {sorted(new)}")
    return P


def badges(ai):
    """결과 풀이마다 원문 확인 배지. 발표 기관 원문을 연 적이 없으면 언론 몇 곳이 같아도 '미검증'이에요"""
    C = {}
    for c in ai.get("source_checks") or []:
        C[f"{c['id']}|{c['period']}"] = c     # 뒤에 더한 확인이 앞의 것을 대신함
    out = {}
    for r in ai.get("readings") or []:
        c = C.get(rkey(r))
        first = r.get("resolved") is not False and any(s.get("source_tier") == "TIER_1_OFFICIAL" and s.get("read") == "본문" for s in r.get("sources") or [])
        out[rkey(r)] = {"일치": BADGE[0], "일부 일치": BADGE[1]}.get(c["result"], BADGE[2]) if c else BADGE[0] if first else BADGE[2]
    return out


def gaps(guide, cal, ai):
    """보류 목록(event_backlog.json)에 꼭 있어야 하는 것: 확인 필요한 일정, 준비 중인 지표, 원문을 다 못 본 풀이 -> {열쇠: 설명}"""
    out = {f"schedule:{r['id']}": r["review"] for r in cal.get("items") or [] if r.get("needs_review")}
    out.update({f"planned:{g['id']}": f"{g['name']} 자료 연동" for g in guide.get("planned") or []})
    out.update({f"reading:{k}": f"{k.replace('|', ' ')} 결과 풀이: 발표 기관 원문 대조({b})" for k, b in badges(ai).items() if b != BADGE[0]})
    return out


def open_items(bl):
    return [x for x in bl.get("items") or [] if x.get("status") == "보류"]


def check_backlog(guide, cal, ai, bl, prev=None):
    P, X = [], bl.get("items") or []
    if len({x.get("id") for x in X}) != len(X):
        P.append("보류 목록: id 가 겹쳐요")
    for x in X:
        if not all(x.get(k) for k in ("id", "q", "title", "need", "opened")) or x.get("status") not in ("보류", "확인 끝") or x.get("priority") != "secondary":
            P.append(f"보류 목록 {x.get('id')}: 칸을 확인해 주세요")
        if x.get("status") == "보류" and x.get("resolved") is not False or x.get("status") == "확인 끝" and not (x.get("closed") and x.get("result") and re.match(r"https?://", str(x.get("source_url")))):
            P.append(f"보류 목록 {x.get('id')}: 보류는 resolved false, 확인 끝은 closed·result·원문 주소가 필요해요")
    have, op = {x.get("id") for x in X}, {x["id"] for x in open_items(bl)}
    P += [f"보류 목록에 없어요: {k}" for k in gaps(guide, cal, ai) if k not in op and not k.startswith("reading:")]   # 풀이는 --stamp 가 채워요
    P += [f"보류 목록에서 지워졌어요: {x['id']} (끝난 것도 '확인 끝'으로 남겨요)" for x in (prev or {}).get("items") or [] if x["id"] not in have]
    return P


def _texts(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            if k not in ("sources", "source_url", "url", "insight_log"):
                yield from _texts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _texts(v)


def check(guide, cal, ai, prev_ai=None, today=None):
    import importlib.util  # noqa: PLC0415
    import types  # noqa: PLC0415
    if "feedparser" not in sys.modules and not importlib.util.find_spec("feedparser"):
        sys.modules["feedparser"] = types.ModuleType("feedparser")
    from boardcheck import DIRECT  # noqa: PLC0415
    P, today = [], today or datetime.now(KST).date()
    I = {g["id"]: g for g in guide.get("items") or []}
    if cal != build():
        P.append("event_calendar.json 이 SCHED 와 달라요. python3 collector/events.py --build 를 다시 돌려 주세요")
    for r in cal.get("items") or []:
        if r["id"] not in I:
            P.append(f"일정 {r['id']} 의 읽는 법이 없어요")
            break
    if len(I) != len(guide.get("items") or []):
        P.append("읽는 법 id 가 겹쳐요")
    for i, g in I.items():
        for f in ("name", "nick", "mkt", "imp", "freq", "what", "why", "look", "levels", "cases", "short", "long", "crisis", "act", "trap", "good", "bad", "next"):
            if not g.get(f):
                P.append(f"{i}: {f} 칸이 비었어요")
        if len(g.get("look") or []) < 3 or len(g.get("act") or []) < 3 or len(g.get("cases") or []) < 2:
            P.append(f"{i}: 확인 순서 3개, 대응 점검 3개, 경우 2개 이상이 필요해요")
        lv = g.get("levels") or []
        if [x.get("k") for x in lv] != ["high", "mid", "low"] or not all(x.get(f) for x in lv for f in ("label", "band", "effect")):
            P.append(f"{i}: 높으면·적정하면·낮으면(levels) 세 줄에 label·band·effect 가 있어야 해요")
        for c in g.get("cases") or []:
            if not all(c.get(k) for k in ("when", "mean", "first", "after")):
                P.append(f"{i}: 경우마다 when·mean·first·after 가 있어야 해요")
        P += [f"{i}: 이어 볼 지표 {n} 가 없어요" for n in g.get("next") or [] if n not in I]
    for kind, f in (("items", "look"), ("bundles", "look"), ("planned", "look"), ("shocks", "first")):   # 확인 순서마다 '이런 결과면 이렇게'가 둘 이상
        for g in guide.get(kind) or []:
            o = g.get(f + "_if") or []
            if len(o) != len(g.get(f) or []) or not all(len(x) >= 2 and all(y.get("when") and y.get("then") for y in x) for x in o):
                P.append(f"{g.get('id') or g.get('name')}: 확인 순서({f})마다 결과별 풀이({f}_if)가 둘 이상 있어야 해요")
    B = guide.get("bundles") or []
    if {b.get("id"): tuple(b.get("ids") or []) for b in B} != BUNDLE or not all(b.get(k) for b in B for k in ("name", "note", "look", "cases")):
        P.append("함께 나오는 지표(bundles)가 BUNDLE 과 다르거나 칸이 비었어요")
    for g in guide.get("planned") or []:
        if g.get("id") in I or not all(g.get(k) for k in ("id", "name", "mkt", "status", "what", "why", "look", "metrics")):
            P.append(f"준비 중 {g.get('id')}: 칸이 비었거나 읽는 법과 id 가 겹쳐요")
        for m in g.get("metrics") or []:
            if not m.get("name") or m.get("v") is not None or m.get("resolved") is not False or m.get("source_tier") != "PENDING_SOURCE" or not m.get("as_of_timestamp") or not m.get("max_age_hours") or "source_url" not in m:
                P.append(f"준비 중 {g.get('id')}: 연동 전에는 값을 넣지 않고 PENDING_SOURCE 로 둬요")
    ids = {(r["id"]) for r in ai.get("readings") or []}
    P += [f"결과 풀이: 모르는 지표 {i}" for i in ids if i not in I]
    for r in ai.get("readings") or []:
        w = f"결과 풀이 {r.get('id')} {r.get('period')}"
        P += [f"{w}: {f} 칸이 비었어요" for f in READ_NEED if not r.get(f)]
        if r.get("impact") not in IMPACT:
            P.append(f"{w}: impact 는 {IMPACT} 중 하나여야 해요")
        if r.get("expected") is None and not r.get("gap"):
            P.append(f"{w}: 예상치를 못 찾았으면 gap 에 적어 주세요")
        for s in r.get("sources") or []:
            if not re.match(r"https?://", str(s.get("url"))) or not s.get("outlet") or s.get("read") != "본문":
                P.append(f"{w}: 본문을 연 출처만 적어요")
        if not any(s.get("source_tier") == "TIER_1_OFFICIAL" for s in r.get("sources") or []) and len({s.get("outlet") for s in r.get("sources") or []}) < 2 and r.get("resolved") is not False:
            P.append(f"{w}: 공식 자료가 없고 매체도 한 곳이면 resolved: false 로 적어요")
    P += check_views(ai) + check_insights(ai)
    lv = ai.get("levels") or {}
    P += [f"결과 풀이 {rkey(r)}: 지금 자리(levels)를 high·mid·low 중 하나로 적어 주세요" for r in ai.get("readings") or [] if lv.get(rkey(r)) not in ("high", "mid", "low")]
    P += [f"일정 {k}: {w}" for k, kind, w in verify(cal.get("items") or []) if kind == "error"]
    P += [f"일정 {r['id']} {r['d']}: 확인 필요한 날짜를 확정으로 적었어요" for r in cal.get("items") or [] if r.get("needs_review") and r.get("resolved")]
    if ai.get("badges") != badges(ai):
        P.append("원문 확인 배지가 출처와 달라요. python3 collector/events.py --stamp 를 돌려 주세요")
    for c in ai.get("source_checks") or []:
        w = f"원문 대조 {c.get('id')} {c.get('period')}"
        if not any(rkey(r) == f"{c.get('id')}|{c.get('period')}" for r in ai.get("readings") or []):
            P.append(f"{w}: 짝이 되는 결과 풀이가 없어요")
        if c.get("result") not in ("일치", "일부 일치", "다름") or c.get("read") != "본문" or c.get("source_tier") != "TIER_1_OFFICIAL" or not re.match(r"https?://", str(c.get("source_url"))) or not c.get("t") or not c.get("note"):
            P.append(f"{w}: 발표 기관 원문을 연 것만 result·note·t·source_url 과 함께 적어요")
    for x in (ai.get("insight") or {}).get("points") or []:
        if x.get("kind") not in ("사실", "해석", "조건"):
            P.append(f"큰 흐름 '{x.get('h')}': kind 를 사실·해석·조건 중 하나로 적어요")
        elif x["kind"] == "사실" and GUESSY.search(x.get("t", "")):
            P.append(f"큰 흐름 '{x['h']}': 풀이가 섞였어요. 해석 칸으로 나눠 적어요")
        elif x["kind"] == "해석" and not x.get("limit"):
            P.append(f"큰 흐름 '{x['h']}': 해석에는 무엇을 확인하지 못했는지(limit) 적어요")
    for h in guide.get("history") or []:
        if not h.get("source_url") or not h.get("lesson"):
            P.append(f"과거 사례 {h.get('name')}: 출처·배울 점 확인")
    old = (prev_ai or {}).get("readings") or []
    if (ai.get("readings") or [])[:len(old)] != old:
        P.append("지난 결과 풀이를 고치거나 지웠어요(뒤에만 더해요)")
    for k in ("source_checks", "insight_log"):
        o = (prev_ai or {}).get(k) or []
        if (ai.get(k) or [])[:len(o)] != o:
            P.append(f"지난 {k} 기록을 고치거나 지웠어요(뒤에만 더해요)")
    if len((ai.get("insight") or {}).get("sources") or []) < 2:
        P.append("큰 흐름(insight)에는 출처가 둘 이상 필요해요")
    for t in list(_texts(guide)) + list(_texts(ai)):
        m = DIRECT.search(t)
        if m:
            P.append(f"권유로 읽힐 수 있는 말: …{t[max(0, m.start() - 12):m.end() + 8]}…")
    if cal.get("until") and (date.fromisoformat(cal["until"]) - today).days < 45:
        P.append("일정표가 45일 안에 끝나요. 다음 해 공식 일정을 SCHED 에 넣어 주세요")
    return P


HOW = """발표가 끝난 지표마다 '무엇이 나왔고, 예상과 얼마나 달랐고, 어떤 뜻인가'를 비전문가가 읽는 ~요 말투로 써요.
1. 숫자는 발표 기관 원문을 먼저 열어요. 예상치는 기사 본문에서 찾고, 못 찾으면 expected 는 null, gap 에 이유를 적어요. 본문을 열지 못한 자료는 쓰지 않아요.
2. guide 의 cases 가운데 어디에 가까운지 정하고 impact 를 하나 골라요: """ + " / ".join(IMPACT) + """. 한 번의 발표로 '추세 변화 신호'를 고르지 않아요(같은 방향이 두세 달 이어질 때만).
3. phase(지금 국면)의 세 층(주가·변동성 / 일자리·수출 / 돈줄·신용)과 맞춰 단기 흔들림인지, 장기 하락인지, 위기인지 적어요.
4. why 에는 그 숫자나 결정이 나온 이유만 적어요(발표 기관이나 기사 본문이 밝힌 것. 못 찾았으면 '이유는 확인하지 못했어요.'). 발표 뒤 주가·환율·금리가 어떻게 움직였는지는 market 에 따로 적고(본문에서 확인한 것만, 시장이 왜 그랬는지는 단정하지 않음), 이유도 시장 반응도 아닌 덧붙일 사실은 extra 에 적어요. market·extra 는 없으면 null 로 두되 칸은 꼭 넣어요. next 에는 다음에 볼 발표와 그때 확인할 숫자를 적어요. 사고팔라는 말은 쓰지 않아요.
   그리고 event_ai.json 의 levels 에 "지표|기간": high·mid·low 를 더해요. 예상과의 차이가 아니라 guide 의 levels 에 적힌 기준(band)으로 골라요.
   event_ai.json 의 insights 에도 "지표|기간": {mean, so, flow, judge} 를 더해요(2026-12-27 사용자 요청). mean 은 actual 의 짧은 표기를 하나도 빼지 않고 풀어요
   (예: '4.00~4.25%로 0.25%p 인상(12대 0)' → 범위가 무엇인지, 0.25%p 가 이자로 얼마인지, 12대 0 이 투표한 위원 전원 찬성이라는 뜻인지). so 는 그래서 어떻게 읽나, flow 는 이렇게 되면 이렇게 된다 2~3개(어떤 회사·업종이 먼저 영향을 받는지까지),
   judge 는 투자 판단에 쓰는 법(무엇을 견주고, 어떤 숫자나 날짜가 생각을 바꿀 조건인지)이에요. 이유를 확인하지 못했으면 그렇게 적어요.
5. docs/data/event_ai.json 의 readings 뒤에만 더하고(앞 줄은 그대로), 큰 흐름이 달라졌으면 insight 를 새로 쓰고 updated 를 고쳐요. 
6. 큰 흐름(insight.points)은 kind 를 '사실'(확인한 숫자)·'해석'(왜 그런지에 대한 풀이, 확인 못 한 것은 limit 에)·'조건'(이러면 이렇게)으로 나눠요. 주가가 왜 내렸는지 같은 풀이는 사실 칸에 섞지 않아요.
7. 미검증 풀이의 발표 기관 원문을 나중에 열었으면 readings 는 그대로 두고 source_checks 뒤에 대조 결과를 더해요. 끝나면 --stamp 로 배지를 붙이고 --check. 원문에서 못 찾은 숫자가 하나라도 있으면 result 는 '일부 일치'(화면 '부분 미확인')예요.
8. --stamp 는 원문을 다 못 본 풀이를 docs/data/event_backlog.json 에 보류로 더해요. 바뀌었으면 event_ai.json 과 함께 커밋해요."""


def due(cal, ai, guide, now):
    """발표가 끝났는데 결과 풀이가 없는 것(최근 14일, 별 둘 이상)"""
    have = {(r["id"], r["period"]) for r in ai.get("readings") or []}
    imp = {g["id"]: g["imp"] for g in guide.get("items") or []}
    lo = (now.date() - timedelta(days=14)).isoformat()
    return [r for r in cal.get("items") or [] if r["prec"] == "day" and lo <= r["d"] and f"{r['d']}T{r['tm'] or '23:59'}" <= now.strftime("%Y-%m-%dT%H:%M") and imp.get(r["id"], 0) >= 2 and (r["id"], r["p"]) not in have]


def head(name):
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{name}"], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else {}


def main(a):
    now = datetime.now(KST)
    guide, cal, ai = load(G / "event_guide.json"), load(G / "event_calendar.json"), load(G / "event_ai.json")
    if "--build" in a:
        (G / "event_calendar.json").write_text(json.dumps(build(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print("저장 docs/data/event_calendar.json", len(calendar_rows()), "건")
    elif "--verify" in a:
        V = verify(json.loads(Path(a[-1]).read_text(encoding="utf-8"))["items"] if a[-1].endswith(".json") else cal.get("items") or [])
        for k, kind, w in V:
            print("✗" if kind == "error" else "?", k, w)
        n = sum(k == "error" for _, k, _ in V)
        print(f"일정·출처 오류 {n}건, 확인 필요 {len({k for k, kind, _ in V if kind == 'review'})}건, 일정 미고시 {len({k for k, kind, _ in V if kind == 'unannounced'})}건")
        return 1 if n else 0
    elif "--stamp" in a:
        ai["badges"] = badges(ai)
        (G / "event_ai.json").write_text(json.dumps(ai, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        bl = load(G / "event_backlog.json")
        have = {x["id"] for x in bl.get("items") or []}
        new = [{"id": k, "q": "Q1", "title": t, "need": "발표 기관 원문을 열어 숫자를 대조", "status": "보류", "priority": "secondary", "resolved": False, "opened": now.isoformat(timespec="seconds")} for k, t in gaps(guide, cal, ai).items() if k.startswith("reading:") and k not in have]
        if new:
            bl.setdefault("items", []).extend(new)
            bl["updated"] = now.isoformat(timespec="seconds")
            (G / "event_backlog.json").write_text(json.dumps(bl, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("보류 목록에 더함", len(new), "건, 남은 보류", len(open_items(bl)), "건")
        print("원문 확인 배지", ", ".join(f"{k} {v}" for k, v in ai["badges"].items()))
    elif "--check" in a:
        bl = load(G / "event_backlog.json")
        P = check(guide, cal, ai, head("docs/data/event_ai.json")) + check_backlog(guide, cal, ai, bl, head("docs/data/event_backlog.json"))
        print("\n".join("✗ " + p for p in P) if P else f"지표해석 문제 없음 (읽는 법 {len(guide['items'])}개, 일정 {len(cal['items'])}건, 결과 풀이 {len(ai['readings'])}건, 준비 중 {len(guide.get('planned') or [])}개, 보류 {len(open_items(bl))}건)")
        return 1 if P else 0
    elif "--dump" in a:
        import cryptolaws   # 가상자산 법안도 같은 예약 작업에서 단계를 다시 확인해요(2026-12-28)
        L = due(cal, ai, guide, now)
        I = {g["id"]: g for g in guide["items"]}
        ev = load(D / "events.json")
        Path(a[a.index("--dump") + 1]).write_text(json.dumps({"how": HOW, "todo": [dict(r, guide=I[r["id"]]) for r in L], "phase": ev.get("phase"), "series": ev.get("series"), "last": (ai.get("readings") or [])[-6:],
                                         "tracks_how": TRACKS_HOW, "tracks": [t for x in json.loads((G / "monitor_guide.json").read_text(encoding="utf-8"))["items"] for t in x.get("tracks") or []],
                                         "policy": [{"take": x["take"], "docs_done": sorted(x.get("docs") or {})} for x in json.loads((G / "monitor_guide.json").read_text(encoding="utf-8"))["items"] if x.get("take")], "insight": ai.get("insight"), "crypto_laws": cryptolaws.dump(now)},
                                                             ensure_ascii=False, indent=1), encoding="utf-8")
        print("결과 풀이를 기다리는 발표", len(L), "건:", ", ".join(f"{I[r['id']]['name']}({r['p']})" for r in L) or "없음")
    else:
        d = collect(now)
        (D / "events.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("저장 docs/events.json", d["phase"]["name"], [f"{r['name']}={r['v']}({r['st']})" for r in d["phase"]["rows"]])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
