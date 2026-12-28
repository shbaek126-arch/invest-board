"""국내주식 테마 -> docs/themes.json

네이버 증권 테마(약 260개)를 큰 분야(반도체, 2차전지 등)로 묶고, 테마마다 종목·시세를 모은다.
- 장중(평일 08:50~16:00 KST)에는 실행마다, 그 밖에는 3시간마다 새로 받는다.
"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import krclose

OUT = Path(__file__).resolve().parent.parent / "docs" / "themes.json"
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/"}
API = "https://m.stock.naver.com/api/stocks/theme"
KST = timezone(timedelta(hours=9))

# (분야, 설명, 테마 이름 정규식) — 위에서부터 먼저 맞는 분야로 들어간다
GROUPS = [
    ("신규상장·스팩", "새로 상장한 회사와 기업인수목적회사", r"신규상장|기업인수목적"),
    ("2차전지·전기차", "배터리 소재·장비, 전기차와 충전", r"2차전지|리튬|니켈|폐배터리|전기차|리비안|나트륨|LFP|전고체|탄소나노튜브|그래핀|무선충전|페라이트"),
    ("반도체", "메모리·HBM·장비·소재·기판", r"반도체|HBM|CXL|소캠|SOCAMM|유리 기판|MLCC|PCB|FC-BGA|S7|퓨리오사|日 수출 규제|LED장비"),
    ("AI·소프트웨어", "인공지능, 클라우드, 데이터센터, 가상현실", r"AI|인공지능|챗봇|챗GPT|클라우드|데이터센터|냉각시스템|SI\(|NI\(|음성인식|딥페이크|메타버스|가상현실|증강현실|재택근무|양자"),
    ("로봇·자동화", "산업용·휴머노이드 로봇, 스마트공장", r"로봇|휴머노이드|스마트팩토리|공작기계|3D 프린터"),
    ("자동차·모빌리티", "완성차·부품, 자율주행, 도심항공", r"자율주행|스마트카|자동차|타이어|UAM|렌터카|요소수|자전거"),
    ("전력·원전·에너지", "원전, 전력망, 태양광·풍력·수소, 가스·정유", r"원자력|전력|전선|스마트그리드|ESS|태양광|풍력|수소|연료전지|SOFC|핵융합|셰일|LNG|LPG|도시가스|정유|주유소|윤활유|가스관|자원개발|온실가스|탄소|초전도체"),
    ("우주·방산·조선", "우주항공, 방위산업, 조선·해운, 철도", r"우주|스페이스X|항공기부품|방위산업|전쟁|조선|드론|전후 재건|피팅|밸브|해운|철도|해저터널"),
    ("바이오·헬스케어", "신약, 진단, 의료기기, 미용·건강", r"항암|유전자|마이크로바이옴|오가노이드|제대혈|치아|임플란트|의료|코로나|백신|진단|비만|탈모|바이오시밀러|모더나|화이자|mRNA|치매|보톡스|제약|원격진료|건강기능|고령화|노인|마스크|마이코플라스마|미용기기|폐렴"),
    ("금융·핀테크·코인", "은행·증권·보험, 결제, 가상자산, 밸류업", r"핀테크|지역화폐|스테이블코인|블록체인|NFT|STO|가상화폐|비트코인|두나무|토스|카카오뱅크|인터넷은행|전자결제|페이|화폐|금융자동화|마이데이터|은행|증권|보험|창투사|지주사|밸류업|리츠|REITs|부동산 보유|환율"),
    ("통신·IT기기", "통신·5G, 스마트폰 부품, 디스플레이, 보안", r"바이오인식|통신|광케이블|5G|유심|USIM|스마트폰|아이폰|갤럭시|폴더블|카메라모듈|OLED|LED|디스플레이|키오스크|CCTV|보안주|전자파|스마트홈|IT 대표주|인터넷 대표주|모바일솔루션"),
    ("소재·건설·산업재", "철강·금속·화학, 건설·건자재, 남북경협", r"철강|금속|귀금속|희토류|강관|석유화학|화학섬유|페인트|제지|골판지|플라스틱|시멘트|레미콘|아스콘|건설|모듈러|리모델링|인테리어|남북경협|DMZ|수자원|폐기물|조림|종합상사|재개발"),
    ("게임·콘텐츠·레저", "게임, 엔터·미디어, 여행·카지노", r"게임|웹툰|엔터|음원|영화|영상콘텐츠|미디어|광고|SNS|모바일콘텐츠|카지노|호텔|리조트|여행|항공|테마파크|야놀자|스포츠|캐릭터|골프|엔젤산업"),
    ("소비·유통·농식품", "유통·쇼핑, 음식료, 농축수산, 계절·생활", r".*"),
]


def get(url):
    r = requests.get(url, headers=H, timeout=20)
    r.raise_for_status()
    return r.json()


def num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def theme_list():
    out, page = [], 1
    while page < 10:
        gs = get(f"{API}?page={page}&pageSize=100").get("groups") or []
        out += gs
        if len(gs) < 100:
            break
        page += 1
    return out


def theme_stocks(no):
    try:
        return get(f"{API}/{no}?page=1&pageSize=100").get("stocks") or []
    except Exception as e:
        print("테마 종목 실패", no, e)
        return None


# 정규식 순서만으로 애매한 테마는 직접 정한다
FIXED = [(r"백신|방역", "바이오·헬스케어"), (r"로봇", "로봇·자동화"), (r"모바일게임", "게임·콘텐츠·레저"), (r"스페이스X", "우주·방산·조선")]


def group_of(name):
    for rx, g in FIXED:
        if re.search(rx, name, re.I):
            return g
    for g, _, rx in GROUPS:
        if re.search(rx, name, re.I):
            return g
    return GROUPS[-1][0]


def add_board(themes, stocks):
    """보이토스가 더한 테마(docs/flow_ai.json 의 themes, 2026-12-28 사용자 요청). 네이버에 시세가 있는 종목이 넷 이상일 때만 넣어요."""
    try:
        mine = json.loads((OUT.parent / "flow_ai.json").read_text(encoding="utf-8")).get("themes") or []
    except Exception as e:  # noqa: BLE001 - 이 파일이 없어도 네이버 테마는 그대로 보여요
        print("보드 테마를 못 읽음", e)
        return 0
    n = 0
    for t in mine:
        codes = [c for c in t["codes"] if c in stocks]
        v = [stocks[c][2] for c in codes if stocks[c][2] is not None]
        if len(codes) < 4 or not v:
            print("보드 테마 건너뜀(시세 있는 종목이 넷보다 적음)", t["name"])
            continue
        themes.setdefault(t["group"], []).append({
            "no": t["no"], "name": t["name"], "chg": round(sum(v) / len(v), 2), "rise": sum(x > 0 for x in v), "fall": sum(x < 0 for x in v),
            "flat": sum(x == 0 for x in v), "codes": codes, "by": "board", "why": t["why"], "out": t.get("out", ""), "notes": {c: t["notes"][c] for c in codes}})
        n += 1
    return n


def market_open(now):
    if now.weekday() >= 5:
        return False
    t = now.hour * 100 + now.minute
    return 850 <= t <= 1600


def main():
    now = datetime.now(KST)
    force = "--force" in sys.argv
    old = None
    try:
        old = json.loads(OUT.read_text(encoding="utf-8"))
        age = now - datetime.fromisoformat(old["updated"])
        if not force and not market_open(now) and age < timedelta(hours=3):
            print("장이 닫혀 있고 3시간이 안 지나서 건너뜁니다")
            return
    except Exception:
        pass

    lst = theme_list()
    print("테마", len(lst))
    with ThreadPoolExecutor(6) as ex:
        details = list(ex.map(theme_stocks, [t["no"] for t in lst]))
    shut, shut_day = krclose.load(now)
    old_codes = {t["no"]: t["codes"] for g in (old or {}).get("groups", []) for t in g["themes"]}
    old_stocks = (old or {}).get("stocks", {})

    stocks, themes, seen = {}, {}, {}
    for t, ss in zip(lst, details):
        name = t["name"].strip()
        if ss is None:
            codes = old_codes.get(t["no"], [])
            for c in codes:
                if c in old_stocks:
                    stocks.setdefault(c, old_stocks[c])
        else:
            codes = []
            for s in ss:
                c = s.get("itemCode")
                if not c:
                    continue
                codes.append(c)
                chg = num(s.get("fluctuationsRatio"))
                code = (s.get("compareToPreviousPrice") or {}).get("code")
                if chg is not None and code in ("4", "5") and chg > 0:
                    chg = -chg
                px = num(s.get("closePriceRaw"))
                if c in shut:
                    px, chg = shut[c]
                stocks[c] = [s.get("stockName"), px, chg,
                             round((num(s.get("accumulatedTradingValueRaw")) or 0) / 1e8),
                             round((num(s.get("marketValueRaw")) or 0) / 1e8),
                             "코스닥" if str(s.get("sosok")) == "1" else "코스피"]
        if name in seen:  # 같은 이름 테마는 하나로 합친다
            th = seen[name]
            th["codes"] += [c for c in codes if c not in th["codes"]]
            continue
        th = {"no": t["no"], "name": name, "chg": num(t.get("changeRate")), "rise": t.get("riseCount", 0),
              "fall": t.get("fallCount", 0), "flat": t.get("steadyCount", 0), "codes": codes}
        if shut:   # 네이버 테마 등락률에도 저녁 거래가 섞여서, 마감 값이 있으면 속한 종목으로 다시 센다
            v = [stocks[c][2] for c in codes if c in shut and stocks[c][2] is not None]
            if v:
                th.update(chg=round(sum(v) / len(v), 2), rise=sum(1 for x in v if x > 0), fall=sum(1 for x in v if x < 0), flat=sum(1 for x in v if x == 0))
        seen[name] = th
        themes.setdefault(group_of(name), []).append(th)

    print("보드가 더한 테마", add_board(themes, stocks))
    groups = []
    for g, desc, _ in GROUPS:
        ts = themes.get(g, [])
        if not ts:
            continue
        for th in ts:  # 테마 안 종목은 등락률 높은 순
            th["codes"].sort(key=lambda c: -(stocks.get(c, [None, None, -99])[2] or -99))
        ts.sort(key=lambda x: -(x["chg"] or 0))
        uniq = {c for th in ts for c in th["codes"]}
        chgs = [stocks[c][2] for c in uniq if c in stocks and stocks[c][2] is not None]
        groups.append({"name": g, "desc": desc, "themes": ts, "n": len(uniq),
                       "avg": round(sum(chgs) / len(chgs), 2) if chgs else None,
                       "up": sum(1 for x in chgs if x > 0), "down": sum(1 for x in chgs if x < 0)})

    out = {"updated": now.isoformat(timespec="seconds"), "open": market_open(now),
           "price_basis": "regular_close" if shut else krclose.phase(now), "price_asof": shut_day or None,
           "groups": groups, "stocks": stocks}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("저장", len(groups), "분야", sum(len(g["themes"]) for g in groups), "테마", len(stocks), "종목",
          round(OUT.stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
