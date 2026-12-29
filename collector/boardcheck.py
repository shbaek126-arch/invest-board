"""로그인 없이 보는 전체 보드 점검 묶음 (2026-12-22 사용자 요청)

외부 AI·외부 사람에게 보드 검토를 맡길 때 아이디·비밀번호를 주지 않고 이 묶음을 줘요(CLAUDE.md 필수 원칙 8).
보드 자료 파일과 로컬 화면만 쓰고, 로그인·워커 저장소(KV)·모의투자 값에는 접근하지 않아요. AI 를 쓰지 않아요.

  python3 collector/boardcheck.py --out 폴더 [--no-screens] [--no-gate] [--tokens 토큰.csv]
  먼저 python3 collector/datasync.py pull 로 최신 자료를 받아 두세요. 화면은 playwright 가 있어야 찍혀요(없으면 '미확인'으로 남김).

만드는 것: 1_종목(전수) · 2_항목(21개 상태) · 3_검사(gate·토큰·캐시) · 4_화면_음성 · 5_로그인_화면_체크리스트.md · 6_민감정보_검사.json · 7_검수로그(등급 사유·등급 미확인 대기열·권유성 표현) · 읽어보기.md · zip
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
import cryptoobs  # noqa: E402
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
    ("모의투자 값", re.compile(r"([\"'](?:lots|pos)[\"']\s*:\s*)(?:\[[^\]]*\]|\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})"), r'\1"' + MASK + '"'),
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
STOCK_HEAD = ["종목코드", "이름", "시장", "들어 있는 곳", "정정 확인 상태", "보류·미확인 이유", "정정 건수", "조회 기간 외 정정", "등급", "정정 차수", "정정 주체", "등급 이유", "원문 미확인 서류", "본문 열람", "공급계약 정정(계약별)", "내용이 바뀐 계약",
              "수정주가 점검", "큰 변동 원인", "가격 끊긴 날", "끊김(%)", "가까운 주식 수 공시", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved"]
MK = {"kr": "국내", "us": "미국", "coin": "가상자산"}
GRADE = {"high": "고위험 정정", "caution": "다중 정정 주의", "unknown": "다중 정정(내용 확인 전)"}


def stock_rows(D):
    out = []
    for code, x in D["items"].items():
        a = next((a for a in x["alerts"] if a["grade"] == x.get("grade")), {})
        p = x.get("px") or {}
        g = p.get("gap") or {}
        out.append([code, x["name"], MK[x["mk"]], "·".join(x["tags"]), x["status"], x.get("reason") or "", x["n_amend"] if x["status"] in ("확인", "보류") else "미확인",
                    x["n_out"] if x["status"] in ("확인", "보류") else "미확인", GRADE.get(x.get("grade"), ""), a.get("round") or "", a.get("by") or "", a.get("why") or "", x.get("unread") or 0, x.get("body") or "미확인", "" if x.get("n_deals") is None else x["n_deals"], "" if x.get("n_deals_changed") is None else x["n_deals_changed"],
                    p.get("status") or ("대상 아님" if x["mk"] == "coin" else "미확인"), p.get("cause") or "", g.get("d", ""), g.get("pct", ""), (p.get("event") or {}).get("t", ""),
                    x["as_of_timestamp"], x["max_age_hours"], x["source_tier"], x["source_url"], x["resolved"]])
    return out


OBS_KEYS = ["asset", "stage", "metric_key", "value", "unit", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "layer", "note"]
OBS_HEAD = ["코인", "연결 단계", "지표", "값", "단위", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "갈래", "설명"]
DEAL_HEAD = ["종목코드", "이름", "공시일", "계약번호", "계약 구분(계약일자 / 상대방 / 계약명)", "계약금액(원)", "계약 시작", "계약 종료", "이 계약의 정정 수", "바뀐 내용", "본문 읽음", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved"]


def deal_rows(D):
    ch = lambda c: f"{c['k']}: {c['before'] or '-'} → {c['after'] or '-'}" + (f" (1년 이상 지연, {c['days']}일)" if (c.get('days') or 0) >= 365 else "") if c["before"] or c["after"] else f"{c['k']}: {c['item']}"  # noqa: E731
    return [[code, x["name"], g["d"], g["contract_no"] or "양식에 칸 없음", g["key"] or "미확인", g["amount"] or "미확인", g["start"] or "미확인", g["end"] or "미확인", g["n"],
             " · ".join(ch(c) for c in g["changes"]) or ("없음" if g["parsed"] else "미확인"), g["parsed"], g["as_of_timestamp"], g["max_age_hours"], g["source_tier"], g["source_url"], g["resolved"]]
            for code, x in D["items"].items() for g in x.get("deals") or []]


# ---------------------------------------------------------------- 7. 검수 로그 (2026-12-22 사용자 요청)
HIGH_WHY = re.compile(r"정정요구·명령 이력|(?:합병·분할비율|발행가액|모집규모|위험) 관련 정정|일정 지연|거래 해지·철회·중단|1년 이상 지연")
QUEUE_HEAD = ["종목코드", "이름", "시장", "공시일", "서류", "지금 등급", "등급 상태", "확인할 것", "source_url", "resolved"]
GRADE_LOG = ["종목코드", "이름", "공시일", "서류", "등급", "등급 이유", "검수 결과", "source_url"]
WORD_LOG = ["종목", "줄", "찾은 표현", "구분", "문장"]
ADVICE = re.compile(r"(?:매수|매도)\s*(?:추천|의견|하세요|하시|권유|기회|타이밍)|강력\s*매수|사세요|파세요|담으세요|(?:목표|적정)\s*주?가|비중\s*(?:확대|축소)|추격\s*(?:매수|자제)|신규\s*진입|저가\s*매수|손절|익절")
# 투자지표 해설처럼 보드가 직접 쓴 글에서 더 넓게 찾는 지시 말투('순매수', '비중이 큰' 같은 사실 설명은 걸리지 않음)
DIRECT = re.compile(ADVICE.pattern + r"|나눠\s*(?:서\s*)?(?:사|담|넣|팔|대응)|비중(?:을|은)?\s*(?:조금\s*)?(?:줄이|줄여|늘리|늘려|낮추|낮춰|높이|높여|지키|조절)|현금(?:을|\s*비중)|(?:사지|팔지|담지|사고팔지)\s*마|(?:이익|수익)(?:을|\s*일부를)?\s*챙기|(?:줄이|늘리|갈아타|피하|기다리|정리하|대응하)세요|(?:살|팔|담을)\s*(?:때|기회)(?:예|이)|분할\s*(?:매수|매도)|따라\s*사", re.S)
QUOTED = re.compile(r"기사예요|기사가 나왔|같은 기사도|리포트는|이유로는")


def grade_log(D):
    """등급마다 이유가 고위험 기준과 맞는지. 고위험인데 기준에 없는 이유거나, 이유가 비었으면 '확인 필요'."""
    out = []
    for code, x in D["items"].items():
        for a in x.get("alerts") or []:
            w = a.get("why") or ""
            bad = not w or (a["grade"] == "high") != bool(HIGH_WHY.search(w))
            out.append([code, x["name"], a["d"], a["base"], GRADE.get(a["grade"], a["grade"]), w or "이유 없음", "확인 필요: 등급과 이유가 맞지 않음" if bad else "기준과 맞음", a["u"]])
    return out


def grade_queue(D):
    """등급을 확정하지 못한 것만 모은 대기열. 짐작으로 등급을 올리거나 내리지 않고 원문을 읽을 때까지 남겨요."""
    out = []
    for code, x in D["items"].items():
        for a in x.get("alerts") or []:
            if a["unread"] or a["grade"] == "unknown":
                st = "등급 없음(내용 확인 전)" if a["grade"] == "unknown" else "잠정(읽은 범위까지만)"
                out.append([code, x["name"], MK[x["mk"]], a["d"], a["base"], GRADE.get(a["grade"], a["grade"]), st, ", ".join(a["unread"]) or a["why"], a["u"], False])
        if str(x.get("body") or "").startswith("본문 미열람") and x.get("n_amend"):
            out.append([code, x["name"], MK[x["mk"]], x["list"][0]["d"] if x.get("list") else "", f"SEC 정정 제출 {x['n_amend']}건", "등급 없음", "본문 미열람", "정정 본문 전체", x["source_url"], False])
    return out


def word_log(md):
    """음성 글에서 권유로 들릴 수 있는 표현. 기사·리포트 제목을 옮긴 줄은 '인용', 보드가 쓴 문장은 '보드 문장'으로 나눠요."""
    out, who = [], ""
    for i, t in enumerate(md.splitlines(), 1):
        if t.startswith("## "):
            who = t[3:].split(" (")[0]
        elif t.startswith("- 화면 글: "):
            out += [[who, i, m, "인용(기사·리포트 제목)" if QUOTED.search(t) else "보드 문장: 확인 필요", t[9:][:300]] for m in dict.fromkeys(ADVICE.findall(t))]
    return out


def top_line(s):
    """묶음 맨 위에 늘 붙는 한 줄(2026-12-22 사용자 요청): 이 묶음으로 알 수 없는 것부터 밝혀요."""
    n = (s or {}).get("us_unread")
    return f"**미국 {'미확인' if n is None else f'{n}곳'} 본문 미열람 · 가상자산 판정 보류(D1 실서버 반영 여부 별도 확인) · 로그인 후 화면 미포함**"


def text_log(who, obj, path=""):
    """보드가 직접 쓴 해설(투자지표 등)의 모든 글을 훑어 지시 말투를 찾아요. 줄 칸에는 글이 있는 자리 이름을 적어요."""
    if isinstance(obj, dict):
        return [r for k, v in obj.items() for r in text_log(who, v, f"{path}.{k}".strip("."))]
    if isinstance(obj, (list, tuple)):
        return [r for i, v in enumerate(obj) for r in text_log(who, v, f"{path}.{i}".strip("."))]
    if not isinstance(obj, str):
        return []
    return [[who, path, m, "보드 문장: 확인 필요", obj[:300]] for m in dict.fromkeys(x.group(0) for x in DIRECT.finditer(obj))]


# ---------------------------------------------------------------- 2. 21개 항목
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
    "/api/backup": ("관리자", "계정·목록 백업 날짜 보기와 되살리기", "없음", "시험 계정으로 되살린 뒤 목록이 돌아오는지(값은 화면에 안 나옴)"),
    "/api/watch": ("로그인한 사람", "내 관심종목 저장", "빈 관심종목 화면", "시험 종목 1개를 넣은 관심종목 칸"),
    "/api/track": ("로그인한 사람", "내 감시 목록 저장", "공용 감시 목록 화면", "일반 계정의 감시 목록 추가·삭제 버튼"),
    "/api/vpf": ("본인만", "모의투자 수량·평단가", "빈 모의투자 화면", "지어낸 숫자를 넣은 모의투자 합계 화면(실제 값 금지)"),
    "/api/review": ("로그인한 사람", "내 관찰 카드 목록 보기·넣기·빼기", "공용 카드 화면(버튼 없음)", "시험 계정으로 넣고 뺀 관찰 카드가 다른 계정에 보이지 않는지"),
    "/api/coins": ("로그인한 사람", "내 관심 코인 8종·추적 코인 넣기·빼기", "처음 목록(4종) 화면", "시험 계정으로 넣고 뺀 코인이 다른 계정에 보이지 않는지"),
    "/permits.json": ("관리자", "허락받은 출처 목록", "없음", "일반 계정으로 열면 막히는지"),
    "/api/permit-notes": ("관리자", "허락 답장 원문 보기·넣기", "없음", "외부 검토 대상 아님(남의 메일 글)"),
    "/api/research-req": ("관리자", "딥리서치 초안 요청", "버튼 없는 화면", "관리자에게만 보이는 '초안 요청' 버튼"),
    "/api/tts": ("로그인한 사람", "종목 음성 만들기", "읽을 글과 정규화한 글", "실제 재생 소리(사람이 듣고 확인)"),
    "/api/crypto-board": ("로그인한 사람", "가상자산 가드레일 판정", "보드 화면의 자료 없음 상태", "레짐을 넣었을 때의 판정 카드와 D1 저장 여부(규제 연동 위험은 미산출)"),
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
    L += [f"- [ ] {n}" for n in miss] or ["- 없음(21개 항목 모두 PC·휴대폰으로 찍었어요)"]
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
    return {"글 파일": texts, "그림": pics, "그림 안내": "로그인하지 않은 로컬 화면만 찍어서 아이디·모의투자 값이 들어갈 수 없어요. 글 검사로는 그림 속 글자를 확인하지 못해요.",
            "가린 곳": found, "가린 뒤에도 남은 곳": left, "통과": not left, "규칙": [r[0] for r in RULES] + ["환경 비밀값"]}


def main():
    a = sys.argv
    if "--out" not in a:
        sys.exit("--out 폴더 를 적어 주세요")
    out = Path(a[a.index("--out") + 1]).resolve()
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} 가 비어 있지 않아요. 새 폴더 이름을 적어 주세요.")
    now = datetime.now(KST)
    d = {k: out / k for k in ("1_종목", "2_항목", "3_검사", "4_화면_음성", "7_검수로그")}
    for p in d.values():
        p.mkdir(parents=True, exist_ok=True)
    D = factbase.load("amend.json")
    if D:
        write_csv(d["1_종목"] / "전체종목.csv", STOCK_HEAD, stock_rows(D))
        write_csv(d["1_종목"] / "공급계약_계약별.csv", DEAL_HEAD, deal_rows(D))
        S = {**D["summary"], "as_of_timestamp": D["as_of_timestamp"], "max_age_hours": D["max_age_hours"], "source_tier": D["source_tier"], "source_url": AMEND_URL}
        (d["1_종목"] / "요약.json").write_text(json.dumps(S, ensure_ascii=False, indent=1), encoding="utf-8")
    cats, holds = cat_rows(now)
    write_csv(d["2_항목"] / "21개_항목_상태.csv", CAT_HEAD, cats)
    write_csv(d["2_항목"] / "보류_미확인_목록.csv", HOLD_HEAD, holds)
    gate = run_gate(d["3_검사"]) if "--no-gate" not in a else None
    write_csv(d["3_검사"] / "캐시_자료_집계.csv", ["파일", "종류", "크기(KB)", "맨 위 칸 수", "갱신 시각"], cache_rows())
    tok = Path(a[a.index("--tokens") + 1]) if "--tokens" in a else None
    if tok:
        shutil.copy(tok, d["3_검사"] / "토큰_사용량.csv")
    shots, err = shoot(d["4_화면_음성"]) if "--no-screens" not in a else ([], "이번에는 화면을 찍지 않음")
    gl = grade_log(D) if D else []
    write_csv(d["7_검수로그"] / "등급사유_검수.csv", GRADE_LOG, gl)
    gq = grade_queue(D) if D else []
    write_csv(d["7_검수로그"] / "등급_미확인_대기열.csv", QUEUE_HEAD, gq)
    vm = d["4_화면_음성"] / "음성_글.md"
    wl = word_log(vm.read_text(encoding="utf-8")) if vm.exists() else None
    write_csv(d["7_검수로그"] / "권유표현_검수.csv", WORD_LOG, wl if wl is not None else [["", "", "", "미확인", "이번 묶음에 음성 글이 없어 검수하지 못함"]])
    IND = factbase.load("indicators.json")
    il = text_log("투자지표", IND) if IND else None
    write_csv(d["7_검수로그"] / "권유표현_투자지표.csv", ["화면", "자리", "찾은 표현", "구분", "문장"], il if il is not None else [["투자지표", "", "", "미확인", "이번에 투자지표 자료를 못 받아 검수하지 못함"]])
    md, new = checklist(shots)
    (out / "5_로그인_화면_체크리스트.md").write_text(md, encoding="utf-8")
    s = (D or {}).get("summary")
    OB = cryptoobs.load()
    CO = cryptoobs.status(OB)
    write_csv(d["1_종목"] / "가상자산_관측.csv", OBS_HEAD, [[o.get(k, "") for k in OBS_KEYS] for o in OB.get("observations") or []] + [[p["asset"], "", p["metric_key"], "PENDING_SOURCE", "", "", "", "", "", "", p["why"]] for p in OB.get("pending") or []])
    L = ["# 인베스트 보드 점검 묶음", "", f"만든 때: {now:%Y-%m-%d %H:%M} (한국 시간)", "",
         "로그인 없이 만든 검토용 자료예요. 아이디·비밀번호는 드리지 않고 요청하지도 말아 주세요. 투자 권유가 아니라 자료 점검용이에요.", "",
         "## 한눈에", "",
         top_line(s), "",
         "- **가상자산: " + (f"관측값 수집기 {CO['collector']}, 관측값 {CO['n']}건(" + ", ".join(f"{p['name']} {p['n']}건" for p in CO["pipeline"]) + "). 저장소(D1) 연결은 로그인한 화면에서만 보여 이 묶음에서는 미확인.** " + CO["note"]),
         f"- **미국 {s['us']}곳: 본문 미열람.** SEC 정정 제출(/A) 건수만 셌고(정정이 있는 곳 {s.get('us_unread', '미확인')}), 등급은 매기지 않았어요." if s else "- 미국 종목: **미확인**",
         (f"- 종목 {s['all']}곳(국내 {s['kr']}, 미국 {s['us']}, 가상자산 {s['coin']}): 확인 {s['ok']}, 보류 {s['hold']}, 미확인 {s['unknown']}, 대상 아님 {s['na']}\n"
          f"- 고위험 정정 종목 {s['high']}곳(서류 {s.get('high_docs', '미확인')}건), 다중 정정 주의 {s['caution']}곳, 내용 확인 전 {s['unparsed']}곳, 원문 일부 미확인 {s['unread']}곳, 조회 기간 외 정정이 있는 곳 {s['out']}곳\n"
          f"- 수정주가 의심 {s.get('px_bad', '미확인')}곳, 큰 하루 변동 {s.get('px_jump', '미확인')}곳, 일봉 미확인 {s.get('px_unknown', '미확인')}곳. 큰 변동의 원인은 미확인(공시·거래소 공지 대조 전)\n"
          f"- 공급계약 정정 {s.get('deals', '미확인')}건(계약별), 내용이 바뀐 계약 {s.get('deals_changed', '미확인')}건, 원문 미확인 {s.get('deals_unread', '미확인')}건, 기간이 365일 이상 늦춰진 계약 {s.get('deals_long', '미확인')}건") if s else "- 전체 종목 현황: **미확인**(amend.json 이 아직 없음)",
         f"- 21개 항목: 최신 {sum(r[6] == '최신' for r in cats)}, 일부 만료 {sum(r[6] == '일부 만료' for r in cats)}, 일부 누락 {sum(r[6] == '일부 누락' for r in cats)}, 대상 아님 {sum(not r[1] for r in cats)}(모의투자)",
         f"- 만료(보류) {sum(r[7] for r in cats)}건, 누락(미확인) {sum(r[8] for r in cats)}건(같은 자료를 쓰는 항목마다 셈)",
         "- 머지 전 검사(gate): " + ("돌리지 않음" if gate is None else f"{len(gate['단계'])}단계 " + ("모두 통과" if gate["통과"] else "실패")),
         "- 토큰 사용량: " + ("3_검사/토큰_사용량.csv" if tok else "**미확인**(이 스크립트는 AI 사용 기록을 볼 수 없어 따로 받은 표가 있을 때만 넣어요)"),
         f"- 화면: {len(shots)}개 항목" + (f" · {err}" if err else ""),
         f"- 검수 로그: 등급 {len(gl)}건 중 이유가 기준과 안 맞는 것 {sum(r[6] != '기준과 맞음' for r in gl)}건, 권유성 표현 " + ("미확인" if wl is None else f"{len(wl)}건(보드 문장 {sum(r[3].startswith('보드') for r in wl)}, 기사·리포트 인용 {sum(r[3].startswith('인용') for r in wl)})") + ", 투자지표 해설의 지시 말투 " + ("미확인" if il is None else f"{len(il)}건") + f", 등급 미확인 대기열 {len(gq)}건(국내 {sum(r[2] == '국내' for r in gq)}, 미국 {sum(r[2] == '미국' for r in gq)})",
         "- 음성: 소리 대신 읽을 글(원문)과 발음 정규화한 글을 나란히 담았어요.", "",
         "## 읽는 법", "",
         "- `보류`는 지난 값이 있지만 이번에 새로 못 받은 것, `미확인`은 값이 없는 것이에요. 추정으로 채우지 않았어요.",
         "- `수정주가 의심`은 일봉에 하루 제한폭(국내 ±30%)을 넘는 끊김이 있고 그 앞뒤 14일에 무상증자·분할·감자 공시가 있다는 뜻이에요(오류 확정 아님). 그런 공시가 없으면 `큰 변동`이고, 원인은 `원인 미확인(공시·거래소 공지 대조 전)`으로 둬요. 미국은 거의 반토막·두 배일 때만 `큰 변동`으로 적어요.",
         "- `resolved`가 False 인 줄은 원문이나 자료를 더 확인해야 해요.",
         "- 로그인해야 보이는 곳은 `5_로그인_화면_체크리스트.md`에 빠진 채로 적어 뒀어요."]
    (out / "읽어보기.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    rep = sweep(out)
    (out / "6_민감정보_검사.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    if not rep["통과"]:
        sys.exit("가려지지 않은 값이 있어 zip 을 만들지 않았어요: " + ", ".join(rep["가린 뒤에도 남은 곳"]))
    z = shutil.make_archive(str(out.parent / f"{out.name}"), "zip", out)
    print("\n".join(L[6:22]))
    print("민감정보 검사 통과 · 가린 파일", len(rep["가린 곳"]), "·", z)
    if new:
        print("분류가 필요한 새 경로:", ", ".join(new))
    return 0 if gate is None or gate["통과"] else 1


if __name__ == "__main__":
    sys.exit(main())
