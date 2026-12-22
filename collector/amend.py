"""공시 정정 묶음 · 다중 정정 경고 (2026-12-21 사용자 요청)

왜: 알테오젠 2026.12.16 [기재정정] 증권신고서(합병)(제3차 정정)처럼 같은 서류가 여러 번 정정되고,
금감원 정정신고서 제출요구까지 있었는데 보드에는 제목 한 줄씩만 보였어요.
수집 자료(watch.json disc)가 {d,t,who,u,lv,key} 뿐이라 정정 차수·정정요구·정정사항을 담을 칸이 없었고,
본문 받기(disc_bodies)는 제목에 '정정'이 있으면 일부러 건너뛰었어요.

이 모듈이 하는 일
1) chains(disc)  — 제목만으로 같은 서류의 정정을 묶어 각 줄에 'am' 칸을 붙여요(네트워크 없음).
   - amendment_round: 그 서류의 [기재정정] 몇 번째인지(최초 제출 = 0). [첨부정정]은 attach_round 로 따로 세요.
   - correction_demand: 금감원 '정정신고서제출요구'·'정정명령' 공시나 제목의 [정정제출요구]·[정정명령부과] 표시.
   - multi_amend_warning: 기재정정 2회 이상 → 화면 '고위험 정정' 배지.
2) parse_amend(html) — DART '정정신고(보고)' 첫 쪽 원문에서
   - 제출·정정 연혁 표(제출일자·문서명·비고 → 차수와 그 차수의 표시 색)
   - '정정사항' 표(항목 / 정정요구ㆍ명령 관련 여부 / 정정사유 / 정정 전 / 정정 후)
   - 굵은 빨간색 추가 기재 여부(글씨 style 또는 '굵은 빨간색' 안내 문구)
   를 읽어요. 못 읽으면 칸을 비우고 화면에 '원문 확인 필요'로 보여요(추정으로 채우지 않음).

출처 칸(CLAUDE.md 필수 원칙 1): as_of_timestamp(공시 접수일 KST), max_age_hours, source_tier('primary_filing'), source_url.
본문을 못 읽은 칸은 resolved: false.

2026-12-22 사용자 요청으로 더한 것
- unread(am): 각주 본문((주1) 등)·핵심투자위험 알림문·정정사항을 못 읽었으면 무엇을 못 읽었는지. 화면·음성 모두 NEED_SRC 를 꼭 보여요.
- item_names(changes): 정정된 핵심 항목 이름(이사회 의견서, 특수관계인 이해관계 …).
- outside(rows, shown): 화면 목록보다 앞선 정정('조회 기간 외 정정 N건').
- voice(rows, …): 위 내용을 읽어 주는 문장(watch.json 의 briefing_lines).
"""
import html as _html
import re
from datetime import datetime, timedelta, timezone

NEED_SRC = "원문 미확인(알림문/각주 별도 확인)"

TAG_RX = r"\[(기재정정|첨부정정|첨부추가|정정제출요구|정정명령부과|발행조건확정|연장결정|변경등록|기재정정\s*\d*)\]"
DEMAND_RX = re.compile(r"정정신고서\s*제출\s*요구|정정\s*명령|정정제출요구|정정명령부과")
MAX_AGE_H = 24 * 7  # 공시 자체는 바뀌지 않지만 새 정정이 붙을 수 있어 1주일마다 다시 봐요.


def base_title(t):
    """'[기재정정] 증권신고서(합병)' → '증권신고서(합병)'. 금감원 '정정신고서제출요구 ( 2026.10.19. 제출 증권신고서(합병) )' → '증권신고서(합병)'."""
    t = (t or "").strip()
    m = re.match(r"^정정신고서\s*제출\s*요구\s*\(\s*[\d.\s]*제출\s*(.+?)\s*\)\s*$", t)
    if m:
        return re.sub(r"\s+", "", m.group(1))
    m = re.match(r"^정정\s*명령[^(]*\(\s*[\d.\s]*제출\s*(.+?)\s*\)\s*$", t)
    if m:
        return re.sub(r"\s+", "", m.group(1))
    while True:
        n = re.sub(r"^\s*" + TAG_RX + r"\s*", "", t)
        if n == t:
            break
        t = n
    return re.sub(r"\s+", "", t)


def tags_of(t):
    return [re.sub(r"\s*\d+$", "", x) for x in re.findall(TAG_RX, t or "")]


def is_demand_row(x):
    """금감원이 낸 정정요구·명령 공시 자체(회사 공시 아님)."""
    t = x.get("t", "")
    return bool(re.match(r"^\s*(정정신고서\s*제출\s*요구|정정\s*명령)", t))


def _rcp(u):
    m = re.search(r"rcpNo=(\d{14})", u or "")
    return m.group(1) if m else ""


FOOT = re.compile(r"^\s*\(?\s*주\s*(\d+)\s*\)")
RISK_DOC = re.compile(r"증권신고서|투자설명서")  # '핵심투자위험 알림문'이 실리는 서류


def _short_item(section, item):
    """'제1부 합병의 개요 - IX. 이사회 의견서에 관한 사항' → '이사회 의견서'."""
    sec = section.split(" - ")[-1] if " - " in section else ""
    t = sec if re.match(r"^\s*[IVXⅠ-Ⅻ]+\s*\.", sec) else item.split(" / ")[0]
    t = re.sub(r"^\s*(?:[IVXⅠ-Ⅻ]+|\d+)\s*\.\s*", "", t)
    t = re.split(r"\s+\d+\.\s", t)[0]
    t = re.sub(r"\s*\(\d+\)\s*$", "", t)
    t = re.sub(r"특수관계인과 상대\s*법인과의", "특수관계인", t)
    t = re.sub(r"(?:에|과|와)\s*(?:관한|관련한?)\s*(?:사항)?\s*$", "", t)
    return t.strip(" -·")[:40]


def broken(c):
    """칸이 합쳐진 줄이라 정정 전·후를 어느 칸인지 못 가른 줄(예: 일정표의 '종료일'). 추측해서 채우지 않아요."""
    return not (c.get("before") or c.get("after"))


def item_names(changes):
    """정정사항 표에서 핵심 항목 이름만(중복 없이, 표 순서대로)."""
    out = []
    for c in changes or []:
        if broken(c):
            continue
        n = _short_item(c.get("section") or "", c.get("item") or "")
        if n and n not in out:
            out.append(n)
    return out


def unread(base, p):
    """원문에서 아직 못 읽은 것. 하나라도 있으면 화면·음성에 NEED_SRC 를 꼭 붙여요."""
    if not p.get("parsed"):
        return ["정정사항 전체"]
    out = []
    notes = [m.group(1) for c in p.get("changes") or [] for m in [FOOT.match(c.get("after") or "") or FOOT.match(c.get("before") or "")] if m]
    if notes:
        out.append(f"각주 본문(주{notes[0]}" + (f"~주{notes[-1]}" if len(notes) > 1 else "") + ")")
    note = p.get("core_risk_note") or ""
    if RISK_DOC.search(base) and (not note or "정오표" in note):  # '별도 정오표 없이 본문에 직접 정정' 안내만 있으면 알림문은 못 읽은 것
        out.append("핵심투자위험 알림문")
    if not p.get("changes") or any(broken(c) for c in p["changes"]):
        out.append("일부 항목의 정정 전후 값" if p.get("changes") else "정정 전후 값")
    return out


def chains(disc, parsed=None):
    """disc(최신순 목록)를 고치지 않고 같은 줄에 'am' 칸을 붙인 새 목록을 돌려줘요.
    parsed: {rcp: parse_amend 결과} — 있으면 정정사항·빨간 글씨를 함께 붙여요."""
    parsed = parsed or {}
    rows = [dict(x) for x in disc]
    order = sorted(range(len(rows)), key=lambda i: (rows[i].get("d", ""), _rcp(rows[i].get("u"))))
    state = {}  # base → {round, attach, demands, original, members}
    for i in order:
        x = rows[i]
        b = base_title(x.get("t"))
        if not b:
            continue
        tg = tags_of(x.get("t"))
        st = state.get(b)
        if is_demand_row(x):
            st = state.setdefault(b, {"round": 0, "attach": 0, "demands": [], "original": None, "members": []})
            st["demands"].append({"d": x.get("d"), "t": x.get("t"), "u": x.get("u"), "by": x.get("who") or "금융감독원"})
            continue
        amended = any(k in ("기재정정", "첨부정정", "첨부추가") for k in tg)
        if not amended:
            # 정정 아닌 원래 서류 → 새 묶음 시작(같은 이름의 다른 해 서류와 섞이지 않게)
            state[b] = {"round": 0, "attach": 0, "demands": [], "original": {"d": x.get("d"), "u": x.get("u")}, "members": [i]}
            continue
        if st is None:
            st = state.setdefault(b, {"round": 0, "attach": 0, "demands": [], "original": None, "members": []})
        if "기재정정" in tg:
            st["round"] += 1
        else:
            st["attach"] += 1
        st["members"].append(i)
        if "정정제출요구" in tg or "정정명령부과" in tg:
            st["demands"].append({"d": x.get("d"), "t": x.get("t"), "u": x.get("u"), "by": "제목 표시", "self": True})
        p = parsed.get(_rcp(x.get("u"))) or {}
        rnd = st["round"]
        if p.get("round") and "기재정정" in tg:
            rnd = max(rnd, p["round"])  # 원문 연혁 표가 더 정확(목록 기간 밖의 앞선 정정까지 셈)
            st["round"] = rnd
        dem = [d for d in st["demands"] if d.get("d", "") <= x.get("d", "")]
        demand_rows = [r for r in (p.get("changes") or []) if r.get("demand") == "예"]
        am = {
            "base": b,
            "kind": "기재정정" if "기재정정" in tg else "첨부정정",
            "amendment_round": rnd if "기재정정" in tg else None,
            "attach_round": st["attach"] if "기재정정" not in tg else None,
            "rounds_so_far": rnd,
            "original_date": (p.get("original_date") or (st["original"] or {}).get("d")),
            "correction_demand": bool(dem or demand_rows),
            "demands": dem[-3:],
            "demand_items": len(demand_rows) if p.get("parsed") else None,
            "multi_amend_warning": rnd >= 2,
            "history": p.get("history") or [],
            "changes": (p.get("changes") or [])[:12],
            "changes_total": len(p.get("changes") or []),
            "red_bold": p.get("red_bold") if p.get("parsed") else None,
            "round_color": p.get("round_color"),
            "core_risk_note": p.get("core_risk_note"),
            "items": item_names(p.get("changes"))[:8],
            "items_total": len(item_names(p.get("changes"))),
            "unread": unread(b, p),
            "parsed": bool(p.get("parsed")),
            "resolved": bool(p.get("parsed")),
            "as_of_timestamp": f"{x.get('d', '')}T00:00:00+09:00" if x.get("d") else None,
            "max_age_hours": MAX_AGE_H,
            "source_tier": "primary_filing",
            "source_url": x.get("u"),
        }
        x["am"] = am
    # 같은 묶음의 앞선 정정 줄에도 '이 서류는 지금까지 N차' 를 알려 줘요(최신 줄과 숫자가 엇갈려 보이지 않게).
    for b, st in state.items():
        for i in st["members"]:
            if "am" in rows[i]:
                rows[i]["am"]["chain_rounds"] = st["round"]
                rows[i]["am"]["chain_demand"] = bool(st["demands"])
    return rows


def alerts(rows, since):
    """since(YYYY-MM-DD) 뒤 공시 중 서류별 최신 정정 한 줄씩: 기재정정 2회 이상 또는 정정요구·명령 이력."""
    seen, out = set(), []
    for x in rows:  # 최신순
        am = x.get("am")
        if not am or x.get("d", "") < since or am["base"] in seen:
            continue
        seen.add(am["base"])
        if am.get("chain_rounds", 0) >= 2 or am.get("chain_demand") or am.get("correction_demand"):
            out.append({"d": x["d"], "t": x["t"], "u": x["u"], "base": am["base"], "round": am.get("chain_rounds", 0),
                        "demand": bool(am.get("chain_demand") or am.get("correction_demand")),
                        "items": am["items"], "items_total": am["items_total"], "unread": am["unread"],
                        "red_bold": am.get("red_bold"), "high": am.get("chain_rounds", 0) >= 2,
                        "as_of_timestamp": am["as_of_timestamp"], "max_age_hours": MAX_AGE_H,
                        "source_tier": "primary_filing", "source_url": x["u"]})
    return out


def outside(rows, shown, url, now=None):
    """화면에 보내는 최근 shown 건보다 앞선 정정. 없으면 n=0(빈 목록으로 끝내지 않고 어느 기간을 봤는지 남겨요)."""
    now = now or datetime.now(timezone(timedelta(hours=9)))
    old = [x for x in rows[shown:] if x.get("am")]
    return {"n": len(old), "items": [{"d": x["d"], "t": x["t"], "u": x["u"]} for x in old[:12]],
            "from": old[-1]["d"] if old else None, "to": old[0]["d"] if old else None,
            "shown_from": rows[:shown][-1]["d"] if rows else None, "query_from": rows[-1]["d"] if rows else None,
            "in_range": sum(1 for x in rows[:shown] if x.get("am")),
            "resolved": not old, "as_of_timestamp": now.isoformat(timespec="minutes"), "max_age_hours": MAX_AGE_H,
            "source_tier": "primary_filing", "source_url": url}


def _say(t):
    """서류 이름을 읽기 좋게: 괄호·가운뎃점을 쉼표로."""
    return re.sub(r"\s*,\s*$", "", re.sub(r"[(（]", ", ", t).replace(")", "").replace("）", "").replace("ㆍ", ", ").replace("·", ", "))


def _day(d):
    return f"{int(d[5:7])}월 {int(d[8:10])}일"


def voice(alert, out):
    """정정 공시를 읽어 주는 문장. 못 읽은 것이 있으면 '원문 미확인'을 꼭 말해요(내부 상태 낱말은 쓰지 않음)."""
    L = []
    for a in alert[:3]:
        s = f"{_day(a['d'])} {_say(a['base'])} 공시는 " + (f"{a['round']}차 기재정정이에요." if a["round"] else "정정된 공시예요.")
        if a["demand"]:
            s += " 금융감독원의 정정 요구나 명령 이력이 있어요."
        if a["items"]:
            more = a["items_total"] - min(3, len(a["items"]))
            s += f" 정정된 핵심 항목은 {', '.join(_say(i) for i in a['items'][:3])}{f' 등 {a['items_total']}개' if more > 0 else ''}입니다."
        if a["unread"]:
            s += f" {', '.join(re.sub(r'[(].*', '', u) for u in a['unread'])}{'은' if _final(re.sub(r'[(].*', '', a['unread'][-1])) else '는'} 원문 미확인이라, 알림문과 각주를 따로 확인해야 해요."
        L.append(s)
    if out and out["n"]:
        L.append(f"조회 기간 밖에도 정정 공시가 {out['n']}건 있어요. 별도로 확인이 필요해요.")
    return L


def _final(w):
    c = w.strip()[-1:]
    return bool(c and "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28)


# ---------------------------------------------------------------- 원문 읽기
RED = re.compile(r"color\s*:\s*(#?ff0000|#f00\b|red\b|#ff1418|rgb\(\s*255\s*,\s*0\s*,\s*0\s*\))", re.I)
BOLD = re.compile(r"font-weight\s*:\s*(bold|[6-9]00)", re.I)


def _cell_text(c):
    c = re.sub(r"(?i)<br\s*/?>", " / ", c)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", c)).replace("\u00a0", " ")
    t = re.sub(r"\s+", " ", t).strip(" /")
    return re.sub(r"(\d)\s+(년|월|일)", r"\1\2", t)


def _rows(table_html):
    out = []
    for tr in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", table_html):
        cells = re.findall(r"(?is)<t[dh]([^>]*)>(.*?)</t[dh]>", tr)
        out.append([(_cell_text(c), a + " " + c[:400]) for a, c in cells])
    return out


def _tables(h):
    return re.findall(r"(?is)<table[^>]*>.*?</table>", h)


COLOR_WORD = re.compile(r"굵은\s*(빨간|붉은|파란|초록|녹|보라|주황|남|검정|갈)\S*색")


def parse_amend(h):
    """DART '정정신고(보고)' 쪽 원문 HTML → 읽은 값. 못 읽은 칸은 넣지 않아요."""
    out = {"parsed": False}
    if not h or "정정" not in h:
        return out
    body = h[h.upper().find("<BODY"):] if "<BODY" in h.upper() else h
    flat = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", body)))
    m = re.search(r"최초\s*제출일\s*:?\s*(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", flat)
    if m:
        out["original_date"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    hist, changes = [], []
    for tb in _tables(body):
        R = _rows(tb)
        if not R:
            continue
        head = " ".join(c[0] for c in R[0]).replace(" ", "")
        if "제출일자" in head and "문서명" in head:
            for r in R[1:]:
                if len(r) < 2:
                    continue
                dm = re.search(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", r[0][0])
                note = re.sub(r'"\s+|\s+"', '"', r[2][0]) if len(r) > 2 else ""
                cm = COLOR_WORD.search(note)
                hist.append({"d": f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}" if dm else r[0][0],
                             "doc": r[1][0], "note": note[:120], "color": cm.group(0) if cm else None,
                             "demand": bool(re.search(r"정정\s*제출\s*요구|정정요구|정정\s*명령", note))})
        elif "정정전" in head and "정정후" in head:
            hc = [c[0].replace(" ", "") for c in R[0]]
            ix = lambda k: next((i for i, v in enumerate(hc) if k in v), None)  # noqa: E731
            i_item, i_dem, i_why, i_bf, i_af = ix("항목"), ix("정정요구"), ix("정정사유"), ix("정정전"), ix("정정후")
            sect = ""
            for r in R[1:]:
                if len(r) == 1:  # 구역 제목 줄 또는 안내문(※)
                    if not r[0][0].startswith("※"):
                        sect = r[0][0][:80]
                    continue
                g = lambda i: r[i][0] if i is not None and i < len(r) else ""  # noqa: E731
                af_raw = r[i_af][1] if i_af is not None and i_af < len(r) else ""
                changes.append({"section": sect, "item": g(i_item)[:160], "demand": g(i_dem) or None, "why": g(i_why)[:80],
                                "before": g(i_bf)[:200], "after": g(i_af)[:200],
                                "after_red": bool(RED.search(af_raw) and BOLD.search(af_raw))})
    if hist:
        out["history"] = hist
        amends = [x for x in hist if "정정" in x["doc"]]
        out["round"] = len([x for x in amends if "기재정정" in x["doc"]]) or len(amends)
        if amends:
            out["round_color"] = amends[-1].get("color")
        out["demand_in_history"] = any(x["demand"] for x in hist)
    if changes:
        out["changes"] = changes
    # 굵은 빨간색: 이번 차수 표시 색(연혁 표 마지막 정정 줄)이 빨강이거나, 정정사항 표 '정정 후' 칸이 굵은 빨강 글씨.
    # 연혁 표에 앞 차수의 '굵은 빨간색'이 적혀 있는 것만으로는 켜지 않아요(다음 차수 정정에서 잘못 켜지지 않게).
    rc = out.get("round_color") or ""
    red_after = any(c.get("after_red") for c in changes)
    red_style = bool(re.search(r"(?is)style\s*=\s*['\"][^'\"]*(?:font-weight\s*:\s*bold[^'\"]*color\s*:\s*(?:#ff0000|#ff1418|red)|color\s*:\s*(?:#ff0000|#ff1418|red)[^'\"]*font-weight\s*:\s*bold)", body))
    if hist or changes:
        out["red_bold"] = bool(re.search(r"빨간|붉은", rc) or red_after or (not rc and red_style))
        out["parsed"] = True
    for piece in re.split(r"※", flat):
        if re.search(r"핵심\s*투자\s*위험", piece):
            m2 = re.match(r".*?다\.", piece.strip())
            out["core_risk_note"] = (m2.group(0) if m2 else piece.strip())[:200]
            break
    return out
