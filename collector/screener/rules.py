"""스펙 v2.0 의 1·2·3·5단계 검사. 회사 하나의 숫자 -> 검사 목록(checks)

check = {"s": 단계, "k": 이름, "t": 쉬운 설명, "ok": True/False/None(자료 없음), "v": 실제 값, "need": 기준, "hard": 탈락 조건인지}
- hard=True 가 하나라도 ok=False 면 탈락
- CORE 의 검사는 자료가 없어도(ok=None) 탈락 — 핵심 숫자 없이 통과시키지 않기 위해
- hard=False 는 '우대'·'점검' 표시만
"""
import re
from datetime import datetime, timedelta

from .common import KST, avg, cagr, r1, ratio

CORE = {"rev_cagr", "op_cagr", "opm", "roe", "ocf", "cap", "tv"}
TAX = {"kr": 0.24, "us": 0.21}


def money(v, mk):
    if v is None:
        return "-"
    a = abs(v)
    if mk == "kr":
        if a >= 1e12:
            return f"{v / 1e12:,.1f}조원"
        return f"{v / 1e8:,.0f}억원"
    if a >= 1e9:
        return f"${v / 1e9:,.1f}B"
    return f"${v / 1e6:,.0f}M"


def pct(v):
    return "-" if v is None else f"{v:,.1f}%"


def times(v):
    return "-" if v is None else f"{v:,.1f}배"


def lastk(v, k):
    return v[-k:] if v else []


def ser(f, key, k=None):
    v = f.get(key) or []
    return lastk(v, k) if k else v


def consecutive_neg(vals):
    n = best = 0
    for x in vals:
        n = n + 1 if (x is not None and x < 0) else 0
        best = max(best, n)
    return best


class Checker:
    def __init__(self, spec, mk):
        self.spec, self.mk = spec, mk
        self.m = spec["market"]["KR" if mk == "kr" else "US"]
        self.out = []
        self.tags = []
        self.metrics = {}

    def add(self, s, k, t, ok, v, need, hard=True):
        self.out.append({"s": s, "k": k, "t": t, "ok": ok, "v": v, "need": need, "hard": hard})

    # ---------- 재무 숫자로 보는 검사 (1단계 일부, 2단계, 3단계) ----------
    def financial(self, it, f, is_fin):
        sp, m, mk = self.spec, self.m, self.mk
        M = self.metrics
        rev, op, ni = ser(f, "rev"), ser(f, "op"), ser(f, "ni")
        n = len(rev)
        M["years"] = f.get("years", [])

        # 3단계: 규모·성장·수익성
        cap = it.get("cap")
        self.add(3, "cap", "회사 크기(시가총액)", None if not cap else cap >= m["market_cap_min"],
                 money(cap, mk) + (" (모든 주식 종류를 더한 값)" if it.get("cap_list") else " (다른 주식 종류가 빠졌을 수 있음)" if it.get("cap_unk") else ""), "≥ " + money(m["market_cap_min"], mk))
        span = 3 if n >= 4 else (n - 1)
        rc = cagr(rev[-span - 1], rev[-1], span) if span >= 2 else None
        oc = cagr(op[-span - 1], op[-1], span) if span >= 2 and len(op) == n else None
        M["rev_cagr"], M["op_cagr"] = r1(rc), r1(oc)
        note = "" if span == 3 else f" ({span}년 자료)"
        self.add(3, "rev_cagr", "매출 3년 연평균 성장률", None if rc is None else rc >= m["revenue_cagr_min"], pct(rc) + note, f"≥ {m['revenue_cagr_min']}%")
        self.add(3, "op_cagr", "영업이익 3년 연평균 성장률", None if oc is None else oc >= m["op_income_cagr_min"], pct(oc) + note, f"≥ {m['op_income_cagr_min']}%")
        opm = [ratio(o, r) for o, r in zip(op, rev)]
        opm3 = avg(lastk(opm, 3))
        M["opm"], M["opm_list"] = r1(opm3), [r1(x) for x in opm]
        self.add(3, "opm", "영업이익률 3년 평균", None if opm3 is None else opm3 >= m["op_margin_avg_min"], pct(opm3) + (" (세전이익으로 어림)" if f.get("op_est") else ""), f"≥ {m['op_margin_avg_min']}%")
        soft = mk == "us" and re.search(r"Software|Internet|EDP|Data Processing|Prepackaged|Computer", (it.get("industry") or "") + (it.get("sector") or ""), re.I)
        if opm3 is not None and opm3 >= m["op_margin_bonus"]:
            self.tags.append("독점 기술 우대(영업이익률 15%↑)" if mk == "kr" else ("소프트웨어·플랫폼 우대(영업이익률 20%↑)" if soft else "고수익 우대(영업이익률 20%↑)"))
        # ROE 3년 연속
        roe = ser(f, "roe")
        if not any(x is not None for x in roe):
            eq = ser(f, "eq_owner") if any(ser(f, "eq_owner")) else ser(f, "eq")
            nn = ser(f, "ni_owner") if any(x is not None for x in ser(f, "ni_owner")) else ni
            roe = [ratio(x, avg([eq[i], eq[i - 1] if i else None])) if x is not None else None for i, x in enumerate(nn)]
        roe3 = lastk(roe, 3)
        M["roe_list"] = [r1(x) for x in roe]
        ok = None if len(roe3) < 3 or any(x is None for x in roe3) else all(x >= m["roe_min"] for x in roe3)
        self.add(3, "roe", "ROE 3년 연속", ok, " / ".join(pct(x) for x in roe3), f"매년 ≥ {m['roe_min']}%")
        # 부채비율
        dr = ser(f, "debt_ratio")
        de = dr[-1] if dr and dr[-1] is not None else ratio(ser(f, "liab")[-1] if ser(f, "liab") else None, ser(f, "eq")[-1] if ser(f, "eq") else None)
        M["de"] = r1(de)
        if is_fin:
            self.add(3, "de", "부채비율", None, pct(de), "금융업은 따지지 않음", hard=False)
        else:
            self.add(3, "de", "부채비율", None if de is None else (de >= 0 and de <= m["debt_ratio_max"]), pct(de), f"≤ {m['debt_ratio_max']}%")

        # 1단계(재무로 보는 것): 자본잠식·연속 적자·이익의 질·비용의 자산화
        eq_l = ser(f, "eq_owner")[-1] if any(x is not None for x in ser(f, "eq_owner")) else (ser(f, "eq")[-1] if ser(f, "eq") else None)
        capital = (ser(f, "capital") or [None])[-1]
        if eq_l is None:
            imp = None
        elif mk == "kr" and capital:
            imp = eq_l >= capital
        else:
            imp = eq_l > 0
        self.add(1, "impair", "자본잠식 없음", imp, money(eq_l, mk) + (f" (자본금 {money(capital, mk)})" if capital else ""), "자본 ≥ 자본금")
        lim = self.spec["exclusion"]["loss_years_max"]
        worst = max(consecutive_neg(lastk(ser(f, k), 4)) for k in ("op", "ni", "op_sep", "ni_sep"))
        self.add(1, "loss", "연속 영업적자·순손실 없음(연결·별도)", worst <= lim, f"최장 {worst}년 연속", f"{lim + 1}년 연속이면 탈락")
        ocf3, ni3 = lastk(ser(f, "ocf"), 3), lastk(ni, 3)
        so, sn = (sum(ocf3) if ocf3 and None not in ocf3 else None), (sum(ni3) if ni3 and None not in ni3 else None)
        q = so / sn if so is not None and sn and sn > 0 else None
        M["ocf_ni"] = r1(q, 2)
        self.add(1, "earn_q", "이익의 질(3년 누적 영업현금 ÷ 순이익)", None if q is None else q >= sp["exclusion"]["ocf_to_ni_min"], times(q), f"≥ {sp['exclusion']['ocf_to_ni_min']}배")
        ic3, op3 = lastk(ser(f, "intang_capex"), 3), lastk(op, 3)
        si = sum(x for x in ic3 if x is not None) if any(x is not None for x in ic3) else None
        sop = sum(x for x in op3 if x is not None) if op3 else None
        iq = si / sop if si is not None and sop and sop > 0 else (0.0 if si == 0 else None)
        self.add(1, "capitalize", "개발비 등 무형자산 과다 계상 없음", None if iq is None else iq <= sp["exclusion"]["intangible_to_op_max"],
                 "-" if iq is None else f"영업이익의 {iq * 100:.0f}%", f"≤ {sp['exclusion']['intangible_to_op_max'] * 100:.0f}%")

        # 2단계: 자본 효율·현금흐름·지급능력·활동성
        q2 = sp["quality"]
        roic = ser(f, "roic")
        roic3 = [x for x in lastk(roic, 3) if x is not None]
        if not roic3:
            tax = TAX[mk]
            eq_s, debt, cash, unk = ser(f, "eq"), ser(f, "debt"), ser(f, "cash"), ser(f, "debt_unk")
            roic3 = []
            for i in range(max(0, n - 3), n):
                ic = (eq_s[i] if i < len(eq_s) and eq_s[i] is not None else None)
                if ic is None or op[i] is None or (i < len(unk) and unk[i]):   # 빚을 못 찾은 해는 셈하지 않음
                    continue
                ic = ic + (debt[i] or 0 if i < len(debt) else 0) - (cash[i] or 0 if i < len(cash) else 0)
                roic3.append(999.0 if ic <= 0 else op[i] * (1 - tax) / ic * 100)
        rv = avg(roic3)
        M["roic"] = r1(rv) if rv is not None and rv < 999 else (999 if rv else None)
        self.add(2, "roic", "투하자본수익률(ROIC) 3년 평균", None if rv is None else rv >= q2["roic_min"],
                 "투하자본 거의 없음(순현금)" if rv and rv >= 999 else pct(rv), f"≥ {q2['roic_min']}%")
        gp = ser(f, "gp")
        gpm = [ratio(g, r) for g, r in zip(gp, rev)] if gp else []
        if not any(x is not None for x in gpm):
            gpm = ser(f, "gpm")
        g3 = lastk(gpm, 3)
        g3ok = [x for x in g3 if x is not None]
        rising = len(g3ok) == 3 and g3ok[0] < g3ok[1] < g3ok[2]
        ga = avg(g3ok)
        M["gpm"] = r1(ga)
        self.add(2, "gpm", "매출총이익률 3년 평균(또는 오르는 중)", None if ga is None else (ga >= q2["gross_margin_min"] or rising),
                 pct(ga) + (" · 3년 연속 상승" if rising else ""), f"≥ {q2['gross_margin_min']}%")
        ocf = ser(f, "ocf")
        o3 = lastk(ocf, 3)
        self.add(2, "ocf", "영업현금흐름 3년 연속 플러스", None if len(o3) < 3 or None in o3 else all(x > 0 for x in o3),
                 " / ".join(money(x, mk) for x in o3), f"{q2['ocf_positive_years']}년 모두 > 0")
        bad = [y for y, a, b in zip(lastk(M["years"], 3), lastk(ni, 3), o3) if a is not None and b is not None and a > 0 and b < 0]
        self.add(2, "ni_ocf", "순이익 흑자인데 영업현금 마이너스인 해 없음", None if not o3 or None in o3 else not bad, ", ".join(bad) or "없음", "없어야 함")
        capex = ser(f, "capex")
        fcf = [None if o is None else o - (c or 0) for o, c in zip(ocf, capex)] if capex else ocf
        M["fcf_list"] = fcf
        f3 = lastk(fcf, 3)
        pos = sum(1 for x in f3 if x is not None and x > 0)
        fm = avg([ratio(a, b) for a, b in zip(f3, lastk(rev, 3))])
        M["fcf_margin"] = r1(fm)
        self.add(2, "fcf", "잉여현금흐름(FCF) 꾸준히 플러스", None if not f3 or None in f3 else pos >= q2["fcf_positive_years"],
                 f"3년 중 {pos}년 플러스", f"{q2['fcf_positive_years']}년 이상")
        self.add(2, "fcf_margin", "FCF 마진(잉여현금 ÷ 매출) 3년 평균", None if fm is None else fm >= q2["fcf_margin_min"], pct(fm), f"≥ {q2['fcf_margin_min']}%")
        icr = ser(f, "icr")
        il = next((x for x in reversed(icr) if x is not None), None)
        intr = ser(f, "interest")
        if il is None and op and op[-1] is not None:
            ie = intr[-1] if intr else None
            il = (op[-1] / ie) if ie else (999.0 if (f.get("has_ratio_page") or ie == 0 or not any(intr)) else None)
        zombie = all(x is not None and x < 1 for x in lastk(icr, 3)) and len(lastk(icr, 3)) == 3
        M["icr"] = r1(il)
        self.add(2, "icr", "이자보상배율(영업이익 ÷ 이자비용)", None if il is None else (il >= q2["interest_coverage_min"] and not zombie),
                 "이자 낼 빚 거의 없음" if il and il >= 999 else times(il), f"≥ {q2['interest_coverage_min']}배")
        cr = next((x for x in reversed(ser(f, "cr")) if x is not None), None) or ratio((ser(f, "ca") or [None])[-1], (ser(f, "cl") or [None])[-1])
        ca, cl, inv = (ser(f, "ca") or [None])[-1], (ser(f, "cl") or [None])[-1], (ser(f, "inv") or [None])[-1]
        qr = next((x for x in reversed(ser(f, "qr")) if x is not None), None) or (ratio(ca - (inv or 0), cl) if ca is not None and cl else None)
        M["cr"], M["qr"] = r1(cr), r1(qr)
        if is_fin:
            self.add(2, "cr", "유동비율·당좌비율", None, f"{pct(cr)} · {pct(qr)}", "금융업은 따지지 않음", hard=False)
        else:
            self.add(2, "cr", "유동비율", None if cr is None else cr >= q2["current_ratio_min"], pct(cr), f"≥ {q2['current_ratio_min']}%")
            self.add(2, "qr", "당좌비율", None if qr is None else qr >= q2["quick_ratio_min"], pct(qr), f"≥ {q2['quick_ratio_min']}%")
        for key, name, src in (("ar_turn", "매출채권 회전율", "ar"), ("inv_turn", "재고자산 회전율", "inv")):
            t = ser(f, key)
            if not any(x is not None for x in t):
                b = ser(f, src)
                t = [ratio(r, x, pct=False) if x else None for r, x in zip(rev, b)] if b else []
            tt = [x for x in lastk(t, 4) if x is not None]
            if len(tt) >= 3:
                base = avg(tt[:-1])
                drop = (base - tt[-1]) / base if base else 0
                ok = drop <= q2["turnover_drop_max"]
                v = f"{tt[-1]:.1f}회 (앞 해 평균 {base:.1f}회)"
            else:
                ok, v = None, "재고·채권이 거의 없거나 자료 없음"
            self.add(2, key, f"{name} 급감 없음", ok, v, f"{q2['turnover_drop_max'] * 100:.0f}% 넘게 줄지 않기", hard=ok is not None)
        if mk == "kr":
            rs = next((x for x in reversed(ser(f, "reserve")) if x is not None), None)
            M["reserve"] = r1(rs, 0)
            self.add(2, "reserve", "유보율", None if rs is None else rs >= q2["retention_ratio_min_kr"], pct(rs), f"≥ {q2['retention_ratio_min_kr']:.0f}%",
                     hard=rs is not None)
        cash, debt = (ser(f, "cash") or [None])[-1], (ser(f, "debt") or [None])[-1]
        if cash is not None:
            nc = None if (ser(f, "debt_unk") or [False])[-1] else cash - (debt or 0)
            M["net_cash"] = nc
            if nc and nc > 0:
                self.tags.append("순현금 기업 우대")
            self.add(2, "net_cash", "순현금(현금 − 차입금)", None if nc is None else nc > 0,
                     "이자를 내는데 빚 금액을 찾지 못함(확인 필요)" if nc is None else money(nc, mk), "플러스면 우대", hard=False)
        # 3단계: 주주 환원
        dps, buy = ser(f, "dps"), ser(f, "buyback")
        if mk == "kr":
            d3 = lastk(dps, 3)
            divok = len(d3) == 3 and all(x is not None and x > 0 for x in d3)
            bb = any(x and x > 0 for x in lastk(buy, 3))
            M["sr"] = {"div3": divok, "buyback": bb}
            self.add(3, "sr", "주주 환원(3년 연속 배당 또는 자사주 매입·소각)", True if (divok or bb) else None,
                     ("3년 연속 배당" if divok else "") + (" · 자사주 매입" if bb else ""), "둘 중 하나")
        else:
            dd = [x for x in lastk(dps, m["dividend_growth_years"] + 1) if x is not None]
            grow = len(dd) >= m["dividend_growth_years"] + 1 and all(b >= a for a, b in zip(dd, dd[1:])) and dd[-1] > dd[0]
            b3 = lastk(buy, m["buyback_years"])
            bb = len(b3) == m["buyback_years"] and all(x and x > 0 for x in b3)
            M["sr"] = {"div_growth": grow, "buyback": bb}
            self.add(3, "sr", f"주주 환원(배당 {m['dividend_growth_years']}년 이상 증가 또는 꾸준한 자사주 매입)", grow or bb,
                     ("배당 증가" if grow else "") + (" · 매년 자사주 매입" if bb else "") or "확인 안 됨", "둘 중 하나")
        # 연구개발 비율(4단계 참고용 숫자)
        rnd = ser(f, "rnd")
        M["rnd_ratio"] = r1(avg([ratio(a, b) for a, b in zip(lastk(rnd, 3), lastk(rev, 3))]))

    # ---------- 시세로 보는 검사 ----------
    def market_data(self, it, rows, min_years):
        mk, m = self.mk, self.m
        if rows:
            last60 = rows[-60:]
            tv = sum(c * v for _, c, v, _ in last60) / len(last60)
            first = rows[0][0]
            first_d = datetime.strptime(first[:8], "%Y%m%d") if first[:8].isdigit() else datetime.fromisoformat(first[:10])
        else:
            tv, first_d = it.get("tv1"), None
        self.metrics["tv"] = tv
        self.add(3, "tv", "하루 평균 거래대금(최근 60거래일)", None if not tv else tv >= m["avg_trading_value_min"], money(tv, mk) + ("" if rows else " (하루 기준)"),
                 "≥ " + money(m["avg_trading_value_min"], mk))
        old = None
        why = ""
        if it.get("ipoyear"):
            old = datetime.now(KST).year - it["ipoyear"] >= min_years
            why = f"{it['ipoyear']}년 상장"
        elif first_d is not None:
            need = datetime.now() - timedelta(days=365 * min_years - 15)
            old = first_d <= need
            why = "3년 넘게 거래됨" if old else f"{first_d:%Y-%m} 처음 거래"
        self.add(1, "ipo", f"상장 {min_years}년 이상", old, why or "-", f"{min_years}년 이상")
        fr = [x for *_, x in rows[-60:] if x is not None] if rows else []
        if fr:
            self.metrics["foreign"] = fr[-1]
            if fr[-1] >= self.spec["valuation"]["foreign_ratio_bonus_kr"]:
                self.tags.append(f"외국인 지분율 {fr[-1]:.0f}% 우대")
            if len(fr) >= 40 and fr[-1] - fr[0] >= 1:
                self.tags.append("외국인 지분 늘어나는 중")
            self.add(5, "foreign", "외국인 지분율", fr[-1] >= self.spec["valuation"]["foreign_ratio_bonus_kr"], f"{fr[-1]:.1f}% (60일 전 {fr[0]:.1f}%)",
                     "높거나 늘면 우대", hard=False)

    # ---------- 공시로 보는 1단계 ----------
    def disclosures_kr(self, cls, audit=None, split_kinds=None):
        ex = self.spec["exclusion"]
        if cls is None:
            self.add(1, "disc", "DART 공시 이력", None, "공시를 읽지 못함", "다시 시도 필요")
            return
        ev, cut3 = cls["ev"], cls["cut3"]
        in3 = lambda k: [e for e in ev[k] if e["d"] >= cut3]  # noqa: E731
        T = lambda L: "; ".join(f"{e['d']} {e['t']}" for e in L[:3]) or "없음"  # noqa: E731
        self.add(1, "warn", "관리·투자주의환기·불성실공시·투자경고/위험 지정 이력(3년)", not in3("warn"), T(in3("warn")), "없어야 함")
        self.add(1, "delist", "상장폐지 실질심사 사유 이력", not ev["delist"], T(ev["delist"]), "없어야 함")
        self.add(1, "halt", "거래정지 이력(액면분할 등 절차 제외)", not in3("halt"), T(in3("halt")), "없어야 함")
        if audit:
            bad = [f"{y} {o}" for y, o, e in audit if o and "적정" not in o or re.search(r"계속기업", e or "")]
            self.add(1, "audit", "감사의견 5년 연속 '적정'·계속기업 불확실성 없음", not bad and len(audit) >= 3,
                     "; ".join(bad) or f"{len(audit)}년 모두 적정", "5년 모두 적정")
        else:
            self.add(1, "audit", "감사의견 비적정·계속기업·내부회계 비적정 공시 없음(5년)", not ev["audit"], T(ev["audit"]) if ev["audit"] else "관련 공시 없음(공시 제목 기준)", "없어야 함")
        self.add(1, "crime", "횡령·배임·분식·주가조작·기소 공시 없음", not ev["crime"], T(ev["crime"]), "없어야 함")
        mz = in3("mezz")
        self.add(1, "mezz", "CB·BW·EB 수시 발행 없음(3년)", len(mz) <= ex["mezzanine_max"], f"{len(mz)}건" + (f" ({T(mz)})" if mz else ""), f"{ex['mezzanine_max']}건 이하")
        ri = in3("rights")
        self.add(1, "rights", "잦은 유상증자 없음(3년)", len(ri) <= ex["rights_offering_max"], f"{len(ri)}건", f"{ex['rights_offering_max']}건 이하")
        sp = [e for e in ev["split"]]
        phys = [e for e in sp if (split_kinds or {}).get(e["rcp"]) == "물적분할"]
        unknown = [e for e in sp if (split_kinds or {}).get(e["rcp"]) is None]
        self.add(1, "split", "물적분할(쪼개기 상장) 이력 없음(5년)", False if phys else (None if unknown else True),
                 T(phys) if phys else (f"회사분할결정 {len(unknown)}건(종류 확인 필요)" if unknown else "없음"), "없어야 함", hard=bool(phys) or not unknown)
        ow = in3("owner")
        self.add(1, "owner", "최대주주 변경 2회 미만(3년)", len(ow) <= ex["owner_change_max"], f"{len(ow)}회", f"{ex['owner_change_max']}회 이하")
        rn = ev["rename"]
        self.add(1, "rename", "잦은 상호 변경 없음(5년)", len(rn) <= ex["name_change_max"], f"{len(rn)}회", f"{ex['name_change_max']}회 이하")
        bp = in3("biz_purpose")
        self.add(1, "biz_purpose", "사업목적 무분별 추가 없음(3년)", len(bp) <= 1, f"{len(bp)}건", "1건 이하")
        rel = in3("related")
        self.add(1, "related", "특수관계인 내부거래 과다 여부", None, f"관련 공시 {len(rel)}건(3년)", "4단계 정성 평가에서 확인", hard=False)
        tot, cor = cls["total3"], cls["corr3"]
        rr = cor / tot if tot else 0
        late = in3("late")
        bad_corr = cor >= ex["correction_min_count"] and rr > ex["correction_ratio_max"]
        self.add(1, "corr", "잦은 정정·번복·지연 공시 없음(3년)", not bad_corr and not late,
                 f"정정 {cor}건 / 전체 {tot}건 ({rr * 100:.0f}%)" + (f" · {T(late)}" if late else ""), f"정정 비율 ≤ {ex['correction_ratio_max'] * 100:.0f}%")
        bb = in3("buyback")
        if bb:
            self.metrics["buyback_disc"] = len(bb)
            for c in self.out:
                if c["k"] == "sr" and not c["ok"]:
                    c["ok"], c["v"] = True, (c["v"] + f" · 자사주 공시 {len(bb)}건").strip(" ·")

    def disclosures_us(self, cls, fin):
        ex = self.spec["exclusion"]
        if cls is None:
            self.add(1, "disc", "SEC 공시 이력", None, "공시를 읽지 못함", "다시 시도 필요")
            return
        ev = cls["ev"]
        T = lambda L: "; ".join(f"{e['d']} {e['t']}" for e in L[:3]) or "없음"  # noqa: E731
        self.add(1, "delist", "상장폐지 통지·파산 절차 없음(3년)", not ev["delist"] and not ev["bankrupt"], T(ev["delist"] + ev["bankrupt"]), "없어야 함")
        self.add(1, "audit", "과거 재무제표 정정(8-K 4.02, 분식 의심) 없음", not ev["restate"], T(ev["restate"]), "없어야 함")
        self.add(1, "auditor", "회계감사인 잦은 교체 없음", len(ev["auditor"]) <= 1, f"{len(ev['auditor'])}회", "1회 이하", hard=False)
        self.add(1, "owner", "경영권 변경 2회 미만(3년)", len(ev["control"]) <= ex["owner_change_max"], f"{len(ev['control'])}회", f"{ex['owner_change_max']}회 이하")
        self.add(1, "rename", "잦은 회사 이름 변경 없음(5년)", len(ev["rename"]) <= ex["name_change_max"], T(ev["rename"]), f"{ex['name_change_max']}회 이하")
        bad_corr = len(ev["amend"]) >= 3
        self.add(1, "corr", "잦은 정정·지연 공시 없음(3년)", not bad_corr and not ev["late"], f"정정 {len(ev['amend'])}건 · 지연 {len(ev['late'])}건", "정정 3건 미만, 지연 없음")
        conv = [x for x in lastk(fin.get("conv") or [], 3) if x]
        self.add(1, "mezz", "전환사채 수시 발행 없음(3년)", len(conv) <= ex["mezzanine_max"], f"{len(conv)}년 발행", f"{ex['mezzanine_max']}년 이하")
        eq = fin.get("eq") or []
        iss = [a for a, e in zip(lastk(fin.get("stock_iss") or [], 3), lastk(eq, 3)) if a and e and e > 0 and a / e > 0.05]
        self.add(1, "rights", "잦은 신주 발행(희석) 없음(3년)", len(iss) <= ex["rights_offering_max"], f"자본의 5% 넘는 발행 {len(iss)}년", f"{ex['rights_offering_max']}년 이하")
        self.add(1, "crime", "경영진 범죄·소송 리스크", None, "SEC 자료로 자동 확인 안 됨", "4단계 정성 평가에서 확인", hard=False)

    # ---------- 5단계 밸류에이션 ----------
    def valuation(self, it, f, rows):
        mk, V = self.mk, self.spec["valuation"]
        M = self.metrics
        cap = it.get("cap")
        ni = ser(f, "ni_owner") if any(x is not None for x in ser(f, "ni_owner")) else ser(f, "ni")
        eq = ser(f, "eq_owner") if any(x is not None for x in ser(f, "eq_owner")) else ser(f, "eq")
        nl, el = (ni or [None])[-1], (eq or [None])[-1]
        if f.get("fx_unk"):   # 이익의 돈 단위와 시가총액(달러)을 맞추지 못하면 셈하지 않음
            nl = el = None
        per = cap / nl if cap and nl and nl > 0 else None
        pbr = cap / el if cap and el and el > 0 else None
        hp, hb = [x for x in lastk(ser(f, "per"), V["band_years"]) if x and x > 0], [x for x in lastk(ser(f, "pbr"), V["band_years"]) if x and x > 0]
        if not hp and rows and f.get("ends") and not odd_share(it, f, mk):
            px = {r[0][:8]: r[1] for r in rows}
            days = sorted(px)
            for end, e, n_, q in zip(f["ends"][-V["band_years"]:], lastk(ser(f, "eps"), V["band_years"]),
                                     lastk(ser(f, "ni"), V["band_years"]), lastk(ser(f, "eq"), V["band_years"])):
                k = end.replace("-", "")
                d = next((x for x in reversed(days) if x <= k), None)
                if not d or not e or e <= 0:
                    continue
                p = px[d]
                hp.append(p / e)
                if n_ and q and q > 0:
                    hb.append(p * (n_ / e) / q)
        M.update(per=r1(per), pbr=r1(pbr, 2), per_band=[r1(min(hp)), r1(max(hp)), r1(avg(hp))] if hp else None,
                 pbr_band=[r1(min(hb), 2), r1(max(hb), 2), r1(avg(hb), 2)] if hb else None)
        above = per is not None and pbr is not None and hp and hb and per > max(hp) and pbr > max(hb)
        if hp:
            self.add(5, "band", f"PER·PBR {V['band_years']}년 밴드 상단 돌파 아님", not above if V["exclude_above_band"] else None,
                     f"PER {times(per)} (밴드 {min(hp):.1f}~{max(hp):.1f}) · PBR {times(pbr)}" + (f" (밴드 {min(hb):.1f}~{max(hb):.1f})" if hb else ""),
                     "둘 다 밴드 최고값을 넘으면 탈락", hard=bool(V["exclude_above_band"]))
        else:
            self.add(5, "band", "PER·PBR 밴드", None, f"PER {times(per)} · PBR {times(pbr)} (지난 밴드 자료 없음)", "밴드 상단 돌파 아님", hard=False)
        eps = ser(f, "eps")
        span = 3 if len(eps) >= 4 else len(eps) - 1
        g = cagr(eps[-span - 1], eps[-1], span) if span >= 2 else None
        if g is None and len(ni) >= 4:
            g = cagr(ni[-4], ni[-1], 3)
        peg = per / g if per and g and g > 0 else None
        M["eps_cagr"], M["peg"] = r1(g), r1(peg, 2)
        self.add(5, "peg", "PEG(PER ÷ EPS 성장률)", None if peg is None else peg <= V["peg_max"], f"{peg:.2f}" if peg else ("성장 없음" if per else "-"),
                 f"≤ {V['peg_max']} 점검", hard=False)
        op, da = (ser(f, "op") or [None])[-1], (ser(f, "da") or [None])[-1]
        ebitda = (op or 0) + (da or 0) if op is not None else None
        debt, cash = (ser(f, "debt") or [None])[-1], (ser(f, "cash") or [None])[-1]
        ev = cap + (debt or 0) - (cash or 0) if cap and not (ser(f, "debt_unk") or [False])[-1] else None
        if f.get("fx_unk"):
            ev = None
        M["ev_ebitda"] = r1(ev / ebitda) if ev and ebitda and ebitda > 0 else None
        if mk == "us":
            M["shares"] = cap / it["price"] if odd_share(it, f, mk) and cap and it.get("price") else (nl / eps[-1]) if nl and eps and eps[-1] else None


def odd_share(it, f, mk):
    """미국 주식 한 장이 본국 주식 한 주와 다를 수 있는가(예탁증서). 그러면 주당 이익으로 만든 지난 PER 밴드를 쓰지 않음"""
    if mk != "us":
        return False
    if f.get("fx") or f.get("fx_unk"):
        return True
    ni, eps, cap, px = (ser(f, "ni") or [None])[-1], (ser(f, "eps") or [None])[-1], it.get("cap"), it.get("price")
    if f.get("dom", True) or not (ni and eps and cap and px):
        return False
    return not 0.67 < (ni / eps) / (cap / px) < 1.5


def fx_note(c, f):
    """돈 단위를 바꿨거나 못 바꾼 회사의 표시"""
    cur, x = f.get("cur"), f.get("fx")
    if x:
        c["fx"] = x
        c["tags"].append(f"{cur}로 내는 실적을 달러로 바꿔 셈함")
    elif f.get("fx_unk"):
        c["fx_unk"] = cur
        c["tags"].append(f"{cur} 환율을 못 받아 PER 보류")
        c["metrics"]["net_cash"] = None
        for ch in c["checks"]:   # 달러가 아닌 금액에 달러 표시가 붙지 않게
            if ch["k"] != "cap" and "$" in str(ch["v"]):
                ch["v"] = ch["v"].replace("$", cur + " ")


def peer_check(companies, spec):
    """같은 업종(시장별) 회사들의 EV/EBITDA 중앙값과 비교 (5단계, 점검 표시)"""
    mx = spec["valuation"]["ev_ebitda_peer_max"]
    groups = {}
    for c in companies:
        v = c["metrics"].get("ev_ebitda")
        if v and v > 0:
            groups.setdefault((c["mk"], c.get("peer") or ""), []).append(v)
    allv = {}
    for (mk, _), L in groups.items():
        allv.setdefault(mk, []).extend(L)
    med = lambda L: sorted(L)[len(L) // 2] if L else None  # noqa: E731
    for c in companies:
        v = c["metrics"].get("ev_ebitda")
        L = groups.get((c["mk"], c.get("peer") or ""), [])
        base, who = (med(L), "같은 업종") if len(L) >= 5 else (med(allv.get(c["mk"], [])), "시장 전체")
        c["metrics"]["ev_ebitda_peer"] = r1(base)
        c["checks"].append({"s": 5, "k": "ev_ebitda", "t": f"EV/EBITDA ({who} 중앙값과 비교)", "ok": None if not v or not base else v <= base * mx,
                            "v": f"{v:.1f}배 ({who} {base:.1f}배)" if v and base else "-", "need": f"{who}의 {mx}배 이하 점검", "hard": False})


def verdict(checks):
    fails = [c for c in checks if c["hard"] and c["ok"] is False]
    core_missing = [c for c in checks if c["k"] in CORE and c["ok"] is None]
    return fails, core_missing


def score(m, mk, spec):
    """정량 점수 0~100: 기준을 얼마나 넉넉히 넘는지 (각 항목 최대 2.5배까지)"""
    t = spec["market"]["KR" if mk == "kr" else "US"]
    parts = [(m.get("rev_cagr"), t["revenue_cagr_min"]), (m.get("op_cagr"), t["op_income_cagr_min"]), (m.get("opm"), t["op_margin_avg_min"]),
             (min(m.get("roic") or 0, 60) or None, spec["quality"]["roic_min"]), (m.get("fcf_margin"), spec["quality"]["fcf_margin_min"])]
    rl = [x for x in (m.get("roe_list") or [])[-3:] if x is not None]
    parts.append((min(rl) if rl else None, t["roe_min"]))
    s = sum(max(0, min((v or 0) / b, 2.5)) for v, b in parts)
    if m.get("peg"):
        s += max(0, min(1.5 / m["peg"], 2.5)) if m["peg"] > 0 else 0
        n = 7
    else:
        n = 6
    return round(s / (2.5 * n) * 100)
