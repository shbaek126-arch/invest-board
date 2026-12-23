"""XRP 추적 보완(2026-12-23) 회귀 테스트. 네트워크 없음.
- 조회 실패가 '물량이 빠져나감'으로 보이지 않는지, 못 받은 자료가 조용히 새 값처럼 보이지 않는지
- '트리플'·'리플리' 같은 딴 낱말 기사가 섞이지 않는지, 같은 소식이 여러 번 세어지지 않는지"""
import json
import pathlib
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import xrp as X  # noqa: E402
import xrpmore as M  # noqa: E402

fails = []


def check(name, cond, info=""):
    print(("ok  " if cond else "FAIL") + " " + name + ("" if cond else f" {info}"))
    if not cond:
        fails.append(name)


# 1) 기사 거르기
for t, want in [("포스코인터, 가스전 인수…트리플코어 박차", 0), ("트리플에스 소속사 법적 대응", 0), ("野 “리플리 증후군 의심”", 0), ("스키즈 리플레이 파트 2", 0), ("대학일자리플러스센터 운영", 0),
                ("How rates ripple through the market", 0), ("The AI Ripple Effect", 0), ("전북은행, 리플 손잡고 해외송금", 1), ("[시세] 리플(XRP) 3% 뛰었다", 1), ("Ripple wins bank deal", 1), ("리플랩스 에스크로", 1), ("엑스알피 ETF", 1)]:
    check("기사 " + t, bool(X.XRP_RX.search(t)) == bool(want))
check("전북은행은 한국 은행", X.classify("전북은행, 리플 페이먼츠 도입")[:2] == (["한국"], ["은행"]), X.classify("전북은행, 리플 페이먼츠 도입"))

# 2) 같은 소식 묶기
n = lambda i, t, h: {"id": i, "title": t, "time": f"2026-12-23T{h:02d}:00:00+00:00"}  # noqa: E731
L = M.group_news([n("c", "Bank of America Patent Names XRP Ledger in Claims", 5), n("a", "Bank of America Patent References XRP Ledger in Claims", 1), n("b", "XRP ETFs record $5 million net inflow today", 2), n("d", "XRP ETFs record $9 million net inflow today", 3)])
g = {x["id"]: x.get("g") for x in L}
check("같은 소식은 먼저 나온 기사로 묶음", g["c"] == "a" and g["a"] is None, g)
check("숫자가 다르면 다른 소식", g["b"] is None and g["d"] is None, g)

# 3) 원장 읽기
R = M.RIPPLE_EPOCH
ts = lambda s: int(datetime.fromisoformat(s).timestamp()) - R  # noqa: E731
OBJ = {"r1": [[{"Account": "r1", "Amount": "500000000000000", "FinishAfter": ts("2027-01-01T00:00:00+00:00")}, {"Account": "rX", "Amount": "7000000", "FinishAfter": 1}],
              [{"Account": "r1", "Amount": "500000000000000", "FinishAfter": ts("2027-01-01T00:00:00+00:00")}, {"Account": "r1", "Amount": {"currency": "RLU", "value": "5"}}]], "r2": [[]]}
bad = set()


def rpc(method, p):
    if method in bad or p.get("account") in bad:
        return None
    if method == "account_objects":
        i = p.get("marker", 0)
        pages = OBJ[p["account"]]
        return {"status": "success", "account_objects": pages[i], **({"marker": i + 1} if i + 1 < len(pages) else {})}
    if method == "ledger":
        return {"ledger": {"total_coins": "99985000000000000", "close_time": ts("2026-12-23T00:00:00+00:00")}}
    return {"obligations": {M.RLUSD_CUR: "700000000.5"}}


pm = lambda f, xs: [f(x) for x in xs]  # noqa: E731
now = datetime(2026, 12, 23, 9, tzinfo=M.KST)
c = {"days": {"2026-12-23": {"escrow": None}}}
check("원장 하루치 다 받음", M.ledger_daily(c, rpc, lambda: ["r1", "r2"], pm, now) == [])
check("풀림 일정은 두 쪽을 더하고 남의 것·토큰은 뺌", c["more"]["unlock"]["rows"] == [["2027-01-01", 1_000_000_000]], c["more"]["unlock"])
check("비어 있던 에스크로를 채움", c["days"]["2026-12-23"]["escrow"] == 1_000_000_000)
at = c["more"]["unlock"]["at"]
bad.add("r2")
nxt = M.ledger_daily(c, rpc, lambda: ["r1", "r2"], pm, now + timedelta(days=1))
check("한 지갑이라도 못 읽으면 일정은 보류(지난 값·지난 시각 그대로)", nxt == ["unlock"] and c["more"]["unlock"]["at"] == at, nxt)


def boom():
    raise RuntimeError("목록 실패")


check("지갑 목록 실패도 보류로 적음", M.ledger_daily(c, rpc, boom, pm, now + timedelta(days=1)) == ["unlock"])
bad.clear()

# 4) 지난 원장 채우기: 시간이 다 되면 멈추고 이어서
d0 = (datetime.now(M.KST) - timedelta(days=7)).strftime("%Y-%m-%d")
c2 = {"days": {d0: {}}}
M.backfill(c2, rpc, lambda: ["r1", "r2"], lambda t: 5, pm, budget=-1)
check("시간이 없으면 완료로 적지 않음", "backfilled" not in c2["more"] and not c2["more"]["coins"])
M.backfill(c2, rpc, lambda: ["r1", "r2"], lambda t: 5, pm)
check("채운 뒤 완료", c2["more"].get("backfilled") and c2["more"]["coins"][d0] == 99985000000.0 and c2["days"][d0]["escrow"] == 1_000_000_000, c2)

# 5) 거래소 지갑: 큰 지갑을 못 읽으면 0 으로 세지 않고 기록을 미룸, 이름이 목록에서 빠져도 계속 잼
BAL = {"b1": 5e6, "b2": 3e6, "s1": 10.0, "rp": 2e6, "s2": 1.0, "s3": 1.0, "s4": 1.0}
X.accounts = lambda: ({"UPbit": ["b1"], "Kraken": ["b2", "s1", "s2", "s3", "s4"]}, ["rp"])
X.balance = lambda a, ledger="validated": BAL.get(a)
X.escrow_total = lambda a: 1e9
T = datetime.now(X.KST).strftime("%Y-%m-%d")
c3 = X.chain({"backfilled": "x"})
check("처음 기록", c3["days"][T]["exb"] == {"UPbit": 5000000, "Kraken": 3000000} and c3["days"][T]["escrow"] == 1e9, c3)
c3["days"] = {}
BAL["b2"] = None
try:
    X.chain(c3)
    check("큰 지갑 실패면 기록을 미룸", False)
except RuntimeError:
    check("큰 지갑 실패면 기록을 미룸", T not in c3["days"])
BAL.update(b2=3e6, s1=None)
X.accounts = lambda: ({"UPbit": ["b1"], "Kraken": ["s1", "s2", "s3", "s4"]}, ["rp"])
c3["big_name"] = {"b1": "UPbit", "b2": "Kraken", "rp": "__ripple__"}
X.chain(c3)
check("목록에서 이름이 빠진 큰 지갑도 계속 잼, 작은 지갑 실패는 건수로 적음", c3["days"][T]["exb"].get("Kraken") == 3000000 and c3["days"][T].get("fail") == 1, c3)

# 6) 공개 API 묶음
F = [{"fundingTime": str((1797984000 - 28800 * i) * 1000), "fundingRate": "0.0001"} for i in range(8)]
fd = M.fund_daily(F)
check("펀딩비는 하루치가 다 들어온 날만", all(v == 0.03 for _, v in fd) and len(fd) == 2, fd)


def down(url):
    raise RuntimeError("막힘")


M.get = down
old = {"deriv": {"year": 9, "as_of_timestamp": "2026-12-01T00:00:00+00:00"}, "rlusd": {"rows": [["2026-12-01", 1]], "as_of_timestamp": "2026-12-01T00:00:00+00:00"}}
o = M.build(c, old, pathlib.Path(tempfile.gettempdir()) / "없는파일.json", ["unlock"])
check("못 받은 묶음은 지난 값·지난 시각을 두고 missing 에 적음", o["deriv"]["as_of_timestamp"].startswith("2026-12-01") and o["missing"] == [M.NAMES[k] for k in ("unlock", "rlusd", "deriv", "rel")], o["missing"])
check("출처 네 칸", all(o[k].get(f) for k in ("supply", "unlock", "rlusd") for f in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url")))
json.dumps(o)

# 7) 뉴스 검색이 막히면 '새 기사 없음'이 아니라 못 받은 것으로
def shut(q, lang):
    if lang == "ko":
        raise RuntimeError("503")
    return []


X.google, X.time.sleep = shut, lambda s: None
X.ROOT = pathlib.Path(tempfile.mkdtemp())  # 보드 뉴스 파일 없음
ms = []
X.collect_news([], ms)
check("막힌 뉴스 검색을 적음", ms == [f"뉴스 검색 {len(X.Q_EN) + len(X.Q_KO)}개 중 {len(X.Q_KO)}개"], ms)

print("실패", len(fails)) if fails else print("모두 통과")
sys.exit(1 if fails else 0)
