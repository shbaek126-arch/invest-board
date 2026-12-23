#!/usr/bin/env python3
"""분할된 경제·지표 용어 JSON을 검증하고 단일 glossary.json으로 병합."""

from __future__ import annotations

import argparse
import json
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
            for k in ("summary", "how_to_read", "flow_signal", "caveat", "source_note")
        )
        for phrase in FORBIDDEN_PHRASES:
            if phrase in joined:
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
