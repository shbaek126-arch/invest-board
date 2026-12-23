// 용어사전 검색·양방향 연결·화면 약속 회귀 테스트.   node --test tests/test_glossary.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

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

test("화면: 용어를 눌러도 페이지를 옮기지 않고, 자료 주소는 사이트와 저장소 양쪽에서 맞다", () => {
  const html = read("docs/glossary.html");
  assert.doesNotMatch(html, /location\s*(\.href\s*)?=[^=]|location\.(assign|replace|reload)|\?term=/);
  assert.match(html, /history\.pushState/);
  const path = html.match(/fetch\("([^"]+)"\)/)[1];
  assert.equal(new URL(path, "https://example.com/glossary.html").pathname, "/data/glossary.json"); // 워커는 docs/ 를 뿌리로 보여 줘요
  assert.equal(new URL(path, "https://example.com/docs/glossary.html").pathname, "/docs/data/glossary.json");
  assert.match(read("docs/index.html"), /href="\.\/glossary\.html"/);
});
