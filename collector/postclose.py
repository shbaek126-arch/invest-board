#!/usr/bin/env python3
"""사후 점검(음성 브리핑 제외): boardcheck 점검 묶음을 읽어 4가지 질문에 사실로만 답해요.

  python3 collector/datasync.py pull
  python3 collector/boardcheck.py --out 묶음폴더 --no-screens
  python3 collector/postclose.py --bundle 묶음폴더 --out 결과폴더

로그인 정보·D1 에 접근하지 않아요. 글 가림은 collector/boardcheck.py 의 mask 규칙을 그대로 써요.
확인하지 못한 것은 '미확인'으로 두고 짐작으로 채우지 않아요.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boardcheck  # noqa: E402
import corrections  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
FOUR = ("source_url", "as_of_timestamp", "max_age_hours", "source_tier")
CAUSE = "원인 미확인(공시·거래소 공지 대조 전)"
QUEUE_STATES = ("본문 미열람", "잠정(읽은 범위까지만)", "등급 없음(내용 확인 전)")


def rows(p: Path) -> list[dict]:
    if not p.is_file():
        sys.exit(f"묶음에 {p.name} 이 없어요. boardcheck.py 로 만든 폴더인지 확인해 주세요.")
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def blank(v) -> bool:
    return v is None or v == ""


def tagged(o):
    """자료 안에서 기준 시각이나 유효 시간을 적은 줄."""
    if isinstance(o, dict):
        if "as_of_timestamp" in o or "max_age_hours" in o:
            yield o
        for v in o.values():
            yield from tagged(v)
    elif isinstance(o, list):
        for v in o:
            yield from tagged(v)


def git_head(repo: Path) -> str:
    r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, capture_output=True, text=True)
    return r.stdout.strip() or "미확인"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    B, repo, docs = a.bundle.resolve(), ROOT, ROOT / "docs"

    states = rows(B / "2_항목" / "19개_항목_상태.csv")
    holds = rows(B / "2_항목" / "보류_미확인_목록.csv")
    queue = rows(B / "7_검수로그" / "등급_미확인_대기열.csv")
    stocks = rows(B / "1_종목" / "전체종목.csv")
    obs = rows(B / "1_종목" / "가상자산_관측.csv")
    log = B / "3_검사" / "gate.log"
    gate = "미확인(묶음에 gate.log 없음)" if not log.is_file() else "통과" if "게이트 통과" in log.read_text(encoding="utf-8") else "실패"
    sens = json.loads((B / "6_민감정보_검사.json").read_text(encoding="utf-8"))

    # 2. 태그 유지
    lost = [r for r in queue if r["resolved"] != "False" or r["등급 상태"] not in QUEUE_STATES]
    jump = [r for r in stocks if r["수정주가 점검"] == "큰 변동"]
    jump_lost = [r for r in jump if r["resolved"] != "False" or r["큰 변동 원인"] != CAUSE]
    # 3. 정정 이력
    ledger = corrections.read_ledger(docs / "corrections")
    ent = [e for m in sorted(ledger) for e in ledger[m]]
    # 4. 출처 칸: 묶음 표 + 원자료
    miss_csv = {}
    for p in sorted(B.rglob("*.csv")):
        R = rows(p)
        have = [k for k in FOUR if R and k in R[0]]
        if have:
            miss_csv[str(p.relative_to(B))] = {"줄": len(R), **{k: sum(blank(r[k]) for r in R) if k in have else "칸 없음" for k in FOUR}}
    miss_raw = {}
    for p in sorted(docs.glob("*.json")):
        T = list(tagged(json.loads(p.read_text(encoding="utf-8"))))
        n = {k: sum(blank(t.get(k)) for t in T) for k in FOUR}
        if any(n.values()):
            miss_raw[p.name] = {"줄": len(T), **n}
    ind = json.loads((docs / "indicators.json").read_text(encoding="utf-8")).get("cards") or []
    ag = [t for t in tagged(json.loads((docs / "agenda.json").read_text(encoding="utf-8"))) if blank(t.get("source_url"))]

    out = {
        "만든 때": datetime.now(KST).isoformat(timespec="minutes"),
        "저장소 판": git_head(repo),
        "머지 전 검사": gate,
        "1_D1과 19개 항목": {
            "판정": "미확인(D1 은 로그인해야 볼 수 있어 이 스크립트로 대조하지 않음)",
            "참고": "D1 에는 가상자산 관측값만 있고 19개 항목 상태는 저장하지 않음. 대조할 수 있는 항목은 '가상자산 동향' 하나",
            "D1 로 보내는 자료의 관측값": sum(o["값"] != "PENDING_SOURCE" for o in obs),
            "PENDING_SOURCE": sum(o["값"] == "PENDING_SOURCE" for o in obs),
            "19개 항목 상태": dict(Counter(r["상태"] for r in states)),
            "보류·미확인 줄": dict(Counter(r["상태"] for r in holds)),
        },
        "2_태그 유지": {
            "대기열": len(queue), "시장별": dict(Counter(r["시장"] for r in queue)), "태그가 빠진 줄": len(lost),
            "큰 변동": len(jump), "큰 변동 태그가 빠진 줄": len(jump_lost),
            "큰 변동 종목": [f"{r['이름']}({r['가격 끊긴 날']}, {r['끊김(%)']}%)" for r in jump],
        },
        "3_정정 이력": {
            "줄": len(ent), "처음": ent[0]["at"] if ent else None, "마지막": ent[-1]["at"] if ent else None,
            "순번·빠진 칸 문제": corrections.verify(ledger),
            "거절 기록 파일": "없음(앞 줄이 바뀌면 datasync.py 가 올리기를 멈추고, 그 흔적은 GitHub Actions 실행 기록에만 남음)",
        },
        "4_출처 칸과 민감정보": {
            "묶음 표의 빈 칸": miss_csv, "원자료의 빈 칸(칸을 적는 줄만)": miss_raw,
            "출처 주소 없는 일정": {"건": len(ag), "예상(guess)이고 resolved false 인 것": sum(bool(t.get("guess")) and t.get("resolved") is False for t in ag)},
            "투자지표 카드": {"카드": len(ind), "네 칸이 모두 있는 카드": sum(all(not blank(c.get(k)) for k in FOUR) for c in ind)},
            "민감정보": {"통과": sens["통과"], "가린 곳": sens["가린 곳"], "남은 곳": sens["가린 뒤에도 남은 곳"], "글 파일": sens["글 파일"], "그림": sens["그림"]},
        },
        "묶음 파일 지문": {str(p.relative_to(B)): hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in sorted(B.rglob("*")) if p.is_file()},
    }
    text, hit = boardcheck.mask(json.dumps(out, ensure_ascii=False, indent=2))
    json.loads(text)  # 가린 뒤에도 읽을 수 있는지
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "audit_bundle.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    print("결과 파일에서 가린 값:", hit or "없음", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
