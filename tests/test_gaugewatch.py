"""📡 보이토스가 추적하는 지표(collector/gaugewatch.py)와 '무엇을 볼지 없는 말' 검사. 실행: python3 tests/test_gaugewatch.py"""
import json
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import alert  # noqa: E402
import boardcheck  # noqa: E402
import briefing  # noqa: E402
import checks  # noqa: E402
import factbase  # noqa: E402
import gaugewatch as G  # noqa: E402
import indicators as I  # noqa: E402

KST = timezone(timedelta(hours=9))
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=KST)
SP = {s["id"]: s for s in I.SPECS}


def days(vals):
    a = date(2026, 12, 1) - timedelta(days=len(vals) - 1)
    return [((a + timedelta(days=i)).isoformat(), v) for i, v in enumerate(vals)]


def card(i, ser):
    return {"id": i, "mkt": SP[i]["mkt"], "unit": SP[i]["unit"], "vtxt": I.fmt(SP[i]["unit"], ser[-1][1]), "as_of_timestamp": "x", "max_age_hours": 1, "source_tier": "t", "source_url": "https://e"}


def run(i, ser, prev=None, now=T0):
    return G.measure([card(i, ser)], {i: ser}, prev, now)


def one(w, key):
    return next(x for x in w["items"] if x["key"] == key)


def test_table():
    """선은 투자지표의 구간과 같아야 하고, 줄마다 넘으면·판단이 있고, 사고팔라는 말이 없어야 해요"""
    assert len({(w[0], w[1]) for w in G.W}) == len(G.W)
    for i, kind, how, side, line, near, name, ltxt, then, judge in G.W:
        sp = SP[i]
        assert (how == "ma") == bool(sp.get("ma")), i
        if sp["zones"]:
            assert line in [z[0] for z in sp["zones"]], (i, line)
        else:
            assert how == "pos", i
        assert near > 0 and len(then) > 15 and len(judge) > 15 and "(" not in name + ltxt, i
        for t in (then, judge):
            assert not boardcheck.DIRECT.search(t) and not factbase.vague(t), t
    for m, _ in I.MKTS:
        assert {w[1] for w in G.W if SP[w[0]]["mkt"] == m} == {"hot", "bad"}, m


def test_cross_and_back():
    ser = days([18.0] * 30)
    w = run("vix", ser)
    x = one(w, "vix:bad")
    assert x["state"] == "가까움" and not x["over"] and x["gap_txt"] == "2.0" and w["log"] == []
    # 넘으면 기록 한 줄, 다시 재도 늘지 않음
    ser += [("2026-12-02", 21.0)]
    w2 = run("vix", ser, w, T0 + timedelta(days=1))
    assert one(w2, "vix:bad")["since"] == "2026-12-02" and [(r["to"], r["d"]) for r in w2["log"]] == [("넘음", "2026-12-02")]
    assert run("vix", ser, w2, T0 + timedelta(days=1, hours=2))["log"] == w2["log"]
    # 선 바로 아래로 살짝 내려온 것은 되돌아온 것으로 적지 않음
    ser += [("2026-12-03", 19.8)]
    w3 = run("vix", ser, w2, T0 + timedelta(days=2))
    assert w3["log"] == w2["log"] and one(w3, "vix:bad")["over"]
    ser += [("2026-12-04", 17.0)]
    w4 = run("vix", ser, w3, T0 + timedelta(days=3))
    assert w4["log"][:1] == w2["log"] and w4["log"][1]["to"] == "돌아옴"


def test_first_run_and_missing():
    """처음 켤 때 이미 넘어 있던 것은 기록에 넣지 않고, 못 받은 값은 지난 값으로 메우지 않아요"""
    w = run("vix", days([25.0] * 30))
    assert one(w, "vix:bad")["over"] and w["log"] == []
    m = G.measure([{"id": "vix", "mkt": "us", "missing": True}], {"vix": days([25.0] * 30)}, w, T0 + timedelta(hours=2))
    x = one(m, "vix:bad")
    assert x["state"] == "확인 못 함" and x["status"] == "PENDING_SOURCE" and x["resolved"] is False and "now" not in x and x["over"] is True
    back = run("vix", days([25.0] * 30), m, T0 + timedelta(hours=4))
    assert back["log"] == []


def test_average_line():
    x = one(run("kospi", days([100.0] * 250 + [120.0])), "kospi:hot")
    assert x["over"] and x["now"].startswith("200일 평균보다 19.") and x["now"].endswith("위")


def test_text_names_everything():
    """종합 글에는 볼 지표의 이름과 선이 있고, 어디에서 보고하는지로 끝나요"""
    cards = [card(i, days([100.0] * 250)) for i in ("kospi", "kosdaq", "sox")]
    w = G.measure(cards, {c["id"]: days([100.0] * 250) for c in cards}, None, T0)
    for lv in ("우호적", "경계", "엇갈림"):
        t = G.text(lv, 5, 2, [x for x in w["items"] if x["mkt"] == "kr"])
        assert "코스피가 200일 평균보다 15% 위" in t and "코스닥이" in t and "확인 보고에 적어요." in t and "살펴봐야" not in t, t
        assert not factbase.vague(t) and not boardcheck.DIRECT.search(t)
    assert G.end("5.03%") == "5.03%예요" and G.end("16") == "16이에요" and G.end("7.37조원 순매도") == "7.37조원 순매도예요"


def test_goes_to_report_and_alert():
    row = {"t": datetime.now(KST).isoformat(timespec="seconds"), "d": "2026-12-24", "key": "vix:bad", "id": "vix", "mkt": "us", "kind": "bad", "name": "VIX 공포지수", "line_txt": "20 이상", "to": "넘음", "now": "21.0"}
    old, checks.D = checks.D, Path(tempfile.mkdtemp())
    try:
        (checks.D / "indicators.json").write_text(json.dumps({"watch": {"log": [row, {**row, "t": "2020-01-01T00:00:00+09:00"}]}}), encoding="utf-8")
        got = [x for x in checks.gather() if x["src"] == "gauge"]
    finally:
        checks.D = old
    assert len(got) == 1 and got[0]["ref"] == f"vix:bad@{row['t']}" and "20 이상" in got[0]["ask"]
    assert "gauge" in checks.RECHECK and "gauge" in checks.SRC_NAME and "src 가 gauge" in checks.HOW
    ev = alert.events({}, {}, datetime.now(timezone.utc), {"log": [row]})
    assert any(k == f"gauge:vix:bad:{row['t']}" and "선을 넘었어요" in t for k, t in ev)


def test_vague():
    bad = ["다만 과열 구간에 들어서는 지표가 나오는지 함께 살펴봐야 해요.", "당분간 시장 흐름을 지켜봐야 해요.", "변동성에 주의해야 해요."]
    good = ["VIX가 20을 넘는지 살펴봐야 해요.", "외국인이 다시 사는지 확인해야 해요.", "보이토스가 날마다 확인해 비서 노트에 적을게요.", "시장이 크게 올랐어요."]
    assert all(factbase.vague(t) for t in bad), [t for t in bad if not factbase.vague(t)]
    assert not [t for t in good if factbase.vague(t)]
    assert factbase.vague_of({"summary": "코스피가 올랐어요. " + bad[1]}) and factbase.vague_of({"stocks": [{"name": "가", "text": bad[1]}]})
    assert "무엇을 볼지 모르는 말" in briefing.SYSTEM and "watch.items" in briefing.NOTE_GUIDE


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
