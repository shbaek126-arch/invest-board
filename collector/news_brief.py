"""투자·일반 뉴스 카테고리별 음성 브리핑 (AI 없이, 무료).

최근 몇 시간 기사에서 여러 곳이 함께 다룬 소식을 골라 읽을 문장을 만들고,
edge-tts(분석 탭과 같은 선희 목소리)로 mp3를 만든다.
- 문장·목록: docs/news_brief.json (main 브랜치)
- mp3: --out 폴더 (워크플로가 'audio' 브랜치에 덮어써 올린다. 기록이 쌓이지 않게)
"""
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from ttsnorm import speak  # noqa: E402
import argparse
import asyncio
import json
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "docs"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
VOICE = os.environ.get("BRIEF_VOICE", "ko-KR-SunHiNeural")
RAW = "https://raw.githubusercontent.com/shbaek126-arch/invest-board/audio"
INVEST = ["국내주식", "미국주식", "가상자산"]
GEN = ["경제", "부동산", "정치", "사회", "국제", "IT·과학", "문화·생활"]
# 페이지의 카테고리 키, 이름, 파일 이름
CATS = [("all", "투자 전체", "all"), ("breaking", "속보", "breaking"), ("국내주식", "국내주식", "kr"),
        ("미국주식", "미국주식", "us"), ("가상자산", "가상자산", "crypto"), ("gen", "일반 전체", "gen"),
        ("경제", "경제", "econ"), ("부동산", "부동산", "estate"), ("정치", "정치", "politics"),
        ("사회", "사회", "society"), ("국제", "국제", "world"), ("IT·과학", "IT·과학", "it"),
        ("문화·생활", "문화·생활", "life"), ("every", "투자와 일반 모든", "every")]
# 뉴스 '분야' 줄과 같은 분야·낱말 (docs/index.html 의 TOPICS 와 똑같이 맞춰 두세요)
TOPICS = [
    ('반도체', 'semi', r"반도체|HBM|D램|DRAM|낸드|NAND|파운드리|하이닉스|삼성전자|엔비디아|TSMC|마이크론|웨이퍼|칩 "),
    ('AI', 'ai', r"\bAI\b|인공지능|챗GPT|ChatGPT|오픈AI|OpenAI|생성형|데이터센터|LLM"),
    ('2차전지', 'battery', r"2차전지|이차전지|배터리|양극재|음극재|전해질|분리막|리튬|에코프로|LG에너지솔루션|LG엔솔|삼성SDI|SK온|포스코퓨처엠|엘앤에프"),
    ('전고체 배터리', 'solidstate', r"전고체"),
    ('수소', 'hydrogen', r"수소|연료전지"),
    ('로봇', 'robot', r"로봇|휴머노이드"),
    ('조선·방산', 'ship', r"조선|방산|방위산업|함정|잠수함|LNG선|K9|K2전차|천무|한화에어로|한화오션|HD현대중공업|LIG넥스원"),
    ('원전·전력', 'nuclear', r"원전|원자력|SMR|소형모듈원자로|변압기|전력망|전력기기|송전|두산에너빌리티"),
    ('바이오', 'bio', r"바이오|제약|신약|임상|FDA|항체|셀트리온|알테오젠|비만치료제"),
    ('자동차·전기차', 'auto', r"자동차|전기차|현대차|기아|테슬라|자율주행|완성차"),
    ('우주항공', 'space', r"우주항공|우주산업|우주청|우주선|우주발사|항공우주|위성|발사체|누리호|스페이스X|SpaceX|항공기"),
    ('게임·콘텐츠', 'game', r"게임|엔터|K팝|K-팝|드라마|웹툰|넷플릭스|하이브"),
    ('금융·핀테크', 'fin', r"은행|증권사|보험|핀테크|금융지주|스테이블코인|토큰증권|STO"),
    ('소비·유통', 'consumer', r"유통(?!량)|식품|화장품|면세|편의점|백화점|이커머스|쿠팡"),
    ('통신·보안', 'telecom', r"통신|5G|6G|보안|해킹|SK텔레콤|KT|LG유플러스"),
    ('건설·부동산', 'build', r"건설|부동산|분양|재건축|아파트|PF"),
]
TOPIC_RX = {n: re.compile(r.replace(r"\b", "(?<![A-Za-z])", 1).replace(r"\b", "(?![A-Za-z])", 1) if r.startswith(r"\b") else r) for n, _, r in TOPICS}
ORD = ["첫 번째", "두 번째", "세 번째", "네 번째", "다섯 번째", "여섯 번째"]
# 소식을 이어 갈 때 쓰는 말 (번호만 세면 딱딱하게 들려서, 2026-12-06)
LINK = ["먼저", "이어서", "다음은", "또", "그리고", "마지막으로"]
# 신문 제목 끝말 -> 말로 하는 끝맺음 (제목을 그대로 읽으면 뚝 끊겨 들린다)
ENDS = [("하회", "아래로 내려왔어요"), ("상회", "위로 올라섰어요"), ("돌파", "넘어섰어요"), ("붕괴", "아래로 무너졌어요"),
        ("급등", "크게 올랐어요"), ("급락", "크게 내렸어요"), ("상승", "올랐어요"), ("하락", "내렸어요"),
        ("반등", "다시 올랐어요"), ("기록", "기록했어요"), ("발표", "발표했어요"), ("추진", "추진한대요"),
        ("검토", "검토한대요"), ("전망", "이라는 전망이 나왔어요"), ("우려", "라는 우려가 나왔어요"), ("선언", "선언했어요"),
        ("확정", "확정됐어요"), ("출시", "출시했어요"), ("체결", "체결했어요"), ("합의", "합의했어요"), ("승인", "승인됐어요"),
        ("회복", "회복했어요"), ("유입", "들어왔어요"), ("증가", "늘었어요"), ("감소", "줄었어요"), ("연기", "미뤘어요"),
        ("철회", "철회했어요"), ("거절", "거절했어요"), ("사망", "숨졌어요"), ("인상", "올렸어요"), ("인하", "내렸어요"), ("동결", "동결했어요"), ("경고", "경고했어요"), ("공개", "공개했어요")]
# 목록에 섞여 들어오는 읽을 가치 없는 제목
JUNK = re.compile(r"^(많이 본 뉴스|뉴스데스크|주요 뉴스|오늘의 뉴스|헤드라인)$")
WHALE = re.compile(r"^[\d,.]+\s*[A-Z]{2,6}\s*이체")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")
HANJA = {"李": "이 ", "尹": "윤 ", "韓": "한국", "美": "미국", "中": "중국", "日": "일본", "北": "북한", "英": "영국", "獨": "독일",
         "比": " 대비", "發": "발", "證": "증권", "銀": "은행", "株": "주식", "與": "여당", "野": "야당", "靑": "청와대", "軍": "군",
         "前": "전", "新": "신", "大": "대", "反": "반", "親": "친", "社": "사", "外": "외", "↑": " 상승"}
STOP = set("속보 단독 종합 영상 포토 사진 오늘 내일 어제 관련 기자 뉴스 지난 이번 대한 위해 따라 이후 오전 오후".split())


def pick(key, items):
    if key == "breaking":
        return [i for i in items if i.get("breaking")]
    if key == "all":
        return [i for i in items if i.get("market") in INVEST]
    if key == "gen":
        return [i for i in items if i.get("market") not in INVEST]
    if key == "every":
        return items
    return [i for i in items if i.get("market") == key]


def clean_title(t):
    t = EMOJI.sub("", unicodedata.normalize("NFKC", t or ""))
    t = re.sub(r"^\s*[\[【<(]\s*(속보|단독|종합|영상|포토|1보|2보|상보)[^\]】>)]*[\]】>)]\s*", "", t or "")
    for _ in range(2):
        t = re.sub(r"^\s*[\[【<][^\]】>]{1,14}[\]】>]\s*", "", t)
    t = re.sub(r"\s*[\[【][^\]】]*[\]】]?\s*$", "", t).strip().strip("[]【】")
    for k, v in HANJA.items():
        t = t.replace(k, v)
    t = re.sub(r"(\d)\s?m2\b", r"\1제곱미터", t).replace("㎡", "제곱미터").replace("↑", " 상승").replace("↓", " 하락")
    t = re.sub(r"\s*[\[(](종합|상보|영상|포토)\d*[\])]\s*", " ", t)
    t = t.replace("…", ", ").replace("...", ", ").replace("‥", ", ").replace(" / ", ", ")
    t = re.sub(r"[\"“”'‘’「」『』]", "", t)
    return re.sub(r"\s+", " ", t).strip(" ,")


def readable(t):
    """소리 내어 읽을 만한 제목인지: 영어 제목·고래 이체 알림·'많이 본 뉴스' 같은 것은 뺀다."""
    t = clean_title(t)
    if len(t) < 6 or JUNK.match(t) or WHALE.match(t):
        return False
    ko = len(re.findall(r"[가-힣]", t))
    return ko >= 4 and ko / max(1, len(re.sub(r"[\s\d.,%$]", "", t))) >= 0.4


def has_batchim(c):
    return "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 > 0


TAILS = ["소식이에요", "기사가 나왔어요", "보도도 있어요"]


def spoken(t, k=0):
    """신문 제목을 말하는 문장으로 바꾼다 (2026-12-06).
    '비트코인 4만 6천 달러 하회' -> '비트코인 4만 6천 달러 아래로 내려왔어요.'
    '…난제도 풀었다' -> '…난제도 풀었다는 소식이에요.'
    그 밖의 명사형 제목 -> '…이라는 기사가 나왔어요.' (끝말을 돌아가며 써서 같은 말이 되풀이되지 않게)"""
    t = re.sub(r"\s*,\s*", ", ", t.rstrip(" .,!")).replace("?,", "?")
    tail = TAILS[k % len(TAILS)]
    if t.endswith("?"):
        return f"{t.rstrip('?')}, 이런 질문을 다룬 기사도 있어요."
    last = t.split(", ")[-1]
    for w, say in ENDS:
        if last.endswith(" " + w) or (last.endswith(w) and len(last) > len(w) + 2):
            head = t[: -len(w)].rstrip()
            if say.startswith(("이라", "라")):
                return f"{head}{'이라' if has_batchim(head[-1]) else '라'}{say.split('라', 1)[1]}."
            return f"{head} {say}."
    if re.search(r"(습니다|어요|아요|해요|예요|이에요)$", t):
        return t + "."
    if t.endswith("다"):
        return f"{t}는 {tail}."
    if re.search(r"[은는]$", t):
        return f"{t}, 이런 내용이에요."
    c = t[-1]
    if "가" <= c <= "힣" and c not in "려져해돼와워나서고어아게지":
        return f"{t}{'이라는' if has_batchim(c) else '라는'} {tail}."
    return f"{t}, 이런 소식이에요."


def talk(s):
    """기사 요약의 글말 끝맺음(~했다)을 말하는 끝맺음(~했어요)으로."""
    for a, b in (("했다.", "했어요."), ("됐다.", "됐어요."), ("였다.", "였어요."), ("었다.", "었어요."), ("았다.", "았어요."),
                 ("이다.", "이에요."), ("한다.", "한대요."), ("된다.", "된대요."), ("있다.", "있어요."), ("없다.", "없어요."),
                 ("밝혔다.", "밝혔어요."), ("나타났다.", "나타났어요.")):
        if s.endswith(a):
            return s[: -len(a)] + b
    return s


def words(t):
    return {w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", t) if w not in STOP}


def first_sentence(s, title):
    s = re.sub(r"\s+", " ", s or "").strip()
    if not s:
        return ""
    s = re.split(r"(?<=[다요])\.\s|(?<=[.!?])\s", s)[0].strip()
    if len(s) < 15 or len(s) > 110:
        return ""
    if len(words(s) & words(title)) >= max(3, len(words(title)) * 0.7):
        return ""  # 제목을 되풀이하는 요약은 뺀다
    s = clean_title(s)
    return s + "." if s.endswith(("다", "요")) else s if s.endswith(".") else ""


def stories(items, n):
    """비슷한 제목을 묶고, 여러 매체가 다룬 소식·속보·최신 순으로 고른다."""
    groups = []
    for it in sorted(items, key=lambda x: x["time"], reverse=True):
        w = words(it["title"])
        for g in groups:
            inter = len(w & g["w"])
            if inter >= 3 or (w and inter / len(w | g["w"]) >= 0.34):
                g["items"].append(it)
                g["srcs"].add(it.get("source"))
                break
        else:
            groups.append({"w": w, "items": [it], "srcs": {it.get("source")}})
    for g in groups:
        newest = datetime.fromisoformat(g["items"][0]["time"])
        g["score"] = len(g["srcs"]) * 2 + len(g["items"]) * 0.5 + (2 if any(i.get("breaking") for i in g["items"]) else 0) \
            - (NOW - newest).total_seconds() / 3600 * 0.3
    groups.sort(key=lambda g: g["score"], reverse=True)
    return groups[:n]


def hour_ko(dt):
    h = dt.hour
    return f"{'오전' if h < 12 else '오후'} {h if h <= 12 else h - 12 or 12}시"


def build(key, label, items, pool=None):
    pool = pick(key, items) if pool is None else pool
    hours = 3
    sel = [i for i in pool if NOW - datetime.fromisoformat(i["time"]) < timedelta(hours=3)]
    if len(sel) < 6:
        hours = 12
        sel = [i for i in pool if NOW - datetime.fromisoformat(i["time"]) < timedelta(hours=12)]
    if len(sel) < 3 and pool is not None and key.startswith("t:"):
        hours = 24
        sel = [i for i in pool if NOW - datetime.fromisoformat(i["time"]) < timedelta(hours=24)]
    if not sel:
        return None
    n = 6 if key in ("all", "gen", "every") else 5
    # 영어·알림성 제목을 빼고, 같은 이야기가 두 번 나오지 않게 한다
    gs, seen = [], {}
    for g in stories([i for i in sel if readable(i["title"])], n + 6):
        w = words(speak(clean_title(g["items"][0]["title"])))
        if len(w & set(seen)) >= 2 or any(seen.get(x, 0) >= 2 for x in w):
            continue  # 같은 이야기, 또는 같은 낱말(예: 비트코인)이 벌써 두 번 나왔으면 건너뛴다
        for x in w:
            seen[x] = seen.get(x, 0) + 1
        gs.append(g)
        if len(gs) == n:
            break
    now = NOW.astimezone(KST)
    hw = {3: "세", 12: "열두", 24: "스물네"}[hours]
    lines = [f"{label} 뉴스예요. 최근 {hw} 시간 동안 기사가 {len(sel)}건 나왔는데, 여러 곳에서 다룬 소식 위주로 짚어 볼게요."
             if len(gs) > 1 else f"{label} 뉴스예요. 최근 {hw} 시간 동안 기사가 {len(sel)}건 나왔어요."]
    out, said_brk = [], False
    for k, g in enumerate(gs):
        lead = g["items"][0]
        t = clean_title(lead["title"])
        extra = first_sentence(lead.get("summary"), lead["title"])
        many = f" 매체 {len(g['srcs'])}곳이 함께 다뤘어요." if len(g["srcs"]) >= 3 else ""
        brk = "속보로 들어온 소식인데요, " if lead.get("breaking") and key != "breaking" and not said_brk else ""
        said_brk = said_brk or bool(brk)
        lead_in = LINK[-1] if k == len(gs) - 1 and k > 1 else LINK[min(k, 4)]
        lines.append(f"{lead_in}, {brk}{spoken(t, k)}{many}{(' ' + talk(extra)) if extra else ''}")
        out.append({"title": lead["title"], "source": lead.get("source"), "url": lead.get("url"), "n": len(g["items"])})
    lines.append("여기까지예요. 자세한 내용은 목록에서 기사를 눌러 보세요.")
    return {"label": label, "hours": hours, "n": len(sel), "lines": lines, "stories": out}


def speakable(t):
    t = re.sub(r"\$\s?([\d.,]+)\s?(억|만|조)?", lambda m: m.group(1) + (m.group(2) or "") + " 달러", t)
    t = t.replace("%", "퍼센트").replace("·", ", ").replace("→", "에서 ").replace("~", "에서 ").replace("↑", " 상승").replace("↓", " 하락")
    t = re.sub(r"[△▲▼■□◆◇●○※#&@*_=+<>|/\\^]", " ", t)
    return re.sub(r"[()\[\]{}]", " ", t)


<<<<<<< HEAD
GAP_AFTER_INTRO, GAP_BETWEEN = 0.7, 0.55  # 소식 사이 쉼(초) (2026-12-06)


async def tts_lines(lines, path, sem):
    """소식(줄)마다, 그 안에서는 문장마다 따로 읽어 고른 속도로 잇는다 (ttsnorm.paced)."""
    from ttsnorm import paced
    gaps = [GAP_AFTER_INTRO] + [GAP_BETWEEN] * len(lines)
    await paced(lines, path, VOICE, rate="+6%", para_gaps=gaps, sem=sem, prep=lambda t: speak(speakable(t)))


async def tts_all(jobs):
    sem = asyncio.Semaphore(4)

=======
GAP_AFTER_INTRO, GAP_BETWEEN = 0.7, 0.45  # 소식 사이 쉼(초). 한 번에 읽으면 숨 쉴 틈 없이 이어 붙어 들린다 (2026-12-06)


def _silence(path, sec):
    import subprocess
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", str(sec), "-i",
                    "anullsrc=r=24000:cl=mono", "-b:a", "48k", str(path)], check=True)


async def tts_lines(lines, path, sem):
    """문장(소식)마다 따로 읽고 사이에 짧은 쉼을 넣어 한 파일로 잇는다. ffmpeg 가 없으면 한 번에 읽는다."""
    import edge_tts
    import shutil
    import subprocess
    import tempfile

    async def say(text, p):
        async with sem:
            for i in range(3):
                try:
                    await edge_tts.Communicate(speak(speakable(text)), VOICE, rate="+6%").save(str(p))
                    return
                except Exception as e:  # 잠깐 끊기면 다시
                    print("tts retry", p.name, e)
                    await asyncio.sleep(3)
            raise RuntimeError("tts failed")

    if not shutil.which("ffmpeg") or len(lines) < 2:
        await say(" ".join(lines), path)
        return
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        parts = [td / f"{i}.mp3" for i in range(len(lines))]
        await asyncio.gather(*(say(t, p) for t, p in zip(lines, parts)))
        g1, g2 = td / "g1.mp3", td / "g2.mp3"
        _silence(g1, GAP_AFTER_INTRO)
        _silence(g2, GAP_BETWEEN)
        seq = []
        for i, p in enumerate(parts):
            seq.append(p)
            if i < len(parts) - 1:
                seq.append(g1 if i == 0 else g2)
        lst = td / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in seq))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-ar", "24000", "-ac", "1", "-b:a", "48k", str(path)], check=True)


async def tts_all(jobs):
    sem = asyncio.Semaphore(4)

>>>>>>> 60e6bfb383ca7b69a23886a1678e84270ac67f0e
    async def one(lines, path):
        try:
            await tts_lines(lines, path, sem)
            return True
        except Exception as e:
            print("tts failed", path.name, e)
            return False

    return await asyncio.gather(*(one(t, p) for t, p in jobs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/news-audio")
    ap.add_argument("--no-audio", action="store_true")
    a = ap.parse_args()
    items = json.loads((D / "news.json").read_text(encoding="utf-8"))["items"]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = NOW.strftime("%Y%m%d%H%M")
    res, jobs = {}, []
    for key, label, slug in CATS:
        b = build(key, label, items)
        if not b:
            continue
        b["audio"] = f"{RAW}/news-{slug}.mp3?v={stamp}"
        res[key] = b
        jobs.append((b["lines"], out / f"news-{slug}.mp3", res, key))
    # 분야별 브리핑: 모든 분류의 기사에서 그 분야 낱말이 나온 기사로 만든다
    topics = {}
    for name, slug, _ in TOPICS:
        rx = TOPIC_RX[name]
        # 제목에 그 분야 낱말이 있는 기사로 만들고, 하루 동안 하나도 없을 때만 요약에 나온 기사도 넣는다
        pool = [i for i in items if rx.search(i["title"])]
        if sum(1 for i in pool if NOW - datetime.fromisoformat(i["time"]) < timedelta(hours=24)) == 0:
            pool = [i for i in items if rx.search(i["title"] + " " + (i.get("summary") or ""))]
        b = build("t:" + name, name + " 분야", items, pool)
        if not b:
            continue
        b["audio"] = f"{RAW}/topic-{slug}.mp3?v={stamp}"
        topics[name] = b
        jobs.append((b["lines"], out / f"topic-{slug}.mp3", topics, name))
    if not a.no_audio:
        ok = asyncio.run(tts_all([(t, p) for t, p, _, _ in jobs]))
        for (_, _, box, key), good in zip(jobs, ok):
            if not good:
                box[key].pop("audio")
    (D / "news_brief.json").write_text(json.dumps(
        {"updated": NOW.isoformat(timespec="seconds"), "voice": VOICE, "cats": res, "topics": topics},
        ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(res), "categories,", len(topics), "topics")


if __name__ == "__main__":
    main()
