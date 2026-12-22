"""🛡️ 가상자산 가드레일 관측 수집기 → docs/crypto_obs.json (2026-12-22 사용자 요청)

가드레일 v2 판정(src/lib/cryptoBoardV2.js)에 들어갈 XRP·SOL·XLM 관측값을 모아요. AI 와 비밀 열쇠를 쓰지 않아요.
워커가 이 파일을 읽어 D1(CRYPTO_DB)에 쌓아요(relay/worker.js cbSync). 그래서 수집기에는 로그인 정보가 필요 없어요.

연결 순서(사용자 지정)
  1 공식 발행사·재단 자료: XRP 원장(발행 총량·에스크로), 솔라나 RPC(getSupply), 스텔라 재단 공급량 API
  2 규제기관·거래소 공지: 미국 연방관보(결제용 스테이블코인 최종 규칙), 업비트 유의 종목 표시
  3 현물 집계: CoinGecko(가격·시가총액), DefiLlama(그 체인 위 스테이블코인)

계산식(보드가 정한 정의라 화면·문서에 식을 함께 적어요)
  net_supply_pressure_delta_pct = 앞 30일 유통량 증가율(%) − 최근 30일 유통량 증가율(%). 양수면 새로 풀리는 속도가 줄어든 것.
  coupling_gap_pp = 토큰 시가총액 30일 변화율(%) − 그 체인 스테이블코인 30일 변화율(%). 음수면 쓰임이 느는 만큼 값이 따라오지 못한 것.
  regulatory_coupling_risk = 점수를 매길 공식 기준이 없어 만들지 않아요(PENDING_SOURCE). 셋이 다 있어야 판정하는 규칙이라, 그때까지 코인별 판정은 '근거 지표 없음'으로 남아요.

못 받은 값은 지난 값으로 메우지 않고 빼요(errors 에 이유). 시세는 추정하지 않아요.
  python collector/cryptoobs.py [--force]
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from crypto import CG, get  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "crypto_obs.json"
UTC = timezone.utc
ASSETS = {"XRP": {"cg": "ripple", "chain": "XRPL", "upbit": "KRW-XRP"}, "SOL": {"cg": "solana", "chain": "Solana", "upbit": "KRW-SOL"}, "XLM": {"cg": "stellar", "chain": "Stellar", "upbit": "KRW-XLM"}}
ON, AG = "primary_filing_onchain", "aggregator_api"
STAGES = (("공식 발행사·재단 자료", ON), ("규제기관·거래소 공지", ON), ("현물 집계", AG))
RISK = {"metric_key": "regulatory_coupling_risk", "status": "PENDING_SOURCE", "resolved": False, "value": None, "source_url": None,
        "why": "0~100 점수를 매길 공식 기준이 없어 값을 만들지 않음. 기준이 정해지면 연결"}
FORMULA = {"net_supply_pressure_delta_pct": "앞 30일 유통량 증가율 − 최근 30일 유통량 증가율(양수 = 새로 풀리는 속도가 줄어듦)",
           "coupling_gap_pp": "토큰 시가총액 30일 변화율 − 그 체인 스테이블코인 30일 변화율(음수 = 쓰임보다 값이 뒤처짐)",
           "circulating_ratio": "유통량 ÷ 전체 발행량(XRP 는 리플 에스크로에 묶인 양을 뺀 값)"}
EVERY_H = 3   # 이보다 자주 받지 않아요(무료 한도)
MAX_AGE = {"on": 26, "notice": 26, "spot": 6, "daily": 50}  # 하루 단위 자료는 날짜 0시(UTC) 기준이라 이틀 남짓


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def ob(asset, layer, key, value, unit, t, max_age, tier, url, stage, note=None):
    """MetricObservationV2 한 줄 + 화면용 stage·note(워커가 저장할 때는 아홉 칸만 씀)."""
    return {"asset": asset, "layer": layer, "metric_key": key, "value": value, "unit": unit, "as_of_timestamp": iso(t), "max_age_hours": max_age,
            "source_tier": tier, "source_url": url, "stage": stage, **({"note": note} if note else {})}


def at(series, t, tol_h=36):
    """[(시각, 값)] 에서 t 에 가장 가까운 값. tol_h 시간 안에 없으면 None(보간하지 않음)."""
    if not series:
        return None
    x = min(series, key=lambda r: abs((r[0] - t).total_seconds()))
    return x if abs((x[0] - t).total_seconds()) <= tol_h * 3600 and x[1] else None


def growth(series, end, days=30):
    a, b = at(series, end - timedelta(days=days)), at(series, end)
    return None if not a or not b else (b[1] / a[1] - 1) * 100


def supply_delta(series):
    """유통량 [(시각, 개수)] → (값, 기준 시각). 60일치가 없으면 None."""
    if not series:
        return None
    end = series[-1][0]
    late, early = growth(series, end), growth(series, end - timedelta(days=30))
    return None if late is None or early is None else (round(early - late, 3), end)


def gap(mcap, stable):
    """시가총액·스테이블코인 [(시각, 값)] → (차이 %p, 시총 변화, 스테이블 변화, 기준 시각)."""
    if not mcap or not stable:
        return None
    end = min(mcap[-1][0], stable[-1][0])
    m, s = growth(mcap, end), growth(stable, end)
    return None if m is None or s is None else (round(m - s, 2), round(m, 2), round(s, 2), end)


# ---------------------------------------------------------------- 받기
def rpc(url, body):
    import requests  # noqa: PLC0415
    r = requests.post(url, json=body, timeout=(10, 60))
    r.raise_for_status()
    return r.json()


def xrp_supply(now):
    last = None
    for u in ("https://s1.ripple.com:51234/", "https://xrplcluster.com/", "https://s2.ripple.com:51234/"):
        try:
            total = int(rpc(u, {"method": "ledger", "params": [{"ledger_index": "validated"}]})["result"]["ledger"]["total_coins"]) / 1e6
            break
        except Exception as e:  # noqa: BLE001
            last = e
    else:
        raise last
    X = json.loads((ROOT / "docs" / "xrp.json").read_text(encoding="utf-8"))
    D = X.get("days") or (X.get("chain") or {}).get("days") or {}
    d = max((k for k, v in D.items() if (v or {}).get("escrow")), default=None)
    if not d or (now.date() - datetime.fromisoformat(d).date()).days > 1:
        raise RuntimeError("에스크로 물량이 하루 넘게 오래됨")
    return total, total - D[d]["escrow"], "https://xrpl.org/docs/references/http-websocket-apis/public-api-methods/ledger-methods/ledger", {"escrow": D[d]["escrow"], "escrow_date": d}


def sol_supply(now):
    v = rpc("https://api.mainnet-beta.solana.com", {"jsonrpc": "2.0", "id": 1, "method": "getSupply", "params": [{"excludeNonCirculatingAccountsList": True}]})["result"]["value"]
    return v["total"] / 1e9, v["circulating"] / 1e9, "https://solana.com/docs/rpc/http/getsupply", {}


def xlm_supply(now):
    u = "https://dashboard.stellar.org/api/v2/lumens"
    j = get(u).json()
    return float(j["totalSupply"]), float(j["circulatingSupply"]), u, {}


def fed_register():
    """'payment stablecoin' 이 나오는 연방관보 최종 규칙 중 가장 최근 것."""
    q = "https://www.federalregister.gov/api/v1/documents.json?per_page=5&order=newest&conditions%5Bterm%5D=%22payment+stablecoin%22&conditions%5Btype%5D%5B%5D=RULE&fields%5B%5D=title&fields%5B%5D=publication_date&fields%5B%5D=html_url"
    return get(q).json()["results"][0]


def upbit_marks():
    return {x["market"]: x for x in get("https://api.upbit.com/v1/market/all?isDetails=true").json()}


def cg_chart(cid):
    j = get(f"{CG}/coins/{cid}/market_chart?vs_currency=usd&days=90&interval=daily").json()
    t = lambda x: datetime.fromtimestamp(x / 1000, UTC)  # noqa: E731
    return [(t(a), p) for a, p in j["prices"]], [(t(a), m) for a, m in j["market_caps"] if m]


def llama(chain):
    L = get(f"https://stablecoins.llama.fi/stablecoincharts/{chain}").json()
    return [(datetime.fromtimestamp(int(r["date"]), UTC), (r.get("totalCirculatingUSD") or {}).get("peggedUSD")) for r in L if (r.get("totalCirculatingUSD") or {}).get("peggedUSD")]


# ---------------------------------------------------------------- 묶기
def collect(now, hist):
    O, err = [], {}

    def take(name, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001  주소가 섞이지 않게 종류만
            err[name] = str(e)[:60] if type(e) is RuntimeError else f"수집 오류({type(e).__name__})"
            print("✗", name, type(e).__name__, str(e)[:120], flush=True)
            return None

    for a, fn in (("XRP", xrp_supply), ("SOL", sol_supply), ("XLM", xlm_supply)):
        r = take(f"{a} 공식 공급량", lambda fn=fn: fn(now))
        if not r:
            continue
        total, circ, url, extra = r
        if not 0 < circ <= total:
            err[f"{a} 공식 공급량"] = "유통량이 전체 발행량보다 커서 쓰지 않음"
            continue
        hist.setdefault(a, {})[now.strftime("%Y-%m-%d")] = {"total": round(total), "circ": round(circ), **extra}
        O.append(ob(a, "entity_governance", "circulating_ratio", round(circ / total, 6), "ratio", now, MAX_AGE["on"], ON, url, 1))
        S = [(datetime.fromisoformat(d).replace(tzinfo=UTC), v["circ"]) for d, v in sorted(hist[a].items())]
        d = supply_delta(S)
        if d:  # 공식 자료가 60일 쌓이면 그때부터
            O.append(ob(a, "value_capture", "net_supply_pressure_delta_pct", d[0], "pct", now, MAX_AGE["on"], ON, url, 1, FORMULA["net_supply_pressure_delta_pct"]))

    fr = take("연방관보", fed_register)
    if fr:
        days = (now.date() - datetime.fromisoformat(fr["publication_date"]).date()).days
        O += [ob(a, "legislation", "stablecoin_final_rule_age_days", days, "days", now, MAX_AGE["notice"], ON, fr["html_url"], 2, f"{fr['publication_date']} {fr['title'][:140]}") for a in ASSETS]
    up = take("업비트 유의 표시", upbit_marks)
    for a, c in ASSETS.items():
        m = (up or {}).get(c["upbit"])
        if up and not m:
            err[f"{a} 업비트"] = "원화 시장 목록에 없음"
        elif m:
            ev = m.get("market_event") or {}
            O.append(ob(a, "legislation", "upbit_warning_flag", 1 if ev.get("warning") or m.get("market_warning") == "CAUTION" else 0, "ratio", now, MAX_AGE["notice"], ON, "https://api.upbit.com/v1/market/all?isDetails=true", 2, "1 = 업비트가 유의 종목으로 표시"))
        px = take(f"{a} 시세", lambda c=c: cg_chart(c["cg"]))
        st = take(f"{a} 체인 스테이블코인", lambda c=c: llama(c["chain"]))
        cu, lu = f"https://www.coingecko.com/en/coins/{c['cg']}", f"https://stablecoins.llama.fi/stablecoincharts/{c['chain']}"
        if px:
            P, M = px
            O.append(ob(a, "macro_flows", "price_usd", round(P[-1][1], 6), "usd", P[-1][0], MAX_AGE["spot"], AG, cu, 3))
            O.append(ob(a, "macro_flows", "market_cap_usd", round(M[-1][1]), "usd", M[-1][0], MAX_AGE["spot"], AG, cu, 3))
            pm = dict(P)
            d = supply_delta([(t, m / pm[t]) for t, m in M if pm.get(t)])
            if d:
                O.append(ob(a, "value_capture", "net_supply_pressure_delta_pct", d[0], "pct", d[1], MAX_AGE["daily"], AG, cu, 3, FORMULA["net_supply_pressure_delta_pct"] + " · 유통량 = 시가총액 ÷ 가격"))
        if st:
            O.append(ob(a, "macro_flows", "chain_stablecoin_usd", round(st[-1][1]), "usd", st[-1][0], MAX_AGE["daily"], AG, lu, 3))
        g = gap(px[1], st) if px and st else None
        if g:
            O.append(ob(a, "value_capture", "coupling_gap_pp", g[0], "pct", g[3], MAX_AGE["daily"], AG, lu, 3, f"시가총액 {g[1]:+}% − 스테이블코인 {g[2]:+}% (30일)"))
    return O, err


def status(D):
    """전수표·점검 묶음 맨 위에 보이는 연결 상태."""
    O = (D or {}).get("observations") or []
    pipe = []
    for i, (n, t) in enumerate(STAGES, 1):
        k = [o for o in O if o["stage"] == i]
        pipe.append({"order": i, "name": n, "source_tier": t, "status": "연결" if k else "PENDING_SOURCE", "resolved": bool(k), "n": len(k), "source_url": k[0]["source_url"] if k else None})
    return {"collector": "연결" if O else "미연결", "n": len(O), "d1": "가드레일 화면에서 확인", "pending": [RISK["metric_key"]], "pipeline": pipe,
            "note": "코인별 판정에는 세 값이 모두 있어야 하는데, '규제 연동 위험'은 점수를 매길 공식 기준이 없어 비워 뒀어요. 그래서 코인별 판정은 아직 나오지 않아요.",
            "as_of_timestamp": (D or {}).get("as_of_timestamp"), "max_age_hours": 26, "source_tier": "board_summary",
            "source_url": "https://raw.githubusercontent.com/shbaek126-arch/invest-board/data/docs/crypto_obs.json", "resolved": False}


def load():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main():
    now = datetime.now(UTC)
    old = load()
    if "--force" not in sys.argv and old.get("updated") and not old.get("errors") and now - datetime.fromisoformat(old["updated"]) < timedelta(hours=EVERY_H):
        print("가드레일 관측: 아직 새로 받을 때가 아님")
        return 0
    hist = old.get("hist") or {}
    O, err = collect(now, hist)
    if not O:
        print("관측값을 하나도 못 받아 지난 파일을 그대로 둠(시각도 그대로라 늦음으로 보임)")
        return 0
    D = {"updated": now.isoformat(timespec="seconds"), "as_of_timestamp": iso(now), "max_age_hours": 26, "source_tier": "mixed", "source_url": "https://github.com/shbaek126-arch/invest-board/blob/main/collector/cryptoobs.py",
         "formula": FORMULA, "observations": O, "pending": [{**RISK, "asset": a} for a in ASSETS], "errors": err,
         "hist": {a: dict(sorted(h.items())[-400:]) for a, h in hist.items()}}
    OUT.write_text(json.dumps(D, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("가드레일 관측", len(O), "건, 못 받은 것", err or "없음")
    return 0


if __name__ == "__main__":
    sys.exit(main())
