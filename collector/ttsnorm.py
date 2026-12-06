"""음성 합성 전에 숫자 주변 기호·단위·영문 약어를 자연스러운 한국어 구어체로 바꾼다 (2026-12-04).

모든 음성(뉴스·종목 감시·수출입·보이토스 브리핑)이 이 함수를 거친다.
    from ttsnorm import speak
    edge_tts.Communicate(speak(text), VOICE, ...)
"""
import re

# 영문 약어·티커 → 읽는 소리
WORDS = {
    "XRP": "엑스알피", "XRPL": "엑스알피 레저", "BTC": "비트코인", "ETH": "이더리움", "SOL": "솔라나",
    "ETF": "이티에프", "ETFs": "이티에프", "AI": "에이아이", "FOMC": "에프오엠씨", "Fed": "연준", "FED": "연준",
    "CPI": "소비자물가지수", "PCE": "개인소비지출 물가", "GDP": "지디피", "IPO": "기업공개", "M&A": "인수합병",
    "CEO": "최고경영자", "SEC": "미국 증권거래위원회", "FDA": "미국 식품의약국", "DART": "다트", "KRX": "한국거래소",
    "VIX": "빅스", "RSI": "알에스아이", "OBV": "오비브이", "CMF": "씨엠에프", "USDT": "테더", "USDC": "유에스디씨",
    "RLUSD": "알엘유에스디", "S&P": "에스앤피", "NASDAQ": "나스닥", "KOSPI": "코스피", "KOSDAQ": "코스닥",
    "PLUG": "플러그 파워", "SC": "에스씨", "ADC": "에이디씨", "HBM": "에이치비엠", "EV": "전기차", "ESS": "이에스에스",
    "USD": "미국 달러", "KRW": "원화", "YoY": "작년 같은 달보다", "QoQ": "지난 분기보다", "MoM": "지난달보다",
}
DIG = "영일이삼사오육칠팔구"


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


def speak(t: str) -> str:
    t = t or ""
    # 종목코드(6자리)와 괄호 속 코드: "알테오젠(196170)" -> "알테오젠"
    t = re.sub(r"\(\s*\d{6}\s*\)", "", t)
    t = re.sub(r"\b\d{6}\b(?=\s*[·,)]|\s*$)", "", t)
    # 등락 기호
    t = re.sub(r"▲\s*(\d[\d.,]*)\s*%", r"\1퍼센트 상승", t)
    t = re.sub(r"▼\s*(\d[\d.,]*)\s*%", r"\1퍼센트 하락", t)
    t = t.replace("▲", " 상승 ").replace("▼", " 하락 ").replace("↑", " 상승").replace("↓", " 하락")
    # 퍼센트 포인트, 부호 붙은 퍼센트
    t = re.sub(r"([+-]?\d[\d.,]*)\s*%p", lambda m: _signed(m.group(1)) + "퍼센트포인트", t)
    # "+6.6%" -> "6.6퍼센트 상승", "-3.3%" -> "3.3퍼센트 하락" (말로 들을 때 더 자연스럽다)
    t = re.sub(r"(?<![\w.])([+-])(\d[\d.,]*)\s*%", lambda m: _num(m.group(2)) + ("퍼센트 상승" if m.group(1) == "+" else "퍼센트 하락"), t)
    t = re.sub(r"(\d[\d.,]*)\s*%", lambda m: _num(m.group(1)) + "퍼센트", t)
    # 통화
    t = re.sub(r"\$\s?(\d[\d.,]*)\s?(억|만|조|천)?", lambda m: _num(m.group(1)) + (m.group(2) or "") + " 달러", t)
    t = re.sub(r"(\d[\d.,]*)\s?(억|만|조)?\s?원\b", lambda m: _num(m.group(1)) + (m.group(2) or "") + " 원", t)
    t = re.sub(r"₩\s?(\d[\d.,]*)", lambda m: _num(m.group(1)) + " 원", t)
    # 날짜 12/03 -> 12월 3일
    t = re.sub(r"\b(\d{1,2})/(\d{1,2})\b", lambda m: f"{int(m.group(1))}월 {int(m.group(2))}일", t)
    # 영문 약어
    for k in sorted(WORDS, key=len, reverse=True):
        t = re.sub(r"(?<![A-Za-z])" + re.escape(k) + r"(?![A-Za-z])", WORDS[k], t)
    # 남은 기호
    t = t.replace("·", ", ").replace("→", "에서 ").replace("~", "에서 ").replace("&", " 앤 ")
    t = re.sub(r"[△■□◆◇●○※#@*_=+<>|/\\^…]", " ", t)
    t = re.sub(r"[()\[\]{}\"'‘’“”]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _signed(x):
    neg = x.startswith("-")
    return ("마이너스 " if neg else "플러스 " if x.startswith("+") else "") + _num(x.lstrip("+-"))


if __name__ == "__main__":
    for s in ["코스피 5,242 ▼5.01%, 나스닥 +0.34%", "XRP $0.8213 (-3.31%)", "알테오젠(196170) 181,900원", "ETF 유입 1,234억 원, 12/03 급락 -8.3%"]:
        print(s, "=>", speak(s))


# ---------------------------------------------------------------------------
# 고른 속도로 읽기 (2026-12-06)
# 긴 글을 한 번에 음성 엔진에 넣으면 문장이 길어질수록 말이 빨라지고, 쉼표에서 거의 쉬지 않는다.
# 그래서 문장마다(긴 문장은 쉼표마다) 따로 읽고, 사이에 정해 둔 길이의 쉼을 넣어 잇는다.
PAUSE_COMMA, PAUSE_SENT, PAUSE_PARA = 0.22, 0.38, 0.7
LONG = 40  # 이보다 긴 문장은 쉼표에서 나눠 읽는다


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
                if merged and (len(p) < 10 or len(merged[-1]) < 10):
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
        r = round(base - max(0, n - 18) * 0.35)
        return f"{max(r, base - 10):+d}%"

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
