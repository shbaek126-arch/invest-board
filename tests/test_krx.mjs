// 거래소 시장조치 화면 회귀 테스트 (2026-12-31 사용자 요청).   node --test tests/test_krx.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("거래소 시장조치 화면", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const out = execFileSync("python3", [fileURLToPath(new URL("./test_krx.py", import.meta.url)), "--fixture"], { maxBuffer: 5e7 }).toString();
  const fix = JSON.parse(out.split("@@")[1]), NOW = new Date(Date.parse(fix.updated) + 36e5);
  const types = { html: "text/html", js: "text/javascript", json: "application/json", png: "image/png" }; let on = true;
  const track = { start: "2026-12-04", current: ["000001", "000003", "000004"].map((id) => ({ type: "kr", id, name: fix.items[id].n, tags: ["감시"], since: "2026-12-04" })), past: [] };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path === "/api/track") return js(track);
    if (path === "/api/watch") return js({ list: [] });
    try {
      if (path === "/krx.json") { if (!on) throw 0; return js(fix); }
      const b = readFileSync(new URL(`../docs${path}`, import.meta.url)), t = types[path.split(".").pop()] || "text/plain";
      res.setHeader("content-type", t.startsWith("image") ? t : `${t}; charset=utf-8`); res.end(b);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const [viewport, late, have] of [[{ width: 1500, height: 950 }, 0, true], [{ width: 390, height: 844 }, 0, true], [{ width: 1500, height: 950 }, 5, true], [{ width: 1500, height: 950 }, 0, false]]) {
      on = have;
      const p = await browser.newPage({ viewport }), errors = []; p.setDefaultTimeout(8000);
      await p.addInitScript(() => localStorage.setItem("abseen", "1"));
      await p.clock.install({ time: new Date(+NOW + late * 864e5) }); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(url); await p.waitForFunction(() => document.querySelector("#acct")?.textContent.includes("👤") && document.querySelector('#filters [data-c="krx"]') && !trkList().loading);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), txt = (q) => p.textContent(q), names = () => p.locator("#krx tbody .lnk").allTextContents(), say = () => p.evaluate(() => kxLines().join(" "));
      await click('#filters [data-c="krx"]');
      if (!have) { // 못 받았을 때: 없다고 하지 않음
        await p.waitForFunction(() => /못 받았어요/.test(document.querySelector("#krx").textContent)); assert.match(await p.evaluate(() => kxPanel("000001")), /미확인/); assert.equal(await p.evaluate(() => kxB("000001")), ""); assert.deepEqual(errors, []); await p.close(); continue;
      }
      await p.waitForSelector("#krx tbody"); assert.equal(await p.isVisible("#krx"), true);
      // 내 종목만 먼저, 남의 종목과 이력은 표에 없음. 빠진 것(코스피) 안내는 늘 보임
      assert.deepEqual((await names()).sort(), ["견본", "우려견본"]); assert.match(await txt("#krx"), /빠진 것.*코스피/s);
      const fit = () => p.evaluate(() => { const b = document.querySelector("#krx"), r = b.getBoundingClientRect(); return [...b.querySelectorAll("p,li,td,button,h4")].filter((x) => { const z = x.getBoundingClientRect(); return z.width && z.right > r.right + 1; }).map((x) => x.textContent.slice(0, 40)); });
      assert.deepEqual(await fit(), []);
      if (late) { // 사흘 넘게 묵은 자료: 배지를 끄고 음성으로도 읽지 않음
        assert.match(await txt("#krx"), /사흘 넘게/); assert.equal(await p.evaluate(() => kxB("000001")), ""); assert.match(await say(), /읽지 않을게요/); assert.deepEqual(errors, []); await p.close(); continue;
      }
      await click('#krx [data-kxw="all"]'); assert.ok((await names()).includes("심사견본")); assert.ok(!(await names()).includes("이력견본"));
      await click('#krx [data-kxs="halt"]'); assert.deepEqual(await names(), ["견본"]); assert.match(await txt("#krx .kxgd"), /거래정지 중.*판단에 쓰는 법/s);
      await click('#krx [data-kxs=""]'); await click('#krx [data-kxw="my"]');
      // 이름 옆 배지: 무거운 조치만, 시장 표시에 저절로 붙음
      assert.match(await p.evaluate(() => mkb("000001")), /거래정지 중/); assert.equal(await p.evaluate(() => kxB("000003")), ""); assert.equal(await p.evaluate(() => kxB("000004")), "");
      // 종목 상세 칸: 이력·코스피 안내, 미국과 코인에는 없음
      assert.match(await p.evaluate(() => kxPanel("kr:000004")), /이력.*반년 넘게/s); assert.match(await p.evaluate(() => kxPanel("000001")), /주식병합/); assert.equal(await p.evaluate(() => kxPanel("us:KO") + kxPanel("coin:XRP")), "");
      assert.doesNotMatch(await p.evaluate(() => kxPanel("999999")), /조치가 없어요/);
      // 내패턴_챠트의 검토 표시도 끔
      const mp = JSON.parse(readFileSync(new URL("../docs/data/chart_pattern_rules.json", import.meta.url), "utf8"));
      assert.deepEqual(await p.evaluate((R) => { MPR = R; MPT = { updated: new Date().toISOString(), max_age_hours: 96, items: {} }; return ["000001", "000003"].map((code) => /매수 검토해 볼 만함/.test(mpCard({ id: "kr:" + code, mk: "kr", code, name: "x", alert_stage: "ma120_touch_ma60_hold", px: 1, px_d: "2026-12-30", align: {}, ma: {}, stage1_triggered_at: "2026-12-01", stage2_triggered_at: "2026-12-30", need: "" }))); }, mp), [false, true]);
      const s = await say(); assert.match(s, /견본에는 거래정지 중 표시가 있어요/); assert.match(s, /조치가 없다는 뜻은 아니에요/); assert.doesNotMatch(s, /PENDING|심사견본|남의견본/);
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
