"""🏛️ 한국거래소 시장조치 (2026-12-31 사용자 요청 '한국거래소 내용을 보드 전체에 연결') — 무료, AI 없음, 열쇠 없음

거래소(코스닥시장본부·유가증권시장본부)가 낸 공시를 금융감독원 DART 에서 받아 종목마다 '지금 어떤 조치가 걸려 있나'를 정리해요.
거래소 통계 누리집은 약관이 자동 수집과 무단 복제·배포를 금지해서 쓰지 않아요.
  python collector/krx.py [--budget 분]   docs/krx.json(화면), data/krx_cache.json(목록·본문) — 둘 다 data 브랜치. watch.yml 이 1시간마다
  python collector/krx.py --check         자료·설명 글 점검

처음에는 KEEP 일 치를 달마다 나눠 받고, 그 뒤로는 최근 BACK 일만 다시 받아요. 못 받으면 지난 값과 지난 시각을 그대로 두고 errors 에 적어요.
거래정지는 본문의 정지·만료 일시를 읽은 것만 '정지 중'으로 적어요. 30분·장종료까지인 짧은 정지는 상태로 남기지 않아요.
관리종목 지정은 두 시장 모두 이 목록에 거의 없고, 코스피는 거래정지도 없어요(2026-12-31 13개월 치 확인). '관리종목 지정사유 추가' 안내는 이미 관리종목이라는 뜻이라 그것으로만 표시해요. 그래서 조치가 없다고 단정하지 않아요(gap).
"""
import html
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT, CACHE, GUIDE = ROOT / "docs" / "krx.json", ROOT / "data" / "krx_cache.json", ROOT / "docs" / "data" / "krx_guide.json"
KST = timezone(timedelta(hours=9))
URL = "https://dart.fss.or.kr/dsab007/detailSearch.ax"
PAGE = "https://dart.fss.or.kr/dsab007/main.do"
VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
HEAD = {"User-Agent": "Mozilla/5.0", "Referer": PAGE}
WHO = {"코스닥시장본부": "코스닥", "유가증권시장본부": "코스피"}
KEEP, BACK = 400, 7
WARN_D, UNFAIR_D, NOTE_D = 90, 365, 30     # 지정 우려 예고 · 불성실공시 지정 · 조회공시와 불성실 예고를 '지금 상태'로 보이는 날수
OLD_D = 180
MAX_AGE_H = 6
GAP = "거래소는 관리종목 지정을 이 공시 목록에 거의 올리지 않아요. 코스피는 거래정지도 따로 올라오지 않아요. 표시가 없다고 조치가 없는 것은 아니에요. 투자경고·단기과열 지정도 들어 있지 않아요."

# 종류: 위에서부터 먼저 맞는 것. 제목의 빈칸은 모두 지우고 견줘요
KINDS = [
    ("skip", r"NXT경쟁매매|상장규정개정|시장조성|약명및영문명|WR신주인수권|특례적용|장애종목|의결권공시|상장유예"),
    ("resume", r"^주권매매거래정지해제"),
    ("pause", r"^매매거래정지및정지해제"),
    ("halt", r"^주권매매거래정지"),
    ("board", r"^소속부변경"),
    ("unfair_no", r"^불성실공시법인미지정"),
    ("unfair_pre", r"^불성실공시법인지정예고"),
    ("unfair", r"^불성실공시법인지정"),
    ("ask", r"^조회공시요구"),
    ("ex", r"^(배당락|권리락|권배락|중간.*배당락)"),
    ("keep", r"상장유지결정|실질심사대상제외|심의대상제외"),
    ("warn", r"우려"),
    ("delist", r"정리매매|상장폐지결정|상장폐지기준해당|상장폐지절차재개"),
    ("review", r"상장적격성실질심사|실질심사|기업심사위원회|개선기간|개선계획|상장폐지|이의신청|상장공시위원회|상장·공시위원회"),
    ("lockup", r"의무보유"),
]
SEVERE = ("delist", "halt", "review", "admin", "alert")   # 화면 배지의 차례
LABEL = {"delist": "상장폐지 절차", "halt": "거래정지 중", "review": "상장폐지 심사", "admin": "관리종목", "alert": "투자주의 환기종목",
         "warn": "지정 우려 예고", "unfair": "불성실공시 지정", "unfair_pre": "불성실공시 예고", "ask": "조회공시 요구"}
SHORT_HALT = re.compile(r"\d+분|경과시점|장종료|장마감")


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if d is None else d


def dump(p, j):
    p.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def flat(t):
    return re.sub(r"\s+", "", re.sub(r"\[[^\]]*\]", "", t or ""))


def kind(title):
    t = flat(title)
    for k, rx in KINDS:
        if re.search(rx, t):
            # '절차 미진행'은 심사를 하지 않기로 했다는 안내라 상태로 세지 않아요
            return "etc" if k in ("review", "delist", "warn") and re.search(r"미진행|효력정지가처분신청접수", t) else k
    return "etc"


def parse(text):
    """검색 결과 한 쪽 → ([{r 접수번호, n 회사, t 제목, d 날짜}], 모두 몇 쪽)"""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S):
        m = re.search(r"rcpNo=(\d{14})", tr)
        c = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if m and len(c) >= 5:
            out.append({"r": m[1], "n": re.sub(r"\s+IR$", "", re.sub(r"^(유|코|넥|기)\s+", "", c[1])), "t": c[2], "d": c[4].replace(".", "-")})
    p = re.search(r"\[\d+/([\d,]+)\]\s*\[총", text)
    return out, int(p[1].replace(",", "")) if p else 0


def post(data):
    for i in range(4):
        try:
            r = requests.post(URL, headers=HEAD, timeout=20, data=data)
            if r.status_code == 200:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(3 + 3 * i)
    raise RuntimeError("DART 응답 없음")


def search(who, a, b):
    rows, p, n = [], 1, 1
    while p <= min(n, 40):
        x, n = parse(post({"currentPage": str(p), "maxResults": "100", "maxLinks": "10", "sort": "date", "series": "desc", "textCrpNm": "",
                           "textPresenterNm": who, "startDate": a.strftime("%Y%m%d"), "endDate": b.strftime("%Y%m%d")}))
        rows += x
        p += 1
        time.sleep(1)
    if len(rows) < (n - 1) * 100:
        raise RuntimeError(f"{n}쪽 가운데 일부만 받음")
    return rows


def body(rcp):
    from company import short_html  # noqa: PLC0415
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", short_html(rcp) or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?i)</(td|th|te|tu)>", " | ", h)))).strip()


def read(k, t):
    """본문에서 숫자·날짜만. 못 읽으면 None"""
    if k == "board":
        m = re.search(r"변경전 \| (.+?) \| 변경후 \| (.+?) \| .*?변경사유 \| (.+?) \|.*?변경일 \| (\d{4}-\d\d-\d\d)", t)
        return {"to": m[2].strip(), "why": m[3].strip()[:80], "on": m[4]} if m else None
    m = re.search(r"변경후 \| (.+?) \| 4", t)          # 정지기간변경: 'YYYY년 MM월 DD일~ …까지'
    if m:
        s = re.search(r"(\d{4})년 ?(\d+)월 ?(\d+)일", m[1])
        return {"from": f"{s[1]}-{int(s[2]):02}-{int(s[3]):02}" if s else None, "until": re.sub(r"^.*?~\s*", "", m[1]).strip()[:90]}
    a, b = re.search(r"정지일시 \| (\d{4}-\d\d-\d\d)", t), re.search(r"만료일시 \| (.+?) \|", t)
    return {"from": a[1], "until": b[1].strip()[:90]} if a and b else None


def why_of(t):
    m = re.search(r"\(((?:[^()]|\([^()]*\))+)\)\s*$", t)
    return m[1].strip() if m else ""


def states(ev, B, today):
    """한 종목의 공시(오래된 것부터) → 지금 걸려 있는 조치. 해제·유지 공시가 나오면 지워요"""
    S, ago = {}, lambda d: (today - datetime.strptime(d, "%Y-%m-%d").date()).days
    put = lambda k, e, **x: S.__setitem__(k, {"k": k, "l": LABEL[k], "d": e["d"], "why": x.pop("why", None) or why_of(e["t"]), "u": VIEW + e["r"], **x})  # noqa: E731
    for e in ev:
        k = e["k"]
        if "우선주" in e["t"]:       # 우선주만의 조치를 보통주에 붙이지 않아요
            continue
        if "관리종목지정사유추가" in flat(e["t"]) and ago(e["d"]) <= OLD_D:      # 사유가 '추가'됐다는 것은 이미 관리종목이라는 뜻
            put("admin", e, why="관리종목 지정사유 추가 안내로 확인")
        if k == "halt":
            b = B.get(e["r"])
            if b is None:            # 본문을 못 읽었으면 '정지 중'이라고 하지 않고 확인 필요로
                if ago(e["d"]) <= NOTE_D or "halt" in S:
                    put("halt", e, unread=True)
            elif re.fullmatch(r"\d{4}-\d\d-\d\d", b["until"]) and b["until"] < today.isoformat():
                S.pop("halt", None)          # 끝나는 날짜만 적혀 있고 그날이 지났으면 멈춘 상태로 두지 않아요
            elif not SHORT_HALT.search(b["until"]):
                put("halt", e, until=b["until"], since=b["from"])
        elif k == "resume":
            S.pop("halt", None)
            if re.search(r"상장유지|상장폐지사유해소|대상제외", flat(e["t"])):
                S.pop("review", None); S.pop("delist", None)
            if "정리매매" in flat(e["t"]):
                put("delist", e)
        elif k == "board":
            b = B.get(e["r"])
            if b:
                S.pop("admin", None); S.pop("alert", None)
                if "관리종목" in b["to"]:
                    put("admin", e, why=b["why"], since=b["on"])
                if "환기" in b["to"]:
                    put("alert", e, why=b["why"], since=b["on"])
        elif k == "keep":
            S.pop("review", None); S.pop("delist", None)
        elif k == "delist":
            S.pop("review", None)            # 심사가 끝나고 절차로 넘어간 것이라 둘을 함께 적지 않아요
            put("delist", e)
        elif k == "review":
            if "delist" not in S or "개선기간" in e["t"]:
                S.pop("delist", None)
                put("review", e)
        elif k == "lockup" and "환기종목" in e["t"] and "해제" not in e["t"]:
            put("alert", e)
        elif k == "warn" and ago(e["d"]) <= WARN_D:
            put("warn", e)
        elif k == "unfair" and ago(e["d"]) <= UNFAIR_D:
            S.pop("unfair_pre", None); put("unfair", e)
        elif k == "unfair_no":
            S.pop("unfair_pre", None)
        elif k == "unfair_pre" and ago(e["d"]) <= NOTE_D:
            put("unfair_pre", e)
        elif k == "ask" and ago(e["d"]) <= NOTE_D:
            put("ask", e)
    for k in ("review", "delist"):      # 반년 넘게 새 안내가 없고 거래정지도 아니면 끝난 일일 수 있어요. 배지에서는 빼고 '확인 필요'로만
        if k in S and "halt" not in S and ago(S[k]["d"]) > OLD_D:
            S[k]["old"] = True
    return [S[k] for k in LABEL if k in S]


def codes():
    """회사 이름 → 종목코드. 보드의 국내 시세 목록(전 종목)을 써요"""
    N = {}
    for r in load(ROOT / "docs/market/kr.json").get("rows") or []:
        N.setdefault(flat(r[1]).upper(), r[0])
    for c, v in (load(ROOT / "docs/themes.json").get("stocks") or {}).items():
        N.setdefault(flat(v[0]).upper(), c)
    return N


def need_body(ev, B):
    """상태를 정하는 데 필요한 본문만: 아직 풀리지 않은 거래정지와 마지막 소속부 변경"""
    out = []
    last = [e for e in ev if e["k"] in ("halt", "resume") and "우선주" not in e["t"]]
    while last and last[-1]["k"] == "halt":
        out.append(last.pop()["r"])
    b = [e["r"] for e in ev if e["k"] == "board"]
    return [r for r in out + b[-1:] if r not in B]


def build(rows, B, N, now, errors, ok_at, tries=None):
    today, lo = now.date(), (now.date() - timedelta(days=KEEP)).isoformat()
    by, market = {}, []
    for e in sorted(rows, key=lambda e: e["r"]):
        e = {**e, "t": re.sub(r"[_\s]+", " ", e["t"]).strip()}
        k = kind(e["t"])
        if e["d"] < lo or k == "skip":
            continue
        if e["n"] in WHO:
            if re.search(r"연초개장|휴장|매매거래시간|시장운영", flat(e["t"])):
                market.append([e["d"], e["t"], e["r"]])
            continue
        by.setdefault(e["n"], []).append({**e, "k": k})
    items = {}
    for n, ev in by.items():
        c = N.get(flat(n).upper())
        items[c or "n:" + n] = {"n": n, "mk": WHO[ev[-1]["w"]], "st": states(ev, B, today), "ev": [[e["d"], e["k"], e["t"], e["r"]] for e in reversed(ev)]}
    t = now.isoformat(timespec="seconds")
    cnt = {k: sum(any(s["k"] == k and not s.get("old") for s in x["st"]) for c, x in items.items() if not c.startswith("n:")) for k in LABEL}
    unread = sum(any(s.get("unread") for s in x["st"]) for x in items.values())
    return {"updated": t, "as_of_timestamp": ok_at, "max_age_hours": MAX_AGE_H, "source_tier": "primary_filing", "source_url": PAGE, "resolved": not errors,
            "from": lo, "labels": LABEL, "severe": list(SEVERE), "count": cnt, "unread": unread, "unmatched": sum(c.startswith("n:") for c in items),
            "gap": GAP, "errors": errors, "market": market[::-1][:6], "items": items}


def problems(j, g):
    E = [f"{k}: 출처 칸이 비었어요" for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url") if j and not j.get(k)]
    for c, x in (j.get("items") or {}).items():
        E += [f"{x['n']}: 모르는 상태 {s['k']}" for s in x["st"] if s["k"] not in LABEL]
        E += [f"{x['n']}: 만료 일시를 모르는데 정지 중이라고 했어요" for s in x["st"] if s["k"] == "halt" and not s.get("until") and not s.get("unread")]
    for k, l in LABEL.items():
        s = (g.get("states") or {}).get(k) or {}
        if s.get("label") != l or not all(s.get(f) for f in ("mean", "so", "judge")) or len(s.get("flow") or []) < 2:
            E.append(f"krx_guide.json: {l} 설명이 모자라거나 이름이 달라요")
    return E


def main():
    if "--check" in sys.argv:
        E = problems(load(OUT), load(GUIDE))
        print("\n".join(E) or "거래소 시장조치 자료·설명 이상 없음")
        return 1 if E else 0
    limit = time.time() + 60 * float(sys.argv[sys.argv.index("--budget") + 1] if "--budget" in sys.argv else 4)
    now, C, errors = datetime.now(KST), load(CACHE), {}
    R, B, done = C.get("rows") or {}, C.get("body") or {}, C.get("done") or {}   # done: 달마다 다 받았는지
    today = now.date()
    for who in WHO:
        try:
            for e in search(who, today - timedelta(days=BACK), today):
                R[e["r"]] = {**e, "w": who}
            gap = datetime.fromisoformat(C["ok"][who]).date() if (C.get("ok") or {}).get(who) else None
            if gap and (today - gap).days >= BACK:      # 며칠 쉬었으면 그 사이의 달을 다시 받아요
                done = {k: v for k, v in done.items() if not (k.startswith(who) and k[-7:] >= gap.strftime("%Y-%m"))}
            C.setdefault("ok", {})[who] = now.isoformat(timespec="seconds")
            m = today.replace(day=1)
            while m >= (today - timedelta(days=KEEP)).replace(day=1):
                key, end = f"{who}:{m:%Y-%m}", (m + timedelta(days=32)).replace(day=1) - timedelta(days=1)
                if key not in done:
                    if time.time() > limit:
                        errors[WHO[who]] = f"{m:%Y-%m} 이전 공시는 아직 받는 중이에요"
                        break
                    for e in search(who, m, min(end, today)):
                        R[e["r"]] = {**e, "w": who}
                    done[key] = 1
                m = (m - timedelta(days=1)).replace(day=1)
        except RuntimeError as x:
            errors[WHO[who]] = str(x)
    if not R:
        print("한 건도 못 받아 지난 결과를 그대로 둬요", errors)
        return 0
    lo = (today - timedelta(days=KEEP + 5)).isoformat()
    R = {r: e for r, e in R.items() if e["d"] >= lo}
    by = {}
    for r in sorted(R):
        k = kind(R[r]["t"])
        by.setdefault(R[r]["n"], []).append({**R[r], "k": k})
    want = sorted({r for ev in by.values() for r in need_body(ev, B)}, reverse=True)
    for r in want:
        if time.time() > limit:
            break
        try:
            b = read(kind(R[r]["t"]), body(r))
        except Exception as x:  # noqa: BLE001  (한 공시를 못 읽어도 나머지는 계속)
            print("본문 못 읽음", r, type(x).__name__)
            continue
        if b:
            B[r] = b
        time.sleep(0.4)
    left = sum(r not in B for r in want)
    ok = min((C.get("ok") or {}).get(w) or "" for w in WHO)
    dump(CACHE, {"ok": C.get("ok") or {}, "done": done, "rows": R, "body": {r: b for r, b in B.items() if r in R}})
    j = build(R.values(), B, codes(), now, errors, ok or load(OUT).get("as_of_timestamp"))
    E = problems(j, load(GUIDE))
    if E:
        print("\n".join(E), file=sys.stderr)
        return 1
    dump(OUT, j)
    print("저장 docs/krx.json", len(j["items"]), "곳", j["count"], "본문 남음", left, errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
