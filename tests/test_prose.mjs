// 설명 글 줄바꿈 회귀 테스트: 문장을 옆으로 잇고 사이에 빈칸, 안 들어가는 문장은 통째로 다음 줄, 짧은 괄호는 안 갈라지게.   node --test tests/test_prose.mjs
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

    // 견본: 화면에 넣은 뒤 문장이 나뉜 자리를 "/" 로 바꿔 읽어요
    const cut = (html) => p.evaluate((html) => new Promise((ok) => {
      const d = document.createElement("div"); d.innerHTML = html; document.body.append(d); const raw = d.textContent;
      setTimeout(() => { const same = d.textContent === raw, pn = [...d.querySelectorAll(".pn")].map((x) => x.textContent); d.querySelectorAll(".psn + .psn, .psg + .psn").forEach((x) => x.before("/")); const t = d.textContent; d.remove(); ok({ t, same, pn }); }, 40);
    }), html);
    const is = async (html, want) => { const r = await cut(html); assert.equal(r.t, want); assert.ok(r.same, "글자가 바뀌었어요"); return r; };
    const r = await is("<p>비서 노트는 매일 20:50(베트남 18:50)에 새로 써요. 확인 보고는 하루 두 번 와요. <small>(시각은 한국 시간이에요)</small></p>",
      "비서 노트는 매일 20:50(베트남 18:50)에 새로 써요. /확인 보고는 하루 두 번 와요. /(시각은 한국 시간이에요)");
    assert.deepEqual(r.pn, ["(베트남 18:50)"]);
    await is("<p>하루 한 번 새 공시를 확인해요(못 읽은 종목이 남으면 1시간마다 이어서). <b>정기보고서</b>는 분기마다 반영돼요.</p>",
      "하루 한 번 새 공시를 확인해요/(못 읽은 종목이 남으면 1시간마다 이어서). /정기보고서는 분기마다 반영돼요.");
    // 자리: 넓으면 옆으로 이어지고 사이가 벌어짐, 좁으면 안 들어가는 문장만 통째로 다음 줄 첫머리로
    const lay = (w) => p.evaluate((w) => new Promise((ok) => {
      const d = document.createElement("div"); d.style.cssText = `width:${w}px;font-size:12px`; d.innerHTML = "<p>비서 노트는 매일 저녁에 새로 써요. 확인 보고는 하루 두 번 와요. 종합 분석은 1시간마다 바뀌어요.</p>"; document.body.append(d);
      setTimeout(() => { const R = [...d.querySelectorAll(".psn")].map((x) => x.getBoundingClientRect()), L = d.getBoundingClientRect().left; const v = R.map((r, i) => [Math.round(r.left - L), i ? Math.round(r.left - R[i - 1].right) : 0, Math.round((r.top - R[0].top) / R[0].height), Math.round(r.height / R[0].height)]); d.remove(); ok(v); }, 40);
    }), w);
    let v3 = await lay(1200); assert.equal(v3.length, 3); assert.ok(v3.every((x) => x[2] === 0)); assert.ok(v3.slice(1).every((x) => x[1] > 10 && x[1] < 40), JSON.stringify(v3));
    v3 = await lay(420); assert.deepEqual(v3.map((x) => x[2]), [0, 0, 1]); assert.equal(v3[2][0], 0); assert.equal(v3[2][3], 1);
    // 작은 제목(2026-12-27): 줄 앞 굵은 말은 이름표, 길면 색 글자, 이미 색 글자인 줄은 속을 채움. 이름·숫자·문장 속 강조·표·카드 제목은 그대로
    const lab = (html) => p.evaluate((html) => new Promise((ok) => { const d = document.createElement("div"); d.innerHTML = html; document.body.append(d); const raw = d.textContent; setTimeout(() => { const b = d.querySelector("b"), r = [b.className, d.textContent === raw, getComputedStyle(b).color !== getComputedStyle(d).color]; d.remove(); ok(r); }, 40); }), html);
    assert.deepEqual(await lab("<p><b>함께 볼 점</b> 물가를 뺀 소비는 줄었어요.</p>"), ["lbk lbkt", true, true]);
    assert.deepEqual(await lab("<p>앞 줄이에요.<br><b>뺀 이유</b> 위험 신호가 확인됐어요.</p>"), ["lbk lbkt", true, true]);
    assert.deepEqual(await lab("<li><b>기관 매수가 배당락 뒤에도 남는지</b> 기관은 9거래일 연속 샀어요.</li>"), ["lbkc", true, true]);
    assert.deepEqual(await lab('<div class="evres"><div><p class="evwy"><b>이유</b> 에너지값이 한 달 새 내렸어요.</p></div></div>'), ["lbk lbks", true, true]);
    for (const t of ["<p><b>기관</b>은 사는 쪽이고 외국인은 파는 쪽이에요.</p>", "<p>오늘은 <b>기관</b> 매수가 많았어요.</p>", "<p><b>3.8%</b> 앞 달보다 조금 높아요.</p>", "<table><tr><td><b>반도체</b> 수출의 절반이에요.</td></tr></table>", '<div><b>기준금리 결정</b> <span class="trtag">공식 원문 확인 전</span><br>3.25%</div>', "<p data-nolbk><b>이유</b> 여기는 표시를 달아 뺐어요.</p>"]) assert.equal((await lab(t))[0], "", t);
    // 나누면 안 되는 곳: 소수·날짜·영어 줄임말·차례 표시·짧은 글·뺀 곳
    for (const t of ["기준일은 2026. 12. 24 이고 코스피는 5,251.33으로 0.53% 오른 채 마감했다고 해요", "가. 경영상의 주요계약 현황은 다음과 같고 금액은 백만원 단위로 적었어요", "올랐어요. 내렸어요."]) await is(`<p>${t}</p>`, t);
    const no = "문장이 끝났어도 나누지 않는 자리예요. 여기는 표시를 달아 뺐어요. 그대로 이어져요.";
    await is(`<p data-nosb>${no}</p>`, no);
    await is(`<p style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${no}</p>`, no);

    // 실제 화면: 탭마다 '업데이트 주기'의 모든 문장이 나뉘고, 다시 그려도 줄 표시가 겹치지 않음
    const tabs = await p.evaluate(() => [...new Set([...document.querySelectorAll("#side [data-c]")].map((e) => e.dataset.c))]);
    let total = 0;
    for (const c of tabs) for (let k = 0; k < 2; k++) {
      await p.evaluate((c) => document.querySelector(`[data-c="${c}"]`).click(), c); await p.waitForTimeout(k ? 60 : 300);
      const v = await p.evaluate(() => { const x = document.querySelector("#cyc .cycx"); return { n: document.querySelectorAll(".psn").length, nest: document.querySelectorAll(".psn > .psn:only-child").length, dup: document.querySelectorAll(".psg + .psg").length && [...document.querySelectorAll(".psg + .psg")].filter((e) => e.previousSibling === e.previousElementSibling).length,
        cyc: x ? [([...x.childNodes].filter((n) => n.tagName !== "SMALL").map((n) => n.textContent).join("").trim().match(/요\.\s+(?=\S)/g) || []).length, x.querySelectorAll(".psg").length] : null }; });
      total += v.n; assert.equal(v.dup + v.nest, 0, `${c}: 줄 표시가 겹쳐요`); if (v.cyc) assert.equal(v.cyc[1], v.cyc[0], `${c}: 업데이트 주기에 안 나뉜 문장이 있어요`);
    }
    assert.ok(total > 500, `줄을 바꾼 곳이 너무 적어요: ${total}`);

    // 감싼 이름이 화면의 다른 이름과 겹치지 않음(시세 표의 별 칸 폭이 줄었던 일)
    assert.ok(await p.evaluate(() => document.querySelector("#mkt td.st").getBoundingClientRect().width) > 50);
    assert.doesNotMatch(readFileSync(new URL("../docs/index.html", import.meta.url), "utf8").replace(/class="psg"/g, ""), /class="[^"]*\b(psn|psg)\b/);
    // 용어사전에도 같은 규칙
    await p.goto(base + "glossary.html"); await p.waitForSelector(".card"); await p.waitForTimeout(200);
    assert.ok(await p.evaluate(() => document.querySelectorAll(".card .psg").length) > 50);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
