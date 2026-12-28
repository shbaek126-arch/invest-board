// 지표로 보는 인사이트 화면 회귀 테스트.   node --test tests/test_horizons.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const KEYS = ["1W", "1M", "3M", "6M", "1Y"], NAMES = ["주간", "월간", "분기", "6개월", "1년"];
const it = (o) => ({ id: "x", name: "지표", unit: "%", guide: null, source_url: "https://example.com", state: "flat", label: "큰 변화 없음", text: "+1.0%", start: 100, now: 101, start_t: "100", start_at: "2026.01.01", now_t: "101", now_at: "2026.12.23", ser: [["2026-01-01", 100], ["2026-06-01", 97], ["2026-12-23", 101]], low_t: "97", high_t: "101", what: "무엇", read: "이렇게 읽어요 글.", rule: "4% 넘게 움직여야 변화로 봐요", from: "2026-01-01", to: "2026-12-23", ...o });
const planned = (name) => [{ id: name, name, metrics: ["가"], label: "누적 표본 부족(보류 2건 포함)" }];
const hz = (k, i) => ({ horizon: k, name: NAMES[i], from: "2026-01-01", as_of: "2026-12-23T21:00:00+09:00", included_count: 10, missing_or_pending_count: 4 + i, direction_tag: `방향 ${k}`, tone: "m", summary: `${NAMES[i]} 요약이에요.`,
  pending: { values: i ? Array(i).fill("값") : [], planned: ["가", "나", "다", "라"], readings: [] }, sample: k === "1M" ? { ok: true, badge: null, why: [] } : { ok: false, badge: "", why: ["까닭"] }, background: [{ name: "배경값", text: "1% → 2%", change: "+1%p", read: "올랐어요.", source_url: "https://example.com" }],
  layer_rollup: { price: { name: "주가·변동성", ask: "", tag: "엇갈림", state: "mixed", items: [it({})], planned: [] }, real: { name: "실물·수출", ask: "", tag: "표본 부족", state: "short", case: { id: null, why: "못 골랐어요." }, items: [it({ name: "미국 실업률", guide: "us_jobs" }), it({ state: "na", label: "미확인", text: undefined, start: undefined, start_t: undefined, start_at: undefined, now_t: undefined, now_at: undefined, ser: undefined, from: undefined, to: undefined, now: undefined, read: undefined, rule: undefined, why: "처음 값이 없어요" })], planned: planned("국내 고용") }, credit: { name: "신용", ask: "", tag: "큰 변화 없음", state: "flat", case: { id: "b", why: "이유 값" }, items: [it({})], planned: planned("국내 신용") } },
  divergences: i ? [{ a: "a", b: "b", text: "어긋나요" }, { a: "a", b: "b", title: "둘이 달라요.", pair: [["갑", "+1%"], ["을", "-1%"]], mean: "뜻이에요.", look: "봐요.", text: "둘" }] : [], next_checks: [{ d: "2027-01-08", tm: "22:30", id: "us_jobs", name: "미국 고용보고서", text: "확인", guess: false }, { d: "2026-12-01", tm: "22:30", id: "us_cpi", name: "지난 발표", text: "확인", guess: false }] });
const FULL = { updated: "2026-12-23T12:00:00Z", scope: "범위예요.", note: "안내예요.", how: { credit: { flow: [{ id: "a", when: "가가 되면", then: "나예요.", look: "다를 봐요." }, { id: "b", when: "라가 되면", then: "마예요.", look: "바를 봐요." }], judge: "사를 견줘요." }, real: { flow: [{ id: "a", when: "가", then: "나", look: "다" }], judge: "사" } }, horizons: Object.fromEntries(KEYS.map((k, i) => [k, hz(k, i)])), log: [{ week: "2026-W52", t: "2026-12-23T21:00:00+09:00", tags: Object.fromEntries(KEYS.map((k) => [k, `기록 ${k}`])), layers: {}, short: ["1Y"] }] };

test("지표로 보는 인사이트", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let has = true;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      if (path === "/horizons.json" && !has) throw 0;
      const body = path === "/horizons.json" ? JSON.stringify(FULL) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    await Promise.all([{ width: 1300, height: 900 }, { width: 390, height: 844 }].map(async (viewport) => {
      const p = await browser.newPage({ viewport });
      await p.clock.setFixedTime(new Date("2026-12-23T12:30:00Z"));
      const errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), txt = () => p.textContent("#evt");
      await p.waitForSelector('[data-c="events"]', { state: "attached" }); await click('[data-c="events"]'); await p.waitForSelector("#evt .evl");
      await click('[data-evs="hz"]');
      assert.match(await txt(), /발표 하나하나가 아니라, 주간·월간·분기·6개월·1년 동안 쌓인 방향/);
      assert.equal(await p.evaluate(() => document.querySelectorAll("[data-evp]").length), 5);
      for (const [i, k] of KEYS.entries()) {
        await click(`[data-evp="${k}"]`);
        const t = await txt();
        assert.ok(t.includes(`방향 ${k}`) && t.includes(`${NAMES[i]} 요약`) && t.includes(`기록 ${k}`), k);
        assert.equal(await p.getAttribute(`[data-evp="${k}"]`, "aria-pressed"), "true");
        assert.equal(await p.evaluate(() => document.querySelectorAll(".evhl .evshort").length), 2, "국내 신용·고용 줄의 배지");
        // 세 표의 칸이 위아래로 똑같은 자리에 있고, 칸 밖으로 넘치는 글이 없어요(2026-12-28 사용자 요청)
        const G = await p.evaluate(() => [...document.querySelectorAll(".evhl")].map((t) => [...t.tBodies[0].rows[0].cells].map((c) => Math.round(c.getBoundingClientRect().left))));
        assert.equal(G.length, 3); assert.deepEqual(G[1], G[0]); assert.deepEqual(G[2], G[0]);
        assert.equal(await p.evaluate(() => [...document.querySelectorAll(".evhl td")].filter((c) => c.scrollWidth > c.clientWidth + 1).length), 0);
        assert.equal(await p.evaluate(() => document.querySelectorAll(".evhl .hzsp path").length), 3, "값이 있는 줄마다 흐름 그래프");
        // '이렇게 되면 이렇게 돼요'는 접지 않고 표로, 지금 해당하는 경우가 맨 위
        assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".hzhw .evhw")].map((t) => [t.rows[1].cells[0].textContent.replace(/\s/g, ""), t.querySelectorAll(".now").length])), [["가", 0], ["지금여기라가되면이유값", 1]]);
        // 어긋나는 것·다음에 확인할 것·배경: 같은 칸 자리, 발표마다 결과가 한 줄씩, 다른 번호를 가리키는 말은 없음
        const T = await p.evaluate(() => [...document.querySelectorAll(".evhw")].map((t) => [...t.tBodies[0].rows[0].cells].map((c) => Math.round(c.getBoundingClientRect().left)).join()));
        assert.equal(T.length, i ? 5 : 4); assert.equal(new Set(T).size, 1, T.join(" / "));
        assert.ok(await p.evaluate(() => { const x = document.querySelector(".hznx tbody"); return x.rows.length >= 2 && x.rows[0].cells[0].rowSpan === x.rows.length && !/\d번/.test(x.textContent); }));
        assert.match(t, /배경값/); if (i) assert.match(t, /둘이 달라요\.갑 \+1%을 -1%/);
        assert.match(t, /아직 정하지 않았어요\. 못 골랐어요/);
        assert.equal(await p.evaluate(() => [...document.querySelectorAll(".evhw td")].filter((c) => c.scrollWidth > c.clientWidth + 1 || !c.offsetHeight).length), 0);
        assert.equal((await p.textContent(".evht")).includes(`누적 표본 부족(보류 ${4 + i}건 포함)`), k !== "1M", k);
        assert.doesNotMatch(t, /undefined|NaN|null|PENDING|지난 발표/, k);
        assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "가로로 넘치지 않음");
        const L = await p.evaluate(() => eventLines());
        assert.match(L.at(-1), /브리핑을 마칠게요/); assert.doesNotMatch(L.join(" "), /undefined|PENDING|\(|:/);
      }
      // 읽는 법은 주소·기록을 건드리지 않고 그 자리에서 열리고, 닫으면 읽던 자리로
      const at = () => p.evaluate(() => [location.href, history.length]);
      const before = await at(); const pos = () => p.evaluate(() => scrollY + document.getElementById("newsgrid").scrollTop);
      await p.evaluate(() => { scrollTo(0, 900); document.getElementById("newsgrid").scrollTop = 900; }); const y = await pos(); assert.ok(y > 100, "움직인 자리에서 시험");
      await click('.evhl [data-evg="us_jobs"]'); assert.match(await p.textContent("#evd"), /미국 고용보고서/); assert.match(await txt(), /방향 1Y/);
      await p.waitForTimeout(900); assert.ok(Math.abs((await pos()) - y) > 50, "읽는 법으로 옮겨 감"); await click("[data-evx]"); await p.waitForTimeout(300); assert.equal(await p.$("#evd"), null); assert.deepEqual(await at(), before);
      assert.ok(Math.abs((await pos()) - y) < 3, `읽던 자리 ${y} ${await pos()} ${viewport.width}`);
      // 발표 일정 칸은 그대로
      await click('[data-evs="cal"]'); assert.ok(await p.$("#evt .evl"));
      assert.deepEqual(errors, []); await p.close();
    }));
    // 첫 계산 전에도 설명과 배지는 보임
    has = false;
    const p = await browser.newPage(); const errors = []; p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(`http://127.0.0.1:${server.address().port}/index.html`); await p.waitForSelector('[data-c="events"]', { state: "attached" });
    await p.evaluate(() => document.querySelector('[data-c="events"]').click()); await p.waitForSelector("#evt .evl");
    await p.evaluate(() => document.querySelector('[data-evs="hz"]').click());
    assert.match(await p.textContent("#evt"), /누적 표본 부족.*첫 계산이 끝나면/s); assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
