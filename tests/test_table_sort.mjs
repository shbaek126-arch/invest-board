// 표 머리글 정렬·읽는 법 화면 회귀 테스트.   node --test tests/test_table_sort.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

// 견본 종목 발굴 자료: PER 이 없는 회사, 원화·달러가 섞인 시가총액
const co = (id, name, mk, cap, per, score) => ({ id, code: id.split(":")[1], name, mk, market: mk === "kr" ? "KOSPI" : "NYSE", sector: "시험", cap, score, tags: [], checks: [{ s: 5, k: "peg", t: "PEG", ok: true, v: "1", need: "", hard: false }], insight: {}, fin: { years: [], ni: [100, 80] }, metrics: { per, per_band: [5, 20, 10], rev_cagr: score / 2, opm: 10, roe_list: [12, 13, 14] } });
const DISC = { version: "2.0", updated: "2026-12-23T00:00:00Z", funnel: {}, rules: [], near: [], hold: [], passed: [co("kr:000001", "가", "kr", 5e11, 12, 90), co("us:BBB", "나", "us", 3e9, 8.5, 80), co("kr:000002", "다", "kr", 9e12, null, 70), co("kr:000003", "라", "kr", 4e11, 30.1, 60)] };

test("표 정렬", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = path === "/discover.json" ? JSON.stringify(DISC) : path === "/discover_ai.json" ? '{"items":{}}' : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ viewport: { width: 1300, height: 900 } });
    const errors = []; p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(`http://127.0.0.1:${server.address().port}/index.html`);
    const open = async () => { await p.waitForSelector('[data-c="discover"]'); await p.evaluate(() => document.querySelector('[data-c="discover"]').click()); await p.waitForSelector("table[data-sk=ds] .rgnow"); };
    await open();
    const names = () => p.evaluate(() => [...document.querySelectorAll("table[data-sk=ds] tbody tr")].map((r) => r.querySelector("b").firstChild.textContent.trim()).join(""));
    const cap = () => p.evaluate(() => document.querySelector("table[data-sk=ds] .rgnow").textContent);
    const head = (k) => p.evaluate((k) => document.querySelector(`table[data-sk=ds] th[data-k=${k}] button`).click(), k);

    // 처음은 정량 점수 순. 단추로 PER 낮은 순, 자료 없음(다)은 맨 아래, 설명도 함께 바뀜
    assert.equal(await names(), "가나다라");
    assert.match(await cap(), /정량 점수/);
    await p.click('[data-srtk="ds|per|1"]');
    assert.equal(await names(), "나가라다");
    assert.match(await cap(), /PER.*낮은 순으로 보면.*조심할 점/s);
    assert.equal(await p.getAttribute('[data-srtk="ds|per|1"]', "aria-pressed"), "true");
    // 머리글: 큰 순 → 작은 순 → 처음 순서. 자료 없음은 큰 순에서도 맨 아래
    await head("score"); await head("per");
    assert.equal(await names(), "라가나다");
    await head("per"); assert.equal(await names(), "나가라다");
    await head("per"); assert.equal(await names(), "가나다라");
    // 새로 열어도 고른 정렬이 남음
    await head("per"); await p.reload(); await open();
    assert.equal(await names(), "라가나다");
    // 화면을 다시 그려도(회사 누르기) 남고, 조건마다 읽는 법이 있음
    await p.evaluate(() => document.querySelector("table[data-sk=ds] tr.wsr").click());
    assert.equal(await names(), "라가나다");
    assert.match(await p.textContent(".dsdet .rgck"), /PER을 이익 성장률로/);
    assert.match(await p.textContent(".dsdet .rgd"), /지난 5년 범위\(5~20배\)보다 높아요/);

    // 글자 읽기: 단위·부호·방향 말·날짜·합계 줄·펼친 줄
    const order = (cells, extra = "") => p.evaluate(([cells, extra]) => new Promise((ok) => {
      const t = document.createElement("table"); t.className = "srt"; t.dataset.sk = "t" + Math.random();
      t.innerHTML = `<thead><tr><th>이름</th><th>값</th></tr></thead><tbody>${cells.map((c, i) => `<tr><td>${i}</td><td>${c}</td></tr>${extra && i === 0 ? extra : ""}`).join("")}</tbody>`;
      document.body.append(t);
      setTimeout(() => { t.querySelectorAll(".srtx")[1].click(); ok([...t.tBodies[0].rows].map((r) => r.className === "det" ? "d" : r.cells[0].textContent).join("")); }, 30);
    }), [cells, extra]);
    assert.equal(await order(["9,000억", "1.2조", "-3조", "-"]), "1023");
    assert.equal(await order(["1조 2,000억원", "1조 9,000억원", "8,000억원"]), "102");
    assert.equal(await order(["3일 매도", "2일 매수", "5일 매수", "7일 매도"]), "2103");
    assert.equal(await order(["−$14만", "+$2,000", "$3.1억"]), "210");
    assert.equal(await order(["26-01-13", "25-12-31", "26-02-01"]), "201");
    assert.equal(await order(["▼ 2.1%", "▲ 0.5%", "▼ 0.3%"]), "120");
    assert.equal(await order(["10건", "30건", "20건"], '<tr class="det"><td colspan="2">펼친 내용</td></tr>'), "120d");
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
