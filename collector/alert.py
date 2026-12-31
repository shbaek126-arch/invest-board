"""🔔 급한 공시 텔레그램 알림 (2026-12-22 사용자 요청) — 무료, AI 없음

watch.yml 이 1시간마다 감시 종목을 모은 바로 뒤에 돌아요. 그래서 공시가 나온 뒤 길면 1시간 남짓 걸려요.
  python collector/alert.py          새로 나온 것만 보내고 docs/alerts.json 에 보낸 기록
  python collector/alert.py --dry    보내지 않고 글만 출력

보내는 것(관리자 감시 종목만): 중요 공시(watch.py 의 key), 고위험 정정, 하루 급등락, 내일 일정(한국 저녁 6시 뒤 한 번).
내패턴_챠트(mypattern.py): 관리자 감시 종목의 1차·2차·해제. 같은 신호는 한 번만 보내요.
보드 종목 늘리기(grow.py): 기준을 넘어 멈춘 주에 한 번.
시장 지표: 보이토스가 추적하는 선을 넘거나 되돌아온 것(gaugewatch.py 의 log).
비밀값: 저장소 Secrets 의 TG_TOKEN(봇 열쇠)·TG_CHAT(받는 사람 번호). 없으면 조용히 끝나요. 로그·파일에 적지 않아요.
글에는 공개 자료만 넣어요. 보유 수량·평단·보유 여부는 읽지도 적지도 않고, 사라·팔아라도 쓰지 않아요.
"""
import html
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import mypattern
from trigger import krx_of
from fredcache import relay_base

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "docs"
OUT = D / "alerts.json"
KST = timezone(timedelta(hours=9))
VN = timezone(timedelta(hours=7))
BOARD = relay_base() + "/"   # 보드 주소는 docs/config.json 한 곳에만 적어요 (2026-12-24 주소 변경)
FRESH_DAYS = 3   # 이보다 오래된 공시는 새로 보여도 알리지 않음(종목을 새로 넣었을 때 쏟아지지 않게)
MAX_SEND = 12
KEEP = 600


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def e(t):
    return html.escape(str(t or ""), quote=True)


def pattern(j, watch, now, was=(), krx=None):
    """📈 내패턴_챠트 알림. 1차에는 '매수 검토해 볼 만함'을 적지 않고, 해제는 앞서 1차나 2차를 보낸 신호만 알려요"""
    if not j or not j.get("updated") or (now - datetime.fromisoformat(j["updated"])).total_seconds() / 3600 > j.get("max_age_hours", 96):
        return []
    R, out = load(D / "data" / "chart_pattern_rules.json"), []
    mine = {f"{it['type']}:{it['id'].split('.')[0]}" for it in watch.get("items") or [] if it.get("status") == "current" and (it.get("cfg") or {}).get("adm")}
    for k, r, s in mypattern.alerts(j, now.astimezone(KST), FRESH_DAYS, mine):
        nm, L = e(r["name"]), R["stages"][s]
        if s == "invalidated":
            if not any(k.replace(":invalidated:", f":{q}:") in was for q in mypattern.LIVE):
                continue
            t = f"<b>📈 내패턴 해제 · {nm}</b>\n{e(R['invalidation_reasons'][r['invalidation_reason']])} {e(r.get('invalidation_note'))}{''.join(' ' + e(R['invalidation_reasons'][q]) for q in r.get('secondary_reasons') or [])}\n{e(r['ended_at'])} 종가 기준"
        elif s == mypattern.LIVE[0]:
            t = f"<b>📈 내패턴 1차 알람 · {nm}</b>\n{e(L['label'])}\n{e(L['what'])}\n{e(r['stage1_triggered_at'])} 종가 기준"
        else:
            if r.get("hold") or krx_of(krx or {}, r["code"], now):      # 거래소 조치가 걸린 종목은 검토 알림을 보내지 않아요
                continue
            t = f"<b>📈 내패턴 2차 알람 · {nm}</b>\n{e(L['label'])}\n{e(R['review_label'])}: {e(R['review_note'])}\n1차 {e(r['stage1_triggered_at'])}, 2차 {e(r['stage2_triggered_at'])} 종가 기준"
        out.append((k, t))
    return out


def grow(j):
    """🌱 보드 종목 늘리기가 기준을 넘어 멈춘 주에 한 번 (2026-12-31)"""
    x = (j.get("log") or [{}])[-1]
    return [(f"grow:{x['week']}", "<b>🌱 보드 종목 늘리기를 멈췄어요</b>\n" + "\n".join(f"· {e(w)}" for w in x["stop"]) + "\n이미 있는 종목은 그대로예요. 다음 일요일에 다시 재서 풀렸으면 이어 가요.")] if x.get("stop") else []


def events(watch, agenda, now, gauge=None):
    """[(열쇠, 글)] — 열쇠가 같으면 한 번만 보냄"""
    out = []
    lo = (now - timedelta(days=FRESH_DAYS)).date().isoformat()
    for it in watch.get("items") or []:
        if it.get("status") != "current" or not (it.get("cfg") or {}).get("adm"):
            continue
        nm = it["name"].split(" (")[0]
        for x in it.get("disc") or []:
            if x["d"] < lo:
                continue
            high = (x.get("am") or {}).get("grade") in ("high", "고위험 정정")
            if not (x.get("key") or high):
                continue
            tag = "⚠ 고위험 정정" if high else "📄 중요 공시"
            out.append((f"disc:{x['u']}", f"<b>{tag} · {e(nm)}</b>\n{e(x['t'])}\n{e(x['d'])} · <a href=\"{e(x['u'])}\">공시 원문</a>"))
        for m in it.get("moves") or []:
            if m["d"] != it.get("date") or m["d"] < lo:
                continue
            why = [w for w in m.get("why") or [] if not w.startswith("거래량")][:2]
            out.append((f"move:{it['id']}:{m['d']}:{'up' if m['r'] > 0 else 'down'}",
                        f"<b>{'📈' if m['r'] > 0 else '📉'} 하루 큰 변동 · {e(nm)}</b>\n{m['r']:+.1f}% ({e(m['d'])}, 모은 시각 기준)\n" + (e(" / ".join(why)) if why else "원인 미확인(공시·거래소 공지 대조 전)")))
    for x in (gauge or {}).get("log") or []:
        if x["t"][:10] >= lo:
            out.append((f"gauge:{x['key']}:{x['t']}", f"<b>📡 {'선을 넘었어요' if x['to'] == '넘음' else '선 안쪽으로 돌아왔어요'} · {e(x['name'])}</b>\n{e(x['d'])} 값 {e(x['now'])}\n{'부담' if x['kind'] == 'bad' else '과열'}으로 보는 선: {e(x['line_txt'])}\n이유는 보이토스가 확인해 비서 노트에 적어요."))
    if now.astimezone(KST).hour >= 18:
        tm = (now.astimezone(KST).date() + timedelta(days=1)).isoformat()
        mine = {it["id"] for it in watch.get("items") or [] if it.get("status") == "current" and (it.get("cfg") or {}).get("adm")} | {"market"}
        L = [x for x in agenda.get("items") or [] if x["d"] == tm and x.get("prec") != "month" and x["id"] in mine]
        if L:
            out.append((f"agenda:{tm}", f"<b>📅 내일 일정 ({tm})</b>\n" + "\n".join(f"· {e(x['name'])}: {e(x['t'])}{' (예상)' if x['guess'] else ''}" for x in L)))
    return out


def send(tok, chat, text, quiet):
    """성공하면 True. 오류 글에는 봇 열쇠가 든 주소가 섞일 수 있어 그대로 출력하지 않아요"""
    try:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=20,
                          json={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True, "disable_notification": quiet})
        if r.status_code != 200:
            print("텔레그램 응답", r.status_code, file=sys.stderr)
        return r.status_code == 200
    except requests.RequestException as x:
        print("텔레그램 연결 실패", type(x).__name__, file=sys.stderr)
        return False


def main():
    now = datetime.now(timezone.utc)
    ev = events(load(D / "watch.json"), load(D / "agenda.json"), now, load(D / "indicators.json").get("watch"))
    ev += pattern(load(D / "my_pattern.json"), load(D / "watch.json"), now, {x["k"] for x in load(OUT).get("sent") or []}, load(D / "krx.json"))
    ev += grow(load(D / "grow.json"))
    if "--dry" in sys.argv:
        for k, t in ev:
            print(k, "\n" + t + "\n")
        return 0
    tok, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_CHAT")
    if not tok or not chat:
        print("텔레그램 열쇠가 없어 알림을 건너뛰어요")
        return 0
    log = load(OUT)
    seen = {x["k"] for x in log.get("sent") or []}
    sent = list(log.get("sent") or [])
    quiet = not 7 <= now.astimezone(VN).hour < 23  # 베트남 밤에는 소리 없이
    if not log:  # 처음 켠 날: 이미 나온 것은 보낸 셈 치고 시작 인사만
        if not send(tok, chat, f"🔔 <b>인베스트 보드 알림을 시작해요</b>\n감시 종목의 중요 공시, 고위험 정정, 하루 큰 변동, 내일 일정을 1시간마다 확인해서 새로 나온 것만 보내요.\n<a href=\"{BOARD}\">보드 열기</a>", False):
            return 1
        sent = [{"k": k, "at": now.isoformat(timespec="seconds"), "first": True} for k, _ in ev]
    else:
        n = 0
        for k, t in ev:
            if k in seen or n >= MAX_SEND:
                continue
            if send(tok, chat, t, quiet):  # 실패한 것은 기록하지 않아 다음 실행 때 다시 보냄
                sent.append({"k": k, "at": now.isoformat(timespec="seconds")})
                n += 1
        print("알림", n, "건")
    OUT.write_text(json.dumps({"updated": now.isoformat(timespec="seconds"), "sent": sent[-KEEP:]}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
