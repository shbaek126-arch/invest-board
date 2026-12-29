"""판정 성적·일정·텔레그램 알림·이름 겹침 거르기 회귀 테스트 (2026-12-22). 네트워크 없음."""
import json
import pathlib
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import alert as L  # noqa: E402
import boardcheck as B  # noqa: E402
import scoreboard as S  # noqa: E402
import watch as W  # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


# ---- 🎯 판정 성적
check("국내: 장중 판정은 전날 종가부터", S.base_day("2026-12-22T14:00:00+09:00", "kr") == "2026-12-21")
check("국내: 장 끝난 뒤 판정은 그날 종가부터", S.base_day("2026-12-22T16:00:00+09:00", "kr") == "2026-12-22")
check("미국: 한국 아침이면 간밤 종가", S.base_day("2026-12-22T09:00:00+09:00", "us") == "2026-12-21")
check("미국: 한국 저녁이면 아직 안 열린 장을 쓰지 않음", S.base_day("2026-12-22T22:00:00+09:00", "us") == "2026-12-21")
check("코인: 끝난 UTC 하루만", S.base_day("2026-12-22T08:00:00+09:00", "coin") == "2026-12-20")
days = [(date(2026, 12, 1) + timedelta(days=i)).isoformat() for i in range(12)]
rows = [[d, 100 + i, 1] for i, d in enumerate(days)]
bench = [[d, 200] for d in days]
new = lambda: {"id": "a", "cat": "techins", "key": "kr:000001", "name": "가", "mk": "kr", "label": "ㄱ", "at": "2026-12-03T16:00:00+09:00", "backfilled": False, "r": {}}  # noqa: E731
e = new()
S.fill(e, rows, bench, "코스피")
check("5거래일 뒤 등락과 시장 대비", e["r"].get("5") == {"from": "2026-12-03", "to": "2026-12-08", "ret": round((107 / 102 - 1) * 100, 2), "bench": 0.0, "ex": round((107 / 102 - 1) * 100, 2)}, e["r"])
check("때가 안 된 칸은 비워 둠", set(e["r"]) == {"5"}, e["r"])
e2 = new()
S.fill(e2, rows[:8], bench, "코스피")
check("아직 안 끝난 마지막 날은 결과로 쓰지 않음", e2["r"] == {}, e2["r"])
before = json.loads(json.dumps(e))
S.fill(e, [[d, p * 2, v] for d, p, v in rows], bench, "코스피")
check("이미 채운 결과는 다시 쓰지 않음", e == before)
check("앞 줄 고치기 거절", not S.kept([before], [dict(before, label="ㄴ")]))
check("앞 줄 지우기 거절", not S.kept([before], []))
check("뒤에 더하기는 통과", S.kept([before], [before, new()]))
s = S.summary([before])["techins"]["ㄱ"]
check("10건 미만은 참고용", s["5"]["n"] == 1 and s["5"]["small"])
w = {"updated": "2026-12-22T10:00:00+09:00", "items": [{"id": "000001", "type": "kr", "name": "가", "status": "current", "trend": {"tech": {"stance": {"label": "ㄱ"}}}}]}
check("스탠스가 그대로면 다시 적지 않음", S.new_calls([before], {}, {}, w) == [])
check("새 판정에는 그때 까닭도 적음", S.new_calls([], {}, {}, {**w, "items": [{**w["items"][0], "trend": {"tech": {"stance": {"label": "ㄱ", "line": "까닭"}, "invalid": {"line": "기준"}}}}]})[0]["note"] == "까닭 / 기준")
check("적은 까닭은 고치지 못함", not S.kept([dict(before, note="a")], [dict(before, note="b")]) and not S.kept([before], [dict(before, note="b")]))
u = lambda mk, at: S.due({"mk": mk, "at": at, "r": {}})  # noqa: E731
check("결과 예상일: 국내 휴장일(성탄절·연말·새해)을 건너뜀", u("kr", "2026-12-22T16:00:00+09:00")["5"] == "2026-12-30" and u("kr", "2026-12-28T16:00:00+09:00")["5"] == "2027-01-06", u("kr", "2026-12-28T16:00:00+09:00"))
check("결과 예상일: 코인은 쉬는 날이 없음", u("coin", "2026-12-22T10:00:00+09:00")["5"] == "2026-12-26", u("coin", "2026-12-22T10:00:00+09:00"))
check("결과 예상일: 이미 나온 칸은 빼고 실제 출발일부터", "5" not in S.due(e) and set(S.due(e)) == {"20", "60"})

# ---- 🔔 알림
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)  # 한국 19시


def item(**k):
    return {"id": "000001", "name": "가<b>", "type": "kr", "status": "current", "date": "2026-12-22", "cfg": {"adm": True}, "disc": [], "moves": [], **k}


D = lambda d, **k: {"d": d, "t": "주요사항보고서", "u": f"https://dart.fss.or.kr/{d}", **k}  # noqa: E731
ev = lambda *its, ag=(): L.events({"items": list(its)}, {"items": list(ag)}, NOW)  # noqa: E731
check("중요 공시만", [k for k, _ in ev(item(disc=[D("2026-12-22", key=True), D("2026-12-21")]))] == ["disc:https://dart.fss.or.kr/2026-12-22"])
check("고위험 정정은 표시를 달리함", "고위험 정정" in ev(item(disc=[D("2026-12-22", am={"grade": "high"})]))[0][1])
check("오래된 공시는 보내지 않음", ev(item(disc=[D("2026-12-10", key=True)])) == [])
check("다른 사람 종목은 보내지 않음", ev(item(cfg={}, disc=[D("2026-12-22", key=True)])) == [])
check("태그 글자를 풀어서 보냄", "가&lt;b&gt;" in ev(item(disc=[D("2026-12-22", key=True)]))[0][1])
m = ev(item(moves=[{"d": "2026-12-22", "r": -12.3, "why": ["거래량 3배"]}, {"d": "2026-12-01", "r": 9, "why": []}]))
check("그날 큰 변동만, 이유를 모르면 미확인", len(m) == 1 and "원인 미확인" in m[0][1], m)
g = ev(item(), ag=[{"id": "000001", "name": "가", "d": "2026-12-23", "prec": "day", "guess": True, "t": "실적"}, {"id": "999999", "name": "나", "d": "2026-12-23", "prec": "day", "guess": False, "t": "x"}])
check("내일 일정: 내 종목만, 예상 표시", len(g) == 1 and "(예상)" in g[0][1] and "나" not in g[0][1].split("\n", 1)[1], g)
check("달만 아는 일정은 내일 일정으로 보내지 않음", ev(item(), ag=[{"id": "000001", "name": "가", "d": "2026-12-23", "prec": "month", "guess": True, "t": "실적"}]) == [])
texts = "\n".join(t for _, t in m + g)
check("권유·보유 표현 없음", not B.DIRECT.search(texts) and "보유" not in texts)

tmp = pathlib.Path(tempfile.mkdtemp())
L.D, L.OUT = tmp, tmp / "alerts.json"
box, okay = [], [True]
L.send = lambda tok, chat, text, quiet: (box.append(text), okay[0])[1]
today = datetime.now(timezone.utc).astimezone(L.KST).date().isoformat()
put = lambda *ds: (tmp / "watch.json").write_text(json.dumps({"items": [item(date=today, disc=[D(today, key=True, n=n) | {"u": f"https://dart.fss.or.kr/{n}"} for n in ds])]}))  # noqa: E731
L.os.environ.pop("TG_TOKEN", None)
put(1)
sys.argv = ["alert.py"]
check("열쇠가 없으면 아무것도 안 함", L.main() == 0 and not box and not L.OUT.exists())
L.os.environ.update(TG_TOKEN="x", TG_CHAT="1")
L.main()
check("처음에는 인사만, 이미 나온 것은 안 보냄", len(box) == 1 and "시작" in box[0], box)
put(1, 2)
okay[0] = False
L.main()
okay[0] = True
L.main()
check("못 보낸 것은 다음에 다시 보냄", len(box) == 3 and box[1] == box[2], box)
L.main()
check("한 번 보낸 것은 다시 안 보냄", len(box) == 3)
check("기록에 열쇠가 남지 않음", "TG" not in L.OUT.read_text() and '"x"' not in L.OUT.read_text())

# ---- 저장까지 한 번 돌려 봄(2026-12-29: 안쪽 변수가 due 함수를 가려 저장에서 멈추던 일), 트리거가 켜진 날 적기
out0, d0 = S.OUT, S.D
S.D, S.OUT = tmp, tmp / "score.json"
on = {"items": {"kr:1": {"state": "on", "since": "2026-12-29T18:00:00+09:00", "name": "견본", "mk": "kr", "label": "매수 검토해 볼 만함", "say": "까닭"}, "kr:2": {"state": "two", "name": "둘", "mk": "kr", "label": "한 묶음 더 필요"}}}
(tmp / "trigger.json").write_text(json.dumps(on))
sys.argv = ["scoreboard.py", "--offline"]
check("score.json 저장", S.main() == 0 and S.main() == 0)
sj = json.loads(S.OUT.read_text())
tc = [c for c in sj["calls"] if c["cat"] == "trigger"]
check("켜진 종목만 한 번 적고 예상일을 붙임", len(tc) == 1 and tc[0]["note"] == "까닭" and "5" in sj["due"][tc[0]["id"]], tc)
on["items"]["kr:1"]["since"] = "2027-01-20T18:00:00+09:00"
check("다시 켜지면 새 줄", len(S.new_calls(sj["calls"], {}, {}, {}, on)) == 1)
S.OUT, S.D = out0, d0

# ---- 이름이 겹치는 회사
it = {"id": "340570", "name": "티앤엘"}
check("금호티앤엘 사고 기사 거름", W.namesake(it, "여수 금호티앤엘에서 1명 사망·1명 부상 중대재해 발생"))
check("금호석유화학 후원 기사 거름", W.namesake(it, "금호석유화학, 장애인 자립 지원 19년"))
check("요약에만 금호티앤엘이 있어도 거름", W.namesake(it, "안전관리 도마", "자회사 금호티앤엘에서"))
check("티앤엘 기사는 남김", not W.namesake(it, "티앤엘, 794만주 무상증자 결정"))
check("두 회사가 함께 나오면 남김", not W.namesake(it, "티앤엘, 금호티앤엘과 무관하다고 밝혀"))
check("다른 종목에는 손대지 않음", not W.namesake({"id": "011780", "name": "금호석유화학"}, "금호석유화학 실적"))

print("모두 통과" if not fails else f"실패 {len(fails)}: {fails}")
sys.exit(1 if fails else 0)
