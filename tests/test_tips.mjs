// 요약어 뜻 창: 짧은 표시에 마우스를 올리면 뜻이 뜨고, 뜻 없는 표시가 남지 않는지.   node --test tests/test_tips.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const win = {};
new Function("window", "document", readFileSync(new URL("../docs/tips.js", import.meta.url), "utf8"))(win, {});
const { T, WORDS, mark, norm, find } = win.brdTips;
const at = (sel) => (s) => s.split(",").includes(sel);

test("뜻은 짧은 문장이고 사고팔라는 말투가 없어요", () => {
  for (const [, rx, d] of T) {
    assert.ok(d.length >= 15 && d.length <= 190 && /[.]$/.test(d), `${rx}: ${d.length}자`);
    assert.doesNotMatch(d, /(사|파|줄이|늘리|기다리|피하|담으|챙기)세요|목표가|비중을/, String(rx));
  }
});
test("기호와 개수를 떼고 찾고, 같은 글자라도 자리마다 뜻이 달라요", () => {
  assert.equal(norm("⚠ 고위험 정정 3차"), "고위험 정정 3차");
  assert.equal(norm("🔍 확인함"), "확인함");
  assert.equal(norm("경고 2"), "경고");
  assert.match(find("⚠ 고위험 정정 3차", at(".amdb")), /금융감독원/);
  assert.match(find("엇갈림", at(".idst")), /분야/);
  assert.match(find("● 엇갈림", at(".cytr")), /돈/);
  assert.equal(find("처음 보는 표시", at(".gt")), "");
  for (const w of WORDS) assert.ok(find(w, at(".wtrd .ab")), w);
});
test("글 속의 용어는 한 줄에 한 번만 밑줄을 긋고 글자는 그대로예요", () => {
  const s = "OBV 평균선 위 21일째 + RVOL 0.8배 → 약한 동행(확인 필요), OBV 유지";
  assert.equal(mark(s).replace(/<[^>]+>/g, ""), s);
  assert.equal(mark(s).match(/class="ab"/g).length, 3);
});

test("화면", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { const body = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    const errors = [], url = `http://localhost:${server.address().port}/index.html`;
    const open = async (o) => {
      const p = await (await browser.newContext(o)).newPage(); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.goto(url); await p.waitForSelector('[data-c="track"]', { state: "attached" });
      // 자료가 날마다 달라져서, 판독 상자와 같은 모양의 견본을 넣어 시험해요
      await p.evaluate(() => {
        const d = document.createElement("div"); d.id = "smp"; d.className = "wtrd"; d.style.cssText = "position:fixed;left:20px;top:200px;z-index:99;background:#000";
        d.innerHTML = `<b class="rk">이벤트 드리븐</b><p><span>${brdTips.mark("RVOL 0.8배 → 약한 동행(확인 필요)")}</span></p><span class="tfl" title="거래대금 20일 평균의 0.3배">◌ 유동성 공백(신뢰도 낮음)</span><em class="gt">뜻 없는 말</em>`;
        document.body.append(d);
      });
      return p;
    };
    const tip = (p) => p.evaluate(() => { const b = document.getElementById("tipx"); if (!b || b.hidden) return null; const r = b.getBoundingClientRect(); return { t: b.innerText, in: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight }; });
    const p = await open({ viewport: { width: 1500, height: 1000 } });
    const over = async (sel) => { await p.hover(sel); await p.waitForTimeout(260); return tip(p); };
    let x = await over("#smp .rk"); assert.match(x.t, /이벤트 드리븐[\s\S]*원문 확인이 먼저/); assert.ok(x.in);
    x = await over("#smp .ab:nth-of-type(2)"); assert.match(x.t, /약한 동행[\s\S]*20일 평균보다 적은/);
    x = await over("#smp .tfl"); assert.match(x.t, /절반도 안 되는[\s\S]*지금 이 표시: 거래대금 20일 평균의 0.3배/);
    assert.equal(await p.getAttribute("#smp .tfl", "title"), "", "브라우저 기본 설명과 겹치지 않아요");
    assert.equal(await over("#smp .gt"), null, "뜻이 없으면 띄우지 않아요");
    assert.equal(await p.getAttribute("#smp .tfl", "title"), "거래대금 20일 평균의 0.3배", "닫으면 설명을 되돌려요");
    await over("#smp .rk"); await p.keyboard.press("Escape"); assert.equal(await tip(p), null);
    await over("#smp .rk"); await p.evaluate(() => document.getElementById("smp").remove()); await p.waitForTimeout(500); assert.equal(await tip(p), null, "표시가 사라지면 창도 닫아요");

    // 모든 분석 화면에서 뜻도 설명도 없는 표시를 찾아요
    const miss = new Set();
    for (const c of await p.evaluate(() => [...new Set([...document.querySelectorAll("#side [data-c]")].map((e) => e.dataset.c))])) {
      await p.evaluate((c) => document.querySelector(`#side [data-c="${c}"]`).click(), c); await p.waitForTimeout(350);
      for (const s of await p.evaluate(() => [...document.querySelectorAll(".rk,.cav,.tfl,.wtrd [class^=st-],.sttg,.wtrd i,.tbadge,.brmood,.gt,.evst,.idst,.ph,.cytr,.amdb")]
        .filter((e) => e.textContent.trim() && !e.title && !brdTips.find(e.textContent, (s) => e.matches(s))).map((e) => e.className + " " + e.textContent.trim()))) miss.add(c + " " + s);
    }
    assert.deepEqual([...miss], [], "뜻이 없는 표시는 tips.js 의 T 에 넣어요");

    const m = await open({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    await m.tap("#smp .rk"); x = await tip(m); assert.match(x.t, /이벤트 드리븐/); assert.ok(x.in);
    await m.tap("#smp .rk"); assert.equal(await tip(m), null, "다시 누르면 닫혀요");
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
