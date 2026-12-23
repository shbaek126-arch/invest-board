"""종목 발굴 공통 도구: 인터넷 요청(다시 시도·속도 조절), 숫자 읽기, 성장률 계산"""
import html as _html
import math
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent.parent
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8"}
NAVER = dict(BROWSER, Referer="https://m.stock.naver.com/")
DART = dict(BROWSER, Referer="https://dart.fss.or.kr/dsab007/main.do")
SEC = {"User-Agent": "InvestBoard research bot admin@investboard-bot.org", "Accept-Encoding": "gzip, deflate"}
NASDAQ = dict(BROWSER, Accept="application/json, text/plain, */*", Origin="https://www.nasdaq.com", Referer="https://www.nasdaq.com/")

_locks = {}
_last = {}


def _throttle(host, gap):
    lk = _locks.setdefault(host, threading.Lock())
    with lk:
        wait = _last.get(host, 0) + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.time()


GAPS = {"data.sec.gov": 0.13, "www.sec.gov": 0.13, "dart.fss.or.kr": 0.6, "comp.fnguide.com": 0.12, "opendart.fss.or.kr": 0.1}


# ---- 시간 제한 (2026-12-13: 일요일 실행이 2시간 넘게 돌다 취소돼서) ----
# 단계마다 set_budget(분)을 부르면, 그 시간이 지나면 새 요청을 하지 않고 바로 실패해요
# (부르는 쪽은 지난 자료(캐시)를 쓰거나 그 회사를 건너뛰어요).
DEADLINE = [0.0]
SKIPPED = {"time": 0, "host": 0}
_fails = {}      # 사이트별 연속 실패 수
_opened = {}     # 사이트를 잠시 건너뛰기 시작한 시각
TRIP = 6         # 연속 6번 시간 초과로 실패한 사이트는
COOL = 180       # 3분 동안 요청하지 않고 바로 실패 처리 (응답 없는 사이트에 매번 몇 분씩 기다리지 않게)


def set_budget(minutes):
    DEADLINE[0] = time.time() + minutes * 60 if minutes else 0.0


def out_of_time():
    return bool(DEADLINE[0]) and time.time() > DEADLINE[0]


def _read_all(r, limit):
    """응답 본문을 받되, 전체 받는 시간이 limit 초를 넘으면 끊어요 (조금씩 흘러나오는 응답에 걸리지 않게)"""
    t0 = time.time()
    buf = []
    for chunk in r.iter_content(65536):
        buf.append(chunk)
        if time.time() - t0 > limit:
            r.close()
            raise requests.Timeout(f"본문 받기 {limit}초 넘음")
    r._content = b"".join(buf)
    r._content_consumed = True
    return r


def hide(s):
    """오류 글은 공개 자료(errors)에 실리니 주소 속 인증 열쇠를 가려요"""
    return re.sub(r"((?:crtfc_key|api_?key)=)[^&\s'\"]+", r"\1***", str(s), flags=re.I)


def get(url, headers=None, tries=3, timeout=40, method="GET", data=None, params=None):
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
    err = None
    for i in range(tries):
        if out_of_time():
            SKIPPED["time"] += 1
            raise RuntimeError(hide(f"{url} 시간 제한으로 건너뜀"))
        if _fails.get(host, 0) >= TRIP and time.time() - _opened.get(host, 0) < COOL:
            SKIPPED["host"] += 1
            raise RuntimeError(hide(f"{url} {host} 응답이 계속 없어 잠시 건너뜀"))
        _throttle(host, GAPS.get(host, 0.05))
        try:
            r = requests.request(method, url, headers=headers or BROWSER, timeout=(15, timeout), data=data, params=params, stream=True)
            if r.status_code in (429, 500, 502, 503, 504):
                r.close()
                raise requests.HTTPError(f"{r.status_code}")
            r.raise_for_status()
            _read_all(r, max(timeout * 2, 120))
            _fails[host] = 0
            return r
        except Exception as e:  # noqa: BLE001
            err = e
            # 건너뛰기는 '응답이 없어 기다린' 실패(시간 초과)만 셉니다. 404 같은 정상 답이나
            # DART 의 빠른 연결 끊김까지 세면 멀쩡한 사이트를 건너뛰어 공시 점검이 빠져요 (2026-12-13 두 번째 실행에서 확인)
            slow = isinstance(e, requests.Timeout) or "timed out" in str(e).lower()
            n = _fails[host] = (_fails.get(host, 0) + 1) if slow else 0
            if n >= TRIP:
                if n == TRIP:
                    print(f"  [{host}] 연속 {n}번 실패 — {COOL // 60}분 동안 건너뛰어요: {str(e)[:120]}", flush=True)
                _opened[host] = time.time()
                break
            if i + 1 < tries:
                time.sleep((6 if "dart" in host else 2) * (i + 1))
    raise RuntimeError(hide(f"{url} 받기 실패: {err}"))


def num(s):
    """'1,234' '(123)' '-12.5%' '$1.2' 같은 글자를 숫자로. 못 읽으면 None"""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return None if (isinstance(s, float) and math.isnan(s)) else float(s)
    t = str(s).strip().replace(",", "").replace("$", "").replace("%", "").replace("\xa0", "")
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    if t in ("", "-", "N/A", "NA", "n/a", "완전잠식", "흑전", "적전", "적지", "--"):
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def clean(s):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).replace("\xa0", " ").strip()


def cagr(first, last, years):
    if first is None or last is None or years <= 0 or first <= 0 or last <= 0:
        return None
    return ((last / first) ** (1 / years) - 1) * 100


def avg(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def ratio(a, b, pct=True):
    if a is None or b is None or b == 0:
        return None
    return a / b * (100 if pct else 1)


def r1(v, n=1):
    return None if v is None else round(v, n)


def last_n(v, n):
    return v[-n:] if len(v) >= n else v
