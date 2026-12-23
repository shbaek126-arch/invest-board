"""🗓️ 지표해석(이벤트 일정) (2026-12-23 사용자 요청) — 무엇이 언제 발표되고, 나오면 어떻게 읽나

  python3 collector/events.py --build   발표 일정표 docs/data/event_calendar.json 만들기 (아래 SCHED 를 고친 뒤. main 에 커밋)
  python3 collector/events.py           최근 값·지금 국면 docs/events.json 만들기 (indicators.yml, data 브랜치, AI 없음)
  python3 collector/events.py --dump F  결과 풀이가 아직 없는 발표와 쓰는 법 (보이토스가 docs/data/event_ai.json 에 덧붙일 때)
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
PFEI = "https://www.whitehouse.gov/wp-content/uploads/2026/10/FY2027-PFEI.pdf"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
SBS = "https://biz.sbs.co.kr/amp/article/20000343023"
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
KR_OFF = set(_md("1.1 2.8 2.9 3.1 5.3 5.5 5.13 7.19 8.16 9.14 9.15 9.16 10.4 10.11 12.27 12.31"))

# (지표 id, 날짜들, 어느 달 분, 현지 시각, 시간대, 근거, 주소)
SCHED = [
    ("fomc", _md("1.27 3.17 4.28 6.9 7.28 9.15 10.27 11.17"), ["2027년 1월", "2027년 3월 · 점도표", "2027년 4월", "2027년 6월 · 점도표", "2027년 7월", "2027년 9월 · 점도표", "2027년 10월", "2027년 11월 · 점도표"], "14:00", ET, "official", FED),
    ("us_jobs", _md("1.8 2.5 3.5 4.2 5.7 6.4 7.2 8.6 9.3 10.8 11.5 12.3"), M12, "08:30", ET, "official", BLS),
    ("us_cpi", _md("1.13 2.11 3.10 4.13 5.12 6.10 7.14 8.11 9.14 10.14 11.10 12.10"), M12, "08:30", ET, "official", BLS),
    ("us_ppi", _md("1.14 2.12 3.12 4.14 5.13 6.11 7.15 8.10 9.10 10.15 11.12 12.15"), M12, "08:30", ET, "official", BLS),
    ("us_jolts", _md("1.5 2.2 3.9 3.30 5.4 6.2 6.29 8.3 8.31 10.5 11.2 12.1"), M11, "10:00", ET, "official", BLS),
    ("us_pce", _md("2026.12.23 1.28 2.25 3.31 4.29 5.27 6.25 7.29 8.25 9.30 10.28 11.24 12.22"), M11[:1] + M12, "08:30", ET, "official", BEA),
    ("us_gdp", _md("1.28 2.25 3.31 4.29 5.27 6.25 7.29 8.25 9.30 10.28 11.24 12.22"), QGDP, "08:30", ET, "official", BEA),
    ("us_retail", _md("1.15 2.17 3.16 4.16 5.14 6.16 7.16 8.16 9.16 10.15 11.16 12.15"), M12, "08:30", ET, "official", PFEI),
    ("us_umich", _md("1.8 2.12 3.12 4.9 5.7 6.11 7.16 8.13 9.10 10.8 11.5 12.3"), [f"2027년 {m}월 예비치" for m in range(1, 13)], "10:00", ET, "official",
     "https://data.sca.isr.umich.edu/fetchdoc.php?docid=81621"),
    ("ism_mfg", _md("1.5"), M12[:1], "10:00", ET, "official", "https://www.ismworld.org/supply-management-news-and-reports/reports/ism-pmi-reports/pmi/november/"),
    ("ism_mfg", _md("2.1 3.1 4.1 5.3 6.1 7.1 8.2 9.1 10.1 11.1 12.1"), M12[1:], "10:00", ET, "rule", "https://planttopipeline.com/manufacturing-indicators-2027-release-calendar/"),
    ("us_opex", _md("3.19 6.17 9.17 12.17"), ["3월물", "6월물", "9월물", "12월물"], None, ET, "media", "https://www.cmelitegroup.com/knowledge-hub/options-expiration-calendar/"),
    ("bok", _md("1.14 2.25 4.9 5.27 7.15 8.26 10.15 11.25"), [f"2027년 {m}월" for m in (1, 2, 4, 5, 7, 8, 10, 11)], None, KST, "media", SBS),
    ("kr_cpi", _md("2026.12.31"), M12[:1], "08:00", KST, "official", MODS),
    ("kr_ip", _md("2026.12.30"), M11[:1], "08:00", KST, "official", MODS),
    ("kr_gdp", _md("1.21"), ["2026년 4분기 속보치"], "08:00", KST, "media", "https://newerakorea.com/news/2026/12/bok-6afc01da22ac042f"),
    ("kr_csi", _md("1.26"), ["2027년 1월"], "06:00", KST, "media", "https://newerakorea.com/news/2026/12/bok-6afc01da22ac042f"),
    ("ecb", _md("2.4 3.18 4.29 6.10 7.22 9.9 10.28 12.16"), [f"2027년 {m}월" for m in (2, 3, 4, 6, 7, 9, 10, 12)], "14:15", CET, "official", "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"),
    ("boj", _md("1.22 3.18 4.28 6.11 7.22 9.22 10.29 12.17"), [f"2027년 {m}월" for m in (1, 3, 4, 6, 7, 9, 10, 12)], None, KST, "official", "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"),
    ("cn_gdp", _md("1.18"), ["2026년 4분기"], "11:00", KST, "media", "https://www.financecalendar.com/china-gdp/"),
    ("cn_gdp", _md("4.16 7.15"), ["2027년 1분기", "2027년 2분기"], "11:00", KST, "rule", "https://www.financecalendar.com/china-gdp/"),
    ("msci", _md("2.9 5.10 8.12 11.11"), ["2월 발표", "5월 발표", "8월 발표", "11월 발표"], None, CET, "official", "https://www.msci.com/eqb/pressreleases/archive/ir_dates.pdf"),
    ("samsung", _md("1.8"), ["2026년 4분기 잠정치"], "09:00", KST, "rule", "https://www.knowingasset.com/app/calendar/13581"),
    ("genius", _md("1.18"), None, None, KST, "media", "https://financefeeds.com/genius-act-takes-effect-january-18-with-one-month-remaining-and-key-final-rules-still-pending/"),
]
# 날짜가 아직 안 나와 달까지만 아는 것: (id, [(달, 붙임말)], 근거 주소)
MONTHS = [
    ("kr_cpi", [(m, f"{p}분 · 달 첫 주 무렵") for m, p in zip(range(2, 13), M12[1:])], MODS),
    ("kr_ip", [(m, f"{p}분 · 달 끝 무렵") for m, p in zip(range(1, 13), M12)], MODS),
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
        x = d - timedelta(days=1) if (d.month, d.day) == (11, 25) else d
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
CHECKED = "2026-12-23T21:45:00+09:00"   # SCHED 의 주소를 마지막으로 열어 확인한 때. 일정을 고치면 함께 바꿔요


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
    return sorted(R, key=lambda r: (r["d"] if len(r["d"]) > 7 else r["d"] + "-99", r["tm"] or "99", r["id"]))


def build():
    return {"checked": CHECKED, "until": max(r["d"] for r in calendar_rows() if r["prec"] == "day"), "items": calendar_rows()}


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


def phase(ind, hist, series, now):
    V, rows = _vals(ind, hist, series, now), []
    for i, (layer, name, w, a, unit, why) in enumerate(RULES):
        x = V.get(i)
        old = bool(x) and now - datetime.fromisoformat(str(x[2])[:10] + "T00:00:00+09:00") > timedelta(hours=x[4])
        if not x or old:
            rows.append({"layer": layer, "name": name, "v": None, "unit": unit, "w": w, "a": a, "st": "미확인", "why": why, "note": "오래된 값이라 뺐어요" if old else "이번에 못 받았어요", "resolved": False,
                         "as_of_timestamp": (x[2][:10] + "T00:00:00+09:00") if x else now.isoformat(timespec="seconds"), "max_age_hours": x[4] if x else 120, "source_tier": "PENDING_SOURCE", "source_url": x[3] if x else None})
            continue
        v, note, at, url, age = x
        hit = (lambda t: v > t) if w == 0 else (lambda t: v >= t)
        rows.append({"layer": layer, "name": name, "v": v, "vt": f"{v:,g}{unit}" if v >= 0 else NEG.get(i, f"{v:,g}{unit}"), "unit": unit, "w": w, "a": a, "st": "경고" if v >= a else "살핌" if hit(w) else "정상", "why": why, "note": note, "resolved": True,
                     "as_of_timestamp": at[:10] + "T00:00:00+09:00", "max_age_hours": age, "source_tier": "aggregator_api", "source_url": url})
    rows.sort(key=lambda r: list(LAYERS).index(r["layer"]))
    k, n = decide(rows)
    name, tone, text = STATES[k]
    return {"state": k, "name": name, "tone": tone, "text": text, "n": n, "rows": rows}


def collect(now=None):
    now = now or datetime.now(KST)
    ind, hist = load(D / "indicators.json"), load(ROOT / "data" / "indicators_hist.json")
    prev = load(D / "events.json")
    S = fetch(prev, now)
    C = {c["id"]: c for c in ind.get("cards") or [] if not c.get("missing")}
    link = {k: [{"cid": i, "name": C[i]["name"], "vtxt": C[i]["vtxt"], "date": C[i]["date"], "ser": C[i]["ser"][-13:], "as_of_timestamp": C[i]["as_of_timestamp"], "max_age_hours": C[i]["max_age_hours"],
                 "source_tier": C[i]["source_tier"], "source_url": C[i]["source_url"]} for i in v if i in C] for k, v in FROM_IND.items()}
    ph = phase(ind, hist, S, now)
    # 국면이 바뀐 날만 덧붙여요. 앞 줄은 고치지 않아요
    H = list(prev.get("history") or [])
    if ph["state"] != "hold" and (not H or H[-1]["state"] != ph["state"]):
        H.append({"t": now.isoformat(timespec="seconds"), "state": ph["state"], "name": ph["name"]})
    return {"updated": now.isoformat(timespec="seconds"), "phase": ph, "layers": {k: {"name": a, "ask": b} for k, (a, b) in LAYERS.items()}, "history": H[-60:], "series": S, "linked": link}


# ---------------------------------------------------------------- 점검
IMPACT = ("영향 작음", "단기 변동", "추세 확인 필요", "추세 변화 신호", "위기 점검")
READ_NEED = ("id", "event", "period", "released", "actual", "prev", "read", "impact", "why", "next", "sources", "written")


def _texts(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            if k not in ("sources", "source_url", "url"):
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
        for f in ("name", "nick", "mkt", "imp", "freq", "what", "why", "look", "cases", "short", "long", "crisis", "act", "trap", "good", "bad", "next"):
            if not g.get(f):
                P.append(f"{i}: {f} 칸이 비었어요")
        if len(g.get("look") or []) < 3 or len(g.get("act") or []) < 3 or len(g.get("cases") or []) < 2:
            P.append(f"{i}: 확인 순서 3개, 대응 점검 3개, 경우 2개 이상이 필요해요")
        for c in g.get("cases") or []:
            if not all(c.get(k) for k in ("when", "mean", "first", "after")):
                P.append(f"{i}: 경우마다 when·mean·first·after 가 있어야 해요")
        P += [f"{i}: 이어 볼 지표 {n} 가 없어요" for n in g.get("next") or [] if n not in I]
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
    for h in guide.get("history") or []:
        if not h.get("source_url") or not h.get("lesson"):
            P.append(f"과거 사례 {h.get('name')}: 출처·배울 점 확인")
    old = (prev_ai or {}).get("readings") or []
    if (ai.get("readings") or [])[:len(old)] != old:
        P.append("지난 결과 풀이를 고치거나 지웠어요(뒤에만 더해요)")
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
4. why 에는 까닭, next 에는 다음에 볼 발표와 그때 확인할 숫자를 적어요. 사고팔라는 말은 쓰지 않아요.
5. docs/data/event_ai.json 의 readings 뒤에만 더하고(앞 줄은 그대로), 큰 흐름이 달라졌으면 insight 를 새로 쓰고 updated 를 고쳐요. 끝나면 --check."""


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
    elif "--check" in a:
        P = check(guide, cal, ai, head("docs/data/event_ai.json"))
        print("\n".join("✗ " + p for p in P) if P else f"지표해석 문제 없음 (읽는 법 {len(guide['items'])}개, 일정 {len(cal['items'])}건, 결과 풀이 {len(ai['readings'])}건)")
        return 1 if P else 0
    elif "--dump" in a:
        L = due(cal, ai, guide, now)
        I = {g["id"]: g for g in guide["items"]}
        ev = load(D / "events.json")
        Path(a[a.index("--dump") + 1]).write_text(json.dumps({"how": HOW, "todo": [dict(r, guide=I[r["id"]]) for r in L], "phase": ev.get("phase"), "series": ev.get("series"), "last": (ai.get("readings") or [])[-6:], "insight": ai.get("insight")},
                                                             ensure_ascii=False, indent=1), encoding="utf-8")
        print("결과 풀이를 기다리는 발표", len(L), "건:", ", ".join(f"{I[r['id']]['name']}({r['p']})" for r in L) or "없음")
    else:
        d = collect(now)
        (D / "events.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("저장 docs/events.json", d["phase"]["name"], [f"{r['name']}={r['v']}({r['st']})" for r in d["phase"]["rows"]])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
