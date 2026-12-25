"""음성 합성 직전에만 쓰는 발음 정규화 (2026-12-04, 2026-12-18 보강).

화면에 보이는 글은 그대로 두고, 음성 엔진(선희)에 넣기 바로 전에만 바꾼다. 모든 서버 음성
(뉴스·종목 감시·수출입·보이토스 브리핑)이 이 함수를 거친다.
    from ttsnorm import speak
    edge_tts.Communicate(speak(text), VOICE, ...)

낱말·약어·티커 발음은 docs/tts_lexicon.json 에 따로 두었다. 화면(docs/index.html 의 normalizeKoreanTTS)도
같은 사전과 같은 순서의 규칙을 쓴다. 규칙을 바꾸면 두 곳을 같이 고치고 python3 tests/test_ttsnorm.py 로 확인한다.

규칙 순서 (화면과 같음)
 1. 지우기: 링크, rcpNo·접수번호, [기재정정] 같은 공시 꼬리표, 출처 표시(s1, [s2]), 종목코드 괄호
 2. 영문 회사 꼬리(Inc.) 정리, 영어·한글 띄우기, 긴 한글 회사 이름 띄우기
 3. 사전 낱말(티커·약어) -> 읽는 소리
 4. 숫자: 큰 금액 단위, ▲▼, %p, 부호 붙은 %, %, 달러·원, 날짜, 범위(~), 0 -> 영
 5. 구분자(· / | — …) -> 숨 쉴 쉼표·마침표, '악재 0건' 같은 요약구 끝맺음
 6. 듣기 편하게(ease): '석 달' -> '석달', 긴 문장은 이음말 자리에서 두 문장으로
 7. 숫자를 말하는 그대로 한글로(say_num): '7,699억' -> '칠천육백구십구억', '154.3퍼센트' -> '백오십사점삼퍼센트'
"""
import json
import re
from array import array
from pathlib import Path

LEX_PATH = Path(__file__).resolve().parent.parent / "docs" / "tts_lexicon.json"


def _load_lex():
    try:
        return json.loads(LEX_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # 사전이 없어도 규칙은 돈다
        print("tts_lexicon.json 못 읽음", e)
        return {}


LEX = _load_lex()
# 음성 보관본(캐시) 열쇠에 넣는 정규화 판. 규칙·사전이 바뀌면 올라가서 옛 '공건' 음성을 다시 쓰지 않는다.
RULES_VER = "9"
TTS_NORM_VER = f"{RULES_VER}:{LEX.get('version', '0')}"

WORDS = LEX.get("words", {})
DIG = "영일이삼사오육칠팔구"

# 긴 회사 이름 띄어 읽기 (2026-12-07): '이수스페셜티케미컬'처럼 붙은 긴 이름은 음성 엔진이 한 낱말로 몰아 빨리 읽는다.
# 회사 이름 끝에 자주 붙는 말 앞에서 띄어 주면 또박또박 읽는다. 긴 것부터 맞춘다.
SUFFIX = sorted(LEX.get("name_suffixes", []), key=len, reverse=True)
JOSA = tuple(LEX.get("josa", []))


NAME_MIN = 7  # 이보다 짧은 이름(알지노믹스, 에너지솔루션)은 붙여 읽는 편이 자연스럽다 (2026-12-22)


def split_name(word):
    """붙은 긴 한글 낱말을 회사 이름 끝말 앞에서 띄운다. '이수스페셜티케미컬은' -> '이수 스페셜티 케미컬은'"""
    core, josa = word, ""
    for j in JOSA:
        if word.endswith(j) and len(word) - len(j) >= NAME_MIN:
            core, josa = word[: -len(j)], j
            break
    if len(core) < NAME_MIN:
        return word
    out, rest = [], core
    while len(rest) >= 4:
        for suf in SUFFIX:
            if rest.endswith(suf) and len(rest) - len(suf) >= 2:
                out.insert(0, suf)
                rest = rest[: -len(suf)]
                break
        else:
            break
    return " ".join([rest] + out) + josa


def _sino(n):
    """정수를 한자어 수 읽기로 (1234 -> 천이백삼십사). 큰 수는 만·억·조 단위."""
    n = int(n)
    if n == 0:
        return "영"
    out, units = [], [(10**12, "조"), (10**8, "억"), (10**4, "만")]
    for u, name in units:
        if n >= u:
            q, n = divmod(n, u)
            out.append(("" if q == 1 and name == "만" else _small(q)) + name)
    if n:
        out.append(_small(n))
    return " ".join(out)


def _small(n):
    s = ""
    for v, name in ((1000, "천"), (100, "백"), (10, "십")):
        q, n = divmod(n, v)
        if q:
            s += ("" if q == 1 else DIG[q]) + name
    if n:
        s += DIG[n]
    return s


def _num(txt):
    """숫자는 음성 엔진이 자연스럽게 읽으므로 그대로 두고, 소수점 뒤 불필요한 0만 정리한다."""
    if "." in txt:
        a, b = txt.split(".", 1)
        b = b.rstrip("0")
        return a + ("." + b if b else "")
    return txt


def _num_ko(txt):
    """'1,234.50' -> '천이백삼십사점오'"""
    a, _, b = txt.replace(",", "").partition(".")
    b = b.rstrip("0")
    return _sino(a or 0) + ("점" + "".join(DIG[int(c)] for c in b) if b else "")


def _comma(n):
    return f"{n:,}"


def _units(n):
    """큰 금액을 조·억·만 단위로 끊어 정확히: 53690767000 -> '536억 9,076만 7천', 1.2e9 -> '12억' (2026-12-18 사용자 요청: 단위마다 끊어 읽기)"""
    n = int(n + 0.5)  # 반올림(화면 Math.floor(n+0.5) 와 같게)
    out = []
    for u, name in ((10**12, "조"), (10**8, "억"), (10**4, "만")):
        if n >= u:
            q, n = divmod(n, u)
            out.append(f"{_comma(q)}{name}")
    if n:
        out.append(f"{n // 1000}천" if n % 1000 == 0 else _comma(n))
    return " ".join(out) or "0"


def _say(n):
    """말로 듣기 좋은 금액: 억 단위로 반올림해 핵심만 (2026-12-18 사용자 "실적 금액이 너무 어색").
    53,690,767천원 -> '537억', 1,234,567,890원 -> '12억', 285,000,000달러 -> '2억 8,500만', 9,542백만원 -> '95억'"""
    n = int(n + 0.5)
    if n >= 10**9:  # 10억 넘으면 억 단위로
        e = int(n / 1e8 + 0.5)
        jo, e = divmod(e, 10000)
        return (f"{_comma(jo)}조" if jo else "") + (" " if jo and e else "") + (f"{_comma(e)}억" if e else "")
    if n >= 10**8:
        e, r = divmod(int(n / 1e6 + 0.5), 100)  # 백만 단위까지: 2억 8,500만
        return f"{e}억" + ((f" {r // 10}천만" if r % 10 == 0 else f" {_comma(r * 100)}만") if r else "")
    if n >= 10**4:
        m = int(n / 1e4 + 0.5)
        return "1억" if m >= 10000 else f"{_comma(m)}만"
    return _comma(n)


def _f(x):
    return float(x.replace(",", ""))


def _sign_word(s):
    return "마이너스 " if s == "-" else "플러스 " if s == "+" else ""


def _batchim(ch):
    o = ord(ch) - 0xAC00
    return 0 <= o < 11172 and o % 28 != 0


def _close(seg):
    """'호재 2건, 악재 영건' 처럼 숫자+단위로 끝나는 말에 '이에요/예요'를 붙여 문장으로 끝맺는다."""
    m = re.search(r"(?:\d|(?<![가-힣])영)\s?(" + "|".join(sorted(map(re.escape, END), key=len, reverse=True)) + r")\s*$", seg)
    if not m:
        return seg
    seg = seg.rstrip()
    return seg + ("이에요" if _batchim(seg[-1]) else "예요")


END = LEX.get("end_counters", [])
TAGS = sorted(LEX.get("drop_tags", []), key=len, reverse=True)
SYMBOLS = LEX.get("symbols", {})
PHRASES = LEX.get("phrases", {})
UNITS = LEX.get("units", {})
BREATH = LEX.get("breath", {})
SIGN_STYLE = LEX.get("signed_style", "word")  # "word": 3퍼센트 하락(기본), "sign": 마이너스 3퍼센트
ARROW_END = r"(\d|명|원|달러|퍼센트|퍼센트포인트|개|건|배|톤|곳|주|억|만|조|천|월|년|분기)$"
MOVE = "줄|늘|내렸|내려|올랐|올라|감소|증가|하락|상승|떨어|뛰"
JOSA_AFTER = "으로|에서|보다|까지|부터|은|는|이|가|을|를|의|와|과|도|로|에"
LEADS = "먼저|이어서|다음은|또|또한|그리고|마지막으로|끝으로|특히|그래서|그런데|하지만|다만|반면"
KO_JOSA = r"(은|는|이|가|을|를|의|와|과|도|로|으로|에|에서|에는|까지|부터|보다|처럼|이라는|라는|만)(?![가-힣])"


_DIG_BAT = {"0": True, "1": "ㄹ", "2": False, "3": True, "4": False, "5": False, "6": True, "7": "ㄹ", "8": "ㄹ", "9": False}


def _ro(word):
    """뒤에 붙일 '으로/로'"""
    w = word.rstrip()
    if not w:
        return "로"
    c = w[-1]
    if c.isdigit():
        b = _DIG_BAT[c]
    elif "가" <= c <= "힣":
        o = (ord(c) - 0xAC00) % 28
        b = "ㄹ" if o == 8 else o != 0
    else:
        b = False
    return "으로" if b is True else "로"


def _arrow(sent):
    parts = re.split(r"\s*→\s*", sent)
    if len(parts) < 2:
        return sent
    first, last = parts[0].rstrip(" ,"), parts[-1]
    m = re.match(r"((?:[^,.?!]|[,.](?=\d))*)(.*)$", last)  # 1,933 · 10.2 의 쉼표·점은 숫자 안의 것
    head, tail = m.group(1).rstrip(), m.group(2)
    if not first or not head:
        return re.sub(r"\s*→\s*", "에서 ", sent)
    mids = []  # 중간 값은 빼고 처음과 끝만 말한다 (핵심만, 2026-12-18)
    end = _ro(head) if re.search(ARROW_END, head) else ""  # '…277명' 처럼 숫자·단위로 끝날 때만 '으로/로'
    return first + "에서 " + "".join(x + ", " for x in mids) + head + end + tail


def _wb(k):
    """사전 낱말 경계: 앞뒤가 영문(숫자로 시작·끝나는 낱말이면 숫자도)이 아니어야 한다. S&P500 의 S&P 는 맞춘다."""
    a = r"(?<![A-Za-z0-9])" if k[0].isdigit() else r"(?<![A-Za-z])"
    b = r"(?![A-Za-z0-9])" if k[-1].isdigit() else r"(?![A-Za-z])"
    return a + re.escape(k) + b


# ---- 듣기 편하게 (2026-12-24, 사용자 "석달이 석-달로 끊긴다, 문장이 길어지면 빨라지고 매끄럽지 않다") ----
EASE_LEN = 55  # 이보다 긴 문장은 이음말(…고, …지만, …는데) 자리에서 두 문장으로 말한다
DAL = re.compile(r"(?<![가-힣])(한|두|세|석|네|넉|다섯|여섯|일곱|여덟|아홉|열|몇) 달(?=[^가-힣]|$|[로은을의에이도만과간째새치까부동전후내뒤여마짜보연])")
AUX = re.compile(r"(?<=[아어여해려겨워둬와놔꿔춰쳐펴켜써]) (?=(?:두(?:던|고|는|면|었|기|지|려|겠|어)|뒀|둬|둡))")
JOIN = re.compile(r"([가-힣])(?:(고|는데),|(지만),?)\s+")
# 뒤쪽이 전한 말·까닭이면 나누면 뜻이 달라져서 나누지 않는다
QUOTE = re.compile(r"[다라자냐까](?:는|고|며|면서|던|네요)(?![가-힣])|[대래]요|때문|덕분")
TOLD = re.compile(r"(?:기사|보도|소식|이야기|리포트|공시)[가이도] (?:나왔|있|들어왔|전해졌)$")  # '…라는 기사가 나왔' 은 앞쪽만으로 끝난 말


def _halve(s):
    """'…올랐고, …내렸어요.' -> '…올랐어요. …내렸어요.' 지난 일을 말하는 이음말(ㅆ 받침)에서만 나눈다."""
    if len(s) <= EASE_LEN:
        return s
    s = s.replace("소식인데, ", "소식이 있는데, ")
    best = None
    for m in JOIN.finditer(s):
        a, b = s[: m.end(1)], s[m.end():]
        if (ord(a[-1]) - 0xAC00) % 28 != 20 or len(a) < 18 or len(b) < 15 or (QUOTE.search(b) and not TOLD.search(a)):
            continue
        z = max(len(a), len(b))
        if best is None or z < best[0]:
            best = (z, a, b, m.group(3))
    if not best:
        return s
    _, a, b, but = best
    a += "습니다." if s.endswith("니다.") else "어요."
    if but and not re.match(r"(?:" + LEADS + r")(?![가-힣])", b):
        b = "하지만 " + b
    return _halve(a) + " " + _halve(b)


NUM_UNIT = "퍼센트|베이시스|억|조|만|천|백|원|달러|엔"
BIG = re.compile(r"(?<![\d.,A-Za-z-])(\d{1,3}(?:,\d{3})+|\d+)\.(\d{1,4})(조|만)(?!각)")
DEC = re.compile(r"(?<![\d.,A-Za-z-])(\d{1,3}(?:,\d{3})+|\d+)\.(\d+)(?![\dA-Za-z]|[.,-]\d)")
INT = re.compile(r"(?<![\d.,A-Za-z-])(\d{1,3}(?:,\d{3})+|[1-9]\d{2,}|[1-9]\d?(?=\s?(?:" + NUM_UNIT + r")))(?![\dA-Za-z-]|[.,]\d)(?=(\s?[만천백])?)")


def say_num(t):
    """숫자를 말하는 그대로 한글로 적는다 (2026-12-25, 사용자 "한달 동안 칠… 쉬고", "154.3%를 일…로 읽는다. 백오십사점삼퍼센트로").
    엔진이 천 단위 쉼표와 소수점에서 쉬거나 한 자리씩 읽는다. '7,699억' -> '칠천육백구십구억', '6.73조' -> '육조 칠천삼백억',
    '154.3퍼센트' -> '백오십사점삼퍼센트'. 단위 없는 한두 자리 수(3달, 18일, 두 배)는 엔진이 잘 읽어 그대로 둔다. 화면 ttsNumKo 와 같은 규칙"""
    t = BIG.sub(lambda m: _sino(int(m.group(1).replace(",", "") + m.group(2).ljust(4, "0")) * (10**8 if m.group(3) == "조" else 1)), t)
    t = DEC.sub(lambda m: _num_ko(m.group(0)), t)
    return INT.sub(lambda m: "" if m.group(1) == "1" and m.group(2) else _sino(m.group(1).replace(",", "")), t)


def ease(t):
    t = re.sub(r"(?<=[가-힣][.?!])(?=[가-힣])", " ", t)  # '남았어요.이 법은' 이 한 문장으로 이어 읽히지 않게
    t = AUX.sub("", DAL.sub(r"\1달", t))
    return " ".join(_halve(x) for x in re.split(r"(?<=[.?!])\s+", t))


def speak(t: str) -> str:
    t = str(t or "")
    # ---- 1. 지우기 ----
    t = re.sub(r"\*\*|__|`", "", t)
    t = re.sub(r"\(\s*주\s*\)|㈜", "", t)  # (주)
    t = re.sub(r"US\s?\$", "$", t)
    # 한글 없는 영문 덧붙임 괄호는 말로 읽지 않는다: '수지 원료(TDM·NOM/NDM)와' -> '수지 원료와'
    t = re.sub(r"\s*[(（](?=[^()（）]*[A-Za-z])[^()（）가-힣]*[)）]", "", t)
    t = re.sub(r"https?://\S+|www\.\S+", " ", t)
    t = re.sub(r"rcpNo\s*[=:]?\s*\d*", " ", t, flags=re.I)
    t = re.sub(r"(?<!\d)\d{14}(?!\d)", " ", t)  # DART 접수번호
    if TAGS:
        alt = "|".join(map(re.escape, TAGS))
        t = re.sub(r"[\[【(]\s*(?:" + alt + r")\s*[\]】)]", " ", t)
    t = re.sub(r"[\[(]\s*s\d{1,2}(?:\s*[,/·]\s*s\d{1,2})*\s*[\])]", " ", t)  # 출처 표시 [s1], (s1, s2)
    t = re.sub(r"(?<![A-Za-z0-9])s\d{1,2}(?![A-Za-z0-9])", " ", t)
    # 종목코드: "알테오젠(196170)" -> "알테오젠", (KRX:005930), A005930
    t = re.sub(r"\(\s*(?:KRX|KOSPI|KOSDAQ|코스피|코스닥|A)?\s*:?\s*\d{6}\s*\)", "", t)
    t = re.sub(r"(?<![A-Za-z0-9])A\d{6}(?!\d)", "", t)
    t = re.sub(r"(?<![0-9])\d{6}(?![0-9])(?=\s*[·,)]|\s*$)", "", t)
    # ---- 2. 이름 정리 ----
    # 미국 회사 이름 꼬리 (Inc. 의 마침표가 문장 끝으로 읽히지 않게)
    t = re.sub(r",?\s*(?<![A-Za-z])(Inc|Corp|Ltd|Co|Corporation|Holdings? Ltd|plc|N\.V|S\.A\. de C\.V|S\.A)\.?(?=[\s,)은는이가을를의와과도]|$)", "", t)
    t = re.sub(r"\s*(?<![A-Za-z])(Class [A-C] )?(Common [Ss]tock|Ordinary Shares?|common stock)(?![A-Za-z])", "", t)
    t = re.sub(r"(?<=[A-Za-z.])\s+(?=" + KO_JOSA + ")", "", t)
    # 영어 낱말과 붙은 한글 띄우기. 'SK하이닉스'처럼 대문자 약어와 붙은 이름은 띄우면 0.2초 끊겨 들려서 그대로 둔다 (2026-12-23)
    t = re.sub(r"(?<=[a-z])(?<!%p)(?=[가-힣]{2})(?!" + KO_JOSA + ")", " ", t)
    t = re.sub(r"[가-힣]{5,}", lambda m: split_name(m.group(0)), t)
    # '한·미' 처럼 한 글자끼리 묶은 말은 붙여 읽는다
    t = re.sub(r"(?<![가-힣])([가-힣])[·ㆍ]([가-힣])(?![가-힣])", r"\1\2", t)
    # 문장 첫머리 이음말 뒤 쉼표는 읽지 않는다: '먼저, 비트코인이' -> '먼저 비트코인이'
    t = re.sub(r"(^|[.?!]\s+)(" + LEADS + r"),\s+", r"\1\2 ", t)
    # D-day: 'D-3' -> '3일 전' (엔진이 '디 마이너스'로 읽는다)
    t = re.sub(r"(?<![A-Za-z0-9])D-(\d{1,3})(?!\d)", lambda m: "하루 전" if m.group(1) == "1" else m.group(1) + "일 전", t)
    # ---- 3. 사전 낱말 (숫자가 든 Li2S·13F 도 숫자 규칙보다 먼저) ----
    for k, v in PHRASES.items():
        t = t.replace(k, v)
    for k in sorted(WORDS, key=len, reverse=True):
        t = re.sub(_wb(k), WORDS[k], t)
    for k, v in UNITS.items():
        t = re.sub(r"(\d)\s*" + re.escape(k) + r"(?![A-Za-z])", lambda m: m.group(1) + v, t)
    # ---- 4. 숫자 ----
    # 큰 금액: $1.2B -> 12억 달러, 1,234,567,890원 -> 12억 3,457만 원, 12,345억 -> 1조 2,345억
    t = re.sub(r"\$\s?(\d[\d.,]*)\s?(B|bn|billion|M|mn|million|K)(?![A-Za-z])",
               lambda m: _say(_f(m.group(1)) * {"b": 1e9, "m": 1e6, "k": 1e3}[m.group(2)[0].lower()]) + " 달러", t)
    t = re.sub(r"\$\s?(\d{1,3}(?:,\d{3}){2,})(?!\d|[.,]\d)", lambda m: _say(_f(m.group(1))) + " 달러", t)
    t = re.sub(r"(?<![\d.,])(\d{1,3}(?:,\d{3}){2,}|\d{9,})(?![\d.,])\s?원",
               lambda m: _say(_f(m.group(1))) + " 원" if _f(m.group(1)) >= 1e8 else m.group(0), t)
    t = re.sub(r"(?<![\d.,])(\d[\d,]{4,})(?![\d.,])\s?억",
               lambda m: _units(_f(m.group(1)) * 1e8) if _f(m.group(1)) >= 1e4 else m.group(0), t)
    # 천원·백만원·십억원 단위 금액: 53,690,767천원 -> 536억 9,076만 7천 원
    t = re.sub(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s?(천|백만|십억)\s?원",
               lambda m: _say(_f(m.group(1)) * {"천": 1e3, "백만": 1e6, "십억": 1e9}[m.group(2)]) + " 원", t)
    t = re.sub(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s?(천|백만|십억)\s?달러",
               lambda m: _say(_f(m.group(1)) * {"천": 1e3, "백만": 1e6, "십억": 1e9}[m.group(2)]) + " 달러", t)
    # 날짜: 2023.12.31 / 2023-12-31 -> 2023년 12월 31일, 2023.12 -> 2023년 12월
    t = re.sub(r"(?<![\d.])((?:19|20)\d{2})[.\-/](0?[1-9]|1[0-2])[.\-/](0?[1-9]|[12]\d|3[01])(?![\d%])\.?",
               lambda m: f"{m.group(1)}년 {int(m.group(2))}월 {int(m.group(3))}일", t)
    t = re.sub(r"(?<![\d.])((?:19|20)\d{2})[.\-](0?[1-9]|1[0-2])(?![\d%])", lambda m: f"{m.group(1)}년 {int(m.group(2))}월", t)
    t = re.sub(r"▲\s*(\d[\d.,]*)\s*%", r"\1퍼센트 상승", t)
    t = re.sub(r"▼\s*(\d[\d.,]*)\s*%", r"\1퍼센트 하락", t)
    for k, v in SYMBOLS.items():
        t = t.replace(k, v)
    # '-1.36%p로 줄었어요' -> '1.36퍼센트포인트 줄었어요' (부호와 '줄었다'가 겹치지 않게)
    t = re.sub(r"(?<![0-9A-Za-z_가-힣.])[+-](\d[\d.,]*)\s*(%p|%)\s*(?:으로|로)?\s*(?=" + MOVE + ")",
               lambda m: _num(m.group(1)) + ("퍼센트포인트 " if m.group(2) == "%p" else "퍼센트 "), t)
    # 퍼센트 포인트, 부호 붙은 퍼센트
    if SIGN_STYLE == "word":  # 사용자 선택(2026-12-18): '+2%' -> '2퍼센트 상승', '-5%' -> '5퍼센트 하락'
        t = re.sub(r"(?<![0-9A-Za-z_가-힣.])([+-])(\d[\d.,]*)\s*%p",
                   lambda m: _num(m.group(2)) + ("퍼센트포인트 상승" if m.group(1) == "+" else "퍼센트포인트 하락"), t)
    t = re.sub(r"(?<![0-9A-Za-z_가-힣.])([+-]?)(\d[\d.,]*)\s*%p", lambda m: _sign_word(m.group(1)) + _num(m.group(2)) + "퍼센트포인트", t)
    if SIGN_STYLE == "word":
        t = re.sub(r"(?<![0-9A-Za-z_가-힣.])([+-])(\d[\d.,]*)\s*%",
                   lambda m: _num(m.group(2)) + ("퍼센트 상승" if m.group(1) == "+" else "퍼센트 하락"), t)
    else:
        t = re.sub(r"(?<![0-9A-Za-z_가-힣.])([+-])(\d[\d.,]*)\s*%", lambda m: _sign_word(m.group(1)) + _num(m.group(2)) + "퍼센트", t)
    t = re.sub(r"(\d[\d.,]*)\s*%", lambda m: _num(m.group(1)) + "퍼센트", t)
    # 부호 붙은 그냥 숫자: "-120억" -> "마이너스 120억"
    t = re.sub(r"(?<![0-9A-Za-z_가-힣.~])([+-])(?=\d)", lambda m: _sign_word(m.group(1)), t)
    # 통화
    t = re.sub(r"\$\s?(\d[\d.,]*)\s?(억|만|조|천)?", lambda m: _num(m.group(1)) + (m.group(2) + " " if m.group(2) else "") + "달러", t)
    t = re.sub(r"(\d[\d.,]*)\s?(억|만|조)?\s?원(?:(?![가-힣])|(?=이|은|는|을|의|에|도|과|으로|까지|부터|보다|대|쯤|씩|정도|가량|짜리|어치))", lambda m: _num(m.group(1)) + (m.group(2) + " " if m.group(2) else "") + "원", t)
    t = re.sub(r"₩\s?(\d[\d.,]*)", lambda m: _num(m.group(1)) + "원", t)
    # 분기 3/4분기 -> 3분기, 날짜 12/03 -> 12월 3일
    t = re.sub(r"(?<![0-9])([1-4])/4\s*분기", r"\1분기", t)
    t = re.sub(r"(?<![0-9/])(\d{1,2})/(\d{1,2})(?![0-9/])", lambda m: f"{int(m.group(1))}월 {int(m.group(2))}일", t)
    # 기간: 1~9월 -> 1월부터 9월까지, 18일~20일 -> 18일부터 20일까지
    t = re.sub(r"(?<![\d.,])(\d{1,4})\s?(년|월|일|분기|시)?\s*[~∼]\s*(\d{1,4})\s?(년|월|일|분기|시)",
               lambda m: f"{m.group(1)}{m.group(2) or m.group(4)}부터 {m.group(3)}{m.group(4)}까지", t)
    # 범위: 3~5퍼센트 -> 3에서 5퍼센트, '12월 18일~' -> '12월 18일부터', '~3월' -> '3월까지'
    t = re.sub(r"(\d[\d.,]*\s?[가-힣]*)\s*[~∼]\s*(?=[\d마플])", r"\1에서 ", t)
    t = re.sub(r"(\d[\d.,]*\s?[가-힣]*)\s*[~∼](?=\s|$|[,.])", r"\1부터", t)
    t = re.sub(r"(^|[\s(,])[~∼]\s*(\d[\d.,]*\s?[가-힣]*)", r"\1\2까지", t)
    t = re.sub(r"[~∼]", "에서 ", t)
    # 0 -> 영: '악재 0건' 을 음성 엔진이 '공건'으로 읽는다. 0.5 같은 소수는 엔진이 '영 점 오'로 잘 읽어 그대로 둔다(2026-12-22)
    t = re.sub(r"(?<![\d.,])0(?![\d.,])(?=\s?[가-힣])", "영", t)
    t = re.sub(r"(?<![가-힣])영 원(?![가-힣])", "영원", t)
    # ---- 5. 구분자 -> 숨 쉴 자리, 끝맺음 ----
    # 화살표: 'A → B → C' -> 'A에서 C로' (처음과 끝만, 문장마다)
    if "→" in t:
        t = " ".join(", ".join(_arrow(c) for c in re.split(r",\s+", x)) for x in re.split(r"(?<=[.?!])\s+", t))
    t = re.sub(r"\.{3,}|…", "…", t)
    t = re.sub(r"…\s*$", ".", t)
    for k in sorted(BREATH, key=len, reverse=True):
        if k in ("—", "–"):
            t = re.sub(r"\s*" + re.escape(k) + r"\s*", BREATH[k], t)
        else:
            t = t.replace(k, BREATH[k])
    t = re.sub(r"[△■□◆◇●○※#@*_=+<>\\^]", " ", t)
    # 괄호: '솔라나(솔라나)' 처럼 겹치면 하나만, '악재(0건)보다' 처럼 바로 조사가 붙으면 그냥 띄우고,
    # 나머지 덧붙임은 쉼표로 숨 쉬고 읽는다
    t = re.sub(r"([가-힣A-Za-z]+)\s*[(（]\s*\1\s*[)）]", r"\1", t)
    # '플랜트(연산 500톤)를' -> '플랜트를, 연산 500톤,' (조사는 괄호 앞 낱말 것). 여섯 글자 안 되는 짧은 덧붙임('악재(0건)보다')은 그대로 이어 읽기
    t = re.sub(r"\s*[(（]([^()（）]{6,})[)）](" + JOSA_AFTER + r")(?![가-힣])", r"\2, \1,", t)
    t = re.sub(r"\s*[(（]([^()（）]*)[)）](?=[가-힣])", r" \1", t)
    t = re.sub(r"\s*[(（]\s*", ", ", t)
    t = re.sub(r"\s*[)）]", ", ", t)
    t = re.sub(r"[\[\]{}\"'‘’“”【】]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.?!])", r"\1", t)
    t = re.sub(r",(\s*,)+", ",", t)
    t = re.sub(r",\s*([.?!])", r"\1", t)
    t = re.sub(r"([.?!])(\s*[.,])+", r"\1", t)
    t = re.sub(r"^[,.\s]+|[,\s]+$", "", t)
    # 숫자+단위로 끝나는 말 끝맺기 (문장마다)
    if END:
        parts = re.split(r"(?<=[.?!])\s+", t)
        out = []
        for p in parts:
            body, mark = (p[:-1], p[-1]) if p and p[-1] in ".?!" else (p, "")
            if not mark or mark == ".":
                c = _close(body)
                if c != body:
                    p = c + "."
            out.append(p)
        t = " ".join(out)
    return say_num(ease(t))


def _signed(x):
    neg = x.startswith("-")
    return ("마이너스 " if neg else "플러스 " if x.startswith("+") else "") + _num(x.lstrip("+-"))


if __name__ == "__main__":
    import sys
    for s in sys.argv[1:] or ["악재 0건", "코스피 5,242 ▼5.01%, 나스닥 +0.34%", "XRP $0.8213 (-3.31%)", "알테오젠(196170) 181,900원"]:
        print(s, "=>", speak(s))


# ---------------------------------------------------------------------------
# 자연스럽게 이어 읽기 (2026-12-22, 사용자 견본 비교 뒤 결정)
# 음성 서버는 조각마다 앞 0.2초·뒤 0.9초 무음을 붙인다. 예전처럼 쉼표마다 나누면 0.3초로 정한 쉼이 실제로는 1.3초가 넘어
# 말이 뚝뚝 끊겼다. 그래서 문장 단위로만 나눠 읽고(쉼표는 엔진이 약 0.3초 쉼), 앞뒤 무음을 잘라 낸 뒤 정한 쉼만 넣는다.
# 문장 안에서 엔진이 끊는 자리도 smooth() 가 고르게 줄인다(2026-12-23).
# <break> 같은 SSML 태그는 이 통로에서 받아 주지 않는다(연결이 끊긴다).
# 모든 음성이 같은 값을 쓴다. 화면 sbPieces·relay/worker.js 와 숫자를 맞춘다.
RATE = "+3%"
RATE_LONG = "-2%"  # 나누지 못한 긴 문장(EASE_LEN 넘음)은 조금 천천히. 쉼표가 적은 긴 문장은 초당 글자 수가 10%쯤 많다 (2026-12-24)
PAUSE_COMMA, PAUSE_PARA = 0.26, 0.8
PAUSE_LONG = 0.32  # 나누지 못한 긴 문장(EASE_LEN 넘음)의 쉼표 쉼. 숨이 모자라면 뒤로 갈수록 몰아 읽는 것처럼 들린다 (2026-12-24)
LONG = 110  # 이보다 긴 문장만 쉼표에서 나눈다


def sent_pause(s):
    """문장 뒤 쉼. 늘 같으면 기계처럼 튕겨 들려서, 짧은 말 뒤는 짧게 긴 말 뒤는 조금 길게 쉰다 (2026-12-23)."""
    return 0.42 if len(s) < 20 else 0.5 if len(s) < 45 else 0.58


def smooth(pcm, long=False):
    """문장 안의 쉼을 고르게 (2026-12-23, 사용자 "단어 사이가 튕긴다"). pcm: 24kHz 16비트 모노 bytes.
    엔진은 '1.5퍼센트 | 내렸어요'처럼 쉼표가 없는 곳에서도 0.2초 넘게 끊는다. 쉼표 없는 끊김(0.25초 아래)은 0.13초로,
    쉼표 쉼은 0.26초로 줄인다(긴 문장은 숨 쉴 틈을 남겨 0.18·0.32초). 조용한 구간의 한가운데만 덜어 내므로 말소리는 건드리지 않는다."""
    x = array("h", pcm)
    w, n = 240, len(x) // 240  # 0.01초 칸
    quiet = [max(x[i * w:(i + 1) * w]) < 130 and min(x[i * w:(i + 1) * w]) > -130 for i in range(n)]
    out, last, i = array("h"), 0, 0
    while i < n:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j < n and quiet[j]:
            j += 1
        keep = (32 if long else 26) if j - i > 25 else (18 if long else 13)
        if i > 0 and j < n and j - i > keep:  # 앞뒤 끝은 그대로
            a, b = (i + keep // 2) * w, (j - (keep - keep // 2)) * w
            out += x[last:a]
            last = b
        i = j
    out += x[last:]
    return out.tobytes()


def pieces(text):
    """글 -> [(문장, 뒤에 둘 쉼 초)]. 아주 긴 문장만 쉼표에서 나누고, 천 단위 쉼표(5,242)에서는 나누지 않는다."""
    out = []
    for s in (x.strip() for x in re.split(r"(?<=[.?!])\s+", (text or "").strip())):
        if not s:
            continue
        buf = ""
        if len(s) > LONG:
            for p in re.split(r"(?<=,)\s+", s):
                if buf and len(buf) + len(p) + 1 > LONG:
                    out.append((buf, PAUSE_LONG))
                    buf = p
                else:
                    buf = f"{buf} {p}".strip()
        out.append((buf or s, sent_pause(buf or s)))
    return out


# 앞뒤 무음만 자른다. 말끝이 잘리지 않게 조금 남긴다.
TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.04,areverse,"
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.06,areverse")


END_LINE = "오늘 브리핑은 여기까지예요."  # 화면 BRIEF_END 와 같은 말 (2026-12-22 사용자 요청)


def closing(paras):
    """끝인사가 없는 대본에 끝인사를 붙인다. 끝난 줄 모르게 뚝 끊기지 않게."""
    return paras if len(paras) and "여기까지" in paras[-1] else [*paras, END_LINE]


async def paced(paras, path, voice, para_gaps=None, sem=None, prep=None):
    """문단 목록을 문장마다 읽어 path 에 mp3 로 저장하고, 문단마다 시작 시각(초)을 돌려준다.
    para_gaps: 문단 i 뒤의 쉼 (없으면 PAUSE_PARA). prep: 글을 음성용으로 바꾸는 함수 (기본 speak).
    ffmpeg 이 없으면 한 번에 읽는다."""
    import asyncio
    import shutil
    import subprocess
    import tempfile
    import wave
    import edge_tts

    prep = prep or speak
    if isinstance(paras, str):
        paras = [paras]
    paras = closing(paras)
    sem = sem or asyncio.Semaphore(4)

    async def say(t, p):
        async with sem:
            for i in range(3):
                try:
                    await edge_tts.Communicate(t, voice, rate=RATE_LONG if len(t) > EASE_LEN else RATE).save(str(p))
                    if Path(p).stat().st_size > 0:
                        return
                except Exception as e:  # 잠깐 끊기면 다시
                    print("tts retry", e)
                await asyncio.sleep(2 + i * 2)
            raise RuntimeError("tts failed: " + t[:30])

    if not shutil.which("ffmpeg"):
        await say(prep(" ".join(paras)), path)
        return [0.0] * len(paras)

    def to_wav(src, dst, trim):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), *(["-af", TRIM] if trim else []),
                        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)], check=True)
        with wave.open(str(dst)) as w:
            return w.readframes(w.getnframes())

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        plan = []  # (파일, 쉼, 문단 번호, 글)
        for k, para in enumerate(paras):
            ps = [x for x in pieces(prep(para)) if re.search(r"[가-힣A-Za-z0-9]", x[0])]  # 부호만 남은 조각은 읽을 것이 없다
            for j, (t, gap) in enumerate(ps):
                if j == len(ps) - 1:
                    gap = para_gaps[k] if para_gaps and k < len(para_gaps) else PAUSE_PARA
                plan.append((td / f"{len(plan)}.mp3", gap, k, t))
        if not plan:
            raise RuntimeError("tts: 읽을 글이 없음")
        await asyncio.gather(*(say(t, p) for p, _, _, t in plan))
        pcm, starts = bytearray(), {}
        for i, (p, gap, k, t) in enumerate(plan):
            starts.setdefault(k, round(len(pcm) / 48000, 2))
            b = to_wav(p, td / "x.wav", True)
            if len(b) < 48000 * 0.03 * len(t.replace(" ", "")):  # 말까지 잘려 나갔으면 원래 소리를 쓴다
                b = to_wav(p, td / "x.wav", False)
            pcm += smooth(b, len(t) > EASE_LEN)
            if i < len(plan) - 1:
                pcm += bytes(int(gap * 24000) * 2)
        with wave.open(str(td / "all.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
            w.writeframes(bytes(pcm))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(td / "all.wav"), "-b:a", "64k", str(path)], check=True)
    # 읽을 글이 없는 문단은 다음 문단의 시작을 쓴다
    end = max(starts.values())
    return [min((v for q, v in starts.items() if q >= k), default=end) for k in range(len(paras))]
