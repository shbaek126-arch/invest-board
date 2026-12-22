"""음성 대본을 말하는 문장으로 잇는 공통 도구 (2026-12-22 사용자 요청 "브리핑 내용을 자연스럽게 문장으로 잘 이어줘").

- disc_info / disc_say: 공시 제목 -> 부르는 이름과 '어떤 내용인지'. 뜻풀이 표는 docs/tts_lexicon.json 의 "disc" 하나를
  화면(docs/index.html sbDiscInfo)과 같이 읽어요. 제목으로 알 수 있는 공시 종류만 풀이하고, 본문 내용은 추정하지 않아요.
- signal_say: 화면용 감시 신호 문장(괄호·콜론이 있는 글) -> 귀로 듣기 좋은 문장.
- watch_say: 종목 감시 한 종목의 흐름·신호·문단.
"""
import re

from ttsnorm import LEX

DISC = [(re.compile(p), n, m) for p, n, m in LEX.get("disc", [])]
OBV = "거래량 흐름을 보여 주는 OBV"


def bat(w):
    """끝 글자에 받침이 있는지."""
    c = str(w or "").strip()[-1:]
    if "가" <= c <= "힣":
        return (ord(c) - 0xAC00) % 28 > 0
    return c in set("013678") or c.lower() in set("lmnr")


def day(d):
    return f"{int(d[5:7])}월 {int(d[8:10])}일"


def disc_info(t):
    """공시 제목 -> (부르는 이름, '…는 내용' 또는 '', 고친 공시인지)."""
    fix = bool(re.search(r"\[[^\]]*정정[^\]]*\]", t))
    b = re.sub(r"\[[^\]]*\]", " ", t)
    b = re.sub(r"\s+", " ", b).strip()
    k = re.sub(r"[\sㆍ·]", "", b)
    m = re.match(r"투자판단관련주요경영사항\s*\((.{6,})\)$", b)
    if m:  # 회사가 제목에 내용을 적어 낸 공시는 그 글을 그대로 옮겨요
        return "주요 경영 사항", f"{m[1].strip()}{'이라는' if bat(m[1]) else '라는'} 내용", fix
    for p, n, mean in DISC:
        if p.search(k):
            return n, mean, fix
    m = re.match(r"주요사항보고서\s*\((.+)\)$", b)
    return (m[1] if m else re.sub(r"\s*[(（].*$", "", b).strip() or b), "", fix


def disc_say(t, lead, new=""):
    """'12월 21일에는' + 제목 -> '12월 21일에는 전환사채 발행 결정 공시가 나왔는데, …는 내용이에요.'"""
    n, mean, fix = disc_info(t)
    if fix:
        s = f"{lead} {n} 공시를 고친 정정 공시가 {new}나왔"
        return s + (f"는데, 원래 공시는 {mean}이에요." if mean else "어요.")
    return f"{lead} {n} 공시가 {new}나왔" + (f"는데, {mean}이에요." if mean else "어요.")


def signal_say(t):
    """감시 신호 한 줄 -> 말하는 문장. 숫자와 뜻은 그대로, 괄호와 콜론만 문장으로 풀어요."""
    if "신저가 부근" in t:
        return "지금은 최근 1년 중 가장 낮은 신저가 부근까지 내려와 있어요."
    if "신고가 부근" in t:
        return "지금은 최근 1년 중 가장 높은 신고가 부근까지 올라와 있어요."
    m = re.match(r"최근 며칠 사이 주가가 (\d+일선)\((.+?) 평균\) (.+)$", t)
    if m:
        return f"최근 며칠 사이 주가가 {m[2]} 평균인 {m[1]} {m[3]}"
    m = re.match(r"20일선이 60일선.*\((골든크로스|데드크로스)\)\. (.+)$", t)
    if m:
        how = "20일선이 60일선을 위로 뚫는" if m[1] == "골든크로스" else "20일선이 60일선 아래로 내려가는"
        return f"{how} {m[1]}가 나왔는데, {m[2]}"
    m = re.match(r"OBV: 최근 (\d+)일 가격은 [+-]?([\d.]+)% (올랐|내렸)는데.*?\(엇갈림\)\. (.+)$", t)
    if m:
        out = m[3] == "올랐"
        return (f"최근 {m[1]}일 동안 가격은 {m[2]}% {m[3]}지만, {OBV}는 오히려 {'빠져나가는' if out else '들어오는'} 쪽이에요. "
                + ("그래서 오름세의 힘이 약할 수 있어요." if out else "그래서 아래에서 사 모으는 움직임일 수 있어요."))
    m = re.match(r"XRP 현물 ETF 최근 5일 (순유입|순유출) ([\d.,]+)백만 XRP", t)
    if m:
        return f"XRP 현물 ETF에서는 최근 5일 동안 {float(m[2].replace(',', '')) * 100:,.0f}만 XRP가 {m[1]}됐어요."
    m = re.match(r"거래소 지갑 XRP가 1주 동안 ([\d.,]+)백만 개 (늘었|줄었)어요\((.+?)\)", t)
    if m:
        return f"거래소 지갑에 있는 XRP가 일주일 동안 {float(m[1].replace(',', '')) * 100:,.0f}만 개 {m[2]}는데, {m[3]}."
    m = re.match(r"(\d{1,2})/(\d{1,2}) (급등|급락) [+-]?([\d.]+)%", t)
    if m:
        return f"{int(m[1])}월 {int(m[2])}일에는 하루에 {m[4]}% {m[3]}했어요."
    t = re.sub(r"\s*\(([^)]*)\)", "", t).strip()
    return t if t.endswith(".") else t + "."


def _pc(v, end):
    return f"{abs(v):.1f}퍼센트 {'올랐' if v > 0 else '내렸'}{end}"


def _news(b):
    g, n = b
    if g and n:
        tail = "호재 쪽이 더 많았어요" if g >= n * 1.5 else "악재 쪽이 더 많았어요" if n >= g * 1.5 else "서로 엇갈렸어요"
        return f"최근 일주일 기사는 호재가 {g}건, 악재가 {n}건으로 {tail}."
    return f"최근 일주일 동안 {'호재' if g else '악재'} 기사가 {g or n}건 나왔고, {'악재' if g else '호재'} 기사는 없었어요."


def watch_say(x, grade_words=()):
    """종목 감시 한 종목 -> {flow: 흐름 문장, sig: [[종류, 문장]…], para: 듣기용 한 문단}."""
    sig, seen, names = [], set(), set()
    for z in x.get("signals") or []:
        if not z or not z[0] or re.search(r"(호재|악재) (기사|소식)", z[1]):
            continue
        t = z[1]
        if any(w in t for w in grade_words):
            kind, s = "amend", ""        # 정정 등급은 briefing_lines 가 항목까지 읽어요
        else:
            m = re.match(r"(\d{1,2})/(\d{1,2}) 공시: (.+)$", t)
            if m and x.get("amend_alert") and disc_info(m[3])[2]:
                kind, s = "amend", ""    # 정정 공시도 briefing_lines 가 바로 뒤에서 읽어요
            elif m:
                n = disc_info(m[3])[0]
                kind, s = "disc", (f"{int(m[1])}월 {int(m[2])}일에도 {n} 공시가 나왔어요." if n in names else disc_say(m[3], f"{int(m[1])}월 {int(m[2])}일에는"))
                s = "" if f"{m[1]}/{m[2]}{n}" in seen else s  # 같은 날 같은 공시는 한 번만
                seen.add(f"{m[1]}/{m[2]}{n}")
                names.add(n)
            else:
                kind, s = "move" if re.match(r"\d{1,2}/\d{1,2} (급등|급락)", t) else "chart", signal_say(t)
        if s and s not in seen:
            seen.add(s)
            sig.append([kind, s])
    lab = (x.get("trend") or {}).get("label") or ""
    flow = f"가격 흐름은 {lab}예요." if lab else ""
    edge = next((s for s in sig if ("신저가" in s[1] and lab.startswith("하락")) or ("신고가" in s[1] and lab.startswith("상승"))), None)
    if edge:  # '하락 추세예요. 신저가 부근이에요.' 처럼 끊기지 않게 한 문장으로
        flow = f"가격 흐름은 {lab}이고, {edge[1]}"
        sig.remove(edge)

    nm = re.sub(r"\s*\(.*\)", "", x["name"])
    nm += "은" if bat(nm) else "는"
    ch = x.get("chg") or {}
    d1, m1 = ch.get("1d"), ch.get("20d")
    zero = lambda v: v is None or abs(v) < 0.05  # noqa: E731
    if zero(d1):
        s = f"{nm} 하루 동안 큰 변화가 없었고, "
    else:
        s = f"{nm} 하루 동안 {_pc(d1, '지만' if not zero(m1) and (m1 > 0) != (d1 > 0) else '고')}, "
    s += "한 달로 보면 거의 제자리예요." if zero(m1) else f"한 달로 {'봐도' if not zero(d1) and (m1 > 0) == (d1 > 0) else '보면'} {_pc(m1, '어요')}."
    P = [s] + ([flow] if flow else [])
    for i, (_, t) in enumerate(sig[:2]):
        P.append(("또 " if i else "") + t)
    P += x.get("briefing_lines") or []
    b = (x.get("bal") or {}).get("d7") or [0, 0]
    if b[0] or b[1]:
        P.append(_news(b[:2]))
    return {"flow": flow, "sig": sig, "para": " ".join(P)}
