// 내패턴_챠트 화면 회귀 테스트 (2026-12-31 사용자 요청).   node --test tests/test_mypattern.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const REF = ["high_retest_after_uptrend", "long_horizon_context"], SHOT = process.env.SHOT;

test("내패턴_챠트 화면", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const out = execFileSync("python3", [fileURLToPath(new URL("./test_mypattern.py", import.meta.url)), "--fixture"], { maxBuffer: 5e7 }).toString();
  const fix = JSON.parse(out.split("@@")[1]), NOW = new Date(Date.parse(fix.updated) + 36e5);
  const types = { html: "text/html", js: "text/javascript", json: "application/json", png: "image/png" }; let on = true;
  const track = { start: "2026-12-04", current: ["000001", "000002", "000003", "000005"].map((code) => ({ type: "kr", id: code, name: fix.items["kr:" + code].name, tags: ["감시"], since: "2026-12-04" })), past: [] };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path === "/api/track") return js(track);
    if (path === "/api/watch") return js({ list: [] });
    try {
      if (path === "/my_pattern.json") { if (!on) throw 0; return js(fix); }
      const b = readFileSync(new URL(`../docs${path}`, import.meta.url)), t = types[path.split(".").pop()] || "text/plain";
      res.setHeader("content-type", t.startsWith("image") ? t : `${t}; charset=utf-8`); res.end(b);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const [viewport, late] of [[{ width: 1500, height: 950 }, 0], [{ width: 390, height: 844 }, 0], [{ width: 1500, height: 950 }, 6]]) {
      on = true;
      const p = await browser.newPage({ viewport, deviceScaleFactor: SHOT ? 2 : 1 }), errors = []; p.setDefaultTimeout(8000);
      await p.addInitScript(() => localStorage.setItem("abseen", "1"));
      await p.clock.install({ time: new Date(+NOW + late * 864e5) }); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(url); await p.waitForFunction(() => document.querySelector("#acct")?.textContent.includes("👤") && document.querySelector('#filters [data-c="my_pattern_chart"]') && !trkList().loading);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), txt = (q) => p.textContent(q), here = p.url(), names = () => p.locator("#mpat .stgrid .stn b").allTextContents();
      assert.match(await txt('#filters [data-c="my_pattern_chart"]'), /내패턴_챠트/);
      await click('#filters [data-c="my_pattern_chart"]'); await p.waitForSelector("#mpat [data-mpw]");
      assert.match(await txt("#mpat"), /나만의 차트 패턴 · 1차 라운딩 \/ 2차 지지/);
      const lines = () => p.evaluate(() => mpLines().join(" "));
      if (late) { // 묵은 자료: 상태를 확정해 보이지 않고 음성으로도 읽지 않음
        assert.match(await txt("#mpat"), /데이터 부족\/보류/); assert.doesNotMatch(await txt("#mpat .stgrid").catch(() => ""), /매수 검토해 볼 만함/); assert.match(await lines(), /읽지 않을게요/); assert.deepEqual(errors, []); await p.close(); continue;
      }
      // 내 종목만: 상태마다 한 곳, 1차에는 검토 문구 없음
      const fit = (q) => p.evaluate((q) => { const b = document.querySelector(q), r = b.getBoundingClientRect(); return [...b.querySelectorAll("svg.mpsvg, svg.mpmini, p, dd")].filter((x) => { const z = x.getBoundingClientRect(); return z.width && (z.right > r.right + 1 || z.left < r.left - 1); }).map((x) => (x.outerHTML || "").slice(0, 80)).join("|") + [...b.querySelectorAll("svg.mpsvg text")].filter((t) => { const v = t.ownerSVGElement.viewBox.baseVal, z = t.getBBox(); return z.width && (z.x < -1 || z.x + z.width > v.width + 1 || z.y < -1 || z.y + z.height > v.height + 1); }).map((t) => t.textContent + t.getBBox().x).join("|")
        + [...b.querySelectorAll("svg.mpex")].map((v) => { const T = [...v.querySelectorAll("text")].map((t) => [t.textContent, t.getBBox()]); return T.flatMap(([a, x], i) => T.slice(i + 1).filter(([, y]) => x.width && x.x < y.x + y.width - 1 && y.x < x.x + x.width - 1 && x.y < y.y + y.height - 2 && y.y < x.y + x.height - 2).map(([c]) => `겹침 ${a}/${c}`)); }).flat().join("|"); }, q);
      // 단계 이름마다 뜻풀이와 위치 그림 (2026-12-31 사용자 요청)
      assert.ok(await p.evaluate(() => [...document.querySelectorAll("#mpat svg.mpex")].every((x) => { const r = x.getBoundingClientRect(); return !r.width || (r.width <= 582 && r.height <= 215); })), "예시 그림은 칸이 넓어도 커지지 않음(2026-12-31 사용자 요청)");
      const G = ["rounding_watch", "ma120_touch_ma60_hold", "invalidated", "expired", "none", "hold"], pic = (q) => p.locator(`${q} svg.mpex`).count();
      assert.deepEqual(await p.locator("#mpat .mpgs [data-mpg]").evaluateAll((x) => x.map((e) => e.dataset.mpg)), G);
      for (const k of G) { assert.equal(await pic(`#mpat .mpgs [data-mpg="${k}"]`), 1, k); assert.match(await txt(`#mpat .mpgs [data-mpg="${k}"]`), /무슨 뜻.*어느 위치.*실제 종목 아님|실제 종목 아님.*무슨 뜻.*어느 위치/s); }
      await p.evaluate(() => { document.querySelector("#mpat .mprs").open = true; }); assert.equal(await pic("#mpat .mprs"), 7); assert.equal(await fit("#mpat"), "", "그림이나 글이 넘침");
      if (SHOT) { await p.setViewportSize({ ...viewport, height: 5200 }); await p.waitForTimeout(400); for (const [q, n] of [[".mpgs", "guide"], [".mprs", "rules"], [".stgrid", "cards"], [".mpfull", "full"]]) await p.locator("#mpat " + q).screenshot({ path: `${SHOT}/${n}-${viewport.width}.png` }); await p.setViewportSize(viewport); }
      await p.evaluate(() => { document.querySelector("#mpat .mprs").open = false; });
      // 그림 안내(참고용·비권고·판정 미반영), '이상' 글, 보류 기준, 막는 조건 (2026-12-31 사용자 요청)
      assert.ok(await p.evaluate(() => [...document.querySelectorAll("#mpat svg.mpex, #mpat svg.mpmini")].every((x) => /참고용·비권고.*판정/.test(x.querySelector("title")?.textContent || ""))));
      assert.match(await txt("#mpat .mprs"), /15% 이상 내린.*V자 반등은 빼요.*3거래일 이상.*눌림 없이 오르기만 하면.*15% 이상 떨어지거나.*보류로 두는 때.*신용 자료를 확인하지 못한.*공시 자료를 확인하지 못한.*액면분할.*지금 2차를 막는 조건.*정배열/s);
      for (const k of G) { await click(`[data-mps="${k}"]`); assert.equal(await p.locator("#mpat .mpgs").count(), 0); assert.equal(await pic(`#mpat .mpgd.full[data-mpg="${k}"]`), 1); assert.match(await txt("#mpat .mpgd.full"), /이렇게 되면 이렇게 돼요.*판단에 쓰는 법/s); assert.equal(await fit("#mpat"), "", k); }
      await click('[data-mps=""]');
      assert.deepEqual((await names()).sort(), ["이차견본", "일차견본", "해제견본"]);
      const card = (id) => txt(`#mpat .stc:has([data-mpo="${id}"])`);
      assert.match(await card("kr:000001"), /라운딩 안착형태/); assert.doesNotMatch(await card("kr:000001"), /매수/);
      assert.match(await card("kr:000002"), /120일선 터치 및 60일선 지지.*매수 검토해 볼 만함/s); assert.match(await card("kr:000003"), /60일선/); assert.doesNotMatch(await card("kr:000003"), /매수/);
      // 모든 조건에 맞는 후보 칸: 고른 단추와 상관없이 보드 전체, 남의 종목은 빼고, 하나만 모자란 종목은 검토 표시 없이 따로 (2026-12-31 사용자 요청)
      const full = () => txt("#mpat .mpfull"); assert.match(await full(), /모든 조건에 맞는 후보.*1곳.*이차견본.*내 종목.*매수 검토해 볼 만함.*사라는 말이 아니라|모든 조건에 맞는 후보.*1곳.*사라는 말이 아니라.*이차견본.*내 종목.*매수 검토해 볼 만함/s); assert.doesNotMatch(await full(), /남의견본|일차견본|해제견본/);
      await p.evaluate(() => { const a = MPT.items["kr:000001"], b = MPT.items["kr:000002"]; window.keep = [a.blocked_by, b.held]; a.blocked_by = ["month"]; b.held = true; renderMpat(); });
      assert.match(await full(), /조건을 채운 종목이 없어요.*한 가지만 모자란 종목.*1곳.*일차견본.*월봉 정배열만 아직.*✕ 월봉 정배열/s); assert.doesNotMatch(await full(), /매수 검토|이차견본/); assert.equal(await fit("#mpat"), "");
      if (SHOT) await p.locator("#mpat .mpfull").screenshot({ path: `${SHOT}/near-${viewport.width}.png` });
      await p.evaluate(() => { MPT.items["kr:000001"].blocked_by = ["touch"]; renderMpat(); }); assert.doesNotMatch(await full(), /일차견본/, "120일선에 닿기 전이면 세 조건이 모자람");
      await p.evaluate(() => { MPT.items["kr:000001"].blocked_by = keep[0]; MPT.items["kr:000002"].held = keep[1]; renderMpat(); });
      // 비권고 뜻풀이
assert.match(readFileSync(new URL("../docs/tips.js", import.meta.url), "utf8"), /"\.mprv".*사라는 말이 아니라 직접 살펴볼 까닭이 모였다는 표시/); assert.ok(await p.locator("#mpat .mprv").count());
      await click('[data-mps="hold"]'); assert.deepEqual(await names(), ["보류견본"]); assert.match(await card("kr:000005"), /데이터 부족\/보류/); await click('[data-mps=""]');
      // 보드 전체에서도 남의 감시 종목은 보이지 않음
      await click('[data-mpw="all"]'); assert.ok((await names()).includes("만료견본")); assert.doesNotMatch(await txt("#mpat"), /남의견본/);
      await p.evaluate(() => mpOpen("kr:000007")); assert.equal(await p.evaluate(() => document.querySelector("#mpdw").open), false);
      // 참고 차트는 카드·목록에 없고 상세 창에만
      assert.equal(await p.locator("#mpat img, #mpat [data-mpr]").count(), 0); for (const w of ["참고 흐름", "74,700", "10,110"]) assert.ok(!(await txt("#mpat")).includes(w), w);
      if (SHOT) await p.screenshot({ path: `${SHOT}/list-${viewport.width}.png` });
      const top = () => p.evaluate(() => Math.round(document.querySelector("#mpat [data-mpo='kr:000004']").getBoundingClientRect().top));
      const open = async (id) => { if (id === "kr:000005") await click('[data-mps="hold"]'); await click(`[data-mpo="${id}"]`); await p.waitForSelector("#mpdw[open] .mpref"); };
      for (const [id, want] of [["kr:000001", /1차 · 라운딩 안착형태.*2차 · /s], ["kr:000002", /1차 · .*120일선 터치.*2차 · .*정배열/s], ["kr:000003", /하루에 15% 이상 떨어졌어요.*공시와 기사 원문.*함께 나온 사유.*60일선 아래/s], ["kr:000004", /기간/], ["kr:000005", /데이터 부족\/보류/]]) {
        await open(id); assert.match(await txt("#mpdb"), want, id); assert.equal(await pic("#mpdb .mpgd.full"), 1, id); assert.equal(await fit("#mpdb"), "", id); assert.deepEqual(await p.locator("#mpdb figure").evaluateAll((f) => f.map((x) => x.dataset.mpr)), REF); await p.keyboard.press("Escape"); await p.waitForFunction(() => !document.querySelector("#mpdw").open);
      }
      await click('[data-mps=""]');
      await p.evaluate(() => { document.querySelector("#mpat [data-mpo='kr:000004']").scrollIntoView({ block: "center" }); }); await p.waitForTimeout(200);
      const was = await top(); await open("kr:000002");
      assert.match(await txt(".mpref"), /참고 흐름\(과거 전개 비교\).*쓰지 않아요.*1차\/2차 판정 조건을 대체하지 않고.*자동 판정과 무관한 수동 비교용/s);
      for (const k of REF) { await p.locator(`[data-mpr="${k}"] img`).scrollIntoViewIfNeeded(); await p.waitForFunction((k) => document.querySelector(`[data-mpr="${k}"] img`).naturalWidth > 100, k); assert.match(await p.getAttribute(`[data-mpr="${k}"] img`, "src"), /^ref\//); }
      assert.ok(await p.evaluate(() => { const b = document.querySelector("#mpdb"); return b.scrollWidth <= b.clientWidth + 1; }), "상세 창 넘침");
      if (SHOT) { await p.screenshot({ path: `${SHOT}/ref-${viewport.width}.png` }); await p.evaluate(() => { document.querySelector("#mpdb").scrollTop = 0; }); await p.waitForTimeout(150); await p.screenshot({ path: `${SHOT}/detail-${viewport.width}.png` }); }
      // 뒤로·Esc·닫기 모두 창만 닫고 읽던 자리 그대로
      await p.goBack(); await p.waitForFunction(() => !document.querySelector("#mpdw").open); assert.equal(await p.isVisible("#mpat"), true); assert.equal(p.url(), here);
      await open("kr:000004"); await click("#mpdw [data-mpx]"); await p.waitForFunction(() => !document.querySelector("#mpdw").open); await p.waitForTimeout(200);
      assert.ok(Math.abs(await top() - was) <= 3, "자리가 움직임"); assert.equal(await p.isVisible("#mpat"), true);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "화면 넘침");
      const say = await lines(); assert.match(say, /이차견본.*일차견본/s); assert.doesNotMatch(say, /남의견본|만료견본|10,110|참고 차트/); assert.match(say, /브리핑을 마칠게요/);
      // 검색으로 찾아 들어가기
      if (viewport.width > 1100) { await p.fill("#q", "이차견본"); await p.waitForFunction(() => [...document.querySelectorAll("#qpan, #qpan2")].some((x) => /내패턴_챠트/.test(x.textContent))); await p.fill("#q", ""); }
      assert.deepEqual(errors, []); await p.close();
    }
    on = false; const p = await browser.newPage(); p.setDefaultTimeout(20000); await p.addInitScript(() => localStorage.setItem("abseen", "1")); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(url); await p.waitForSelector('#filters [data-c="my_pattern_chart"]', { state: "attached" }); await p.evaluate(() => document.querySelector('#filters [data-c="my_pattern_chart"]').click());
    await p.waitForFunction(() => /못했어요|못 받았/.test(document.querySelector("#mpat").textContent)); await p.close();
  } finally { await browser.close(); server.close(); }
});
