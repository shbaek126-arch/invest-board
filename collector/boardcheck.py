"""로그인 없이 보는 전체 보드 점검 묶음 (2026-12-22 사용자 요청)

외부 AI·외부 사람에게 보드 검토를 맡길 때 아이디·비밀번호를 주지 않고 이 묶음을 줘요(CLAUDE.md 필수 원칙 8).
보드 자료 파일과 로컬 화면만 쓰고, 로그인·워커 저장소(KV)·가상투자 값에는 접근하지 않아요. AI 를 쓰지 않아요.

  python3 collector/boardcheck.py --out 폴더 [--no-screens] [--no-gate] [--tokens 토큰.csv]
  먼저 python3 collector/datasync.py pull 로 최신 자료를 받아 두세요. 화면은 playwright 가 있어야 찍혀요(없으면 '미확인'으로 남김).

만드는 것: 1_종목(전수) · 2_항목(15개 상태) · 3_검사(gate·토큰·캐시) · 4_화면_음성 · 5_로그인_화면_체크리스트.md · 6_민감정보_검사.json · 읽어보기.md · zip
"""
import csv
import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corrections as C  # noqa: E402
import factbase  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
AMEND_URL = "https://raw.githubusercontent.com/shbaek126-arch/invest-board/data/docs/amend.json"

# ---------------------------------------------------------------- 가림 규칙
MASK = "[가림]"
_KEYS = r"(?:password|passwd|pwd|secret|api[_-]?key|crtfc_key|client[_-]?(?:secret|token)|access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|session|token|cookie|authorization|비밀번호)"
RULES = (  # (이름, 찾는 모양, 바꿀 글). 순서대로 적용
    ("이메일", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), MASK),
    ("인증 머리글", re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 " + MASK),
    ("서비스 열쇠", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{30,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+)"), MASK),
    ("비밀값 칸", re.compile(r"(?i)([\"']?\b(?:[A-Za-z]+_)?" + _KEYS + r"[\"']?\s*[:=]\s*[\"']?)(?!\[가림\])[A-Za-z0-9._~+/=!@#$%^&*-]{6,}"), r"\1" + MASK),
    ("휴대전화", re.compile(r"(?<![\d.-])01[016789][ -]\d{3,4}[ -]\d{4}(?!\d)"), MASK),
    ("가상투자 값", re.compile(r"([\"'](?:lots|pos)[\"']\s*:\s*)(?:\[[^\]]*\]|\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})"), r'\1"' + MASK + '"'),
)
SECRET_ENV = re.compile(r"(?i)key|token|secret|passw|cookie|credential")


def _env_values():
    return sorted({v for k, v in os.environ.items() if SECRET_ENV.search(k) and len(v) >= 8 and not v.startswith(("/", "http"))}, key=len, reverse=True)


def mask(s):
    """글에서 인증 정보·개인 값을 가려요. (가린 글, {규칙: 건수})"""
    n = {}
    for v in _env_values():
        if v in s:
            n["환경 비밀값"] = n.get("환경 비밀값", 0) + s.count(v)
            s = s.replace(v, MASK)
    for name, rx, to in RULES:
        s, k = rx.subn(to, s)
        if k:
            n[name] = n.get(name, 0) + k
    return s, n


# ---------------------------------------------------------------- 1. 종목 전수
STOCK_HEAD = ["종목코드", "이름", "시장", "들어 있는 곳", "정정 확인 상태", "보류·미확인 이유", "정정 건수", "조회 기간 외 정정", "등급", "정정 차수", "정정 주체", "등급 이유", "원문 미확인 서류",
              "수정주가 점검", "가격 끊긴 날", "끊김(%)", "가까운 주식 수 공시", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved"]
MK = {"kr": "국내", "us": "미국", "coin": "가상자산"}
GRADE = {"high": "고위험 정정", "caution": "다중 정정 주의", "unknown": "다중 정정(내용 확인 전)"}


def stock_rows(D):
    out = []
    for code, x in D["items"].items():
        a = next((a for a in x["alerts"] if a["grade"] == x.get("grade")), {})
        p = x.get("px") or {}
        g = p.get("gap") or {}
        out.append([code, x["name"], MK[x["mk"]], "·".join(x["tags"]), x["status"], x.get("reason") or "", x["n_amend"] if x["status"] in ("확인", "보류") else "미확인",
                    x["n_out"] if x["status"] in ("확인", "보류") else "미확인", GRADE.get(x.get("grade"), ""), a.get("round") or "", a.get("by") or "", a.get("why") or "", x.get("unread") or 0,
                    p.get("status") or ("대상 아님" if x["mk"] == "coin" else "미확인"), g.get("d", ""), g.get("pct", ""), (p.get("event") or {}).get("t", ""),
                    x["as_of_timestamp"], x["max_age_hours"], x["source_tier"], x["source_url"], x["resolved"]])
    return out


# ---------------------------------------------------------------- 2. 15개 항목
def cat_rows(now, load=factbase.load):
    rows, holds = [], []
    for cat, name in C.CATS.items():
        H = C.hold_rows(cat, now, load)
        files, ages = [], []
        for f, _fn, max_age, tier, url, _w in C.PLAN.get(cat, []):
            j = load(f) or {}
            u = factbase.ts(j.get("updated") or j.get("written"))
            if u is None and j.get("days") and isinstance(j["days"], dict):
                u = factbase.ts(max(j["days"]) + "T23:59:00+09:00")
            files.append(f)
            if u:
                ages.append((min(u, now), max_age))
        late, miss = sum(h["status"] == "보류" for h in H), sum(h["status"] == "미확인" for h in H)
        st = "대상 아님(개인 값이라 묶음에서 뺌)" if not files else "일부 누락" if miss else "일부 만료" if late else "최신"
        old = min(ages, key=lambda a: a[0]) if ages else None
        rows.append([name, len(files), ", ".join(files), max(a[0] for a in ages).astimezone(KST).isoformat(timespec="minutes") if ages else "", old[0].astimezone(KST).isoformat(timespec="minutes") if old else "",
                     min(a[1] for a in ages) if ages else "", st, late, miss])
        holds += [[name, h["field"], h["status"], h["reason"], h["last_ok"] or "", h["as_of_timestamp"], h["max_age_hours"] or "", h["source_tier"], h["source_url"] or "", h["resolved"]] for h in H]
    return rows, holds


CAT_HEAD = ["항목", "자료 수", "자료 파일", "가장 새 자료 시각", "가장 오래된 자료 시각", "가장 짧은 max_age_hours", "상태", "만료(보류) 수", "누락(미확인) 수"]
HOLD_HEAD = ["항목", "자료", "상태", "이유", "마지막으로 받은 때", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved"]

# ---------------------------------------------------------------- 5. 로그인 뒤에만 보이는 곳 (relay/worker.js 경로와 테스트로 맞춰 둠)
ROUTES = {  # 경로: (누가, 하는 일, 로그인 없이 확인한 것, 로컬에서 남은 확인)
    "/login": ("누구나", "로그인 화면", "없음", "빈 칸 상태의 로그인 화면(아이디·비밀번호를 넣지 않은 채)"),
    "/logout": ("누구나", "로그아웃하고 이 기기 개인 목록 지우기", "없음", "시험 계정으로 로그아웃 뒤 개인 목록이 남지 않는지"),
    "/account": ("로그인한 사람", "내 계정·비밀번호 바꾸기 화면", "없음", "아이디를 가린 계정 화면"),
    "/admin": ("관리자", "사용자 관리 화면", "없음", "사용자 이름을 가린 관리 화면, 일반 계정으로 열면 '권한 없음'이 뜨는지"),
    "/api/me": ("로그인한 사람", "내 아이디·관리자 여부", "없음", "화면 확인 필요 없음(응답 모양만)"),
    "/api/password": ("로그인한 사람", "비밀번호 바꾸기", "없음", "외부 검토 대상 아님(사용자 본인만)"),
    "/api/users": ("관리자", "사용자 추가·삭제", "없음", "외부 검토 대상 아님(사용자 본인만)"),
    "/api/watch": ("로그인한 사람", "내 관심종목 저장", "빈 관심종목 화면", "시험 종목 1개를 넣은 관심종목 칸"),
    "/api/track": ("로그인한 사람", "내 감시 목록 저장", "공용 감시 목록 화면", "일반 계정의 감시 목록 추가·삭제 버튼"),
    "/api/vpf": ("본인만", "가상투자 수량·평단가", "빈 가상투자 화면", "지어낸 숫자를 넣은 가상투자 합계 화면(실제 값 금지)"),
    "/api/review": ("관리자", "투자검토 요청", "버튼 없는 화면", "관리자에게만 보이는 요청 버튼"),
    "/api/research-req": ("관리자", "딥리서치 초안 요청", "버튼 없는 화면", "관리자에게만 보이는 '초안 요청' 버튼"),
    "/api/tts": ("로그인한 사람", "종목 음성 만들기", "읽을 글과 정규화한 글", "실제 재생 소리(사람이 듣고 확인)"),
    "/api/crypto-board": ("로그인한 사람", "가상자산 가드레일 판정", "보드 화면의 자료 없음 상태", "관측값이 있을 때의 판정 카드(지금은 넣는 수집기가 없어 0건)"),
    "/fred": ("누구나", "미국 지표 중계(수집기 전용)", "화면 없음", "화면 확인 필요 없음"),
}


def worker_routes(src):
    """worker.js 에 적힌 경로들. ROUTES 에 없으면 체크리스트에 '분류 필요'로 떠요."""
    S = set(re.findall(r'(?:\bp|\bpathname)\s*===\s*"(/[^"]*)"', src)) | set(re.findall(r'\bp\.startsWith\("(/[^"]*)"\)', src))
    return sorted(x for x in S if x not in ("/", "/api/", "/index.html"))


def checklist(shots):
    src = (ROOT / "relay" / "worker.js").read_text(encoding="utf-8")
    R = worker_routes(src)
    L = ["# 로그인해야 보이는 화면 체크리스트", "",
         "외부 AI에는 아이디·비밀번호를 주지 않아요. 아래는 이 묶음에 담지 못한 곳이에요. 꼭 확인해야 하면 사용자가 직접 보거나, 로컬 화면에 **지어낸 값**을 넣고 이름·숫자를 가려서 찍어요.",
         "따로 둔 시험용(스테이징) 주소는 아직 없어요. 그래서 지금은 로컬 화면이 기준이에요.", "",
         "| 확인 | 경로 | 누가 볼 수 있나 | 하는 일 | 이 묶음에서 대신 본 것 | 남은 확인(가림 캡처) |", "|---|---|---|---|---|---|"]
    for r in R:
        w = ROUTES.get(r, ("분류 필요", "새로 생긴 경로", "없음", "ROUTES 에 설명을 넣어 주세요"))
        L.append(f"| [ ] | `{r}` | {w[0]} | {w[1]} | {w[2]} | {w[3]} |")
    L += ["", "## 화면 견본에서 빠진 탭", ""]
    miss = [n for n in C.CATS.values() if n not in shots]
    L += [f"- [ ] {n}" for n in miss] or ["- 없음(15개 항목 모두 PC·휴대폰으로 찍었어요)"]
    return "\n".join(L) + "\n", [r for r in R if r not in ROUTES]


# ---------------------------------------------------------------- 3·4. 검사와 화면
def run_gate(out):
    r = subprocess.run(["bash", "tests/gate.sh"], cwd=ROOT, capture_output=True, text=True)
    t = r.stdout + r.stderr
    (out / "gate.log").write_text(t, encoding="utf-8")
    return {"통과": r.returncode == 0, "단계": re.findall(r"^== (\d+/\d+ .*)$", t, re.M), "실패 줄": re.findall(r"^(?:FAIL|✗|not ok).*$", t, re.M)[:20]}


def cache_rows():
    out = []
    for base in ("data", "docs"):
        for p in sorted((ROOT / base).glob("*.json")):
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                j = None
            u = factbase.ts(j.get("updated") or j.get("written")) if isinstance(j, dict) else None
            out.append([f"{base}/{p.name}", "캐시" if base == "data" else "화면 자료", round(p.stat().st_size / 1024, 1), len(j) if j is not None else "읽지 못함", u.astimezone(KST).isoformat(timespec="minutes") if u else "시각 칸 없음"])
    return out


def shoot(out):
    """로그인 없는 로컬 화면. 바깥 접속은 모두 막아요. 찍은 항목 이름 목록을 돌려줘요."""
    h = functools.partial(type("Q", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(ROOT / "docs"))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = subprocess.run(["node", str(ROOT / "collector" / "boardshots.js"), f"http://127.0.0.1:{srv.server_port}/index.html", str(out), json.dumps(C.CATS, ensure_ascii=False)],
                           capture_output=True, text=True, timeout=600)
        if r.returncode:
            return [], "화면을 찍지 못함: " + mask(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "알 수 없음")[0][:200]
        j = json.loads(r.stdout.strip().splitlines()[-1])
        return j["shots"], ("화면 오류: " + "; ".join(j["errors"][:5])) if j["errors"] else ""
    except (OSError, subprocess.TimeoutExpired) as e:
        return [], f"화면을 찍지 못함({type(e).__name__})"
    finally:
        srv.shutdown()


def write_csv(p, head, rows):
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)


def sweep(out):
    """묶음 안의 모든 글 파일을 가리고, 다시 훑어 남은 것이 없는지 확인해요."""
    found, left, texts, pics = {}, {}, 0, 0
    for p in sorted(out.rglob("*")):
        if not p.is_file():
            continue
        if p.suffix in (".png", ".jpg"):
            pics += 1
            continue
        s = p.read_text(encoding="utf-8")
        t, n = mask(s)
        texts += 1
        if n:
            found[str(p.relative_to(out))] = n
            p.write_text(t, encoding="utf-8")
        again = mask(t)[1]
        if again and mask(t)[0] != t:
            left[str(p.relative_to(out))] = again
    return {"글 파일": texts, "그림": pics, "그림 안내": "로그인하지 않은 로컬 화면만 찍어서 아이디·가상투자 값이 들어갈 수 없어요. 글 검사로는 그림 속 글자를 확인하지 못해요.",
            "가린 곳": found, "가린 뒤에도 남은 곳": left, "통과": not left, "규칙": [r[0] for r in RULES] + ["환경 비밀값"]}


def main():
    a = sys.argv
    if "--out" not in a:
        sys.exit("--out 폴더 를 적어 주세요")
    out = Path(a[a.index("--out") + 1]).resolve()
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} 가 비어 있지 않아요. 새 폴더 이름을 적어 주세요.")
    now = datetime.now(KST)
    d = {k: out / k for k in ("1_종목", "2_항목", "3_검사", "4_화면_음성")}
    for p in d.values():
        p.mkdir(parents=True, exist_ok=True)
    D = factbase.load("amend.json")
    if D:
        write_csv(d["1_종목"] / "전체종목.csv", STOCK_HEAD, stock_rows(D))
        S = {**D["summary"], "as_of_timestamp": D["as_of_timestamp"], "max_age_hours": D["max_age_hours"], "source_tier": D["source_tier"], "source_url": AMEND_URL}
        (d["1_종목"] / "요약.json").write_text(json.dumps(S, ensure_ascii=False, indent=1), encoding="utf-8")
    cats, holds = cat_rows(now)
    write_csv(d["2_항목"] / "15개_항목_상태.csv", CAT_HEAD, cats)
    write_csv(d["2_항목"] / "보류_미확인_목록.csv", HOLD_HEAD, holds)
    gate = run_gate(d["3_검사"]) if "--no-gate" not in a else None
    write_csv(d["3_검사"] / "캐시_자료_집계.csv", ["파일", "종류", "크기(KB)", "맨 위 칸 수", "갱신 시각"], cache_rows())
    tok = Path(a[a.index("--tokens") + 1]) if "--tokens" in a else None
    if tok:
        shutil.copy(tok, d["3_검사"] / "토큰_사용량.csv")
    shots, err = shoot(d["4_화면_음성"]) if "--no-screens" not in a else ([], "이번에는 화면을 찍지 않음")
    md, new = checklist(shots)
    (out / "5_로그인_화면_체크리스트.md").write_text(md, encoding="utf-8")
    s = (D or {}).get("summary")
    L = ["# 인베스트 보드 점검 묶음", "", f"만든 때: {now:%Y-%m-%d %H:%M} (한국 시간)", "",
         "로그인 없이 만든 검토용 자료예요. 아이디·비밀번호는 드리지 않고 요청하지도 말아 주세요. 투자 권유가 아니라 자료 점검용이에요.", "",
         "## 한눈에", "",
         (f"- 종목 {s['all']}곳(국내 {s['kr']}, 미국 {s['us']}, 가상자산 {s['coin']}): 확인 {s['ok']}, 보류 {s['hold']}, 미확인 {s['unknown']}, 대상 아님 {s['na']}\n"
          f"- 고위험 정정 {s['high']}곳, 다중 정정 주의 {s['caution']}곳, 내용 확인 전 {s['unparsed']}곳, 원문 일부 미확인 {s['unread']}곳, 조회 기간 외 정정이 있는 곳 {s['out']}곳\n"
          f"- 수정주가 의심 {s.get('px_bad', '미확인')}곳, 큰 하루 변동 {s.get('px_jump', '미확인')}곳, 일봉 미확인 {s.get('px_unknown', '미확인')}곳") if s else "- 전체 종목 현황: **미확인**(amend.json 이 아직 없음)",
         f"- 15개 항목: 최신 {sum(r[6] == '최신' for r in cats)}, 일부 만료 {sum(r[6] == '일부 만료' for r in cats)}, 일부 누락 {sum(r[6] == '일부 누락' for r in cats)}, 대상 아님 {sum(not r[1] for r in cats)}(가상투자)",
         f"- 만료(보류) {sum(r[7] for r in cats)}건, 누락(미확인) {sum(r[8] for r in cats)}건(같은 자료를 쓰는 항목마다 셈)",
         "- 머지 전 검사(gate): " + ("돌리지 않음" if gate is None else f"{len(gate['단계'])}단계 " + ("모두 통과" if gate["통과"] else "실패")),
         "- 토큰 사용량: " + ("3_검사/토큰_사용량.csv" if tok else "**미확인**(이 스크립트는 AI 사용 기록을 볼 수 없어 따로 받은 표가 있을 때만 넣어요)"),
         f"- 화면: {len(shots)}개 항목" + (f" · {err}" if err else ""),
         "- 음성: 소리 대신 읽을 글(원문)과 발음 정규화한 글을 나란히 담았어요.", "",
         "## 읽는 법", "",
         "- `보류`는 지난 값이 있지만 이번에 새로 못 받은 것, `미확인`은 값이 없는 것이에요. 추정으로 채우지 않았어요.",
         "- `수정주가 의심`은 일봉에 하루 제한폭(국내 ±30%)을 넘는 끊김이 있고 그 앞뒤 14일에 무상증자·분할·감자 공시가 있다는 뜻이에요(오류 확정 아님). 그런 공시가 없으면 `큰 변동`으로, 실제 급등락이거나 시간외 값이 섞인 것일 수 있어요. 미국은 거의 반토막·두 배일 때만 `큰 변동`으로 적어요.",
         "- `resolved`가 False 인 줄은 원문이나 자료를 더 확인해야 해요.",
         "- 로그인해야 보이는 곳은 `5_로그인_화면_체크리스트.md`에 빠진 채로 적어 뒀어요."]
    (out / "읽어보기.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    rep = sweep(out)
    (out / "6_민감정보_검사.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    if not rep["통과"]:
        sys.exit("가려지지 않은 값이 있어 zip 을 만들지 않았어요: " + ", ".join(rep["가린 뒤에도 남은 곳"]))
    z = shutil.make_archive(str(out.parent / f"{out.name}"), "zip", out)
    print("\n".join(L[7:18]))
    print("민감정보 검사 통과 · 가린 파일", len(rep["가린 곳"]), "·", z)
    if new:
        print("분류가 필요한 새 경로:", ", ".join(new))
    return 0 if gate is None or gate["통과"] else 1


if __name__ == "__main__":
    sys.exit(main())
