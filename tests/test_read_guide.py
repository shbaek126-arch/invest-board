"""표 정렬·읽는 법(docs/data/read_guide.json) 회귀 테스트 (2026-12-23 사용자 요청)
- 모든 머리글 있는 표는 srt(정렬)나 nst(정렬할 뜻 없음)를 달아요.
- 종목 발굴 조건마다 '읽는 법'이 있고, 글에 사고팔라는 말투가 없어요.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
from boardcheck import DIRECT  # noqa: E402

html = (ROOT / "docs/index.html").read_text(encoding="utf-8")
G = json.loads((ROOT / "docs/data/read_guide.json").read_text(encoding="utf-8"))

# 1) 새 표를 만들 때 정렬 여부를 빠뜨리지 않기
tables = re.findall(r"<table([^>]*)>\s*<thead", html)
bad = [t for t in tables if not re.search(r'class="[^"]*\b(?:srt|nst)\b', t)]
assert len(tables) > 50 and not bad, f"srt/nst 표시가 없는 표: {bad}"

# 2) 발굴 조건(rules.py)마다 읽는 법
src = "".join((ROOT / f"collector/screener/{f}.py").read_text(encoding="utf-8") for f in ("rules", "kr", "us"))
keys = set(re.findall(r'\badd\(\d, "(\w+)"', src)) | {"ar_turn", "inv_turn"}
missing = sorted(keys - set(G["checks"]))
assert len(keys) > 35 and not missing, f"읽는 법이 없는 조건: {missing}"

# 3) 발굴·투자검토 표의 칸마다 읽는 법 (회사 이름 칸 제외)
def find(label, cat):
    return next((c for c in G["cols"] if cat in c.get("cat", [cat]) and re.search(c["re"], label)), None)


for cat, labels in {"discover": ["시가총액", "매출 성장", "영업이익률", "ROE", "PER", "정량 점수", "정성 점수", "우대", "못 넘은 조건"],
                    "review": ["표시", "매출", "1년 성장", "3년 성장", "영업이익률", "1년 주가", "점수"]}.items():
    for x in labels:
        assert find(x, cat), f"{cat} '{x}' 칸의 읽는 법이 없어요"
assert find("PER", "discover")["t"] == "PER" and "좋다" in find("PER", "discover")["lo"]

# 4) 글: 꼭 있는 칸, 권유 말투 없음
texts = [(c["t"], c.get(k, "")) for c in G["cols"] for k in ("what", "hi", "lo", "use", "care")] + list(G["checks"].items()) + [("score", G["score"])]
for c in G["cols"]:
    assert c.get("what") and c.get("care") and c.get("use"), f"{c['t']}: 무엇·참고하는 법·조심할 점이 있어야 해요"
direct = [(k, DIRECT.search(t)[0]) for k, t in texts if DIRECT.search(t)]
assert not direct, f"권유 말투: {direct}"
fn = html[html.index("function dsRead("):html.index("function dsDetail(")]
assert not DIRECT.search(fn), DIRECT.search(fn)
print(f"읽는 법 테스트 통과 (표 {len(tables)}개, 칸 설명 {len(G['cols'])}개, 조건 {len(keys)}개)")
