"""정정 이력 장부·보류 표기·조회 기간 외 정정·출처 날짜 보류 회귀 테스트 (2026-12-22 사용자 요청). 네트워크 없음."""
import contextlib
import copy
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import amend  # noqa: E402
import corrections as C  # noqa: E402
import datasync  # noqa: E402
import techins  # noqa: E402
import watchresearch  # noqa: E402

fails = []
_run = C.run


def _quiet(*a):  # 견주기 건너뜀 안내가 테스트 결과를 가리지 않게
    with contextlib.redirect_stderr(io.StringIO()):
        return _run(*a)


C.run = _quiet


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


NOW = datetime(2026, 12, 22, 9, 0, tzinfo=C.KST)
html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")

# 1) 장부: 바뀐 값만, 뒤에만
# gls(경제용어)는 수집 자료가 아니라 사전 화면이라 장부에 없어요
check("19개 분석 항목이 모두 장부에 있음", set(C.CATS) == set(re.findall(r'\["(\w+)","[^"]+","분석"\]', html)) - {"gls"}, str(C.CATS.keys()))
trade = {"updated": NOW.isoformat(), "months": [{"ym": m, "exp": v, "imp": 1.0, "bal": 1.0, "exp_yoy": 1.0, "url": "https://www.motir.go.kr/x"} for m, v in
                                               (("2026-08", 100.0), ("2026-10", 120.0), ("2026-11", 130.0))], "items": []}
files = {"trade.json": trade}
rows, snap, _, first = C.run({}, NOW, files.get)
check("첫 실행은 기준만 잡음", first and rows == [])
rows, snap2, _, _ = C.run(snap, NOW, files.get)
check("안 바뀌면 새 줄 없음", rows == [])
t2 = copy.deepcopy(trade)
t2["months"][1]["exp"] = 121.5
t2["months"][2]["imp"] = None
t2["months"].insert(1, dict(trade["months"][0], ym="2026-09", exp=111.0))
rows, snap3, _, _ = C.run(snap, NOW, {"trade.json": t2}.get)
by = {(r["kind"], r["field"], r["period"]): r for r in rows}
r = by.get(("정정", "수출(억 달러)", "2026-10")) or {}
check("정정: 전 → 후", (r.get("before"), r.get("after")) == (120.0, 121.5))
check("누락: 값이 비면 조용히 넘기지 않음", (by.get(("누락", "수입(억 달러)", "2026-11")) or {}).get("after", 0) is None)
check("추가: 뒤늦게 들어온 지난달", ("추가", "수출(억 달러)", "2026-09") in by)
check("줄마다 일시·항목·사유·전/후·출처 4칸", all(k in r for r in rows for k in C.NEED if k != "seq") and all(r["reason"] and r["source_url"] and r["source_tier"] and r["max_age_hours"] and r["as_of_timestamp"] for r in rows))
_, s4, _, _ = C.run(snap, NOW, {}.get)
check("파일을 못 읽으면 지난 기준을 지우지 않음", s4["facts"]["trade/trade.json"] == snap["facts"]["trade/trade.json"])
holds = C.hold_rows("trade", NOW, {}.get)
check("파일이 없으면 '미확인'", holds and holds[0]["status"] == "미확인" and holds[0]["resolved"] is False)
old = dict(trade, updated=(NOW - timedelta(days=30)).isoformat())
check("늦은 자료는 '보류'", [h["status"] for h in C.hold_rows("trade", NOW, {"trade.json": old}.get)] == ["보류"])
check("개인 값(가상투자)은 견주지 않음", "vinv" not in C.PLAN)
led = {"2026-12": [{"seq": 1, **rows[0]}, {"seq": 2, **rows[1]}]}
check("장부 점검: 순번 이상 없음", C.verify(led) == [])
check("장부 점검: 줄이 빠지면 잡음", bool(C.verify({"2026-12": led["2026-12"][1:]})))

# 2) push 가드: 앞 줄이 바뀐 장부는 올리지 않음
cwd = os.getcwd()
with tempfile.TemporaryDirectory() as td:
    os.chdir(td)
    try:
        g = lambda *a, **k: subprocess.run(["git", *a], capture_output=True, text=True, check=True, **k).stdout.strip()  # noqa: E731
        g("init", "-q")
        f = datasync.LEDGER_DIR + "2026-12.json"
        pathlib.Path(f).parent.mkdir(parents=True)

        def blob(entries):
            return g("hash-object", "-w", "--stdin", input=json.dumps({"entries": entries}, ensure_ascii=False))
        a, b = led["2026-12"]
        g("update-index", "--add", "--cacheinfo", f"100644,{blob([a])},{f}")
        tip = g("write-tree")

        def refused(entries):
            try:
                datasync.guard_ledger(tip, {f: blob(entries)})
                return False
            except SystemExit:
                return True
        check("뒤에 더한 장부는 통과", not refused([a, b]))
        check("앞 줄을 고친 장부는 거절", refused([dict(a, after=999), b]))
        check("줄을 지운 장부는 거절", refused([]))
    finally:
        os.chdir(cwd)

# 3) 조회 기간 외 정정
U = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
disc = [{"d": "2026-12-01", "t": "기업설명회(IR)개최", "u": U + f"202612010000{i:02d}"} for i in range(40)] + \
       [{"d": "2025-12-05", "t": "[기재정정] 투자설명서", "u": U + "20251205000001"}, {"d": "2025-11-11", "t": "[기재정정] 증권신고서(지분증권)", "u": U + "20251111000001"}]
out = amend.outside(amend.chains(disc), 40, "https://dart.fss.or.kr/", NOW)
check("조회 기간 외 정정 2건·기간", (out["n"], out["from"], out["to"], out["resolved"]) == (2, "2025-11-11", "2025-12-05", False))
check("음성에도 조회 기간 밖 정정", any("조회 기간 밖" in x and "2건" in x for x in amend.voice([], out)))
check("화면 문구", "조회 기간 외 정정 ${o.n}건 존재(별도 확인 필요)" in html)
check("정정이 없으면 음성도 없음", amend.voice([], amend.outside(amend.chains(disc[:40]), 40, "u", NOW)) == [])

# 4) 정정된 핵심 항목·원문 미확인
p16 = amend.parse_amend((ROOT / "tests/fixtures/amend_196170_20261216.html").read_text(encoding="utf-8"))
R = amend.chains([{"d": "2026-12-16", "t": "[기재정정] 증권신고서(합병)", "u": U + "20261216000271"}], {"20261216000271": p16})
am = R[0]["am"]
say = " ".join(amend.voice(amend.alerts(R, "2026-09-22"), None))
check("핵심 항목: 이사회 의견서·특수관계인 이해관계", am["items"][:2] == ["이사회 의견서", "특수관계인 이해관계"], str(am["items"]))
check("못 읽은 것: 각주·핵심투자위험 알림문", any("각주" in u for u in am["unread"]) and "핵심투자위험 알림문" in am["unread"], str(am["unread"]))
check("음성에 항목과 '원문 미확인'", all(w in say for w in ("이사회 의견서", "특수관계인 이해관계", "원문 미확인", "알림문과 각주")), say)
check("음성에 내부 상태 낱말 없음", not re.search(r"resolved|PENDING|ESTIMATE|SINGLE_SOURCE|aggregator", say))
check("화면 '원문 미확인(알림문/각주 별도 확인)'", amend.NEED_SRC in html)
un = amend.unread("증권신고서(합병)", {"parsed": False})
check("원문을 통째로 못 읽어도 표시", un == ["정정사항 전체"])
check("칸이 합쳐진 줄은 추측하지 않음", amend.item_names([{"item": "종료일", "why": "2026년 12월 28일", "before": "", "after": ""}]) == [])

# 5) 출처 날짜 보류
src = {"id": "s1", "url": U + "20260408003466", "date": "2026-04-09"}
doc = lambda r: {"items": {"340570": {"sources": [r]}}}  # noqa: E731
W = lambda r: [w for w in watchresearch.warnings(doc(r), today="2026-12-22") if "접수번호" in w]  # noqa: E731
held = dict(src, date_check=watchresearch.date_check(src["url"], src["date"]))
check("사유 없는 날짜 차이는 경고", len(W(src)) == 1)
check("사유·보류를 적으면 경고 없음", W(held) == [])
far = dict(src, date="2026-04-20")
check("다음 영업일이 아니면 보류로도 못 숨김", len(W(dict(far, date_check=watchresearch.date_check(far["url"], far["date"])))) == 1)
check("주말을 건너뛴 다음 영업일", watchresearch.next_bizday("2025-12-26") == "2025-12-29")

# 6) 무효화 조건: 이미 평균선 아래면 '이탈'이 아니라 '회복'
ev = {"k": "event"}
check("이벤트 + OBV 아래 → 회복 조건", "회복하면" in techins.invalidation(ev, {"above": False, "run": 14}, [], [])["line"])
check("이벤트 + OBV 위 → 이탈 조건", "이탈하면" in techins.invalidation(ev, {"above": True, "run": 3}, [], [])["line"])

# 7) 수집 실패 표시·호재/악재 규칙 (watch.py 는 feedparser 가 있을 때만)
try:
    import watch
except ModuleNotFoundError as e:
    print(f"건너뜀 watch.py 테스트 ({e.name} 없음 → pip install -r requirements.txt)")
else:
    watch.MISS.clear()
    watch.miss("시세", ConnectionError("url: /api?crtfc_key=SECRET"))
    watch.miss("공시", RuntimeError("DART 응답 없음"))
    h = watch.holds({"id": "033100", "type": "kr", "name": "제룡전기"}, {"시세": "2026-12-22T08:00+09:00"}, {"시세": True, "공시": False})
    check("지난 값이 있으면 보류, 없으면 미확인", [x["status"] for x in h] == ["보류", "미확인"])
    check("오류 글의 주소·열쇠는 싣지 않음", "SECRET" not in json.dumps(h, ensure_ascii=False))
    s = watch.sentiment_ctx("Zercepac SC: Alteogen Partner Withdraws European Application and Puts Brakes on Expansion", "", ["Alteogen"])
    check("허가 신청 철회 기사는 호재가 아님", s[0] <= 0, str(s))
    watch.READ.clear()
    watch.READ["제목"] = -1
    n = watch.apply_read([{"t": "제목", "sent": 1}])[0]
    check("읽고 판단한 결과가 낱말 규칙보다 먼저, 규칙 값은 남김", (n["sent"], n["sent_rule"]) == (-1, 1))
    watch.MISS.clear()

# 8) 전체 종목 정정 → 장부 (감시 종목은 watch.json 쪽에서 한 번만)
mk = lambda u: {"d": "2026-12-22", "t": "[기재정정] 증권신고서", "u": u, "round": 2, "by": "당국 요구", "parsed": True, "prev": "https://dart.fss.or.kr/p"}  # noqa: E731
U1, U2 = ("https://dart.fss.or.kr/dsaf001/main.do?rcpNo=2026122200000" + n for n in "12")
allj = lambda *us: {"items": {c: {"name": c, "mk": "kr", "tags": ["발굴"], "alerts": [], "list": [mk(u) for u in us], "max_age_hours": 48, "source_tier": "primary_filing"} for c in ("000001", "196170")}}  # noqa: E731
seen = set()
check("처음에는 기준만", C.all_amend_rows(allj(U1), seen, NOW, {"196170"}) == [])
rows = C.all_amend_rows(allj(U2, U1), seen, NOW, {"196170"})
check("새 정정만 한 줄, 감시 종목은 중복 없음", len(rows) == 1 and rows[0]["cat"] == "discover")
check("차수·주체·본문·이전 서류", (rows[0]["round"], rows[0]["by"], rows[0]["parsed"], rows[0]["prev_ref"]) == (2, "당국 요구", True, "https://dart.fss.or.kr/p"))
check("값 정정은 이전 값 지문을 남김", str(r.get("prev_ref")).startswith("sha256:") and r.get("v") == 2)

print(f"\n{len(fails)}개 실패" if fails else "\n모두 통과")
sys.exit(1 if fails else 0)
