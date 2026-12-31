"""종목별 하루 기록 파일(docs/inv/<코드>.json) 회귀 테스트 (2026-12-31). 네트워크 없음."""
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "collector"))
import whobuys as W  # noqa: E402

rows = [[f"2026{1 + i // 28:02d}{1 + i % 28:02d}", 1.0, -2.0, 1.0, 10.0, 1000.0] + ([1] if i < 50 else []) for i in range(300)]
j = W.inv_file("111111", "가나", rows)
assert len(j["rows"]) == W.INV_DAYS and j["rows"][-1] == rows[-1], "가장 최근 줄이 남아야 해요"
d = rows[-1][0]
assert j["as_of_timestamp"] == f"{d[:4]}-{d[4:6]}-{d[6:]}T15:30:00+09:00"
for k in ("as_of_timestamp", "max_age_hours", "source_tier", "source_url"):
    assert j[k], k
assert j["status"] == "ESTIMATE", "금액은 주식 수 x 종가라 추정"
with tempfile.TemporaryDirectory() as td:
    W.INV = pathlib.Path(td) / "inv"
    W.write_inv({"111111": {"name": "가나"}, "222222": {"name": "기록 없음"}}, {"111111": rows})
    assert [p.name for p in W.INV.iterdir()] == ["111111.json"], "기록이 없는 종목은 빈 파일을 만들지 않아요"
    assert json.loads((W.INV / "111111.json").read_text(encoding="utf-8"))["n"] == "가나"
print("종목별 하루 기록 테스트 통과")
