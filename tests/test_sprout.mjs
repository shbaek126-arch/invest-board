// 투자검토 새싹 후보 보조 점검 화면 회귀 테스트 (2026-12-29 사용자 요청).   node --test tests/test_sprout.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const AT = "2026-12-28T01:18:47+00:00";
const row = (id, name, sector, o) => ({ id, mk: id.slice(0, 2), code: id.slice(3), name, name_kr: "", market: "", sector, cap: 1e11, price: 1000, listed: null, recent: false, ret1y: 3, summary: "", signals: [], cautions: [], risk: [], drop: [], cand: true, badges: ["🚀 고성장"], score: 60, links: [],
  g: { year: "2025", rev: 1e11, rev_yoy: 40, rev_cagr3: 30, opm: 5 }, fin: { years: ["2024", "2025"], rev: [1, 2], op: [1, 2], ni: [1, 2], ocf: [1, 2] }, ...o });
const mk = { ok: true, tried: AT, as_of_timestamp: AT, held: 0, max_age_hours: 216, source_tier: "aggregator_api", source_url: "https://m.stock.naver.com/" };
const RV = { updated: AT, items: [row("kr:000001", "견본전자", "반도체와반도체장비"), row("us:SMPL", "Sample Bio", "Pharmaceutical Preparations"), row("kr:000002", "새회사", "제약")], watch: [], hold: [], markets: { kr: mk, us: mk }, changes: [], rules: ["시가총액: 한국 300억 원 이상"], funnel: {} };

test("새싹 후보 보조 점검 화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const SP = JSON.parse(execFileSync("python3", [fileURLToPath(new URL("./test_sprout.py", import.meta.url)), "--fixture"], { maxBuffer: 5e7 }).toString());
  const DATA = { "/review.json": RV, "/review_ai.json": { themes: [], cards: {} }, "/sprout.json": SP };
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { if (path in DATA && !DATA[path]) throw 0; const b = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://localhost:${server.address().port}/index.html`, errors = [];
  const open = async (viewport) => {
    const p = await browser.newPage({ viewport }); p.setDefaultTimeout(10000); p.on("pageerror", (e) => errors.push(e.message));
    await p.addInitScript(() => { localStorage.setItem("abseen", "1"); });
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(url); await p.waitForSelector('[data-c="review"]', { state: "attached" });
    await p.evaluate(() => document.querySelector('[data-c="review"]').click());
    await p.waitForSelector('[data-rvv="sprout"]'); await p.evaluate(() => document.querySelector('[data-rvv="sprout"]').click());
    await p.waitForSelector('#rvw table[data-sk="rv"] tbody tr');
    return p;
  };
  try {
    for (const viewport of [{ width: 1600, height: 950 }, { width: 390, height: 844 }]) {
      const p = await open(viewport), txt = (q) => p.textContent(q), here = p.url();
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q);
      // 표: 확인된 표시만, 후보 순서와 점수는 그대로
      const kr = await txt('tr[data-rvi="kr:000001"]');
      assert.match(kr, /고성장.*섹터 순풍.*공시 이력 확인.*12개월 안 조기상환.*잠재 희석 52\.7%/s);
      assert.doesNotMatch(await txt('tr[data-rvi="us:SMPL"]'), /섹터|공시 이력|희석/);
      assert.equal(await p.locator('#rvw table[data-sk="rv"] tbody tr').count(), 3);
      // 기준일: KST·ICT 둘 다
      assert.match(await txt("#spsnap"), /스냅샷 기준일.*2026년 12월 28일 10:18 KST\(베트남 08:18 ICT\)/s);
      assert.equal(await p.locator("#spoff").count(), 0);
      assert.equal(await p.evaluate(() => kstIct("2026-12-27T15:30:00Z")), "2026년 12월 28일 00:30 KST(베트남 12월 27일 22:30 ICT)");
      assert.match(await p.evaluate(() => document.body.innerText), /매주 일요일 03:17 KST\(베트남 01:17 ICT\)/);
      // 기준 상자: 옛 규칙은 그대로, 보조 점검은 따로
      assert.match(await txt(".mustread .mrbody"), /시가총액: 한국 300억 원 이상.*여기에 걸려도 후보에서 빼지 않아요.*매출총이익률.*조기상환.*산업·지표 정합성.*미확인/s);
      // 상세: 값과 기준일·출처
      await click('tr[data-rvi="kr:000001"]'); await p.waitForSelector(".spbox .spt");
      const d = await txt(".spbox");
      assert.match(d, /매출총이익률 방향.*나아짐.*40%, 1년 전 30%.*2026-11-14 기준.*DART/s);
      assert.match(d, /수주잔고 5,871억 원.*A사 62\.1%.*스팩 합병 2014-11-12/s);
      assert.match(d, /잠재 희석률.*52\.7%.*31,484,157주.*2027-02-01~2027-03-01.*혼조/s);
      assert.match(d, /산업·지표 정합성.*섹터 순풍.*산업 흐름에서 보기.*수출입 동향에서 보기.*지표해석에서 보기.*다중 정정 3차/s);
      assert.match(await txt(".rvdet .kpis"), /2014-11 상장/);
      const fit = await p.evaluate(() => { const b = document.querySelector("#newsgrid"); return document.documentElement.scrollWidth <= innerWidth + 1 && b.scrollWidth <= b.clientWidth + 1; });
      assert.ok(fit, `${viewport.width}px 넘침`);
      // 정정 이력은 페이지를 옮기지 않고 펼쳐요
      await click("[data-spcorr]"); assert.equal(await p.evaluate(() => document.getElementById("corr").open), true);
      // 이어진 화면으로 갔다가 보던 자리로
      await click('.spwl [data-c="industry"]'); await p.waitForFunction(() => !document.querySelector(".spbox")?.checkVisibility()); assert.equal(p.url().split("#")[0], here.split("#")[0]);
      await click("#bkbar button"); await p.waitForFunction(() => document.querySelector(".spbox .spt")?.checkVisibility());
      // 미확인은 미확인으로, 점검 전 회사는 점검 전으로
      await click('tr[data-rvi="us:SMPL"]'); await p.waitForFunction(() => /Sample Bio/.test(document.querySelector(".rvdet h3").textContent));
      const u = await txt(".spbox"); assert.ok((u.match(/미확인/g) || []).length >= 6, u); assert.match(u, /섹터 자료 부족.*확인한 범위 안에서는 없어요/s);
      await click('tr[data-rvi="kr:000002"]'); await p.waitForFunction(() => /새회사/.test(document.querySelector(".rvdet h3").textContent)); assert.match(await txt(".spbox"), /아직 점검 전/);
      await p.close();
    }
    // 스냅샷이 어긋나면 알리고, 자료가 없어도 후보 화면은 그대로
    SP.snapshot.kr = "2026-12-21T01:18:47+00:00"; let p = await open({ width: 1600, height: 950 });
    assert.match(await p.textContent("#spoff"), /국내주식.*지난 스냅샷\(2026년 12월 21일 10:18 KST/s); await p.close();
    DATA["/sprout.json"] = null; p = await open({ width: 1600, height: 950 });
    await p.waitForFunction(() => /아직 받지 못했어요/.test(document.querySelector("#spsnap")?.textContent)); assert.equal(await p.locator('#rvw table[data-sk="rv"] tbody tr').count(), 3);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
