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
    "flow_signal",
    "caveat",
    "source_note",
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

# 같은 뜻의 다른 말투. 뜻풀이('기관이 비중을 늘리면', '현금을 지급')는 걸리지 않게 권하는 말끝까지 함께 봐요.
_TRADE = r"(?:(?:매수|매도|손절|익절|매매|보유|진입|청산)\s*하|(?<![가-힣])(?:사|파)|담|갈아타|올라타)"
_WEIGHT = r"비중(?:을|은)?\s*(?:조금|더|좀|크게|일부)?\s*"
ADVICE_PATTERNS = tuple(re.compile(p) for p in (
    # …하세요 / …하십시오 / …하시길
    r"(?:(?:매수|매도|손절|익절|매매|보유|진입|청산)\s*하|사|파|담으|갈아타|올라타)(?:세요|십시오|시길|시기\s*바랍)",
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
))


def advice_hits(text: str) -> list[str]:
    """권유로 읽히는 말을 찾아 돌려줘요."""
    hits = [p for p in FORBIDDEN_PHRASES if p in text]
    for rx in ADVICE_PATTERNS:
        hits += [m.group(0) for m in rx.finditer(text)]
    return list(dict.fromkeys(hits))


def load_part(path: Path) -> tuple[list[str], list[dict]]:
    errors: list[str] = []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"{path}: JSON 파싱 실패 ({exc})"], []

    if not isinstance(payload, dict) or not isinstance(payload.get("terms"), list):
        return [f"{path}: 최상위 객체에 'terms' 리스트가 필요합니다."], []

    terms = payload["terms"]
    for idx, item in enumerate(terms):
        if not isinstance(item, dict):
            errors.append(f"{path}[{idx}]: 항목이 객체가 아닙니다.")
            continue

        for field in REQUIRED_FIELDS:
            val = item.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{path}[{idx}] ({item.get('id', '?')}): 필수 필드 '{field}' 누락/공백")

        joined = " ".join(
            str(item.get(k, ""))
            for k in ("term", "summary", "how_to_read", "flow_signal", "caveat", "source_note")
        )
        for phrase in advice_hits(joined):
            errors.append(
                f"{path}[{idx}] ({item.get('id', '?')}): 중립성 위반 의심 문구 '{phrase}'"
            )

    return errors, terms


def write_if_changed(path: Path, payload: dict) -> bool:
    """만든 시각만 다르면 그대로 둬요 (게이트를 돌릴 때마다 파일이 바뀌지 않게)."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if {**old, "generated_at_utc": None} == {**payload, "generated_at_utc": None}:
            return False
    except (OSError, ValueError, TypeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Build glossary.json from split parts.")
    parser.add_argument("--parts-dir", type=Path, default=Path("data/glossary_parts"))
    # 사이트(워커)는 docs/ 안의 파일만 보여 줘요. 화면의 ../data/glossary.json 은 사이트에서 docs/data/glossary.json 이에요.
    parser.add_argument("--out", type=Path, nargs="+",
                        default=[Path("data/glossary.json"), Path("docs/data/glossary.json")])
    parser.add_argument("--categories", nargs="*", default=[
        "거시경제",
        "금리·유동성",
        "주식·밸류에이션",
        "차트·수급지표",
        "공시·자본이벤트",
        "디지털자산·온체인",
    ])
    args = parser.parse_args()

    part_files = sorted(args.parts_dir.glob("*.json"))
    if not part_files:
        print(f"오류: 분할 JSON 파일이 없습니다: {args.parts_dir}", file=sys.stderr)
        return 1

    all_errors: list[str] = []
    merged: list[dict] = []
    seen_ids: dict[str, str] = {}
    seen_terms: dict[str, str] = {}

    for pf in part_files:
        errs, terms = load_part(pf)
        all_errors.extend(errs)
        for item in terms:
            if not isinstance(item, dict) or not str(item.get("id") or "").strip():
                continue  # load_part 가 이미 오류로 적었어요
            tid = str(item["id"]).strip()
            if tid in seen_ids:
                all_errors.append(f"중복 id '{tid}': {seen_ids[tid]} 와 {pf.name} 에서 충돌")
            else:
                seen_ids[tid] = pf.name
            name = str(item.get("term") or "").strip()
            if name and name in seen_terms:
                all_errors.append(f"중복 용어 '{name}': {seen_terms[name]} 와 {tid}")
            seen_terms.setdefault(name, tid)
            if item.get("category") not in args.categories:
                all_errors.append(f"{pf.name} ({tid}): 분류 목록에 없는 분류 '{item.get('category')}'")
            merged.append(item)

    if all_errors:
        print("검증 실패 (빌드 중단):", file=sys.stderr)
        for e in all_errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    merged.sort(key=lambda x: (x["category"], x["term"]))

    out_payload = {
        "version": "1.0.0",
        "policy": "fact_and_interpretation_only_no_advice",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_parts": [p.name for p in part_files],
        "categories": args.categories,
        "count": len(merged),
        "terms": merged,
    }

    for out in args.out:
        changed = write_if_changed(out, out_payload)
        print(f"성공: {len(merged)}개 용어 병합 완료 -> {out}{'' if changed else ' (바뀐 내용 없음)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
