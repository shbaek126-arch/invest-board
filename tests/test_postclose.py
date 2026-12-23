"""사후 점검(postclose.py): 점검 묶음을 읽어 답을 만들고, 태그가 빠지면 잡아내는지."""
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
bad = 0


def check(name, ok):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", name)


def run(*a):
    return subprocess.run([sys.executable, *map(str, a)], cwd=ROOT, capture_output=True, text=True)


with tempfile.TemporaryDirectory() as td:
    B, O = Path(td) / "b", Path(td) / "o"
    r = run("collector/boardcheck.py", "--out", B, "--no-gate", "--no-screens")
    check("점검 묶음 만들기", r.returncode == 0)
    r = run("collector/postclose.py", "--bundle", B, "--out", O)
    check("사후 점검 실행", r.returncode == 0)
    j = json.loads((O / "audit_bundle.json").read_text(encoding="utf-8"))
    check("D1 은 미확인으로 남김", j["1_D1과 19개 항목"]["판정"].startswith("미확인"))
    check("gate 를 안 돌린 묶음은 통과로 적지 않음", j["머지 전 검사"].startswith("미확인"))
    p = B / "7_검수로그" / "등급_미확인_대기열.csv"
    with p.open(encoding="utf-8-sig", newline="") as f:
        R = list(csv.DictReader(f))
    if R:
        n0 = j["2_태그 유지"]["태그가 빠진 줄"]
        R[0]["resolved"] = "True"
        with p.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, R[0].keys())
            w.writeheader()
            w.writerows(R)
        run("collector/postclose.py", "--bundle", B, "--out", O)
        j = json.loads((O / "audit_bundle.json").read_text(encoding="utf-8"))
        check("미확인 태그를 지운 줄을 잡아냄", j["2_태그 유지"]["태그가 빠진 줄"] == n0 + 1)
    check("없는 묶음이면 빈 표 대신 멈춤", run("collector/postclose.py", "--bundle", Path(td) / "none", "--out", O).returncode != 0)
sys.exit(1 if bad else 0)
