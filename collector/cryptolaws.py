"""⚖️ 가상자산 법안 풀이 (docs/data/crypto_laws.json, 2026-12-28 사용자 요청). AI·열쇠 없음.

화면 '가상자산 동향 > 법안·규제'가 읽어요. 글은 보이토스가 쓰고 이 파일은 형식 검사와 다시 확인할 차례만 맡아요.
  python3 collector/cryptolaws.py --check      형식·출처·권유 말투 검사(게이트)
  python3 collector/cryptolaws.py --dump 파일  다시 확인할 법안과 쓰는 법
매일 도는 지표해석 예약 작업의 events.py --dump 에도 crypto_laws 로 함께 나가요.
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boardcheck

F = Path(__file__).resolve().parent.parent / "docs/data/crypto_laws.json"
ST = ("stuck", "soon", "live", "prep")   # 막힘·지연 / 시행 앞둠 / 시행 중 / 발의 전 (화면 LW_ST 와 같게)
TIER = ("primary_filing", "media_summary")
PICK, AGE = 3, 5   # 하루에 많아야 세 법안, 확인한 지 닷새가 지난 것부터
DAY = re.compile(r"\d{4}-\d\d-\d\d")
HOW = ("가상자산 법안 풀이(docs/data/crypto_laws.json). todo 의 법안만 지금 단계를 본문으로 다시 확인해요. 바뀐 것이 있으면 st·stage·one·path·delay·block·flow·judge·next·dates 를 함께 고치고 "
       "as_of_timestamp 를 새로 찍어요. path 의 지난 줄은 지우지 않고 뒤에 더해요(ok 넘은 단계, no 막힌 단계, 둘 다 아니면 남은 일). 확인하지 못했으면 시각을 새로 찍지 않아요. 언론 한 곳의 전망을 확정으로 적지 않고, 못 연 원문과 엇갈린 숫자는 gap 에 적어요. "
       "법안마다 무슨 법(what), 코인에 미치는 영향(impact), 늦어지는 까닭(delay), 걸림돌(block), 이렇게 되면(flow), 판단에 쓰는 법(judge)을 모두 채우고 사고팔라는 말은 쓰지 않아요. "
       "단계가 바뀌었거나 insight_old 면 insight(title·points·judge)도 함께 고쳐요. 끝나면 python3 collector/cryptolaws.py --check 를 돌리고 main 에 커밋해요. todo 가 비었고 insight_old 가 아니면 할 일이 없어요.")


def ts(x):
    return datetime.fromisoformat(x["as_of_timestamp"].replace("Z", "+00:00"))


def dump(now=None, j=None):
    now, j = now or datetime.now(timezone.utc), j or json.loads(F.read_text(encoding="utf-8"))
    today = (now + timedelta(hours=9)).date().isoformat()
    # 적어 둔 날짜가 확인한 뒤에 지나갔으면 결과가 나왔을 테니 먼저 봐요
    passed = lambda x: any(ts(x).astimezone(timezone(timedelta(hours=9))).date().isoformat() <= d < today for d, _ in x["dates"])  # noqa: E731
    L = sorted((x for x in j["items"] if passed(x) or now - ts(x) > timedelta(days=AGE)), key=lambda x: (not passed(x), x["as_of_timestamp"]))
    return {"how": HOW, "todo": L[:PICK], "insight": j["insight"], "insight_old": now - ts(j["insight"]) > timedelta(days=AGE)}


def check(j):
    E, ids = [], [x.get("id") for x in j.get("items") or []]
    if not ids or len(ids) != len(set(ids)):
        E.append("법안이 없거나 id 가 겹쳐요")
    prov = lambda x: all(x.get(k) for k in ("as_of_timestamp", "max_age_hours", "source_tier")) and x["source_tier"] in TIER and str(x.get("source_url")).startswith("https://")  # noqa: E731
    I = j.get("insight") or {}
    if not (prov(I) and I.get("title") and len(I.get("points") or []) >= 2 and len(I.get("judge") or "") >= 20):
        E.append("insight 에 제목·글 둘 이상·판단에 쓰는 법·출처 칸이 있어야 해요")
    for x in j.get("items") or []:
        bad = lambda m: E.append(f"{x.get('name') or x.get('id')}: {m}")  # noqa: E731,B023
        if not prov(x):
            bad("출처 네 칸이 비었거나 틀려요")
        if x.get("st") not in ST:
            bad(f"단계 묶음은 {ST} 가운데 하나예요")
        for k in ("name", "nat", "stage", "one", "what", "judge", "gap"):
            if not x.get(k):
                bad(f"{k} 가 비었어요")
        for k, n, f in (("impact", 2, ("who", "t")), ("block", 1, ("k", "t")), ("flow", 2, ("when", "then"))):
            if len(x.get(k) or []) < n or not all(o.get(a) for o in x.get(k) or [] for a in f):
                bad(f"{k} 는 {n}개 이상, 칸({'·'.join(f)})을 모두 채워요")
        if not x.get("delay") or not x.get("next") or len(x.get("path") or []) < 2 or not all(isinstance(p.get("ok"), bool) and p.get("t") for p in x.get("path") or []):
            bad("늦어지는 까닭·다음에 확인할 것·지금까지 온 길을 채워요")
        if not all(DAY.fullmatch(d) and t for d, t in x.get("dates") or []):
            bad("dates 는 [YYYY-MM-DD, 설명] 이에요")
        if not isinstance(x.get("law"), list) or not all(u.startswith("https://") for _, u in x.get("sources") or []):
            bad("law 목록이나 sources 주소가 틀려요")
        m = boardcheck.DIRECT.search(json.dumps([v for k, v in x.items() if k not in ("source_url", "sources")], ensure_ascii=False))
        if m:
            bad(f"권유로 읽힐 수 있는 말: {m[0]}")
    m = boardcheck.DIRECT.search(json.dumps(I, ensure_ascii=False))
    return E + ([f"insight 에 권유로 읽힐 수 있는 말: {m[0]}"] if m else [])


def main():
    j = json.loads(F.read_text(encoding="utf-8"))
    if "--dump" in sys.argv:
        o = dump(j=j)
        Path(sys.argv[sys.argv.index("--dump") + 1]).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
        print("다시 확인할 법안", ", ".join(x["name"] for x in o["todo"]) or "없음")
        return 0
    E = check(j)
    print("\n".join("✗ " + e for e in E) or f"✓ 가상자산 법안 풀이 {len(j['items'])}개")
    return bool(E)


if __name__ == "__main__":
    raise SystemExit(main())
