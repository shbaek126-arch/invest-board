"""보이토스 지금 브리핑 (3부 구성, 1시간마다, 2026-12-04).

① 오프닝 + 서울·뉴욕 장 상황과 지수
② 보유·감시 종목 중 새 신호, 큰 등락, 공시, 수급
③ 체크포인트와 다가오는 장 일정

docs/now_brief.json 에 {updated, sections:[{h, text}], marks:[구간 시작 초], audio, items:[[종목, 이름, 글]]} 를 쓰고,
(sections 의 ②는 관리자 목록이고, 다른 아이디는 화면이 items 에서 자기 종목만 골라 읽어요)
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
from voice import disc_say, signal_say  # noqa: E402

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


def f1(v):
    """5.0 -> '5', 4.3 -> '4.3' (말로 들을 때 '오 점 영'이 거슬려서)"""
    t = f"{abs(v):.1f}"
    return t[:-2] if t.endswith(".0") else t


def pct(v):
    if v is None:
        return "변동을 알 수 없어요"
    if abs(v) < 0.05:
        return "제자리예요"
    return f"{f1(v)}% {'올랐어요' if v > 0 else '내렸어요'}"


def pct_and(v):
    if v is None:
        return "변동을 알 수 없고"
    if abs(v) < 0.05:
        return "제자리이고"
    return f"{f1(v)}% {'올랐고' if v > 0 else '내렸고'}"


def ro(n):
    """정수 뒤 '으로/로': 끝소리에 받침이 있으면 으로 (삼·육·영·십·백·천·만), ㄹ 받침(일·칠·팔)과 받침 없음은 로"""
    d = str(n)
    return "으로" if d[-1] in "036" else "로"


def pct_short(v):
    return "보합" if v is None or abs(v) < 0.05 else f"{f1(v)}% {'상승' if v > 0 else '하락'}"


def moved(v, end="어요"):
    """4.3 -> '4.3% 올랐어요', end='고' -> '4.3% 올랐고'"""
    if v is None or abs(v) < 0.05:
        return "제자리" + ("예요" if end == "어요" else "이고")
    return f"{f1(v)}% {'올랐' if v > 0 else '내렸'}{end}"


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
    ap = "밤" if h == 0 or h >= 21 else "새벽" if h < 6 else "오전" if h < 12 else "오후" if h < 18 else "저녁"
    h12 = h % 12 or 12
    return f"{ap} {h12}시" + (f" {mm}분" if mm else "")


def upbit():
    try:
        r = requests.get("https://api.upbit.com/v1/ticker?markets=KRW-BTC,KRW-XRP", timeout=10).json()
        return {x["market"]: (x["trade_price"], x["signed_change_rate"] * 100) for x in r}
    except Exception:
        return {}


def coin24(crypto, now):
    """가상자산 화면과 같은 '24시간 동안' 등락률 {BTC: (원화 값, %)}. 2시간 넘게 묵었으면 비운다"""
    try:
        if now - datetime.fromisoformat(str(crypto["updated"]).replace("Z", "+00:00")) > timedelta(hours=2):
            return {}
        return {c["s"]: (c.get("krw"), c["d1"]) for c in crypto.get("core") or [] if c.get("d1") is not None}
    except Exception:
        return {}


def part1(now, idx, coin=None):
    kr, us, *_ = sessions(now)
    rows = {r[0]: r for r in (idx or {}).get("rows", [])}
    g = lambda n: rows.get(n, [None] * 7)  # noqa: E731
    L = [f"보이토스예요. {now.month}월 {now.day}일 {hhmm(now.hour * 60 + now.minute)} 브리핑 시작할게요."]
    weekend = now.weekday() >= 5
    if weekend:
        L.append("오늘은 주말이라 서울과 뉴욕 장이 모두 쉬어요. 그래서 주식 숫자는 금요일 마감 기준이에요.")
    elif kr == us:
        L.append(f"지금은 서울 장과 뉴욕 장이 모두 {'열려 있어요' if '열려' in kr else '닫혀 있어요'}.")
    else:
        L.append(f"지금 {'서울' if '열려' in kr else '뉴욕'} 장이 열려 있어요.")
    k, q = g("코스피"), g("코스닥")
    if k[3] is not None:
        a, b = round(k[3]), round(q[3]) if q[3] is not None else None
        same = b is not None and k[4] is not None and q[4] is not None and (k[4] > 0) == (q[4] > 0)
        if same:
            L.append(f"코스피는 {a:,}{ro(a)} {f1(k[4])}%, 코스닥은 {b:,}{ro(b)} {f1(q[4])}%, 둘 다 {'올랐어요' if k[4] > 0 else '내렸어요'}.")
        elif b is not None:
            L.append(f"코스피는 {a:,}{ro(a)} {moved(k[4], '고')}, 코스닥은 {b:,}{ro(b)} {moved(q[4])}.")
        else:
            L.append(f"코스피는 {a:,}{ro(a)} {moved(k[4])}.")
    n, s, sox = g("나스닥 종합"), g("S&P 500"), g("필라델피아 반도체")
    if n[3] is not None:
        if n[4] is not None and s[4] is not None and (n[4] > 0) == (s[4] > 0):
            t = f"뉴욕도 {'올랐어요' if n[4] > 0 else '약했어요'}. 나스닥이 {f1(n[4])}%, 에스앤피 500이 {f1(s[4])}% {'올랐고' if n[4] > 0 else '내렸고'}"
        else:
            t = f"뉴욕은 나스닥이 {moved(n[4], '고')}, 에스앤피 500은 {moved(s[4], '고')}"
        if sox[4] is not None and abs(sox[4]) >= 2:
            t += f", 특히 반도체 지수가 {f1(sox[4])}%나 {'뛰었어요' if sox[4] > 0 else '빠졌어요'}."
        else:
            t = t[:-1] + "어요." if t.endswith("고") else t + "."
        L.append(t)
    fx = g("원/달러 환율")
    if fx[3] is not None:
        L.append(f"원 달러 환율은 {round(fx[3]):,}원이에요.")
    c, span = coin or {}, "24시간 동안"
    if not c:   # 예비: 업비트 등락률은 한국 시간 오전 9시부터 센 값이라 그렇게 말한다
        c, span = {k[4:]: v for k, v in upbit().items()}, "오전 9시부터 지금까지"
    if c:
        b, x = c.get("BTC"), c.get("XRP")
        t = []
        if b:
            t.append(f"비트코인은 {span} {moved(b[1], '고' if x else '어요')}")
        if x:
            t.append((f"엑스알피는 {x[0]:,.0f}원으로 " if x[0] else "엑스알피는 ") + ("" if b else f"{span} ") + moved(x[1]))
        if t:
            L.append(("코인은 주말에도 움직였는데요, " if weekend else "코인 쪽은 ") + ", ".join(t) + ".")
    vix = g("VIX 공포지수")
    if vix[3] is not None and vix[3] >= 20:
        L.append(f"공포지수 빅스는 {f1(vix[3])}로, 20을 넘어서 변동이 큰 구간이에요.")
    return " ".join(L)


def coin_day(items, coin):
    """코인은 ①과 같은 24시간 값으로 (감시 자료의 당일은 오전 9시부터 센 값이라 숫자가 엇갈렸다)"""
    for it in items:
        if it.get("type") == "coin" and coin and it["id"] in coin:
            it["chg"] = {**(it.get("chg") or {}), "1d": coin[it["id"]][1]}
    return sorted(items, key=lambda it: -abs((it.get("chg") or {}).get("1d") or 0))  # 읽는 순서대로 (이음말을 차례로 쓰려고)


def lines(items):
    """종목마다 (종목, 이름, 읽을 글). 특별한 움직임이 없으면 글은 None"""
    cut = (datetime.now(KST) - timedelta(days=2)).strftime("%Y-%m-%d")
    out = []
    nbuy = 0
    for it in items:
        nm = it["name"].split(" (")[0]
        d1 = (it.get("chg") or {}).get("1d")
        head, more = "", []
        if d1 is not None and abs(d1) >= 3:
            head = f"{josa(nm, '은', '는')} 하루에 {moved(d1)}"
        mv = [m for m in it.get("moves") or [] if m["d"] >= cut]
        if mv:
            why = [w for w in mv[0].get("why") or [] if not w.startswith("악재 기사:") and not w.startswith("호재 기사:")]
            if why:
                m = re.match(r"시장 전체도 ([+-]?[\d.]+)%", why[0])
                if m:
                    bv = float(m.group(1))
                    if d1 is not None and (bv > 0) == (d1 > 0):  # 방향이 같을 때만 '같은 흐름'
                        more.append(f"{it.get('bench') or '시장'}도 {moved(bv, '고')}, 시장 전체 흐름을 따라간 모습이에요")
                else:
                    more.append(why[0].rstrip("."))
        fl = it.get("flows") or []
        if fl:
            last = fl[-1]
            if last[1] is not None and abs(last[1]) >= 50:
                buy = last[1] > 0
                amt = f"{abs(last[1]):,.0f}억 원어치"
                streak = next((re.search(r"(\d+)일 연속", s[1]).group(1) for s in it.get("signals") or []
                               if "외국인" in s[1] and re.search(r"\d+일 연속", s[1])), None)
                act = "샀" if buy else "팔았"
                if head and (d1 < 0) == buy:  # 주가와 반대로 움직였을 때 (같은 말이 되풀이되지 않게 돌아가며)
                    lead = ["그래도 외국인은", "여기서도 외국인은 오히려", "이번에도 외국인은"][nbuy % 3]
                    nbuy += 1
                elif not head:
                    lead = "외국인이"
                else:
                    lead = "외국인도"
                more.append(f"{lead} {amt}를 {act}{f'고, 벌써 {streak}일째예요' if streak else '어요'}")
        sig = [s[1] for s in it.get("signals") or [] if "연속" in s[1] and "외국인" not in s[1]]
        if sig:
            more.append(signal_say(sig[0]))
        disc = [x for x in it.get("disc") or [] if x["d"] >= cut]
        if disc:
            more.append(disc_say(disc[0]["t"], "", "새로 ").strip())
        if not head and not more:
            out.append((it, nm, None))
            continue
        if head:
            sent = [head + "."]
            more = [("또 " if i else "") + m for i, m in enumerate(more)]
        else:  # '이런 소식이 있어요'로 끊지 않고 소식 내용을 바로 이어 말해요 (2026-12-22 사용자 요청)
            sent = []
            more = [f"{nm}에서는 {m}" if i == 0 else f"또 {m}" for i, m in enumerate(more)]
        sent += [m if m.endswith(("요", "요.")) else m + "어요" if m.endswith("있") else m for m in more]
        out.append((it, nm, " ".join(x if x.endswith(".") else x + "." for x in sent)))
    return out


def part2(watch, coin=None):
    items = (watch or {}).get("items", [])
    if any((it.get("cfg") or {}).get("adm") for it in items):  # 다른 사용자 감시 종목은 빼고 관리자 목록만 (2026-12-14)
        items = [it for it in items if (it.get("cfg") or {}).get("adm")]
    if not items:
        return "보유·감시 종목 자료가 아직 없어요."
    rows = lines(coin_day(items, coin))
    quiet = [nm for _, nm, t in rows if not t]
    L = ["이어서 보유하고 감시하는 종목이에요."]
    L += [t for _, _, t in rows if t][:5]
    if quiet:
        L.append(f"{', '.join(quiet[:4])}{'은' if has_bat(quiet[min(len(quiet), 4) - 1]) else '는'} 특별한 움직임이 없었어요.")
    return " ".join(L)


def each(watch, coin=None):
    """종목마다 한 토막씩 [id, 이름, 글 또는 null], 많이 움직인 순서. 관리자가 아닌 아이디의 화면이 자기 감시 목록만 골라 ②를 만들어요
    (2026-12-25 사용자 요청: 아이디마다 관심 종목이 다름). 누구의 종목인지는 적지 않아요"""
    items = [it for it in (watch or {}).get("items", []) if it.get("status", "current") == "current"]
    return [[it["id"], nm, t] for it, nm, t in lines(coin_day(items, coin))]


def has_bat(w):
    c = (w or " ")[-1]
    k = ord(c)
    return 0xAC00 <= k <= 0xD7A3 and (k - 0xAC00) % 28 > 0


def part3(now, idx, thermo):
    kr, us, us_open, us_close = sessions(now)
    rows = {r[0]: r for r in (idx or {}).get("rows", [])}
    L = ["끝으로 앞으로 볼 것들이에요."]
    if thermo and thermo.get("total") is not None:
        L.append(f"시장 온도는 {thermo['total']}도, {thermo.get('word', '')}이에요.")
    hm = now.hour * 60 + now.minute
    wd = now.weekday()
    if wd < 5 and hm < 9 * 60:
        L.append("서울 장은 9시에 열려요.")
    elif wd < 5 and hm < 15 * 60 + 30:
        L.append("서울 장은 15시 30분에 마감해요.")
    if wd >= 5:
        L.append(f"다음 장은 월요일 9시 서울에서 먼저 열려요.")
    elif us == "닫혀 있어요":
        L.append(f"뉴욕 장은 한국 시간 {hhmm(us_open)}에 열려요.")
    elif us == "열려 있어요":
        L.append(f"뉴욕 장은 한국 시간 {hhmm(us_close)}에 마감해요.")
    k = rows.get("코스피")
    if k and k[4] is not None and abs(k[4]) >= 2:
        L.append(f"코스피가 크게 {'오른' if k[4] > 0 else '빠진'} 뒤라, 외국인이 {'계속 사는지' if k[4] > 0 else '다시 사러 오는지'} 같이 지켜봐요.")
    vix = rows.get("VIX 공포지수")
    if vix and vix[4] is not None and vix[4] >= 10:
        L.append("공포지수가 하루 새 크게 올라서, 흔들림이 조금 더 이어질 수 있어요.")
    L.append("자세한 이유와 기사는 각 탭에 있어요. 오늘 브리핑은 여기까지예요.")
    return " ".join(L)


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
    coin = coin24(load("crypto.json", {}) or {}, now)
    secs = [{"h": "① 장 상황과 지수", "text": part1(now, idx, coin)},
            {"h": "② 보유·감시 종목", "text": part2(watch, coin)},
            {"h": "③ 체크포인트", "text": part3(now, idx, thermo)}]
    res = {"updated": now.isoformat(timespec="seconds"), "sections": secs, "marks": [], "audio": None, "items": each(watch, coin)}
    if not a.no_audio:
        out = pathlib.Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        try:
            from ttsnorm import paced
            path = out / "now.mp3"
            res["marks"] = asyncio.run(paced([x["text"] for x in secs], path, VOICE, para_gaps=[0.8, 0.8]))
            res["audio"] = RAW_AUDIO
            res["dur"] = round(duration(path), 1)
        except Exception as e:  # 음성이 안 되면 글만 남긴다
            print("음성 실패:", e)
            res["marks"] = []
    (DOCS / "now_brief.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
