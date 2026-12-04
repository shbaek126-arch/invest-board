"""보이토스 지금 브리핑 (3부 구성, 1시간마다, 2026-12-04).

① 오프닝 + 서울·뉴욕 장 상황과 지수
② 보유·감시 종목 중 새 신호, 큰 등락, 공시, 수급
③ 체크포인트와 다가오는 장 일정

docs/now_brief.json 에 {updated, sections:[{h, text}], marks:[구간 시작 초], audio} 를 쓰고,
mp3 는 --out 폴더(news_audio.yml 이 audio 브랜치에 올림)에 now.mp3 로 만든다.
구간마다 따로 읽어 길이를 재므로 화면에서 지금 읽는 구간을 표시할 수 있다.
"""
import argparse
import asyncio
import json
import os
import pathlib
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from ttsnorm import speak  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
KST = timezone(timedelta(hours=9))
VOICE = os.environ.get("BRIEF_VOICE", "ko-KR-SunHiNeural")
RAW_AUDIO = "https://raw.githubusercontent.com/shbaek126-arch/invest-board/audio/now.mp3"


def load(p, default=None):
    try:
        return json.loads((DOCS / p).read_text(encoding="utf-8"))
    except Exception:
        return default


def pct(v):
    if v is None:
        return "변동을 알 수 없어요"
    if abs(v) < 0.05:
        return "제자리예요"
    return f"{abs(v):.1f}% {'올랐어요' if v > 0 else '내렸어요'}"


def pct_and(v):
    if v is None:
        return "변동을 알 수 없고"
    if abs(v) < 0.05:
        return "제자리이고"
    return f"{abs(v):.1f}% {'올랐고' if v > 0 else '내렸고'}"


def ro(n):
    """정수 뒤 '으로/로': 끝자리 소리(영·일·삼·육·칠·팔, 십·백·천)에 받침이 있으면 으로"""
    d = str(n)
    if d.endswith("0"):
        return "으로" if d.endswith(("10", "00")) or len(d) > 1 and d[-2] != "0" else "으로"
    return "으로" if d[-1] in "13678" else "로"


def pct_short(v):
    return "보합" if v is None or abs(v) < 0.05 else f"{abs(v):.1f}% {'상승' if v > 0 else '하락'}"


def josa(w, a, b):
    c = (w or " ").strip()[-1]
    k = ord(c)
    if 0xAC00 <= k <= 0xD7A3:
        return w + (a if (k - 0xAC00) % 28 else b)
    if c.isdigit():
        return w + (a if c in "013678" else b)
    return w + (a if c.lower() in "lmnr" else b)


def sessions(now):
    """지금 서울장·뉴욕장 상태 (뉴욕은 서머타임 3월 둘째 일요일~11월 첫째 일요일)."""
    wd = now.weekday()
    hm = now.hour * 60 + now.minute
    kr = "열려 있어요" if wd < 5 and 9 * 60 <= hm < 15 * 60 + 30 else "닫혀 있어요"
    y = now.year
    d0 = datetime(y, 3, 8 + (6 - datetime(y, 3, 8).weekday()) % 7, tzinfo=KST)
    d1 = datetime(y, 11, 1 + (6 - datetime(y, 11, 1).weekday()) % 7, tzinfo=KST)
    dst = d0 <= now < d1
    us_open = 22 * 60 + 30 if dst else 23 * 60 + 30
    us_close = 5 * 60 if dst else 6 * 60
    ny_day = (now - timedelta(hours=13 if dst else 14)).weekday()
    us = "열려 있어요" if ny_day < 5 and (hm >= us_open or hm < us_close) else "닫혀 있어요"
    return kr, us, us_open, us_close


def hhmm(m):
    h, mm = divmod(m % 1440, 60)
    ap = "밤" if h == 0 else "새벽" if h < 6 else "오전" if h < 12 else "오후" if h < 18 else "저녁"
    h12 = h % 12 or 12
    return f"{ap} {h12}시" + (f" {mm}분" if mm else "")


def upbit():
    try:
        r = requests.get("https://api.upbit.com/v1/ticker?markets=KRW-BTC,KRW-XRP", timeout=10).json()
        return {x["market"]: (x["trade_price"], x["signed_change_rate"] * 100) for x in r}
    except Exception:
        return {}


def part1(now, idx):
    kr, us, *_ = sessions(now)
    rows = {r[0]: r for r in (idx or {}).get("rows", [])}
    g = lambda n: rows.get(n, [None] * 7)  # noqa: E731
    L = [f"보이토스예요. 한국 시간 {now.month}월 {now.day}일 {hhmm(now.hour * 60 + now.minute)} 기준 지금 브리핑이에요."]
    L.append(f"지금 서울 장은 {kr.replace("있어요", "있고")}, 뉴욕 장은 {us}.")
    k, q = g("코스피"), g("코스닥")
    if k[3] is not None:
        a, b = round(k[3]), round(q[3]) if q[3] is not None else None
        L.append(f"코스피는 {a:,}{ro(a)} {pct_and(k[4])}, 코스닥은 {b:,}{ro(b)} {pct(q[4])}." if b is not None
                 else f"코스피는 {a:,}{ro(a)} {pct(k[4])}.")
    n, s, sox = g("나스닥 종합"), g("S&P 500"), g("필라델피아 반도체")
    if n[3] is not None:
        t = f"뉴욕은 나스닥이 {pct_and(n[4])}, 에스앤피 500은 {pct(s[4])}."
        if sox[4] is not None and abs(sox[4]) >= 2:
            t += f" 반도체 지수는 {abs(sox[4]):.1f}% {'뛰어' if sox[4] > 0 else '빠져'} 움직임이 컸어요."
        L.append(t)
    fx = g("원/달러 환율")
    if fx[3] is not None:
        L.append(f"원 달러 환율은 {fx[3]:,.1f}원이에요.")
    c = upbit()
    if c:
        b, x = c.get("KRW-BTC"), c.get("KRW-XRP")
        t = []
        if b:
            t.append(f"비트코인은 24시간 동안 {pct_short(b[1])}")
        if x:
            t.append(f"엑스알피는 {x[0]:,.0f}원으로 {pct_short(x[1])}")
        if t:
            L.append(", ".join(t) + "예요. 코인은 업비트 원화 기준이에요.")
    vix = g("VIX 공포지수")
    if vix[3] is not None and vix[3] >= 20:
        L.append(f"공포지수 빅스가 {vix[3]:.1f}로 높아서 변동이 큰 구간이에요.")
    return " ".join(L)


def part2(watch):
    items = (watch or {}).get("items", [])
    if not items:
        return "보유·감시 종목 자료가 아직 없어요."
    cut = (datetime.now(KST) - timedelta(days=2)).strftime("%Y-%m-%d")
    big, quiet = [], []
    for it in items:
        nm = it["name"].split(" (")[0]
        d1 = (it.get("chg") or {}).get("1d")
        bits = []
        if d1 is not None and abs(d1) >= 3:
            bits.append(f"하루 {pct_short(d1)}")
        mv = [m for m in it.get("moves") or [] if m["d"] >= cut]
        if mv:
            why = [w for w in mv[0].get("why") or [] if not w.startswith("악재 기사:") and not w.startswith("호재 기사:")]
            if why:
                m = re.match(r"시장 전체도 ([+-]?[\d.]+)%", why[0])
                bits.append(f"{it.get('bench') or '시장'}도 {pct_short(float(m.group(1)))}해 같은 흐름" if m else why[0])
        disc = [x for x in it.get("disc") or [] if x["d"] >= cut]
        if disc:
            bits.append(f"새 공시 {re.split(r'[(（]', disc[0]['t'])[0].strip()[:30]}")
        fl = it.get("flows") or []
        if fl:
            last = fl[-1]
            if last[1] is not None and abs(last[1]) >= 50:
                bits.append(f"외국인 {abs(last[1]):,.0f}억 원 {'순매수' if last[1] > 0 else '순매도'}")
        sig = [s[1] for s in it.get("signals") or [] if "신저가" in s[1] or "신고가" in s[1] or "연속" in s[1]]
        if sig:
            bits.append(sig[0].rstrip(".").replace("(신저가 부근)", "").replace("(신고가 부근)", ""))
        if bits:
            big.append((abs(d1 or 0), josa(nm, "은", "는") + " " + ", ".join(bits) + "."))
        else:
            quiet.append(nm)
    big.sort(key=lambda x: -x[0])
    L = ["다음은 보유·감시 종목이에요."]
    L += [t for _, t in big[:5]]
    if quiet:
        L.append(f"{', '.join(quiet[:4])}에는 눈에 띄는 새 신호가 없어요.")
    return " ".join(L)


def part3(now, idx, thermo):
    kr, us, us_open, us_close = sessions(now)
    rows = {r[0]: r for r in (idx or {}).get("rows", [])}
    L = ["마지막으로 체크포인트예요."]
    if thermo and thermo.get("total") is not None:
        L.append(f"시장 온도는 {thermo['total']}도로 {thermo.get('word', '')}이에요.")
    hm = now.hour * 60 + now.minute
    wd = now.weekday()
    if wd < 5 and hm < 9 * 60:
        L.append("서울 장은 오전 9시에 열려요.")
    elif wd < 5 and hm < 15 * 60 + 30:
        L.append("서울 장은 오후 3시 30분에 마감해요.")
    if us == "닫혀 있어요" and wd < 5:
        L.append(f"뉴욕 장은 한국 시간 {hhmm(us_open)}에 열려요.")
    elif us == "열려 있어요":
        L.append(f"뉴욕 장은 한국 시간 {hhmm(us_close)}에 마감해요.")
    k = rows.get("코스피")
    if k and k[4] is not None and abs(k[4]) >= 2:
        L.append("코스피가 크게 움직인 날이라, 외국인이 다시 사러 오는지와 반등이 이어지는지를 같이 봐요.")
    vix = rows.get("VIX 공포지수")
    if vix and vix[4] is not None and vix[4] >= 10:
        L.append("공포지수가 하루에 크게 올라서, 미국 장 마감까지 변동이 이어질 수 있어요.")
    L.append("자세한 이유와 기사는 각 탭에서 확인할 수 있어요.")
    return " ".join(L)


async def tts(text, path):
    import edge_tts
    await edge_tts.Communicate(speak(text), VOICE, rate="+6%").save(str(path))


def duration(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/news-audio")
    ap.add_argument("--no-audio", action="store_true")
    a = ap.parse_args()
    now = datetime.now(KST)
    idx = load("market/idx.json", {})
    watch = load("watch.json", {})
    thermo = (load("hangyeol.json", {}) or {}).get("thermo")
    secs = [{"h": "① 장 상황과 지수", "text": part1(now, idx)},
            {"h": "② 보유·감시 종목", "text": part2(watch)},
            {"h": "③ 체크포인트", "text": part3(now, idx, thermo)}]
    res = {"updated": now.isoformat(timespec="seconds"), "sections": secs, "marks": [], "audio": None}
    if not a.no_audio:
        out = pathlib.Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        try:
            parts, t = [], 0.0
            gap = out / "_gap.mp3"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", "0.6", "-i",
                            "anullsrc=r=24000:cl=mono", str(gap)], check=True)
            for i, s in enumerate(secs):
                p = out / f"_now{i}.mp3"
                asyncio.run(tts(s["text"], p))
                res["marks"].append(round(t, 2))
                t += duration(p) + 0.6
                parts.append(p)
            lst = out / "_now.txt"
            lst.write_text("".join(f"file '{p}'\nfile '{gap}'\n" for p in parts))
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                            "-ar", "24000", "-ac", "1", "-b:a", "64k", str(out / "now.mp3")], check=True)
            for p in parts + [gap, lst]:
                p.unlink()
            res["audio"] = RAW_AUDIO
            res["dur"] = round(t, 1)
        except Exception as e:  # 음성이 안 되면 글만 남긴다
            print("음성 실패:", e)
            res["marks"] = []
    (DOCS / "now_brief.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
