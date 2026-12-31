// 지표해석 화면 회귀 테스트.   node --test tests/test_events.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const J = (n) => JSON.parse(readFileSync(new URL(`../docs/data/event_${n}.json`, import.meta.url)));
const row = (layer, st) => ({ layer, name: layer + st, v: 1, vt: "1%", unit: "%", w: 1, a: 2, st, why: "까닭", note: "", resolved: true, as_of_timestamp: "2026-12-23T00:00:00+09:00", source_url: "https://example.com" });
const EV = { updated: "2026-12-23T12:00:00Z", layers: { price: { name: "주가·변동성", ask: "" }, real: { name: "일자리·수출", ask: "" }, credit: { name: "돈줄·신용", ask: "" }, lead: { name: "앞날 신호", ask: "" } }, history: [], series: [], linked: {},
  phase: { state: "swing", name: "단기 흔들림", tone: "m", text: "흔들려요.", rows: [row("price", "살핌"), { ...row("real", "정상"), depth: { tag: "낙폭 심화", ratio: 2.1, span: "고점 뒤 184일째" }, flags: ["이상치·기저효과 점검"], memo: "메모예요" }, row("credit", "정상"), { ...row("lead", "정상"), pair: [{ name: "10년-2년", v: 0.17, vt: "+0.17%p", inv: 0, st: "정상", as_of_timestamp: "2026-12-23T00:00:00+09:00" }, { name: "10년-3개월", v: null, vt: "미확인", inv: null, st: "미확인", held: true }], pair_note: "10년-3개월은 이번에 못 받아 10년-2년만 보여요." }], n: { lead: { warn: 0, watch: 0, na: 0, all: 1 }, price: { warn: 0, watch: 1, na: 0, all: 1 }, real: { warn: 0, watch: 0, na: 0, all: 1 }, credit: { warn: 0, watch: 0, na: 0, all: 1 } } } };

const GLV = ["high", "mid", "low"].map((k) => ({ k, label: k, band: "기준" + k, effect: "영향" + k }));
const GAUGE = { updated: "2026-12-23T12:00:00Z", summary: {}, cards: [["z1", "mid"], ["z2", null]].map(([id, lv]) => ({ id, mkt: "kr", name: id, tone: 0, dir: "flat", vtxt: "1", value: 1, date: "2026-12-23", freq: "매일", now: "", src: "", n: 2, since: "", chg: {}, chgv: {}, next: {}, ser: [["2026-12-22", 1], ["2026-12-23", 2]], lv, guide: { levels: GLV, what: "", why: "", up: ["a", "b"], down: ["a", "b"] } })) };

test("지표해석", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let ev = true, strip = false;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      if (path === "/events.json" && !ev) throw 0;
      const body = path === "/indicators.json" ? JSON.stringify(GAUGE) : path === "/events.json" ? JSON.stringify(EV) : strip && path === "/data/event_ai.json" ? JSON.stringify({ ...J("ai"), badges: undefined }) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    const guide = J("guide");
    for (const viewport of [{ width: 1300, height: 900 }, { width: 390, height: 844 }]) {
      const p = await browser.newPage({ viewport });
      await p.clock.setFixedTime(new Date("2026-12-23T12:30:00Z"));
      const errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q);
      const open = async () => { await p.waitForSelector('[data-c="events"]', { state: "attached" }); await click('[data-c="events"]'); await p.waitForSelector("#evt .evl"); };
      ev = true; await open();
      const txt = () => p.textContent("#evt");
      assert.match(await txt(), /지금 국면.*단기 흔들림.*발표 일정.*최근 나온 결과와 풀이.*달력에 없는 사건/s);
      assert.match(await p.textContent(".evl tr[data-evo]"), /오늘/);
      // 범위 한계·보조 표시·미검증 배지·확인 필요
      assert.match(await txt(), /국내 신용과 고용은 들어 있지 않고/); assert.match(await txt(), /낙폭 심화.*경고선의 2\.1배.*고점 뒤 184일째/s);
      assert.match(await txt(), /이상치·기저효과 점검/); assert.match(await txt(), /메모예요/); assert.match(await txt(), /확인 필요/); assert.match(await txt(), /해석 .*확인 못 한 것/s);
      // 준비 중 항목·금리 역전 나란히·일정 미고시·함께 나오는 지표·휴일 규칙
      for (const g of guide.planned) assert.ok((await txt()).includes(g.name), g.id);
      assert.match(await txt(), /준비 중인 지표.*데이터 연동 예정/s); assert.match(await p.textContent(".evly"), /10년-2년 \+0\.17%p.*10년-3개월 미확인/s); assert.match(await txt(), /10년-2년만 보여요/);
      await click('[data-evi="1"]'); if (await p.$("[data-evmore]")) await click("[data-evmore]");
      assert.match(await p.textContent('[data-evo="kr_cpi|2027-03"]'), /일정 미고시\(확인 필요\)/); assert.match(await p.textContent('[data-evo="us_opex|2027-06-17"]'), /휴일로 하루 앞당김/);
      await click('[data-evo="us_pce|2026-12-23"]'); assert.match(await p.textContent(".evbd"), /물가 높아짐 · 성장 약해짐/); await click("[data-evx]"); await click("[data-evmore]"); await click('[data-evi="2"]');
      assert.doesNotMatch(await txt(), /undefined|NaN|PENDING/);
      const bg = () => p.evaluate(() => [...document.querySelectorAll("[data-evbg]")].map((x) => x.textContent));
      assert.deepEqual((await bg()).sort(), Object.values(J("ai").badges).sort());
      // 모든 지표의 해석 카드가 빈칸 없이 열림
      for (const g of guide.items) {
        await click(`[data-evg="${g.id}"]`);
        const t = await p.textContent("#evd");
        assert.ok(t.includes(g.name) && t.includes(g.crisis) && t.includes(g.act[0]), g.id);
        assert.doesNotMatch(t, /undefined|NaN|null|PENDING/, g.id);
        await click("[data-evx]");
      }
      // 이유와 시장 반응은 다른 칸, 다른 색
      const W = await p.evaluate(() => { const c = [...document.querySelectorAll(".evres>div")].find((x) => /12월 회의/.test(x.textContent) && !/의사록/.test(x.textContent)), q = (s) => c.querySelector(s), k = (s) => getComputedStyle(q(s)).color; return { why: q(".evwy").textContent, mk: q(".evmr").textContent, wc: k(".evwy"), mc: k(".evmr b"), pc: k("p:not([class])"), all: document.querySelector("#evt").innerText }; });
      assert.match(W.why, /^이유 물가가 아직 높다고 봤어요\.$/); assert.match(W.mk, /^시장 반응 .*세 지수/);
      assert.equal(new Set([W.wc, W.mc, W.pc]).size, 3); assert.doesNotMatch(W.all, /까닭/);
      // 확인 순서: 항목마다 결과별 풀이가 바로 아래에 보임
      await click('[data-evg="fomc"]');
      const S = await p.evaluate(() => [...document.querySelectorAll("#evd ol.evsp>li")].map((li) => [...li.querySelectorAll("dl>div")].map((d) => [d.querySelector("dt").textContent, d.querySelector("dd").textContent])));
      const FG = J("guide").items.find((x) => x.id === "fomc");
      assert.deepEqual(S, FG.look_if.map((x) => x.map((o) => [o.when, o.then])));
      assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll("#evd .lvs>div")].map((x) => [x.className, x.querySelector("p").textContent])), FG.levels.map((x) => [x.k + (x.k === "high" ? " on" : ""), x.effect]));
      assert.ok(await p.evaluate(() => [...document.querySelectorAll("#evt .evres .evlv")].length > 5), "결과 카드에도 영향이 보임");
      assert.equal(await p.evaluate(() => document.querySelectorAll("#evt details .evsp dl").length > 10), true);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "확인 순서가 가로로 넘치지 않음");
      await click("[data-evx]");
      // 투자지표 카드도 같은 세 칸: 지금 자리가 표시되고, 기록이 모자라면 정하지 않았다고 적음
      await click('[data-c="gauge"]'); await p.waitForSelector(".gcard");
      const card = async (id) => { await click(`[data-gopen="${id}"]`); return p.evaluate((id) => { const d = document.getElementById("g-" + id); return [d.querySelectorAll(".lvs>div").length, d.querySelector(".lvs>.on p")?.textContent ?? null, /아직 정하지 않았어요/.test(d.textContent)]; }, id); };
      assert.deepEqual(await card("z1"), [3, "영향mid", false]); assert.deepEqual(await card("z2"), [3, null, true]);
      await click('[data-c="events"]'); await p.waitForSelector("#evt .evl");
      // 거르기: 국내만, 중요도, 달력
      await click('[data-evf="kr"]');
      assert.deepEqual(await p.evaluate(() => [...new Set([...document.querySelectorAll(".evl .evmk")].map((x) => x.textContent))]), ["국내"]);
      await click('[data-evf="all"]'); await click('[data-evv="cal"]'); await click('[data-evm="1"]');
      assert.equal(await p.evaluate(() => [...document.querySelectorAll(".evcal td")].find((x) => x.querySelector("span")?.textContent === "28").querySelector('[data-evo^="fomc|"]')?.textContent), "FOMC");
      await click('[data-evo^="fomc|"]'); assert.match(await p.textContent("#evd"), /미국 기준금리 결정/);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "가로로 넘치지 않음");
      // 음성: 내부 낱말·괄호 없이 끝인사로 마침
      const L = await p.evaluate(() => eventLines());
      assert.match(L.at(-1), /브리핑을 마칠게요/); assert.doesNotMatch(L.join(" "), /undefined|PENDING|\(|:/);
      // 첫 수집 전에도 일정과 읽는 법은 보임
      await p.evaluate(() => localStorage.clear()); ev = false; await p.reload(); await open();
      assert.match(await txt(), /첫 계산이 끝나면/);
      // 배지 자료가 빠져도 확인된 것처럼 보이지 않고 모두 미검증
      strip = true; ev = true; await p.evaluate(() => localStorage.clear()); await p.reload(); await open();
      assert.ok((await bg()).length && (await bg()).every((x) => x === "미검증")); strip = false;
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
