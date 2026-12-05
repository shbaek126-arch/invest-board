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


def get(url, headers=None, tries=3, timeout=40, method="GET", data=None, params=None):
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
    err = None
    for i in range(tries):
        _throttle(host, GAPS.get(host, 0.05))
        try:
            r = requests.request(method, url, headers=headers or BROWSER, timeout=timeout, data=data, params=params)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"{r.status_code}")
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep((6 if "dart" in host else 2) * (i + 1))
    raise RuntimeError(f"{url} 받기 실패: {err}")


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
