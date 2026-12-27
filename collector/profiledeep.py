"""🏢 회사 프로필 '항목별 인사이트' (2026-12-27 사용자 요청) -> docs/profile_deep/<시장>_<코드>.json (main 에 직접 커밋)

한 줄 요약(profile_ai.json)만으로는 '그래서 무엇이 언제 어떻게 되는지' 알 수 없어서, 일곱 항목마다 카드로 풀어 적어요:
새로 더해진 품목·사업 / 판매량·가동 / 직원 / 연구개발 / 공장·설비 / 고객·판매처 / 굵직한 계약·인수.
카드 한 장 = 사실(언제 결정, 어디, 지금 단계, 언제 끝, 얼마) + 앞으로(예상되는 변화, 언제부터 숫자에 보이나, 이익 효과,
회사와 주주에게 돌아가는 것, 시장 반응) + 리스크 + 다음에 확인할 것.

  python collector/profiledeep.py --dump FILE [--n 3]   예약 작업이 채울 회사와 쓰는 법
  python collector/profiledeep.py --finish              주가 반응 계산과 index.json 다시 만들기(AI 없음)
  python collector/profiledeep.py --check               형식·출처·말투 검사(게이트)
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))

DIR = ROOT / "docs" / "profile_deep"
KST = timezone(timedelta(hours=9))
N = 3  # 하룻밤에 채우는 회사 수

# 항목 이름과, 카드마다 빠지면 안 되는 사실 칸. 모르는 칸은 지우지 말고 resolved:false 로 '확인 안 됨'이라고 적어요.
SEC = {
    "new_items": ("새로 더해진 품목·사업", ["시작한 때", "지금 단계", "고객·시장", "지금 매출", "예상 매출"]),
    "volume": ("판매량·가동", ["지금 수준", "전과 비교", "그 까닭", "남은 여력"]),
    "people": ("직원", ["지금 인원", "흐름", "늘거나 준 곳", "1인당 매출"]),
    "rnd": ("연구개발", ["쓰는 돈", "매출 대비", "어디에 쓰나", "지금 단계", "결과가 나올 때"]),
    "plants": ("공장·설비", ["결정한 때", "위치", "지금 단계", "완공 예정", "만드는 품목", "투자 금액", "예상 매출"]),
    "customers": ("고객·판매처", ["누구에게 파나", "쏠린 정도", "거래 조건", "바뀌는 점"]),
    "deals": ("굵직한 계약·인수", ["언제", "상대", "금액", "기간", "매출로 잡히는 때"]),
}
OUT = {"expect": "예상되는 변화", "when": "언제부터 숫자에 보이나", "profit": "이익 효과", "holder": "회사와 주주에게 돌아가는 것", "market": "시장 반응"}
MARKET = {"new_items", "plants", "deals"}  # 시장 반응 칸이 꼭 있어야 하는 항목
STEPS = ["검토", "결정", "착공", "준공", "시험 가동", "상업 생산"]
TIERS = {"TIER_1_FILING_TRADE", "TIER_2_COMPANY", "TIER_2_PRESS"}
SRC_KEYS = ("title", "url", "as_of_timestamp", "max_age_hours", "source_tier")
UNKNOWN = "확인 안 됨"
GUESS = re.compile(r"추정|추산|증권사|컨센서스")
INNER = re.compile(r"PENDING_SOURCE|ESTIMATE|resolved|TIER_\d|\bs\d+\b|null")

HOW = (
    "todo 의 회사마다 docs/profile_deep/<시장>_<코드>.json (예: kr_457190.json) 을 schema 모양으로 만든다. "
    "사용자가 원하는 것은 요약이 아니라 인사이트다: 공장이면 언제 결정됐고, 부지는 어디고, 착공해서 짓는 중인지 아직 시작 전인지, 언제 완공이고, "
    "완공되면 무엇을 만들고, 예상 매출과 시장 반응, 회사와 주주에게 돌아가는 것, 언제부터 숫자에 반영되는지, 리스크와 이익 효과까지. 다른 여섯 항목도 똑같이 쓴다. "
    "먼저 data·texts·research(종목 딥리서치)·events(공시)를 읽고, 빈칸은 웹 검색으로 회사 발표·공시 내용·언론 본문을 열어 채운다. "
    "언론은 `python3 -c \"import sys;sys.path.insert(0,'collector');import permits;print(permits.ok('도메인'))\"` 가 True 인 곳을 쓰고, 기사 글은 옮기지 말고 사실만 우리말로 다시 쓴다. "
    "한 항목에 카드는 1~3장, 큰 일부터. facts 에는 need 의 칸을 모두 넣는다. 못 찾은 칸은 지어내지 말고 v='확인 안 됨…', resolved:false 로 두고 무엇을 찾아봤는지 한마디 적는다. "
    "착공·준공은 공시나 보도로 확인된 단계까지만 step 에 적는다(부지를 샀다고 착공이 아니다). "
    "회사가 밝힌 숫자는 그대로, 증권사 전망이나 직접 계산한 값은 est:true 로 두고 계산식을 적는다. 한 매체 보도는 확정처럼 쓰지 않는다. "
    "out 은 해석이다. 조건을 붙여 쓰고('…하면 …할 수 있어요'), 이익 효과에는 좋은 쪽과 나쁜 쪽(감가상각·이자·초기 가동 비용)을 함께 적는다. "
    "주가 반응은 react_on 에 공시·발표 날짜만 적으면 --finish 가 계산한다. 주가가 움직인 까닭은 확인된 것이 없으면 적지 않는다. "
    "해당이 없는 항목(생산 설비 없는 회사 등)은 {\"na\": \"까닭 한 문장\"} 한 장으로 둔다. "
    "글은 쉬운 우리말 '~해요'체, 한 문장에 한 가지. 사고팔라는 말, 목표 주가, 비중 조언은 쓰지 않는다. PENDING_SOURCE 같은 내부 낱말도 글에 쓰지 않는다. "
    "다 쓰면 쓴 숫자가 자료에 있는지 스크립트로 대조하고, `--finish` 와 `--check` 를 돌려 '이상 없음'이 나온 다음 docs/profile_deep/ 만 main 에 커밋한다."
)
SCHEMA = {
    "id": "kr:457190", "name": "회사 이름", "t": "정리한 시각 ISO(+09:00)", "by": "scheduled", "sig": "todo 의 sig 그대로",
    "src": {"s1": {"title": "공시·기사 제목(매체)", "url": "https://…", "as_of_timestamp": "자료 날짜 ISO", "max_age_hours": 2880,
                   "source_tier": "TIER_1_FILING_TRADE(공시·정기보고서) | TIER_2_COMPANY(회사 발표) | TIER_2_PRESS(언론·증권사)", "note": "본문을 못 읽었으면 '본문 미열람'"}},
    "sec": {"plants": [{
        "title": "카드 제목(무엇이 어떻게 되는지 한 줄)", "stage": "지금 단계 짧게(예: 부지 매입, 착공 확인 전)", "step": "plants 만: " + " / ".join(f"{i}={x}" for i, x in enumerate(STEPS)),
        "facts": [{"k": "결정한 때", "v": "값", "src": ["s1"], "est": "추정·계산이면 true", "resolved": "확인 못 했으면 false"}],
        "out": {k: v for k, v in OUT.items()}, "risk": ["조심할 점"], "next": [{"when": "2027-02-19 또는 '2027년 1분기'", "what": "무엇을 확인하나"}],
        "react_on": "2026-08-26 (공시·발표일, 없으면 뺌)"}]},
}


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def fname(key):
    return key.replace(":", "_") + ".json"


def sig_of(o):
    s = o.get("src") or {}
    m = s.get("main") or {}
    return (m.get("rcp") or m.get("u") or "") + "|" + ((s.get("q") or {}).get("rcp") or "")


def files():
    return sorted(p for p in DIR.glob("*.json") if p.name != "index.json")


# ---------------------------------------------------------------- 검사
def _texts(card):
    for f in card.get("facts") or []:
        yield f.get("k", ""), f.get("v", "")
    for k, v in (card.get("out") or {}).items():
        yield k, v
    for v in card.get("risk") or []:
        yield "risk", v
    for x in card.get("next") or []:
        yield "next", x.get("what", "")
    for k in ("title", "stage", "na"):
        if card.get(k):
            yield k, card[k]


def check_one(d, name=""):
    """틀린 점 목록. 비면 이상 없음."""
    from boardcheck import DIRECT  # noqa: PLC0415
    bad = []
    src = d.get("src") or {}
    say = lambda *a: bad.append(" · ".join(str(x) for x in (name or d.get("name"), *a)))  # noqa: E731
    for k in ("id", "name", "t", "sig", "sec"):
        if not d.get(k):
            say(f"{k} 칸이 비었음")
    for s, x in src.items():
        for k in SRC_KEYS:
            if not x.get(k):
                say(f"출처 {s} 에 {k} 없음")
        if x.get("source_tier") not in TIERS:
            say(f"출처 {s} 의 등급 이름이 다름: {x.get('source_tier')}")
        if not str(x.get("url") or "").startswith("https://") and not str(x.get("url") or "").startswith("http://"):
            say(f"출처 {s} 주소가 이상함")
    for k in (d.get("sec") or {}):
        if k not in SEC:
            say(f"모르는 항목 {k}")
    for k, (lab, need) in SEC.items():
        cards = (d.get("sec") or {}).get(k)
        if not cards:
            say(lab, "카드가 없음(해당이 없으면 na 로 까닭을 적기)")
            continue
        for c in cards:
            t = c.get("title") or c.get("na") or "?"
            for where, v in _texts(c):
                if DIRECT.search(v):
                    say(lab, t, f"권유로 들리는 말: {DIRECT.search(v).group(0)}")
                if INNER.search(v):
                    say(lab, t, f"내부 낱말이 글에 있음: {INNER.search(v).group(0)}")
            if c.get("na"):
                continue
            if not c.get("title") or not c.get("stage"):
                say(lab, t, "제목이나 지금 단계가 없음")
            have = [f.get("k") for f in c.get("facts") or []]
            for n in need:
                if n not in have:
                    say(lab, t, f"'{n}' 칸이 없음")
            for f in c.get("facts") or []:
                if f.get("resolved") is False:
                    if UNKNOWN not in f.get("v", ""):
                        say(lab, t, f"'{f.get('k')}' 은 확인 전인데 '{UNKNOWN}' 이라고 적지 않음")
                    continue
                if not f.get("v"):
                    say(lab, t, f"'{f.get('k')}' 이 비었음")
                if UNKNOWN in f.get("v", "")[:12]:
                    say(lab, t, f"'{f.get('k')}' 은 '{UNKNOWN}' 인데 resolved:false 가 없음")
                if not f.get("src"):
                    say(lab, t, f"'{f.get('k')}' 에 출처가 없음")
                for s in f.get("src") or []:
                    if s not in src:
                        say(lab, t, f"'{f.get('k')}' 의 출처 {s} 가 목록에 없음")
                if GUESS.search(f.get("v", "")) and not f.get("est"):
                    say(lab, t, f"'{f.get('k')}' 은 전망·계산인데 est 표시가 없음")
            out = c.get("out") or {}
            for o in OUT:
                if not out.get(o) and (o != "market" or (k in MARKET and not c.get("react_on"))):
                    say(lab, t, f"'{OUT[o]}' 칸이 없음")
            if not c.get("risk"):
                say(lab, t, "리스크가 없음")
            if not c.get("next") or any(not x.get("when") or not x.get("what") for x in c.get("next") or []):
                say(lab, t, "다음에 확인할 것(때·무엇)이 없음")
            if k == "plants" and not (isinstance(c.get("step"), int) and 0 <= c["step"] < len(STEPS)):
                say(lab, t, "공장 단계(step)가 없음")
    return bad


# ---------------------------------------------------------------- 주가 반응·목차
def react(chart, day):
    """발표 전날 종가와 견준 1·5·20거래일 뒤, 가장 최근 종가. 까닭은 붙이지 않아요."""
    if not chart or not day or chart[0][0] >= day:
        return None
    i = max(k for k, x in enumerate(chart) if x[0] < day)
    if i + 1 >= len(chart):
        return None
    base = chart[i][1]
    pct = lambda x: round((x[1] / base - 1) * 100, 1)  # noqa: E731
    return {"on": day, "base": [chart[i][0], base], "after": [[n, chart[i + n][0], pct(chart[i + n])] for n in (1, 5, 20) if i + n < len(chart)],
            "last": [chart[-1][0], chart[-1][1], pct(chart[-1])]}


def finish():
    w = {}
    for o in (load(ROOT / "docs" / "watch.json", {}) or {}).get("items") or []:
        w[str(o.get("id") or o.get("code")).split(".")[0]] = o.get("chart") or []
    idx = {}
    for p in files():
        d = load(p)
        for cards in d["sec"].values():
            for c in cards:
                r = react(w.get(d["id"].split(":")[1]), c.get("react_on"))
                if r:
                    c["react"] = r
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        pl = [{"title": c["title"], "stage": c["stage"], "end": next((f["v"] for f in c["facts"] if f["k"] == "완공 예정"), "")} for c in d["sec"].get("plants") or [] if not c.get("na")]
        idx[d["id"]] = {"name": d["name"], "t": d["t"], "sig": d["sig"], "plants": pl}
    out = {"updated": datetime.now(KST).isoformat(timespec="seconds"), "items": idx}
    (DIR / "index.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"주가 반응과 목차를 다시 만들었어요: {len(idx)}곳")


def check():
    bad = []
    idx = (load(DIR / "index.json", {}) or {}).get("items") or {}
    for p in files():
        d = load(p)
        if not d:
            bad.append(f"{p.name} 을 읽지 못함")
            continue
        bad += check_one(d)
        if fname(d.get("id", "")) != p.name:
            bad.append(f"{p.name} 의 id 가 파일 이름과 다름: {d.get('id')}")
        if (idx.get(d.get("id")) or {}).get("t") != d.get("t"):
            bad.append(f"{p.name} 이 목차와 다름 → --finish 를 다시 돌리기")
    if len(idx) != len(files()):
        bad.append("목차(index.json)의 회사 수가 파일 수와 다름 → --finish")
    for b in bad:
        print("✗", b)
    print(f"항목별 인사이트 {len(files())}곳: " + (f"고칠 것 {len(bad)}개" if bad else "이상 없음"))
    return 1 if bad else 0


# ---------------------------------------------------------------- 예약 작업용
BIG = {"plant", "contract", "mna", "tech"}


def pick(items, idx, n=N):
    """채울 회사: 없는 감시 종목 → 새 보고서·새 공시가 나온 회사 → 발굴·투자검토 → 나머지(시가총액 큰 순)."""
    out = []
    for o in items:
        key = o["mk"] + ":" + o["code"]
        cur, tags = idx.get(key), set(o.get("tags") or [])
        rank = 0 if "감시" in tags else 2 if tags & {"발굴", "검토"} else 3
        why = "처음"
        if cur:
            new = [e for e in o.get("events") or [] if e.get("k") in BIG and e.get("d", "") > cur["t"][:10]]
            if new:
                why = "새 공시 " + new[0]["d"] + " " + new[0]["t"][:40]
            elif cur.get("sig") != sig_of(o):
                why = "새 보고서"
            else:
                continue
            rank = 0 if "감시" in tags else 1
        out.append((rank, -(o.get("cap") or 0), key, why, o))
    out.sort(key=lambda x: x[:3])
    return [(k, why, o) for _, _, k, why, o in out[:n]], len(out)


def dump(path, n):
    prof = load(ROOT / "docs" / "profile.json", {}) or {}
    tx = load(ROOT / "data" / "profile_texts.json", {}) or {}
    ai = (load(ROOT / "docs" / "profile_ai.json", {}) or {}).get("items") or {}
    rs = (load(ROOT / "docs" / "watch_research.json", {}) or {}).get("items") or {}
    idx = (load(DIR / "index.json", {}) or {}).get("items") or {}
    todo, left = pick(prof.get("items") or [], idx, n)
    rows = [{"id": k, "name": o["name"], "why": why, "file": "docs/profile_deep/" + fname(k), "sig": sig_of(o), "now": load(DIR / fname(k)), "short": ai.get(k),
             "data": {a: b for a, b in o.items() if a != "tags"}, "texts": tx.get(k),
             "research": rs.get(o["code"]) or next((v for r, v in rs.items() if r.split(".")[0] == o["code"]), None)} for k, why, o in todo]
    Path(path).write_text(json.dumps({"how": HOW, "need": {k: {"이름": a, "facts": b} for k, (a, b) in SEC.items()}, "out": OUT, "schema": SCHEMA, "todo": rows},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"항목별 인사이트를 쓸 회사 {len(rows)}곳: " + ", ".join(f"{r['name']}({r['why']})" for r in rows) + f" · 남은 회사 {left}곳 -> {path}")


if __name__ == "__main__":
    A = sys.argv
    if "--dump" in A:
        dump(A[A.index("--dump") + 1], int(A[A.index("--n") + 1]) if "--n" in A else N)
    elif "--finish" in A:
        finish()
    else:
        sys.exit(check())
