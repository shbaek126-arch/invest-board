"""정정 이력 장부 (2026-12-22 사용자 요청) — 무료, AI 없음

왜: 보드 자료는 새 값으로 덮어쓰기 때문에, 출처가 지난 값을 고치거나 보이토스가 글을 다시 써도 예전 내용이 사라졌어요.
이 모듈은 23개 분석 항목에서 '이미 정해진 값'(지난 날짜의 숫자, 같은 날 브리핑, 종목별 한 줄 정리 …)을 지난번과 견줘
바뀐 것만 장부에 한 줄씩 더해요. 한 번 적은 줄은 고치거나 지우지 않아요(append-only).

  python collector/corrections.py            견주고 장부·화면 파일 저장 (health.yml 이 1시간마다)
  python collector/corrections.py --dry      저장하지 않고 결과만 출력
  python collector/corrections.py --verify   장부 순번·필수 칸 점검

파일(모두 data 브랜치)
  docs/corrections/YYYY-MM.json   장부 원본. 줄은 뒤에만 붙어요. datasync.py push 가 앞 줄이 바뀌면 올리기를 거절해요.
  docs/corrections.json           화면용: 항목마다 최근 줄, 보류·미확인 목록, 건수 (매번 다시 만듦)
  data/corrections_snap.json      지난번 값 (견주기용)

한 줄의 칸: seq, at(보드가 알아챈 일시), cat, kind(정정·추가·누락·다시 정리·공시 정정), item, field, period, reason, before, after,
           as_of_timestamp, max_age_hours, source_tier, source_url, resolved
이유를 모르면 추측하지 않고 '사유 미확인'으로 적어요. 모의투자 수량·평단가 같은 개인 값은 읽지도 적지도 않아요.
"""
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import amend  # noqa: E402
import datasync  # noqa: E402
import factbase  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
LEDGER = D / "corrections"
VIEW = D / "corrections.json"
SNAP = ROOT / "data" / "corrections_snap.json"
KST = timezone(timedelta(hours=9))

CATS = {"advisor": "보이토스 비서 브리핑", "insight": "보이토스 인사이트", "gauge": "투자지표", "events": "지표해석", "crypto": "가상자산 동향", "industry": "산업 흐름", "cmdt": "원자재·산업",
        "trade": "수출입 동향", "money": "기관·수급", "theme": "국내 테마", "staples": "필수 소비재", "vinv": "모의투자", "track": "종목 감시", "krx": "한국거래소", "own": "지분구조",
        "profile": "회사 프로필", "discover": "종목 발굴", "review": "투자검토", "my_pattern_chart": "내패턴_챠트", "xrp": "코인 추적_1종",
        "liq": "신용·유동성 모니터", "policy": "정책·규제·관세 레이더", "earn": "실적·가이던스 캘린더"}
KEEP_VIEW = 30     # 화면 파일에 항목마다 싣는 최근 줄 수(전체는 월별 장부)
MAX_PER_RUN = 80   # 한 번에 항목마다 적는 줄 수. 넘으면 나머지는 한 줄로 묶어 건수를 적어요
SETTLE = 2         # 오늘·어제 값은 아직 바뀌는 중이라 이 날수보다 지난 값만 견줘요
WINDOW = 90        # 하루 단위 값은 최근 90일만
TEXT, SHOW = 600, 200  # 견주기용으로 간직하는 글 길이, 장부에 적는 길이(달라진 곳 둘레)
NEED = ("seq", "at", "cat", "kind", "item", "field", "reason", "before", "after", "as_of_timestamp", "max_age_hours", "source_tier", "source_url", "resolved")
NEED2 = ("round", "by", "parsed", "prev_ref")


def _iso(d):
    d = str(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if re.fullmatch(r"\d{8}", d) else d


def _txt(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    v = re.sub(r"\s+", " ", str(v)).strip()
    return v[:TEXT] + ("…" if len(v) > TEXT else "") if v else None


class Facts:
    """항목 하나·파일 하나에서 뽑은 '정해진 값'. 열쇠는 '대상|칸|시점'(시점 없으면 빈칸)."""

    def __init__(self, today):
        self.v, self.url = {}, {}
        self.hi = (today - timedelta(days=SETTLE)).strftime("%Y-%m-%d")
        self.lo = (today - timedelta(days=WINDOW)).strftime("%Y-%m-%d")

    def put(self, item, field, period, value, url=None):
        k = "|".join(str(x or "").replace("|", "/") for x in (item, field, period))
        self.v[k] = _txt(value)
        if url:
            self.url[k] = url

    def day(self, item, field, d, value, url=None):
        d = _iso(d)[:10]
        if self.lo <= d <= self.hi:
            self.put(item, field, d, value, url)


# ---------------------------------------------------------------- 항목별로 견줄 값
def _notes(F, j):
    n = {}
    for x in sorted(j["notes"], key=lambda x: x.get("written") or ""):
        n[x["date"]] = n.get(x["date"], 0) + 1
        nm = "오늘 노트" + (f" {n[x['date']]}번째" if n[x["date"]] > 1 else "")
        for k, lb in (("headline", "제목"), ("summary", "요약"), ("long", "긴 흐름")):
            F.put(nm, lb, x["date"], x.get(k))


def _brief(tab):
    def f(F, j):
        t = (j.get("tabs") or {}).get(tab)
        if t is None:
            raise KeyError(f"{tab} 브리핑이 비어 있음")
        for k, lb in (("title", "제목"), ("summary", "요약"), ("changes", "달라진 점")):
            F.put("보이토스 브리핑", lb, j["written"][:10], t.get(k))
    return f


def _mood(F, j):
    for d, ms in j["days"].items():
        for m, x in ms.items():
            F.day(m, "뉴스 건수(호재/악재)", d, f"{x.get('n')}건({x.get('pos')}/{x.get('neg')})")


def _sector(F, j):
    for d, x in j["days"].items():
        for k, v in (x.get("s") or {}).items():
            F.day(k, "분야 뉴스 건수", d, v)


def _gauge(F, j):
    for c in j["cards"]:
        for d, v in [[c.get("date"), c.get("value")]] + [p for p in c.get("ser") or [] if len(p) > 1]:
            if d:
                F.day(c["name"], "값", d, v)


def _etf(F, j):
    for c, x in (j.get("etf") or {}).items():
        for r in (x or {}).get("rows") or []:
            F.day(f"{c} 현물 ETF", "하루 순유입(백만 달러)", r[0], r[1])


def _obs(F, j):
    for a, h in (j.get("hist") or {}).items():
        for d, v in h.items():
            for k, lb in (("total", "전체 발행량(개)"), ("circ", "유통량(개)")):
                if d < max(h):  # 오늘 값은 하루 안에 새로 고쳐지는 것이 정상
                    F.day(f"{a} 공식 공급량", lb, d, v.get(k))


def _coinpx(F, j):
    for i, x in (j.get("items") or {}).items():
        for r in (x.get("rows") or [])[:-1]:  # 마지막 줄은 오늘 값이라 계속 바뀜. 출처가 바뀌면 다른 줄로 세요
            F.day(f"{i} 일봉({x.get('src')})", "종가(달러)", r[0], r[1])


def _trade(F, j):
    for m in j["months"][-24:]:
        for k, lb in (("exp", "수출(억 달러)"), ("imp", "수입(억 달러)"), ("bal", "무역수지(억 달러)"), ("exp_yoy", "수출 증가율(%)")):
            F.put("전체", lb, m["ym"], m.get(k), m.get("url"))
    for it in j["items"]:
        for r in it["ser"][-13:]:
            F.put(it["name"], "수출(억 달러)", r[0], r[1])


def _flows(F, j):
    for mk, nm in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        for r in j["investors"][mk]:
            for i, lb in ((1, "개인"), (2, "외국인"), (3, "기관")):
                F.day(nm, f"{lb} 순매수(억 원)", r[0], r[i])
    for r in j["deposit"]:
        F.day("증시 자금", "고객 예탁금(억 원)", r[0], r[1])


def _f13(F, j):
    for f in j["filers"]:
        F.put(f["name"], "13F 보유액(달러)", f.get("period"), f.get("total"),
              f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={f.get('cik')}&type=13F-HR")
        F.put(f["name"], "13F 종목 수", f.get("period"), f.get("n"))


def _inst(F, j):
    src = {s["id"]: s for s in j["sources"]}
    for r in j["ranks"]:
        for n, _, v in r["rows"]:
            F.put(n, f"{r['name']} 자산(10억 달러)", src[r["src"]]["as_of_timestamp"], v, src[r["src"]]["source_url"])


def _themes(F, j):
    nm = {c: s[0] for c, s in (j.get("stocks") or {}).items()}
    for g in j["groups"]:
        for t in g["themes"]:
            F.v[f"{t['name'].replace('|', '/')}|테마에 든 회사|"] = "·".join(sorted(nm.get(c, c) for c in t.get("codes") or [])) or None


def _watch(F, j):
    if not j.get("items"):
        raise ValueError("감시 종목이 비어 있음")
    for it in j["items"]:
        n = it["name"].split(" (")[0]
        for r in it.get("chart") or []:
            F.day(n, "종가", r[0], r[1])
        for r in it.get("flows") or []:
            F.day(n, "외국인 순매수(억 원)", r[0], r[1])
            F.day(n, "기관 순매수(억 원)", r[0], r[2])
        for x in it.get("disc") or []:
            m = re.search(r"rcpNo=(\d{14})", x.get("u") or "")
            if m:
                F.put(n, "공시 제목", f"{m.group(1)}", f"{x['d']} {x['t']}", x["u"])


def _watch_ai(F, j):
    nm = {i["id"]: i["name"].split(" (")[0] for i in (factbase.load("watch.json") or {}).get("items") or []}
    for k, x in j["items"].items():
        k = nm.get(k, k)
        F.put(k, "종합 점검 한 줄", "", x.get("headline"))
        F.put(k, "종합 점검 위험", "", x.get("risk"))


def _agenda(F, j):
    """확정된 날짜만. 예상 날짜는 공식 날짜가 나오면 바뀌는 게 정상이라 정정으로 세지 않아요."""
    for x in j["items"]:
        if x.get("resolved") and x.get("prec") == "day" and not x.get("guess"):
            F.put(x["name"], f"일정 {x['t']}", "", x["d"], x.get("source_url"))


def _feeds(key):
    """공식 자료(feeds.json)의 입찰 응찰률·월 매출. 같은 입찰일·같은 달의 값이 바뀌면 정정으로 봐요."""
    def run(F, j):
        for x in (j.get("items") or {}).get(key) or []:
            F.put(re.sub(r" \d+월", "", x["n"]), "발표 값", x["period"], x["v"], x["source_url"])
    return run


def _research(F, j):
    for k, x in j["items"].items():
        n = x.get("name") or k
        moat = x.get("core_moat")
        F.put(n, "딥리서치 핵심 경쟁력", "", json.dumps(moat, ensure_ascii=False) if isinstance(moat, (dict, list)) else moat)
        for s in x.get("sources") or []:
            F.put(n, f"딥리서치 출처 {s.get('id')}", "", f"{s.get('date')} {s.get('title')} ({ {'VERIFIED': '확정', 'CORROBORATED': '교차 확인', 'SINGLE_SOURCE': '단독 보도'}.get(s.get('status'), '확인 전') })", s.get("url"))
        for i, m in enumerate(x.get("model_disagreements") or []):
            F.put(n, f"딥리서치 이견 {i + 1}", "", m.get("topic") if isinstance(m, dict) else m)


def _industry(F, j):
    for k, x in j["items"].items():
        F.put(x.get("name") or k, "산업 진단 판정", "", f"{x['verdict']['state']}: {x['verdict']['text']}")
        for c, y in x["causes"].items():
            F.put(x.get("name") or k, f"산업 진단 까닭 {c}", "", f"{y['weight']}({y['effect']}): {y['text']}")
        for m in x["metrics"]:
            F.put(x.get("name") or k, f"산업 진단 숫자 {m['name']}", m["as_of_timestamp"][:10], m["value"], m["source_url"])


def _flow_ai(F, j):
    for x in j["issues"]:
        F.put(x["title"], "소식 인사이트 투자 관점", "", f"{x['view']['state']}: {x['view']['text']}")
        F.put(x["title"], "소식 인사이트 파급력", "", f"{x['reach']['level']}: {x['reach']['text']}")
        for c in x["companies"]:
            F.put(x["title"], f"연관 회사 {c['name']}", "", f"{c['rel']}: {c['text']}")


def _commodity(F, j):
    for i in j["items"]:   # 지난 고점·저점 값이 소리 없이 바뀌는지
        p = i.get("price")
        if p and p.get("full_year") and not p.get("basis"):   # 대신 쓰는 값은 나중에 거래소 값으로 바뀌어요
            for k, lb in (("hi", "1년 고점"), ("lo", "1년 저점")):
                F.put(i["name"], lb, p[k]["d"], p[k]["v"], i["source_url"])


def _commodity_ai(F, j):
    for k, x in j["items"].items():
        F.put(k, "원자재 풀이", "", x["headline"], next(iter(x["sources"].values()))["url"])


def _commodity_firms(F, j):
    lab = {"gain": "이익 쪽", "loss": "부담 쪽", "mixed": "엇갈림", "small": "영향 작음", "unk": "확인 안 됨"}
    for i, x in j["items"].items():
        for ln in x["links"]:
            f = j["firms"][ln["firm"]]
            F.put(f["name"], f"원자재 {i} 값이 오를 때", "", f"{lab[ln['rise']]}({ln['basis']}): {ln['why']}", f["src"][-1]["url"])


def _staples_firms(F, j):
    lab = {"org": "유기적 매출 성장", "vol": "출하량", "price": "가격", "gpm": "매출총이익률", "eps": "조정 주당순이익"}
    for f in j["firms"].values():
        o = f["off"]
        F.put(f["name"], "필수소비재 섹터", "", f["sector"], "https://stock.naver.com/")
        for k, lb in lab.items() if o else ():
            if o["m"][k]["v"] is not None:   # 분기마다 따로 적으니 새 분기는 바뀐 값이 아니에요
                F.put(f["name"], lb, o["end"], o["m"][k]["t"], o["source_url"])
    for f in (j.get("world") or {}).get("firms", ()):   # 🌐 세계 흐름의 업체
        for k in ("org", "vol", "price"):
            if f[k] is not None:
                F.put(f["name"], lab[k], j["world"]["period"], f"{f[k]:+.1f}%", f["source_url"])


def _staples(F, j):
    for k, x in j["firms"].items():
        for r in x["y"]:
            F.put(k, "연간 매출", r[0], r[1], x["source_url"])


def _staples_reports(F, j):
    for r in j["reports"]:
        F.put(r["revision_id"], "기관 리포트에 나온 회사", r["published_at"], "·".join(r["firms"]), r["source_url"])


def _event_dates(F, j):
    for x in j["items"]:
        if x.get("p"):   # 몇 월치 발표인지 적힌 것만 날짜가 옮겨졌는지 견줄 수 있어요
            F.put("발표 일정", f"{x['id']} {x['p']}", "", f"{x['d']} {x.get('tm') or ''}".strip(), x.get("source_url"))


def _event_reads(F, j):
    for x in j["readings"]:
        for k, lb in (("actual", "발표 결과"), ("impact", "결과 풀이 판정"), ("read", "결과 풀이")):
            F.put(x["event"], f"{x['period']} {lb}", x["released"], x[k], x["sources"][0]["url"])


def _monitor(cat):
    """세 항목의 읽는 법(monitor_guide.json). 숫자는 투자지표·일정 쪽 장부에 이미 남으므로 여기서는 글과 자료 연결 상태만 봐요."""
    def run(F, j):
        for x in j["items"]:
            if x["id"] == cat:
                for r in x["risk"]:
                    F.put(x["name"], f"조건 {r['when']}", "", r["then"], x["source_url"])
                for t in x.get("tracks") or []:   # 날짜가 없는 진행 중 법안·조치의 단계
                    F.put(t["name"], "단계", "", t["stage"], t["source_url"])
                for f in x["feeds"]:
                    F.put(x["name"], f"자료 연결 {f['name']}", "", {"linked": "연결됨", "planned": "준비 중"}[f["state"]], f.get("source_url") or x["source_url"])
    return run


def _laws(F, j):
    for x in j["items"]:   # 가상자산 법안의 단계가 바뀐 이력
        F.put(x["name"], "법안 단계", "", x["stage"], x["source_url"])


def _xrp_etf(F, j):
    for x in j["items"]:   # XRP ETF 의 성격과 수수료가 바뀐 이력
        F.put(x["name"], "성격", "", x["kind"], x["source_url"])
        F.put(x["name"], "수수료(연 %)", "", x["fee"], x["source_url"])


def _horizons(F, j):
    for x in j["log"]:   # 주마다 쌓는 기간별 판독. 지난 줄은 바뀌면 안 돼요
        for h, t in x["tags"].items():
            F.put("기간별 인사이트", f"{x['week']} {h} 판독", x["t"][:10], t)


def _own(F, j):
    for x in j["items"]:
        for r in x.get("trend") or []:
            F.put(x["name"], "최대주주 쪽 지분(%)", r[0], r[1], f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r[2]}" if len(r) > 2 and r[2] else x.get("dart"))
        for b in x.get("big") or []:
            if b.get("rcp"):
                F.put(x["name"], f"5% 보고 {b.get('who')} 지분(%)", b.get("d"), b.get("pct"), f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={b['rcp']}")


def _profile(F, j):
    for x in j["items"]:
        u = x.get("dart") or x.get("link")
        for k, lb in (("fin_y", "연간"), ("fin_q", "분기")):
            for r in x.get(k) or []:
                F.put(x["name"], f"{lb} 매출", r[0], r[1], u)
                F.put(x["name"], f"{lb} 영업이익", r[0], r[2] if len(r) > 2 else None, u)
        for r in x.get("staff") or []:
            F.put(x["name"], "직원 수", r[0], r[1], u)


def _ai_lines(fields):
    def f(F, j):
        for k, x in (j.get("cards") or j.get("items") or {}).items():
            for a, lb in fields:
                F.put(x.get("name") or k, lb, "", x.get(a))
    return f


def _deep(F, j):
    """항목별 인사이트의 공장·설비: 지금 단계와 완공 예정이 바뀌면 남겨요 (2026-12-27)"""
    for k, x in j["items"].items():
        for c in x.get("plants") or []:
            F.put(x.get("name") or k, "공장·설비 단계", c["title"], c.get("stage"))
            F.put(x.get("name") or k, "공장·설비 완공 예정", c["title"], c.get("end"))


def _fin(F, j):
    for x in (j.get("passed") or []) + (j.get("near") or []) + [i for i in j.get("items") or [] if isinstance(i, dict)] + (j.get("watch") or []):
        fin = x.get("fin") or {}
        for i, y in enumerate(fin.get("years") or []):
            for k, lb in (("rev", "매출"), ("op", "영업이익")):
                v = fin.get(k) or []
                F.put(x.get("name_kr") or x["name"], f"{lb}({fin.get('unit') or '원'})", y, v[i] if i < len(v) else None)


def _sprout(F, j):
    """새싹 후보 보조 점검: 같은 기간의 값을 다시 읽어 달라진 것만 남겨요 (2026-12-29)"""
    for x in j["items"].values():
        for k, lb, v in (("gpm", "매출총이익률(%)", "now"), ("listing", "상장 형태", "kind"), ("dilution", "잠재 희석률(%)", "pct")):
            f = x.get(k) or {}
            if f.get("resolved") and f.get("as_of_timestamp"):
                F.put(x["name"], lb, f"{f.get('per') or ''} {f['as_of_timestamp'][:10]}".strip(), f.get(v), f.get("source_url"))


def _xrp(F, j):
    for r in (j.get("etf") or {}).get("totals") or []:
        F.day("XRP 현물 ETF", "보유 XRP 개수", r[0], r[1])
        F.day("XRP 현물 ETF", "보유 금액(달러)", r[0], r[2])
    for d, x in ((j.get("chain") or {}).get("days") or {}).items():
        F.day("거래소 지갑", "XRP 합계", d, sum((x.get("ex") or {}).values()) or None)
        F.day("리플 에스크로", "묶인 XRP", d, x.get("escrow"))
    M = j.get("more") or {}
    for d, v in (M.get("supply") or {}).get("rows") or []:
        F.day("XRP 원장", "전체 발행량", d, v)
    for d, v in ((M.get("rlusd") or {}).get("rows") or [])[:-1]:  # 마지막 줄은 오늘 값이라 계속 바뀜
        F.day("RLUSD", "전체 발행량", d, v)
    for d, v in ((M.get("deriv") or {}).get("oi") or [])[:-1]:
        F.day("XRP 선물(OKX)", "미결제약정(달러)", d, v)


def _cointrack(F, j):
    for cid, L in (j.get("log") or {}).items():
        nm = ((j.get("items") or {}).get(cid) or {}).get("n") or cid
        for r in L:
            F.day(nm, "추적 판정(주간/월간/연간 온도)", r[0], f"{r[1]} ({r[2]}/{r[3]}/{r[4]})")


def _cointrack_ai(F, j):
    for x in (j.get("items") or {}).values():
        F.put(x["n"], "보이토스 추적 판단", x["t"][:10], f"{x['v']} {x['headline']}")


def _trigger(F, j):
    """매수 검토 트리거가 켜지고 꺼진 기록(log)은 뒤에만 더해요. 지난 줄이 달라지면 남겨요 (2026-12-29)"""
    for e in j.get("log") or []:
        F.day(e["name"], "매수 검토 트리거", e["d"], "켜짐" if e["on"] else "꺼짐")


def _mypattern(F, j):
    """내패턴_챠트의 단계 기록(log)은 뒤에만 더해요. 지난 줄이 달라지면 남겨요 (2026-12-31)"""
    for e in j.get("log") or []:
        F.put(e["name"], "차트 패턴 단계", e["at"], f"{e['stage']} {e['d']}")


def _krx(F, j):
    """거래소 공시의 제목은 바뀌지 않아요. 같은 접수번호의 제목이 달라졌을 때만 남겨요 (2026-12-31)"""
    for x in (j.get("items") or {}).values():
        for d, _, t, r in x.get("ev") or []:
            F.day(x["n"], f"거래소 공시 {r}", d, t)


def _krxpx(F, j):
    """거래소 확정 시세의 지난 값(선물·옵션 기록). 확정 값이라 바뀌면 거래소가 고친 것이에요 (2026-12-31)"""
    for k, nm in (("fut", "코스피200 선물"), ("opt", "코스피200 옵션")):
        for d, v in (j.get(k) or {}).get("log") or []:
            F.day(nm, "종가" if k == "fut" else "풋÷콜 거래대금", d, v.get("v") if k == "fut" else v.get("pcv"))


def _grow(F, j):
    """보드 종목 늘리기(grow.json)의 주별 기록과 뺀 기록은 뒤에만 더해요 (2026-12-31)"""
    for e in j.get("log") or []:
        F.put("보드 종목 늘리기", "그 주에 더한 종목", e["week"], ", ".join(e["add"]) or "없음")
    for e in j.get("out") or []:
        F.put(e["n"], "보드에서 뺀 까닭", e["d"], e["why"])


AI, API, FIL = "board_summary", "aggregator_api", "primary_filing"
AI_WHY = "보이토스 정리를 새 자료로 다시 씀"
SRC_WHY = "출처가 지난 값을 고침(사유 미확인)"
#  항목: [(파일, 뽑는 법, 최대 나이(시간), 출처 등급, 원래 출처 주소, 바뀐 이유)]
PLAN = {
    "advisor": [("advisor.json", _notes, 96, AI, None, AI_WHY)],
    "insight": [("briefing_ai.json", _brief("insight"), 48, AI, None, AI_WHY), ("insight_history.json", _mood, 30, API, None, "보드 뉴스 집계를 다시 셈")],
    "gauge": [("indicators.json", _gauge, 6, API, None, SRC_WHY)],
    "events": [("data/event_calendar.json", _event_dates, 24 * 60, FIL, None, "발표 기관이 일정을 바꾸었거나 예상일이 공식 날짜로 바뀜(사유 미확인)"),
               ("data/event_ai.json", _event_reads, 24 * 7, AI, None, AI_WHY),
               ("horizons.json", _horizons, 12, API, None, "지난 주의 기간별 판독이 바뀜(사유 미확인)")],
    "crypto": [("briefing_ai.json", _brief("crypto"), 48, AI, None, AI_WHY), ("crypto.json", _etf, 3, API, "https://farside.co.uk/", SRC_WHY),
               ("crypto_obs.json", _obs, 26, FIL, "https://xrpl.org/", "공식 공급량의 지난 값이 바뀜(사유 미확인)"),
               ("coin_px.json", _coinpx, 24, API, "https://www.okx.com/", SRC_WHY), ("data/crypto_laws.json", _laws, 24 * 7, AI, None, AI_WHY)],
    "industry": [("briefing_ai.json", _brief("industry"), 48, AI, None, AI_WHY), ("sector_history.json", _sector, 30, API, None, "보드 뉴스 집계를 다시 셈"),
                 ("industry_ai.json", _industry, 24 * 10, AI, None, AI_WHY), ("flow_ai.json", _flow_ai, 24 * 10, AI, None, AI_WHY)],
    "cmdt": [("commodities.json", _commodity, 12, API, "https://stock.naver.com/marketindex", SRC_WHY), ("commodity_ai.json", _commodity_ai, 24 * 14, AI, None, AI_WHY),
             ("data/commodity_firms.json", _commodity_firms, 24 * 120, AI, None, AI_WHY)],
    "trade": [("trade.json", _trade, 48, FIL, "https://www.motir.go.kr/", "산업통상부 잠정치·확정치 바뀜(원문 사유 미확인)")],
    "money": [("briefing_ai.json", _brief("money"), 48, AI, None, AI_WHY), ("flows.json", _flows, 80, API, "https://m.stock.naver.com/", SRC_WHY),
              ("holdings.json", _f13, 48, FIL, "https://www.sec.gov/", "13F 정정 보고 또는 다시 읽음(사유 미확인)"),
              ("data/inst_profile.json", _inst, 9600, API, None, "순위 자료의 지난 값을 고침(사유 미확인)")],
    "theme": [("briefing_ai.json", _brief("theme"), 48, AI, None, AI_WHY), ("themes.json", _themes, 80, API, "https://finance.naver.com/sise/theme.naver", "네이버 증권이 테마에 든 회사를 바꿈(사유 미확인)")],
    "staples": [("staples.json", _staples, 30, API, "https://stock.naver.com/", SRC_WHY), ("data/staples_firms.json", _staples_firms, 24 * 120, FIL, None, "회사 발표를 다시 읽고 고침(사유 미확인)"),
                ("data/staples_reports.json", _staples_reports, 24 * 120, AI, None, "리포트 이력을 고침(사유 미확인)")],
    "track": [("watch.json", _watch, 3, API, "https://m.stock.naver.com/", SRC_WHY), ("watch_ai.json", _watch_ai, 48, AI, None, AI_WHY),
              ("watch_research.json", _research, 24 * 7, AI, None, AI_WHY), ("agenda.json", _agenda, 6, FIL, None, "일정이 바뀜(사유 미확인, 출처 원문 확인 필요)")],
    "krx": [("krx.json", _krx, 6, FIL, "https://dart.fss.or.kr/dsab007/main.do", "거래소가 공시 제목을 고침(사유 미확인)"), ("krx_px.json", _krxpx, 120, FIL, "https://www.data.go.kr/data/15094808/openapi.do", "거래소가 지난 확정 값을 고침(사유 미확인)")],
    "own": [("ownership.json", _own, 48, FIL, "https://dart.fss.or.kr/", "새 보고서에서 지난 값이 바뀜(사유 미확인)")],
    "profile": [("profile.json", _profile, 48, FIL, "https://dart.fss.or.kr/", "재무 자료의 지난 값이 바뀜(사유 미확인)"),
                ("profile_ai.json", _ai_lines([("one_line", "한 줄 정리"), ("what", "무슨 회사")]), 48, AI, None, AI_WHY),
                ("profile_deep/index.json", _deep, 24 * 30, AI, None, AI_WHY)],
    "discover": [("discover.json", _fin, 24 * 9, API, None, "재무 자료의 지난 값이 바뀜(사유 미확인)"),
                 ("grow.json", _grow, 24 * 9, API, "https://m.stock.naver.com/", "지난 기록이 바뀜(사유 미확인)"),
                 ("discover_ai.json", _ai_lines([("total", "정성 평가 점수"), ("one_line", "한 줄 정리")]), 24 * 9, AI, None, AI_WHY)],
    "review": [("review.json", _fin, 24 * 9, API, None, "재무 자료의 지난 값이 바뀜(사유 미확인)"),
               ("sprout.json", _sprout, 48, FIL, "https://dart.fss.or.kr/", "보고서를 다시 읽어 값이 바뀜(사유 미확인)"),
               ("trigger.json", _trigger, 96, API, "https://m.stock.naver.com/", "지난 기록이 바뀜(사유 미확인)"),
               ("review_ai.json", _ai_lines([("status", "단계"), ("why", "보는 이유"), ("now", "지금 상황")]), 24 * 9, AI, None, AI_WHY)],
    "my_pattern_chart": [("my_pattern.json", _mypattern, 96, API, "https://stock.naver.com/", "지난 기록이 바뀜(사유 미확인)")],
    "xrp": [("briefing_ai.json", _brief("xrp"), 48, AI, None, AI_WHY), ("xrp.json", _xrp, 3, API, "https://xrp-insights.com/", SRC_WHY),
            ("coin_track.json", _cointrack, 3, API, "https://www.okx.com/api/v5/market/candles", "지난 날의 추적 판정이 바뀜(사유 미확인)"), ("coin_track_ai.json", _cointrack_ai, 24 * 10, AI, None, AI_WHY),
            ("data/xrp_etf.json", _xrp_etf, 24 * 120, FIL, None, "운용사가 수수료나 담는 방식을 바꿈(사유 미확인)")],
    **{c: [("data/monitor_guide.json", _monitor(c), 24 * 90, AI, None, AI_WHY)] for c in ("liq", "policy", "earn")},
}
for _c, _k, _u in (("liq", "us_treasury", "https://fiscaldata.treasury.gov/"), ("earn", "tsmc_rev", "https://openapi.twse.com.tw/")):
    PLAN[_c].append(("feeds.json", _feeds(_k), 12, FIL, _u, SRC_WHY))


# ---------------------------------------------------------------- 견주기
def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same(a, b):
    if _num(a) and _num(b):
        return abs(a - b) <= 1e-9 * max(1, abs(a), abs(b))
    return a == b


def _window(a, b):
    """긴 글은 처음 달라진 곳 둘레만 보여요(앞이 똑같은 글이 두 번 보이지 않게)."""
    if not (isinstance(a, str) and isinstance(b, str)) or max(len(a), len(b)) <= SHOW:
        return a, b
    i = next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    i = max(0, i - 30)
    cut = lambda t: ("…" if i else "") + t[i:i + SHOW] + ("…" if len(t) > i + SHOW else "")  # noqa: E731
    return cut(a), cut(b)


def _setdiff(a, b):
    A, B = set((a or "").split("·")) - {""}, set((b or "").split("·")) - {""}
    gone, new = sorted(A - B), sorted(B - A)
    f = lambda w, L: f"{w} {len(L)}곳" + (": " + ", ".join(L[:12]) + (" 등" if len(L) > 12 else "") if L else "")  # noqa: E731
    return f(f"{len(A)}곳 중 빠짐", gone), f(f"{len(B)}곳 중 들어옴", new)


def diff(old, new):
    """[(kind, item, field, period, before, after)]. 값이 같으면 없음. 기간이 지나 목록에서 밀려난 값은 바뀐 것이 아니에요."""
    out, per = [], {}
    for k in set(old) | set(new):
        it, fd, p = k.split("|")
        if p:
            a = per.setdefault((it, fd), [set(), set()])
            if k in old:
                a[0].add(p)
            if k in new:
                a[1].add(p)
    for k in sorted(set(old) | set(new)):
        it, fd, p = k.split("|")
        if k in old and k in new:
            a, b = old[k], new[k]
            if _same(a, b):
                continue
            if a is None:
                out.append(("추가", it, fd, p, None, b))
            elif b is None:
                out.append(("누락", it, fd, p, a, None))
            elif fd == "테마에 든 회사":
                out.append(("정정", it, fd, p, *_setdiff(a, b)))
            else:
                out.append(("정정", it, fd, p, *_window(a, b)))
        elif p:
            o, n = per[(it, fd)]
            if fd == "공시 제목" and n and p[:8] <= min(n)[:8]:
                continue  # 최근 40건 목록에서 밀려난 것
            if k in old and n and min(n) < p < max(n):      # 앞뒤 날짜는 있는데 가운데 값만 사라짐
                out.append(("누락", it, fd, p, old[k], None))
            elif k in new and o and min(o) < p < max(o) and new[k] is not None:   # 지난 날짜 값이 뒤늦게 들어옴
                out.append(("추가", it, fd, p, None, new[k]))
    return out


def _join(rows):
    """같은 대상·같은 칸이 한꺼번에 3개 넘게 바뀌면(무상증자 수정주가 등) 한 줄로 묶고 건수를 적어요."""
    g, out = {}, []
    for r in rows:
        g.setdefault(r[:3], []).append(r)
    for (kind, it, fd), L in g.items():
        if len(L) <= 3:
            out += [(*r, "") for r in L]
        else:
            out.append((kind, it, fd, f"{L[0][3]} ~ {L[-1][3]}", L[-1][4], L[-1][5], f"{len(L)}개 시점이 함께 바뀜, 전후 값은 {L[-1][3]} 기준"))
    return out


BLOB = "https://github.com/shbaek126-arch/invest-board/blob/"


def _file_url(f):
    """원래 출처 주소가 따로 없는 값(보드 정리·집계)은 그 자료 파일 주소."""
    return f"{BLOB}{'main' if datasync.main_only('docs/' + f) else 'data'}/docs/{f}"


def _row(cat, kind, item, field, period, before, after, reason, as_of, max_age, tier, url, resolved, now):
    return {"at": now.isoformat(timespec="minutes"), "cat": cat, "kind": kind, "item": item, "field": field, "period": period or None, "reason": reason,
            "before": before, "after": after, "as_of_timestamp": as_of or now.isoformat(timespec="minutes"), "max_age_hours": max_age,
            "source_tier": tier, "source_url": url, "resolved": resolved,
            # v2 (2026-12-22): 차수·정정 주체·본문 읽음 여부·이전 판 참조. 공시가 아닌 값은 이전 값의 지문을 남겨 앞뒤를 맞춰 볼 수 있게 해요.
            "v": 2, "round": None, "by": None, "parsed": None, "prev_ref": None if before is None else "sha256:" + hashlib.sha256(json.dumps(before, ensure_ascii=False).encode()).hexdigest()[:16]}


def all_amend_rows(D, seen, now, watched):
    """감시 종목 밖 전체 종목(amend.json)의 새 정정 공시: 한 건에 한 줄. 항목은 발굴 → 투자검토 → 회사 프로필 순으로 한 곳에만."""
    out = []
    if not D:
        return out
    first = not any(k.startswith("all|") for k in seen)
    for code, x in (D.get("items") or {}).items():
        if code in watched or x.get("mk") == "coin":
            continue
        cat = "discover" if "발굴" in x["tags"] else "review" if "검토" in x["tags"] else "profile"
        al = {a["u"]: a for a in x.get("alerts") or []}
        for r in reversed(x.get("list") or []):
            k = "all|" + (amend._rcp(r["u"]) or r["u"].rsplit("/", 2)[-2])
            if k in seen:
                continue
            seen.add(k)
            if first or r["d"] < (now - timedelta(days=7)).strftime("%Y-%m-%d"):
                continue  # 새로 들어온 종목의 옛 정정도 여기서 걸러요. 처음에는 기준만 잡아요(지난 정정은 '전체 종목 정정 현황'에 건수로 보여요)
            a = al.get(r["u"]) or {}
            done = bool(r.get("parsed")) and not a.get("unread")
            row = _row(cat, "공시 정정", x["name"], r["t"], r["d"], None, None, (a.get("why") or "정정 공시가 새로 나옴") + (f" · 계약 구분: {r['deal']}" if r.get("deal") else "") + ("" if done else " · " + amend.NEED_SRC),
                       f"{r['d']}T00:00:00+09:00", x["max_age_hours"], x["source_tier"], r["u"], done, now)
            out.append(dict(row, round=r.get("round"), by=r.get("by"), parsed=bool(r.get("parsed")), prev_ref=r.get("prev")))
    return out


def amend_rows(watch, seen, now):
    """회사가 낸 정정 공시의 정정사항(항목·사유·정정 전→후). 원문을 못 읽은 것은 resolved:false 로 한 줄, 나중에 읽으면 새 줄을 더해요."""
    out = []
    for it in (watch or {}).get("items") or []:
        n = it["name"].split(" (")[0]
        for x in reversed(it.get("disc") or []):
            a = x.get("am")
            if not a:
                continue
            rcp = amend._rcp(x["u"])
            nm = a["base"] + (f" 기재정정 {a['amendment_round']}차" if a.get("amendment_round") else " 기재정정" if a.get("kind") == "기재정정" else " 첨부정정")
            base = ("track", "공시 정정", n)
            meta = dict(round=a.get("amendment_round") or a.get("attach_round"), by=a.get("by"), parsed=a["parsed"], prev_ref=(a.get("prev") or {}).get("u"))
            n0 = len(out)
            tail = (a["as_of_timestamp"], a["max_age_hours"], a["source_tier"], a["source_url"])
            if not a["parsed"]:
                k = f"{rcp}|미확인"
                if k not in seen and f"{rcp}|0" not in seen:
                    seen.add(k)
                    out.append(dict(_row(*base, nm, x["d"], None, None, amend.NEED_SRC, *tail, False, now), **meta))
                continue
            more = a["changes_total"] - len(a["changes"])
            for i, c in enumerate(a["changes"]):
                k = f"{rcp}|{i}"
                if k in seen:
                    continue
                seen.add(k)
                if amend.broken(c):
                    out.append(_row(*base, f"{nm} — {(c.get('item') or '항목 이름 미확인')[:80]}", x["d"], None, None, "표 칸이 합쳐져 정정 전후 값을 못 읽음 · " + amend.NEED_SRC, *tail, False, now))
                    continue
                note = c.get("note")
                foot = bool(amend.FOOT.match(c.get("after") or "")) and not note
                bf, af = (" / ".join(note["del"]) or None, " / ".join(note["add"]) or None) if note else (c.get("before"), c.get("after"))
                why = c.get("why") or "사유 미확인"
                if foot:
                    why += " · 각주 본문 " + amend.NEED_SRC
                if more > 0 and i == len(a["changes"]) - 1:
                    why += f" · 이 밖의 {more}개 항목은 원문에서 확인"
                out.append(_row(*base, f"{nm} — {(c.get('item') or c.get('section') or '항목 이름 미확인')[:80]}", x["d"], _txt(bf), _txt(af), why, *tail, not foot, now))
            for i in range(n0, len(out)):
                out[i].update(meta)
    return out


def hold_rows(cat, now, load=factbase.load):
    """못 받거나 늦은 자료: 조용히 넘기지 않고 '보류'(지난 값을 씀) 또는 '미확인'(값 없음)으로."""
    out = []

    def add(field, status, reason, last_ok=None, max_age=None, tier=API, url=None):
        out.append({"field": field, "status": status, "reason": reason, "last_ok": last_ok, "resolved": False,
                    "as_of_timestamp": now.isoformat(timespec="minutes"), "max_age_hours": max_age, "source_tier": tier, "source_url": url})
    slack = factbase.market_slack()
    for f, _, max_age, tier, url, _w in PLAN.get(cat, []):
        url = url or _file_url(f)
        j = load(f)
        nm = next((s["name"] for s in factbase.SOURCES.values() if s["file"] == f), {"briefing_ai.json": "보이토스 브리핑", "advisor.json": "오늘 노트", "data/event_calendar.json": "발표 일정표", "data/event_ai.json": "보이토스 결과 풀이"}.get(f, "보이토스 정리" if tier == AI else f))
        if not j:
            add(nm, "미확인", "파일이 없거나 읽을 수 없음", None, max_age, tier, url)
            continue
        u = factbase.ts(j.get("updated") or j.get("written") or j.get("checked"))
        if u is None and j.get("days"):
            u = factbase.ts(max(j["days"]) + "T23:59:00+09:00")
        if u is None:
            add(nm, "미확인", "갱신 시각을 알 수 없음", None, max_age, tier, url)
        elif (now - u).total_seconds() / 3600 > max_age + (slack if tier != AI else 0):
            add(nm, "보류", f"{(now - u).total_seconds() / 3600:.0f}시간째 새 자료가 없어 지난 값을 보여 주는 중", u.astimezone(KST).isoformat(timespec="minutes"), max_age, tier, url)
        if f == "indicators.json":
            for c in j.get("cards") or []:
                if c.get("value") is None:
                    add(c["name"], "미확인", "이번에 값을 못 받음", c.get("date"), max_age, tier, url)
            for k in (j.get("errors") or {}):
                add(str(k), "보류", "출처 응답 오류로 지난 값을 보여 주는 중", None, max_age, tier, url)
        if f == "watch.json":
            for x in j.get("failed") or []:
                add(f"{x.get('name')} 전체", "미확인", x.get("reason") or "수집 실패", None, max_age, tier, url)
            for it in j.get("items") or []:
                n = it["name"].split(" (")[0]
                for m in it.get("missing") or []:
                    out.append(dict(m, field=f"{n} {m['field']}"))
                o = it.get("amend_out") or {}
                if o.get("n"):
                    add(f"{n} 조회 기간 외 정정 {o['n']}건", "미확인", f"{o['from']} ~ {o['to']} 정정 공시, 별도 확인 필요", None, o.get("max_age_hours"), FIL, o.get("source_url"))
                un = [x for x in it.get("disc") or [] if (x.get("am") or {}).get("unread")]
                if un:
                    add(f"{n} 정정 공시 {len(un)}건 원문", "미확인", amend.NEED_SRC, None, amend.MAX_AGE_H, FIL, un[0]["u"])
    return out


# ---------------------------------------------------------------- 저장
def read_ledger(folder=LEDGER):
    """월별 장부 모두. 깨진 파일이 있으면 멈춰요(빈 장부로 덮어쓰지 않게)."""
    out = {}
    if folder.is_dir():
        for p in sorted(folder.glob("20*.json")):
            j = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(j.get("entries"), list):
                raise ValueError(f"{p.name} 장부 모양이 달라요")
            out[p.stem] = j["entries"]
    return out


def verify(ledger):
    bad, last = [], 0
    for m in sorted(ledger):
        for e in ledger[m]:
            miss = [k for k in NEED + (NEED2 if e.get("v") == 2 else ()) if k not in e]
            if miss:
                bad.append(f"{m} #{e.get('seq')}: 빠진 칸 {miss}")
            if e.get("seq") != last + 1:
                bad.append(f"{m} #{e.get('seq')}: 순번이 이어지지 않음(앞줄 {last})")
            last = e.get("seq") or last + 1
    return bad


def run(snap, now, load=factbase.load):
    """지난번 값(snap)과 지금 자료를 견줘 (새 줄, 새 snap)."""
    today = now.astimezone(KST).replace(tzinfo=None)
    new, facts, first = [], dict(snap.get("facts") or {}), not snap.get("facts")
    n_facts = {}
    for cat, plan in PLAN.items():
        rows = []
        for f, fn, max_age, tier, url, why in plan:
            url = url or _file_url(f)
            key = f"{cat}/{f}"
            F = Facts(today)
            try:
                fn(F, load(f) or {})
            except Exception as e:  # noqa: BLE001  못 읽으면 지난번 값을 그대로 두고(다음에 견주게) 보류 목록에 나와요
                print(f"  {key} 견주기 건너뜀: {type(e).__name__} {str(e)[:60]}", file=sys.stderr)
                continue
            n_facts[cat] = n_facts.get(cat, 0) + len(F.v)
            if key in facts:
                for kind, it, fd, p, a, b, note in _join(diff(facts[key], F.v)):
                    k = f"{it}|{fd}|{p}"
                    reason = "지난번까지 있던 값이 사라짐(사유 미확인)" if kind == "누락" else "지난 시점의 값이 뒤늦게 들어옴" if kind == "추가" else why
                    rows.append(_row(cat, "다시 정리" if tier == AI and kind == "정정" else kind, it, fd, p, a, b, reason + (f" · {note}" if note else ""),
                                     None, max_age, tier, F.url.get(k) or url, tier == AI or (kind != "누락" and "미확인" not in reason), now))
            facts[key] = F.v
        if len(rows) > MAX_PER_RUN:
            rest = rows[MAX_PER_RUN:]
            rows = rows[:MAX_PER_RUN] + [_row(cat, "정정", f"그 밖 {len(rest)}건", "묶음", None, None, None, "한 번에 많이 바뀌어 묶어 적음: " + ", ".join(sorted({r["item"] for r in rest}))[:200],
                                              None, None, rest[0]["source_tier"], rest[0]["source_url"], False, now)]
        new += rows
    seen = set(snap.get("amend_seen") or [])
    W = load("watch.json")
    new += amend_rows(W, seen, now)
    new += all_amend_rows(load("amend.json"), seen, now, {i["id"] for i in (W or {}).get("items") or []})
    return new, {"facts": facts, "amend_seen": sorted(seen), "since": snap.get("since") or now.isoformat(timespec="minutes"), "at": now.isoformat(timespec="minutes")}, n_facts, first


def view(ledger, snap, n_facts, now, load=factbase.load):
    al = [e for m in sorted(ledger) for e in ledger[m]]
    cats = {}
    for c, nm in CATS.items():
        E = [e for e in al if e["cat"] == c]
        cats[c] = {"name": nm, "n": len(E), "last": E[::-1][:KEEP_VIEW], "checked": n_facts.get(c, 0), "holds": hold_rows(c, now, load)}
    cats["vinv"]["note"] = "수량·평단가는 개인 값이라 정정 이력에도 남기지 않아요. 시세·공시의 정정은 종목 감시의 이력에서 볼 수 있어요."
    return {"updated": now.isoformat(timespec="seconds"), "since": snap["since"], "total": len(al), "months": sorted(ledger),
            "as_of_timestamp": now.isoformat(timespec="minutes"), "max_age_hours": 3, "source_tier": API,
            "source_url": "https://github.com/shbaek126-arch/invest-board/tree/data/docs/corrections", "cats": cats}


def main():
    dry = "--dry" in sys.argv
    ledger = read_ledger()
    if "--verify" in sys.argv:
        bad = verify(ledger)
        print("\n".join(bad) if bad else f"장부 {sum(map(len, ledger.values()))}줄 이상 없음")
        return 1 if bad else 0
    now = datetime.now(timezone.utc).astimezone(KST)
    try:
        snap = json.loads(SNAP.read_text(encoding="utf-8"))
    except FileNotFoundError:
        snap = {}
    new, snap, n_facts, first = run(snap, now)
    seq = max((e["seq"] for L in ledger.values() for e in L), default=0)
    month = max([now.strftime("%Y-%m"), *ledger])  # 줄은 늘 마지막 장부 뒤에만
    for r in new:
        seq += 1
        ledger.setdefault(month, []).append({"seq": seq, **r})
    V = view(ledger, snap, n_facts, now)
    print(("첫 기준을 잡음 · " if first else "") + f"견준 값 {sum(n_facts.values()):,}개, 새 이력 {len(new)}줄, 모두 {seq}줄, 보류·미확인 {sum(len(c['holds']) for c in V['cats'].values())}개")
    if dry:
        for r in new[:60]:
            print(" ", r["cat"], r["kind"], r["item"], "|", r["field"], "|", r["period"], "|", str(r["before"])[:50], "→", str(r["after"])[:50], "|", r["reason"][:60])
        return 0
    put = lambda p, o: (p.parent.mkdir(parents=True, exist_ok=True), p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"))  # noqa: E731
    if new:
        put(LEDGER / f"{month}.json", {"month": month, "rule": "줄은 뒤에만 더하고 고치거나 지우지 않음", "entries": ledger[month]})
    put(SNAP, snap)
    put(VIEW, V)
    return 0


if __name__ == "__main__":
    sys.exit(main())
