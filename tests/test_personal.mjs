// 아이디마다 자기 종목만 보이는지 화면 회귀 테스트 (2026-12-25).   node --test tests/test_personal.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-25T03:00:00Z";
const wi = (id, name, adm) => ({ id, name, type: "kr", status: "current", chg: { "1d": 1 }, trend: {}, signals: [], disc: [], chart: [], cfg: { id, type: "kr", name, ...(adm ? { adm: true } : {}) } });
const own = (code, name, tags) => ({ mk: "kr", code, name, tags, notes: [], dart: "https://dart.fss.or.kr/" });
const card = (name, code) => ({ name, mk: "kr", code, theme: "t", status: "관찰", why: "까닭", now: "지금", buy_if: [], quit_if: [], log: [] });
const ag = (id, name) => ({ id, name, d: "2027-01-20", prec: "day", guess: false, t: name + " 일정", note: "", source_url: "https://a.example/" });
const DATA = {
  "/watch.json": { updated: NOW, start: "2026-12-04", items: [wi("000001", "관리종목", true), wi("000002", "친구종목")] },
  "/ownership.json": { updated: NOW, items: [own("000001", "관리종목", ["감시"]), own("000002", "친구종목", ["감시"]), own("000003", "관리카드", ["검토"]), own("000004", "친구카드", ["검토"]), own("000005", "시총상위", ["수급"])] },
  "/review.json": { updated: NOW, items: [], watch: [], hold: [] },
  "/review_ai.json": { themes: [], cards: { "kr:000003": card("관리카드", "000003"), "kr:000004": card("친구카드", "000004") }, hid: { "kr:000004": "" }, others: ["kr:000004"], swaps: [{ d: "2026-12-23", mk: "kr", out: { name: "옛카드" }, in: { name: "관리카드" }, kind: "quit", out_why: "", in_why: "" }] },
  "/agenda.json": { updated: NOW, items: [ag("market", "시장 공통"), ag("000001", "관리종목"), ag("000002", "친구종목"), ag("000003", "관리카드"), ag("000004", "친구카드")] },
  "/now_brief.json": { updated: NOW, audio: "https://a.example/now.mp3", marks: [0, 1, 2], sections: [{ h: "① 장 상황과 지수", text: "장 이야기." }, { h: "② 보유·감시 종목", text: "관리종목 이야기." }, { h: "③ 체크포인트", text: "오늘 브리핑은 여기까지예요." }],
    items: [["000002", "친구종목", "친구종목은 하루에 5% 올랐어요."], ["000001", "관리종목", null]] },
};
DATA["/profile.json"] = { updated: NOW, items: DATA["/ownership.json"].items.map((o) => ({ ...o, sum: {}, events: [] })) };
const track = { boss: [["000001", "관리종목"]], friend: [["000002", "친구종목"]], newbie: [] };
const rvw = { friend: [{ id: "kr:000004", name: "친구카드", d: "2026-12-25" }], newbie: [] };

test("아이디마다 자기 종목만", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let me = "boss", oldWorker = false, said = "";
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: me, admin: me === "boss" });
    if (path === "/api/track") return js({ start: "2026-12-04", current: track[me].map(([id, name]) => ({ id, name, type: "kr", since: "2026-12-04" })), past: [] });
    if (path === "/api/tts") { let b = ""; req.on("data", (x) => (b += x)); req.on("end", () => { said += b; res.statusCode = 500; res.end(); }); return; }
    if (path === "/api/review" && !oldWorker) {
      if (req.method === "GET") return js(me === "boss" ? { admin: true } : { list: rvw[me], past: [] });
      let b = ""; req.on("data", (x) => (b += x)); req.on("end", () => { const r = JSON.parse(b); js({ ok: true, list: [...rvw[me], { id: r.id, name: r.name, d: "2026-12-25" }], past: [] }); }); return;
    }
    try { const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  const open = async (id, viewport = { width: 1600, height: 950 }) => {
    me = id; const p = await browser.newPage({ viewport }); p.errs = []; p.on("pageerror", (e) => p.errs.push(e.message));
    await p.clock.setFixedTime(new Date(NOW)); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(url); await p.waitForFunction(() => document.querySelector("#acct")?.textContent.includes("👤") && document.querySelector(`#filters [data-c="own"]`));
    p.go = async (c, box, want) => { await p.evaluate((c) => document.querySelector(`#filters [data-c="${c}"]`).click(), c); await p.waitForFunction(([b, w]) => document.querySelector(b)?.textContent.includes(w), [box, want], { timeout: 15000 }); return p.textContent(box); };
    return p;
  };
  try {
    for (const [id, mine, not, mc, nc] of [["boss", "관리종목", "친구종목", "관리카드", "친구카드"], ["friend", "친구종목", "관리종목", "친구카드", "관리카드"]]) {
      const p = await open(id, id === "friend" ? { width: 390, height: 844 } : undefined);
      let t = await p.go("own", "#own .otw", mine); assert.ok(!t.includes(not), t);
      await p.evaluate(() => document.querySelector('[data-otag="전체"]').click()); t = await p.textContent("#own .otw");
      assert.ok(t.includes(mine) && t.includes("시총상위") && t.includes(mc) && !t.includes(not) && !t.includes(nc), t);
      t = await p.go("profile", "#prf .otw", mine); assert.ok(!t.includes(not), t);
      t = await p.go("track", ".agbox", mine + " 일정"); assert.ok(t.includes("시장 공통") && !t.includes(not) && !t.includes(mc) && !t.includes("보드 전체"), t);
      await p.evaluate(() => document.querySelector('[data-agall="1"]').click()); await p.waitForFunction((m) => document.querySelector(".agbox").textContent.includes(m), mc);
      t = await p.textContent(".agbox"); assert.ok(!t.includes(not) && !t.includes(nc), t);
      t = await p.go("review", "#rvw .rvgrid", mc); assert.ok(!t.includes(nc), t);
      t = await p.textContent("#rvw"); assert.ok(t.includes("관찰 카드 1곳") && t.includes("지켜볼 회사 추가")); assert.equal(t.includes("옛카드"), id === "boss");
      await p.go("advisor", "body", "보이토스"); await p.evaluate(() => document.querySelector("[data-brtxt]").click()); await p.waitForSelector("#brmodal .brmb"); t = await p.textContent("#brmodal .brmb");
      assert.ok(id === "boss" ? t.includes("관리종목 이야기") : t.includes("② 내 감시 종목") && t.includes("친구종목은 하루에 5% 올랐어요") && !t.includes("관리종목"), t);
      // 듣기: 다른 아이디는 관리자 mp3 를 받지 않고 자기 글로 음성을 만들어요
      const mp3 = p.waitForRequest((r) => /now\.mp3/.test(r.url()), { timeout: 4000 }).then(() => true, () => false); said = "";
      await p.evaluate(() => document.querySelector("#brmodal [data-brief]").click());
      assert.equal(await mp3, id === "boss"); if (id === "friend") assert.ok(said.includes("친구종목") && !said.includes("관리종목"), said);
      assert.deepEqual(p.errs, []); await p.close();
    }
    // 아무것도 안 넣은 새 아이디: 다른 사람 종목 대신 안내
    let p = await open("newbie");
    let t = await p.go("own", "#own", "내 감시 종목이 없어요"); assert.ok(!t.includes("관리종목") && !t.includes("친구종목"), t);
    t = await p.go("review", "#rvw", "아직 내 관찰 카드가 없어요"); assert.ok(!t.includes("관리카드") && !t.includes("친구카드"), t);
    await p.evaluate(() => document.querySelector("[data-rvadd]").click()); await p.waitForSelector("#rvq"); await p.fill("#rvq", "SK하이닉스"); await p.evaluate(() => document.querySelector("#rvres [data-rvpick]").click());
    await p.waitForFunction(() => /새로 지켜볼 회사.*SK하이닉스/.test(document.querySelector("#rvw .rvpend")?.textContent)); assert.deepEqual(p.errs, []); await p.close();
    // 워커를 아직 바꾸지 않았을 때는 예전처럼 함께 보고, 넣고 빼는 단추는 없음
    oldWorker = true; p = await open("friend"); await p.go("review", "#rvw .rvgrid", "관리카드"); assert.equal(await p.$("[data-rvadd]"), null); assert.deepEqual(p.errs, []);
  } finally { await browser.close(); server.close(); }
});
