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
DATA["/briefing.json"] = { updated: NOW, tabs: {}, advisor: { for: NOW, audio: "https://a.example/note.mp3" } };
DATA["/advisor.json"] = { updated: NOW, notes: [{ date: "2026-12-25", written: NOW, mood: "혼조", headline: "코스피가 올랐어요", summary: "코스피가 1퍼센트 올랐어요. 관리종목은 크게 내렸어요.", long: "금리는 내려가는 중이에요. 감시 종목은 쉬어 가요.",
  focus: [{ name: "금리 결정", why: "내일 나와요.", check: "금리를 볼게요" }, { name: "관리종목 공시", why: "관리종목은 새 공시가 있어요.", check: "공시를 볼게요" }, { name: "감시 종목 관리종목과 친구종목", why: "관리종목은 내렸어요. 친구종목은 올랐어요. 둘은 달라요.", check: "친구종목 수급을 볼게요." }],
  todo: [{ what: "환율을 확인할게요", how: "지표", due: "2026-12-28" }, { what: "관리종목 수급을 확인할게요", how: "수급", due: "2026-12-28" }], caution: ["달러가 강해요.", "관리종목은 거래가 적어요."],
  followup: [{ was: "관리종목 공시", now: "관리종목은 공시가 나왔어요.", verdict: "맞음" }, { was: "외국인 매수", now: "외국인이 샀어요.", verdict: "맞음" }],
  stocks: [{ id: "000001", name: "관리종목", text: "관리종목은 거래가 줄었어요.", check: "관리종목 거래량" }, { id: "000002", name: "친구종목", text: "친구종목은 거래가 늘었어요.", check: "친구종목 거래량" }], script: "보이토스예요. 관리종목이 내렸어요." }] };
const ck = (src, ref, name, ask, result) => ({ src, ref, name, ask, result, state: "확인함", t: NOW });
DATA["/checks_ai.json"] = { updated: NOW, items: { a: ck("advisor-focus", "2026-12-25", "금리 결정", "금리를 볼게요", "금리는 그대로예요."), b: ck("advisor-todo", "2026-12-25", "", "관리종목 수급을 확인할게요", "관리종목은 외국인이 팔았어요."),
  c: ck("advisor-stock", "000001", "관리종목", "관리종목 거래량", "거래량이 절반이에요."), d: ck("advisor-stock", "000002", "친구종목", "친구종목 거래량", "거래량이 두 배예요."), e: ck("discover", "kr:000009", "발굴회사", "수주를 봐요", "수주가 늘었어요.") } };
DATA["/profile.json"] = { updated: NOW, items: DATA["/ownership.json"].items.map((o) => ({ ...o, sum: {}, events: [] })) };
const track = { boss: [["000001", "관리종목"]], friend: [["000002", "친구종목"]], newbie: [] };
const rvw = { friend: [{ id: "kr:000004", name: "친구카드", d: "2026-12-25" }], newbie: [] };

test("아이디마다 자기 종목만", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let me = "boss", oldWorker = false, said = "", down = false;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (down && /^\/(review|review_ai|corrections)\.json$/.test(path)) { res.statusCode = 404; return res.end("not found"); }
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
    me = id; const p = await browser.newPage({ viewport }); p.errs = []; await p.addInitScript(() => localStorage.setItem("abseen", "1")); /* 첫 안내 팝업은 이미 본 것으로 */ p.on("pageerror", (e) => p.errs.push(e.message));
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
      // 비서 노트와 확인 보고: 시장 이야기는 함께, 종목 이야기는 자기 것만. 노트 음성도 관리자 mp3 를 쓰지 않아요
      await p.evaluate(() => document.querySelector("#brmodal [data-brclose]").click());
      t = await p.go("advisor", "#adv", mine + "은 거래가"); assert.ok(["코스피가 1퍼센트", "금리 결정", "환율을 확인", "달러가 강해요", "외국인이 샀어요", "금리는 그대로예요", "수주가 늘었어요"].every((x) => t.includes(x)), t);
      assert.equal(t.includes(`${not}은 거래가 ${id === "boss" ? "늘" : "줄"}었어요`), false, t); assert.equal(t.includes(id === "boss" ? "거래량이 두 배" : "거래량이 절반"), false, t); assert.ok(t.includes(id === "boss" ? "거래량이 절반" : "거래량이 두 배"), t);
      if (id === "friend") assert.ok(!t.includes("관리종목") && !t.includes("감시 종목은 쉬어") && !t.includes("둘은 달라요") && t.includes("친구종목은 올랐어요"), t); else assert.ok(t.includes("관리종목은 크게 내렸어요") && t.includes("관리종목은 외국인이 팔았어요"), t);
      said = ""; const nmp = p.waitForRequest((r) => /note\.mp3/.test(r.url()), { timeout: 4000 }).then(() => true, () => false);
      await p.evaluate(() => document.querySelector("[data-brtxt]").click()); await p.waitForSelector("#brmodal [data-brnote]"); await p.evaluate(() => document.querySelector("#brmodal [data-brnote]").click());
      assert.equal(await nmp, id === "boss"); if (id === "friend") assert.ok(said.includes("친구종목은 거래가 늘었어요") && !said.includes("관리종목"), said);
      assert.deepEqual(p.errs, []); await p.close();
    }
    // 아무것도 안 넣은 새 아이디: 다른 사람 종목 대신 안내
    let p = await open("newbie");
    let t = await p.go("own", "#own", "내 감시 종목이 없어요"); assert.ok(!t.includes("관리종목") && !t.includes("친구종목"), t);
    t = await p.go("advisor", "#adv", "아직 감시하는 종목이 없어요"); assert.ok(t.includes("코스피가 1퍼센트") && !t.includes("관리종목") && !t.includes("친구종목"), t);
    t = await p.go("review", "#rvw", "아직 내 관찰 카드가 없어요"); assert.ok(!t.includes("관리카드") && !t.includes("친구카드"), t);
    await p.evaluate(() => document.querySelector("[data-rvadd]").click()); await p.waitForSelector("#rvq"); await p.fill("#rvq", "SK하이닉스"); await p.evaluate(() => document.querySelector("#rvres [data-rvpick]").click());
    await p.waitForFunction(() => /새로 지켜볼 회사.*SK하이닉스/.test(document.querySelector("#rvw .rvpend")?.textContent)); assert.deepEqual(p.errs, []); await p.close();
    // 워커가 자료 파일을 못 줄 때: '없어요'가 아니라 '못 받았어요', 다시 받으면 카드가 돌아오고, 저장소에서 바로 받을 수 있으면 그대로 보임
    down = true; p = await open("boss"); t = await p.go("review", "#rvw", "자료를 아직 받지 못했어요"); assert.ok(!t.includes("0곳") && !t.includes("카드가 없어요") && !(await p.$("[data-rvadd]")), t);
    down = false; await p.evaluate(() => document.querySelector("[data-rvretry]").click()); await p.waitForFunction(() => document.querySelector("#rvw .rvgrid")?.textContent.includes("관리카드")); assert.deepEqual(p.errs, []); await p.close();
    down = true; p = await open("boss"); const asked = []; await p.route(/^https:\/\/raw\.githubusercontent\.com\//, (r) => { const u = new URL(r.request().url()), f = u.pathname.split("/docs")[1]; asked.push(u.pathname); return DATA[f] ? r.fulfill({ json: DATA[f], headers: { "access-control-allow-origin": "*" } }) : r.abort(); });
    t = await p.go("review", "#rvw", "관찰 카드 1곳"); assert.ok(t.includes("관리카드")); assert.ok(asked.some((x) => x.endsWith("/main/docs/review_ai.json")) && asked.some((x) => x.endsWith("/data/docs/review.json")) && !asked.some((x) => x.includes("api/")), asked.join()); assert.deepEqual(p.errs, []); await p.close(); down = false;
    // 워커를 아직 바꾸지 않았을 때는 예전처럼 함께 보고, 넣고 빼는 단추는 없음
    oldWorker = true; p = await open("friend"); await p.go("review", "#rvw .rvgrid", "관리카드"); assert.equal(await p.$("[data-rvadd]"), null); assert.deepEqual(p.errs, []);
  } finally { await browser.close(); server.close(); }
});
