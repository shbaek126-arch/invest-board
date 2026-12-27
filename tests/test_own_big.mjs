// 지분구조 '다른 큰 주주' 칸: 최대주주 쪽을 빼고 한 주주를 한 번만 세는지.   node --test tests/test_own_big.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");
const from = html.indexOf("const oNm="), to = html.indexOf("const oBigTip=", from);
const { oBigs, oFive, bTrend } = new Function(`${html.slice(from, to)};return{oBigs,oFive,bTrend}`)();
const text = (o) => oFive(o, oBigs(o)).replace(/<[^>]+>/g, "");
const base = { major_pct: 30, major: [["㈜이수", "본인"]], five_asof: "2026-09-30" };

test("최대주주는 빼고, 명단과 보고를 합쳐 한 번만 세요", () => {
  const o = { ...base, five: [["이수", 1, 30], ["국민연금", 1, 7.3], ["삼성자산운용", 1, 7.6], ["KB자산운용", 1, 5.3]], big: [
    { who: "이수", rel: "최대주주", pct: 30, first: 33, d: "2026-12-01", trend: "꾸준히 줄임" },
    { who: "국민연금공단", rel: "", pct: 6.1, first: 8.3, d: "2026-10-02", trend: "늘림" },
    { who: "삼성자산운용", rel: "", pct: 8.9, first: 0, d: "2026-12-04", trend: "꾸준히 늘림" },
    { who: "NorgesBank", rel: "", pct: 4.5, first: 6.3, d: "2026-12-16", trend: "줄임" }] };
  assert.deepEqual(oBigs(o).map((b) => [b.who, b.pct, b.t]), [["삼성자산운용", 8.9, "늘림"], ["국민연금", 6.1, "줄임"], ["KB자산운용", 5.3, ""], ["NorgesBank", 4.5, "빠짐"]]);
  assert.equal(text(o), "3곳늘림 1 줄임 1 빠짐 1");
});
test("명단이 더 최근이면 명단의 지분을 쓰고, 명단에 없는 옛 보고는 세지 않아요", () => {
  const o = { ...base, five: [["TENCENT MUSIC", 1, 9.66], ["가", 1, 6]], big: [
    { who: "텐센트뮤직", rel: "", pct: 9.66, first: 0, d: "2025-06-05", trend: "늘림" }, { who: "가", rel: "", pct: 5.1, first: 5, d: "2026-01-02", trend: "늘림" }] };
  assert.deepEqual(oBigs(o).map((b) => [b.who, b.pct]), [["TENCENT MUSIC", 9.66], ["가", 6]]);
});
test("없는 것과 자료를 못 읽은 것을 나눠 적어요", () => {
  assert.equal(text({ ...base, five: [["이수", 1, 30]], big: [] }), "없음");
  assert.equal(text({ ...base }), "-");
  assert.equal(text({ ...base, five: [["가", 1, 6]], big: [] }), "1곳변화 없음");
  assert.equal(bTrend({ trend: "늘림", first: 5.81, pct: 5.64 }), "줄임");
});
