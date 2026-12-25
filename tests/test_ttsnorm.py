"""음성 발음 정규화 회귀 테스트 (2026-12-18).

    python3 tests/test_ttsnorm.py      # 변환 전/후를 찍고, 틀린 게 있으면 실패
    pytest tests/test_ttsnorm.py       # pytest 로도 돌아요

- 서버 mp3 쪽(collector/ttsnorm.py speak)과 화면 쪽(docs/index.html normalizeKoreanTTS, node 가 있을 때)이
  tests/tts_cases.json 의 기대값과 똑같이 바꾸는지 봐요. 두 쪽 정규화 판(TTS_NORM_VER)도 같아야 해요.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
from ttsnorm import PAUSE_PARA, TTS_NORM_VER, pieces, speak  # noqa: E402

CASES = json.loads((ROOT / "tests" / "tts_cases.json").read_text(encoding="utf-8"))["cases"]
# 꼭 지켜야 할 것 (기대값 파일을 실수로 덮어써도 잡히게)
MUST = [("악재 0건", "영건"), ("0개 종목", "영개"), ("0원", "영원"), ("0주", "영주"), ("0일", "영일"), ("0명", "영명"),
        ("0%", "영퍼센트"), ("-3.01%", "마이너스 삼점영일퍼센트"), ("+2%", "플러스 이퍼센트"), ("-6.5%p", "마이너스 육점오퍼센트포인트"),
        ("▼5.01%", "오점영일퍼센트 하락"), ("-1.36%p로 줄었어요", "일점삼육퍼센트포인트 줄었어요"),
        ("1,337.0원이에요", "천삼백삼십칠원이에요"), ("7,699억 원", "칠천육백구십구억 원"), ("154.3%", "백오십사점삼퍼센트"), ("6.73조원 늘", "육조 칠천삼백억 원 늘")]


def _js():
    if not shutil.which("node"):
        return None
    r = subprocess.run(["node", str(ROOT / "tests" / "ttsnorm_js_check.js")], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def test_python():
    bad = [(c["in"], speak(c["in"]), c["out"]) for c in CASES if speak(c["in"]) != c["out"]]
    assert not bad, bad
    for src, want in MUST:
        assert want in speak(src), (src, speak(src))
    assert "공" not in speak("호재 2건, 악재 0건")


def test_browser_same():
    js = _js()
    if js is None:
        return
    assert js["ver"] == TTS_NORM_VER, (js["ver"], TTS_NORM_VER)
    bad = [(c["in"], o, c["out"]) for c, o in zip(CASES, js["out"]) if o != c["out"]]
    assert not bad, bad


def test_pieces():
    """쉼표마다 끊지 않고 문장마다 나누며, 서버와 화면이 같은 조각·같은 쉼을 쓴다 (2026-12-22)."""
    assert pieces("코스피는 5,173으로 내렸고, 코스닥은 올랐어요. 환율은 그대로예요.") == [
        ("코스피는 5,173으로 내렸고, 코스닥은 올랐어요.", 0.5), ("환율은 그대로예요.", 0.42)]
    long = pieces("가나다라마바사, " * 40 + "끝이에요.")
    assert len(long) > 1 and all(len(t) <= 110 for t, _ in long)
    js = _js()
    if js is None:
        return
    for c, got in zip(CASES, js["pieces"]):
        ps = [list(x) for x in pieces(speak(c["in"]))]
        want = [*ps[:-1], [ps[-1][0], PAUSE_PARA], *ps[:-1], [ps[-1][0], 0]]
        assert got == want, (c["in"], got, want)


def test_smooth():
    """쉼표 없는 끊김은 0.13초, 쉼표 쉼은 0.26초로 줄이고 말소리와 앞뒤 끝은 그대로 둔다 (2026-12-23)."""
    from array import array
    from ttsnorm import smooth
    voice, hush = array("h", [3000, -3000] * 1200), lambda ms: array("h", [0] * (24 * ms))  # 말 0.1초
    sec = lambda *g: len(smooth(sum((hush(x) + voice for x in g), array("h")).tobytes())) / 48000
    assert abs(sec(0, 230) - (0.2 + 0.13)) < 0.001
    assert abs(sec(0, 400) - (0.2 + 0.26)) < 0.001
    assert abs(sec(0, 80) - (0.2 + 0.08)) < 0.001  # 짧은 닫힘소리는 그대로
    assert abs(sec(60, 0) - (0.2 + 0.06)) < 0.001
    assert abs(len(smooth((voice + hush(400) + voice).tobytes(), True)) / 48000 - 0.52) < 0.001  # 긴 문장은 숨 쉴 틈을 더
    out = array("h", smooth((voice + hush(400) + voice).tobytes()))
    assert sum(1 for v in out if v) == 2 * len(voice)


def test_closing():
    """모든 브리핑은 끝인사로 마치고, 이미 있으면 겹치지 않는다. 화면과 서버가 같은 말을 쓴다."""
    from ttsnorm import END_LINE, closing
    assert closing(["수출이 늘었어요."]) == ["수출이 늘었어요.", END_LINE]
    assert closing(["자세한 내용은 목록에 있어요. " + END_LINE]) == ["자세한 내용은 목록에 있어요. " + END_LINE]
    assert f'BRIEF_END="{END_LINE}"' in (ROOT / "docs" / "index.html").read_text(encoding="utf-8")


if __name__ == "__main__":
    test_closing()
    test_pieces()
    test_smooth()
    js = _js()
    fails = 0
    print(f"정규화 판 {TTS_NORM_VER}  (화면 쪽: {js['ver'] if js else 'node 없음, 건너뜀'})\n")
    for i, c in enumerate(CASES):
        py = speak(c["in"])
        ok = py == c["out"] and (js is None or js["out"][i] == c["out"])
        fails += not ok
        print(f"{'✓' if ok else '✗'} {i + 1:2d}. 전: {c['in']}\n      후: {py}")
        if js and js["out"][i] != py:
            print(f"      화면: {js['out'][i]}")
        if py != c["out"]:
            print(f"      기대: {c['out']}")
    for src, want in MUST:
        if want not in speak(src):
            fails += 1
            print("✗ 꼭 지킬 것:", src, "->", speak(src))
    if js and js["ver"] != TTS_NORM_VER:
        fails += 1
        print("✗ 정규화 판이 다름", js["ver"], TTS_NORM_VER)
    print(f"\n{len(CASES)}개 중 {len(CASES) - sum(1 for c in CASES if speak(c['in']) != c['out'])}개 맞음" + (" — 모두 통과" if not fails else f", 문제 {fails}개"))
    sys.exit(1 if fails else 0)
