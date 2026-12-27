// 회사 프로필 '항목별 인사이트' 화면·음성 회귀 테스트.   node --test tests/test_profile_deep.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const DIR = new URL("../docs/profile_deep/", import.meta.url), json = (f) => JSON.parse(readFileSync(new URL(f, DIR), "utf8"));
const IDX = json("index.json"), IDS = Object.keys(IDX.items), SHOT = process.env.SHOTS;
const co = (id, name) => { const [mk, code] = id.split(":"); return { mk, code, name, tags: ["감시"], sum: {}, events: [], src: {} }; };
const AI = { t: "2026-12-27T20:00:00+09:00", one_line: "시험 회사", products: [], new_items: [{ name: "옛 요약 품목", status: "준비" }], plants: { trend: "늘리는 중", text: "옛 공장 요약" }, ir: { text: "기업설명회를 했다" } };
const SPARE = "kr:999999";
const DATA = {
  "/profile.json": { updated: "2026-12-27T12:00:00Z", items: [...IDS.map((k) => co(k, IDX.items[k].name)), { ...co(SPARE, "차례전"), tags: ["발굴"] }] },
  "/profile_ai.json": { items: Object.fromEntries([...IDS, SPARE].map((k) => [k, AI])) },
};

test("회사 파일은 이름표(index)와 짝이 맞아요", () => {
  assert.deepEqual(readdirSync(DIR).filter((f) => f !== "index.json").sort(), IDS.map((k) => k.replace(":", "_") + ".json").sort());
});

const pick = async (p, id) => { const q = `#prf [data-psel="${id}"]`; await p.waitForSelector(q, { state: "attached" }); await p.evaluate((q) => document.querySelector(q).click(), q); };

test("항목별 인사이트 화면과 음성", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let block = false;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      if (block && path.startsWith("/profile_deep/kr")) throw 0;
      const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of SHOT ? [{ width: 1700, height: 2600 }, { width: 390, height: 3000 }] : [{ width: 1920, height: 1000 }, { width: 1300, height: 900 }, { width: 390, height: 844 }]) {
      block = false;
      const p = await browser.newPage({ viewport, deviceScaleFactor: SHOT ? 2 : 1 }), errors = [];
      await p.clock.setFixedTime(new Date("2026-12-27T15:00:00Z")); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.addInitScript(() => { localStorage.setItem("ptag", '"전체"'); });
      await p.goto(url);
      await p.waitForSelector('#filters [data-c="profile"]', { state: "attached" });
      await p.evaluate(() => document.querySelector('#filters [data-c="profile"]').click());
      await p.waitForSelector("#prf [data-psel]", { state: "attached" });
      for (const id of IDS) {
        const d = json(id.replace(":", "_") + ".json");
        await pick(p, id);
        await p.waitForFunction((n) => document.querySelector("#prf .pdeep .pdh h5")?.textContent === n, Object.values(d.sec).flat().find((c) => !c.na).title);
        await p.waitForTimeout(60);
        const r = await p.evaluate(() => {
          const q = (s) => [...document.querySelectorAll("#prf " + s)];
          return { sec: q(".pds").length, cards: q(".pdc").length, steps: q(".pdst").length, now: q(".pdst .now").length, tags: q(".pdt").length, jump: q("[data-pdj]").length,
            old: q(".pai").some((x) => /옛 (요약 품목|공장 요약)/.test(x.textContent)), ir: q(".pai").some((x) => /기업설명회를 했다/.test(x.textContent)), txt: q(".pdeep").map((x) => x.textContent).join(""),
            wide: document.documentElement.scrollWidth > innerWidth + 1, over: q(".pdeep *").filter((x) => x.scrollWidth > x.clientWidth + 2 && getComputedStyle(x).display !== "inline").map((x) => x.className || x.tagName), say: prfLines() };
        });
        const cards = Object.values(d.sec).flat(), full = cards.filter((c) => !c.na);
        assert.equal(r.sec, 7); assert.equal(r.jump, 7); assert.equal(r.cards, cards.length);
        assert.equal(r.steps, d.sec.plants.filter((c) => c.step != null).length); assert.equal(r.now, r.steps);
        assert.equal(r.tags, full.reduce((n, c) => n + c.facts.length, 0), "사실마다 확인 배지");
        assert.ok(!r.old && r.ir, "옛 한 줄 요약은 빼고 IR 은 남겨요");
        assert.ok(!/undefined|NaN|\[object|PENDING/.test(r.txt), id);
        assert.ok(!r.wide, `${id} ${viewport.width}`); assert.deepEqual(r.over, [], `${id} ${viewport.width}`);
        assert.ok(r.say.length > 10 && r.say.every((x) => typeof x === "string") && !/undefined|PENDING_SOURCE|resolved|확인 안 됨/.test(r.say.join(" ")), id);
        if (SHOT && id === "kr:457190") for (const k of ["plants", "new_items"]) await (await p.$("#pd-" + k)).screenshot({ path: `${SHOT}/${k}-${viewport.width}.png` });
      }
      // 아직 차례 전인 회사는 옛 요약과 함께 이유를 적어요
      await pick(p, SPARE);
      let t = await p.textContent("#prf .pai"); assert.match(t, /옛 공장 요약/); assert.match(t, /이 회사는 아직 정리 전/);
      // 파일을 못 받으면 '못 받았어요'라고 적어요
      block = true; await p.reload();
      await p.waitForSelector('#filters [data-c="profile"]', { state: "attached" });
      await p.evaluate(() => document.querySelector('#filters [data-c="profile"]').click());
      await p.waitForSelector("#prf [data-psel]", { state: "attached" });
      await pick(p, IDS.find((k) => k.startsWith("kr")));
      await p.waitForFunction(() => /항목별 인사이트를 못 받았어요/.test(document.querySelector("#prf .pai").textContent));
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
