"""투자검토 카드 ↔ 분기 실적 대조 회귀 테스트 (2026-12-22). 네트워크 없음."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "collector"))
import cardcheck as K  # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


def prof(q, y=2000.0, **k):
    return {"mk": "kr", "code": "000001", "fin_q": q, "fin_y": [["2025.12", y, 10.0]],
            "src": {"q": {"rcp": "20261109000334", "d": "2026-11-09"}}, **k}


Q = [["2025.09", 256.0, -114.0], ["2025.12", 239.0, -295.0], ["2026.03", 595.0, 77.0], ["2026.06", 732.0, 162.0], ["2026.09", 1436.0, 361.0]]
f = K.facts(prof(Q, 924.0))
check("최근 분기·누적", (f["q_name"], f["ytd_rev"], f["ytd_op"]) == ("2026년 3분기", 2763.0, 600.0), f)
check("지난해 같은 기간은 연간에서 4분기를 빼서 셈", f["ytd_yoy"] == round((2763 / 685 - 1) * 100, 1), f["ytd_yoy"])
check("출처 4칸", all(f[k] for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))
card = {"now": "2025년 매출 924억 원", "buy_if": [{"t": "분기 영업흑자 전환", "met": False, "note": "아직 적자"}], "quit_if": []}
c = K.conflicts(card, f)
check("파두 사례: 흑자인데 '아직 적자'를 찾음", [x["at"] for x in c] == ["now", "buy_if"], c)
card = {"now": "2026년 3분기 매출 1,436억 원", "buy_if": [{"t": "분기 영업흑자 전환", "met": True, "note": "2026년 1~3분기 모두 흑자"}], "quit_if": []}
check("최근 분기를 적은 카드는 통과", K.conflicts(card, f) == [])
check("옛 분기만 적으면 통과시키지 않음", not K.cites("2026년 2분기 매출", f) and not K.cites("2025년 3분기", f))
g = K.facts(prof([["2026.03", 400.0, 60.0], ["2026.06", 250.0, 47.0], ["2026.09", 180.0, 11.0]]))
j = K.judge("영업이익률이 8% 아래로 돌아감", g)
check("한 분기만 나빠진 것과 누적을 나눔", j == {"q": True, "ytd": False}, j)
check("견줄 지난해 분기가 없으면 증가율은 미확인", g["rev_yoy"] is None and g["ytd_yoy"] is None)
h = K.facts(prof([["2026.03", 400.0, 60.0], ["2026.09", 180.0, 11.0]]))
check("분기가 빠지면 누적을 만들지 않음", h["ytd_rev"] is None and h["ytd_op"] is None)
check("분기 실적이 없으면 추정하지 않음", K.facts(prof([])) is None)
check("숫자로 셈할 수 없는 조건은 건드리지 않음", K.rule("임상 실패·중단 발표") is None and K.rule("뉴트론 로켓 첫 발사 성공") is None)
for t, k in (("매출 증가율 +30% 이상이 한 해 더 이어짐", "yoy"), ("수주가 줄며 매출 증가율이 10% 아래로", "yoy"), ("영업이익률이 다시 3% 이상으로 회복", "opm"), ("영업적자로 돌아섬", "op")):
    check(f"조건 읽기: {t}", K.rule(t)[0] == k)
if fails:
    print("\n실패:", fails)
    sys.exit(1)
print("\n모두 통과")
