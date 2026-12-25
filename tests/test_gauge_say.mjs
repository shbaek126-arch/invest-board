// 투자지표 음성 문장 (2026-12-25 사용자 요청: 어색한 문장·숫자 읽기). node --test tests/test_gauge_say.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const html = fs.readFileSync(path.join(ROOT, "docs/index.html"), "utf8");
const cut = (a, b) => { const i = html.indexOf(a), j = html.indexOf(b, i); assert.ok(i >= 0 && j > i, a); return html.slice(i, j); };
const src = cut("const hasB=", "\n") + "\n" + cut("const jo=(w,a,b)", "\n") + "\n" + cut("/* TTSNORM-BEGIN", "/* TTSNORM-END") + cut("/* GAUGESAY-BEGIN", "/* GAUGESAY-END");
const lex = JSON.parse(fs.readFileSync(path.join(ROOT, "docs/tts_lexicon.json"), "utf8"));
const { say, GZ } = new Function("lex", src + "\nttsLexSet(lex);return {say:c=>normalizeKoreanTTS(gaugeSay(c)),GZ:GZ_SAY};")(lex);
const card = (name, vtxt, now) => say({ name, vtxt, now });

test("숫자와 단위를 붙여 말하는 그대로 읽는다", () => {
  assert.equal(card("원/달러 환율", "1,337.0원", "1달 새 -0.6% → 큰 변화 없음. 1년 범위에서 아래쪽(10%) 위치."),
    "원 달러 환율은 천삼백삼십칠원이에요. 한달 동안 영점육퍼센트 내렸지만 큰 변화는 아니에요. 최근 1년 가운데 낮은 편이에요.");
  assert.equal(card("대중국 수출 증가율 (한국→중국)", "154.3%", "3달 새 +35.0%p → 빠르게 오르는 중. 1년 범위에서 위쪽(100%) 위치. 지금 구간: 강한 증가."),
    "대중국 수출 증가율은 백오십사점삼퍼센트예요. 석달 동안 빠르게 삼십오퍼센트포인트 올랐어요. 최근 1년 가운데 가장 높은 수준이에요. 1년 전보다 크게 늘었어요.");
  assert.match(card("연기금 순매수 (코스피, 20일 누적)", "1.91조원", "1달 새 +7,699억원 → 오르는 중. 1년 범위에서 위쪽(94%) 위치. 지금 구간: 순매수 (하락 받침)."),
    /^연기금 순매수는 일조 구천백억 원이에요\. 한달 동안 칠천육백구십구억 원 늘었어요\./);
  assert.match(card("비트코인 (BTC)", "$50,256", "1달 새 -16.8% → 내리는 중. 1년 범위에서 아래쪽(13%) 위치. 지금 구간: 평균선 아래."), /오만 이백오십육달러예요\./);
  assert.equal(card("업비트 거래대금 (24시간)", "1.42조원", "아직 비교할 기록이 부족해요(모으는 중). 지금 값 1.42조원."),
    "업비트 거래대금은 일조 사천이백억 원이에요. 아직 기록을 모으는 중이라 변화는 견주지 못했어요.");
});
test("구간 이름마다 말로 푼 문장이 있다", () => {
  const z = JSON.parse(execFileSync("python3", ["-c", "import sys,json;sys.path.insert(0,'collector');import indicators as I;print(json.dumps([z[1] for s in I.SPECS for z in (s.get('zones') or [])]+['침체 신호 (삼의 법칙)']))"], { cwd: ROOT, encoding: "utf8" }).trim().split("\n").pop());
  assert.deepEqual([...new Set(z)].filter((k) => !GZ[k]), []);
});
test("지금 자료의 모든 카드가 괄호·기호 없이 문장으로 끝난다", () => {
  const f = path.join(ROOT, "docs/indicators.json");
  if (!fs.existsSync(f)) return;
  for (const c of JSON.parse(fs.readFileSync(f, "utf8")).cards.filter((c) => !c.missing)) {
    const s = say(c);
    assert.doesNotMatch(s, /[→()/$%]|\d[.,]\d|퍼센트포인트 예|달러이에요/, s);
    assert.match(s, /요\.$/, s);
  }
});
