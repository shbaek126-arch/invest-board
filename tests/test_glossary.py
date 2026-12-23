"""용어사전 병합 검사 회귀 테스트: 권유 표현·중복 id·필수 항목·구간 기준·연결망·본문 링크.   python3 tests/test_glossary.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_glossary import advice_hits, build_inline_refs  # noqa: E402

BAD = """지금 사세요|빨리 파세요|담으세요|조금씩 담으십시오|매수 하세요|매도하시기 바랍니다|손절하세요|보유하세요
비중을 늘리세요|비중을 조금 줄이세요|비중 확대하세요|비중을 낮추십시오|나눠 담으세요|나눠서 사세요
이럴 때는 사는 것이 좋습니다|매수하는 게 유리합니다|비중을 줄이는 편이 안전합니다
지금 사야 합니다|매도해야 합니다|비중을 늘려야 합니다|사지 마세요|매수하지 않는 것이 좋습니다
지금이 살 때입니다|매수 기회로 봅니다|매수 추천|강력 매수|추격 매수|목표가 10만 원|목표 주가는 5만 원|적정 주가는 3만 원
분할 매수로 접근하는 전략이 유효합니다|비중 확대가 바람직합니다|지금이 저점이라 담아 두면 좋습니다|매수 관점에서 접근|사 두는 편이 낫습니다
매수를 고려할 만합니다|손절이 필요합니다|관심을 가질 만한 구간입니다|비중 축소가 필요합니다|매도로 대응|"사세요|(파세요)""".replace("\n", "|").split("|")
GOOD = """단기 매수 우위 흐름|과매수|과매도|매수세가 강해요|매도 물량이 늘어나는 구간|기관이 채권 비중을 늘리면 금리가 내려요
회사가 현금을 지급합니다|중앙은행이 채권을 사는 것이 QE입니다|중앙은행이 채권을 사서 돈을 풉니다|유동성을 줄여야 하는 국면
원문을 확인하세요|회사는 것이|조사하세요|파악하세요|수출 비중이 높아집니다|단독 매매 신호로 쓰지 않습니다|물가 목표는 2%입니다|주가를 이익으로 나눠 구합니다
위험자산 비중 확대가 나타나는 국면|매수와 매도가 만나는 호가|자금이 필요합니다|원문을 모아 두면 견주기 좋습니다|회사가 자사주를 사 두는 제도|감사세요|돌파세요|조사십시오""".replace("\n", "|").split("|")

fails = [f"못 잡음: {t}" for t in BAD if not advice_hits(t)] + [f"잘못 잡음: {t} {advice_hits(t)}" for t in GOOD if advice_hits(t)]


if advice_hits("목표주가는 추정입니다", True) or not advice_hits("목표주가를 보고 매수하세요", True):
    fails.append("allow_term_mention: 낱말 설명은 통과하고 권하는 말은 막아야 해요")

EDGE = {"target_id": "b", "relation": "동행", "note": "설명"}
BAND = {"label": "높음", "range_text": "70 이상", "basis_note": "1978년에 나온 관행 기준", "typical_reading": "설명"}
EX = {"case": "값 10", "level": "낮은 편", "read": "설명"}
CROSS = {"with_indicator": "나 용어", "aligned_meaning": "설명", "diverging_meaning": "설명"}


def trans(direction="확대"):
    return [{"trigger": "설명", "impacts": [{"target": "나 용어", "direction": direction, "mechanism": "설명"}]}]


def term(**kw):
    base = {k: "설명" for k in ("summary", "how_to_read", "baseline", "usage_context", "flow_signal", "caveat", "source_note")}
    return {**base, "id": "a", "term": "가 용어", "category": "분류", "scope": "general", "allow_term_mention": False, "aliases": ["가나"],
            "examples": [EX], "regime_bands": [], "transmission": trans(), "cross_checks": [CROSS], "network_edges": [EDGE],
            "co_watch": [{"name": "자료", "why": "설명", "query": "말"}], "related": ["b"], "tags": ["꼬리표"], **kw}


def other(**kw):
    return term(**{"id": "b", "term": "나 용어", "aliases": ["나다"], "network_edges": [{**EDGE, "target_id": "a"}], "related": ["a"], **kw})


def build(terms, strict=False, cats=("분류",)):
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "p").mkdir()
        (d / "p" / "1.json").write_text(json.dumps({"categories": list(cats), "terms": terms}, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "scripts/build_glossary.py"), "--parts-dir", str(d / "p"), "--out", str(d / "o.json")]
                           + (["--strict"] if strict else []), capture_output=True, text=True)
        return r.returncode, r.stderr, (d / "o.json").exists()


ISLAND = term(id="c", term="다 용어", aliases=["다라"], network_edges=[{**EDGE, "target_id": "d"}], related=["d"])
ISLAND2 = term(id="d", term="라 용어", aliases=["라마"], network_edges=[{**EDGE, "target_id": "c"}], related=["c"])
for name, terms, code, word in (
    ("정상", [term(), other()], 0, ""),
    ("중복 id", [term(), other(id="a")], 1, "중복 id"),
    ("중복 용어 이름", [term(), other(term="가 용어")], 1, "중복 용어"),
    ("없는 분류", [term(category="기타"), other()], 1, "분류 목록에 없는"),
    ("빈 필수 항목", [term(caveat=" "), other()], 1, "'caveat' 누락"),
    ("id 없음", [term(id=None), other()], 1, "'id' 누락"),
    ("객체가 아닌 항목", ["글자"], 1, "객체가 아닙니다"),
    ("권유 표현", [term(summary="지금 사세요"), other()], 1, "중립성 위반"),
    ("새 칸 속 권유 표현", [term(network_edges=[{**EDGE, "note": "비중을 줄이세요"}]), other()], 1, "중립성 위반"),
    ("다른 단정하는 말", [term(summary="오를 수밖에 없다"), other()], 1, "단정하는 말"),
    ("단정하는 말", [term(summary="이러면 반드시 오른다"), other()], 1, "단정하는 말"),
    ("없는 scope", [term(scope="x"), other()], 1, "scope"),
    ("구간에 기준 설명 없음", [term(regime_bands=[{**BAND, "basis_note": ""}]), other()], 1, "'basis_note' 누락"),
    ("구간 기준 설명이 너무 짧음", [term(regime_bands=[{**BAND, "basis_note": "관 행 기 준 으 로 씀"}]), other()], 1, "너무 짧아요"),
    ("구간 기준 있음", [term(regime_bands=[BAND]), other()], 0, ""),
    ("예시 없음", [term(examples=[]), other()], 1, "'examples' 가 비어"),
    ("예시 꼬리표 없음", [term(examples=[{**EX, "level": ""}]), other()], 1, "examples[0] 'level' 누락"),
    ("예시 꼬리표가 너무 김", [term(examples=[{**EX, "level": "아주 많이 낮은 편에 드는 상태"}]), other()], 1, "너무 길어요"),
    ("예시가 너무 많음", [term(examples=[EX] * 4), other()], 1, "3개까지"),
    ("높낮이 꼬리표인데 기준 없음", [term(baseline=None), other()], 1, "'baseline' 누락"),
    ("빈 기준", [term(baseline=" "), other()], 1, "baseline 은 비워"),
    ("기준 속 권유 표현", [term(baseline="지금 사세요"), other()], 1, "중립성 위반"),
    ("예시 속 권유 표현", [term(examples=[{**EX, "read": "지금 사세요"}]), other()], 1, "중립성 위반"),
    ("모르는 방향", [term(transmission=trans("오름")), other()], 1, "direction '오름'"),
    ("모르는 관계", [term(network_edges=[{**EDGE, "relation": "친구"}]), other()], 1, "relation '친구'"),
    ("깨진 연결", [term(network_edges=[{**EDGE, "target_id": "zz"}]), other()], 1, "깨진 참조 'zz'"),
    ("깨진 참고 용어", [term(related=["zz"]), other()], 1, "related 깨진 참조 'zz'"),
    ("이름으로 가리킨 연결", [term(network_edges=[{"target_term": "나 용어", "relation": "선행", "note": "설명"}]), other()], 0, ""),
    ("없는 이름으로 가리킨 연결", [term(network_edges=[{"target_term": "없는 용어", "relation": "선행", "note": "설명"}]), other()], 1, "이름이 같은 용어가 없어요"),
):
    c, err, made = build(terms)
    if c != code or word not in err or made != (code == 0):
        fails.append(f"{name}: 종료 코드 {c}, {err.strip()}")

# 경고: 그냥 돌리면 만들되 알려 주고, 게이트(--strict)에서는 멈춰요
for name, terms, word in (
    ("구간은 둘인데 예시가 하나", [term(regime_bands=[BAND, BAND]), other()], "예시도 둘 이상"),
    ("엇갈릴 때의 뜻 없음", [term(cross_checks=[{**CROSS, "diverging_meaning": ""}]), other()], "diverging_meaning"),
    ("구간 없는 숫자 문턱", [term(how_to_read="70 이상이면 높은 편"), other()], "숫자 문턱"),
    *((f"구간 없는 숫자 문턱: {s}", [term(how_to_read=s), other()], "숫자 문턱") for s in ("20을 넘으면 높은 편", "50보다 높으면 확장", "1배보다 낮으면 부족", "3% 오르면 부담", "100 선을 내리면 약한 편")),
    ("끊긴 그래프", [term(), other(), ISLAND, ISLAND2], "그래프가 끊겨"),
    ("앞뒤가 뒤집힌 선행", [term(network_edges=[{**EDGE, "relation": "선행"}]), other(network_edges=[{**EDGE, "target_id": "a", "relation": "선행"}])], "맞지 않아요"),
    ("한쪽은 동행, 한쪽은 후행", [term(), other(network_edges=[{**EDGE, "target_id": "a", "relation": "후행"}])], "맞지 않아요"),
):
    c, err, made = build(terms)
    if c != 0 or word not in err or not made:
        fails.append(f"{name}: 경고가 나와야 해요. 종료 코드 {c}, {err.strip()}")
    if build(terms, strict=True)[0] != 1:
        fails.append(f"{name}: --strict 에서 멈춰야 해요")

# 같은 순서를 다른 말로 적은 것(파급 ↔ 후행)과 서로 파급은 경고하지 않아요
for back in ("후행", "전이·파급"):
    if build([term(network_edges=[{**EDGE, "relation": "전이·파급"}]), other(network_edges=[{**EDGE, "target_id": "a", "relation": back}])], strict=True)[0] != 0:
        fails.append(f"파급 ↔ {back}: 경고하지 않아야 해요")

# --check: 원본만 고치고 다시 만들지 않으면 실패하고, 파일을 대신 고치지 않아요
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    (d / "p").mkdir()
    cmd = [sys.executable, str(ROOT / "scripts/build_glossary.py"), "--parts-dir", str(d / "p"), "--out", str(d / "o.json")]
    run = lambda *a: subprocess.run([*cmd, *a], capture_output=True, text=True).returncode  # noqa: E731
    put = lambda s: (d / "p" / "1.json").write_text(json.dumps({"categories": ["분류"], "terms": [term(summary=s), other()]}, ensure_ascii=False), encoding="utf-8")  # noqa: E731
    put("처음")
    steps = [run("--check"), run(), run("--check")]
    put("고침")
    before = (d / "o.json").read_bytes()
    steps.append(run("--check"))
    if steps != [1, 0, 0, 1] or before != (d / "o.json").read_bytes():
        fails.append(f"--check: {steps}")

# 본문 링크: 조사는 떼고, 다른 낱말의 일부·자기 자신·한 글자·임자가 둘인 이름은 잇지 않아요
x = term(summary="가나가 오르면 나다는 내려요. 나다르크와 빅나다는 달라요. 둘말과 다 는 빼요.", aliases=["가나", "둘말"])
y = other(aliases=["나다", "둘말", "다"])
build_inline_refs([x, y])
got = [(r["text"], r["id"], x["summary"][r["start"]:r["end"]]) for r in x["inline_refs"].get("summary", [])]
if got != [("나다", "b", "나다")]:
    fails.append(f"본문 링크: {got}")

# 실제 자료: 사이트용 복사본이 원본과 같고, 본문 링크의 자리가 글과 맞는지
site = json.loads((ROOT / "docs/data/glossary.json").read_text(encoding="utf-8"))
if site != json.loads((ROOT / "data/glossary.json").read_text(encoding="utf-8")):
    fails.append("docs/data/glossary.json 과 data/glossary.json 이 달라요")
for t in site["terms"]:
    for addr, refs in t["inline_refs"].items():
        node = t
        for k in addr.split("."):
            node = node[int(k)] if k.isdigit() else node[k]
        raw = node.encode("utf-16-le")
        for r in refs:
            if raw[r["start"] * 2:r["end"] * 2].decode("utf-16-le") != r["text"] or r["id"] == t["id"]:
                fails.append(f"본문 링크 자리 어긋남: {t['id']} {addr} {r}")

if fails:
    print("\n".join(fails))
    sys.exit(1)
print(f"용어사전 검사 테스트 통과 (권유 {len(BAD)}개 잡음, 일반 설명 {len(GOOD)}개 통과)")
