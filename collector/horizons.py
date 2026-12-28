"""📈 지표로 보는 인사이트: 발표 하나가 아니라 주간·월간·분기·6개월·1년 동안 쌓인 방향을 한 번에 보기 (2026-12-23 사용자 요청, AI 없음)

indicators.json·indicators_hist.json(날마다 쌓은 값), events.json(FRED 월간 값), trade.json(수출 금액)을 기간의 처음과 지금으로 견줘
docs/horizons.json(data 브랜치)에 적어요. 표본이 모자라거나 아직 잇지 못한 값(기업어음 금리·취업자 수)은 채우지 않고 보류로 세요.
국내 회사채·단기 금리와 실업률은 여기서 네이버 증권에서 받아 horizons.json 의 kr 에 쌓아요(2026-12-28). 못 받으면 지난 값과 지난 날짜를 그대로 둬요.

  python3 collector/horizons.py           계산해서 docs/horizons.json 저장
  python3 collector/horizons.py --check   저장된 파일의 형식 확인
"""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import events as E  # noqa: E402

D, KST, load = E.D, E.KST, E.load
OUT = D / "horizons.json"
# 기간: (이름, 날 수, 달 수, 주 수, 변화 폭 기준 배수). 달마다 나오는 지표는 한 주 안에 새 값이 없어 주간에서 빼요
HZ = {"1W": ("주간", 7, 0, 1, 0.5), "1M": ("월간", 30, 1, 4, 1), "3M": ("분기", 91, 3, 13, 1.7), "6M": ("6개월", 182, 6, 26, 2.4), "1Y": ("1년", 365, 12, 52, 3.5)}
LAYER = {"price": ("주가·변동성", "주가, 환율이 얼마나 흔들렸는지", 3), "real": ("실물·수출", "일자리와 수출이 버티는지", 2), "credit": ("신용", "돈 빌리기가 어려워지는지", 2)}   # 이름, 무엇, 판독에 필요한 최소 지표 수
# (id, 층, 이름, 셈법, 한 달에 이만큼 움직이면 '변화', 단위, 나쁜 방향, 읽는 법 id)
ITEMS = [
    ("sp500", "price", "S&P 500", "pct", 4, "%", -1, None), ("kospi", "price", "코스피", "pct", 5, "%", -1, None),
    ("vix", "price", "공포지수(VIX)", "diff", 5, "", 1, None), ("usdkrw", "price", "원/달러 환율", "pct", 2, "%", 1, "bok"), ("usdjpy", "price", "달러/엔 환율", "pct", 3, "%", -1, "boj"),
    ("unrate", "real", "미국 실업률", "diff", 0.2, "%p", 1, "us_jobs"), ("claims", "real", "미국 새 실업수당 신청", "pct", 8, "%", 1, "us_claims"),
    ("jobs", "real", "미국 일자리", "mean", 50, "천 명", -1, "us_jobs"), ("export", "real", "한국 수출 합계", "sum", 5, "%", -1, "kr_export"),
    ("kr_unrate", "real", "한국 실업률", "diff", 0.2, "%p", 1, None),
    ("hy", "credit", "하이일드 스프레드", "diff", 0.4, "%p", 1, None),
    ("kr_aa", "credit", "국내 회사채 금리 차이", "diff", 0.1, "%p", 1, None), ("kr_short", "credit", "국내 짧은 돈 금리 차이", "diff", 0.2, "%p", 1, None),
]
MONTHLY = ("unrate", "kr_unrate", "cpi", "jobs", "export")   # 달마다 나오는 숫자. 주간에서는 견주지 않고 최근 값만 보여요
MIN_SER = 6      # 달마다 나오는 숫자의 흐름 그래프는 기간이 짧아도 여섯 달을 그려요
# 값을 적는 법: (소수 자리, 단위)
FMT = {"sp500": (0, ""), "kospi": (0, ""), "vix": (1, ""), "usdkrw": (0, "원"), "usdjpy": (1, "엔"), "unrate": (1, "%"), "kr_unrate": (1, "%"), "claims": (0, "명"), "hy": (2, "%p"), "kr_aa": (2, "%p"), "kr_short": (2, "%p")}
# 지표마다: 무엇인지, 방향마다 이렇게 읽어요. 상태와 확인할 점만 적어요
READ = {
    "sp500": ("미국 큰 회사 500곳의 주가", {"worse": "미국 주가가 크게 내렸어요. 신용까지 함께 나빠지는지가 갈림길이에요.", "better": "미국 주가가 크게 올랐어요. 실적이 뒤따르는지 확인해요.", "flat": "오르내림이 평소 폭 안이에요. 방향을 말하기는 일러요."}),
    "kospi": ("국내 대표 주가지수", {"worse": "국내 주가가 크게 내렸어요. 수출과 신용이 버티는지 아래 표와 견줘 봐요.", "better": "국내 주가가 크게 올랐어요. 수출과 실적이 뒷받침하는지 봐요.", "flat": "오르내림이 평소 폭 안이에요. 방향을 말하기는 일러요."}),
    "vix": ("높을수록 시장이 불안", {"worse": "불안이 커졌어요. 하루 급등인지 몇 주 이어지는지 나눠 봐요.", "better": "불안이 가라앉았어요. 너무 낮으면 작은 소식에도 다시 뛸 수 있어요.", "flat": "처음과 비슷해요. 그 사이에 튄 적이 있는지는 흐름 그래프에서 봐요."}),
    "usdkrw": ("오르면 원화가 약해진 것", {"worse": "원화가 약해졌어요. 수입 물가와 외국인 매도에 부담이 될 수 있어요.", "better": "원화가 강해졌어요. 외국인 자금에는 편하지만 수출 기업의 환율 이익은 줄어요.", "flat": "환율이 평소 폭 안에서 움직였어요."}),
    "usdjpy": ("내리면 엔화가 강해진 것", {"worse": "엔화가 빠르게 강해졌어요. 엔화를 빌려 산 자산이 팔릴 수 있어요.", "better": "엔화가 약해졌어요.", "flat": "엔화가 급하게 강해지지 않았어요. 빌린 엔화가 한꺼번에 돌아가는 신호는 없어요."}),
    "unrate": ("일자리를 못 구한 사람의 비율", {"worse": "실업률이 올랐어요. 소비가 줄고 경기가 식는 신호일 수 있어요.", "better": "실업률이 내렸어요. 일자리 수도 함께 늘었는지 확인해요.", "flat": "실업률이 거의 그대로예요. 일자리는 아직 버티고 있어요."}),
    "claims": ("한 주 동안 새로 신청한 사람", {"worse": "해고가 늘고 있어요. 실업률보다 먼저 움직이는 숫자예요.", "better": "새로 일자리를 잃은 사람이 줄었어요.", "flat": "해고가 눈에 띄게 늘지 않았어요."}),
    "jobs": ("달마다 늘거나 준 일자리의 평균", {"worse": "일자리가 줄었어요. 한 달인지 여러 달째인지 흐름을 봐요.", "better": "일자리가 꾸준히 늘었어요.", "flat": "늘기는 했지만 속도가 느려요. 줄기 시작하는지 다음 발표를 봐요."}),
    "export": ("1년 전 같은 달들과 견준 금액", {"worse": "수출이 1년 전보다 줄었어요. 기업 이익에도 부담이 될 수 있어요.", "better": "수출이 1년 전보다 늘었어요. 반도체를 빼도 늘었는지 함께 봐요.", "flat": "수출이 1년 전과 비슷해요."}),
    "kr_unrate": ("계절 영향을 뺀 국내 실업률", {"worse": "국내 실업률이 올랐어요. 내수와 소비가 함께 약해지는지 봐요.", "better": "국내 실업률이 내렸어요. 취업자 수도 늘었는지는 따로 확인해야 해요.", "flat": "국내 실업률이 거의 그대로예요."}),
    "hy": ("약한 미국 회사가 더 내는 이자", {"worse": "약한 회사가 돈을 빌리기 어려워졌어요. 주가보다 먼저 움직일 때가 있어요.", "better": "돈줄 걱정이 풀렸어요. 주가 반등을 신용이 뒷받침해요.", "flat": "돈줄이 처음과 비슷해요. 주가가 흔들려도 신용으로 번지지는 않았어요."}),
    "kr_aa": ("AA- 회사채 3년에서 국고채 3년을 뺀 값", {"worse": "국내 회사가 나라보다 이자를 더 얹어 줘야 해요. 투자자가 회사 빚을 꺼린다는 뜻이에요.", "better": "국내 회사가 돈을 빌리기 편해졌어요.", "flat": "국내 회사채는 조용해요. 주가가 내려도 돈줄은 막히지 않았어요."}),
    "kr_short": ("CD 91일에서 하루짜리 콜금리를 뺀 값", {"worse": "석 달짜리 돈이 비싸졌어요. 돈이 마른 것인지 금리 인상을 미리 반영한 것인지 나눠 봐요.", "better": "짧은 돈을 구하기 편해졌어요.", "flat": "짧은 돈은 평소처럼 돌고 있어요."}),
}
# 묶음마다: 이렇게 되면(when) → 이렇게 돼요(then) → 이어서 확인할 것(look), 판단에 쓰는 법(judge).
# 경우는 서로 겹치지 않고, 지금 어느 경우인지는 case_of 가 위 표의 방향으로만 골라요(AI 없음). 경우를 바꾸면 case_of 도 함께 바꿔요
HOW = {
    "price": {"flow": [
        {"id": "spread", "when": "주가가 크게 밀리고, 실물이나 신용도 나빠지면", "then": "시장 안의 흔들림을 넘어 경기나 돈줄 문제로 번지는 모양이에요. 하락이 길어질 수 있어요.", "look": "실물과 신용 표에서 나빠진 지표가 다음 발표에도 나빠지는지 봐요."},
        {"id": "won", "when": "주가가 크게 밀리고 원화도 약해지지만, 실물과 신용은 버티면", "then": "외국인 돈이 빠져나가는 모습일 수 있어요. 국내 주가의 부담이 더 커져요.", "look": "기관·수급 화면에서 외국인 순매도가 이어지는지 봐요."},
        {"id": "only", "when": "주가만 크게 밀리고, 원화와 실물과 신용은 버티면", "then": "시장 안의 흔들림으로 끝날 때가 많아요. 회복도 빠른 편이에요.", "look": "하이일드 스프레드가 뒤늦게 벌어지지 않는지 봐요."},
        {"id": "early", "when": "주가는 버티는데, 공포지수나 환율이 나빠지면", "then": "주가보다 불안이 먼저 커진 모양이에요. 주가가 뒤따라 흔들릴 수 있어요.", "look": "공포지수가 며칠 만에 가라앉는지, 몇 주 이어지는지 나눠 봐요."},
        {"id": "calm", "when": "주가와 공포지수와 환율이 모두 버티면", "then": "시장이 편안한 상태예요. 다만 편안할 때는 작은 소식에도 크게 놀랄 수 있어요.", "look": "수출과 기업 실적이 주가를 뒷받침하는지 봐요."}],
        "judge": "이 묶음만으로 결론을 내지 않아요. 실물이나 신용까지 함께 나빠지는 것이 확인되면 그때 생각을 바꿔요."},
    "real": {"flow": [
        {"id": "both", "when": "일자리가 나빠지고, 수출도 줄면", "then": "경기가 실제로 식는 흐름이에요. 기업 이익이 줄어 주가 하락이 길어질 수 있어요.", "look": "실업수당 신청이 계속 느는지, 실업률이 뒤따라 오르는지 봐요."},
        {"id": "jobs", "when": "일자리는 나빠지는데, 수출은 버티면", "then": "몇몇 업종만 좋은 상태일 수 있어요. 소비와 내수가 먼저 약해질 수 있어요.", "look": "반도체를 뺀 수출도 늘고 있는지 봐요."},
        {"id": "export", "when": "수출은 주는데, 일자리는 버티면", "then": "수출 기업의 이익이 먼저 줄어드는 모양이에요. 일자리는 보통 더 늦게 움직여요.", "look": "다음 달 수출도 줄어드는지, 조업일수가 적어서 준 것인지 봐요."},
        {"id": "calm", "when": "일자리와 수출이 모두 버티면", "then": "경기가 받쳐 주는 상태예요. 이때의 주가 하락은 경기 침체보다 다른 이유일 때가 많아요.", "look": "실업수당 신청이 늘기 시작하는지 봐요. 실업률보다 먼저 움직여요."}],
        "judge": "한 달 숫자보다 석 달 방향을 봐요. 수출이 버티는 동안의 주가 하락과 수출이 꺾인 뒤의 하락은 무게가 달라요."},
    "credit": {"flow": [
        {"id": "both", "when": "미국과 국내의 금리 차이가 함께 벌어지면", "then": "돈줄이 전체로 조여지는 모양이에요. 빚이 많은 회사부터 힘들어져요.", "look": "관심 회사가 1년 안에 갚을 빚과 가진 돈을 견줘 봐요."},
        {"id": "us", "when": "미국만 벌어지고, 국내는 조용하면", "then": "아직 미국 쪽 사정일 수 있어요. 국내에는 몇 주 늦게 번질 수도 있어요.", "look": "국내 회사채 금리 차이가 뒤따라 벌어지는지 몇 주 더 봐요."},
        {"id": "kr", "when": "국내만 벌어지고, 미국은 조용하면", "then": "국내만의 이유가 있을 수 있어요. 국내 회사가 돈을 빌리기 어려워져요.", "look": "회사채와 짧은 돈 가운데 어느 쪽이 벌어졌는지, 국내 금리 인상 때문인지 나눠 봐요."},
        {"id": "calm", "when": "미국과 국내가 모두 조용하거나 좁혀지면", "then": "회사들이 돈을 빌리는 데 큰 어려움이 없어요. 주가가 흔들려도 회복할 힘이 남아 있어요.", "look": "하이일드 스프레드가 다시 벌어지기 시작하는지 봐요."}],
        "judge": "신용은 주가보다 먼저 움직일 때가 있어요. 벌어진 금리 차이가 다시 좁혀지는 것이 확인되면 이 걱정은 덜어 내요."},
}
NV = "https://m.stock.naver.com/marketindex/domesticInterest/"
KR_SRC = {"kr_aa": (NV + "KFIA103009", 240), "kr_short": (NV + "KFIA114000", 240), "kr_unrate": ("https://api.stock.naver.com/economic/indicator/KRUNR=ECIX", 1900)}   # 주소, 오래된 값으로 보는 시간(연휴가 길어도 버티게)
SCOPE = "미국과 국내 지표를 함께 봐요. 국내는 주가, 환율, 수출, 실업률, 회사채 금리를 보고, 취업자 수와 기업어음 금리는 아직 들어 있지 않아요."
# 배경. 판정에 넣지 않아요: (지표, 이름, 오르면, 내리면). 0.1%p 아래로 움직였으면 '거의 그대로'로 적어요
BACK = [("us10y", "미국 10년 금리", "돈을 빌리는 값이 비싸졌어요. 먼 앞날의 이익을 기대하는 성장주에 부담이에요.", "돈을 빌리는 값이 싸졌어요. 성장주의 부담은 줄지만, 경기 걱정 때문에 내린 것인지도 봐요."),
        ("kr3y", "한국 3년 금리", "국내 대출과 회사채 금리도 오르기 쉬워요. 빚이 많은 회사에 부담이에요.", "국내 대출과 회사채 금리도 내리기 쉬워요. 기준금리를 내릴 것이라는 기대가 들어 있을 수 있어요."),
        ("cpi", "미국 소비자물가 상승률", "물가가 더 빨리 올랐어요. 연준이 금리를 내리기 어려워져요.", "물가가 천천히 올랐어요. 연준이 금리를 내릴 여유가 생겨요.")]
BACK_FLAT = 0.1
PLAN = {"kr_credit": "credit", "kr_jobs": "real"}   # 자료를 이으면 이 층에 들어올 '준비 중' 지표
STATE = {"worse": "나빠짐", "better": "나아짐", "flat": "큰 변화 없음", "mixed": "고점에서 크게 밀림", "none": "새 발표 없음", "na": "미확인"}
TAG = {"worse": "나빠지는 쪽", "better": "나아지는 쪽", "mixed": "엇갈림", "flat": "큰 변화 없음", "short": "표본 부족"}
CAP = 1.7        # 실업률·신용·공포지수처럼 천천히 움직이는 값은 기간이 길어도 기준 폭을 이 배수까지만 키워요
ONE = {"usdjpy"}  # 한쪽(엔화 강세)만 위험 신호라 반대로 움직여도 '나아짐'으로 세지 않아요
PEAK = 20        # 처음보다 올랐어도 기간 안 고점에서 20% 넘게 내려와 있으면 따로 알려요(약세장이라고 흔히 부르는 폭)
SLACK = 7        # 풀이 기록이 기간의 시작보다 이만큼 늦게 시작한 것까지는 채운 것으로 봐요
SEEN = ("worse", "better", "flat", "mixed")   # 견줄 수 있었던 지표
SHORT = "누적 표본 부족(보류 {n}건 포함)"
NOTE = "기간의 처음과 지금을 견준 값이에요. 변화로 보는 폭은 보드가 정한 선이고, 기간이 길수록 크게 잡아요. 앞날을 맞히는 숫자가 아니라 지금까지 쌓인 방향이에요. 수출 합계는 금액으로 셈해서 발표된 증가율과 조금 다를 수 있어요."


def fetch_kr(prev, now):
    """국내 회사채·단기 금리 차이와 실업률 -> {id: {ser, as_of_timestamp, ...}}. 못 받은 것은 지난 값과 지난 날짜 그대로(held)"""
    import indicators as N  # noqa: PLC0415
    got = {}
    try:
        aa, gov, cd, call = (dict(N.naver_prices(c, k, 8)) for c, k in (("domesticInterest", "KFIA103009"), ("bond", "KR3YT=RR"), ("domesticInterest", "KFIA114000"), ("domesticInterest", "KRCALLBOKK")))
        for i, a, b in (("kr_aa", aa, gov), ("kr_short", cd, call)):
            got[i] = [[d, round(a[d] - b[d], 3)] for d in sorted(set(a) & set(b))]
    except Exception as e:  # noqa: BLE001
        print("  국내 금리를 못 받았어요:", type(e).__name__)
    try:
        got["kr_unrate"] = unrate_rows(N.get(KR_SRC["kr_unrate"][0]).json())
    except Exception as e:  # noqa: BLE001
        print("  국내 실업률을 못 받았어요:", type(e).__name__)
    return kr_pack(got, prev, now)


def unrate_rows(j):
    """아직 발표하지 않은 달은 0 으로 와서 빼요"""
    return sorted([f"{x['periodDate'][:4]}-{x['periodDate'][4:6]}-01", x["actualValue"]] for x in j.get("calendars") or [] if x.get("isRelease") and x.get("actualValue"))


def kr_pack(got, prev, now):
    out = {}
    for i, (url, age) in KR_SRC.items():
        old = (prev or {}).get(i) or {}
        ser = got.get(i) or []
        if len(ser) < 2 or old.get("ser") and ser[-1][0] < old["ser"][-1][0]:   # 못 받았거나 앞선 날짜로 되돌아감
            if old:
                out[i] = dict(old, held=True)
            continue
        ser = sorted({**dict(old.get("ser") or []), **dict(ser)}.items())[-420:]
        out[i] = {"ser": [list(r) for r in ser], "held": False, "as_of_timestamp": ser[-1][0] + "T00:00:00+09:00", "max_age_hours": age, "source_tier": "aggregator_api", "source_url": url}
    return out


def num(cid, v):
    d, u = FMT[cid]
    return f"{v:,.{d}f}{u}"


def people(v):
    """천 명 단위를 말하는 그대로: 47 -> +4만 7천 명"""
    n = round(v)
    m, t = divmod(abs(n), 10)
    return ("+" if n > 0 else "-" if n else "") + (" ".join(x for x in (f"{m:,}만" if m else "", f"{t}천" if t else "") if x) or "0") + (" 명" if n else "명")


def pick(rows, n=32):
    """흐름 그래프에 쓸 점. 처음·끝과 가장 높고 낮은 날은 꼭 남겨요"""
    if len(rows) <= n:
        return [[d, x] for d, x in rows]
    v = [x for _, x in rows]
    keep = {round(i * (len(rows) - 1) / (n - 1)) for i in range(n)} | {v.index(max(v)), v.index(min(v))}
    return [[rows[i][0], rows[i][1]] for i in sorted(keep)]


def back(ym, n):
    y, m = divmod(int(ym[:4]) * 12 + int(ym[5:7]) - 1 - n, 12)
    return f"{y}-{m + 1:02d}"


def rows_of(hist, k):
    v = hist.get(k)
    v = sorted(v.items()) if isinstance(v, dict) else v or []
    return [(r[0], r[1]) for r in v if isinstance(r, (list, tuple)) and len(r) > 1 and isinstance(r[1], (int, float))]


def span(rows, h, cid):
    """기간의 처음 값과 그 뒤의 값들. 처음 값이 없으면 None"""
    _, days, months, weeks, _ = HZ[h]
    last = date.fromisoformat(rows[-1][0])
    if cid in MONTHLY:
        m = {d[:7]: (d, x) for d, x in rows}
        s = m.get(back(rows[-1][0][:7], months))
    else:
        t = last - timedelta(days=7 * weeks if cid == "claims" else days)
        c = [r for r in rows if r[0] <= t.isoformat()]
        s = c[-1] if c and (t - date.fromisoformat(c[-1][0])).days <= 10 else None
    return (s, [r for r in rows if r[0] >= s[0]]) if s else None


def exports(trade, n, name=None):
    """최근 n달 수출 합계를 1년 전 같은 달들과 견줌(%). 한 달이라도 비면 None"""
    M = {m["ym"]: m.get("exp") for m in trade.get("months") or []}
    if name:
        S = {r[0]: r[1] for r in next((x["ser"] for x in trade.get("items") or [] if x["name"] == name), [])}
        M = {k: v - S[k] if v and S.get(k) else None for k, v in M.items()}
    have = [k for k, v in M.items() if v]
    if not have:
        return None
    a = max(have)
    A, B = ([M.get(back(a, i + o)) for i in range(n)] for o in (0, 12))
    if not all(A + B):
        return None
    ser = [[back(a, i) + "-01", round((M[back(a, i)] / M[back(a, i + 12)] - 1) * 100, 1)] for i in range(max(n, MIN_SER))[::-1] if M.get(back(a, i)) and M.get(back(a, i + 12))]
    return round((sum(A) / sum(B) - 1) * 100, 1), back(a, n - 1), a, sum(B), sum(A), ser


def rule(cid, how, th, k, unit):
    """'변화'로 보는 기준 한 줄"""
    if how == "mean":
        return f"0명 아래면 나빠짐, {people(th)[1:]}부터 나아짐"
    if how == "sum":
        return f"0% 아래면 나빠짐, {th}%부터 나아짐"
    t = f"{th * k:.2f}".rstrip("0").rstrip(".") + (unit or "포인트")
    return f"{t} 넘게 {'내려야' if cid in ONE else '움직여야'} 변화로 봐요"


def item(spec, h, C, hist, ev, trade, now):
    cid, layer, name, how, th, unit, bad, guide = spec
    _, _, months, _, k = HZ[h]
    c = C.get(cid) or {}
    r = {"id": cid, "name": name, "unit": unit, "guide": guide, "resolved": True, "source_tier": "aggregator_api", "source_url": c.get("source_url"), "max_age_hours": c.get("max_age_hours") or 120,
         "as_of_timestamp": c.get("as_of_timestamp") or now.isoformat(timespec="seconds"), "what": READ[cid][0]}
    dot = lambda d: d.replace("-", ".")  # noqa: E731

    def out(st, why=None):
        if st == "na":
            r.update(resolved=False, source_tier="PENDING_SOURCE")
        if st in SEEN:
            r["read"] = f"처음보다는 올랐지만 기간 안 고점에서 {abs(r['from_high'])}% 내려와 있어요. 회복한 것으로 보기는 일러요." if st == "mixed" else READ[cid][1][st]
        return dict(r, state=st, label=STATE[st], **({"why": why} if why else {}))
    if h == "1W" and cid in MONTHLY:   # 한 주로 견주지 않지만 가장 최근 값과 흐름은 보여요
        m = item(spec, "1M", C, hist, ev, trade, now)
        r.update({k: m[k] for k in ("now_t", "now_at", "ser", "low_t", "high_t", "source_url", "max_age_hours", "as_of_timestamp") if m["resolved"] and k in m})
        return out("none", "달마다 나오는 숫자라 한 주로는 견주지 않아요. 가장 최근 값만 보여 드려요.")
    if how == "mean":
        s = next((x for x in ev.get("series") or [] if x["id"] == "us_jobs" and x["name"] == "늘어난 일자리"), None)
        if s:
            r.update(source_url=s["source_url"], max_age_hours=s["max_age_hours"], as_of_timestamp=s["as_of_timestamp"])
        if not s or s.get("v") is None or s.get("held") or len(s.get("ser") or []) < months:
            return out("na", "이번에 못 받았거나 기간이 모자라요")
        y = s["ser"][-months:]
        v, frm, to, w = round(sum(x[1] for x in y) / months, 1), y[0][0][:7], y[-1][0][:7], (0, th)
        z = s["ser"][-2 * months:-months]
        g = s["ser"][-max(months, MIN_SER):]
        r.update(change=v, text="견줄 값 없음", start_t="기록 없음", start_at=f"앞선 {months}달", start=None, now=None, now_t=people(v), now_at=dot(to) if months == 1 else f"최근 {months}달 평균", ser=[[d, x] for d, x in g], low_t=people(min(x for _, x in g)), high_t=people(max(x for _, x in g)))
        if len(z) == months:
            a = sum(x[1] for x in z) / months
            r.update(start_t=people(a), start_at="앞선 달" if months == 1 else f"앞선 {months}달 평균", text=people(v - a))
        st = "worse" if v < w[0] else "better" if v >= w[1] else "flat"
    elif how == "sum":
        x = exports(trade, months)
        if not x or not c:
            return out("na", "이번에 못 받았거나 기간이 모자라요")
        v, frm, to, a, b, g = x
        r.update(change=v, text=f"{v:+.1f}%", start=None, now=None, start_t=f"{a:,.0f}억 달러", start_at="1년 전 같은 달" if months == 1 else f"1년 전 같은 {months}달", now_t=f"{b:,.0f}억 달러", now_at=dot(to) if months == 1 else f"최근 {months}달 합계",
                 ser=g, low_t=f"{min(x for _, x in g):+.1f}%", high_t=f"{max(x for _, x in g):+.1f}%")
        st = "worse" if v < 0 else "better" if v >= th else "flat"
        if abs(v) >= E.ODD:
            r["flags"] = [E.ODD_TAG]
    else:
        y = rows_of(hist, cid)
        s = span(y, h, cid) if y and c else None
        if not s:
            return out("na", "이 기간의 처음 값이 아직 없어요" if y else "이번에 못 받았어요")
        a, b = s[0][1], y[-1][1]
        v = round((b / a - 1) * 100 if how == "pct" else b - a, 2) + 0.0   # -0.0 을 0 으로
        frm, to = s[0][0], y[-1][0]
        g = y[-max(months + 1, MIN_SER):] if cid in MONTHLY else s[1]
        at = (lambda d: dot(d[:7])) if cid in MONTHLY else dot
        r.update(start_t=num(cid, a), start_at=at(frm), now_t=num(cid, b), now_at=at(to), ser=pick(g), low_t=num(cid, min(x for _, x in g)), high_t=num(cid, max(x for _, x in g)))
        r.update(change=v, text=f"{v:+,.1f}{unit}" if how == "pct" else f"{v:+,.2f}{unit}", start=a, now=b, high=max(x for _, x in s[1]), low=min(x for _, x in s[1]))
        k = k if cid in ("sp500", "kospi", "usdkrw", "usdjpy") else min(k, CAP)
        st = "flat" if abs(v) < th * k or cid in ONE and v * bad < 0 else "worse" if v * bad > 0 else "better"
        if cid in ("sp500", "kospi"):
            r["from_high"] = round((b / r["high"] - 1) * 100, 1)
            if st != "worse" and r["from_high"] <= -PEAK:
                st = "mixed"
        if cid == "kr_unrate" and (frm[5:7] == "12") != (to[5:7] == "12"):
            r["note"] = "국내 실업률은 최근 네 해 모두 12월에 튀었어요. 한 달 더 확인해요."
    r["rule"] = rule(cid, how, th, k, unit)
    r.update({"from": frm, "to": to, "n_obs": months if how in ("mean", "sum") else len(s[1])})
    if now - datetime.fromisoformat(r["as_of_timestamp"]) > timedelta(hours=r["max_age_hours"]):
        return out("na", "오래된 값이라 뺐어요")
    return out(st)


def layer_say(rows, ln, tag):
    """이 묶음을 왜 그렇게 봤는지: 지표 이름까지 적은 한 줄"""
    g = {k: [r["name"].split(" (")[0] for r in rows if r["state"] == k] for k in SEEN}
    P = [f"{w}은 {', '.join(g[k])}" for k, w in (("worse", "나빠진 것"), ("mixed", "고점에서 크게 밀린 것"), ("better", "나아진 것")) if g[k]]
    n = sum(map(len, g.values()))
    if not n:
        return "이 기간에 견줄 수 있는 지표가 아직 없어요."
    return f"견준 지표 {n}개 가운데 " + (", ".join(P) + f"이고, 큰 변화가 없는 것은 {len(g['flat'])}개예요." if P else "크게 움직인 것이 없어요.") + ("" if tag != "short" else " 수가 모자라서 방향은 정하지 않았어요.")


def layer_tag(rows, need):
    ok = [r["state"] for r in rows if r["state"] in SEEN]
    if len(ok) < need:
        return "short"
    w, b = ok.count("worse"), ok.count("better")
    if "mixed" in ok and not (w >= 2 * b and w):
        return "mixed"
    return "flat" if not w and not b else "worse" if w >= 2 * b and w else "better" if b >= 2 * w and b else "mixed"


def case_of(k, I, tags):
    """'이렇게 되면 이렇게 돼요'에서 지금 어느 경우인지. 자료가 모자라면 고르지 않고 이유를 적어요"""
    st = {i: r["state"] for i, r in I.items()}
    bad = lambda *K: any(st[i] in ("worse", "mixed") for i in K)
    lack = lambda *K: [I[i]["name"].split(" (")[0] for i in K if st[i] not in SEEN]

    def hold(names):
        return {"id": None, "why": f"{', '.join(names)}{'을' if (ord(names[-1][-1]) - 44032) % 28 else '를'} 이 기간에 견줄 수 없어서 고르지 않았어요."}

    def hit(i, *K):
        return {"id": i, "why": ", ".join(f"{I[x]['name'].split(' (')[0]} " + (f"고점보다 {I[x]['from_high']:+.1f}%" if st[x] == "mixed" else I[x]["text"]) for x in K if st[x] in SEEN)}
    if k == "credit":
        us, kr = bad("hy"), bad("kr_aa", "kr_short")
        no = lack("hy") + ([] if kr else lack("kr_aa", "kr_short"))
        return hold(no) if no else hit("both" if us and kr else "us" if us else "kr" if kr else "calm", "hy", "kr_aa", "kr_short")
    if k == "real":
        J = ("unrate", "claims", "jobs", "kr_unrate")
        job, ex = bad(*J), bad("export")
        no = ([] if job else lack(*J)) + lack("export")
        return hold(no) if no else hit("both" if job and ex else "jobs" if job else "export" if ex else "calm", *([x for x in J if bad(x)] or ["unrate", "claims"]), "export")
    P, F = ("sp500", "kospi"), ("vix", "usdkrw", "usdjpy")
    if not bad(*P):
        no = lack(*P) + ([] if bad(*F) else lack(*F))
        return hold(no) if no else hit("early" if bad(*F) else "calm", *P, *([x for x in F if bad(x)] or ["vix"]))
    deep = [LAYER[x][0] for x in ("real", "credit") if tags[x] == "worse"]
    down = [x for x in P if bad(x)]
    if deep:
        r = hit("spread", *down)
        return dict(r, why=f"{r['why']}, {'·'.join(deep)} 나빠지는 쪽")
    no = [LAYER[x][0] for x in ("real", "credit") if tags[x] == "short"] + lack("usdkrw")
    return hold(no) if no else hit("won" if bad("usdkrw") else "only", *down, "usdkrw")


def who(I):
    """어느 나라 신용이 약해졌는지"""
    kr, us = any(I[k]["state"] == "worse" for k in ("kr_aa", "kr_short")), I["hy"]["state"] == "worse"
    return "미국·국내 신용" if kr and us else "국내 신용" if kr else "미국 신용"


def direction(t, cr="미국 신용"):
    """세 층의 방향 -> 종합. 주가나 신용의 표본이 모자라면 판독하지 않아요. 실물만 모자라면 나머지로 말하고 배지를 붙여요"""
    p, r, c = t["price"], t["real"], t["credit"]
    if "short" in (p, c):
        return "판독 보류", "m"
    if r == c == "worse":
        return f"실물과 {cr}이 함께 약해짐", "b"
    if c == "worse":
        return f"{cr}이 약해짐", "b"
    if r == "worse":
        return "실물이 약해짐", "b"
    if p == "worse":
        return "주가·변동성만 약해짐", "m"
    if "mixed" in (p, r, c):
        return "엇갈림", "m"
    return ("나아지는 쪽", "g") if "better" in (p, r, c) else ("큰 변화 없음", "g")


def diverge(I, trade, h):
    """서로 어긋나는 것: 제목 · 두 값 · 이런 뜻일 수 있어요(mean) · 이어서 확인할 것(look). 이유는 확정하지 않고 '…일 수 있어요'로만 적어요"""
    out = []
    st = {k: v["state"] for k, v in I.items()}
    tx = {k: v.get("text") for k, v in I.items()}

    def add(a, b, title, mean, look, *more):
        P = [[I[k]["name"].split(" (")[0], tx[k]] for k in (a, b) if k in I] + [list(m) for m in more]
        out.append({"a": a, "b": b, "title": title, "pair": P, "mean": mean, "look": look, "text": f"{title} {', '.join(f'{n} {v}' for n, v in P)}. {look}"})
    for k in ("sp500", "kospi"):
        if st[k] == "mixed":
            add(k, "high", f"{I[k]['name']} 주가가 기간 안 고점에서 크게 밀렸어요.", "처음과 끝만 견주면 중간에 크게 밀린 것이 안 보여요. 회복한 것으로 보기는 일러요.", "고점과의 거리가 다시 좁혀지는지 봐요.", ("고점보다", f"{I[k]['from_high']:+.1f}%"))
    if {st["sp500"], st["kospi"]} == {"worse", "better"}:
        add("sp500", "kospi", "미국과 한국 주가가 반대로 움직였어요.", "한 나라에만 있는 이유가 있을 수 있어요. 환율이나 큰 업종 하나가 지수를 움직였을 수도 있어요.", "원/달러 환율과 외국인 순매매도 같은 때에 바뀌었는지 봐요.")
    if st["export"] == "better" and st["kospi"] == "worse":
        add("export", "kospi", "수출은 늘었는데 코스피는 내렸어요.", "주가가 앞으로 이익이 줄 것을 먼저 걱정하는 것일 수 있어요. 수출 금액이 늘어도 회사 이익은 덜 늘 수 있어요.", "기업 이익 전망이 수출과 주가 가운데 어느 쪽을 따라가는지 봐요.")
    if st["export"] == "worse" and st["kospi"] == "better":
        add("export", "kospi", "수출은 줄었는데 코스피는 올랐어요.", "주가가 앞으로의 회복을 먼저 기대하는 것일 수 있어요. 실적이 안 따라오면 되돌려질 수 있어요.", "다음 수출과 기업 실적이 따라오는지 봐요.")
    x = exports(trade, HZ[h][2], "반도체") if st["export"] in ("worse", "better", "flat") else None
    if x and abs(I["export"]["change"] - x[0]) >= 20:
        up = I["export"]["change"] > x[0]
        add("export", "ex_semi", "반도체를 빼면 수출 모습이 달라요.", "반도체가 전체 숫자를 끌어올리고 있어요. 반도체 경기가 꺾이면 전체가 함께 약해질 수 있어요." if up else "반도체가 전체 숫자를 끌어내리고 있어요. 다른 품목은 더 잘 버티고 있어요.", "수출입 동향 화면에서 반도체 말고도 늘어난 품목이 있는지 봐요.", ("반도체를 뺀 수출(보드가 셈한 값)", f"{x[0]:+.1f}%"))
    if st["hy"] == "worse" and st["sp500"] in ("better", "flat"):
        add("hy", "sp500", "미국 주가는 버티는데 미국 신용은 나빠졌어요.", "돈을 빌려주는 쪽이 주식시장보다 먼저 위험을 느낀 것일 수 있어요. 주가가 뒤따라 흔들릴 때도 있어요.", "하이일드 스프레드가 더 벌어지는지, 다시 좁혀지는지 봐요.")
    if st["hy"] in ("better", "flat") and st["kospi"] == "worse":
        kr = st["kr_aa"]
        if kr == "worse":
            add("hy", "kospi", "국내 주가와 국내 신용만 약해졌어요.", "미국 신용은 조용해서, 국내만의 이유가 있을 수 있어요.", "국내 짧은 돈 금리 차이도 함께 벌어지는지 봐요.", (I["kr_aa"]["name"], tx["kr_aa"]))
        elif kr in SEEN:
            add("hy", "kospi", "코스피는 내렸는데 신용은 조용해요.", "돈줄이 막혀서 내린 것은 아닐 수 있어요. 주식시장 안의 흔들림으로 끝날 때도 많아요.", "미국과 국내의 회사채 금리 차이가 뒤늦게 벌어지는지 봐요.", (I["kr_aa"]["name"], tx["kr_aa"]))
        else:
            add("hy", "kospi", "코스피는 내렸는데 미국 신용은 조용해요.", "국내 회사채 금리는 이번에 확인하지 못해서, 국내 돈줄이 괜찮은지는 아직 말할 수 없어요.", "국내 회사채 금리 차이가 다음 계산에 들어오는지 봐요.")
    if st["hy"] == "worse" and st["kr_aa"] in ("flat", "better"):
        add("hy", "kr_aa", "미국 신용만 나빠지고 국내는 조용해요.", "아직 미국 쪽 사정일 수 있어요. 국내에는 늦게 번질 수도 있어요.", "국내 회사채 금리 차이가 뒤따라 벌어지는지 몇 주 더 봐요.")
    if st["unrate"] == "better" and st["jobs"] == "worse":
        add("unrate", "jobs", "미국 실업률은 내렸는데 일자리는 줄었어요.", "일하려는 사람이 줄어서 실업률이 낮아 보이는 것일 수 있어요.", "고용보고서에서 경제활동참가율도 내렸는지 봐요.")
    return out


def checks(h, cal, guide, now):
    """이 기간의 방향을 바꿀 수 있는 다음 발표. 짧은 기간은 가까운 것만, 긴 기간은 지표마다 하나씩"""
    G, seen, out = {g["id"]: g for g in guide.get("items") or []}, set(), []
    end = (now.date() + timedelta(days={"1W": 7, "1M": 31}.get(h, 92))).isoformat()
    for r in cal.get("items") or []:
        g = G.get(r["id"])
        if not g or r["prec"] != "day" or not now.strftime("%Y-%m-%dT%H:%M") < f"{r['d']}T{r['tm'] or '23:59'}" <= end + "T99" or r["id"] in seen or g["imp"] < (2 if h == "1W" else 3):
            continue
        seen.add(r["id"])
        out.append({"d": r["d"], "tm": r["tm"], "id": r["id"], "name": g["name"], "text": g["look"][0], "guess": r["guess"], "source_url": r["source_url"]})
    return out[:4 if h in ("1W", "1M") else 6]


def build(ind, hist, ev, trade, guide, cal, ai, prev, now, kr=None):
    C = {c["id"]: c for c in ind.get("cards") or [] if not c.get("missing")}
    C.update({k: dict(v, id=k) for k, v in (kr or {}).items()})
    hist = {**hist, **{k: v["ser"] for k, v in (kr or {}).items()}}
    plan = {g["id"]: g for g in guide.get("planned") or []}
    bad, H = E.badges(ai), {}
    first = min((r["released"] for r in ai.get("readings") or []), default=None)
    for h, (nm, days, *_rest) in HZ.items():
        I = {s[0]: item(s, h, C, hist, ev, trade, now) for s in ITEMS}
        lo = (now.date() - timedelta(days=days)).isoformat()
        L, tags = {}, {}
        for k, (ln, ask, need) in LAYER.items():
            rows = [I[s[0]] for s in ITEMS if s[1] == k]
            wait = [{"id": i, "name": plan[i]["name"], "metrics": [m["name"] for m in plan[i]["metrics"]], "label": SHORT.format(n=len(plan[i]["metrics"]))} for i, x in PLAN.items() if x == k and i in plan]
            tags[k] = layer_tag(rows, need)
            L[k] = {"name": ln, "ask": ask, "tag": TAG[tags[k]], "state": tags[k], "included": sum(r["state"] in SEEN for r in rows), "need": need, "items": rows, "planned": wait, "say": layer_say(rows, ln, tags[k])}
        for k in L:
            L[k]["case"] = case_of(k, I, tags)
        reads = [r for r in ai.get("readings") or [] if r["released"] >= lo]
        na = [r["name"] for r in I.values() if r["state"] == "na"]
        wait = [m for x in L.values() for p in x["planned"] for m in p["metrics"]]
        weak = [f"{r['event']} {r['period']}" for r in reads if bad[E.rkey(r)] != E.BADGE[0]]
        n = len(na) + len(wait) + len(weak)
        why = [f"{x['name']} 층에 견줄 수 있는 지표가 {x['included']}개뿐이에요" for x in L.values() if x["state"] == "short"]
        if not first or (date.fromisoformat(first) - date.fromisoformat(lo)).days > SLACK:
            why.append(f"발표 결과 풀이가 {first or '아직 없음'}부터 쌓여서 이 기간을 다 덮지 못해요")
        tag, tone = direction(tags, who(I))
        say = ", ".join(f"{x['name']}은 {x['tag']}" for x in L.values())
        H[h] = {"horizon": h, "name": nm, "from": lo, "as_of": now.isoformat(timespec="seconds"), "included_count": sum(x["included"] for x in L.values()), "missing_or_pending_count": n,
                "pending": {"values": na, "planned": wait, "readings": weak}, "readings_count": len(reads), "direction_tag": tag, "tone": tone, "summary": f"지난 {'한 주' if h == '1W' else '한 달' if h == '1M' else '석 달' if h == '3M' else '여섯 달' if h == '6M' else '한 해'} 동안 {say}이에요.",
                "sample": {"ok": not why, "badge": None if not why else SHORT.format(n=n), "why": why}, "layer_rollup": L, "divergences": diverge(I, trade, h), "next_checks": checks(h, cal, guide, now),
                "background": [dict(name=b, change=f"{y[-1][1] - s[0][1]:+.2f}%p", read="거의 그대로예요. 지금 방향을 바꿀 만한 움직임은 아니에요." if abs(y[-1][1] - s[0][1]) < BACK_FLAT else up if y[-1][1] > s[0][1] else dn, text=f"{s[0][1]:.2f}% → {y[-1][1]:.2f}%", source_url=C[i]["source_url"], as_of_timestamp=C[i]["as_of_timestamp"], max_age_hours=C[i]["max_age_hours"], source_tier=C[i]["source_tier"])
                               for i, b, up, dn in BACK if i in C and not (h == "1W" and i == "cpi") for y in [rows_of(hist, i)] if y for s in [span(y, h, i)] if s]}
    # 주마다 한 줄씩 쌓는 판독 기록. 앞 줄은 고치지 않아요
    log = list(prev.get("log") or [])
    wk = "{}-W{:02d}".format(*now.isocalendar()[:2])
    if not any(x["week"] == wk for x in log):
        log.append({"week": wk, "t": now.isoformat(timespec="seconds"), "tags": {h: x["direction_tag"] for h, x in H.items()}, "layers": {h: {k: y["state"] for k, y in x["layer_rollup"].items()} for h, x in H.items()}, "short": [h for h, x in H.items() if not x["sample"]["ok"]]})
    return {"updated": now.isoformat(timespec="seconds"), "scope": SCOPE, "note": NOTE, "how": HOW, "horizons": H, "log": log, "kr": kr or {}}


NEED = ("horizon", "as_of", "included_count", "missing_or_pending_count", "direction_tag", "layer_rollup", "divergences", "next_checks", "sample")


def check(d, prev=None):
    from boardcheck import DIRECT  # noqa: PLC0415
    P = []
    if list(d.get("horizons") or {}) != list(HZ):
        return ["기간 다섯 개(1W·1M·3M·6M·1Y)가 차례대로 있어야 해요"]
    for h, x in d["horizons"].items():
        P += [f"{h}: {k} 칸이 없어요" for k in NEED if k not in x]
        if P:
            return P
        if set(x["layer_rollup"]) != set(LAYER):
            P.append(f"{h}: 층이 달라요")
        if x["missing_or_pending_count"] != sum(len(v) for v in x["pending"].values()) or x["included_count"] != sum(y["included"] for y in x["layer_rollup"].values()):
            P.append(f"{h}: 건수가 안 맞아요")
        short = any(y["state"] == "short" for y in x["layer_rollup"].values())
        if x["sample"]["ok"] == bool(x["sample"]["badge"]) or short and x["sample"]["ok"] or x["sample"]["badge"] and x["sample"]["badge"] != SHORT.format(n=x["missing_or_pending_count"]):
            P.append(f"{h}: 표본 부족 배지가 안 맞아요")
        for y in x["layer_rollup"].values():
            for r in y["items"]:
                if any(k not in r for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")) or (r["state"] == "na") != (r["source_tier"] == "PENDING_SOURCE"):
                    P.append(f"{h} {r['id']}: 출처 네 칸 확인")
    P += [f"권유로 읽힐 수 있는 말: {t[:40]}" for t in E._texts(d) if DIRECT.search(t)]
    o = (prev or {}).get("log") or []
    if d.get("log", [])[:len(o)] != o:
        P.append("지난 판독 기록을 고치거나 지웠어요")
    return P


def main(a):
    if "--check" in a:
        d = load(OUT)
        P = check(d) if d else []
        print("\n".join("✗ " + p for p in P) or ("기간별 인사이트 문제 없음" if d else "horizons.json 이 아직 없어요(첫 수집 전)"))
        return 1 if P else 0
    now, prev = datetime.now(KST), load(OUT)
    d = build(load(D / "indicators.json"), load(ROOT / "data" / "indicators_hist.json"), load(D / "events.json"), load(D / "trade.json"), load(E.G / "event_guide.json"), load(E.G / "event_calendar.json"), load(E.G / "event_ai.json"), prev, now, fetch_kr(prev.get("kr"), now))
    P = check(d, prev)
    if P:
        print("\n".join("✗ " + p for p in P))
        return 1
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/horizons.json", {h: (x["direction_tag"], x["included_count"], x["sample"]["badge"]) for h, x in d["horizons"].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
