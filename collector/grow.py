"""🌱 보드 종목 늘리기 (2026-12-31 사용자 요청) — 무료, AI 없음 -> docs/grow.json (data 브랜치)

지분구조·회사 프로필·정정 공시·내패턴_챠트가 다루는 종목(ownership.universe)을 한 주에 10곳씩, 600곳까지 천천히 늘려요.
  - 한 번 들어온 종목은 순위가 밀리거나 발굴 조건에서 벗어나도 남겨요. 거래정지·상장폐지가 두 주 연속 확인될 때만 빼요.
  - 국내는 시가총액이 큰 순서, 미국은 발굴 조건에 가까운 순서(discover.json 의 next)예요.
  - 그 주에 발굴·투자검토 등으로 저절로 들어온 종목도 10곳 안에 세어요. 저절로 들어온 곳이 더 많으면 더하지 않아요.
  - 수집 시간·못 받은 종목·파일 크기가 기준(LIMIT)을 넘으면 그 주에는 더하지 않고 까닭을 적어요. 다음 주에 다시 재서 풀렸으면 이어 가요.
누군가의 감시 목록에만 있는 종목은 여기에 적지 않아요(그 사람 화면에서만 보여야 해서).

  python collector/grow.py            health.yml 이 1시간마다. 늘리기는 한 주에 한 번, 나머지는 들어온 종목 적어 두기만
  python collector/grow.py --dry      저장하지 않고 결과만 출력
"""
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
OUT = D / "grow.json"
KST = timezone(timedelta(hours=9))
REPO = "shbaek126-arch/invest-board"
CAP, STEP, STEP_US = 600, 10, 3     # 목표 / 한 주에 더하는 수 / 그 가운데 미국
SETTLE_D = 3                        # 들어온 지 이만큼 지난 종목만 '못 받음'으로 셈(첫 수집에 하루 이틀 걸려서)
LIST_MIN = {"kr": 2000, "us": 1500}  # 목록이 이보다 짧으면 덜 받은 것이라 상장폐지로 보지 않음
LIMIT = {
    "dart_min": 300,     # 지분구조 + 회사 프로필 + 정정 공시: 하루에 도는 시간의 합(분). 저녁 7시에 시작해 자정께 끝나는 길이
    "whobuys_min": 30,   # 한 번에 끝나야 하는 작업(제한 40분)
    "perf_min": 22,      # 한 번에 끝나야 하는 작업(제한 30분)
    "miss_pp": 3,        # 못 받은 종목 비율이 처음보다 이만큼(%포인트) 늘면
    "cache_mb": 80,      # GitHub 는 100MB 가 넘는 파일을 받지 않음
    "screen_mb": 14,     # 화면이 통째로 받는 파일
}
JOBS = {"dart_min": ("ownership.yml", "profile.yml", "amend.yml"), "whobuys_min": ("whobuys.yml",), "perf_min": ("perf.yml",)}
MISS_N = {"own": "지분구조", "profile": "회사 프로필", "pattern": "차트 일봉", "amend": "정정 공시"}
SIZES = {"cache_mb": ("data/profile_cache.json", "data/profile_texts.json", "data/ownership_cache.json", "data/discover_cache.json"),
         "screen_mb": ("docs/profile.json", "docs/ownership.json")}
WHY = {"halt": "거래정지가 두 주 연속 확인됨", "gone": "상장 종목 목록에서 두 주 연속 찾지 못함(상장폐지로 봄)"}
URL = "https://github.com/shbaek126-arch/invest-board/blob/main/collector/grow.py"


def load(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if d is None else d


def week_of(now):
    """그 주 일요일(한국 날짜). 종목 발굴이 일요일 새벽에 새로 찾는 것에 맞춤"""
    k = now.astimezone(KST).date()
    return (k - timedelta(days=(k.weekday() + 1) % 7)).isoformat()


def ready(disc, now):
    """이번 주 발굴 결과가 나왔는가. 발굴이 늦으면 토요일까지만 기다림"""
    k = now.astimezone(KST)
    try:
        fresh = datetime.fromisoformat(disc["updated"]).astimezone(KST).date().isoformat() >= week_of(now)
    except (KeyError, ValueError):
        fresh = False
    return (fresh and "next" in disc) or k.weekday() == 5


# ---------------------------------------------------------------- 재기
def gh(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError("GitHub 실행 기록을 못 받음")
    return json.loads(r.stdout)


def minutes(now, api=gh):
    """작업마다 도는 시간(분): 지난 사흘. DART 를 읽는 셋은 하루 합의 가장 큰 값, 나머지는 한 번의 가장 큰 값"""
    since, out = now - timedelta(days=3), {}
    for k, wfs in JOBS.items():
        day, one = {}, 0
        for wf in wfs:
            for r in api(f"repos/{REPO}/actions/workflows/{wf}/runs?status=success&per_page=30")["workflow_runs"]:
                if datetime.fromisoformat(r["created_at"]) < since:
                    continue
                for j in api(f"repos/{REPO}/actions/runs/{r['id']}/jobs")["jobs"]:   # 기다린 시간은 빼고 실제로 돈 시간만
                    a, b = datetime.fromisoformat(j["started_at"]), datetime.fromisoformat(j["completed_at"])
                    m = (b - a).total_seconds() / 60
                    one = max(one, m)
                    d = (a.astimezone(KST) - timedelta(hours=12)).date()   # 저녁에 시작해 새벽까지 이어지는 것을 하루로
                    day[d] = day.get(d, 0) + m
        out[k] = round(max(day.values(), default=0) if k == "dart_min" else one)
    return out


def keys(j):
    I = j.get("items") or []
    return set(I) if isinstance(I, dict) else {f"{x['mk']}:{x['code']}" for x in I}


def missing(ids, since, now, files):
    """자료별로 못 받은 종목의 비율(%). 들어온 지 얼마 안 된 종목은 세지 않아요"""
    cut = (now - timedelta(days=SETTLE_D)).astimezone(KST).date().isoformat()
    S = {i for i in ids if (since.get(i) or "") <= cut}
    kr = {i for i in S if i.startswith("kr:")}
    pat, am = files["pattern"], files["amend"]
    bad = {"own": (kr, kr - keys(files["own"])),   # 미국 지분은 나스닥이 막히면 모두 비어서 따로 봄(us_ok)
           "profile": (S, S - keys(files["profile"])),
           "pattern": (S, {x["id"] for x in pat.get("missing") or []} & S),
           "amend": (S, {k if ":" in k else ("kr:" if "kr:" + k in S else "us:") + k for k in am.get("pending") or []} & S)}
    return {k: round(len(b) / len(a) * 100, 1) if a else 0 for k, (a, b) in bad.items()}


def sizes(root=ROOT):
    mb = lambda f: (root / f).stat().st_size / 1e6 if (root / f).exists() else 0  # noqa: E731
    return {k: round(max(map(mb, L)), 1) for k, L in SIZES.items()}


def us_ok(cache, now):
    """미국 지분 자료(나스닥)를 최근 이레 안에 받은 적이 있는가"""
    d = max((v.get("d") or "" for v in (cache.get("us") or {}).values()), default="")
    return d >= (now - timedelta(days=7)).astimezone(KST).date().isoformat(), d


def stops(st, base):
    """멈출 까닭. 없으면 빈 목록"""
    m, out = st["min"], []
    if m["dart_min"] > LIMIT["dart_min"]:
        out.append(f"공시 자료를 모으는 데 하루 {m['dart_min']}분이 걸려요(기준 {LIMIT['dart_min']}분).")
    for k, n in (("whobuys_min", "종목별 수급"), ("perf_min", "차트·수익률")):
        if m[k] > LIMIT[k]:
            out.append(f"{n}을 모으는 데 {m[k]}분이 걸려요(기준 {LIMIT[k]}분)." if k == "whobuys_min" else f"{n} 계산에 {m[k]}분이 걸려요(기준 {LIMIT[k]}분).")
    for k, v in st["miss"].items():
        b = base["miss"].get(k, 0)
        if v - b > LIMIT["miss_pp"]:
            out.append(f"{MISS_N[k]} 자료를 못 받은 종목이 {b}%에서 {v}%로 늘었어요.")
    for k, n in (("cache_mb", "보관 파일"), ("screen_mb", "화면이 받는 파일")):
        if st["size"][k] > LIMIT[k]:
            out.append(f"{n}이 {st['size'][k]}MB로 커졌어요(기준 {LIMIT[k]}MB).")
    return out


# ---------------------------------------------------------------- 고르기
def keep_new(g, pub, day, first):
    """보드에 저절로 들어온 종목을 적어 둠. 거래정지·목록에 없는 종목과 목표를 넘는 몫은 적지 않아요"""
    n = 0
    for i, nm in pub.items():
        if i in g["items"] or i in g["bad"] or len(g["items"]) >= CAP and not first:
            continue
        g["items"][i] = {"n": nm, "since": day, "why": "first" if first else "auto"}
        n += 1
    return n


def weed(g, lists, wk):
    """두 주 연속 거래정지이거나 목록에 없는 종목을 뺌. 덜 받은 목록으로는 판단하지 않아요"""
    out = []
    for mk, L in lists.items():
        if len(L) < LIST_MIN[mk]:
            continue
        have = {x["id"]: x for x in L}
        for i in [i for i in list(g["items"]) + [b for b in g["bad"] if b not in g["items"]] if i.startswith(mk + ":")]:
            it, x = g["items"].get(i), have.get(i)
            k = "halt" if x and x.get("halt") else None if x else "gone"
            if x and it:
                it["seen"] = True
            if k == "gone" and it and not it.get("seen"):   # 목록에서 한 번도 못 본 종목은 표기가 달라서일 수 있음
                k = None
            if not k:
                g["bad"].pop(i, None)
                continue
            b = g["bad"].get(i)
            if not b or b["k"] != k:
                g["bad"][i] = {"k": k, "d": wk}
            elif it and b["d"] < wk:
                out.append({"d": wk, "id": i, "n": it["n"], "why": WHY[k]})
                del g["items"][i]
    g["out"] += out
    return out


def pick(g, pub, lists, nxt, need, us):
    """이번 주에 더할 종목. 국내는 시가총액 순, 미국은 발굴 조건에 가까운 순"""
    rx = re.compile(yaml.safe_load((ROOT / "collector" / "screen_spec.yaml").read_text(encoding="utf-8"))["universe"]["exclude_names"])
    ok = lambda i: i not in g["items"] and i not in pub and i not in g["bad"]  # noqa: E731
    U = [{"id": x["id"], "n": x.get("name_kr") or x["name"], "note": f"발굴 조건 가운데 {x['n']}개가 모자라요: {', '.join(x['fails'][:3])}" + (" 등" if x["n"] > 3 else "")} for x in nxt if ok(x["id"])] if us else []
    K = sorted((x for x in lists.get("kr") or [] if ok(x["id"]) and x["end_type"] == "stock" and x["code"].endswith("0") and not x.get("halt") and not rx.search(x["name"])), key=lambda x: -x["cap"])
    K = [{"id": x["id"], "n": x["name"], "note": f"시가총액 {x['cap'] / 1e8:,.0f}억 원"} for x in K]
    u = U[:min(STEP_US, need)]
    return (K[:need - len(u)] + u)[:need]


def step(g, pub, now, lists, nxt, st, usok):
    """한 주에 한 번: 빼기 → 재기 → 더하기. st 는 {min, miss, size}"""
    wk, day = week_of(now), now.astimezone(KST).date().isoformat()
    gone = weed(g, lists, wk)
    g.setdefault("base", st)
    why = stops(st, g["base"])
    auto = sum(1 for x in g["items"].values() if x["why"] == "auto" and x["since"] > (g["log"][-1]["at"][:10] if g["log"] else day))
    need = max(0, min(STEP - auto, CAP - len(g["items"])))
    if len(lists.get("kr") or []) < LIST_MIN["kr"]:
        raise RuntimeError("국내 종목 목록을 덜 받음")
    add = [] if why else pick(g, pub, lists, nxt, need, usok[0])
    for x in add:
        g["items"][x["id"]] = {"n": x["n"], "since": day, "why": "grow", "note": x["note"], "seen": True}
    n = len(g["items"])
    g["state"] = "paused" if why else "full" if n >= CAP else "on"
    g["log"].append({"week": wk, "at": now.astimezone(KST).isoformat(timespec="seconds"), "add": [x["id"] for x in add], "auto": auto, "out": [x["id"] for x in gone],
                     "total": n, "stop": why, "us": None if usok[0] else usok[1] or "기록 없음", **st})


def new():
    return {"cap": CAP, "step": STEP, "limit": LIMIT, "state": "on", "items": {}, "bad": {}, "out": [], "log": []}


def main():
    import ownership as O  # noqa: PLC0415
    now, old = datetime.now(timezone.utc), load(OUT)
    if OUT.exists() and not old.get("items"):
        raise SystemExit("grow.json 을 읽지 못해 그대로 둬요")   # 빈 것으로 다시 시작하면 지난 기록이 사라짐
    g = json.loads(json.dumps(old)) if old else new()
    g.update(cap=CAP, step=STEP, limit=LIMIT)
    kr, us, tags = O.universe()
    pub = {f"{mk}:{c}": n for mk, L in (("kr", kr), ("us", us)) for c, n in L.items() if tags[c] - {"감시"}}
    if len(pub) < 200:
        raise SystemExit("보드 종목을 덜 받아서 그대로 둬요")
    keep_new(g, pub, now.astimezone(KST).date().isoformat(), not old)
    disc = load(D / "discover.json")
    if (not g["log"] or g["log"][-1]["week"] < week_of(now)) and ready(disc, now):
        from screener import kr as SK  # noqa: PLC0415
        try:
            ul = load(ROOT / "data" / "discover_cache.json").get("us_list") or {}
            fresh = ul.get("t") and now - datetime.fromisoformat(ul["t"]) < timedelta(days=8)
            files = {"own": load(D / "ownership.json"), "profile": load(D / "profile.json"), "pattern": load(D / "my_pattern.json"), "amend": load(D / "amend.json")}
            st = {"min": minutes(now), "miss": missing(g["items"], {i: x["since"] if x["why"] != "first" else "" for i, x in g["items"].items()}, now, files), "size": sizes()}
            step(g, pub, now, {"kr": SK.universe(), "us": ul.get("rows") or [] if fresh else []}, disc.get("next") or [], st, us_ok(load(ROOT / "data" / "ownership_cache.json"), now))
            print("보드 종목 늘리기", json.dumps({**g["log"][-1], "add": [g["items"][i]["n"] for i in g["log"][-1]["add"]]}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001  재지 못한 주에는 더하지 않고 다음 시간에 다시
            print("이번 시간에는 늘리지 못함, 다음 시간에 다시:", str(e)[:160])
    if g == {k: v for k, v in old.items() if k in g} or "--dry" in sys.argv:
        return 0
    t = now.isoformat(timespec="seconds")
    g.update(updated=t, as_of_timestamp=t, max_age_hours=24 * 9, source_tier="aggregator_api", source_url=URL)
    OUT.write_text(json.dumps(g, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("보드 종목", len(g["items"]), "곳", g["state"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
