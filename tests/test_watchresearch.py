"""딥리서치를 다시 정리할 종목 고르기 회귀 테스트: 정리한 날과 같은 날 나온 공시를 놓치지 않는지
   python3 tests/test_watchresearch.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collector"))
import watchresearch as w  # noqa: E402

DART = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="


def item(d, no="20261221000337", **k):
    return {"disc": [{"d": d, "t": "주요사항보고서(전환사채권발행결정)", "u": DART + no, "key": 1, "lv": -1, **k}]}


def res(*nos, **k):
    return {"t": "2026-12-21T06:10:00+09:00", "sources": [{"id": f"s{i}", "url": DART + n} for i, n in enumerate(nos)], **k}


def test_key_disc():
    assert w.key_disc_since(item("2026-12-21"), res())  # 알지노믹스 2026-12-21: 아침 정리 뒤 같은 날 나온 공시
    assert not w.key_disc_since(item("2026-12-21"), res("20261221000337"))  # 이미 반영했으면 다시 안 고름
    assert w.key_disc_since(item("2026-12-21"), res("20261221000001"))  # 같은 날 다른 서류만 반영
    assert w.key_disc_since(item("2026-12-22"), res())
    assert not w.key_disc_since(item("2026-12-20"), res())  # 지난 공시로는 다시 안 고름
    assert not w.key_disc_since(item("2026-12-21", key=0, lv=0), res())  # 중요하지 않은 공시
    assert not w.key_disc_since(item("2026-12-21", u=""), res())  # 주소가 없으면 반영 여부를 견줄 수 없음
    assert not w.key_disc_since({"disc": None}, res())


def test_us_url():
    u = "https://www.sec.gov/Archives/edgar/data/1/a.xml"
    assert w.key_disc_since(item("2026-12-21", u=u), res())
    assert not w.key_disc_since(item("2026-12-21", u=u), {"t": "2026-12-21T06:10", "sources": [{"url": u}]})


def test_open_queue():
    q = [{"topic": "가", "resolved": False, "watch_for": ["전환사채"], "watch_since": "2026-12-21"}]
    hits = lambda d, x: w.open_queue(item(d), x)[0]["new_filings"]  # noqa: E731
    assert hits("2026-12-21", res(model_disagreements=q))
    assert not hits("2026-12-21", res("20261221000337", model_disagreements=q))
    assert hits("2026-12-22", res(model_disagreements=q))
    assert not hits("2026-12-20", res(model_disagreements=q))
    q[0]["watch_since"] = "2026-11-16"  # 정리한 날이 아니라 이미 본 서류의 날짜로 적은 줄 (이수스페셜티케미컬)
    assert not hits("2026-11-16", res(model_disagreements=q))
    assert hits("2026-11-17", res(model_disagreements=q))


for f in (test_key_disc, test_us_url, test_open_queue):
    f()
    print("ok", f.__name__)
