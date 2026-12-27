"""🩺 산업 진단 (2026-12-23 사용자 요청) — 산업이 커지는지 멈췄는지, 막는 까닭이 무엇인지

왜: '산업 흐름'은 기사 수와 주가만 세어서 '수소는 왜 안 크나'에 답하지 못했어요. 여기서는 산업마다
수요 · 비용 · 인프라 · 법과 정책 · 기업과 경쟁 · 기술 여섯 갈래로 나눠 무엇이 막고 무엇이 키우는지 근거와 함께 적어요.

  python3 collector/industry.py --dump /tmp/ind.json         보이토스가 조사할 산업과 최근 기사·수출 자료·쓰는 법
                                                             (조사 전 산업이 남았으면 새 산업 둘 + 가장 오래된 산업 하나, 다 채우면 오래된 산업 둘. --n 으로 수를 바꿔요)
  python3 collector/industry.py --check                      docs/industry_ai.json 형식·근거 점검 (문제가 있으면 실패)

- docs/industry_ai.json 은 main 에 직접 커밋해요(사람·예약 작업이 씀). 전체 산업 명단은 catalog 이고, 조사한 산업만 items 에 있어요.
  산업을 늘리려면 catalog 에 한 줄(id·group·scope·topics, 분야 낱말이 없거나 다르면 kw)을 더해요. 조사 전 산업은 예약 작업이 차례로 채워요.
- 한 매체 보도만으로 '주된 까닭'이나 판정을 세우지 않아요(--check 가 막음). 못 확인한 것은 gaps, 출처끼리 다른 숫자는 conflicts 에 남겨요.
- history 는 뒤에만 더해요. 지난 판정은 고치거나 지우지 않아요.
"""
import importlib.util
import json
import re
import subprocess
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
import newsnoise  # noqa: E402
D = ROOT / "docs"
OUT = D / "industry_ai.json"
KST = timezone(timedelta(hours=9))

STATES = ("확대", "확대 둔화", "정체", "위축", "엇갈림", "상용화 전")
CAUSES = {"demand": "수요", "cost": "비용·가격", "infra": "인프라", "policy": "법과 정책", "company": "기업·경쟁", "tech": "기술·양산"}
EFFECTS = ("막음", "키움", "양쪽")
WEIGHTS = ("주된 까닭", "보태는 까닭", "작음", "미확인")
TIERS = ("TIER_1_OFFICIAL", "TIER_2_PRESS", "TIER_2_RESEARCH")
STATUS = ("VERIFIED", "SINGLE_SOURCE", "ESTIMATE", "PENDING_SOURCE")
READ = ("본문", "보드 자료", "검색 결과만")
# 조사 전 산업을 채우는 차례(시장에서 크고 기사가 많은 곳부터). 여기 없는 산업은 명단 순서로 뒤에
FIRST = ["자동차·전기차", "조선", "바이오·제약", "방산", "AI·데이터센터", "원전", "전력기기·전력망", "로봇", "은행·증권·보험", "건설·부동산", "정유·화학", "철강·비철금속",
         "화장품·패션", "식품", "우주항공", "해운·항공·물류", "태양광·풍력", "엔터·콘텐츠", "게임", "가상자산·핀테크"]
OLD_DAYS = 20   # 이만큼 지나면 '오래됨' (30개 산업을 하루 두 곳씩 돌면 15일). 화면의 ID_OLD 와 같게
TRADE = {"반도체": ["반도체"], "2차전지": ["이차전지"], "전고체 배터리": ["이차전지"], "통신": ["무선통신기기"], "디스플레이·전자부품": ["디스플레이"],
         "전력기기·전력망": ["전기기기"], "정유·화학": ["석유제품", "석유화학"], "철강·비철금속": ["철강", "비철금속"], "자동차·전기차": ["자동차", "자동차부품"],
         "조선": ["선박"], "기계·건설장비": ["일반기계"], "바이오·제약": ["바이오헬스"], "의료기기": ["바이오헬스"], "화장품·패션": ["화장품", "섬유"],
         "식품": ["농수산식품"], "AI·데이터센터": ["컴퓨터"]}

HOW = """산업마다 '커지고 있나, 멈췄나, 왜 그런가'에 답해요. 비전문가가 읽는 ~요 말투로 써요.
1. news(최근 기사 제목)와 trade(수출)를 먼저 보고, prev 의 숫자(metrics)마다 새 값이 나왔는지 웹 검색으로 확인해요. 업계 전문지(수소: 가스신문 gasnews.com·월간수소경제 h2news.kr,
   배터리·반도체: 디일렉 thelec.kr·전자신문·지디넷), 국제기구(IEA), 협회·조사기관(SNE리서치·WSTS), 정부 보도자료, 회사 실적 발표를 함께 봐요. 기사 제목만 보고 쓰지 말고 본문을 열어요.
   기사 건수는 검색 방식에 따라 달라지니 산업이 커진다는 근거로 쓰지 않아요.
2. 여섯 갈래(수요·비용·인프라·법과 정책·기업·기술)를 하나도 빼지 말고 살펴요. 모르면 weight 를 '미확인'으로 두고 무엇을 못 찾았는지 적어요.
   기업 탓인지 묻는 자리에서는 회사의 적자가 원인인지, 수요·비용·정책 때문에 생긴 결과인지 나눠 적어요.
3. '주된 까닭'과 전체 판정은 서로 다른 매체·기관 2곳 이상의 근거가 있을 때만. 한 곳 보도는 '보태는 까닭'까지, 문장에 '~라는 보도'라고 써요.
4. 숫자마다 기준 시점(as_of_timestamp)과 유효 시간(max_age_hours)을 적어요. 못 연 자료의 숫자는 쓰지 않고 gaps 에. 출처끼리 숫자가 다르면 하나를 고르지 말고 conflicts 에 둘 다.
5. 세그먼트(segments)로 나눠 봐요. 산업 전체는 멈춰도 한 갈래는 클 수 있어요.
6. history 뒤에 오늘 판정과 달라진 점을 한 줄 더해요(앞 줄은 그대로). state 를 바꾸면 이유를 꼭 적어요.
7. say 는 음성으로 읽을 문장이에요. 괄호·콜론 없이, 한 문장 55자 안팎으로.
8. 사라·팔아라·비중·목표가 같은 말은 쓰지 않아요. 상태와 확인할 점만."""


def load(name):
    try:
        return json.loads((D / name).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def ts(s):
    try:
        t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=KST)
    except ValueError:
        return None


def _outlets(it, ids):
    S = it.get("sources") or {}
    return {S[i]["outlet"] for i in ids if i in S}


def _texts(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            if k != "sources":
                yield from _texts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _texts(v)


def check_item(k, it):
    """산업 한 칸의 문제 목록."""
    if "feedparser" not in sys.modules and not importlib.util.find_spec("feedparser"):  # 점검만 할 때는 뉴스 수집 라이브러리가 없어도 되게
        sys.modules["feedparser"] = types.ModuleType("feedparser")
    from boardcheck import DIRECT  # noqa: PLC0415
    P, S = [], it.get("sources") or {}
    bad = lambda m: P.append(f"{k}: {m}")  # noqa: E731
    for f in ("name", "updated_at", "data_cutoff", "verdict", "segments", "metrics", "causes", "answer", "triggers", "gaps", "sources", "history", "say"):
        if not it.get(f):
            bad(f"{f} 칸이 비었어요")
    if P:
        return P
    if not ts(it["updated_at"]):
        bad("updated_at 이 시각이 아니에요")
    for i, s in S.items():
        if s.get("source_tier") not in TIERS or s.get("status") not in STATUS or s.get("read") not in READ:
            bad(f"출처 {i} 의 source_tier·status·read 확인")
        if not re.match(r"https?://", str(s.get("url", ""))):
            bad(f"출처 {i} 에 주소가 없어요")
        if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(s.get("date"))) or not s.get("outlet"):
            bad(f"출처 {i} 의 날짜·매체 확인")
        if s.get("source_tier") != "TIER_1_OFFICIAL" and s.get("status") == "VERIFIED":
            bad(f"출처 {i}: 언론·조사기관 보도를 VERIFIED 로 적을 수 없어요")
    used = set()

    def src(ids, where, need=1):
        ids = ids or []
        used.update(ids)
        miss = [i for i in ids if i not in S]
        if miss:
            bad(f"{where}: 없는 출처 {miss}")
        if any(S[i]["read"] == "검색 결과만" for i in ids if i in S):
            bad(f"{where}: 본문을 열지 않은 출처는 근거로 쓸 수 없어요")
        if len(_outlets(it, ids)) < need:
            bad(f"{where}: 서로 다른 매체 {need}곳 이상의 근거가 필요해요")
    v = it["verdict"]
    if v.get("state") not in STATES:
        bad(f"판정 상태 '{v.get('state')}' 는 {STATES} 중 하나여야 해요")
    if not v.get("text"):
        bad("판정 설명이 없어요")
    src(v.get("src"), "판정", 2)
    for g in it["segments"]:
        if g.get("state") not in STATES or not g.get("text"):
            bad(f"갈래 '{g.get('name')}' 상태·설명 확인")
        src(g.get("src"), f"갈래 '{g.get('name')}'")
    if len(it["metrics"]) < 3:
        bad("숫자(metrics)가 3개보다 적어요")
    for m in it["metrics"]:
        w = f"숫자 '{m.get('name')}'"
        for f in ("name", "value", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "status", "dir", "read"):
            if m.get(f) in (None, ""):
                bad(f"{w}: {f} 없음")
        if m.get("dir") not in ("up", "down", "flat") or m.get("tone") not in ("good", "bad", "mid"):
            bad(f"{w}: dir·tone 확인")
        if m.get("status") not in STATUS or m.get("source_tier") not in TIERS:
            bad(f"{w}: status·source_tier 확인")
        if not ts(m.get("as_of_timestamp")):
            bad(f"{w}: as_of_timestamp 확인")
        src(m.get("src"), w)
        if (m.get("src") or [None])[0] in S and S[m["src"][0]]["url"] != m.get("source_url"):
            bad(f"{w}: source_url 이 첫 출처 주소와 달라요")
    C = it["causes"]
    if set(C) != set(CAUSES):
        bad(f"여섯 갈래({', '.join(CAUSES)})가 모두 있어야 해요")
    for c, x in C.items():
        w = f"까닭 '{CAUSES.get(c, c)}'"
        if x.get("effect") not in EFFECTS or x.get("weight") not in WEIGHTS or not x.get("text"):
            bad(f"{w}: effect·weight·text 확인")
        ids = [i for p in x.get("points") or [] for i in p.get("src") or []]
        for p in x.get("points") or []:
            src(p.get("src"), w)
        if x.get("weight") == "주된 까닭" and len(_outlets(it, ids)) < 2:
            bad(f"{w}: '주된 까닭'은 서로 다른 매체 2곳 이상이 필요해요")
        if x.get("weight") != "미확인" and not ids:
            bad(f"{w}: 근거가 없으면 '미확인'으로")
    if not any(x.get("weight") == "주된 까닭" for x in C.values()):
        bad("'주된 까닭'이 하나도 없어요")
    for c in it.get("companies") or []:
        src(c.get("src"), f"회사 '{c.get('name')}'")
    for c in it.get("conflicts") or []:
        src(c.get("src"), f"다른 숫자 '{c.get('topic')}'")
    for g in it["gaps"]:
        if g.get("resolved") is not False or not g.get("text"):
            bad("gaps 는 text 와 resolved: false 가 있어야 해요")
    if not (it["triggers"].get("better") and it["triggers"].get("worse")):
        bad("triggers 의 better·worse 가 모두 있어야 해요")
    if it["history"][-1].get("state") != v.get("state"):
        bad("history 마지막 줄의 상태가 지금 판정과 달라요")
    for s in it["say"]:
        if re.search(r"[():：%]|PENDING|ESTIMATE|SINGLE|resolved", s):
            bad(f"음성 문장에 괄호·콜론·기호·내부 낱말: {s[:40]}")
    for t in _texts(it):
        if DIRECT.search(t):
            bad(f"권유로 읽힐 수 있는 말: …{DIRECT.search(t).group(0)}…")
    for i in sorted(set(S) - used):
        bad(f"출처 {i} 를 아무 데서도 쓰지 않아요")
    return P


def check(doc, prev=None):
    P = []
    if not ts(doc.get("updated")) or not doc.get("items") or not doc.get("catalog"):
        return ["updated·items·catalog 확인"]
    ids = [c.get("id") for c in doc["catalog"]]
    if len(set(ids)) != len(ids):
        P.append("산업 명단(catalog)에 같은 이름이 두 번 있어요")
    for c in doc["catalog"]:
        if not c.get("group") or not c.get("scope") or not (c.get("topics") or c.get("kw")):
            P.append(f"산업 명단 '{c.get('id')}': group·scope 와 topics 나 kw 가 있어야 해요")
        try:
            re.compile(c.get("kw") or "")
        except re.error:
            P.append(f"산업 명단 '{c.get('id')}': kw 낱말 식이 잘못됐어요")
    P += [f"{k}: 산업 명단(catalog)에 없는 이름이에요" for k in doc["items"] if k not in ids]
    P += [f"{c['id']}: 산업 명단에서 빠졌어요" for c in (prev or {}).get("catalog") or [] if c["id"] not in ids]
    for k, it in doc["items"].items():
        P += check_item(k, it)
        old = ((prev or {}).get("items") or {}).get(k, {}).get("history") or []
        if (it.get("history") or [])[:len(old)] != old:
            P.append(f"{k}: 지난 history 줄을 고치거나 지웠어요(뒤에만 더해요)")
    for k in ((prev or {}).get("items") or {}):
        if k not in doc["items"]:
            P.append(f"{k}: 산업이 통째로 빠졌어요")
    return P


def head():
    r = subprocess.run(["git", "-C", str(ROOT), "show", "HEAD:docs/industry_ai.json"], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else {}


def news_of(c, n=80):
    """산업 기사 제목. 90일치 industry_news.json 을 먼저, 없으면 7일치 topic_news.json 과 보드 뉴스. 업계 전문 매체(p)를 앞에 둬요.
    c: 산업 명단 한 줄. kw 가 있으면 제목 낱말로, 없으면 분야 이름(topics)으로 골라요."""
    rx = re.compile(c["kw"]) if c.get("kw") else None
    seen, L = set(), []
    for f in ("industry_news.json", "topic_news.json", "news.json"):
        for i in load(f).get("items") or []:
            t = i.get("title") or ""
            hit = rx.search(newsnoise.clean(t, t)) if rx else set(c.get("topics") or []) & set(i.get("k") or [])
            if hit and t not in seen and not str(i.get("id", "")).startswith("tg:"):
                seen.add(t)
                L.append({"time": i.get("time"), "source": i.get("source"), "title": t, "url": i.get("url"), "전문지": bool(i.get("p"))})
    L.sort(key=lambda i: str(i["time"]), reverse=True)
    return sorted(L, key=lambda i: not i["전문지"])[:n]


def pick(doc, n=None):
    """이번에 조사할 산업. 조사 전 산업을 명단 순서로 채우되, 이미 있는 산업도 묵지 않게 한 자리는 가장 오래된 산업에 줘요."""
    items = doc.get("items") or {}
    old = sorted(items, key=lambda k: ts(items[k].get("updated_at")) or datetime.min.replace(tzinfo=KST))
    new = [c["id"] for c in sorted(doc.get("catalog") or [], key=lambda c: FIRST.index(c["id"]) if c["id"] in FIRST else len(FIRST)) if c["id"] not in items]
    n = n or (3 if new else 2)
    keep = 1 if new and old and n > 1 else 0
    todo = new[:n - keep]
    return todo + old[:n - len(todo)]


def dump(path, n=None):
    doc = load(OUT.name)
    items, cat = doc.get("items") or {}, {c["id"]: c for c in doc.get("catalog") or []}
    order = pick(doc, n)
    tr = {x["name"]: x for x in load("trade.json").get("items") or []}
    todo = [{"id": k, "scope": cat[k]["scope"], "prev": items.get(k), "news": news_of(cat[k]),
             "trade": {t: {a: (b[-14:] if isinstance(b, list) else b) for a, b in tr[t].items()} for t in TRADE.get(k, []) if t in tr}} for k in order]
    fresh = [k for k in order if k not in items]
    sample = max(items.values(), key=lambda x: x["updated_at"], default=None) if fresh and len(fresh) == len(order) else None
    Path(path).write_text(json.dumps({
        "how": HOW, "states": STATES, "causes": CAUSES, "effects": EFFECTS, "weights": WEIGHTS, "tiers": TIERS, "status": STATUS, "read": READ,
        "schema": "prev 와 똑같은 칸 이름으로 써요. prev 가 비어 있으면(null) 처음 조사하는 산업이에요: 다른 산업의 prev(없으면 sample)와 같은 모양으로 새로 쓰고, "
                  "name 은 id 와 같게, topics 는 catalog 의 값을 그대로, history 는 '첫 진단' 한 줄로 시작해요. scope 가 다루는 범위예요. "
                  "다 쓰면 docs/industry_ai.json 의 items[id] 를 바꾸고(catalog 는 그대로) updated 를 지금(한국 시각)으로 고친 뒤 --check.",
        "catalog_topics": {k: cat[k].get("topics") or [] for k in order}, "sample": sample,
        "todo": todo}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("조사할 산업:", ", ".join(f"{t['id']}({'처음' if t['prev'] is None else '다시'}, 기사 {len(t['news'])}건)" for t in todo),
          f"· 조사 전 {len(cat) - len(items)}곳 남음 →", path)


def digest():
    """흐름 브리핑(briefing.py 산업 흐름 탭)에 넘기는 짧은 요약."""
    out = {}
    L = sorted((load(OUT.name).get("items") or {}).items(), key=lambda x: x[1]["updated_at"], reverse=True)
    for n, (k, it) in enumerate(L):
        if n >= 6:   # 산업이 많아져도 브리핑 묶음이 길어지지 않게, 최근에 조사한 여섯 곳만 자세히
            out[k] = {"조사한 날": it["updated_at"][:10], "판정": it["verdict"]["state"], "주된 까닭": [CAUSES[c] for c, x in it["causes"].items() if x["weight"] == "주된 까닭"]}
            continue
        out[k] = {"조사한 날": it["updated_at"][:10], "판정": it["verdict"]["state"], "설명": it["verdict"]["text"],
                  "주된 까닭": [f"{CAUSES[c]}({x['effect']}): {x['text']}" for c, x in it["causes"].items() if x["weight"] == "주된 까닭"],
                  "못 확인한 것": [g["text"] for g in it["gaps"]]}
    return out


if __name__ == "__main__":
    a = sys.argv
    if "--dump" in a:
        dump(a[a.index("--dump") + 1], int(a[a.index("--n") + 1]) if "--n" in a else None)
    else:
        probs = check(load(OUT.name), head())
        print("\n".join("✗ " + p for p in probs) if probs else "industry_ai.json 문제 없음")
        sys.exit(1 if probs else 0)
