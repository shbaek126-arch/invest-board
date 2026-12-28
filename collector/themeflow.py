"""🧭 전체 산업 흐름과 테마 형성 (2026-12-28 사용자 요청)

왜: 뉴스 하나(예: 로봇 손)를 보고 끝내지 않고, 전체 산업에서 어떤 테마가 새로 움직이고 퍼지고 식는지,
그 소식이 얼마나 퍼질 힘이 있는지, 앞으로 투자를 생각해 볼 만한지, 어느 회사와 이어지는지 보려고 만들었어요.

  python3 collector/themeflow.py --build          docs/theme_flow.json (data 브랜치, perf.yml 이 하루 한 번, AI·열쇠 없음)
  python3 collector/themeflow.py --dump 파일       보이토스가 이번에 조사할 산업군, 후보 기사, 움직이는 테마, 쓰는 법
  python3 collector/themeflow.py --check          docs/flow_ai.json 형식·근거 점검 (문제가 있으면 실패)

- 형성 단계는 주가만으로 재는 '시장의 관심'이에요. 산업이 실제로 커지는지는 산업 진단(industry_ai.json)이 따로 판정해요.
- 시장 전체가 오르내린 몫을 빼려고, 속한 종목의 가운데 값에서 국내 전체 종목의 가운데 값을 뺀 값(%p)으로 재요.
- docs/flow_ai.json(소식별 인사이트, 보드가 더한 테마)은 main 에 직접 커밋해요. history 와 log 의 지난 줄은 고치지 않아요.
"""
import json
import re
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import industry  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
KST = timezone(timedelta(hours=9))
MIN_N = 4        # 종목이 이보다 적은 테마는 한 종목에 휘둘려서 단계를 정하지 않아요
OLD_DAYS = 14    # 소식 인사이트가 이만큼 지나면 '오래됨'. 화면의 TF_OLD 와 같게
FIRST_NO = 900001  # 보드가 더한 테마의 번호. 네이버 번호(세 자리)와 겹치지 않아요

# 단계 이름과 기준(%p). 숫자를 바꾸면 화면 설명·tips.js·read_guide.json 도 함께 바꿔요
STAGES = ("새로 움직임", "퍼지는 중", "오른 뒤 쉼", "일부 종목만", "식는 중", "잠잠", "자료 부족")
CUT = {"w": 3, "m": 7, "q": 10, "gap": 8}

# 산업 진단의 산업 ↔ 네이버 테마 번호. 한 산업에 속한 회사가 너무 넓게 섞이지 않게 본업에 가까운 테마만 골랐어요
MAP = {
    "반도체": [14, 12, 536, 307, 155], "AI·데이터센터": [619, 529, 545, 560], "소프트웨어·보안": [276, 17, 55], "통신": [126, 92, 373],
    "디스플레이·전자부품": [9, 287, 405, 41], "로봇": [505, 587], "2차전지": [446, 445, 449], "전고체 배터리": [472], "수소": [386, 559],
    "원전": [205], "전력기기·전력망": [123, 178, 229], "태양광·풍력": [191, 188], "정유·화학": [185, 180], "철강·비철금속": [62, 72, 171],
    "자동차·전기차": [159, 27], "조선": [30, 94], "방산": [144], "우주항공": [200, 379], "해운·항공·물류": [36, 166, 141],
    "기계·건설장비": [297, 378], "건설·부동산": [154, 322, 44], "바이오·제약": [172, 241, 540, 389], "의료기기": [175, 174, 513],
    "은행·증권·보험": [165, 151, 164, 283], "가상자산·핀테크": [331, 342, 582, 531], "화장품·패션": [110, 32], "식품": [113, 86, 90],
    "유통·여행": [136, 318, 147, 407], "게임": [42], "엔터·콘텐츠": [128, 98, 127, 488],
}

REACH = ("큼", "보통", "작음", "아직 모름")                         # 파급력
VIEWS = ("숫자가 따라옴", "조건 확인 먼저", "기대가 앞섬", "부담이 큼")   # 투자 관점(상태 표현이고 매매 지시가 아니에요)
RELS = ("공식 확인", "거래 확인", "협의 보도", "증권사 추정", "같은 분야")   # 회사와 소식이 이어진 정도

HOW = """소식 하나를 요약하고 끝내지 않고 '그래서 산업과 테마가 어떻게 움직이나'까지 답해요. 비전문가가 읽는 ~요 말투로 써요.
1. groups 의 차례대로 산업군 하나나 둘을 골라요(오래 안 다룬 곳부터). news 에서 파급력이 커 보이는 소식을 하나 고르고 본문을 연 출처를 셋 이상 모아요.
   사용자가 준 자료나 한 기사에 있는 말도 그대로 옮기지 말고 원문·공시·다른 매체로 다시 확인하고, 다르면 user_check 나 conflicts 에 남겨요.
2. 파급력(reach): 크기(큼·보통·작음·아직 모름)와 까닭, 어디로 어떤 차례로 퍼지는지(steps). 숫자로 이미 나타난 것과 기대만 있는 것을 나눠요.
3. 투자 관점(view·invest): '앞으로 투자를 생각해도 괜찮은가'에 숫자가 따라옴 / 조건 확인 먼저 / 기대가 앞섬 / 부담이 큼 가운데 하나로 답하고,
   무슨 뜻(mean) → 어떻게 읽나(so) → 이렇게 되면 이렇게 돼요(flow 둘 이상) → 판단에 쓰는 법(judge)을 모두 적어요. 사라·팔아라·비중·목표가는 쓰지 않아요.
4. 연관 회사(companies): 대기업이면 자회사·지분 보유 회사·협력사까지 찾아요(보드 ownership.json, DART 원문). 이어진 정도(rel)를 꼭 나눠요:
   공식 확인(공시·회사 발표) / 거래 확인(공급 사실이 보도나 공시로 확인) / 협의 보도 / 증권사 추정 / 같은 분야(이 소식과 직접 관계는 확인 안 됨).
   관계가 나쁜 쪽으로 닿는 회사도 적어요.
5. 전망(outlook)은 시기마다 한 줄. 회사 계획과 증권사 추정은 est: true. 확정 못 한 것은 gaps 에.
6. 테마 카테고리: moves 와 소식에 맞는 테마가 themes_have 에 없으면 flow_ai.json 의 themes 에 새 테마를 더해요(번호는 마지막 번호 + 1, 종목 4곳 이상, 넣은 까닭과 뺀 까닭).
   산업 명단(industry_ai.json catalog)에 없는 산업이면 catalog 에 한 줄 더해요.
7. 이미 있는 소식(have)은 14일이 지났거나 새 사실이 나오면 고치고 history 뒤에 달라진 점을 한 줄 더해요(앞 줄은 그대로).
8. say 는 음성으로 읽을 문장이에요. 괄호·콜론·기호 없이, 한 문장 55자 안팎으로."""


def load(name):
    return industry.load(name)


def median(codes, S, i):
    v = [S[c][i] for c in codes if c in S and S[c][i] is not None]
    return (statistics.median(v), statistics.fmean(v), len(v)) if v else (None, None, 0)


def stage(w, m, q, gap, n):
    """w·m·q: 1주·1개월·3개월 가운데 종목이 전체 종목보다 얼마나 더 움직였나(%p). gap: 1개월 평균과 가운데 값의 차이."""
    if n < MIN_N or None in (w, m, q):
        return "자료 부족"
    if m >= CUT["m"]:
        return "퍼지는 중" if w >= 0 else "오른 뒤 쉼"
    if w >= CUT["w"]:
        return "새로 움직임"
    if gap >= CUT["gap"]:
        return "일부 종목만"
    if m <= -CUT["m"] or (q >= CUT["q"] and m < 0):
        return "식는 중"
    return "잠잠"


def row(codes, S, base):
    x = [median(codes, S, i) for i in range(3)]
    n = min(a[2] for a in x)
    w, m, q = (None if a[0] is None else round(a[0] - b, 1) for a, b in zip(x, base))
    gap = 0 if x[1][0] is None else round(x[1][1] - x[1][0], 1)
    return {"n": n, "w": w, "m": m, "q": q, "gap": gap, "st": stage(w, m, q, gap, n)}


def _carry(cur, old, day):
    """같은 단계가 언제부터 이어졌는지. 단계가 바뀌었으면 (전, 후) 를 돌려줘요."""
    if old and old.get("st") == cur["st"]:
        cur["since"] = old.get("since") or day
        return None
    cur["since"] = day
    return (old["st"], cur["st"]) if old else None


def close_at(day):
    return datetime.fromisoformat(f"{day}T15:30:00+09:00")


def midday(perf):
    """장이 끝나기 전에 받은 값인지. 이 값으로는 단계가 바뀐 기록을 남기지 않아요"""
    a = perf["asof"]
    return industry.ts(perf["updated"]) < close_at(f"{a[:4]}-{a[4:6]}-{a[6:]}")


def build(themes, perf, old, now=None):
    now = now or datetime.now(KST)
    S = perf["stocks"]
    base = [median(S, S, i)[0] for i in range(3)]
    a = perf["asof"]
    day = f"{a[:4]}-{a[4:6]}-{a[6:]}"
    T, log = {}, list(old.get("log") or [])
    same = old.get("asof") == day   # 같은 날 자료로 다시 돌면 기록을 두 번 적지 않아요
    OT, OI = old.get("themes") or {}, old.get("industries") or {}
    for g in themes["groups"]:
        if g["name"] == "신규상장·스팩":   # 산업이 아니라 상장 시기로 묶인 테마예요
            continue
        for t in g["themes"]:
            k = str(t["no"])
            x = {"name": t["name"], "group": g["name"], **row(t["codes"], S, base)}
            ch = _carry(x, OT.get(k), day)
            if ch and not same:
                log.append({"d": day, "kind": "테마", "id": k, "name": t["name"], "from": ch[0], "to": ch[1]})
            T[k] = x
    codes = {str(t["no"]): t["codes"] for g in themes["groups"] for t in g["themes"]}
    ind = {}
    for k, L in MAP.items():
        have = [str(n) for n in L if str(n) in codes]
        x = row({c for n in have for c in codes[n]}, S, base)
        x["themes"] = have
        ch = _carry(x, OI.get(k), day)
        if ch and not same:
            log.append({"d": day, "kind": "산업", "id": k, "name": k, "from": ch[0], "to": ch[1]})
        ind[k] = x
    return {"updated": now.isoformat(timespec="seconds"), "asof": day, "as_of_timestamp": min(now, close_at(day)).isoformat(timespec="seconds"), "max_age_hours": 96,
            "source_tier": "aggregator_api", "source_url": "https://finance.naver.com/sise/theme.naver", "base": base, "cut": CUT,
            "started": old.get("started") or day, "industries": ind, "themes": T, "log": log}


# ---------------------------------------------------------------- 점검
def head():
    r = subprocess.run(["git", "-C", str(ROOT), "show", "HEAD:docs/flow_ai.json"], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else {}


def check_issue(x, cat):
    from boardcheck import DIRECT  # noqa: PLC0415
    P, S, used = [], x.get("sources") or {}, set()
    bad = lambda m: P.append(f"{x.get('id')}: {m}")  # noqa: E731
    for f in ("id", "group", "industries", "title", "updated_at", "max_age_hours", "fact", "reach", "view", "invest", "companies", "outlook", "next", "gaps", "sources", "history", "say"):
        if not x.get(f):
            bad(f"{f} 칸이 비었어요")
    if P:
        return P
    if not industry.ts(x["updated_at"]):
        bad("updated_at 이 시각이 아니에요")
    groups = {c["id"]: c["group"] for c in cat}
    for k in x["industries"]:
        if k not in groups:
            bad(f"산업 명단(catalog)에 없는 산업 '{k}'")
    if x["group"] not in groups.values():
        bad(f"산업군 '{x['group']}' 확인")
    for i, s in S.items():
        if s.get("source_tier") not in industry.TIERS or s.get("status") not in industry.STATUS or s.get("read") not in industry.READ:
            bad(f"출처 {i} 의 source_tier·status·read 확인")
        if not re.match(r"https?://", str(s.get("url", ""))) or not s.get("outlet") or not s.get("title") or not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(s.get("date"))):
            bad(f"출처 {i} 의 주소·제목·매체·날짜 확인")
        if s.get("source_tier") != "TIER_1_OFFICIAL" and s.get("status") == "VERIFIED":
            bad(f"출처 {i}: 언론·조사기관 보도를 VERIFIED 로 적을 수 없어요")

    def src(ids, where, need=1):
        ids = ids or []
        used.update(ids)
        miss = [i for i in ids if i not in S]
        if miss:
            bad(f"{where}: 없는 출처 {miss}")
        if any(S[i]["read"] == "검색 결과만" for i in ids if i in S):
            bad(f"{where}: 본문을 열지 않은 출처는 근거로 쓸 수 없어요")
        if len({S[i]["outlet"] for i in ids if i in S}) < need:
            bad(f"{where}: 서로 다른 매체 {need}곳 이상의 근거가 필요해요")

    def pts(L, where):
        for p in L or []:
            if not p.get("t"):
                bad(f"{where}: 빈 줄이 있어요")
            src(p.get("src"), where)
    if not x["fact"].get("text"):
        bad("사실(fact)의 text 가 없어요")
    src(x["fact"].get("src"), "사실", 2)
    pts(x["fact"].get("points"), "사실")
    r = x["reach"]
    if r.get("level") not in REACH or not r.get("text") or len(r.get("steps") or []) < 2:
        bad("파급력(reach)의 level·text·steps(둘 이상) 확인")
    src(r.get("src"), "파급력", 2 if r.get("level") == "큼" else 1)
    if any(not p.get("when") for p in r.get("steps") or []):
        bad("파급력 steps 마다 when 이 있어야 해요")
    pts(r.get("steps"), "파급력")
    if x["view"].get("state") not in VIEWS or not x["view"].get("text"):
        bad(f"투자 관점(view)은 {VIEWS} 중 하나와 설명이 있어야 해요")
    src(x["view"].get("src"), "투자 관점", 2)
    v = x["invest"]
    if not all(v.get(k) for k in ("mean", "so", "judge")) or len(v.get("flow") or []) < 2 or any(not (o.get("when") and o.get("then")) for o in v.get("flow") or []):
        bad("invest 에 mean·so·flow(둘 이상)·judge 가 모두 있어야 해요")
    if len(x["companies"]) < 3:
        bad("연관 회사가 3곳보다 적어요")
    for c in x["companies"]:
        if c.get("rel") not in RELS or not c.get("name") or not c.get("text"):
            bad(f"회사 '{c.get('name')}': rel 은 {RELS} 중 하나, name·text 필요")
        if c.get("code") and not re.fullmatch(r"[0-9A-Z]{6}", c["code"]):
            bad(f"회사 '{c.get('name')}': 종목 코드 확인")
        src(c.get("src"), f"회사 '{c.get('name')}'")
        if c.get("rel") == "공식 확인" and not any(S[i]["source_tier"] == "TIER_1_OFFICIAL" for i in c.get("src") or [] if i in S):
            bad(f"회사 '{c.get('name')}': '공식 확인'은 공시나 회사·기관 원문이 있어야 해요")
    for o in x["outlook"]:
        if not o.get("when"):
            bad("전망(outlook)마다 when 이 있어야 해요")
    pts(x["outlook"], "전망")
    for n in x["next"]:
        if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(n.get("d"))) or not n.get("t"):
            bad("다음에 볼 날(next)의 d·t 확인")
    for g in x["gaps"]:
        if g.get("resolved") is not False or not g.get("text"):
            bad("gaps 는 text 와 resolved: false 가 있어야 해요")
    for c in x.get("conflicts") or []:
        src(c.get("src"), f"다른 숫자 '{c.get('topic')}'")
    pts(x.get("user_check"), "사용자 자료 확인")
    if x["history"][-1].get("view") != x["view"]["state"]:
        bad("history 마지막 줄의 view 가 지금 투자 관점과 달라요")
    for s in x["say"]:
        if re.search(r"[():：%]|PENDING|ESTIMATE|SINGLE|resolved", s):
            bad(f"음성 문장에 괄호·콜론·기호·내부 낱말: {s[:40]}")
    for t in industry._texts(x):
        if DIRECT.search(t):
            bad(f"권유로 읽힐 수 있는 말: …{DIRECT.search(t).group(0)}…")
    for i in sorted(set(S) - used):
        bad(f"출처 {i} 를 아무 데서도 쓰지 않아요")
    return P


def check(doc, prev=None, cat=None):
    cat = cat or load("industry_ai.json").get("catalog") or []
    if not industry.ts(doc.get("updated")) or not doc.get("issues"):
        return ["updated·issues 확인"]
    P, ids = [], [x.get("id") for x in doc["issues"]]
    if len(set(ids)) != len(ids):
        P.append("소식 id 가 겹쳐요")
    for x in doc["issues"]:
        P += check_issue(x, cat)
    was = {x["id"]: x for x in (prev or {}).get("issues") or []}
    for k, o in was.items():
        n = next((x for x in doc["issues"] if x.get("id") == k), None)
        if not n:
            P.append(f"{k}: 소식이 통째로 빠졌어요(지우지 않고 남겨요)")
        elif (n.get("history") or [])[:len(o["history"])] != o["history"]:
            P.append(f"{k}: 지난 history 줄을 고치거나 지웠어요(뒤에만 더해요)")
    nos = [t.get("no") for t in doc.get("themes") or []]
    if len(set(nos)) != len(nos) or any(not isinstance(n, int) or n < FIRST_NO for n in nos):
        P.append(f"보드가 더한 테마의 번호는 {FIRST_NO} 부터 겹치지 않게 적어요")
    import themes as T  # noqa: PLC0415
    names = {g[0] for g in T.GROUPS}
    for t in doc.get("themes") or []:
        if t.get("group") not in names or not t.get("name") or not t.get("why") or not t.get("updated_at"):
            P.append(f"새 테마 '{t.get('name')}': group·name·why·updated_at 확인")
        if len(set(t.get("codes") or [])) < MIN_N or any(not re.fullmatch(r"[0-9A-Z]{6}", c) for c in t.get("codes") or []):
            P.append(f"새 테마 '{t.get('name')}': 종목 코드가 {MIN_N}곳 이상이어야 해요")
        if set(t.get("notes") or {}) != set(t.get("codes") or []):
            P.append(f"새 테마 '{t.get('name')}': 종목마다 넣은 까닭(notes)이 있어야 해요")
    return P


# ---------------------------------------------------------------- 보이토스에게 넘기는 묶음
def order(doc, cat):
    """산업군 차례: 다룬 적 없는 곳 먼저, 그다음 오래된 곳."""
    last = {g: "" for g in dict.fromkeys(c["group"] for c in cat)}
    for x in doc.get("issues") or []:
        last[x["group"]] = max(last.get(x["group"], ""), x["updated_at"])
    return sorted(last, key=lambda g: last[g])


def dump(path):
    doc, idoc, fl = load("flow_ai.json"), load("industry_ai.json"), load("theme_flow.json")
    cat = idoc.get("catalog") or []
    G = order(doc, cat)
    F = fl.get("industries") or {}
    moves = {s: [{"no": k, "테마": x["name"], "분야": x["group"], "1주": x["w"], "1개월": x["m"], "3개월": x["q"], "언제부터": x["since"]}
                 for k, x in sorted((fl.get("themes") or {}).items(), key=lambda a: -(a[1]["m"] or 0)) if x["st"] == s][:15] for s in ("새로 움직임", "퍼지는 중", "식는 중")}
    since = (datetime.now(KST) - timedelta(days=7)).isoformat()
    news = {g: {c["id"]: [i for i in industry.news_of(c, 200) if str(i["time"]) > since[:10]][:25] for c in cat if c["group"] == g} for g in G[:2]}
    Path(path).write_text(json.dumps({
        "how": HOW, "groups": G, "이번 산업군": G[:2], "news": news, "industry_flow": F, "moves": moves, "log": (fl.get("log") or [])[-40:],
        "have": [{"id": x["id"], "group": x["group"], "title": x["title"], "updated_at": x["updated_at"], "next": x["next"], "gaps": x["gaps"]} for x in doc.get("issues") or []],
        "stale": [x["id"] for x in doc.get("issues") or [] if (industry.ts(x["updated_at"]) or datetime.now(KST)) < datetime.now(KST) - timedelta(days=OLD_DAYS)],
        "themes_have": [x["name"] for x in (fl.get("themes") or {}).values()], "themes_added": doc.get("themes") or [],
        "reach": REACH, "views": VIEWS, "rels": RELS, "sample": (doc.get("issues") or [None])[0],
        "schema": "sample 과 같은 칸 이름으로 issues 에 더하거나 고친 뒤 updated 를 지금(한국 시각)으로 바꾸고 --check. 출처 형식은 industry_ai.json 과 같아요."},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print("이번 산업군:", ", ".join(G[:2]), "→", path)


def digest():
    """매일 브리핑(산업 흐름)에 넘기는 짧은 요약."""
    fl, doc = load("theme_flow.json"), load("flow_ai.json")
    by = {}
    for k, x in (fl.get("industries") or {}).items():
        by.setdefault(x["st"], []).append(k)
    return {"기준일": fl.get("asof"), "산업별 형성 단계(주가로 잰 관심)": by,
            "최근 소식 인사이트": [{"산업군": x["group"], "제목": x["title"], "파급력": x["reach"]["level"], "투자 관점": f"{x['view']['state']}: {x['view']['text']}", "조사한 날": x["updated_at"][:10]}
                          for x in sorted(doc.get("issues") or [], key=lambda x: x["updated_at"], reverse=True)[:6]]}


if __name__ == "__main__":
    a = sys.argv
    if "--build" in a:
        perf, old = load("theme_perf.json"), load("theme_flow.json")
        if old and midday(perf):
            print("장이 끝나기 전 값이라 지난 결과를 그대로 둬요. 기준일", old["asof"])
            sys.exit(0)
        out = build(load("themes.json"), perf, old)
        (D / "theme_flow.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        cnt = {s: sum(x["st"] == s for x in out["themes"].values()) for s in STAGES}
        print("테마 형성 단계", cnt, "· 기준일", out["asof"])
    elif "--dump" in a:
        dump(a[a.index("--dump") + 1])
    else:
        probs = check(load("flow_ai.json"), head())
        print("\n".join("✗ " + p for p in probs) if probs else "flow_ai.json 문제 없음")
        sys.exit(1 if probs else 0)
