"""🚦 매수 검토 트리거 (2026-12-29 사용자 요청) — 무료, AI 없음

종목 발굴(모든 조건 통과)과 투자검토(관찰 카드·새싹 후보) 회사마다 지표·소식·흐름 세 묶음을 따로 보고,
셋이 함께 갖춰지고 걸리는 것이 없을 때만 '매수 검토해 볼 만함'으로 표시해요. 사라는 말이 아니라 검토를 시작할 까닭이 모였다는 표시예요.

  python collector/trigger.py --build    docs/trigger.json (perf.yml 하루 한 번, discover.yml 뒤에도)
  python collector/trigger.py --check    자료 검사

묶음마다 갖춰졌다고 보는 기준
  지표  최근 분기 매출이 1년 전보다 GROW% 넘게 늘고 영업이익도 함께 늘거나 흑자로 돌아섬.
        영업이익을 못 받은 회사는 매출 말고 좋아진 지표가 하나 더 있어야 해요.
  소식  최근 NEWS_DAYS일 안에 최근 매출의 DEAL% 이상인 공급계약, 기술료·허가·기술 계약 공시,
        또는 산업 소식 인사이트에서 '숫자가 따라옴'으로 읽은 소식의 연관 회사(공식·거래 확인만).
  흐름  주가가 60일 평균 위이고 한 달 동안 시장보다 강한 것이 꼭 있어야 하고, 섹터 순풍·움직이는 테마(속한 테마의 1/THEME 이상)·외국인과 기관 순매수 가운데 하나 이상.
        좋은 신호가 나쁜 신호보다 많아야 해요.
먼저 풀어야 할 것(BLOCK)이 하나라도 있으면 세 묶음이 다 좋아도 켜지지 않아요.

지키는 것: 기사 건수는 근거로 쓰지 않아요. 못 받은 값은 추정하지 않고 '확인 못 함'이에요.
본문을 다 읽지 못한 공시는 '규모 미확인'으로 적고 소식 묶음을 채운 것으로 세지 않아요. log 의 지난 줄은 고치지 않아요.
기준 숫자를 바꾸면 화면 TG 설명·tips.js·read_guide.json·CLAUDE.md 43번도 함께 바꿔요.
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
D = ROOT / "docs"
OUT = D / "trigger.json"
KST = timezone(timedelta(hours=9))
GROW, DEAL, NEWS_DAYS, HOT, Q_OLD, THEME = 10, 5, 90, 30, 200, 3
RULE = {"grow": GROW, "deal": DEAL, "news_days": NEWS_DAYS, "hot": HOT, "theme": THEME}
GROUPS = {"num": "지표", "news": "소식", "flow": "흐름"}
STATES = {"on": "매수 검토해 볼 만함", "two": "한 묶음 더 필요", "no": "아직 모자람", "block": "먼저 풀어야 할 것", "hold": "확인 보류"}
BAD_T = r"정정|해지|철회|취소|정지|중단|부적합|실패|반려"
GOOD_T = r"기술료|마일스톤|품목\s*허가|기술\s*(이전|수출)|라이선스|라이센스"
US_GOOD, US_BAD = r"license agreement|supply agreement|collaboration agreement", r"credit|notes|indenture|merger|settlement|terminat|warrant|loan|borrow"
REPO = "https://github.com/shbaek126-arch/invest-board/blob/main/docs/"


def load(n, d=None):
    try:
        return json.loads((D / n).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {} if d is None else d


def src(asof, hours, tier, url):
    return {"as_of_timestamp": asof, "max_age_hours": hours, "source_tier": tier, "source_url": url}


def sig(g, sign, k, t, why, s, count=True):
    """근거 한 줄. sign 1 좋은 쪽·-1 나쁜 쪽·0 참고. t 는 짧은 이름, why 는 풀이"""
    return {"g": g, "sign": sign, "k": k, "t": t, "why": why, "count": count, **s}


def pc(v):
    return f"{v:+.1f}%"


def grew(a, b):
    """이익이 얼마나 달라졌는지. 아주 작은 값에서 늘어 비율이 커 보이는 때는 몇 배인지로 적어요"""
    return f"{a / b:,.0f}배로" if a / b >= 4 else pc((a / b - 1) * 100)


def money(v, unit):
    return f"{v:,.0f}억 원" if unit == "억원" else f"{v / 100:,.2f}억 달러"


# ---------------------------------------------------------------- 지표
def quarter(mk, q, prof):
    """최근 분기 한 벌. 이미 확인된 분기 자료(q)를 먼저 쓰고, 없으면 회사 프로필의 분기 표로 셈해요"""
    if q and q.get("rev_yoy") is not None and q.get("q"):
        return {**q, "resolved": True}
    L = (prof or {}).get("fin_q") or []
    if not L or L[-1][1] is None:
        return None
    y, m = L[-1][0].split(".")
    was = next((r for r in L if r[0] == f"{int(y) - 1}.{m}"), None)
    if not was or not was[1] or was[1] <= 0:
        return None
    s = (prof.get("src") or {}) if isinstance(prof.get("src"), dict) else {}
    url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={s['rcp']}" if s.get("rcp") else None
    return {"q": L[-1][0], "q_name": f"{y}년 {int(m)}월 분기" if mk == "us" else f"{y}년 {int(m) // 3}분기", "unit": "억원" if mk == "kr" else "백만달러",
            "rev": L[-1][1], "op": L[-1][2], "op_prev": was[2], "rev_yoy": round((L[-1][1] / was[1] - 1) * 100, 1), "series": L[-5:],
            "source_tier": "primary_filing" if url else "aggregator_api",
            "source_url": url or (f"https://m.stock.naver.com/domestic/stock/{prof['code']}/finance/quarter" if mk == "kr" else f"https://www.sec.gov/edgar/browse/?CIK={prof.get('cik') or prof['code']}")}


def q_end(q):
    y, m = map(int, q.split("."))
    return date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)


def numbers(x, q, sp, today):
    out, core = [], False
    if q and (today - q_end(q["q"])).days <= Q_OLD:
        s = src(q_end(q["q"]).isoformat(), 24 * Q_OLD, q.get("source_tier") or "aggregator_api", q.get("source_url"))
        ry, op, was, nm = q["rev_yoy"], q.get("op"), q.get("op_prev"), q["q_name"]
        turn = op is not None and was is not None and op > 0 >= was
        up = op is not None and was is not None and op > max(was, 0)
        opt = "" if op is None else f" 영업이익은 {money(op, q['unit'])}" + ("이에요." if was is None else f", 1년 전은 {money(was, q['unit'])}이에요.")
        if ry >= GROW and up:
            core = True
            out.append(sig("num", 1, "분기 실적", f"{nm} 매출 {pc(ry)}, " + ("영업이익 흑자 전환" if turn else f"영업이익 {grew(op, was)}"),
                           f"매출과 이익이 함께 늘었어요.{opt} 많이 팔수록 남는 돈도 느는 중이라는 뜻이에요.", s))
        elif ry >= GROW and op is None:
            out.append(sig("num", 1, "분기 매출", f"{nm} 매출 {pc(ry)}(영업이익 미확인)", "매출은 늘었지만 영업이익을 받지 못해, 남는 돈도 늘었는지는 아직 몰라요.", s))
        elif ry <= -GROW or (op is not None and op <= 0) or (op is not None and was and was > 0 and op < was * .8):
            out.append(sig("num", -1, "분기 실적", f"{nm} 매출 {pc(ry)}" + ("" if op is None else ", 영업적자" if op <= 0 else "" if was is None or was <= 0 else f", 영업이익 {grew(op, was)}"),
                           ("아직 버는 돈보다 쓰는 돈이 많아요" if op is not None and op <= 0 else "최근 분기 매출이 줄었어요" if ry <= -GROW else "매출에 견줘 이익이 크게 줄었어요") + "." + opt + " 다음 분기에 나아지는지 확인해야 해요.", s))
        else:
            out.append(sig("num", 0, "분기 실적", f"{nm} 매출 {pc(ry)}", f"매출과 이익이 함께 뚜렷하게 늘지는 않았어요.{opt}", s))
        if q.get("ytd_yoy") is not None and q.get("rev_yoy") is not None and q["ytd_yoy"] - ry >= 20 and ry >= GROW:
            out.append(sig("num", 0, "성장 속도", f"올해 누적 매출 {pc(q['ytd_yoy'])}, 최근 분기 {pc(ry)}", "아직 늘고 있지만 늘어나는 속도는 느려졌어요.", s))
    G = sp.get("gpm") or {}
    if G.get("dir") in ("개선", "악화"):
        g = 1 if G["dir"] == "개선" else -1
        out.append(sig("num", g, "매출총이익률", f"매출총이익률 {G['prev']}%에서 {G['now']}%로", "비싸게 팔거나 싸게 만들고 있어요." if g > 0 else "값을 깎아 팔았거나 원가가 오른 것인지 확인해야 해요.",
                       {k: G.get(k) for k in src(0, 0, 0, 0)}))
    O = sp.get("ocf") or {}
    if O.get("dir") in ("개선", "악화"):
        g = 1 if O["dir"] == "개선" else -1
        out.append(sig("num", g, "영업현금흐름", "들어오는 현금 나아짐" if g > 0 else "들어오는 현금 나빠짐",
                       "장부 이익만이 아니라 실제로 들어오는 돈도 늘고 있어요." if g > 0 else "이익이 현금으로 들어오지 않고 있어요.", {k: O.get(k) for k in src(0, 0, 0, 0)}))
    m, f = x.get("metrics") or {}, x.get("fin") or {}
    b, ni = m.get("per_band"), [v for v in f.get("ni") or [] if v is not None]
    if m.get("per") and b and b[1] > b[0] and not f.get("old"):
        p = (m["per"] - b[0]) / (b[1] - b[0])
        s = src(x.get("asof"), 24 * 9, "aggregator_api", next((u for n, u in x.get("links") or [] if "네이버" in n), "https://m.stock.naver.com/"))
        if p <= .33 and len(ni) > 1 and ni[-1] >= ni[-2] > 0:
            out.append(sig("num", 1, "이익 대비 값", f"PER {m['per']}배(5년 {b[0]}~{b[1]}배)", "이익은 줄지 않았는데 값은 지난 5년 범위의 낮은 쪽이에요.", s))
        elif p >= .9:
            out.append(sig("num", -1, "이익 대비 값", f"PER {m['per']}배(5년 {b[0]}~{b[1]}배)", "지난 5년 범위의 맨 위쪽이라 좋은 소식이 이미 값에 들어 있을 수 있어요.", s))
    plus = [z for z in out if z["sign"] > 0]
    broke = next((z["t"] for z in out if z["sign"] < 0 and z["k"] == "분기 실적"), None)
    rev_only = any(z["k"] == "분기 매출" for z in plus)
    return out, (core or rev_only and len(plus) > 1) and not broke, broke


# ---------------------------------------------------------------- 소식
def news(x, prof, flow, today):
    out, cut = [], (today - timedelta(days=NEWS_DAYS)).isoformat()
    us = x["mk"] == "us"
    for e in (prof or {}).get("events") or []:
        if not cut <= e["d"] <= today.isoformat():
            continue
        t, b = e["t"], e.get("b") or {}
        u = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={e['rcp']}" if e.get("rcp") and not us else e.get("u") or (prof or {}).get("link")
        s = src(e["d"], 24 * NEWS_DAYS, "primary_filing", u)
        d = f"{int(e['d'][5:7])}월 {int(e['d'][8:])}일"
        what = re.sub(r"\s+", " ", str(b.get("what") or "")).strip()
        if us:
            if e["k"] == "contract" and re.search(US_GOOD, what, re.I) and not re.search(US_BAD, what, re.I):
                out.append(sig("news", 0, "계약 공시", f"{d} 주요 계약 공시(규모 미확인)", "금액과 조건을 읽지 못해 소식 묶음에 세지 않았어요. 원문을 확인해야 해요.", s))
            continue
        if re.search(r"해지|철회|취소", t):
            out.append(sig("news", -1, "계약 해지", f"{d} {t}", "이미 알려진 계약이 줄거나 없어진 공시예요.", s))
        elif e["k"] == "contract" and "공급계약체결" in t and not re.search(BAD_T, t):
            p = b.get("pct")
            if p is None:
                out.append(sig("news", 0, "공급계약", f"{d} 공급계약(규모 미확인)", "매출의 몇 %인지 읽지 못해 소식 묶음에 세지 않았어요.", s))
            else:
                big = p >= DEAL
                per = f" 계약 기간은 {b['start']}부터 {b['end']}까지예요." if b.get("start") and b.get("end") else ""
                out.append(sig("news", 1 if big else 0, "공급계약", f"{d} 최근 매출의 {p:g}%짜리 공급계약",
                               (f"{what}. " if what else "") + ("앞으로 매출로 잡힐 일감이 늘었어요." if big else f"매출의 {DEAL}%에 못 미쳐 묶음에 세지 않았어요.") + per, s))
        elif re.search(GOOD_T, t + what) and not re.search(BAD_T, t):
            out.append(sig("news", 1, "기술·허가", f"{d} {'기술료 수령' if re.search('기술료|마일스톤', t + what) else '허가' if '허가' in t + what else '기술 계약'} 공시",
                           (what or t) + ". 회사가 공시로 알린 내용이에요.", s))
        elif re.search(r"시설투자", t) and not re.search(BAD_T, t):
            out.append(sig("news", 0, "시설투자", f"{d} 시설투자 결정", "공장을 늘리는 준비지만 매출로 이어지기까지 시간이 걸려 묶음에 세지 않았어요.", s))
    # 같은 종류는 큰 것부터 둘까지
    seen, keep = {}, []
    for z in sorted(out, key=lambda z: (z["sign"] != 1, z["sign"] != -1, -float((re.search(r"([\d.]+)%", z["t"]) or [0, 0])[1]))):
        seen[z["k"]] = seen.get(z["k"], 0) + 1
        if seen[z["k"]] <= 2:
            keep.append(z)
    for i in (flow or {}).get("issues") or []:
        c = next((c for c in i.get("companies") or [] if c.get("code") == x["code"]), None)
        st, rel = (i.get("view") or {}).get("state"), (c or {}).get("rel")
        if not c or (today - date.fromisoformat(i["updated_at"][:10])).days * 24 > i.get("max_age_hours", 336):
            continue
        sn = (c.get("src") or [None])[0]
        s0 = (i.get("sources") or {}).get(sn) or {}
        g = (1 if st == "숫자가 따라옴" and rel in ("공식 확인", "거래 확인") else -1 if st == "부담이 큼" else 0)
        keep.append(sig("news", g, "산업 소식", f"{i['title']} ({st})", c["text"] + ("" if g else " 아직 조건을 확인하는 단계라 묶음에 세지 않았어요."),
                        src(i["updated_at"], i.get("max_age_hours", 336), s0.get("source_tier") or "media_summary", s0.get("url") or REPO + "flow_ai.json")))
    return keep, any(z["sign"] > 0 for z in keep)


# ---------------------------------------------------------------- 흐름
def price(rows, bench, bname):
    """일봉 → 60일 평균과의 거리, 한 달 등락과 시장 대비"""
    v = [r[1] for r in rows]
    if len(v) < 61:
        return None
    ma = sum(v[-60:]) / 60
    a = rows[-21][0]
    bd = {r[0]: r[1] for r in bench}
    near = lambda d: next((bd[k] for k in sorted(bd, reverse=True) if k <= d), None)  # noqa: E731
    p, q = near(a), near(rows[-1][0])
    r20 = (v[-1] / v[-21] - 1) * 100
    return {"d": rows[-1][0], "px": v[-1], "ma60": round(ma, 2), "gap": round((v[-1] / ma - 1) * 100, 1), "r20": round(r20, 1),
            "ex20": round(r20 - (q / p - 1) * 100, 1) if p and q else None, "bench": bname}


def flows(x, P, sp_wind, own, th, today):
    out = []
    code, us = x["code"], x["mk"] == "us"
    if P and (today - date.fromisoformat(P["d"])).days <= 7 and P["ex20"] is not None:
        s = src(P["d"], 24 * 7, "aggregator_api", f"https://m.stock.naver.com/{'worldstock' if us else 'domestic'}/stock/{P.get('code') or code}/total")
        t = f"한 달 {pc(P['r20'])}, {P['bench']}보다 {P['ex20']:+.1f}%포인트"
        if P["gap"] > 0 and P["ex20"] > 0:
            out.append(sig("flow", 1, "주가", t, f"주가가 60일 평균보다 {P['gap']}% 위에 있고 시장보다 강해요.", s))
        elif P["gap"] < 0 and P["ex20"] < 0:
            out.append(sig("flow", -1, "주가", t, f"주가가 60일 평균보다 {-P['gap']}% 아래에 있고 시장보다 약해요.", s))
        else:
            out.append(sig("flow", 0, "주가", t, f"60일 평균보다 {abs(P['gap'])}% {'위' if P['gap'] >= 0 else '아래'}인데 시장보다는 {'강해요' if P['ex20'] > 0 else '약해요'}. 두 신호가 엇갈려요.", s))
        if P["r20"] >= HOT:
            out.append(sig("flow", -1, "급하게 오름", f"한 달 {pc(P['r20'])}", f"한 달에 {HOT}% 넘게 올랐어요. 좋은 소식이 이미 값에 들어 있을 수 있어요.", s))
    w = sp_wind or {}
    if w.get("tag") in ("순풍", "역풍"):
        g = 1 if w["tag"] == "순풍" else -1
        hit = [p for p in w["parts"] if p.get("sign") == g][:2]
        out.append(sig("flow", g, "섹터", f"섹터 {w['tag']}", " ".join(p["why"] for p in hit), {k: w.get(k) for k in src(0, 0, 0, 0)}))
    if not us:
        T = [(n, z) for c, n, z in th.get(code, [])]
        go = [n for n, z in T if z in ("새로 움직임", "퍼지는 중")]
        known = [n for n, z in T if z and z != "자료 부족"]
        cool = [n for n, z in T if z == "식는 중"]
        s = src(th.get("_t"), 96, "aggregator_api", "https://m.stock.naver.com/domestic/theme")
        if go and len(go) * THEME >= len(known):      # 여러 테마 가운데 하나만 움직이면 이 회사의 흐름으로 보지 않아요
            z = next(z for n, z in T if n == go[0])
            out.append(sig("flow", 1, "테마", f"테마 '{go[0]}' {z}", f"속한 테마 {len(known)}개 가운데 {len(go)}개가 움직이고 있어요. 그 테마의 회사들이 시장보다 함께 더 오르고 있어요. 주가로 잰 관심이라 산업이 커진다는 뜻은 아니에요.", s))
        elif cool and len(cool) * THEME >= len(known):
            out.append(sig("flow", -1, "테마", f"테마 '{cool[0]}' 식는 중", "속한 테마에 쏠렸던 관심이 빠지고 있어요.", s))
    F = (own or {}).get("flows") or {}
    if not us and len(F.get("months") or []) >= 2:
        a = sum((F["f"][k] or 0) + (F["o"][k] or 0) for k in (-1, -2))
        if a:
            s = src(own.get("_t"), 96, "aggregator_api", f"https://m.stock.naver.com/domestic/stock/{code}/trend")
            out.append(sig("flow", 1 if a > 0 else -1, "큰손 매매", f"외국인·기관 두 달 {abs(a):,.0f}억 원 {'순매수' if a > 0 else '순매도'}",
                           f"{int(F['months'][-2][5:])}월과 {int(F['months'][-1][5:])}월을 더한 값이에요. 외국인 {F['f'][-1] + F['f'][-2]:+,.0f}억 원, 기관 {F['o'][-1] + F['o'][-2]:+,.0f}억 원이에요.", s))
    if us and (own or {}).get("inst_lab") in ("기관이 늘리는 쪽", "기관이 줄이는 쪽"):
        g = 1 if "늘리" in own["inst_lab"] else -1
        out.append(sig("flow", g, "큰손 매매", own["inst_lab"], "큰 기관이 분기마다 내는 보유 보고로 본 방향이에요. 석 달 넘게 지난 매매일 수 있어요.",
                       src(own.get("_t"), 24 * 100, "aggregator_api", own.get("link") or "https://www.nasdaq.com/")))
    plus, minus = [z for z in out if z["sign"] > 0], [z for z in out if z["sign"] < 0]
    return out, any(z["k"] == "주가" for z in plus) and len(plus) >= 2 and len(plus) > len(minus)


# ---------------------------------------------------------------- 걸리는 것
def krx_of(j, code, now=None, days=None):
    """거래소 시장조치(krx.json) → 켜지지 않게 하는 말. 사흘 넘게 못 받은 자료는 지금 상태라고 하지 않아요 (2026-12-31)"""
    at, now = j.get("as_of_timestamp"), now or datetime.now(KST)
    if not at or now - datetime.fromisoformat(at) > timedelta(hours=72):
        return []
    return [f"거래소 시장조치: {s['l']}({s['d']} 공시)" for s in ((j.get("items") or {}).get(code) or {}).get("st") or []
            if s["k"] in j["severe"] and not s.get("old") and not s.get("unread") and (days is None or (now.date() - date.fromisoformat(s["d"])).days <= days)]


def blocks(x, card, am, sp, broke):
    """하나라도 있으면 켜지지 않는 것(block)과 함께 알아둘 것(care)"""
    B, C = list(x.get("krx") or []), []
    if x.get("unread") or x.get("hold"):
        B.append("이번에 공시를 다 읽지 못해 위험 공시가 있는지 몰라요.")
    B += [f"위험 공시: {t}" for t in x.get("drop") or []]
    if "고위험" in str((am or {}).get("grade") or ""):
        B.append("고위험 정정 공시가 있어요. 무엇이 바뀌었는지 원문을 먼저 확인해야 해요.")
    if (sp.get("disc") or {}).get("flag"):
        B += [f"공시 이력({w['k']}): {w['t']}" for w in sp["disc"]["why"][:2]]
    for q in (card or {}).get("quit_if") or []:
        if q.get("met") is True:
            B.append(f"관찰 카드의 위험 신호가 확인됐어요: {q['t']}")
    if (card or {}).get("status") == "보류":
        B.append("관찰 카드가 보류 단계예요.")
    if broke:
        B.append(f"최근 분기 실적이 약해요: {broke}")
    for t in x.get("cautions") or []:
        m = re.search(r"현금이 한 해 유출의 ([\d.]+)배", t)
        (B if m and float(m[1]) < 1 else C).append(t + ("" if t.endswith("요.") else "."))
    d = sp.get("dilution") or {}
    if (d.get("pct") or 0) >= 10:
        C.append(f"남은 사채가 모두 주식으로 바뀌면 주식이 {d['pct']}% 늘어요.")
    if (sp.get("put") or {}).get("state") == "있음":
        C.append("12개월 안에 사채를 산 쪽이 돈을 돌려 달라고 할 수 있어요.")
    return list(dict.fromkeys(B)), list(dict.fromkeys(C))


def decide(x, q, prof, sp, card, am, own, wind, flow, th, P, today):
    N, n_ok, broke = numbers(x, q, sp, today)
    W, w_ok = news(x, prof, flow, today)
    F, f_ok = flows(x, P, wind, own, th, today)
    B, C = blocks(x, card, am, sp, broke)
    ok = {"num": n_ok, "news": w_ok, "flow": f_ok}
    sigs = N + W + F
    unk = ([] if any(z["g"] == "num" for z in N) else ["최근 분기 실적을 받지 못했어요."]) + ([] if any(z["k"] == "주가" for z in F) else ["일봉을 받지 못해 주가 흐름을 몰라요."])
    n = sum(ok.values())
    st = "hold" if unk or x.get("unread") or x.get("hold") else "block" if B else "on" if n == 3 else "two" if n == 2 else "no"
    C += [z["t"] + ". " + z["why"] for z in sigs if z["sign"] < 0]
    r = {"id": x["id"], "mk": x["mk"], "code": x["code"], "name": x["name"], "at": x["at"], "state": st, "label": STATES[st], "ok": ok, "sig": sigs, "block": B, "care": C, "unk": unk}
    if P:
        r["px"] = {k: P[k] for k in ("d", "px", "ma60", "gap", "r20", "ex20", "bench")}
    need = {"num": f"최근 분기 매출이 1년 전보다 {GROW}% 넘게 늘고 영업이익도 함께 늘어야 해요.",
            "news": f"최근 {NEWS_DAYS}일 안에 매출의 {DEAL}% 이상인 공급계약이나 기술료·허가 공시처럼 크기가 확인된 소식이 있어야 해요.",
            "flow": "주가가 60일 평균 위에서 시장보다 강하고, 섹터·테마·외국인과 기관 매매 가운데 하나가 받쳐 줘야 해요."}
    r["need"] = [{"g": g, "t": need[g]} for g in GROUPS if not ok[g]]
    off = []
    if P:
        px = f"{P['ma60']:,.0f}원" if x["mk"] == "kr" else f"{P['ma60']:,.2f}달러"
        off.append({"when": f"종가가 60일 평균 {px} 아래로 내려가면", "then": "흐름 근거가 사라져 표시가 꺼져요."})
    S = (q or {}).get("series") or []
    if len(S) >= 5 and S[-4][2] is not None and S[-4][2] > 0 and q.get("unit"):
        off.append({"when": f"다음 분기 영업이익이 1년 전 {money(S[-4][2], q['unit'])}보다 적으면", "then": "이익이 느는 흐름이 끊긴 것이라 지표 근거를 다시 봐야 해요."})
    elif n_ok:
        off.append({"when": "다음 분기 매출이나 이익이 1년 전보다 줄면", "then": "지표 근거가 사라져 표시가 꺼져요."})
    if w_ok:
        off.append({"when": "계약이 해지되거나 금액이 줄었다는 정정 공시가 나오면", "then": "소식 근거가 사라져 표시가 꺼져요."})
    r["off"] = off
    pick = {g: [z["t"] for z in sigs if z["g"] == g and z["sign"] > 0][:2] for g in GROUPS}
    if st == "on":
        r["say"] = " / ".join(f"{GROUPS[g]}: {', '.join(pick[g])}" for g in GROUPS)
    return r


def universe(disc, rev, ai):
    """발굴 통과 + 새싹 후보 + 관찰 카드. 어느 화면에서 왔는지 at 에 적어요(누가 골랐는지는 적지 않음)"""
    U = {}

    def put(x, at, asof):
        o = U.setdefault(x["id"], {"id": x["id"], "mk": x["mk"], "code": x["code"], "at": []})
        for k, v in x.items():
            if v is not None or k not in o:
                o.setdefault(k, v)
        o["name"] = x.get("name_kr") or x["name"] if x["mk"] == "us" else x["name"]
        o.setdefault("asof", asof)
        o["at"].append(at)
    da = lambda j, mk: ((j.get("markets") or {}).get(mk) or {}).get("as_of_timestamp") or j.get("updated")  # noqa: E731
    for c in disc.get("passed") or []:
        put(c, "discover", da(disc, c["mk"]))
    for k in ("items", "watch", "hold"):
        for c in rev.get(k) or []:
            if k == "items" or c["id"] in (ai.get("cards") or {}):
                put({**c, "hold": k == "hold"}, "sprout" if k == "items" else "watch", da(rev, c["mk"]))
    for i, c in (ai.get("cards") or {}).items():
        mk, code = i.split(":", 1)
        put({"id": i, "mk": mk, "code": code, "name": c["name"]}, "card", c.get("t"))
    return U


def fetch(U):
    """일봉. 장이 안 끝난 오늘 줄은 빼요"""
    import watch as W  # noqa: PLC0415
    now, bench, out, errs = datetime.now(KST), {}, {}, []
    live = {"kr": now.date().isoformat() if (now.hour, now.minute) < (15, 40) else None,
            "us": (now - timedelta(hours=14)).date().isoformat() if (now - timedelta(hours=14)).hour < 17 else None}

    def one(x):
        rows, code, inf = [], x["code"], {"mk": "US"}
        if x["mk"] == "kr":
            return W.naver_day(f"domestic/item/{code}", 150), W.basic({"id": code, "type": "kr"}), code
        for t in (code + ".O", code, code + ".N", code + ".K"):
            try:
                rows = W.naver_day(f"foreign/item/{t}", 150)
            except Exception:  # noqa: BLE001
                rows = []
            if rows:
                return rows, inf, t
        return rows, inf, code

    def safe(x):
        try:
            return x, one(x), None
        except Exception as e:  # noqa: BLE001
            return x, None, str(e)[:80]
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(safe, U.values()))
    for x, g, why in got:
        P = None
        if g:
            rows = [r for r in g[0] if r[0] != live[x["mk"]]]
            try:
                bn, br = W.bench_for({"type": x["mk"]}, g[1], bench)
                P = price(rows, br, {"KOSPI": "코스피", "KOSDAQ": "코스닥", ".IXIC": "나스닥"}.get(bn, bn))
                why = "일봉이 60일보다 짧아요" if rows else "일봉 응답 없음"
            except Exception as e:  # noqa: BLE001
                why = str(e)[:80]
        if P:
            out[x["id"]] = {**P, "code": g[2]}
        else:
            errs.append({"id": x["id"], "name": x["name"], "status": "보류", "reason": why})
    return out, errs


def theme_map():
    T, F, m = load("themes.json"), load("theme_flow.json"), {}
    st = {str(k): v.get("st") for k, v in (F.get("themes") or {}).items()}
    for g in T.get("groups") or []:
        for t in g["themes"]:
            for c in t["codes"]:
                m.setdefault(c, []).append((t["no"], t["name"], st.get(str(t["no"]))))
    m["_t"] = F.get("updated")
    return m


def build(prices=None, now=None):
    import sprout  # noqa: PLC0415
    now = now or datetime.now(KST)
    today = now.date()
    disc, rev, ai, old = load("discover.json"), load("review.json"), load("review_ai.json"), load("trigger.json")
    if not (disc.get("passed") or rev.get("items")):
        raise SystemExit("발굴·투자검토 자료가 없어 멈춰요")
    U = universe(disc, rev, ai)
    P, errs = fetch(U) if prices is None else (prices, [])
    if len(P) < len(U) / 2:
        raise SystemExit(f"일봉을 절반도 못 받아 지난 결과를 그대로 둬요 ({len(P)}/{len(U)})")
    prof = {f"{i['mk']}:{i['code']}": i for i in load("profile.json").get("items") or []}
    oj = load("ownership.json")
    oi = oj.get("items") or []
    own = {f"{i['mk']}:{i['code']}": {**i, "_t": oj.get("updated")} for i in (oi if isinstance(oi, list) else oi.values())}
    fin, sp, am, flow, th = load("card_fin.json").get("items") or {}, load("sprout.json").get("items") or {}, load("amend.json").get("items") or {}, load("flow_ai.json"), theme_map()
    J = {"industry": load("industry_ai.json"), "trade": load("trade.json"), "event": load("event_ai.json"), "guide": load("data/event_guide.json")}
    items, krx = {}, load("krx.json")
    for i, x in U.items():
        if x["mk"] == "kr":
            x["krx"] = krx_of(krx, x["code"], now)
        s = sp.get(i) or {}
        cf = fin.get(i) if (fin.get(i) or {}).get("resolved") else None
        items[i] = decide(x, quarter(x["mk"], cf or x.get("q"), prof.get(i)), prof.get(i), s, (ai.get("cards") or {}).get(i), am.get(x["code"]), own.get(i),
                          s.get("wind") or sprout.wind_of(x, J, today.isoformat()), flow, th, P.get(i), today)
    log = list(old.get("log") or [])
    was = {}
    for e in log:
        was[e["id"]] = e
    for i, r in items.items():
        on, w = r["state"] == "on", was.get(i)
        if r["state"] == "hold" and w and w["on"]:
            r["since"] = w["d"]     # 못 받은 날은 꺼졌다고 적지 않아요
            continue
        if on != bool(w and w["on"]):
            log.append({"d": now.isoformat(timespec="seconds"), "id": i, "name": r["name"], "mk": r["mk"], "on": on,
                        "note": r.get("say") if on else ("; ".join(r["block"][:2]) or "모자란 묶음: " + ", ".join(GROUPS[n["g"]] for n in r["need"]))})
            was[i] = log[-1]
        if on:
            r["since"] = was[i]["d"]
    for i, w in list(was.items()):
        if w["on"] and i not in items:
            log.append({"d": now.isoformat(timespec="seconds"), "id": i, "name": w["name"], "mk": w["mk"], "on": False, "note": "발굴·투자검토 목록에서 빠졌어요"})
    t = now.isoformat(timespec="seconds")
    return {"updated": t, **src(t, 96, "aggregator_api", REPO.replace("/docs/", "/collector/") + "trigger.py"), "rule": RULE, "states": STATES,
            "count": {k: sum(r["state"] == k for r in items.values()) for k in STATES}, "missing": errs, "items": items, "log": log}


def problems(j, old=None):
    E = []
    for i, r in (j.get("items") or {}).items():
        if r["state"] == "on" and (not all(r["ok"].values()) or r["block"] or r["unk"] or len(r["off"]) < 2):
            E.append(f"{i}: 켜질 조건이 안 되는데 켜졌어요")
        for z in r["sig"]:
            if not all(z.get(k) for k in src(0, 0, 0, 0)):
                E.append(f"{i} {z['k']}: 출처 네 칸이 비었어요")
    if old and j["log"][:len(old.get("log") or [])] != (old.get("log") or []):
        E.append("log 의 지난 줄이 바뀌었어요")
    return E


def main():
    if "--check" in sys.argv:
        E = problems(load("trigger.json"))
        print("\n".join(E) or "매수 검토 트리거 자료 이상 없음")
        return 1 if E else 0
    old, j = load("trigger.json"), build()
    if OUT.exists() and not old:
        print("trigger.json 을 읽을 수 없어 멈춰요", file=sys.stderr)
        return 1
    E = problems(j, old)
    if E:
        print("\n".join(E), file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(j, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장 docs/trigger.json", j["count"], "못 받은 곳", len(j["missing"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
