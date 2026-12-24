// 설명 글 줄바꿈 회귀 테스트: 문장마다 줄을 바꾸고, 긴 괄호는 따로, 짧은 괄호는 안 갈라지게.   node --test tests/test_prose.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("설명 글 줄바꿈", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { const body = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
    const errors = []; p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    const base = `http://localhost:${server.address().port}/`;
    await p.goto(base + "index.html"); await p.waitForSelector('[data-c="vinv"]', { state: "attached" });

    // 견본: 화면에 넣은 뒤 줄 표시를 "/" 로 바꿔 읽어요
    const cut = (html) => p.evaluate((html) => new Promise((ok) => {
      const d = document.createElement("div"); d.innerHTML = html; document.body.append(d); const raw = d.textContent;
      setTimeout(() => { const same = d.textContent === raw, pn = [...d.querySelectorAll(".pn")].map((x) => x.textContent); d.querySelectorAll(".sb").forEach((x) => x.replaceWith("/")); const t = d.textContent; d.remove(); ok({ t, same, pn }); }, 40);
    }), html);
    const is = async (html, want) => { const r = await cut(html); assert.equal(r.t, want); assert.ok(r.same, "글자가 바뀌었어요"); return r; };
    const r = await is("<p>비서 노트는 매일 20:50(베트남 18:50)에 새로 써요. 확인 보고는 하루 두 번 와요. <small>(시각은 한국 시간이에요)</small></p>",
      "비서 노트는 매일 20:50(베트남 18:50)에 새로 써요. /확인 보고는 하루 두 번 와요. /(시각은 한국 시간이에요)");
    assert.deepEqual(r.pn, ["(베트남 18:50)"]);
    await is("<p>하루 한 번 새 공시를 확인해요(못 읽은 종목이 남으면 1시간마다 이어서). <b>정기보고서</b>는 분기마다 반영돼요.</p>",
      "하루 한 번 새 공시를 확인해요/(못 읽은 종목이 남으면 1시간마다 이어서). /정기보고서는 분기마다 반영돼요.");
    // 나누면 안 되는 곳: 소수·날짜·영어 줄임말·차례 표시·짧은 글·뺀 곳
    for (const t of ["기준일은 2026. 12. 24 이고 코스피는 5,251.33으로 0.53% 오른 채 마감했다고 해요", "가. 경영상의 주요계약 현황은 다음과 같고 금액은 백만원 단위로 적었어요", "올랐어요. 내렸어요."]) await is(`<p>${t}</p>`, t);
    const no = "문장이 끝났어도 나누지 않는 자리예요. 여기는 표시를 달아 뺐어요. 그대로 이어져요.";
    await is(`<p data-nosb>${no}</p>`, no);
    await is(`<p style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${no}</p>`, no);

    // 실제 화면: 탭마다 '업데이트 주기'의 모든 문장이 새 줄에서 시작하고, 다시 그려도 줄 표시가 겹치지 않음
    const tabs = await p.evaluate(() => [...new Set([...document.querySelectorAll("#side [data-c]")].map((e) => e.dataset.c))]);
    let total = 0;
    for (const c of tabs) for (let k = 0; k < 2; k++) {
      await p.evaluate((c) => document.querySelector(`[data-c="${c}"]`).click(), c); await p.waitForTimeout(k ? 60 : 300);
      const v = await p.evaluate(() => { const x = document.querySelector("#cyc .cycx"); return { n: document.querySelectorAll(".sb").length, dup: document.querySelectorAll(".sb + .sb").length && [...document.querySelectorAll(".sb + .sb")].filter((e) => e.previousSibling === e.previousElementSibling).length,
        cyc: x ? [([...x.childNodes].filter((n) => n.tagName !== "SMALL").map((n) => n.textContent).join("").trim().match(/요\.\s+(?=\S)/g) || []).length, x.querySelectorAll(".sb").length] : null }; });
      total += v.n; assert.equal(v.dup, 0, `${c}: 줄 표시가 겹쳐요`); if (v.cyc) assert.equal(v.cyc[1], v.cyc[0], `${c}: 업데이트 주기에 안 나뉜 문장이 있어요`);
    }
    assert.ok(total > 500, `줄을 바꾼 곳이 너무 적어요: ${total}`);

    // 용어사전에도 같은 규칙
    await p.goto(base + "glossary.html"); await p.waitForSelector(".card"); await p.waitForTimeout(200);
    assert.ok(await p.evaluate(() => document.querySelectorAll(".card .sb").length) > 50);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
