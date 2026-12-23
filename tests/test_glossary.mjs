// 용어사전 검색·양방향 연결·화면 약속 회귀 테스트.   node --test tests/test_glossary.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
// docs/glossary.js 는 확장자가 .js 인 모듈이라 글로 읽어서 불러와요
const { GlossaryEngine } = await import("data:text/javascript;base64," + Buffer.from(read("docs/glossary.js")).toString("base64"));
const data = JSON.parse(read("docs/data/glossary.json"));
const engine = new GlossaryEngine(data.terms);

test("정방향만 적힌 연결이 상대 쪽에서 역방향으로 나온다", () => {
  const e = new GlossaryEngine([
    { id: "a", term: "가", network_edges: [{ target_id: "b", relation: "선행", note: "가가 먼저" }], related: ["c"] },
    { id: "b", term: "나", network_edges: [], related: [] },
    { id: "c", term: "다", network_edges: [], related: [], inline_refs: { summary: [{ start: 0, end: 1, text: "나", id: "b" }] }, summary: "나" },
  ]);
  assert.deepEqual(e.connections("b").forward, []);
  assert.deepEqual(e.connections("b").reverse, [{ id: "a", term: "가", via: "network_edges", relation: "후행", note: "가가 먼저" }]);
  assert.deepEqual(e.connections("c").reverse.map((l) => [l.id, l.via]), [["a", "related"]]);
  assert.deepEqual(e.connections("없음"), { forward: [], reverse: [] });
});

test("실제 자료: 역방향은 network_edges·related 를 뒤집은 것과 똑같고, 본문 링크는 섞이지 않는다", () => {
  const want = new Map(data.terms.map((t) => [t.id, []]));
  for (const t of data.terms) {
    for (const e of t.network_edges) want.get(e.target_id).push(`network_edges:${t.id}`);
    for (const r of t.related) want.get(r).push(`related:${t.id}`);
  }
  let inlineOnly = 0;
  for (const t of data.terms) {
    const got = engine.connections(t.id).reverse.map((l) => `${l.via}:${l.id}`);
    assert.deepEqual(got.sort(), want.get(t.id).sort(), t.id);
  }
  for (const t of data.terms) for (const refs of Object.values(t.inline_refs)) for (const r of refs) {
    if (!engine.connections(r.id).reverse.some((l) => l.id === t.id)) inlineOnly++;
  }
  assert.ok(inlineOnly > 0, "본문에만 나온 용어가 역방향에 안 들어간 예가 있어야 시험이 뜻이 있어요");
});

test("검색: 이름 먼저, 새 칸의 글도 찾고, 초성·여러 낱말도 된다", () => {
  const ids = (query) => engine.search({ query }).map((t) => t.id);
  assert.equal(ids("RSI")[0], "rsi-14");
  assert.equal(ids("금리")[0], "interest-rate");
  assert.ok(ids("ㄱㅈㄱㄹ").includes("base-rate"));
  assert.ok(ids("와일더").includes("rsi-14"), "regime_bands.basis_note");
  assert.ok(ids("숏커버링").length > 0);
  const one = data.terms.find((t) => t.id === "rsi-14");
  for (const text of [one.transmission[0].trigger, one.cross_checks[0].diverging_meaning, one.network_edges[0].note, one.co_watch[0].why, one.tags[0]]) {
    assert.ok(ids(text).includes("rsi-14"), text);
  }
});

test("검색: 붙여 써도 찾고, 대표 용어가 먼저 나온다", () => {
  const ids = (query) => engine.search({ query }).map((t) => t.id);
  const lost = [];
  for (const t of data.terms) for (const n of [t.term, ...t.aliases]) {
    if (!ids(n).includes(t.id) || !ids(n.replace(/\s+/g, "")).includes(t.id)) lost.push(n);
  }
  assert.deepEqual(lost, []);
  // 괄호 앞 이름을 그대로 치면 그 용어가 맨 앞
  for (const t of data.terms) assert.equal(ids(t.term.replace(/\([^)]*\)/g, "").trim())[0], t.id, t.term);
  assert.equal(ids("PER")[0], "per");
  // 결과가 없을 때만 조사·물음표를 떼고, 붙은 두 낱말을 나눠 봐요
  assert.equal(ids("기준금리란?")[0], "base-rate");
  assert.ok(ids("미국금리").length > 0);
  assert.deepEqual(ids("쀍쀍쀍"), []);
  assert.deepEqual(ids("???"), []);
  // 띄어쓰기를 넘어 우연히 붙은 글자는 짧은 말에 걸리지 않아요
  const e = new GlossaryEngine([{ id: "x", term: "보기", summary: "현금 리스크" }]);
  assert.equal(e.search({ query: "금리" }).length, 0);
});

test("검색: 본문에 띄어 쓴 말을 세 글자로 붙여 써도 찾되, 평소 검색에는 섞이지 않는다", () => {
  const e = new GlossaryEngine([{ id: "a", term: "가나", summary: "새 일감이 늘어요" }, { id: "b", term: "다라", summary: "평가의견과 매수청구" }, { id: "c", term: "과매수" }]);
  const ids = (query) => e.search({ query }).map((t) => t.id);
  assert.deepEqual(ids("새일감"), ["a"]);
  assert.deepEqual(ids("과매수"), ["c"]);
  assert.deepEqual(ids("견과매"), [], "낱말 가운데서 시작하는 우연한 글자");
  assert.deepEqual(ids("a.*"), []);
});

test("연결: 정방향에는 원래 network_edges 의 자리(_idx)가 있다", () => {
  const e = new GlossaryEngine([
    { id: "a", term: "가", network_edges: [{ target_id: "없음", note: "같은 글" }, { target_id: "b", relation: "선행", note: "같은 글" }, { target_id: "b", relation: "동행", note: "같은 글" }] },
    { id: "b", term: "나" },
  ]);
  assert.deepEqual(e.connections("a").forward.map((l) => l._idx), [1, 2]);
  assert.ok(e.connections("b").reverse.every((l) => !("_idx" in l)));
  for (const t of data.terms) for (const l of engine.connections(t.id).forward) {
    if (l.via === "network_edges") assert.equal(t.network_edges[l._idx].note, l.note);
  }
  assert.match(read("docs/glossary.html"), /network_edges\.\$\{l\._idx\}\.note/);
});

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 아래 화면 시험을 건너뛰어요 */ }

test("화면(브라우저): 이어 열고 새로고침해도 뒤로·닫기가 사전 안에 머문다", { skip: chromium ? false : "playwright 없음" }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = path === "/before" ? "<title>앞 화면</title>" : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/html"}; charset=utf-8`);
      res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(15000);
    const state = () => page.evaluate(() => ({ path: location.pathname, open: !document.getElementById("drawer").hidden, step: history.state?.depth || 0 }));
    const settle = (step) => page.waitForFunction((n) => (history.state?.depth || 0) === n && document.getElementById("drawer").hidden === (n === 0), step);
    const next = () => page.evaluate(() => {
      const now = history.state.glossary.at(-1);
      [...document.querySelectorAll("#dbody [data-term]")].find((b) => b.dataset.term !== now).click();
    });
    const start = async () => {
      await page.goto(`${base}/before`);
      await page.goto(`${base}/glossary.html`);
      await page.locator(".card .t").first().click();
      await next();
      assert.deepEqual(await state(), { path: "/glossary.html", open: true, step: 2 });
      await page.reload();
      await settle(2);
    };
    const closed = { path: "/glossary.html", open: false, step: 0 };

    // 출처에 적힌 원문 주소는 새 창 링크로 보여요
    await page.goto(`${base}/glossary.html?q=${encodeURIComponent("서킷브레이커")}`);
    const link = page.locator(".card", { hasText: "서킷브레이커" }).locator(".foot a").first();
    assert.match(await link.getAttribute("href"), /^https:\/\/global\.krx\.co\.kr\/\S+\.jsp$/);
    assert.equal(await link.getAttribute("target"), "_blank");

    // 카드를 펼치지 않아도 예시가 보여요
    await page.goto(`${base}/glossary.html?q=PER`);
    const ex = page.locator('.card[data-id="per"] .ex');
    assert.match(await ex.innerText(), /예시[\s\S]*PER 10[\s\S]*낮은 편[\s\S]*PER 30[\s\S]*높은 편/);
    assert.ok(await ex.isVisible());

    await start();
    await page.click("#dclose");
    await settle(0);
    await page.waitForTimeout(200);
    assert.deepEqual(await state(), closed, "새로고침 → 닫기");
    assert.equal(await page.evaluate(() => document.activeElement.id), "q", "누른 자리가 없으면 검색창으로");

    await start();
    await page.click("#dback");
    await settle(1);
    await page.click("#dback");
    await settle(0);
    await page.waitForTimeout(200);
    assert.deepEqual(await state(), closed, "새로고침 → 뒤로 두 번");

    // 브라우저가 남기는 기록(50개쯤)보다 오래 이어 봐도 닫혀요
    await page.locator(".card .t").first().click();
    for (let i = 0; i < 59; i++) await next();
    assert.equal((await state()).step, 60);
    await page.click("#dclose");
    await settle(0);
    assert.deepEqual(await state(), closed, "60단계 → 닫기");
  } finally {
    await browser.close();
    server.close();
  }
});

test("화면: 용어를 눌러도 페이지를 옮기지 않고, 자료 주소는 사이트와 저장소 양쪽에서 맞다", () => {
  const html = read("docs/glossary.html");
  assert.doesNotMatch(html, /location\s*(\.href\s*)?=[^=]|location\.(assign|replace|reload)|\?term=/);
  assert.match(html, /history\.pushState/);
  const path = html.match(/fetch\("([^"]+)"\)/)[1];
  assert.equal(new URL(path, "https://example.com/glossary.html").pathname, "/data/glossary.json"); // 워커는 docs/ 를 뿌리로 보여 줘요
  assert.equal(new URL(path, "https://example.com/docs/glossary.html").pathname, "/docs/data/glossary.json");
  assert.match(read("docs/index.html"), /f\.src="\.\/glossary\.html"/);
});
