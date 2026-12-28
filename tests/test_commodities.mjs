// 원자재·산업 화면 회귀 테스트.   node --test tests/test_commodities.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("원자재·산업 화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const fix = execFileSync("python3", [fileURLToPath(new URL("./test_commodities.py", import.meta.url)), "--fixture"], { maxBuffer: 5e7 }).toString();
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let on = true;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      if (path === "/commodities.json" && !on) throw 0;
      const body = path === "/commodities.json" ? fix : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1920, height: 950 }, { width: 1000, height: 900 }, { width: 390, height: 844 }]) {
      on = true;
      const p = await browser.newPage({ viewport }), errors = [];
      await p.clock.setFixedTime(new Date("2026-12-25T03:00:00Z")); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(url); await p.waitForSelector('[data-c="cmdt"]', { state: "attached" });
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), txt = (q) => p.textContent(q);
      await click('[data-c="cmdt"]'); await p.waitForSelector("#cmdd");
      assert.equal(await p.locator("#cmd [data-cmd]").count(), 15);
      assert.match(await txt("#cmdd"), /구리.*산업은 느는데 값은 내림/s); assert.match(await txt("#cmdd"), /전기기기.*50\.1%/s);
      assert.match(await txt("#cmdd"), /코스피와 비슷함/); assert.match(await txt("#cmd .insnote"), /세계 수요 전체를 보여 주는 숫자는 아니에요/);
      assert.ok(await p.locator("#cmdd svg").count() >= 2);
      const fit = () => p.evaluate(() => { const b = document.querySelector("#newsgrid"); return document.documentElement.scrollWidth <= innerWidth + 1 && b.scrollWidth <= b.clientWidth + 1; });
      assert.ok(await fit(), `${viewport.width}px 넘침`);
      // 연결되는 회사: 생산·소비, 매출·이익, 값이 오를 때 방향, 매출처. 누르면 그 회사의 자세한 풀이
      assert.equal(await p.locator("#cmd [data-cmf]").count(), 12);
      assert.match(await txt('tr[data-cmf="kr:103140"]'), /풍산.*소비.*4\.5조원.*1,200억원.*이익 쪽.*방산/s);
      await click('tr[data-cmf="kr:103140"]'); await p.waitForTimeout(300);
      assert.match(await txt("#cmfd"), /^풍산.*이익이 줄기 쉬운 쪽.*2026년 3분기 매출은 1\.2조원.*적자로 바뀜.*사업보고서 2025\.12/s);
      assert.ok(await fit(), `회사 표 ${viewport.width}px 넘침`);
      await click('[data-cmdp="corn"]'); assert.match(await txt('tr[data-cmf="kr:001680"]'), /대상.*미확인.*미확인/s); await click('tr[data-cmf="kr:001680"]'); assert.match(await txt("#cmfd"), /매출과 이익을 아직 받지 못했어요/);
      await click('[data-cmdp="gold"]'); assert.match(await txt('tr[data-cmf="us:CDE"]'), /미국.*20\.7억달러/s);
      for (const id of await p.$$eval("[data-cmdp]", (b) => b.map((x) => x.dataset.cmdp))) { await click(`[data-cmdp="${id}"]`); await p.waitForTimeout(250); assert.ok(await fit(), `${id} ${viewport.width}px 넘침`); assert.doesNotMatch(await txt("#cmdd"), /undefined|NaN|PENDING|null/, id); }
      // 자료 없는 원자재는 채우지 않고 적어요
      await click('[data-cmdp="gas"]'); assert.match(await txt("#cmdd"), /값 기록 부족/); assert.match(await txt("#cmd"), /비어 있는 것:.*천연가스/);
      await click('[data-cmdp="silver"]'); assert.match(await txt("#cmdd"), /추세와 고점·저점은 은 실물을 담은 상장지수펀드/);
      // 고르는 단추를 눌러도 화면 자리는 그대로
      await click('tr[data-cmd="copper"]'); await p.waitForTimeout(900);
      const top = () => p.evaluate(() => document.querySelector("#cmpick").getBoundingClientRect().top);
      const a = await top(); await p.click('[data-cmdp="gold"]'); await p.waitForTimeout(300); assert.ok(Math.abs(await top() - a) < 3, "단추 자리가 튀었어요"); assert.match(await txt("#cmdd h3"), /^금/);
      // 묶음 고르기, 3개월 정렬, 거꾸로 보기
      await click('[data-cmdg="곡물"]'); assert.equal(await p.locator("#cmd [data-cmd]").count(), 3); await click('[data-cmdg=""]');
      await click('[data-cmdgo="tin"]'); assert.match(await txt("#cmdd h3"), /^주석/); await p.waitForTimeout(250); assert.ok(await fit());
      // 음성: 괄호·내부 낱말 없이 문장으로
      const L = await p.evaluate(() => { cmdSel = "copper"; return speakLines(); });
      assert.match(L.join(" "), /전기기기/); for (const s of L) { assert.doesNotMatch(s, /[()]|PENDING|undefined|null|NaN/, s); assert.match(s, /[.!?]$/, s); }
      assert.doesNotMatch(await txt("#cmd"), /undefined|NaN|PENDING/);
      // 못 받으면 못 받았다고 적어요
      on = false; await p.evaluate(() => { CMD = null; renderNews(); }); await p.waitForFunction(() => /못 받았어요/.test(document.querySelector("#cmd").textContent));
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
