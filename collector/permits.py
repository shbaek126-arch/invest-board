"""허락받은 출처만 새로 넣기 (2026-12-24 사용자 요청: 허락 → 등록 → 수집).

- docs/permits.json: 글로 사용 허락을 받은 언론사·텔레그램 채널 목록(화면 '✅ 허락받은 출처'). main 에 직접 커밋해요.
- collector/sources_base.txt: 이 규칙이 생기기 전부터 있던 출처. 더 늘리지 않아요(줄이는 것만 돼요).
- 새 출처를 feeds.txt·channels.txt·bio_feeds.txt·topic_press.txt·topicnews.OUTLETS 에 넣으려면 permits.json 에 먼저 등록해야 해요.
  등록하지 않은 출처는 수집할 때 건너뛰고(ok), 머지 전 검사(--check)도 실패해요.
- 저장소는 누구나 볼 수 있어요. 담당자 이름·메일 주소·답장 원문은 적지 않고, 거절했거나 답을 기다리는 곳도 적지 않아요.

  python3 collector/permits.py --check
"""
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
LIST = HERE.parent / "docs" / "permits.json"
BASE = HERE / "sources_base.txt"
BASE_MAX = 151   # sources_base.txt 의 처음 줄 수. 이보다 늘면 검사가 실패해요
KINDS = ("언론사", "전문 매체", "해외 매체", "텔레그램")
PRIVATE = re.compile(r"[\w.+-]+@[\w-]+\.\w+|01[016789][- ]?\d{3,4}[- ]?\d{4}")


def key(url):
    """출처 하나를 가리키는 이름: 구글 뉴스 검색은 site: 뒤 주소, 나머지는 RSS 주소의 사이트"""
    m = re.search(r"[?&]q=site:([\w.-]+)", unquote(url))
    host = m.group(1) if m else (urlsplit(url).hostname or url)
    return re.sub(r"^www\.", "", host.lower())


def base():
    return {x for x in (ln.split("#")[0].strip().lower() for ln in BASE.read_text(encoding="utf-8").splitlines()) if x}


def permitted(today=None):
    """지금 쓸 수 있는 허락의 사이트·채널. 기한이 지난 허락은 빠져요."""
    day = (today or datetime.now(timezone(timedelta(hours=9))).date()).isoformat()
    out = set()
    for it in json.loads(LIST.read_text(encoding="utf-8"))["items"]:
        if it["granted"] <= day and (not it.get("until") or it["until"] >= day):
            out |= {s.lower() for s in it["sites"]}
    return out


@lru_cache(maxsize=1)
def allowed_now():
    return frozenset(base() | permitted())


def ok(k, allow=None):
    """수집해도 되는 출처인지. k 는 사이트 주소나 'tg:채널아이디'"""
    allow = allowed_now() if allow is None else allow
    k = k.lower()
    return k in allow or (not k.startswith("tg:") and any(k.endswith("." + a) for a in allow))


def no_kw(url):
    """공개 저장소에 제목·앞부분·링크·출처만 남기기로 한 곳(permits.json 의 no_kw)의 기사인지. 잘린 글의 낱말(kw)도 남기지 않아요."""
    h = (urlsplit(url or "").hostname or "").lower()
    return any(h == s or h.endswith("." + s) for s in _no_kw_sites())


@lru_cache(maxsize=1)
def _no_kw_sites():
    return frozenset(s.lower() for it in json.loads(LIST.read_text(encoding="utf-8"))["items"] if it.get("no_kw") for s in it["sites"])


def current():
    """지금 수집 목록에 있는 출처 {이름: 적힌 파일}"""
    sys.path.insert(0, str(HERE))
    import biopress  # noqa: PLC0415
    import collect  # noqa: PLC0415
    import topicnews  # noqa: PLC0415
    out = {}
    for _, cid, _ in collect.read_rows("channels.txt"):
        out["tg:" + cid.lstrip("@").lower()] = "channels.txt"
    for _, url, _ in collect.read_rows("feeds.txt"):
        out[key(url)] = "feeds.txt"
    for f in biopress.read_feeds():
        out[f["domain"].lower()] = out[key(f["url"])] = "bio_feeds.txt"
    for _, _, sites in topicnews.read_press():
        out.update({s.lower(): "topic_press.txt" for s in sites})
    out.update({s: "topicnews.OUTLETS" for s in topicnews.OUTLETS})
    return out


def problems(doc, have, before):
    bad = []
    if len(before) > BASE_MAX:
        bad.append(f"sources_base.txt 가 {BASE_MAX}줄보다 늘었어요. 새 출처는 permits.json 에 등록해요")
    seen = set()
    for it in doc["items"]:
        n = it.get("name", "이름 없음")
        for k in ("name", "kind", "sites", "scope", "how", "granted"):
            if not it.get(k):
                bad.append(f"{n}: {k} 칸이 비었어요")
        if it.get("kind") not in KINDS:
            bad.append(f"{n}: kind 는 {', '.join(KINDS)} 가운데 하나예요")
        for k in ("granted", "until"):
            try:
                if it.get(k):
                    date.fromisoformat(it[k])
            except ValueError:
                bad.append(f"{n}: {k} 날짜 모양이 달라요")
        for s in it.get("sites") or []:
            if s in seen:
                bad.append(f"{n}: {s} 가 두 번 있어요")
            seen.add(s)
        if PRIVATE.search(json.dumps(it, ensure_ascii=False)):
            bad.append(f"{n}: 메일 주소나 전화번호는 적지 않아요")
    allow = before | {s.lower() for it in doc["items"] for s in it.get("sites") or []}
    bad += [f"{k} ({src}): 허락받은 출처에 없어요. 허락 → permits.json 등록 → 수집 순서로 넣어요"
            for k, src in sorted(have.items()) if not ok(k, allow)]
    return bad


def main():
    bad = problems(json.loads(LIST.read_text(encoding="utf-8")), current(), base())
    print("\n".join("✗ " + b for b in bad) or "ok 새 출처는 모두 허락받은 목록에 있어요")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
