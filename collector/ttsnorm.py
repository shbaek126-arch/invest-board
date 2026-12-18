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
"""
import json
import re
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
RULES_VER = "5"
TTS_NORM_VER = f"{RULES_VER}:{LEX.get('version', '0')}"

WORDS = LEX.get("words", {})
DIG = "영일이삼사오육칠팔구"

# 긴 회사 이름 띄어 읽기 (2026-12-07): '이수스페셜티케미컬'처럼 붙은 긴 이름은 음성 엔진이 한 낱말로 몰아 빨리 읽는다.
# 회사 이름 끝에 자주 붙는 말 앞에서 띄어 주면 또박또박 읽는다. 긴 것부터 맞춘다.
SUFFIX = sorted(LEX.get("name_suffixes", []), key=len, reverse=True)
JOSA = tuple(LEX.get("josa", []))


def split_name(word):
    """붙은 긴 한글 낱말을 회사 이름 끝말 앞에서 띄운다. '이수스페셜티케미컬은' -> '이수 스페셜티 케미컬은'"""
    core, josa = word, ""
    for j in JOSA:
        if word.endswith(j) and len(word) - len(j) >= 5:
            core, josa = word[: -len(j)], j
            break
    if len(core) < 5:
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


def long_words(t):
    """띄어 읽어도 아직 긴(다섯 글자 넘는) 한글 낱말·영어 이름 수 -> 그 조각은 조금 더 천천히 읽는다."""
    n = sum(1 for w in re.findall(r"[가-힣]+", t) if len(w) >= 6)
    n += len(re.findall(r"[A-Za-z]{2,}(?:\s+[A-Z][A-Za-z]+){1,}", t))
    return n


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
    """(예비) '1,234.56' -> '천이백삼십사 점 오육'"""
    txt = txt.replace(",", "")
    if "." in txt:
        a, b = txt.split(".", 1)
        b = b.rstrip("0")
        return _sino(a or 0) + (" 점 " + " ".join(DIG[int(c)] for c in b) if b else "")
    return _sino(txt)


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
KO_JOSA = r"(은|는|이|가|을|를|의|와|과|도|로|에)(?![가-힣])"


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
    # 영어와 한글이 붙은 이름 띄우기: 'HD현대마린솔루션' -> 'HD 현대마린솔루션'
    t = re.sub(r"(?<=[A-Za-z])(?=[가-힣]{2})(?!" + KO_JOSA + ")", " ", t)
    t = re.sub(r"[가-힣]{5,}", lambda m: split_name(m.group(0)), t)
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
    t = re.sub(r"\$\s?(\d[\d.,]*)\s?(억|만|조|천)?", lambda m: _num(m.group(1)) + (m.group(2) or "") + " 달러", t)
    t = re.sub(r"(\d[\d.,]*)\s?(억|만|조)?\s?원(?![가-힣])", lambda m: _num(m.group(1)) + (m.group(2) or "") + " 원", t)
    t = re.sub(r"₩\s?(\d[\d.,]*)", lambda m: _num(m.group(1)) + " 원", t)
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
    # 0 -> 영: '악재 0건' 을 음성 엔진이 '공건'으로 읽는다. 단위·한글 앞 홀로 선 0, 0.5 같은 소수
    t = re.sub(r"(?<![\d.,])0\.(\d+)", lambda m: "영점" + "".join(DIG[int(c)] for c in m.group(1)), t)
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
    return t


def _signed(x):
    neg = x.startswith("-")
    return ("마이너스 " if neg else "플러스 " if x.startswith("+") else "") + _num(x.lstrip("+-"))


if __name__ == "__main__":
    import sys
    for s in sys.argv[1:] or ["악재 0건", "코스피 5,242 ▼5.01%, 나스닥 +0.34%", "XRP $0.8213 (-3.31%)", "알테오젠(196170) 181,900원"]:
        print(s, "=>", speak(s))


# ---------------------------------------------------------------------------
# 고른 속도로 읽기 (2026-12-06)
# 긴 글을 한 번에 음성 엔진에 넣으면 문장이 길어질수록 말이 빨라지고, 쉼표에서 거의 쉬지 않는다.
# 그래서 문장마다(긴 문장은 쉼표마다) 따로 읽고, 사이에 정해 둔 길이의 쉼을 넣어 잇는다.
PAUSE_COMMA, PAUSE_SENT, PAUSE_PARA = 0.3, 0.42, 0.75
LONG = 14  # 이보다 긴 문장은 쉼표마다 나눠 읽는다 (엔진이 쉼표에서 거의 쉬지 않아서, 2026-12-07)


def pieces(text):
    """글 -> [(조각, 뒤에 둘 쉼 초)]. 소수점(4.3)과 천 단위 쉼표(5,242)에서는 나누지 않는다."""
    out = []
    sents = [s.strip() for s in re.split(r"(?<=[.?!])\s+", (text or "").strip()) if s.strip()]
    for s in sents:
        parts = [s]
        if len(s) > LONG:
            parts = [p.strip() for p in re.split(r"(?<=[^\d]),\s+|(?<=\d),\s+(?=\D)", s) if p.strip()]
            # 너무 짧은 조각은 앞 조각에 붙인다 ('먼저,' 같은 것)
            merged = []
            for p in parts:
                if merged and (len(p) < 6 or len(merged[-1]) < 6):
                    merged[-1] = merged[-1] + ", " + p
                else:
                    merged.append(p)
            parts = merged
        for i, p in enumerate(parts):
            if i < len(parts) - 1:
                out.append((p + ",", PAUSE_COMMA))
            else:
                out.append((p, PAUSE_SENT))
    return out


async def paced(paras, path, voice, rate="+6%", para_gaps=None, sem=None, prep=None):
    """문단 목록을 고른 속도로 읽어 path 에 mp3 로 저장하고, 문단마다 시작 시각(초)을 돌려준다.
    para_gaps: 문단 i 뒤의 쉼 (없으면 PAUSE_PARA). prep: 글을 음성용으로 바꾸는 함수 (기본 speak).
    ffmpeg 이 없으면 예전처럼 한 번에 읽는다."""
    import asyncio
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    import edge_tts

    prep = prep or speak
    if isinstance(paras, str):
        paras = [paras]
    sem = sem or asyncio.Semaphore(4)

    base = int(re.sub(r"[^\d-]", "", rate) or 0)

    def rate_for(t):
        """음성 엔진은 문장이 길수록 빨리 읽는다. 긴 조각은 조금 늦춰 전체 빠르기를 고르게 맞춘다."""
        n = len(t.replace(" ", ""))
        r = round(base - max(0, n - 18) * 0.35 - long_words(t) * 4 - (3 if re.search(r"[가-힣]+ [가-힣]+ [가-힣]+", t) and len(t) < 25 else 0))
        return f"{max(r, base - 12):+d}%"

    async def say(t, p, whole=False):
        async with sem:
            for i in range(3):
                try:
                    await edge_tts.Communicate(t, voice, rate=rate if whole else rate_for(t)).save(str(p))
                    if Path(p).stat().st_size > 0:
                        return
                except Exception as e:  # 잠깐 끊기면 다시
                    print("tts retry", e)
                await asyncio.sleep(2 + i * 2)
            raise RuntimeError("tts failed: " + t[:30])

    if not shutil.which("ffmpeg"):
        await say(prep(" ".join(paras)), path, whole=True)
        return [0.0] * len(paras)

    def dur(p):
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                           capture_output=True, text=True)
        return float(r.stdout.strip() or 0)

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        plan = []  # (파일, 쉼, 문단 번호)
        for k, para in enumerate(paras):
            ps = pieces(prep(para))
            for j, (t, gap) in enumerate(ps):
                if j == len(ps) - 1 and k < len(paras) - 1:
                    gap = (para_gaps or {}).get(k, PAUSE_PARA) if isinstance(para_gaps, dict) else \
                        (para_gaps[k] if para_gaps and k < len(para_gaps) else PAUSE_PARA)
                elif j == len(ps) - 1:
                    gap = 0
                plan.append((td / f"{len(plan)}.mp3", gap, k, t))
        await asyncio.gather(*(say(t, p) for p, _, _, t in plan))
        gaps = {}
        lst, starts, clock, seen = [], [], 0.0, set()
        for p, gap, k, _ in plan:
            if k not in seen:
                seen.add(k)
                starts.append(round(clock, 2))
            lst.append(f"file '{p}'\n")
            clock += dur(p)
            if gap:
                g = gaps.get(gap)
                if not g:
                    g = gaps[gap] = td / f"gap{len(gaps)}.mp3"
                    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", str(gap), "-i",
                                    "anullsrc=r=24000:cl=mono", "-b:a", "48k", str(g)], check=True)
                lst.append(f"file '{g}'\n")
                clock += gap
        (td / "list.txt").write_text("".join(lst))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(td / "list.txt"),
                        "-ar", "24000", "-ac", "1", "-b:a", "64k", str(path)], check=True)
    return starts
