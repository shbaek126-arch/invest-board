"""⚖️ 가상자산 법안 풀이 형식·다시 확인할 차례 (2026-12-28 사용자 요청)"""
import copy
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import crypto  # noqa: E402
import cryptolaws as L  # noqa: E402

j = json.loads(L.F.read_text(encoding="utf-8"))
assert L.check(j) == []
names = {n for n, _ in crypto.LAWS}
assert {n for x in j["items"] for n in x["law"]} <= names, "기사 꼬리표 이름과 같아야 관련 기사가 이어져요"
page = (ROOT / "docs/index.html").read_text(encoding="utf-8")
assert tuple(re.findall(r'\["(\w+)","[^"]+"\]', page[page.index("const LW_ST="):].split(";")[0].split(",lwNm")[0])) == L.ST

for k, v in (("judge", ""), ("st", "막힘"), ("delay", []), ("flow", j["items"][0]["flow"][:1]), ("source_url", ""), ("judge", "지금 분할 매수 하세요"), ("dates", [["2027년 초", "x"]])):
    b = copy.deepcopy(j)
    b["items"][0][k] = v
    assert L.check(b), k

# 다시 확인할 차례: 방금 확인했으면 없음, 적어 둔 날짜가 지나면 먼저, 닷새가 지나면 하루 셋까지
b = copy.deepcopy(j)
t0 = datetime(2026, 12, 28, 3, tzinfo=timezone.utc)
for x in b["items"] + [b["insight"]]:
    x["as_of_timestamp"] = t0.isoformat()
assert L.dump(t0 + timedelta(hours=1), b)["todo"] == []
on = L.dump(datetime(2027, 1, 2, 0, tzinfo=timezone.utc), b)["todo"]
assert [x["id"] for x in on] == ["kr_tax"], "2027-01-01 날짜가 지난 법안"
late = L.dump(t0 + timedelta(days=9), b)
assert len(late["todo"]) == L.PICK and late["insight_old"]
print("ok 가상자산 법안 풀이")
