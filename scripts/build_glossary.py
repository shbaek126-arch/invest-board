#!/usr/bin/env python3
"""분할된 경제·지표 용어 JSON을 검증하고 단일 glossary.json으로 병합."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REQUIRED_FIELDS = (
    "id",
    "term",
    "category",
    "summary",
    "how_to_read",
    "usage_context",
    "flow_signal",
    "caveat",
    "source_note",
)
LIST_FIELDS = ("aliases", "examples", "regime_bands", "transmission", "cross_checks", "network_edges", "co_watch", "related", "tags")
MAY_BE_EMPTY = ("regime_bands",)  # 개념·제도 항목은 숫자 구간이 없어도 돼요

SCOPES = ("general", "board", "both")
DIRECTIONS = ("상승 압력", "하락 압력", "확대", "축소", "국면 따라 상이")
RELATIONS = ("선행", "동행", "후행", "전이·파급", "상쇄·충돌")

STOP_WORDS = (
    "주식", "주가", "증시", "주주", "자산", "부채", "자본", "보류", "표본", "가격", "수익", "업황", "밴드", "경고", "상한", "조정", "괴리",
    "청산", "분할", "지지", "돌파", "완화", "기준선", "준비금", "블록", "거래세", "공포", "저가", "재무부", "발행량", "ADR",
)

FORBIDDEN_PHRASES = (
    "매수하세요",
    "매도하세요",
    "손절하세요",
    "추격 매수",
    "비중을 줄이세요",
    "나눠 담으세요",
    "목표가",
)
# allow_term_mention: true 인 항목('목표주가와 투자의견')은 이 낱말을 '설명'할 수 있어요. 권하는 말끝(…하세요, …해야 한다)은 그대로 막아요.
MENTION_ONLY = re.compile(r"^(?:추격\s*매수|강력\s*매수|추격\s*매도|강력\s*매도|목표\s*주?가(?:격)?)$")

# 단정하는 말. 파급·구간·연결은 '…할 수 있음', '…편'처럼 조건부로 써요.
CERTAIN = re.compile(r"무조건|틀림없이|확실히\s*(?:오르|내리|상승|하락)|반드시\s*(?:오르|오른|내리|내린|상승|하락)|100%\s*(?:오르|내리|확실)|(?:오를|내릴|상승할|하락할)\s*수밖에\s*없")

# 숫자 문턱을 말하는 문장("70 이상이면"). regime_bands(기준 시기·전제 포함)가 없으면 경고해요.
THRESHOLD = re.compile(
    r"\d[\d,.]*\s*(?:%p|%|퍼센트포인트|배|점|bp)?\s*"
    r"(?:(?:이상|이하|미만|초과)(?:이면|은|는|에서는)|(?:선)?(?:을|를|보다|이|가)?\s*(?:넘으면|높으면|낮으면|오르면|내리면))"
)
BASIS_MIN = 10  # basis_note 의 최소 글자 수(공백 빼고). '관행'처럼 기준 시기·전제를 알 수 없는 한마디를 막아요

EXAMPLES_MAX = 3  # 카드에 바로 보이는 칸이라 길어지지 않게
LEVEL_MAX = 14  # '낮은 편' 같은 꼬리표의 최대 글자 수
# 높고 낮음을 말하는 용어는 '무엇에 견줘서'인지 baseline(화면의 '기준' 줄)에 꼭 적어요
RELATIVE = re.compile(r"(?:높은|낮은|많은|적은|큰|작은|넓은|좁은|비싼) 편|보다 (?:높|낮|크|큼|작)|높아짐|낮아짐")

# 같은 뜻의 다른 말투. 뜻풀이('기관이 비중을 늘리면', '현금을 지급')는 걸리지 않게 권하는 말끝까지 함께 봐요.
_TRADE = r"(?:(?:매수|매도|손절|익절|매매|보유|진입|청산)\s*하|(?<![가-힣])(?:사|파)|담|갈아타|올라타)"
_WEIGHT = r"비중(?:을|은)?\s*(?:조금|더|좀|크게|일부)?\s*"
ADVICE_PATTERNS = tuple(re.compile(p) for p in (
    # …하세요 / …하십시오 / …하시길. '감사세요·돌파세요'처럼 다른 낱말의 끝은 빼요
    r"(?:(?:매수|매도|손절|익절|매매|보유|진입|청산)\s*하|(?<![가-힣])(?:사|파)|담으|갈아타|올라타)(?:세요|십시오|시길|시기\s*바랍)",
    _WEIGHT + r"(?:줄이|늘리|낮추|높이|확대\s*하|축소\s*하|유지\s*하|조절\s*하)(?:세요|십시오|시길|시기\s*바랍)",
    r"나눠\s*(?:서\s*)?(?:사|파|담으|매수\s*하|매도\s*하)(?:세요|십시오|시길)",
    # …는 것이 좋다 / …는 게 유리하다
    r"(?:" + _TRADE + "|" + _WEIGHT + r"(?:줄이|늘리|낮추|높이|확대\s*하|축소\s*하))는\s*(?:것이|것도|게|편이)\s*(?:더\s*)?(?:좋|유리|낫|바람직|현명|안전)",
    # …해야 한다
    r"(?:(?:매수|매도|손절|익절|진입|청산)\s*해야|(?<![가-힣])(?:사야|팔아야)|담아야|" + _WEIGHT + r"(?:줄여야|늘려야|낮춰야|높여야))\s*(?:합|해|한|할)",
    # 사지 마세요
    r"(?:(?:매수|매도|매매|진입)\s*하지|(?<![가-힣])(?:사지|팔지)|담지)\s*(?:마|않는\s*(?:것이|게|편이))",
    # 살 때입니다 / 매수 기회
    r"(?:(?<![가-힣])(?:살|팔)|담을|매수\s*할|매도\s*할)\s*(?:때|기회|시점)(?:입니다|이에요|예요|이다)",
    r"(?:매수|매도)\s*(?:를\s*)?(?:추천|권유|권장|기회|타이밍|적기)",
    r"(?:강력|추격)\s*(?:매수|매도)",
    r"목표\s*주?가(?:격)?(?=[\s은는를이·,.]|$)|적정\s*주가는?\s*\d",
    # 비중 확대가 바람직 / 매수로 접근 / 매수 관점 / 매수를 고려할 만 / 손절이 필요 / 담아 두면 좋 / 관심을 가질 만한 구간
    r"비중\s*(?:확대|축소|조절)[가는이]?\s*(?:바람직|유리|적절|필요|유효|권)",
    r"(?:매수|매도)(?:로|를|\s*로)?\s*(?:접근|대응)|(?:매수|매도)\s*관점",
    r"(?:매수|매도|손절|익절|진입)[를을]?\s*(?:고려|검토)할\s*(?:만|때|시점|필요)|(?:매수|매도|손절|익절)[가이는은]?\s*(?:필요|유효|바람직|유리)(?:하|합|해|한)",
    r"(?:(?<![가-힣])(?:사|담아|팔아|모아|들고)\s*(?:두|놓|가))(?:면|는)\s*(?:(?:것이|것도|게|편이)\s*)?(?:더\s*)?(?:좋|유리|낫|나은|바람직|안전)",
    r"관심을?\s*(?:가질|둘)\s*만한?\s*(?:구간|시점|때|자리|가격)",
))


def advice_hits(text: str, allow_mention: bool = False) -> list[str]:
    """권유로 읽히는 말을 찾아 돌려줘요. allow_mention 이면 낱말을 설명한 것은 봐줘요."""
    hits = [p for p in FORBIDDEN_PHRASES if p in text]
    for rx in ADVICE_PATTERNS:
        hits += [m.group(0) for m in rx.finditer(text)]
    if allow_mention:
        hits = [h for h in hits if not MENTION_ONLY.match(h.strip())]
    return list(dict.fromkeys(hits))


def texts_of(item: dict) -> dict[str, str]:
    """항목 안의 모든 글을 '칸 주소 → 글'로. inline_refs 의 열쇠도 이 주소를 써요(예: transmission.0.impacts.1.mechanism)."""
    out: dict[str, str] = {}

    def walk(prefix: str, val: object) -> None:
        if isinstance(val, str):
            out[prefix] = val
        elif isinstance(val, list):
            for i, v in enumerate(val):
                walk(f"{prefix}.{i}", v)
        elif isinstance(val, dict):
            for k, v in val.items():
                walk(f"{prefix}.{k}", v)

    for key, val in item.items():
        if key not in ("id", "category", "scope", "related", "link_names", "inline_refs"):
            walk(key, val)
    return out


def _need(row: object, keys: tuple[str, ...]) -> list[str]:
    if not isinstance(row, dict):
        return ["(객체가 아님)"]
    return [k for k in keys if not str(row.get(k) or "").strip()]


def check_item(item: dict, where: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warns: list[str] = []
    for field in REQUIRED_FIELDS:
        val = item.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"{where}: 필수 필드 '{field}' 누락/공백")
    for field in LIST_FIELDS:
        val = item.get(field)
        if not isinstance(val, list):
            errors.append(f"{where}: '{field}' 는 배열이어야 해요")
        elif not val and field not in MAY_BE_EMPTY:
            errors.append(f"{where}: '{field}' 가 비어 있어요")
    if item.get("scope") not in SCOPES:
        errors.append(f"{where}: scope '{item.get('scope')}' 는 {'/'.join(SCOPES)} 가운데 하나여야 해요")
    if not isinstance(item.get("allow_term_mention"), bool):
        errors.append(f"{where}: 'allow_term_mention' 은 true/false 여야 해요")

    rows = lambda f: item[f] if isinstance(item.get(f), list) else []  # noqa: E731
    for i, r in enumerate(rows("examples")):
        for k in _need(r, ("case", "level", "read")):
            errors.append(f"{where}: examples[{i}] '{k}' 누락 (숫자나 상황 / 낮은 편·높은 편 같은 꼬리표 / 읽는 법)")
        if isinstance(r, dict) and len(str(r.get("level") or "")) > LEVEL_MAX:
            errors.append(f"{where}: examples[{i}] 'level' 이 너무 길어요 (최대 {LEVEL_MAX}자)")
    if len(rows("examples")) > EXAMPLES_MAX:
        errors.append(f"{where}: examples 는 {EXAMPLES_MAX}개까지예요")
    if len(rows("regime_bands")) > 1 and len(rows("examples")) == 1:
        warns.append(f"{where}: 해석 구간이 둘 이상이면 예시도 둘 이상 적어 주세요 (낮은 예와 높은 예)")
    base = item.get("baseline")
    if base is not None and (not isinstance(base, str) or not base.strip()):
        errors.append(f"{where}: baseline 은 비워 둘 수 없어요 (견줄 기준이 없는 용어면 칸을 빼 주세요)")
    levels = [str(r.get("level") or "") for r in rows("examples") if isinstance(r, dict)]
    if not base and (rows("regime_bands") or any(RELATIVE.search(x) for x in levels)):
        errors.append(f"{where}: 'baseline' 누락 (높고 낮음을 무엇에 견주는지 적어 주세요)")
    for i, r in enumerate(rows("regime_bands")):
        for k in _need(r, ("label", "range_text", "basis_note", "typical_reading")):
            errors.append(f"{where}: regime_bands[{i}] '{k}' 누락 (기준 시기·전제 없이 숫자 구간을 둘 수 없어요)")
        basis = re.sub(r"\s", "", str(r.get("basis_note") or "")) if isinstance(r, dict) else ""
        if basis and len(basis) < BASIS_MIN:
            errors.append(f"{where}: regime_bands[{i}] 'basis_note' 가 너무 짧아요 (공백 빼고 {len(basis)}자, 최소 {BASIS_MIN}자)")
    for i, r in enumerate(rows("transmission")):
        for k in _need(r, ("trigger",)):
            errors.append(f"{where}: transmission[{i}] '{k}' 누락")
        impacts = r.get("impacts") if isinstance(r, dict) else None
        if not isinstance(impacts, list) or not impacts:
            errors.append(f"{where}: transmission[{i}] impacts 가 비어 있어요")
            continue
        for j, m in enumerate(impacts):
            for k in _need(m, ("target", "direction", "mechanism")):
                errors.append(f"{where}: transmission[{i}].impacts[{j}] '{k}' 누락")
            if isinstance(m, dict) and m.get("direction") and m["direction"] not in DIRECTIONS:
                errors.append(f"{where}: transmission[{i}].impacts[{j}] direction '{m['direction']}' 는 정해진 값이 아니에요 ({', '.join(DIRECTIONS)})")
    for i, r in enumerate(rows("cross_checks")):
        for k in _need(r, ("with_indicator", "aligned_meaning")):
            errors.append(f"{where}: cross_checks[{i}] '{k}' 누락")
        if _need(r, ("diverging_meaning",)):
            warns.append(f"{where}: cross_checks[{i}] 'diverging_meaning' 누락 (엇갈릴 때의 뜻이 있어야 해요)")
    for i, r in enumerate(rows("network_edges")):
        for k in _need(r, ("relation", "note")):
            errors.append(f"{where}: network_edges[{i}] '{k}' 누락")
        if isinstance(r, dict):
            if r.get("relation") and r["relation"] not in RELATIONS:
                errors.append(f"{where}: network_edges[{i}] relation '{r['relation']}' 는 정해진 값이 아니에요 ({', '.join(RELATIONS)})")
            if not (r.get("target_id") or r.get("target_term")):
                errors.append(f"{where}: network_edges[{i}] target_id 또는 target_term 이 필요해요")
    for i, r in enumerate(rows("co_watch")):
        for k in _need(r, ("name", "why", "query")):
            errors.append(f"{where}: co_watch[{i}] '{k}' 누락")

    joined = " \n ".join(texts_of(item).values())
    for phrase in advice_hits(joined, item.get("allow_term_mention") is True):
        errors.append(f"{where}: 중립성 위반 의심 문구 '{phrase}'")
    for m in CERTAIN.finditer(joined):
        errors.append(f"{where}: 단정하는 말 '{m.group(0)}' (조건부로 적어 주세요)")
    if not item.get("regime_bands"):
        for k in ("summary", "how_to_read", "baseline", "flow_signal"):
            m = THRESHOLD.search(str(item.get(k) or ""))
            if m:
                warns.append(f"{where}: {k} 에 숫자 문턱 '{m.group(0)}' 이 있는데 regime_bands(basis_note)가 없어요")
    return errors, warns


def load_part(path: Path) -> tuple[list[str], list[str], dict]:
    """(오류, 경고, 내용). 분류 이름은 파일마다 categories 에 적어 둔 것만 쓸 수 있어요(오타 방지)."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{path}: JSON 파싱 실패 ({exc})"], [], {}
    if not isinstance(payload, dict) or not isinstance(payload.get("terms"), list):
        return [f"{path}: 최상위 객체에 'terms' 리스트가 필요합니다."], [], {}
    errors: list[str] = []
    warns: list[str] = []
    cats = payload.get("categories")
    if not isinstance(cats, list) or not cats or not all(isinstance(c, str) and c.strip() for c in cats):
        errors.append(f"{path}: 'categories' 에 이 파일이 쓰는 분류 이름을 적어 주세요")
        cats = []
    for idx, item in enumerate(payload["terms"]):
        if not isinstance(item, dict):
            errors.append(f"{path}[{idx}]: 항목이 객체가 아닙니다.")
            continue
        where = f"{path.name}[{idx}] ({item.get('id', '?')})"
        e, w = check_item(item, where)
        errors += e
        warns += w
        if cats and item.get("category") not in cats:
            errors.append(f"{where}: 이 파일의 분류 목록에 없는 분류 '{item.get('category')}'")
    for c in cats:
        if not any(isinstance(t, dict) and t.get("category") == c for t in payload["terms"]):
            warns.append(f"{path.name}: 분류 '{c}' 에 용어가 없어요")
    return errors, warns, payload


# ---------- 연결망(그래프): network_edges · related 만 써요. inline_refs 는 절대 쓰지 않아요 ----------
def link_targets(item: dict) -> list[str]:
    ids = [e.get("target_id") for e in item.get("network_edges") or [] if isinstance(e, dict)]
    return list(dict.fromkeys([i for i in ids + list(item.get("related") or []) if i]))


def side_of(rel: str, tid: str, target: str) -> str:
    """관계를 어느 쪽에서 적었든 같은 말로 바꿔요. 선행·파급은 '이 용어가 먼저', 후행은 '상대가 먼저'."""
    if rel in ("선행", "전이·파급"):
        return f"{tid} 먼저"
    return f"{target} 먼저" if rel == "후행" else rel


def check_graph(terms: list[dict]) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warns: list[str] = []
    by_id = {t["id"]: t for t in terms}
    by_term = {t["term"]: t["id"] for t in terms if t.get("term")}
    pair: dict[tuple[str, str], tuple[str, str, str]] = {}
    for t in terms:
        tid = t["id"]
        for i, e in enumerate(t["network_edges"]):
            if not e.get("target_id") and e.get("target_term"):
                e["target_id"] = by_term.get(e["target_term"], "")
                if not e["target_id"]:
                    errors.append(f"{tid}: network_edges[{i}] target_term '{e['target_term']}' 과 이름이 같은 용어가 없어요")
                    continue
            if e.get("target_id") not in by_id:
                errors.append(f"{tid}: network_edges[{i}] 깨진 참조 '{e.get('target_id')}'")
            elif e["target_id"] == tid:
                errors.append(f"{tid}: network_edges[{i}] 가 자기 자신을 가리켜요")
            else:  # 두 용어가 서로를 적었으면 관계가 맞는지 견줘요
                rel, key = e["relation"], (min(tid, e["target_id"]), max(tid, e["target_id"]))
                view = side_of(rel, tid, e["target_id"])
                if key not in pair:
                    pair[key] = (view, tid, rel)
                elif pair[key][0] != view and not (rel == pair[key][2] == "전이·파급"):  # 서로 파급은 되먹임이라 괜찮아요
                    warns.append(f"{tid}: '{e['target_id']}' 와의 관계 '{rel}' 가 {pair[key][1]} 에 적힌 '{pair[key][2]}' 와 맞지 않아요 (순서가 반대이거나 뜻이 달라요)")
        for r in t["related"]:
            if r not in by_id:
                errors.append(f"{tid}: related 깨진 참조 '{r}'")
            elif r == tid:
                errors.append(f"{tid}: related 가 자기 자신을 가리켜요")
        refs = [(f"transmission[{i}].impacts[{j}].target_id", m.get("target_id")) for i, x in enumerate(t["transmission"]) for j, m in enumerate(x["impacts"])]
        refs += [(f"cross_checks[{i}].with_id", x.get("with_id")) for i, x in enumerate(t["cross_checks"])]
        for name, ref in refs:
            if ref and ref not in by_id:
                errors.append(f"{tid}: {name} 깨진 참조 '{ref}'")
    near: dict[str, set[str]] = {i: set() for i in by_id}
    n_links = 0
    for t in terms:
        for r in link_targets(t):
            if r in by_id and r != t["id"]:
                near[t["id"]].add(r)
                near[r].add(t["id"])
                n_links += 1
    isolated = sorted(i for i, s in near.items() if not s)
    if len(by_id) > 1:
        errors += [f"{i}: 고립된 용어 (network_edges·related 로 이어진 곳이 없어요)" for i in isolated]
    seen: set[str] = set()
    groups: list[list[str]] = []
    for start in near:
        if start in seen:
            continue
        stack, comp = [start], []
        seen.add(start)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nx in near[cur] - seen:
                seen.add(nx)
                stack.append(nx)
        groups.append(comp)
    groups.sort(key=len, reverse=True)
    for g in groups[1:]:
        if len(g) > 1:
            warns.append(f"그래프가 끊겨 있어요: {len(g)}개 묶음 ({', '.join(sorted(g)[:5])} …)")
    return errors, warns, {"links": n_links, "isolated": len(isolated), "components": len(groups)}


# ---------- 본문 속 용어 찾기(inline_refs): 화면에서 눌러 볼 수 있게 하는 보조 자료 ----------
INLINE_FIELDS = ("summary", "how_to_read", "baseline", "usage_context", "flow_signal", "caveat", "regime_bands", "transmission", "cross_checks", "network_edges")
INLINE_SKIP = re.compile(r"\.(?:direction|relation|target|target_id|target_term|with_indicator|with_id|label|range_text)$")
# 여느 문장에서 다른 뜻으로도 흔히 쓰여 잘못 이어지기 쉬운 말. 검색(aliases)에는 그대로 쓰여요.
INLINE_STOP = frozenset(STOP_WORDS)
_JOSA = ("으로부터|에서는|에서도|이라고|이라는|에게는|으로는|으로도|이라도|이지만|이에요|입니다|이었|이라|이란|이며|이고|이나|이면|이든|에서|에게|에는|에도|까지|부터|보다|처럼|마다|라고|라는|라도|으로|과의|와의|로는|로도|에|의|은|는|이|가|을|를|도|만|로|와|과|나|란|라|며|고|면|인|든|뿐|쪽|들|별")
_TAIL = r"(?:" + _JOSA + r"){0,2}(?![가-힣A-Za-z0-9])"


def names_of(item: dict) -> list[tuple[int, str]]:
    """(우선순위, 이름). -1 = link_names(여러 용어가 나눠 쓰는 말의 임자를 직접 정한 것), 0 = 용어 이름, 1 = 'A와 B'의 A·B, 2 = 별칭"""
    term = re.sub(r"\(보드[^)]*\)", "", item["term"]).strip()
    base = re.sub(r"\([^)]*\)", "", term).strip()
    split = lambda s: [p.strip() for p in re.split(r"\s*[·/,]\s*|(?<=[가-힣])[와과]\s", s)]  # noqa: E731
    inner = [p for m in re.findall(r"\(([^)]*)\)", term) for p in split(m)]
    whole = [term, base] + (inner if len(inner) == 1 else [])
    out = [(-1, n) for n in item.get("link_names") or []] + [(0, n) for n in whole] + [(1, n) for n in split(base) + inner] + [(2, str(a).strip()) for a in item["aliases"]]
    return [(p, n) for p, n in out if len(n) >= 2 and n not in INLINE_STOP]


def build_inline_refs(terms: list[dict]) -> tuple[int, dict[str, list[str]]]:
    owner: dict[str, tuple[int, set[str]]] = {}
    for t in terms:
        for pri, n in names_of(t):
            cur = owner.get(n)
            if cur is None or pri < cur[0]:
                owner[n] = (pri, {t["id"]})
            elif pri == cur[0]:
                cur[1].add(t["id"])
    shared = {n: sorted(ids) for n, (_, ids) in owner.items() if len(ids) > 1}  # 임자가 둘이면 어느 쪽인지 알 수 없어 잇지 않아요
    names = {n: next(iter(ids)) for n, (_, ids) in owner.items() if len(ids) == 1}
    rx = re.compile(r"(?<![가-힣A-Za-z0-9&])(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + ")" + _TAIL) if names else None
    total = 0
    for t in terms:
        refs: dict[str, list[dict]] = {}
        for addr, text in texts_of({k: t[k] for k in INLINE_FIELDS if k in t}).items():
            if INLINE_SKIP.search(addr) or rx is None:
                continue
            seen: set[str] = set()
            for m in rx.finditer(text):
                rid = names[m.group(1)]
                if rid == t["id"] or rid in seen:  # 자기 자신은 빼고, 한 칸에서 같은 용어는 처음 한 번만
                    continue
                seen.add(rid)
                # 화면(자바스크립트)과 같은 자릿수: UTF-16 단위
                u16 = lambda s: len(s.encode("utf-16-le")) // 2  # noqa: E731
                start = u16(text[: m.start(1)])
                refs.setdefault(addr, []).append({"start": start, "end": start + u16(m.group(1)), "text": m.group(1), "id": rid})
        t["inline_refs"] = refs
        total += sum(map(len, refs.values()))
    return total, shared


def dump(payload: dict) -> str:
    """용어 하나를 한 줄로 적어요. 바뀐 용어만 비교에 나타나고, 줄마다 들여 쓰는 것보다 파일이 작아요."""
    head = {k: v for k, v in payload.items() if k != "terms"}
    body = ",\n".join(json.dumps(t, ensure_ascii=False, separators=(",", ":")) for t in payload["terms"])
    return json.dumps(head, ensure_ascii=False, indent=2)[:-2] + ',\n  "terms": [\n' + body + "\n  ]\n}\n"


def is_current(path: Path, payload: dict) -> bool:
    """파일이 지금 원본으로 만든 것과 같은지 (만든 시각은 빼고)."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        return {**old, "generated_at_utc": None} == {**payload, "generated_at_utc": None}
    except (OSError, ValueError, TypeError):
        return False


def write_if_changed(path: Path, payload: dict) -> bool:
    """만든 시각만 다르면 그대로 둬요."""
    if is_current(path, payload):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump(payload), encoding="utf-8")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Build glossary.json from split parts.")
    parser.add_argument("--parts-dir", type=Path, default=Path("data/glossary_parts"))
    # 사이트(워커)는 docs/ 안의 파일만 보여 줘요. 그래서 화면이 읽는 것은 docs/data/glossary.json 이에요.
    parser.add_argument("--out", type=Path, nargs="+",
                        default=[Path("data/glossary.json"), Path("docs/data/glossary.json")])
    parser.add_argument("--strict", action="store_true", help="경고가 하나라도 있으면 실패 (게이트에서 써요)")
    parser.add_argument("--check", action="store_true", help="파일을 쓰지 않고, 만들어 둔 파일이 지금 원본과 다르면 실패 (게이트에서 써요)")
    args = parser.parse_args()

    part_files = sorted(args.parts_dir.glob("*.json"))
    if not part_files:
        print(f"오류: 분할 JSON 파일이 없습니다: {args.parts_dir}", file=sys.stderr)
        return 1

    errors: list[str] = []
    warns: list[str] = []
    parts: list[tuple[float, Path, dict]] = []
    for pf in part_files:
        e, w, payload = load_part(pf)
        errors += e
        warns += w
        if payload:
            order = payload.get("order")
            parts.append((order if isinstance(order, (int, float)) else 999, pf, payload))
    parts.sort(key=lambda x: (x[0], x[1].name))

    merged: list[dict] = []
    categories: list[str] = []
    seen_ids: dict[str, str] = {}
    seen_terms: dict[str, str] = {}
    for _, pf, payload in parts:
        categories += [c for c in payload.get("categories") or [] if c not in categories]
        for item in payload["terms"]:
            if not isinstance(item, dict) or not str(item.get("id") or "").strip():
                continue  # load_part 가 이미 오류로 적었어요
            tid = str(item["id"]).strip()
            if tid in seen_ids:
                errors.append(f"중복 id '{tid}': {seen_ids[tid]} 와 {pf.name} 에서 충돌")
            else:
                seen_ids[tid] = pf.name
            name = str(item.get("term") or "").strip()
            if name and name in seen_terms:
                errors.append(f"중복 용어 '{name}': {seen_terms[name]} 와 {tid}")
            seen_terms.setdefault(name, tid)
            merged.append(item)

    stat = {"links": 0, "isolated": 0, "components": 0}
    if not errors:  # 형식이 맞을 때만 연결망을 볼 수 있어요
        e, w, stat = check_graph(merged)
        errors += e
        warns += w
    for w in warns:
        print(f"  경고: {w}", file=sys.stderr)
    if errors or (args.strict and warns):
        print("검증 실패 (빌드 중단):", file=sys.stderr)
        for e in errors or [f"--strict: 경고 {len(warns)}건"]:
            print(f"  - {e}", file=sys.stderr)
        return 1

    n_inline, shared = build_inline_refs(merged)
    merged.sort(key=lambda x: (categories.index(x["category"]), x["term"]))
    out_payload = {
        "version": "2.0.0",
        "policy": "fact_and_interpretation_only_no_advice",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_parts": [pf.name for _, pf, _ in parts],
        "categories": categories,
        "enums": {"scope": list(SCOPES), "direction": list(DIRECTIONS), "relation": list(RELATIONS)},
        "count": len(merged),
        "terms": merged,
    }
    for _, pf, payload in parts:
        print(f"  {pf.name}: {len(payload['terms'])}개")
    if args.check:
        stale = [str(o) for o in args.out if not is_current(o, out_payload)]
        if stale:
            print(f"원본과 다른 결과 파일: {', '.join(stale)}\n  python3 scripts/build_glossary.py --strict 로 다시 만들어 함께 커밋해 주세요.", file=sys.stderr)
            return 1
        print("확인: 만들어 둔 파일이 원본과 같아요")
    for out in [] if args.check else args.out:
        changed = write_if_changed(out, out_payload)
        print(f"성공: {len(merged)}개 용어 병합 완료 -> {out}{'' if changed else ' (바뀐 내용 없음)'}")
    print(f"검사: 경고 {len(warns)}건, 고립 용어 {stat['isolated']}개, 연결 묶음 {stat['components']}개, 연결 {stat['links']}개, 본문 링크 {n_inline}개"
          + (f", 임자가 둘이라 본문에서 잇지 않은 이름 {len(shared)}개({', '.join(sorted(shared)[:12])})" if shared else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
