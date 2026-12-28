// 제목 아래 설명은 아이콘 밑이 아니라 제목 첫 글자 밑에서 시작해요(2026-12-28 사용자 요청).   node --test tests/test_hang.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const LONG = "주가가 오른 날과 내린 날을 나눠서 거래량이 어느 쪽에 더 실렸는지 봐요. 한쪽으로 기울면 까닭을 공시에서 먼저 확인해요.";
const SAMPLE = `<h3 id="a">📌 아주 긴 제목은 좁은 화면에서 줄이 바뀌어도 첫 글자 밑에 맞아요</h3><p id="a1">${LONG}</p><ul id="a2"><li>${LONG}</li></ul>
<table id="a3"><thead><tr><th>칸</th></tr></thead><tbody><tr><td>값</td></tr></tbody></table><div id="a4" style="border:1px solid">테두리가 있는 카드예요.</div>
<h3 id="b">아이콘 없는 제목</h3><p id="b1">${LONG}</p><p id="c">💡 ${LONG}</p><p id="d"><span style="border:1px solid">⚠ 주의</span> 배지로 시작하는 글이에요.</p>
<p id="e">●는 켜짐, ○는 꺼짐이에요.</p><h3 id="f" style="display:flex;gap:6px">⚖️ 가로 제목 <small>옆 글</small></h3><p id="f1">설명이에요.</p>`;

test("화면", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { const body = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch();
  try {
    for (const width of [1600, 390]) {
      const p = await browser.newPage({ viewport: { width, height: 900 } }), errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector("#filters [data-c]", { state: "attached" });
      // 글자가 놓인 줄마다 왼쪽 끝을 재요. 아이콘(.ihi)은 빼요
      await p.evaluate((html) => {
        window.lefts = (e) => { const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), R = document.createRange(), L = []; let t;
          while ((t = w.nextNode())) { if (!t.data.trim() || t.parentElement.closest(".ihi")) continue; R.selectNodeContents(t); for (const r of R.getClientRects()) if (r.width > 1) L.push([Math.round(r.top), r.left]); }
          const by = {}; for (const [y, x] of L) by[y] = Math.min(by[y] ?? 1e9, x); return Object.values(by); };
        window.icon = (e) => e.querySelector(".ihi").getBoundingClientRect().left;
      });
      const abm = await p.evaluate(() => { const b = [...document.querySelectorAll(".abm")].find((e) => e.offsetWidth), x = (s) => b.querySelector(s).getBoundingClientRect().left; return [x("b"), x("small"), x("i")]; });
      assert.ok(Math.abs(abm[0] - abm[1]) < 1 && abm[1] > abm[2] + 12, "안내 단추의 설명은 제목 첫 글자 밑: " + abm);

      // 안내 창의 항목 설명도 같은 자리에서 시작해요
      await p.evaluate(() => document.querySelector(".abq").click()); await p.waitForSelector("#abb summary .ihi", { state: "attached" });
      const pop = await p.evaluate(() => [...document.querySelectorAll("#abb details:not([open])>summary")].map((e) => { const R = document.createRange(), t = e.querySelector(".ihi")?.nextSibling; if (!t) return "아이콘 자리 없음: " + e.textContent.slice(0, 20); R.setStart(t, 0); R.setEnd(t, 1); return R.getBoundingClientRect().left - lefts(e.querySelector("small"))[0]; }));
      assert.ok(pop.length > 15 && pop.every((v) => Math.abs(v) < 2), "안내 창 항목: " + pop); await p.keyboard.press("Escape");

      const at = await p.evaluate(async (html) => {
        const d = document.createElement("div"); d.id = "smp"; d.style.cssText = "position:fixed;left:20px;top:0;width:min(560px,calc(100vw - 40px));z-index:99"; d.innerHTML = html; const raw = d.textContent; document.body.append(d);
        await new Promise((ok) => setTimeout(ok, 200)); const $ = (i) => document.getElementById(i), base = d.getBoundingClientRect().left;
        return { base, same: d.textContent === raw, L: Object.fromEntries(["a", "a1", "b1", "c", "f1"].map((i) => [i, lefts($(i))])), ul: $("a2").getBoundingClientRect().left, table: $("a3").getBoundingClientRect().left, card: $("a4").getBoundingClientRect().left,
          icon: icon($("a")), cicon: icon($("c")), none: ["b", "d", "e"].map((i) => $(i).classList.contains("ihb")), f: $("f").querySelector("span:not(.ihi)").getBoundingClientRect().height, fx: (() => { const R = document.createRange(), t = $("f").querySelector(".ihi").nextSibling; R.setStart(t, 0); R.setEnd(t, 1); return R.getBoundingClientRect().left; })() };
      }, SAMPLE);
      const near = (L, x, m) => L.forEach((v) => assert.ok(Math.abs(v - x) < 2, `${width} ${m}: ${v} ≠ ${x}`));
      const x = at.L.a[0]; assert.ok(at.same, "글자는 고치지 않아요"); assert.ok(x > at.icon + 15 && Math.abs(at.icon - at.base) < 1);
      near(at.L.a, x, "긴 제목의 둘째 줄"); near(at.L.a1, x, "설명"); near([at.ul], x, "목록"); near([at.table, at.card, ...at.L.b1], at.base, "표·카드·아이콘 없는 제목은 제자리");
      assert.ok(at.L.c.length > 1 && at.L.c[0] > at.cicon + 12); near(at.L.c, at.L.c[0], "아이콘으로 시작하는 글");
      assert.deepEqual(at.none, [false, false, false]); assert.ok(at.f < 45, "가로 제목은 한 줄"); near(at.L.f1, at.fx, "가로 제목 아래 설명");
      // 같은 칸의 제목이 바뀌면 들여쓰기도 함께 바뀌어요
      const y = await p.evaluate(async () => { const a = document.getElementById("a"); a.textContent = "아이콘 뺀 제목"; await new Promise((ok) => setTimeout(ok, 100)); return [a.style.paddingLeft, document.getElementById("a1").style.marginLeft]; });
      assert.deepEqual(y, ["", ""]); await p.evaluate(() => document.getElementById("smp").remove());

      // 모든 화면에서 아이콘 제목과 바로 아래 설명을 견줘요
      const bad = new Set(); let seen = 0;
      for (const c of await p.evaluate(() => [...new Set([...document.querySelectorAll("#side [data-c]")].map((e) => e.dataset.c))])) {
        await p.evaluate((c) => document.querySelector(`#side [data-c="${c}"]`).click(), c); await p.waitForTimeout(350);
        const r = await p.evaluate(() => { let n = 0; const B = [];
          for (const h of document.querySelectorAll("#nttl,#newsgrid :is(h3,h4,h5).ihb")) { if (!h.offsetWidth) continue; const x = lefts(h)[0], i = h.querySelector(".ihi"); if (!i) continue; n++;
            if (Math.abs(i.getBoundingClientRect().bottom - h.getBoundingClientRect().top) > 45 || x < icon(h) + 8) B.push("아이콘이 떨어짐: " + h.textContent.slice(0, 30));
            const d = h.nextElementSibling; if (h.id !== "nttl" && d && Math.abs(d.getBoundingClientRect().left - icon(h)) < 60 && d.matches("p:not(.ihb)") && d.offsetWidth && getComputedStyle(d).backgroundColor === "rgba(0, 0, 0, 0)" && lefts(d).length && Math.min(...lefts(d)) < x - 2 && !d.closest('[style*="center"]')) B.push(h.textContent.slice(0, 30) + " ⇒ " + d.textContent.slice(0, 30)); }
          if (document.querySelector("#newsgrid>.ihd,#newsgrid>div>.wide.ihd,#newsgrid>div>.sigbox.ihd")) B.push("본문 칸이 통째로 밀림");
          return { n, B }; });
        // 읽어볼 것 상자와 바뀐 종목 줄: 설명은 아이콘이나 이름표 밑이 아니라 제목 밑에서 시작해요(2026-12-28 화면 확인 뒤)
        if (c === "discover" || c === "review") { const v = await p.evaluate(() => [[...document.querySelectorAll(".mrhead")].filter((e) => e.offsetWidth).map((e) => e.querySelector("small .ihi").getBoundingClientRect().left - lefts(e.querySelector("h4"))[0]),
          [...document.querySelectorAll(".chgr")].filter((e) => e.offsetWidth).map((e) => Math.min(...lefts(e.querySelector("div"))) - e.querySelector("b").getBoundingClientRect().left)]);
          assert.ok(v[0].length && v.flat().every((n) => Math.abs(n) < 2), `${width} ${c}: ${JSON.stringify(v)}`); }
        seen += r.n; r.B.forEach((b) => bad.add(`${width} ${c}: ${b}`));
      }
      assert.deepEqual([...bad], []); assert.ok(seen > 20, "본 제목 " + seen); assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
