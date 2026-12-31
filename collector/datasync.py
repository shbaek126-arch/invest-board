"""수집 자료를 'data' 브랜치에 저장하고 읽기 (저장소가 커지지 않게)

자주 바뀌는 자료(docs/*.json, docs/market, docs/audio, data/ 캐시)를 main 에 커밋하면
10분마다 몇 MB 씩 기록이 쌓여 저장소가 하루 수십 MB 씩 커집니다.
그래서 자료는 'data' 브랜치에 커밋 하나만 남기고 매번 바꿔 씁니다(이전 기록 없음).

  python collector/datasync.py pull
      data 브랜치의 최신 자료를 지금 폴더(docs/, data/)에 덮어씁니다.
      (data 브랜치가 아직 없으면 아무것도 하지 않고 main 에 있는 자료를 그대로 씁니다.)

  python collector/datasync.py push "메시지" docs/news.json docs/market data/xrp_accounts.json ...
      적은 파일(폴더면 안의 파일 전부)만 data 브랜치의 최신 상태 위에 바꿔 넣고,
      이전 기록 없이 커밋 하나로 다시 올립니다. 다른 작업과 겹치면 최신 상태로 다시 시도합니다.

사람이 main 에서 직접 쓰는 파일(index.html, advisor.json, briefing_ai.json, news_why.json, coins.json)은
여기에 넣지 않습니다.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BRANCH = "data"
REF = f"refs/heads/{BRANCH}"
MAIN_ONLY = {"docs/index.html", "docs/coins.json", "docs/config.json", "docs/advisor.json",
             "docs/briefing_ai.json", "docs/news_why.json", "docs/discover_ai.json",
             "docs/review_ai.json", "docs/profile_ai.json", "docs/checks_ai.json", "docs/watch_ai.json",
             "docs/watch_research.json", "docs/industry_ai.json", "docs/flow_ai.json", "docs/coin_track_ai.json", "docs/commodity_ai.json", "docs/data/commodity_guide.json", "docs/data/commodity_firms.json", "docs/data/staples_firms.json", "docs/data/staples_reports.json", "docs/tts_lexicon.json",
             "docs/data/event_guide.json", "docs/data/event_calendar.json", "docs/data/event_ai.json",
             "docs/data/event_backlog.json", "docs/data/monitor_guide.json", "docs/data/crypto_laws.json", "docs/data/xrp_etf.json", "docs/data/inst_profile.json", "docs/data/about_guide.json", "docs/data/chart_pattern_rules.json", "docs/data/chart_pattern_example.json", "docs/permits.json"}
MAIN_DIRS = ("docs/profile_deep/", "docs/ref/")  # 폴더째 main 에만 두는 것(회사 프로필 항목별 인사이트, 2026-12-27)


def main_only(f):
    return f in MAIN_ONLY or f.startswith(MAIN_DIRS)


def git(*args, env=None, check=True, inp=None):
    r = subprocess.run(["git", *args], capture_output=True, text=True, env=env, input=inp)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 실패: {r.stderr.strip()}")
    return r


def fetch_tip():
    """data 브랜치 최신 커밋 (없으면 None)."""
    for i in range(4):  # GitHub 연결이 잠깐 끊기는 경우(HTTP2 framing 등) 몇 번 다시 시도
        r = git("fetch", "-q", "--depth=1", "origin", f"+{REF}:refs/remotes/origin/{BRANCH}", check=False)
        if r.returncode == 0 or "couldn't find remote ref" in r.stderr or "not found" in r.stderr.lower():
            break
        time.sleep(5 * (i + 1))
    if r.returncode != 0:
        if "couldn't find remote ref" in r.stderr or "not found" in r.stderr.lower():
            return None
        raise RuntimeError("data 브랜치 받기 실패: " + r.stderr.strip())
    return git("rev-parse", f"refs/remotes/origin/{BRANCH}").stdout.strip()


def pull():
    tip = fetch_tip()
    if not tip:
        print("data 브랜치가 아직 없어요. main 에 있는 자료를 그대로 씁니다.")
        return
    files = [f for f in git("ls-tree", "-r", "--name-only", tip).stdout.splitlines() if not main_only(f)]
    for f in files:
        blob = subprocess.run(["git", "cat-file", "blob", f"{tip}:{f}"], capture_output=True, check=True).stdout
        p = Path(f)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
    print(f"data 브랜치 자료 {len(files)}개를 받았어요 ({tip[:7]}).")


def expand(paths):
    out = []
    for a in paths:
        p = Path(a)
        if p.is_dir():
            out += sorted(str(x) for x in p.rglob("*") if x.is_file())
        elif p.is_file():
            out.append(str(p))
        else:
            print(f"  (없어서 건너뜀: {a})")
    out = [x.replace(os.sep, "/") for x in out]
    bad = [x for x in out if main_only(x)]
    if bad:
        raise SystemExit(f"main 전용 파일은 data 브랜치에 넣지 않아요: {bad}")
    return out


SEED_DIRS = ("docs", "data")


def seed_files():
    """data 브랜치를 처음 만들 때: 지금 폴더의 자료를 모두 넣어서 시작 (main 전용 파일 제외)."""
    files = []
    for d in SEED_DIRS:
        if Path(d).is_dir():
            files += [str(x).replace(os.sep, "/") for x in Path(d).rglob("*") if x.is_file()]
    return [f for f in files if not main_only(f) and "__pycache__" not in f
            and not (f.startswith("docs/audio/sample-"))]


LEDGER_DIR = "docs/corrections/"  # 정정 이력 장부(corrections.py): 줄은 뒤에만 더함


def guard_ledger(tip, blobs):
    """정정 이력 장부의 앞 줄이 바뀌거나 줄어들었으면 올리지 않아요 (2026-12-22)."""
    for f, sha in blobs.items():
        if not f.startswith(LEDGER_DIR):
            continue
        r = git("cat-file", "blob", f"{tip}:{f}", check=False)
        if r.returncode != 0:
            continue  # 아직 없는 달
        old = json.loads(r.stdout)["entries"]
        new = json.loads(git("cat-file", "blob", sha).stdout)["entries"]
        if new[:len(old)] != old:
            raise SystemExit(f"정정 이력 장부 {f} 의 지난 줄이 바뀌어서 올리지 않아요(뒤에 더하기만 돼요).")


def push(msg, paths):
    files = expand(paths)
    if not files:
        print("올릴 파일이 없어요.")
        return
    blobs = {f: git("hash-object", "-w", f).stdout.strip() for f in files}
    name = os.environ.get("GIT_AUTHOR_NAME") or git("config", "user.name", check=False).stdout.strip() or "news-bot"
    for i in range(8):
        tip = fetch_tip()
        if tip:
            guard_ledger(tip, blobs)
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, GIT_INDEX_FILE=os.path.join(td, "index"))
            put = dict(blobs)
            if tip:
                git("read-tree", tip, env=env)
            else:
                git("read-tree", "--empty", env=env)
                for f in seed_files():
                    put.setdefault(f, git("hash-object", "-w", f).stdout.strip())
            info = "".join(f"100644 {sha}\t{f}\n" for f, sha in put.items())
            git("update-index", "--add", "--index-info", env=env, inp=info)
            tree = git("write-tree", env=env).stdout.strip()
        if tip and tree == git("rev-parse", f"{tip}^{{tree}}").stdout.strip():
            print("바뀐 자료가 없어요.")
            return
        # 이전 기록 없이 커밋 하나만 (부모 없음) -> 저장소가 커지지 않음
        commit = git("commit-tree", tree, "-m", msg).stdout.strip()
        lease = f"--force-with-lease={REF}:{tip or ''}"
        r = git("push", "-q", lease, "origin", f"{commit}:{REF}", check=False)
        if r.returncode == 0:
            print(f"data 브랜치에 올렸어요: {len(files)}개 파일 ({commit[:7]}, {name})")
            return
        print(f"다른 작업과 겹쳐서 다시 시도합니다 ({i + 1}): {r.stderr.strip()[:200]}")
        time.sleep(3 + i * 2)
    raise SystemExit("data 브랜치에 올리지 못했어요.")


def ensure_fresh():
    """GitHub Actions 밖(예약 작업 등)에서 스크립트를 돌릴 때 data 브랜치 자료를 먼저 받아 옴.
    10분 안에 이미 받았으면 건너뜀. 실패해도 멈추지 않음."""
    if os.environ.get("GITHUB_ACTIONS"):
        return
    try:
        root = Path(__file__).resolve().parent.parent
        mark = root / ".git" / "datasync-pulled"
        if mark.exists() and time.time() - mark.stat().st_mtime < 600:
            return
        here = os.getcwd()
        os.chdir(root)
        try:
            pull()
            mark.touch()
        finally:
            os.chdir(here)
    except Exception as e:
        print("data 브랜치 자료를 받지 못했어요 (main 에 있는 자료로 계속):", e)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "pull":
        pull()
    elif len(sys.argv) >= 4 and sys.argv[1] == "push":
        push(sys.argv[2], sys.argv[3:])
    else:
        print(__doc__)
        sys.exit(2)
