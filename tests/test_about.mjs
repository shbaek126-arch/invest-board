// 📢 인베스트 보드 설명 팝업 회귀 테스트(2026-12-28 사용자 요청).   node --test tests/test_about.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const read = (p) => readFileSync(new URL("../" + p, import.meta.url), "utf8");
const G = JSON.parse(read("docs/data/about_guide.json")), HTML = read("docs/index.html");
const ANA = JSON.parse(/const ANA=(\[.*?\])/.exec(HTML)[1]);
const all = (x) => typeof x === "string" ? [x] : x && typeof x === "object" ? Object.values(x).flatMap(all) : [];

test("분석 항목마다 설명이 있고 네 칸을 모두 적었어요", () => {
  for (const k of [...ANA, "news", "watch", "price"]) for (const f of ["what", "data", "basis", "use"]) assert.ok(G.items[k]?.[f]?.length > 14, `${k}.${f}`);
  for (const k of Object.keys(G.items)) assert.ok([...ANA, "news", "watch", "price"].includes(k), `화면에 없는 항목: ${k}`);
  assert.deepEqual(G.tabs.map((t) => t.k), ["hello", "data", "items", "faq"]);
});
test("단추·팝업 제목·안내 글이 모두 같은 이름이에요", () => { // 2026-12-30 사용자 요청
  assert.equal(HTML.split("<b>인베스트 보드 설명</b>").length, 3); assert.match(HTML, /id="abth">📢 인베스트 보드 설명</);
  assert.match(all(G.tabs).join(" "), /'📢 인베스트 보드 설명'을 누르세요/); assert.doesNotMatch(HTML + JSON.stringify(G), /처음 ?오신 ?분께/);
});
test("인사말·책임 안내가 있고 권유 말투가 없어요", () => {
  const s = [...all(G.tabs), ...all(G.items)];
  assert.match(s.join(" "), /제 이름은 보이토스입니다/); assert.match(s.join(" "), /'돕는 자'라는 뜻/); assert.match(s.join(" "), /책임은 투자자 본인에게/);
  for (const x of s) assert.doesNotMatch(x, /(?:사|파|담으|줄이|늘리|갈아타|기다리|피하)세요|(?:목표|적정)\s*주?가|(?:매수|매도)\s*(?:추천|기회|타이밍)|PENDING_SOURCE|비중을/, x);
});

test("화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async (t) => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let me = null;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = path === "/api/me" && me ? JSON.stringify(me) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", path === "/api/me" ? types.json : `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, ok));
  const browser = await chromium.launch(), base = `http://localhost:${server.address().port}/index.html`;
  const open = async (viewport, url = base) => {
    const c = await browser.newContext({ viewport }), p = await c.newPage(), errors = [];
    p.on("pageerror", (e) => errors.push(e.message)); p.setDefaultTimeout(8000);
    await c.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(url); await p.waitForSelector("#filters [data-c]", { state: "attached" });
    return { c, p, errors };
  };
  const isOpen = (p) => p.evaluate(() => document.querySelector("#abt").open);
  try {
    for (const [name, viewport, main] of [["PC", { width: 1600, height: 900 }, "#side .abm"], ["휴대폰", { width: 390, height: 844 }, "body>.abm"]]) await t.test(name, async () => {
      const { c, p, errors } = await open(viewport);
      await p.waitForTimeout(500); assert.equal(await isOpen(p), false, "로그인하지 않은 화면에서는 저절로 열리지 않아요");
      await p.evaluate(() => document.querySelector('#filters [data-c="events"]').click()); await p.waitForSelector("#evt h3"); await p.waitForTimeout(900);
      await p.evaluate(() => { document.querySelector("#newsgrid").scrollTop = 300; scrollTo({ top: innerWidth < 1101 ? 1500 : 0, behavior: "instant" }); }); await p.waitForTimeout(300);
      const state = () => p.evaluate(() => [document.querySelector("#nttl").textContent, Math.round(document.querySelector("#newsgrid").scrollTop), Math.round(scrollY), history.length, document.querySelector("#bkbar").hidden]);

      // 읽고 닫아도 보던 화면·자리·기록이 그대로예요
      const s0 = await state(); assert.ok(s0[1] + s0[2] > 200);
      await p.evaluate(() => document.querySelector(".abq").click()); await p.waitForSelector('[data-abi="events"][open]');
      assert.equal(await p.$$eval("#abb [data-abi]", (L) => L.length), Object.keys(G.items).length);
      const box = await p.$eval('[data-abi="events"]', (e) => { const b = document.querySelector("#abb").getBoundingClientRect(), r = e.getBoundingClientRect(); return r.top >= b.top && r.top < b.bottom - 60; }); assert.ok(box, "지금 항목이 바로 보여요");
      for (const k of ["hello", "data", "items", "faq"]) {
        await p.click(`[data-abt="${k}"]`); await p.evaluate(() => document.querySelectorAll("#abb details").forEach((d) => { d.open = true; })); await p.waitForTimeout(60);
        assert.equal(await p.evaluate(() => { const b = document.querySelector("#abb"); return b.scrollWidth - b.clientWidth; }), 0, k + ": 옆으로 넘치지 않아요");
      }
      await p.mouse.move(viewport.width / 2, 8); await p.mouse.wheel(0, 500); await p.waitForTimeout(150);
      await p.click(".abc"); assert.equal(await isOpen(p), false); assert.deepEqual(await state(), s0, "닫은 뒤");
      await p.evaluate(() => document.querySelector(".abq").click()); await p.keyboard.press("Escape"); await p.waitForTimeout(100); assert.equal(await isOpen(p), false, "Esc"); assert.deepEqual(await state(), s0);
      await p.evaluate(() => document.querySelector(".abq").click()); await p.mouse.click(viewport.width / 2, 6); assert.equal(await isOpen(p), false, "창 바깥"); assert.deepEqual(await state(), s0);

      // 안내에서 화면을 열면 창이 닫히고, 보던 자리로 돌아올 수 있어요
      await p.evaluate(() => { scrollTo(0, 0); }); await p.click(main); assert.match(await p.textContent("#abb"), /제 이름은 보이토스입니다/);
      await p.click('[data-abt="items"]'); await p.click('[data-abi="gauge"]>summary'); await p.click('[data-abi="gauge"] .abgo');
      await p.waitForFunction(() => /투자지표/.test(document.querySelector("#nttl").textContent)); assert.equal(await isOpen(p), false);
      await p.waitForSelector("[data-bk]"); assert.deepEqual(errors, []); await c.close();
    });
    await t.test("로그인한 뒤 처음 한 번만 저절로 열려요", async () => {
      me = { id: "tester", admin: false };
      const { c, p, errors } = await open({ width: 1600, height: 900 });
      await p.waitForFunction(() => document.querySelector("#abt").open); await p.waitForSelector("#abb h4"); await p.click(".abc");
      await p.reload(); await p.waitForSelector("#acct .aid"); await p.waitForTimeout(500); assert.equal(await isOpen(p), false);
      assert.deepEqual(errors, []); await c.close();
    });
    await t.test("허락받은 출처 설명은 관리자에게만 보여요", async () => {
      for (const admin of [false, true]) {
        me = { id: "tester", admin };
        const { c, p, errors } = await open({ width: 1600, height: 900 }, base.replace("localhost", "127.0.0.1"));
        await p.waitForFunction(() => document.querySelector("#abt").open); await p.click('[data-abt="items"]');
        assert.equal(await p.locator('[data-abi="permit"]').count(), admin ? 1 : 0);
        assert.equal(await p.locator("#abb [data-abi]").count(), Object.keys(G.items).length - (admin ? 0 : 1));
        assert.deepEqual(errors, []); await c.close();
      }
    });
  } finally { await browser.close(); server.close(); }
});
