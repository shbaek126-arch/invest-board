"""📡 보이토스가 추적하는 지표 (2026-12-27 사용자 요청, AI 없음)

"과열 구간에 들어서는 지표가 나오는지 살펴봐야 해요"처럼 무엇을 볼지 모르는 말로 끝내지 않으려고, 지표마다 선을 정해 두고 보이토스가 직접 재요.
indicators.py 가 2시간마다 부르고, 결과는 docs/indicators.json(data 브랜치)의 `watch` 에 들어가요.

  items  지금 자리: 넘음 / 가까움 / 여유 / 확인 못 함
  log    선을 넘거나 되돌아온 기록. 뒤에만 더하고 고치지 않아요. 첫 실행 때 이미 넘어 있던 것은 '넘은 날'만 셈하고 기록에는 넣지 않아요

기록이 새로 생기면 세 곳으로 이어져요: 투자지표 화면 / 비서 노트의 확인 보고(checks.py 가 이유를 조사할 일로 넘김) / 텔레그램 알림(alert.py, 열쇠가 있을 때).
선은 정답이 아니라 보드가 정한 기준이에요. indicators.py SPECS 의 zones 와 같아야 해요(tests/test_gaugewatch.py). 사라·팔라는 말은 쓰지 않아요.
"""
from datetime import date, timedelta

KEEP = 400          # 기록을 남기는 줄 수(한 해 넘게)
STATES = ("넘음", "가까움", "여유", "확인 못 함")
KIND = {"hot": "과열", "bad": "부담"}

# id, 종류(hot 과열 · bad 부담), 재는 값(v 값 · ma 200일 평균과의 차이 % · pos 1년 범위의 자리 %), 방향(1 위로 넘으면 · -1 아래로 내려가면), 선, 가까움 폭,
# 짧은 이름, 선을 말로, 넘으면 이렇게 돼요, 판단에 쓰는 법
W = [
    ("kospi", "hot", "ma", 1, 15, 5, "코스피", "200일 평균보다 15% 위",
     "평균에서 많이 벌어진 자리라 작은 실망에도 쉬어 가는 폭이 커져요.",
     "기업 이익 전망도 함께 올라가고 있으면 버틸 근거가 있어요. 이익은 그대로인데 주가만 올랐다면 기대가 먼저 간 것으로 봐요."),
    ("kosdaq", "hot", "ma", 1, 20, 5, "코스닥", "200일 평균보다 20% 위",
     "중소형주에 돈이 몰린 자리예요. 흐름이 꺾이면 코스피보다 크게 떨어지기 쉬워요.",
     "신용융자 잔고가 함께 늘었는지 견줘 봐요. 빚으로 오른 것이면 꺾일 때 강제로 팔리는 물량이 더해져요."),
    ("sox", "hot", "ma", 1, 25, 5, "필라델피아 반도체", "200일 평균보다 25% 위",
     "AI와 반도체 기대가 주가에 많이 들어간 상태예요. 국내 반도체도 같은 날 흔들리기 쉬워요.",
     "반도체 수출 증가율이 계속 오르는지와 견줘 봐요. 수출이 먼저 느려지면 기대가 앞서간 것으로 봐요."),
    ("credit", "hot", "pos", 1, 90, 15, "신용융자 잔고", "1년 범위의 위쪽 10% 안",
     "빚내서 산 주식이 1년 가운데 가장 많은 편이에요. 주가가 내리면 강제로 팔리는 물량이 하락을 키워요.",
     "고객 예탁금도 함께 늘었으면 받아 줄 돈이 있는 것이고, 빚만 늘었으면 더 위험한 모양이에요."),
    ("foreign", "bad", "v", -1, -20000, 5000, "외국인 20일 순매수", "20일 동안 2조 원 순매도",
     "대형주와 지수가 눌리고 원화도 약해지기 쉬워요.",
     "파는 금액이 줄기 시작하고 원/달러 환율이 내려가면 압력이 풀리는 쪽으로 봐요. 하루 순매수로는 정하지 않아요."),
    ("kospi", "bad", "ma", -1, 0, 3, "코스피", "200일 평균선 아래",
     "긴 흐름이 약해진 자리예요. 반등해도 평균선 근처에서 막히는 때가 많아요.",
     "평균선을 되찾고 며칠 지키는지, 그때 외국인도 사는지 함께 봐요. 둘 다 맞으면 흐름이 바뀌었다는 근거가 커져요."),
    ("semi", "bad", "v", -1, 0, 5, "반도체 수출 증가율", "0% 아래",
     "코스피에서 비중이 큰 반도체 회사의 이익 전망이 내려가기 쉬워요.",
     "한 달만 줄었는지 두 달 이어졌는지, 양이 준 것인지 값이 내린 것인지 나눠 봐요."),
    ("sp500", "hot", "ma", 1, 10, 3, "S&P 500", "200일 평균보다 10% 위",
     "미국 대형주가 평균에서 많이 벌어졌어요. 금리나 실적이 조금만 어긋나도 되돌림이 커져요.",
     "미국 10년 금리가 함께 오르는지 봐요. 금리까지 오르면 높은 주가를 버틸 근거가 줄어요."),
    ("ndx", "hot", "ma", 1, 15, 4, "나스닥 100", "200일 평균보다 15% 위",
     "큰 기술주에 기대가 몰린 자리예요. 몇 회사의 실적이 지수 전체를 흔들어요.",
     "S&P 500도 함께 올랐는지 견줘 봐요. 나스닥만 올랐으면 쏠림이고, 함께 올랐으면 넓게 오른 것이에요."),
    ("vix", "hot", "v", -1, 15, 1.5, "VIX 공포지수", "15 아래",
     "시장이 거의 걱정하지 않는 상태예요. 나쁜 소식이 나오면 대비가 없어 하루 흔들림이 커져요.",
     "낮은 것 자체는 나쁜 신호가 아니에요. 하이일드 스프레드가 벌어지는데 VIX만 낮으면 주식 시장이 늦게 반응하는 것으로 봐요."),
    ("vix", "bad", "v", 1, 20, 3, "VIX 공포지수", "20 이상",
     "하루 등락이 커지는 구간이에요. 국내 주식은 외국인 매도로 이어지기 쉬워요.",
     "며칠 안에 20 아래로 돌아오면 한 번의 충격으로, 20 위에서 이어지면 걱정이 자리 잡은 것으로 봐요."),
    ("hy", "bad", "v", 1, 5, 0.7, "하이일드 스프레드", "5%p 이상",
     "신용이 약한 회사가 돈을 빌리기 어려워져요. 부도 걱정이 커지면 주식도 함께 내리는 때가 많아요.",
     "주가가 버티는데 이 숫자만 오르면 돈줄이 먼저 조여지는 것이라 더 무겁게 봐요."),
    ("us10y", "bad", "v", 1, 5, 0.3, "미국 10년 국채 금리", "5% 이상",
     "이자가 비싸져서 성장주와 빚이 많은 회사가 먼저 부담을 받아요. 달러도 강해지기 쉬워요.",
     "경기가 좋아서 오른 것인지 물가 걱정으로 오른 것인지 나눠 봐요. 물가 때문이면 주식에 더 부담이에요."),
    ("claims", "bad", "v", 1, 250000, 15000, "신규 실업수당 청구", "4주 평균 25만 명 이상",
     "해고가 늘기 시작했다는 뜻이에요. 소비와 기업 이익이 뒤따라 약해지기 쉬워요.",
     "실업률도 함께 오르는지 확인해요. 둘이 같이 오르면 경기 둔화 쪽 근거가 커져요."),
    ("sp500", "bad", "ma", -1, 0, 2, "S&P 500", "200일 평균선 아래",
     "미국 증시의 긴 흐름이 꺾인 자리라 외국인이 한국 주식도 줄이기 쉬워요.",
     "하이일드 스프레드가 조용하면 주가만의 조정으로, 함께 벌어지면 돈줄 문제로 나눠 봐요."),
    ("ndx", "bad", "ma", -1, 0, 3, "나스닥 100", "200일 평균선 아래",
     "성장주에서 돈이 빠지는 자리예요. 국내 반도체와 2차전지도 함께 눌리기 쉬워요.",
     "S&P 500은 평균선 위에 있는지 견줘 봐요. 나스닥만 아래면 기술주에 한정된 약세로 봐요."),
    ("btc", "hot", "ma", 1, 50, 10, "비트코인", "200일 평균보다 50% 위",
     "들뜬 매수가 많은 자리예요. 꺾이면 며칠 만에 크게 되돌리기 쉬워요.",
     "펀딩비와 김치 프리미엄도 함께 높은지 봐요. 셋이 같이 높으면 빚과 뒤늦게 따라 산 돈으로 오른 것이에요."),
    ("fng", "hot", "v", 1, 75, 10, "공포·탐욕 지수", "75 이상",
     "거의 모두가 오를 것으로 보는 상태예요. 새로 살 사람이 줄어 작은 악재에도 밀리기 쉬워요.",
     "현물 ETF로 돈이 계속 들어오는지 견줘 봐요. 돈은 줄었는데 심리만 뜨거우면 힘이 빠지는 쪽이에요."),
    ("kimp", "hot", "v", 1, 5, 1.5, "김치 프리미엄", "5% 이상",
     "국내에서 해외보다 비싸게 사고 있어요. 해외 가격이 그대로여도 국내 가격만 내려갈 수 있어요.",
     "해외 가격도 함께 오르는지 봐요. 국내만 비싸지면 국내에만 매수가 몰린 것으로 봐요."),
    ("funding", "hot", "v", 1, 30, 10, "펀딩비", "1년 환산 30% 이상",
     "빚내서 오른다에 건 사람이 많아요. 값이 조금 내려도 강제 청산이 이어져 하락이 커져요.",
     "가격은 멈췄는데 펀딩비만 높으면 청산 위험이 더 큰 모양이에요."),
    ("btc", "bad", "ma", -1, 0, 5, "비트코인", "200일 평균선 아래",
     "긴 흐름이 약한 자리예요. 알트코인은 비트코인보다 더 크게 내리는 때가 많아요.",
     "평균선을 되찾는지와 현물 ETF로 돈이 며칠 이어 들어오는지 함께 봐요."),
    ("fng", "bad", "v", -1, 25, 5, "공포·탐욕 지수", "25 아래",
     "겁먹은 매도가 많은 상태예요. 바닥 근처일 때도 있지만 몇 주 이어진 적도 있어요.",
     "지수가 25 위로 올라오면서 가격도 앞선 저점을 지키는지 봐요. 공포만으로 바닥이라고 정하지 않아요."),
]


def jo(w, a, b):
    """받침에 맞는 조사. 괄호 설명과 숫자·영문으로 끝나는 이름도 읽는 소리로"""
    t = w.rstrip(" .)")
    c = t[-1]
    if "가" <= c <= "힣":
        return a if (ord(c) - 0xAC00) % 28 else b
    return a if c in "013678LMNR" else b


def series(ser, how):
    """[(날짜, 재는 값)] — 넘은 날을 거슬러 찾는 데 써요"""
    if how == "v":
        return [(d, v) for d, v in ser[-260:]]
    if how == "ma":
        px, out = [v for _, v in ser], []
        for i in range(max(149, len(px) - 260), len(px)):
            w = px[max(0, i - 199):i + 1]
            out.append((ser[i][0], (px[i] / (sum(w) / len(w)) - 1) * 100))
        return out
    out = []
    for i in range(max(0, len(ser) - 60), len(ser)):
        lo = (date.fromisoformat(ser[i][0]) - timedelta(days=365)).isoformat()
        yr = [v for d, v in ser[:i + 1] if d >= lo]
        if len(yr) > 60 and max(yr) > min(yr):
            out.append((ser[i][0], (ser[i][1] - min(yr)) / (max(yr) - min(yr)) * 100))
    return out


def over(v, side, line):
    return v >= line if side > 0 else v < line


def now_txt(how, v, card):
    if how == "ma":
        return f"200일 평균보다 {abs(v):.1f}% {'위' if v >= 0 else '아래'}"
    if how == "pos":
        return f"{card['vtxt']}, 1년 범위의 {v:.0f}% 자리"
    if card["id"] == "foreign":
        return f"{card['vtxt'].lstrip('+-')} 순{'매수' if v >= 0 else '매도'}"
    return card["vtxt"]


def gap_txt(how, g, unit):
    g = abs(g)
    if how in ("ma", "pos"):
        return f"{g:.1f}%p"
    if unit == "eok":
        return f"{g / 10000:.1f}조 원"
    if unit == "people":
        return f"{g / 10000:.1f}만 명"
    return f"{g:.2f}%p" if unit in ("pct", "pp", "pp0") else f"{g:.1f}%p" if unit == "pct1" else f"{g:.1f}"


def measure(cards, hist, prev, now):
    """now: 시각이 있는 datetime. prev: 지난 indicators.json 의 watch"""
    C = {c["id"]: c for c in cards}
    old = {x["key"]: x for x in (prev or {}).get("items") or []}
    log, items = list((prev or {}).get("log") or []), []
    at = now.isoformat(timespec="seconds")
    for i, kind, how, side, line, near, name, ltxt, then, judge in W:
        c, key = C.get(i) or {}, f"{i}:{kind}"
        o = {"key": key, "id": i, "kind": kind, "label": "방심" if key == "vix:hot" else KIND[kind], "mkt": c.get("mkt"), "name": name, "line": line, "line_txt": ltxt, "then": then, "judge": judge,
             **{k: c.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")}}
        S = [] if c.get("missing") or not c else series(hist.get(i) or [], how)
        if not S:   # 못 받은 값은 지난 값으로 메우지 않아요. 넘었는지는 지난 판정만 이어 두고 화면에는 '확인 못 함'
            p = old.get(key) or {}
            items.append({**o, "state": STATES[3], "status": "PENDING_SOURCE", "resolved": False, **({"over": p["over"]} if "over" in p else {})})
            continue
        d, v = S[-1]
        was = (old.get(key) or {}).get("over")
        ov = over(v, side, line)
        if was and not ov and abs(v - line) < near * .15:   # 선 바로 위아래로 오갈 때 기록이 날마다 쌓이지 않게
            ov = True
        left = (line - v) * side
        since = None
        if ov:
            since = d
            for dd, vv in reversed(S):
                if not over(vv, side, line):
                    break
                since = dd
        st = STATES[0] if ov else STATES[1] if left <= near else STATES[2]
        nt = now_txt(how, v, c)
        o.update(over=ov, state=st, now=nt, d=d, gap=round(abs(left), 2), gap_txt=gap_txt(how, left, c.get("unit")), rank=round(abs(left) / near, 2), since=since)
        items.append(o)
        if was is not None and was != ov:
            log.append({"t": at, "d": d, "key": key, "id": i, "mkt": c.get("mkt"), "kind": kind, "name": name, "line_txt": ltxt, "to": "넘음" if ov else "돌아옴", "now": nt})
    return {"as_of": at, "items": items, "log": log[-KEEP:]}


def end(t):
    """말로 읽을 때의 끝맺음(이에요·예요). %·%p·달러·원 단위까지 소리로 맞춰요"""
    return t + ("예요" if t.endswith(("%", "%p")) else jo(t, "이에요", "예요"))


def text(level, npos, nneg, items):
    """지표 종합의 설명. 무엇을 보는지 이름과 선을 적고, 지금 어디까지 왔는지, 어디에서 보고하는지로 끝내요"""
    ok = [x for x in items if x["state"] != STATES[3]]
    out = [{"우호적": f"좋은 신호가 {npos}개, 부담 신호가 {nneg}개라 좋은 쪽이 더 많아요.",
            "경계": f"부담 신호가 {nneg}개, 좋은 신호가 {npos}개라 부담이 더 많아요. 하루 등락이 커지기 쉬운 상태예요.",
            "엇갈림": f"좋은 신호가 {npos}개, 부담 신호가 {nneg}개로 섞여 있어요. 지금은 방향을 하나로 말하기 어려워요."}.get(level, "")]
    for k in ("bad", "hot") if level == "경계" else ("hot", "bad"):
        L = [x for x in ok if x["kind"] == k]
        on, off = [x for x in L if x["over"]], sorted((x for x in L if not x["over"]), key=lambda x: x["rank"])
        if not L:
            continue
        out.append(f"{KIND[k]} 쪽은 {len(on)}개가 선을 넘었어요." if on else f"{KIND[k]} 쪽은 선을 넘은 지표가 아직 없어요.")
        out += [f"{x['name']}{jo(x['name'], '은', '는')} 지금 {end(x['now'])}." for x in on]
        if off:
            lines = ", ".join(f"{x['name']}{jo(x['name'], '이', '가')} {x['line_txt']}" for x in off)
            out.append(f"{'아직 넘지 않은' if on else '보이토스가 보는'} 선은 {lines}일 때예요.")
            if off[0]["state"] == STATES[1]:
                out.append(f"{off[0]['name']}{jo(off[0]['name'], '은', '는')} {off[0]['gap_txt']}만 남아 가장 가까워요.")
    out.append("보이토스가 2시간마다 재고, 선을 넘거나 되돌아오면 이 화면과 비서 노트의 확인 보고에 적어요.")
    return " ".join(x for x in out if x)
