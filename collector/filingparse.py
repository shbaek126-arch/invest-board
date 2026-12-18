"""공시 본문에서 숫자 읽기 (2026-12-18) — 우선 '신규시설투자등'

딥리서치(docs/watch_research.json)의 capex_timeline 금액이 '미확인'으로 남지 않게,
감시 종목(국내)의 신규시설투자 공시(정정 공시 포함) 본문을 받아 금액·자기자본 대비·기간·목적을 읽어요.

  결과: docs/filings.json (data 브랜치)
    items[접수번호] = {stock, name, d, t, kind:"capex", corrected, amount_won, equity_won, equity_pct,
                       start, end, target, purpose, board_date, corrections:[{item, before, after}], lines:[읽은 줄]}
  대상: watch.json 감시 종목의 공시 중 제목에 '시설투자'가 든 것 + watch_research.json 출처 중 같은 제목의 DART 접수번호
  한 번 읽은 공시는 다시 받지 않아요(정정 공시는 접수번호가 달라서 따로 읽혀요).

  python collector/filingparse.py                 # 새 공시만 받아 읽기 (GitHub Actions watch.yml)
  python collector/filingparse.py --rcp 2025…     # 이 접수번호만 (시험)
  python collector/filingparse.py --text 파일     # 받아 둔 본문 글로 읽기만 (시험)

본문은 OpenDART(DART_API_KEY 있으면) 또는 DART 웹(company.short_html)으로 받아요. 클라우드 샌드박스에서는 DART 에 못 가요.
"""
import html
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
D = ROOT / "docs"
OUT = D / "filings.json"
KST = timezone(timedelta(hours=9))
KEEP_DAYS = 800       # 2년 남짓 된 공시까지 (딥리서치 설비투자 일정용)
MAX_FETCH = 8         # 한 번에 새로 받는 공시 수
RCP = re.compile(r"rcpNo=(\d{14})")
CAPEX_T = re.compile(r"시설\s*투자")


def flat(h):
    """공시 HTML/XML → 칸을 ' | ' 로 이은 줄 글"""
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h or "")
    h = re.sub(r"(?i)</(td|th|te|tu)>", " | ", h)
    h = re.sub(r"(?i)<(br|/p|/tr|/div|/title)[^>]*>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h)).replace("\u00a0", " ")
    out = []
    for x in t.splitlines():
        x = re.sub(r"\s*\|\s*(\|\s*)*", " | ", re.sub(r"[ \t]+", " ", x)).strip(" |")
        if x:
            out.append(x)
    return "\n".join(out)


NUM = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$|^-?\d+(\.\d+)?$")
DATE = re.compile(r"(\d{4})\s*[-.년/]\s*(\d{1,2})\s*[-.월/]\s*(\d{1,2})")


def to_num(s):
    s = (s or "").replace(" ", "")
    return float(s.replace(",", "")) if NUM.match(s) else None


def to_date(s):
    m = DATE.search(s or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


# 칸 이름 → (결과 키, 값 종류)
FIELDS = [
    (re.compile(r"투자\s*금액\s*\(\s*원\s*\)"), "amount_won", "num"),
    (re.compile(r"자기\s*자본\s*대비\s*\(\s*%\s*\)"), "equity_pct", "num"),
    (re.compile(r"^\s*(?:\d\.\s*)?자기\s*자본\s*\(\s*원\s*\)"), "equity_won", "num"),
    (re.compile(r"(?:투자\s*기간\s*)?시작\s*일"), "start", "date"),
    (re.compile(r"(?:투자\s*기간\s*)?종료\s*일"), "end", "date"),
    (re.compile(r"이사회\s*결의\s*일"), "board_date", "date"),
    (re.compile(r"투자\s*대상"), "target", "text"),
    (re.compile(r"투자\s*목적"), "purpose", "text"),
]


def cells_of(text):
    """줄 글 → 칸 목록. 표 칸이 ' | ' 로 이어진 글과, 칸마다 줄이 바뀐 글(DART 웹 뷰어) 모두 받아요.
    '(%)'·'(원)'처럼 칸 이름이 줄에서 잘려 넘어온 조각은 앞 칸에 붙여요."""
    out = []
    for line in (text or "").splitlines():
        for c in line.split("|"):
            c = c.strip()
            if not c:
                continue
            if out and re.fullmatch(r"\((%|원|주|톤)\)", c):
                out[-1] += c
            else:
                out.append(c)
    return out


def parse_capex(text):
    """신규시설투자등 본문 → 읽은 값. 정정 공시는 '정정 전 / 정정 후' 두 값을 corrections 에 따로 담고,
    본문(정정 뒤 전체 서식)이 있으면 그 값을, 없으면 정정 후 값을 최종값으로 써요. 못 읽은 칸은 넣지 않아요(= 미확인)."""
    out, corr, lines = {}, [], []
    cells = cells_of(text)
    label = lambda c: next(((k, kind) for rx, k, kind in FIELDS if rx.search(c)), None)  # noqa: E731
    head = re.compile(r"^\d+\.\s|^-\s")
    for i, c in enumerate(cells):
        hit = label(c)
        if not hit or len(c) > 40:
            continue
        k, kind = hit
        vals = []
        for x in cells[i + 1:i + 4]:
            if label(x) or (head.match(x) and kind != "text"):
                break
            if x == "-":
                continue
            if kind == "num":
                v = to_num(x)
            elif kind == "date":
                v = to_date(x) if DATE.fullmatch(x.strip()) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", x.strip()) else None
            else:
                v = x[:200]
            if v is None:
                break
            vals.append(v)
            if kind == "text":
                break
        if not vals:
            continue
        lines.append(" | ".join([c] + [str(v) for v in vals]))
        if len(vals) >= 2:
            corr.append({"item": k, "before": vals[0], "after": vals[1]})
        else:
            out[k] = vals[0]
    for c in corr:
        out.setdefault(c["item"], c["after"])
    if corr:
        out["corrections"] = corr
    if "amount_won" in out and out.get("equity_won") and "equity_pct" not in out:
        out["equity_pct"] = round(out["amount_won"] / out["equity_won"] * 100, 2)
        out["equity_pct_calc"] = True
    out["lines"] = lines[:20]
    return out


FIELDS_ANY = re.compile("|".join(rx.pattern for rx, _, _ in FIELDS))


def eok(v):
    return None if v is None else round(v / 1e8, 1)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def targets():
    """감시 종목 공시 + 딥리서치 출처에서 '시설투자' 공시 접수번호"""
    W = load(D / "watch.json", {}) or {}
    R = (load(D / "watch_research.json", {}) or {}).get("items") or {}
    cut = (datetime.now(KST) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    out = {}
    for it in W.get("items") or []:
        if it.get("type") != "kr":
            continue
        for d in it.get("disc") or []:
            m = RCP.search(d.get("u") or "")
            if m and CAPEX_T.search(d.get("t") or "") and (d.get("d") or "") >= cut:
                out[m.group(1)] = {"stock": it["id"], "name": it.get("name"), "d": d.get("d"), "t": d.get("t")}
    for sid, x in R.items():
        for s in x.get("sources") or []:
            m = RCP.search(s.get("url") or "")
            if m and CAPEX_T.search(s.get("title") or ""):
                out.setdefault(m.group(1), {"stock": sid, "name": None, "d": s.get("date"), "t": s.get("title")})
    return out


def fetch(rcp):
    from company import short_html  # noqa: PLC0415
    return flat(short_html(rcp))


def run(only=None):
    doc = load(OUT, {}) or {}
    items = doc.get("items") or {}
    tg = targets()
    if only:
        tg = {r: tg.get(r, {"stock": None, "name": None, "d": None, "t": None}) for r in only}
    n = 0
    for rcp, meta in sorted(tg.items(), key=lambda x: x[1].get("d") or "", reverse=True):
        old = items.get(rcp) or {}
        if not only and old and (old.get("amount_won") is not None or old.get("tries", 1) >= 3):
            continue  # 이미 읽었거나, 세 번 해도 못 읽은 것
        if n >= MAX_FETCH:
            break
        n += 1
        try:
            text = fetch(rcp)
        except Exception as e:  # noqa: BLE001
            print("  본문 실패", rcp, str(e)[:100], file=sys.stderr)
            continue
        p = parse_capex(text)
        rec = {**meta, "kind": "capex", "corrected": bool(re.search(r"정정", meta.get("t") or "") or p.get("corrections")),
               **p, "amount_eok": eok(p.get("amount_won")),
               "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}", "read": datetime.now(KST).isoformat(timespec="seconds")}
        if "amount_won" not in p:
            rec["tries"] = old.get("tries", 0) + 1 if old.get("amount_won") is None and old else 1
            rec["note"] = "본문에서 투자금액을 못 읽었어요(서식이 다르거나 본문을 못 받음) — 미확인"
            rec["head"] = text[:600]
        items[rcp] = rec
        print(" ", rcp, meta.get("name") or meta.get("stock"), meta.get("t"), "→ 금액", rec.get("amount_eok"), "억 원,",
              "자기자본 대비", p.get("equity_pct"), "%,", p.get("start"), "~", p.get("end"))
        time.sleep(1)
    keep = set(targets()) | set(only or [])
    doc = {"updated": datetime.now(KST).isoformat(timespec="seconds"),
           "note": "공시 본문에서 읽은 숫자(filingparse.py). 못 읽은 칸은 없음 = 미확인. amount_eok = 투자금액 억 원",
           "items": {k: v for k, v in items.items() if k in keep}}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("공시 숫자", len(doc["items"]), "건 ->", OUT.name)


def main():
    a = sys.argv[1:]
    if "--text" in a:
        t = Path(a[a.index("--text") + 1]).read_text(encoding="utf-8")
        print(json.dumps(parse_capex(flat(t) if "<" in t else t), ensure_ascii=False, indent=1))
        return
    run(a[a.index("--rcp") + 1].split(",") if "--rcp" in a else None)


if __name__ == "__main__":
    main()
