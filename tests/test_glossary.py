"""용어사전 병합 검사 회귀 테스트: 권유 표현·중복 id·필수 항목.   python3 tests/test_glossary.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_glossary import advice_hits  # noqa: E402

BAD = """지금 사세요|빨리 파세요|담으세요|조금씩 담으십시오|매수 하세요|매도하시기 바랍니다|손절하세요|보유하세요
비중을 늘리세요|비중을 조금 줄이세요|비중 확대하세요|비중을 낮추십시오|나눠 담으세요|나눠서 사세요
이럴 때는 사는 것이 좋습니다|매수하는 게 유리합니다|비중을 줄이는 편이 안전합니다
지금 사야 합니다|매도해야 합니다|비중을 늘려야 합니다|사지 마세요|매수하지 않는 것이 좋습니다
지금이 살 때입니다|매수 기회로 봅니다|매수 추천|강력 매수|추격 매수|목표가 10만 원|목표 주가는 5만 원|적정 주가는 3만 원""".replace("\n", "|").split("|")
GOOD = """단기 매수 우위 흐름|과매수|과매도|매수세가 강해요|매도 물량이 늘어나는 구간|기관이 채권 비중을 늘리면 금리가 내려요
회사가 현금을 지급합니다|중앙은행이 채권을 사는 것이 QE입니다|중앙은행이 채권을 사서 돈을 풉니다|유동성을 줄여야 하는 국면
원문을 확인하세요|회사는 것이|조사하세요|파악하세요|수출 비중이 높아집니다|단독 매매 신호로 쓰지 않습니다|물가 목표는 2%입니다|주가를 이익으로 나눠 구합니다""".replace("\n", "|").split("|")

fails = [f"못 잡음: {t}" for t in BAD if not advice_hits(t)] + [f"잘못 잡음: {t} {advice_hits(t)}" for t in GOOD if advice_hits(t)]


def term(**kw):
    return {**{k: "설명" for k in ("term", "category", "summary", "how_to_read", "flow_signal", "caveat", "source_note")}, "id": "a", "category": "거시경제", **kw}


def build(terms):
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "p").mkdir()
        (d / "p" / "1.json").write_text(json.dumps({"terms": terms}, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "scripts/build_glossary.py"), "--parts-dir", str(d / "p"), "--out", str(d / "o.json")], capture_output=True, text=True)
        return r.returncode, r.stderr, (d / "o.json").exists()


for name, terms, code, word in (
    ("정상", [term(), term(id="b", term="다른 이름")], 0, ""),
    ("중복 id", [term(), term()], 1, "중복 id"),
    ("중복 용어 이름", [term(), term(id="b")], 1, "중복 용어"),
    ("없는 분류", [term(category="기타")], 1, "분류 목록에 없는"),
    ("빈 필수 항목", [term(caveat=" ")], 1, "'caveat' 누락"),
    ("id 없음", [term(id=None)], 1, "'id' 누락"),
    ("객체가 아닌 항목", ["글자"], 1, "객체가 아닙니다"),
    ("권유 표현", [term(summary="지금 사세요")], 1, "중립성 위반"),
):
    c, err, made = build(terms)
    if c != code or word not in err or made != (code == 0):
        fails.append(f"{name}: 종료 코드 {c}, {err.strip()}")

if fails:
    print("\n".join(fails))
    sys.exit(1)
print(f"용어사전 검사 테스트 통과 (권유 {len(BAD)}개 잡음, 일반 설명 {len(GOOD)}개 통과)")
