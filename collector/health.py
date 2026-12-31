"""보이토스 수집·분석 자동 점검 (매시간, 무료·AI 없음)

사용자가 직접 들여다보지 않아도 모르고 넘어가는 일이 없도록, 매시간 아래를 점검하고
고칠 수 있는 건 바로 조치한 뒤 결과를 docs/health.json(화면 '수집 상태' 창)과
GitHub 알림(이슈 하나를 열고 고치고 닫음)으로 남겨요.

  1) 수집: 자료 18곳이 제때 갱신되는지·오류가 났는지 (factbase.audit),
           뉴스 언론사·채널별 연속 실패, 투자지표 중 값이 빈 칸
  2) 수집 작업(GitHub Actions): 실패한 실행과 실패한 단계, 오래 걸린 유령 실행,
           '실패해도 계속'으로 넘어가 겉으로는 성공처럼 보이는 단계(로그에서 찾음)
  3) 분석: 보이토스 매일 예약 작업(흐름 브리핑·비서 노트·기사 이유)이 제때 올라왔는지,
           숫자 대조(fact_check) 결과, 브리핑 음성·카드가 만들어졌는지, 주간 작업(발굴·투자검토)
  4) 조치: 늦은 자료를 모으는 작업 다시 돌리기(같은 작업은 6시간에 3번까지),
           유령 실행 강제 취소, 브리핑 카드·음성 다시 만들기.
           조치로 안 풀리는 문제(출처 사이트가 막음, 코드 오류 등)는 '사람 확인 필요'로 올려요.

  python collector/health.py            점검·조치하고 docs/health.json 저장 (Actions 에서)
  python collector/health.py --dry      조치·알림 없이 점검만 출력 (--write 를 더하면 docs/health.json 도 저장)
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import factbase  # noqa: E402
from screener import track  # noqa: E402

MK = {"kr": "국내주식", "us": "미국주식"}

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(timezone.utc)
REPO = os.environ.get("GITHUB_REPOSITORY", "shbaek126-arch/invest-board")
OUT = D / "health.json"
DRY = "--dry" in sys.argv
ISSUE_TITLE = "🩺 보이토스 점검: 확인이 필요한 문제"

# 작업 이름 (화면에 쓰는 말)
WF_NAME = {
    "collect.yml": "뉴스·시세·수급 수집(10분마다)", "crypto.yml": "가상자산 동향(30분마다)", "xrp.yml": "코인 추적_1종의 XRP 자료(30분마다)",
    "indicators.yml": "투자지표(2시간마다)", "watch.yml": "보유 종목 감시(1시간마다)", "news_audio.yml": "뉴스 음성 브리핑·종합 분석",
    "perf.yml": "테마 기간 수익률(장 마감 뒤 하루 1번)", "whobuys.yml": "누가 사고 파나·국민연금(하루 1번)",
    "holdings.yml": "세계 기관 보유종목 13F(하루 1번)", "trade.yml": "수출입 동향(하루 1번 확인)",
    "briefing.yml": "흐름 브리핑 카드·음성", "ownership.yml": "지분 구조(하루 1번, 남으면 1시간마다)", "profile.yml": "회사 프로필(하루 1번, 남으면 1시간마다)", "discover.yml": "새 종목 발굴(매주 일요일)", "health.yml": "보이토스 점검(매시간)",
}
# 로그에서 찾는 '실패해도 계속' 메시지 (collect.yml 등에서 echo 로 남김)
SOFT_FAIL = re.compile(r"(저장 실패|수집 실패|집계 실패|찾기 실패|만들기 실패|평가 저장 실패)")


def gh(*args, inp=None):
    try:
        return subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=90, input=inp)
    except Exception as e:  # noqa: BLE001
        return subprocess.CompletedProcess(args, 1, "", str(e))


def gh_json(*args):
    r = gh(*args)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def ts(v):
    return factbase.ts(v)


def hours_since(v):
    t = ts(v)
    return (NOW - t).total_seconds() / 3600 if t else None


def kst(t):
    t = ts(t)
    return t.astimezone(KST).strftime("%m-%d %H:%M") if t else "?"


PROBS = []      # {key, level(bad/warn/info), area(수집/작업/분석), what, why, action, fix(자동 조치 가능 여부)}
ACTIONS = []    # 이번에 한 조치


def prob(key, level, area, what, why="", action="", auto=False):
    PROBS.append(dict(key=key, level=level, area=area, what=what, why=why, action=action, auto=auto))


# ───────────────────────── 1) 수집 자료 ─────────────────────────

def check_sources(runs_by_wf):
    a = factbase.audit()
    stale_wfs = set()
    for k, r in a["출처"].items():
        wf = factbase.SOURCES[k]["wf"]
        if r["상태"] in ("늦음", "없음"):
            last = (runs_by_wf.get(wf) or [None])[0]
            why = r["문제"][0] if r["문제"] else "갱신이 늦어요"
            if last and last.get("conclusion") == "failure":
                why += f" · 마지막 수집 작업이 실패했어요({kst(last['created_at'])})"
            prob(f"src:{k}", "bad", "수집", f"{k}({r['자료']}) 자료가 늦어요", why,
                 f"'{WF_NAME.get(wf, wf)}' 작업을 다시 돌려요", auto=True)
            stale_wfs.add(wf)
        elif r["상태"] == "일부 오류":
            missing = {c["id"] for c in (factbase.load("indicators.json") or {}).get("cards") or [] if c.get("missing")}
            for p in r["문제"]:
                m = re.search(r"\[(\w+)\]", p)
                if k == "지표" and m and m.group(1) in missing:
                    continue
                prob(f"src:{k}:{m.group(1) if m else p[:30]}", "warn", "수집", f"{k}: {p.replace('수집 오류 · ', '')}",
                     "출처 사이트가 응답하지 않았어요. 쌓아 둔 값이 있으면 그 값을 보여 줘요.", "다음 수집 때 다시 받아요")
    for c in a["교차 확인"]:
        if c.get("판정") == "안 맞음":
            prob(f"cross:{c.get('항목')}", "warn", "수집", f"교차 확인이 안 맞아요: {c.get('항목')} {c.get('값')}",
                 c.get("설명") or "같은 숫자를 두 곳에서 모았는데 차이가 커요", "보이토스 브리핑은 이 숫자를 근거로 쓰지 않아요")
    return a, stale_wfs


def check_news_feeds():
    d = factbase.load("news.json") or {}
    why = lambda e: ("너무 자주 불러 사이트가 잠깐 막음(429)" if "429" in e else "사이트가 접속을 막음(403)" if "403" in e
                     else "주소가 바뀌었거나 없어짐(404)" if "404" in e else "응답이 늦음" if re.search(r"time.?out", e, re.I) else "연결 오류")
    for s in d.get("sources") or []:
        if not s.get("ok") and (s.get("fails") or 0) >= 6:
            lvl = "bad" if (s.get("fails") or 0) >= 36 else "warn"   # 6번=약 1시간, 36번=약 6시간
            prob(f"feed:{s['source']}", lvl, "수집", f"뉴스 '{s['source']}'를 {s['fails']}번 연속 못 받았어요",
                 f"{why(s.get('error') or '')} · 마지막 성공 {kst(s.get('okAt'))}",
                 "수집기가 쉬었다가 다시 시도해요" + (" — 6시간 넘게 안 되면 주소·방법을 바꿔야 해요" if lvl == "bad" else ""))


def check_indicator_cards():
    d = factbase.load("indicators.json") or {}
    miss = [c for c in d.get("cards") or [] if c.get("missing")]
    for c in miss:
        prob(f"ind:{c['id']}", "warn", "수집", f"투자지표 '{c['name']}' 값이 비어 있어요",
             f"출처: {c.get('src', '?')} · " + ((d.get("errors") or {}).get(c["id"]) or "값을 못 받았어요"),
             "다음 투자지표 수집 때 다시 받아요(한 번 받으면 보관해 두고, 출처가 안 될 때 그 값을 보여 줘요)")


# ───────────────────────── 2) 수집 작업(GitHub Actions) ─────────────────────────

def load_runs():
    out = {}
    for wf in WF_NAME:
        j = gh_json(f"repos/{REPO}/actions/workflows/{wf}/runs?per_page=15")
        if j is not None:
            out[wf] = j.get("workflow_runs") or []
    # 오래전에 대기열에 걸린 실행은 최근 15개 밖에 있을 수 있어서 따로 찾아요
    for st in ("queued", "in_progress", "waiting"):
        for r in (gh_json(f"repos/{REPO}/actions/runs?status={st}&per_page=50") or {}).get("workflow_runs") or []:
            wf = (r.get("path") or "").split("/")[-1].split("@")[0]
            if wf in out and all(x["id"] != r["id"] for x in out[wf]):
                out[wf].append(r)
    return out


def failed_step(run):
    j = gh_json(f"repos/{REPO}/actions/runs/{run['id']}/jobs")
    for job in (j or {}).get("jobs") or []:
        for st in job.get("steps") or []:
            if st.get("conclusion") == "failure":
                return job["id"], st.get("name")
    return None, None


def log_lines(job_id):
    r = gh(f"repos/{REPO}/actions/jobs/{job_id}/logs")
    if r.returncode != 0:
        return []
    return [re.sub(r"^\S+Z\s", "", x) for x in r.stdout.splitlines()]


def last_error(lines):
    for x in reversed(lines):
        if re.search(r"(Error|Exception|실패|error:)", x) and "##[error]Process completed" not in x:
            return x.strip()[:200]
    return ""


def check_workflows(runs_by_wf):
    for wf, runs in runs_by_wf.items():
        if wf == "health.yml":
            continue
        done = [r for r in runs if r["status"] == "completed" and r.get("conclusion") not in ("skipped", "cancelled")]
        # 유령 실행: 2시간 넘게 대기·실행 중인 것 → 강제 취소 시도
        for r in runs:
            if r["status"] != "completed" and (hours_since(r["created_at"]) or 0) > 2:
                ok = False
                if not DRY:
                    for how in ("force-cancel", "cancel"):
                        if gh("-X", "POST", f"repos/{REPO}/actions/runs/{r['id']}/{how}").returncode == 0:
                            ok = True
                            break
                res = "(시험)" if DRY else ("요청함" if ok else "GitHub가 거절함")
                if ok or DRY:   # GitHub 가 거절한 건 매시간 같은 말이 되풀이되니 '한 일'에 적지 않아요
                    ACTIONS.append(f"{WF_NAME.get(wf, wf)}: {kst(r['created_at'])}부터 멈춘 실행 취소 {res}")
                prob(f"ghost:{wf}", "info", "작업", f"{WF_NAME.get(wf, wf)}: {kst(r['created_at'])}부터 멈춘 실행이 있어요",
                     "GitHub 쪽 문제로 대기열에 걸린 실행이에요. 새 실행은 이것을 세지 않고 돌아가요.",
                     "취소를 요청했어요" if ok else "GitHub가 취소를 받지 않아요. 수집에는 영향이 없어요")
        if not done:
            continue
        last = done[0]
        if last.get("conclusion") == "failure":
            fails = 0
            for r in done:
                if r.get("conclusion") != "failure":
                    break
                fails += 1
            job, step = failed_step(last)
            err = last_error(log_lines(job)) if job else ""
            prob(f"wf:{wf}", "bad" if fails >= 2 else "warn", "작업",
                 f"{WF_NAME.get(wf, wf)} 작업이 {fails}번 연속 실패했어요",
                 f"실패한 단계: {step or '?'}" + (f" · {err}" if err else "") + f" · 마지막 {kst(last['created_at'])}",
                 "다시 돌려요" if fails < 3 else "다시 돌려도 계속 실패해서 코드를 고쳐야 해요", auto=fails < 3)
        # '실패해도 계속' 단계: 최근 성공 실행 로그에서 찾기 (뉴스 수집·음성·브리핑만, 비용 줄이려고 마지막 1번)
        if wf in ("collect.yml", "news_audio.yml", "briefing.yml", "discover.yml") and last.get("conclusion") == "success":
            j = gh_json(f"repos/{REPO}/actions/runs/{last['id']}/jobs")
            for job in (j or {}).get("jobs") or []:
                lines = log_lines(job["id"])
                soft = sorted({m.group(0) and x.strip()[:120] for x in lines for m in [SOFT_FAIL.search(x)] if m and "echo" not in x})
                tb = [i for i, x in enumerate(lines) if "Traceback (most recent call last)" in x]
                for s in soft:
                    prob(f"soft:{wf}:{s[:40]}", "warn", "작업", f"{WF_NAME.get(wf, wf)}: '{s}'",
                         "이 단계는 실패해도 나머지를 계속하게 되어 있어서 작업은 '성공'으로 보여요.", "다음 실행 때 다시 해요")
                for i in tb[:2]:
                    msg = next((x.strip() for x in lines[i + 1:i + 40] if re.match(r"\s*\w+(Error|Exception)\b", x)), "")
                    prob(f"tb:{wf}:{msg[:40]}", "warn", "작업", f"{WF_NAME.get(wf, wf)}: 중간에 프로그램 오류가 났어요",
                         msg[:200] or "로그에 오류 기록이 있어요", "다음 실행 때 다시 해요. 계속되면 코드를 고쳐야 해요")


# ───────────────────────── 3) 분석(보이토스) ─────────────────────────

def check_analysis():
    k = NOW.astimezone(KST)
    # 흐름 브리핑·비서 노트 예약 작업은 그날 장 마감 분석이라 매일 한국 20:50(베트남 18:50)에 돌아요(2026-12-22 사용자 요청, 기관 종목별 값이 20:43쯤 나와서).
    # 가장 최근에 '끝났어야 할' 실행 = 오늘 20:50 + 여유 60분이 지났으면 오늘 것, 아니면 어제 것.
    run = k.replace(hour=20, minute=50, second=0, microsecond=0)
    if k < run + timedelta(minutes=60):
        run -= timedelta(days=1)
    run_day = run.date().isoformat()           # 그날(한국 날짜) 쓴 것이면 정상

    b = factbase.load("briefing_ai.json") or {}
    w = ts(b.get("written"))
    if not w or w.astimezone(KST).date().isoformat() < run_day:
        prob("ai:briefing", "bad", "분석", "보이토스 흐름 브리핑이 예정대로 올라오지 않았어요",
             f"마지막 작성 {kst(b.get('written'))} · 매일 20:50(한국)·18:50(베트남) 예약 작업이 쓰고 올려요",
             "예약 작업이 돌았는지 확인해야 해요(Claude 예약 작업은 이 점검이 다시 돌릴 수 없어요)")
    tabs = b.get("tabs") or {}
    for t, v in tabs.items():
        fc = v.get("fact_check")
        if fc is None:
            continue
        tot = fc.get("numbers") or 0
        ok = fc.get("matched") or 0
        bad = (fc.get("unmatched") or []) + (fc.get("basis_bad") or [])
        if tot and ok / tot < 0.85:
            prob(f"fc:{t}", "warn", "분석", f"흐름 브리핑 '{t}' 탭 숫자 {tot}개 중 {ok}개만 자료와 맞아요",
                 "자료에 없는 숫자가 들어갔을 수 있어요", "화면 '🧾 근거와 자료 점검'에 표시돼요. 다음 예약 작업이 고쳐요")
        elif bad and isinstance(bad, list) and len(bad) > 5:
            prob(f"fc:{t}", "info", "분석", f"흐름 브리핑 '{t}' 탭에 확인 안 된 숫자가 {len(bad)}개 있어요", "", "")
    if tabs and all(v.get("fact_check") is None for v in tabs.values()) and w and w > datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc):
        prob("fc:none", "warn", "분석", "흐름 브리핑에 숫자 대조 결과가 없어요",
             "예약 작업이 마지막 단계(factbase --check --write)를 건너뛰었어요", "다음 예약 작업에서 다시 해요")

    a = factbase.load("advisor.json") or {}
    notes = a.get("notes") or []
    last = notes[0].get("date") if notes else None
    if not last or last < run_day:
        prob("ai:advisor", "bad", "분석", "보이토스 비서 노트가 예정대로 올라오지 않았어요", f"마지막 노트 {last or '없음'}",
             "예약 작업이 돌았는지 확인해야 해요")

    ck = factbase.load("checks_ai.json") or {}
    if ck and (hours_since(ck.get("updated")) or 99) > 20:
        prob("ai:checks", "warn", "분석", "보이토스 확인 보고(확인할 일 점검)가 20시간 넘게 안 바뀌었어요", f"마지막 {kst(ck.get('updated'))}",
             "매일 아침·오후 예약 작업이 돌았는지 확인해야 해요")

    nw = factbase.load("news_why.json") or {}
    if (hours_since(nw.get("written")) or 99) > 30:
        prob("ai:news_why", "warn", "분석", "종목 감시 기사 이유(보이토스 판단)가 하루 넘게 안 바뀌었어요", f"마지막 {kst(nw.get('written'))}", "")

    # 브리핑 카드·음성: briefing_ai 가 올라오면 briefing.yml 이 briefing.json·mp3 를 만들어요
    bj = factbase.load("briefing.json") or {}
    if w and ts(bj.get("updated")) and w > ts(bj["updated"]) + timedelta(minutes=5) and (NOW - w) > timedelta(minutes=40):
        prob("ai:briefing_audio", "bad", "분석", "새 흐름 브리핑의 화면 카드·음성이 아직 안 만들어졌어요",
             f"브리핑 작성 {kst(w)} · 카드·음성 {kst(bj.get('updated'))}", "'흐름 브리핑 카드·음성' 작업을 다시 돌려요", auto=True)

    nb = factbase.load("news_brief.json") or {}
    if (hours_since(nb.get("updated")) or 99) > 4:
        prob("ai:news_brief", "warn", "분석", "뉴스 음성 브리핑이 4시간 넘게 안 바뀌었어요", f"마지막 {kst(nb.get('updated'))}",
             "'뉴스 음성 브리핑·종합 분석' 작업을 다시 돌려요", auto=True)

    # 근거 확인 단계 목록 (2026-12-18): news_audio.yml 이 1시간마다 evidence.py 로 만들어요
    ev = factbase.load("evidence.json") or {}
    if (hours_since(ev.get("updated")) or 99) > 3:
        prob("ai:evidence", "warn", "분석", "근거 확인 단계 목록(evidence.json)이 3시간 넘게 안 바뀌었어요", f"마지막 {kst(ev.get('updated'))}",
             "'뉴스 음성 브리핑·종합 분석' 작업을 다시 돌려요", auto=True)

    # 📅 일정(agenda.json, watch.yml 1시간마다) · 🎯 판정 성적(score.json, perf.yml 하루 1번) — 2026-12-22. 첫 수집 전에는 세지 않아요
    for f, lim, nm, wf in (("agenda.json", 6, "일정 모으기", "보유 종목 감시"), ("krx.json", 12, "거래소 시장조치", "보유 종목 감시"), ("krx_px.json", 12, "거래소 확정 시세", "투자지표"), ("staples.json", 48, "필수소비재 시세·실적 받기", "투자지표"), ("score.json", 96, "판정 성적 기록", "테마 기간 수익률"), ("trigger.json", 96, "매수 검토 트리거", "테마 기간 수익률"), ("my_pattern.json", 96, "내패턴_챠트", "테마 기간 수익률"), ("feeds.json", 12, "국채 입찰·관세 문서·TSMC 매출", "투자지표"), ("commodities.json", 12, "원자재·산업", "투자지표")):
        j = factbase.load(f) or {}
        if j and (hours_since(j.get("updated")) or 999) > lim:
            prob(f"ai:{f[:-5]}", "warn", "분석", f"{nm}({f})이 {lim}시간 넘게 안 바뀌었어요", f"마지막 {kst(j.get('updated'))}", f"'{wf}' 작업이 도는지 확인해야 해요")

    fd = factbase.load("feeds.json") or {}
    late = [k for k in fd.get("errors") or {} if (hours_since((fd.get("ok_at") or {}).get(k)) or 999) > 48]
    if late:
        prob("collect:feeds", "warn", "수집", f"공식 자료 {len(late)}가지를 이틀 넘게 못 받았어요", ", ".join(late), "collector/feeds.py 의 주소와 응답 모양을 확인해야 해요")

    old = [x["n"] for L in (fd.get("items") or {}).values() for x in L if (hours_since(x["as_of_timestamp"]) or 0) > x["max_age_hours"]]
    if old:
        prob("collect:feeds_old", "warn", "수집", f"공식 자료 {len(old)}건이 오래된 값이에요", ", ".join(old[:4]), "발표 기관이 자료를 새로 올리지 않은 것이에요. 다시 올라오면 저절로 바뀌어요")

    # 🛢️ 원자재(2026-12-27): 이틀 넘게 값을 못 받은 원자재
    late = [i["name"] for i in (factbase.load("commodities.json") or {}).get("items") or [] if (hours_since(i.get("ok_at")) or 999) > 48]
    if late:
        prob("collect:commodities", "warn", "수집", f"원자재 {len(late)}개의 값을 이틀 넘게 못 받았어요", ", ".join(late[:5]), "collector/commodities.py 의 네이버 주소를 확인해야 해요")

    # 🧬 바이오·제약 전문 언론사 기사 (bio_news.json, 2026-12-21): watch.yml 이 1시간마다 biopress.py 로 모아요
    bn = factbase.load("bio_news.json") or {}
    if bn and (hours_since(bn.get("updated")) or 99) > 6:
        prob("collect:bio_news", "warn", "수집", "바이오 전문지 기사(bio_news.json)가 6시간 넘게 안 바뀌었어요", f"마지막 {kst(bn.get('updated'))}",
             "'보유 종목 감시' 작업이 도는지 확인해야 해요")
    bad = [s["source"] for s in bn.get("sources") or [] if not s.get("ok") and (s.get("fails") or 0) >= 6]
    if bad:
        prob("collect:bio_news_src", "info", "수집", f"바이오 전문지 {len(bad)}곳을 6번 넘게 못 받았어요", ", ".join(bad),
             "자체 RSS·구글 뉴스 둘 다 막힌 곳이에요. collector/bio_feeds.txt 주소를 확인해야 해요")

    # 분야 뉴스 (topic_news.json, 2026-12-23): collect.yml 이 1시간마다 topicnews.py 로 모아요
    tn = factbase.load("topic_news.json") or {}
    if tn and (hours_since(tn.get("updated")) or 99) > 4:
        prob("collect:topic_news", "warn", "수집", "분야 뉴스(topic_news.json)가 4시간 넘게 안 바뀌었어요", f"마지막 {kst(tn.get('updated'))}",
             "'뉴스 수집' 작업이 도는지 확인해야 해요")
    bad = [s["source"] for s in tn.get("sources") or [] if not s.get("ok") and (s.get("fails") or 0) >= 6]
    if bad:
        prob("collect:topic_news_src", "warn", "수집", f"분야 뉴스 검색 {len(bad)}개를 6번 넘게 못 받았어요", ", ".join(bad),
             "구글 뉴스가 막았는지 확인해야 해요(collector/topicnews.py)")

    # 🧭 종목별 종합 점검 (watch_ai.json, 매일 02:37 베트남 예약 작업)
    wa = (factbase.load("watch_ai.json") or {}).get("items") or {}
    wt = max((ts(x.get("t")) for x in wa.values() if ts(x.get("t"))), default=None)
    if not wt or NOW - wt > timedelta(hours=30):
        prob("ai:watch_ai", "warn", "분석", "🧭 종목별 종합 점검이 30시간 넘게 안 바뀌었어요", f"마지막 {kst(wt.isoformat() if wt else None)} · 매일 02:37(베트남) 예약 작업",
             "예약 작업이 돌았는지 확인해야 해요")

    # 🔬 종목 딥리서치 (watch_research.json, 매일 03:53 베트남 예약 작업이 하루 2종목, 2026-12-18 시작·같은 날 2→1, 12-19 다시 2종목)
    wr = (factbase.load("watch_research.json") or {}).get("items") or {}
    rt = max((ts(x.get("t")) for x in wr.values() if ts(x.get("t"))), default=None)
    if NOW > datetime(2026, 12, 21, tzinfo=timezone.utc) and (not rt or NOW - rt > timedelta(days=3)):
        prob("ai:watch_research", "warn", "분석", "🔬 종목 딥리서치가 3일 넘게 안 바뀌었어요", f"마지막 {kst(rt.isoformat() if rt else None)} · 매일 03:53(베트남) 예약 작업이 하루 2종목씩",
             "예약 작업이 돌았는지 확인해야 해요")
    old_r = [sid for sid, x in wr.items() if ts(x.get("t")) and NOW - ts(x["t"]) > timedelta(days=14)]
    if old_r:
        prob("ai:watch_research_old", "info", "분석", f"🔬 딥리서치가 2주 넘은 종목 {len(old_r)}개", ", ".join(old_r[:8]), "예약 작업이 오래된 순으로 다시 정리해요")

    # 🩺 산업 진단 (industry_ai.json, 2026-12-23): 예약 작업이 매일 두세 산업씩 조사해요
    old_i = [k for k, x in ((factbase.load("industry_ai.json") or {}).get("items") or {}).items() if not ts(x.get("updated_at")) or NOW - ts(x["updated_at"]) > timedelta(days=20)]
    if old_i:
        prob("ai:industry_ai", "warn", "분석", f"🩺 산업 진단이 20일 넘게 안 바뀐 산업 {len(old_i)}개", ", ".join(old_i), "매일 03:17(베트남 01:17) 예약 작업이 돌았는지 확인해야 해요")

    # 🧭 전체 흐름·테마 형성 (2026-12-28): 형성 단계 계산이 멈췄는지, 소식 인사이트가 밀렸는지
    tf, fa = factbase.load("theme_flow.json") or {}, factbase.load("flow_ai.json") or {}
    if tf and (not ts(tf.get("updated")) or hours_since(tf["updated"]) > 24 * 5):
        prob("src:theme_flow", "warn", "수집", "🧭 테마 형성 단계가 닷새 넘게 안 바뀌었어요", f"마지막 {kst(tf.get('updated'))}", "'테마 기간 수익률' 작업이 다시 돌면 채워져요")
    if fa and (not ts(fa.get("updated")) or hours_since(fa["updated"]) > 24 * 5):
        prob("ai:flow_ai", "warn", "분석", "🧭 산업 소식 인사이트가 닷새 넘게 안 바뀌었어요", f"마지막 {kst(fa.get('updated'))}", "산업 진단 예약 작업(매일 03:17)이 돌았는지 확인해야 해요")

    # 🗓️ 지표해석 (2026-12-23): 국면 점검판이 멈췄는지, 일정표가 곧 끝나는지, 결과 풀이가 밀렸는지
    ev, cal = factbase.load("events.json") or {}, factbase.load("data/event_calendar.json") or {}
    if not ts(ev.get("updated")) or hours_since(ev["updated"]) > 12:
        prob("src:events", "warn", "수집", "🗓️ 지표해석 국면 점검판이 12시간 넘게 안 바뀌었어요", f"마지막 {kst(ev.get('updated'))}", "'투자지표' 작업이 다시 돌면 채워져요")
    hz = factbase.load("horizons.json") or {}
    if hz and (not ts(hz.get("updated")) or hours_since(hz["updated"]) > 12):
        prob("src:horizons", "warn", "수집", "📈 지표로 보는 인사이트가 12시간 넘게 안 바뀌었어요", f"마지막 {kst(hz.get('updated'))}", "'투자지표' 작업이 다시 돌면 채워져요")
    if (cal.get("until") or "") < (NOW + timedelta(days=60)).date().isoformat():
        prob("cal:events", "warn", "분석", "🗓️ 지표해석 일정표가 두 달 안에 끝나요", f"마지막 일정 {cal.get('until')}", "다음 해 공식 일정을 collector/events.py SCHED 에 넣어야 해요")
    late = events.due(cal, factbase.load("data/event_ai.json") or {}, factbase.load("data/event_guide.json") or {}, NOW.astimezone(KST) - timedelta(days=3))
    if late:
        prob("ai:events", "info", "분석", f"🗓️ 결과 풀이가 사흘 넘게 밀린 발표 {len(late)}건", ", ".join(f"{r['id']} {r['d']}" for r in late[:8]), "보이토스가 결과를 확인해 docs/data/event_ai.json 에 덧붙여야 해요")

    # 근거 단계·딥리서치 숫자/날짜 정합성 (2026-12-18, factbase.evidence_check)
    ec = factbase.evidence_check()
    cnt = ec.get("근거 단계 건수") or {}
    if ev and not cnt.get("메인 사실(확정+교차 확인)"):
        prob("ai:evidence_empty", "warn", "분석", "근거 확인 단계에 메인 사실이 0건이에요", json.dumps(cnt, ensure_ascii=False)[:200],
             "evidence.py 입력 자료(news·watch·ownership·trade)를 확인해야 해요")
    tot = cnt.get("전체") or 0
    if tot and (cnt.get("격리 단서 RUMOR") or 0) / tot > 0.2:
        prob("ai:evidence_rumor", "info", "분석", f"격리 단서(텔레그램 단독)가 전체의 {cnt['격리 단서 RUMOR'] / tot:.0%}예요",
             f"단독 보도 {cnt.get('단독 보도 SINGLE_SOURCE')}건 · 단서 {cnt.get('격리 단서 RUMOR')}건 / 전체 {tot}건", "메인 근거에는 안 쓰여요. 텔레그램 채널이 갑자기 늘었는지 봐요")
    hold = (cnt.get("승격 보류(반대 방향 충돌)") or 0) + (cnt.get("승격 보류(발행 시각 역전)") or 0)
    if hold >= 20:
        prob("ai:evidence_hold", "info", "분석", f"교차 확인 보류가 {hold}건이에요",
             f"반대 방향 충돌 {cnt.get('승격 보류(반대 방향 충돌)')} · 발행 시각 역전 {cnt.get('승격 보류(발행 시각 역전)')}", "시각이 뒤로 찍힌 출처가 있는지 봐요")
    if ec.get("딥리서치 형식 문제"):
        prob("ai:research_format", "warn", "분석", f"🔬 딥리서치 형식 문제 {len(ec['딥리서치 형식 문제'])}개", " / ".join(ec["딥리서치 형식 문제"][:3]),
             "다음 딥리서치 예약 작업이 --check 로 고쳐요")
    if ec.get("딥리서치 숫자·날짜 경고"):
        prob("ai:research_numbers", "info", "분석", f"🔬 딥리서치 숫자·날짜 경고 {len(ec['딥리서치 숫자·날짜 경고'])}개", " / ".join(ec["딥리서치 숫자·날짜 경고"][:3]),
             "watchresearch.py --check 경고를 보고 원문과 대조해요")

    # 재검색이 덜 끝난 곳(한쪽 시장 실패·공시 못 읽어 보류): 두 시간마다, 한 주에 네 번까지 다시 찾아요 (2026-12-23)
    for f, name in (("discover.json", "새 종목 발굴"), ("review.json", "투자검토 새싹 후보")):
        d = factbase.load(f) or {}
        mk = d.get("markets") or {}
        if not track.incomplete(mk):
            continue
        what = [f"{MK[k]} 재검색 실패({m.get('reason') or '이유 미확인'}, 보이는 결과는 {kst(m.get('as_of_timestamp'))} 것)" for k, m in mk.items() if not m.get("ok")]
        what += [f"{MK[k]} {m['held']}곳은 공시를 못 읽어 보류" for k, m in mk.items() if m.get("held")]
        n = (d.get("retry") or {}).get("n", 0)
        more = 0 < n < track.RETRY_MAX
        prob(f"screen:{f}", "warn", "분석", f"{name}: 재검색이 덜 끝났어요", " · ".join(what),
             f"자동으로 다시 찾아요(지금까지 {n}번, 한 주 {track.RETRY_MAX}번까지)" if more else "다시 찾아도 안 풀려요. 다음 일요일에 처음부터 다시 찾고, 계속되면 코드를 고쳐야 해요",
             auto=track.due(d, NOW))

    for f, name, days in (("discover.json", "새 종목 발굴 스크리닝", 8), ("discover_ai.json", "종목 발굴 4단계 정성 평가", 8),
                          ("review.json", "투자검토 후보", 8), ("review_ai.json", "투자검토 관찰 카드", 8)):
        d = factbase.load(f) or {}
        h = hours_since(d.get("updated"))
        if h is None or h > days * 24:
            prob(f"weekly:{f}", "warn", "분석", f"{name}이(가) {days}일 넘게 안 바뀌었어요", f"마지막 {kst(d.get('updated'))} · 매주 일요일 아침에 바뀌어요", "")

    # 새싹 후보 보조 점검: 하루 한 번. 지금 후보 목록과 다른 때의 것이면 알려요 (2026-12-29)
    sp, rv = factbase.load("sprout.json") or {}, factbase.load("review.json") or {}
    h = hours_since(sp.get("updated"))
    off = [MK[k] for k, m in (rv.get("markets") or {}).items() if (sp.get("snapshot") or {}).get(k) != m.get("as_of_timestamp")]
    if h is None or h > 72 or off and h > 26:
        prob("weekly:sprout", "warn", "분석", "새싹 후보 보조 점검이 늦어지고 있어요",
             f"마지막 {kst(sp.get('updated'))}" + (f" · {'·'.join(off)} 스냅샷 기준일이 후보 목록과 달라요" if off else ""), "amend.yml 이 하루 한 번 다시 확인해요")


def check_grow():
    """🌱 보드 종목 늘리기(grow.py, 한 주에 한 번): 기준을 넘어 멈췄거나 열흘 넘게 돌지 못했으면 알려요 (2026-12-31)"""
    g = factbase.load("grow.json") or {}
    if not g.get("log"):
        return
    x = g["log"][-1]
    if g["state"] == "paused":
        prob("grow:paused", "bad", "수집", f"보드 종목 늘리기를 멈췄어요(지금 {len(g['items'])}곳)", " ".join(x["stop"]), "이미 있는 종목은 그대로예요. 다음 일요일에 다시 재서 풀렸으면 저절로 이어 가요")
    elif g["state"] == "on" and (hours_since(x["at"]) or 0) > 24 * 10:
        prob("grow:late", "warn", "수집", "보드 종목 늘리기가 열흘 넘게 돌지 않았어요", f"마지막 {kst(x['at'])}", "보이토스 점검 작업의 '보드 종목 늘리기' 기록을 확인해야 해요")


# ───────────────────────── 4) 조치 ─────────────────────────

def recent_dispatches(prev, wf):
    cut = NOW - timedelta(hours=6)
    return [x for x in (prev.get("dispatch_log") or []) if x.get("wf") == wf and (ts(x.get("t")) or NOW) > cut]


def dispatch(wf, runs_by_wf, prev, log):
    runs = runs_by_wf.get(wf) or []
    if any(r["status"] != "completed" and (hours_since(r["created_at"]) or 0) < 1 for r in runs):
        ACTIONS.append(f"{WF_NAME.get(wf, wf)}: 이미 실행 중이라 기다려요")
        return
    if len(recent_dispatches(prev, wf)) >= 3:
        ACTIONS.append(f"{WF_NAME.get(wf, wf)}: 6시간 동안 3번 다시 돌려도 안 풀려서 더 돌리지 않아요(사람 확인 필요)")
        for p in PROBS:
            if p["action"].startswith(f"'{WF_NAME.get(wf, wf)}'") or p["key"] == f"wf:{wf}":
                p["level"], p["auto"] = "bad", False
                p["action"] = "다시 돌려도 안 풀려요. 원인을 고쳐야 해요"
        return
    if DRY:
        ACTIONS.append(f"(시험) {WF_NAME.get(wf, wf)} 다시 돌리기")
        return
    r = gh("-X", "POST", f"repos/{REPO}/actions/workflows/{wf}/dispatches", "-f", "ref=main")
    ok = r.returncode == 0
    ACTIONS.append(f"{WF_NAME.get(wf, wf)}: 다시 돌림" if ok else f"{WF_NAME.get(wf, wf)}: 다시 돌리기 실패 ({(r.stderr or '')[:80]})")
    if ok:
        log.append({"wf": wf, "t": NOW.isoformat(timespec="seconds")})


def act(stale_wfs, runs_by_wf, prev):
    log = [x for x in (prev.get("dispatch_log") or []) if (ts(x.get("t")) or NOW) > NOW - timedelta(hours=24)]
    want = set(stale_wfs)
    want |= {p["key"][3:] for p in PROBS if p["key"].startswith("wf:") and p["auto"]}
    if any(p["key"] == "ai:briefing_audio" for p in PROBS):
        want.add("briefing.yml")
    if any(p["key"] in ("ai:news_brief", "ai:evidence") for p in PROBS):
        want.add("news_audio.yml")
    if any(p["key"].startswith("screen:") and p["auto"] for p in PROBS):
        want.add("discover.yml")
    for wf in sorted(want):
        dispatch(wf, runs_by_wf, {"dispatch_log": log}, log)
    return log


# ───────────────────────── 알림 (GitHub 이슈 하나) ─────────────────────────

def notify(items, resolved):
    """사람 확인이 필요한 문제가 있으면 이슈 하나를 열고(또는 고치고), 다 풀리면 닫아요. GitHub 가 저장소 주인에게 메일로 알려 줘요."""
    if DRY:
        return None
    found = gh_json(f"repos/{REPO}/issues?state=open&labels=health&per_page=5") or []
    issue = next((i for i in found if i.get("title") == ISSUE_TITLE), None)
    if not items:
        if issue:
            body = "모든 문제가 풀렸어요. 보이토스가 계속 매시간 점검해요.\n\n" + "\n".join(f"- ✅ {x}" for x in resolved)
            gh("-X", "POST", f"repos/{REPO}/issues/{issue['number']}/comments", "-f", f"body={body}")
            gh("-X", "PATCH", f"repos/{REPO}/issues/{issue['number']}", "-f", "state=closed")
        return None
    lines = [f"보이토스가 {NOW.astimezone(KST):%m-%d %H:%M}(한국 시간)에 점검했어요. 자동 조치로 안 풀린 문제예요.\n"]
    for p in items:
        lines.append(f"- **{p['what']}**\n  - 원인: {p['why'] or '확인 중'}\n  - 조치: {p['action'] or '-'}")
    lines.append("\n화면 위쪽 '뉴스 … 갱신' 글자를 누르면 같은 내용을 볼 수 있어요. 문제가 풀리면 이 알림은 저절로 닫혀요.")
    body = "\n".join(lines)
    if issue:
        old = issue.get("body") or ""
        gh("-X", "PATCH", f"repos/{REPO}/issues/{issue['number']}", "-f", f"body={body}")
        new = [p for p in items if p["what"] not in old]
        if new:   # 새 문제가 생겼을 때만 댓글(메일 알림)
            gh("-X", "POST", f"repos/{REPO}/issues/{issue['number']}/comments", "-f",
               "body=새로 생긴 문제:\n" + "\n".join(f"- {p['what']} ({p['why']})" for p in new))
        return issue["number"]
    gh("-X", "POST", f"repos/{REPO}/labels", "-f", "name=health", "-f", "color=d93f0b", "-f", "description=보이토스 자동 점검")
    j = gh_json("-X", "POST", f"repos/{REPO}/issues", "-f", f"title={ISSUE_TITLE}", "-f", f"body={body}", "-f", "labels[]=health")
    return (j or {}).get("number")


# ───────────────────────── 실행 ─────────────────────────

def main():
    prev = factbase.load("health.json") or {}
    runs = load_runs()
    a, stale = check_sources(runs)
    check_news_feeds()
    check_indicator_cards()
    check_workflows(runs)
    check_analysis()
    check_grow()
    log = act(stale, runs, prev)

    # 연속 횟수: 같은 문제가 몇 번 연속 점검에서 나왔는지
    old = {p["key"]: p for p in prev.get("problems") or []}
    for p in PROBS:
        o = old.get(p["key"])
        p["streak"] = (o.get("streak", 1) + 1) if o else 1
        p["since"] = (o or {}).get("since") or NOW.isoformat(timespec="minutes")
    resolved = [o["what"] for k, o in old.items() if k not in {p["key"] for p in PROBS} and o.get("level") != "info"]
    # 사람에게 알릴 것: 자동 조치로 2번 연속 안 풀린 '심각', 하루(24번) 넘게 이어진 '주의'
    escalate = [p for p in PROBS if p["level"] != "info" and ((p["level"] == "bad" and p["streak"] >= 2) or p["streak"] >= 24)]
    order = {"bad": 0, "warn": 1, "info": 2}
    PROBS.sort(key=lambda p: (order[p["level"]], p["area"], p["key"]))
    nbad = sum(p["level"] == "bad" for p in PROBS)
    nwarn = sum(p["level"] == "warn" for p in PROBS)
    summary = "모두 정상이에요" if not nbad and not nwarn else \
        "·".join(x for x in [f"심각 {nbad}건" if nbad else "", f"주의 {nwarn}건" if nwarn else ""] if x)
    issue = notify(escalate, resolved)
    out = {
        "updated": NOW.isoformat(timespec="seconds"),
        "summary": summary, "bad": nbad, "warn": nwarn,
        "sources": {k: {"상태": r["상태"], "갱신": r.get("갱신"), "기준": r.get("기준")} for k, r in a["출처"].items()},
        "problems": PROBS, "actions": ACTIONS, "resolved": resolved[:20],
        "escalated": [p["key"] for p in escalate], "issue": issue,
        "dispatch_log": log,
    }
    if not DRY or "--write" in sys.argv:
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"점검 {NOW.astimezone(KST):%m-%d %H:%M} — {summary}")
    for p in PROBS:
        print(f"  [{p['level']}] {p['area']} · {p['what']} — {p['why']} → {p['action']} (연속 {p['streak']})")
    for x in ACTIONS:
        print("  조치:", x)
    if resolved:
        print("  풀림:", ", ".join(resolved))
    if escalate:
        print("  알림:", f"이슈 #{issue}" if issue else "(시험)", len(escalate), "건")


if __name__ == "__main__":
    main()
