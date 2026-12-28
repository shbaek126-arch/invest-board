// 로그인 잠금·KV 백업 회귀 테스트 (2026-12-22). 네트워크 없음, D1 은 node 안의 SQLite 로 흉내 내요.
//   node --test tests/test_worker_auth.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "wk-"));
let seq = 0;
async function worker() { // 매번 새로 불러와 서버 메모리가 섞이지 않게
  const f = path.join(dir, `w${seq++}.mjs`);
  fs.copyFileSync(path.join(ROOT, "relay", "worker.js"), f);
  return (await import(pathToFileURL(f))).default;
}
globalThis.fetch = async () => new Response("{}", { status: 404 });
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...a) => realSetTimeout(fn, Math.min(ms || 0, 1), ...a); // 틀렸을 때 기다리는 시간 건너뛰기

function d1() {
  const db = new DatabaseSync(":memory:");
  const st = (sql, args = []) => {
    const run = () => { const s = db.prepare(sql.replace(/\?(\d+)/g, "@p$1")); const o = {}; args.forEach((v, i) => { if (sql.includes("?" + (i + 1))) o["p" + (i + 1)] = v; }); return args.length ? s.all(o) : s.all(); };
    return { bind: (...a) => st(sql, a), run: async () => run(), first: async () => run()[0] ?? null, all: async () => ({ results: run() }), _run: run };
  };
  return { raw: db, prepare: (q) => st(q), batch: async (L) => { db.exec("BEGIN"); try { L.forEach((s) => s._run()); db.exec("COMMIT"); } catch (e) { db.exec("ROLLBACK"); throw e; } } };
}
function kv(init = {}) {
  const m = new Map(Object.entries(init)), puts = [];
  return { m, puts, get: async (k, t) => { const v = m.get(k); return v === undefined ? null : t === "json" ? JSON.parse(v) : v; },
    put: async (k, v) => { puts.push(k); m.set(k, v); }, delete: async (k) => { m.delete(k); },
    list: async ({ prefix }) => ({ keys: [...m.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })), list_complete: true }) };
}
const B = "https://board.test";
const env = (o = {}) => ({ USERS: kv(), ADMIN_ID: "boss", ADMIN_PASSWORD: "right-password", CRYPTO_DB: d1(), ...o });
const login = (W, E, id, pw, ip = "1.1.1.1") => W.fetch(new Request(B + "/login", { method: "POST", headers: { "CF-Connecting-IP": ip }, body: new URLSearchParams({ id, pw }) }), E);
const cookie = (r) => r.headers.get("set-cookie").split(";")[0];
const api = (W, E, c, p, method = "GET", body) => W.fetch(new Request(B + p, { method, headers: { Cookie: c, Origin: B, "Content-Type": "application/json" }, body: body && JSON.stringify(body) }), E);

for (const [name, o] of [["D1", {}], ["D1 없음(메모리)", { CRYPTO_DB: undefined }]]) {
  test(`같은 곳에서 10번 틀리면 맞는 비밀번호도 잠금 · ${name}`, async () => {
    const W = await worker(), E = env(o);
    for (let i = 0; i < 10; i++) assert.equal((await login(W, E, "boss", "bad" + i)).status, 401);
    assert.equal((await login(W, E, "boss", "right-password")).status, 429);
    assert.equal((await login(W, E, "boss", "right-password", "2.2.2.2")).status, 303, "다른 곳에서는 들어올 수 있음");
    assert.equal(E.USERS.puts.length, 0, "KV 쓰기 한도를 쓰지 않음");
  });
}
test("여러 곳에서 같은 아이디를 30번 틀리면 잠금, 15분 뒤 풀림", async () => {
  const W = await worker(), E = env();
  for (let i = 0; i < 30; i++) await login(W, E, "boss", "bad", "10.0.0." + i);
  assert.equal((await login(W, E, "boss", "right-password", "9.9.9.9")).status, 429);
  E.CRYPTO_DB.raw.exec("UPDATE login_fail SET at = at - 901000");
  assert.equal((await login(W, E, "boss", "right-password", "9.9.9.9")).status, 303);
});
test("맞게 들어오면 틀린 횟수를 지우고, 접속 주소를 그대로 적지 않음", async () => {
  const W = await worker(), E = env();
  for (let i = 0; i < 5; i++) await login(W, E, "boss", "bad");
  assert.ok(!JSON.stringify(E.CRYPTO_DB.raw.prepare("SELECT k FROM login_fail").all()).includes("1.1.1.1"));
  assert.equal((await login(W, E, "boss", "right-password")).status, 303);
  assert.equal(E.CRYPTO_DB.raw.prepare("SELECT COUNT(*) AS n FROM login_fail").get().n, 0);
});
test("하루 한 번 백업, 값은 화면에 안 보이고, 되살리기와 되돌리기", async () => {
  const W = await worker(), E = env();
  const jobs = [], cron = async () => { await W.scheduled({ scheduledTime: Date.parse("2026-12-22T01:00:00Z") }, E, { waitUntil: (p) => jobs.push(p) }); await Promise.allSettled(jobs); };
  const c = cookie(await login(W, E, "boss", "right-password"));
  assert.equal((await api(W, E, c, "/api/users", "POST", { id: "friend", pw: "friend-pass" })).status, 200);
  const fc = cookie(await login(W, E, "friend", "friend-pass"));
  const secret = { ok: true, pos: { "005930": { q: 777, a: 88888 } } };
  await api(W, E, fc, "/api/vpf", "PUT", secret);
  E.USERS.m.set("tts:x", "음성");
  await cron(); await cron();
  const rows = E.CRYPTO_DB.raw.prepare("SELECT k FROM kv_backup ORDER BY k").all().map((r) => r.k);
  assert.deepEqual(rows, ["user:friend", "vpf:friend"], "음성 캐시는 빼고 한 번만");
  assert.equal((await api(W, E, fc, "/api/backup")).status, 403, "관리자만");
  const txt = await (await api(W, E, c, "/api/backup")).text();
  assert.ok(txt.includes("friend") && !txt.includes("88888") && !txt.includes("pbkdf2"), txt);
  const day = JSON.parse(txt).days[0].day;
  // 계정을 실수로 지웠다가 되살리기
  await api(W, E, c, "/api/users/friend", "DELETE");
  assert.equal((await api(W, E, c, "/api/backup", "POST", { id: "friend", day })).status, 200);
  assert.equal((await api(W, E, fc, "/api/me")).status, 401, "지우기 전 로그인은 되살아나지 않음");
  const fc2 = cookie(await login(W, E, "friend", "friend-pass"));
  assert.ok(JSON.stringify(await (await api(W, E, fc2, "/api/vpf")).json()).includes("88888"));
  assert.ok(E.USERS.m.get("vpf:friend").includes("88888"));
  // 있는 계정이면 비밀번호는 옛 값으로 안 돌아가고, 지금 값은 따로 남음
  await api(W, E, c, "/api/users/friend", "POST", { pw: "new-pass-99" });
  await api(W, E, c, "/api/backup", "POST", { id: "friend", day });
  assert.equal((await login(W, E, "friend", "new-pass-99")).status, 303);
  assert.ok((await (await api(W, E, c, "/api/backup")).json()).days.some((d) => d.day.startsWith("되살리기 전")));
  assert.equal((await api(W, E, c, "/api/backup", "POST", { id: "none", day })).status, 404);
  assert.equal((await api(W, E, c, "/admin")).status, 200);
});
test("투자 책임 안내: 로그인 화면과 보드 화면의 문구가 같음", async () => {
  const r = await (await worker()).fetch(new Request(B + "/"), env()), t = await r.text();
  const board = fs.readFileSync(path.join(ROOT, "docs/index.html"), "utf8").match(/id="duty"[^>]*>([^<]+)</)[1];
  assert.match(board, /권유하는 것이 아닙니다.*책임은 투자자 본인에게 있습니다/);
  assert.ok(t.includes(`<p class="duty">${board}</p>`));
});
test("허락받은 출처와 답장 원문은 관리자만", async () => {
  const W = await worker(), E = env(), boss = cookie(await login(W, E, "boss", "right-password"));
  assert.equal((await api(W, E, boss, "/api/users", "POST", { id: "guest", pw: "guest-pass-1" })).status, 200);
  const guest = cookie(await login(W, E, "guest", "guest-pass-1"));
  assert.equal((await api(W, E, guest, "/permits.json")).status, 403); assert.notEqual((await api(W, E, boss, "/permits.json")).status, 403);
  for (const m of ["GET", "PUT"]) assert.equal((await api(W, E, guest, "/api/permit-notes", m, m === "PUT" ? { site: "a.example", text: "x" } : undefined)).status, 403);
  assert.equal((await W.fetch(new Request(B + "/permits.json"), E)).status, 401);
  assert.equal((await api(W, E, boss, "/api/permit-notes", "PUT", { site: "a.example", text: " 써도 돼요 " })).status, 200);
  assert.equal((await (await api(W, E, boss, "/api/permit-notes")).json()).notes["a.example"].text, "써도 돼요");
  for (const b of [null, { site: "", text: "x" }, { site: "a.example" }, { site: "a.example", text: "x".repeat(8001) }, { site: "__proto__", text: "x" }]) assert.equal((await api(W, E, boss, "/api/permit-notes", "PUT", b)).status, 400);
  assert.equal((await api(W, E, boss, "/api/permit-notes", "PUT", { site: "n.example", text: "안 돼요", no: 1 })).status, 400);
  const no = await (await api(W, E, boss, "/api/permit-notes", "PUT", { site: "n.example", text: "안 돼요", no: 1, name: "마바", day: "2026-12-24" })).json();
  assert.deepEqual([no.notes["n.example"].no, no.notes["n.example"].name, no.notes["a.example"].no], [1, "마바", undefined]);
  for (const site of ["a.example", "n.example"]) await api(W, E, boss, "/api/permit-notes", "PUT", { site, text: "" });
  assert.deepEqual((await (await api(W, E, boss, "/api/permit-notes")).json()).notes, {});
});
test("관찰 카드 목록은 아이디마다 따로, 저장소로는 아이디 없이 합친 목록만", async () => {
  const W = await worker(), E = env({ GH_TOKEN: "t" }), sent = [], old = globalThis.fetch;
  let gh = 204;
  globalThis.fetch = async (u, o) => { if (String(u).includes("review_req.yml")) { sent.push(JSON.parse(JSON.parse(o.body).inputs.req)); return new Response(null, { status: gh }); } return new Response("{}", { status: 404 }); };
  try {
    const c = cookie(await login(W, E, "boss", "right-password")), who = {};
    for (const id of ["friend", "sister"]) { await api(W, E, c, "/api/users", "POST", { id, pw: "friend-pass" }); who[id] = cookie(await login(W, E, id, "friend-pass")); }
    const list = async (k) => (await (await api(W, E, k, "/api/review")).json()).list?.map((x) => x.id);
    const post = (k, act, id, name = "회사") => api(W, E, k, "/api/review", "POST", { act, id, name });
    assert.deepEqual(await list(who.friend), []);
    assert.equal((await post(who.friend, "add", "kr:000001")).status, 200);
    assert.equal((await post(who.sister, "add", "us:RKLB")).status, 200);
    assert.deepEqual(await list(who.friend), ["kr:000001"]); assert.deepEqual(await list(who.sister), ["us:RKLB"]);
    assert.equal(await list(c), undefined, "관리자 목록은 저장소 카드에서 읽음");
    assert.equal(sent[1].act, "sync"); assert.deepEqual(sent[1].others.map((x) => x.id).sort(), ["kr:000001", "us:RKLB"]);
    assert.equal((await post(c, "add", "kr:000009")).status, 200);
    assert.equal(sent[2].act, "add"); assert.equal(sent[2].others.length, 2);
    assert.ok(!/friend|sister|boss/.test(JSON.stringify(sent)), "아이디를 보내지 않음");
    assert.equal((await post(who.friend, "del", "kr:000001")).status, 200);
    const j = await (await api(W, E, who.friend, "/api/review")).json(); assert.deepEqual([j.list.length, j.past[0].id], [0, "kr:000001"]);
    gh = 500; assert.equal((await post(who.friend, "add", "kr:000002")).status, 502); assert.deepEqual(await list(who.friend), [], "못 보냈으면 저장하지 않음"); gh = 204;
    for (let i = 0; i < 12; i++) assert.equal((await post(who.friend, "add", "kr:1000" + (10 + i))).status, 200);
    assert.equal((await post(who.friend, "add", "kr:200000")).status, 400, "12곳까지");
    assert.equal((await post(who.friend, "add", "<x>")).status, 400);
    assert.equal((await api(W, E, c, "/api/users/sister", "DELETE")).status, 200);
    assert.ok(!E.USERS.m.has("rvw:sister") && !sent.at(-1).others.some((x) => x.id === "us:RKLB"), "계정을 지우면 목록도 지움");
  } finally { globalThis.fetch = old; }
});
test("관심 코인 8종·추적 코인은 아이디마다 따로, 저장소로는 아이디 없이 합친 목록만", async () => {
  const W = await worker(), E = env({ GH_TOKEN: "t" }), sent = [], old = globalThis.fetch, base = ["bitcoin", "ethereum", "ripple", "solana", "stellar"];
  globalThis.fetch = async (u, o) => { if (String(u).includes("coin_req.yml")) { sent.push(JSON.parse(JSON.parse(o.body).inputs.list)); return new Response(null, { status: 204 }); } return new Response("{}", { status: 404 }); };
  try {
    const c = cookie(await login(W, E, "boss", "right-password")), who = {}, coin = (id) => ({ id, s: id.slice(0, 4), n: "코인 " + id });
    for (const id of ["friend", "sister"]) { await api(W, E, c, "/api/users", "POST", { id, pw: "friend-pass" }); who[id] = cookie(await login(W, E, id, "friend-pass")); }
    const get = async (k) => (await api(W, E, k, "/api/coins")).json(), post = async (k, b) => { const r = await api(W, E, k, "/api/coins", "POST", b); return [r.status, await r.json()]; };
    assert.deepEqual(await get(who.friend), { fav: null, one: null, past: [], cmp: null });
    let r = await post(who.friend, { fav: [coin("bitcoin"), coin("dogecoin")] }); assert.deepEqual([r[0], r[1].dispatched], [200, true]);
    assert.deepEqual(sent[0].map((x) => x.id), [...base, "dogecoin"], "기본 4종과 XLM 은 늘 모음");
    await post(who.sister, { fav: [coin("stellar")] }); assert.deepEqual(sent[1].map((x) => x.id).sort(), [...base, "dogecoin"].sort());
    assert.deepEqual((await get(who.friend)).fav.map((x) => x.id), ["bitcoin", "dogecoin"]); assert.deepEqual((await get(who.sister)).fav.map((x) => x.id), ["stellar"]); assert.equal((await get(c)).fav, null);
    assert.equal((await post(who.friend, { fav: [coin("dogecoin"), coin("bitcoin")] }))[1].dispatched, null, "순서만 바꾸면 다시 모으지 않음"); assert.equal(sent.length, 2);
    assert.equal((await post(who.friend, { fav: [coin("dogecoin"), coin("bitcoin")], again: true }))[1].dispatched, true);
    assert.equal((await post(who.friend, { fav: Array.from({ length: 9 }, (_, i) => coin("c" + i)) }))[0], 400, "8종까지");
    for (const b of [{ fav: [{ id: "<x>", s: "X" }] }, { fav: "x" }, {}, { one: { id: "../a", s: "A" } }]) assert.equal((await post(who.friend, b))[0], 400);
    r = await post(who.friend, { fav: [] }); assert.deepEqual([r[0], (await get(who.friend)).fav], [200, []], "모두 빼도 기본 목록으로 되돌아가지 않음"); assert.ok(!sent.at(-1).some((x) => x.id === "dogecoin"));
    // 추적 1종: 시작일은 한국 날짜, 앞날은 받지 않고, 같은 코인이면 그대로, 바꾸면 앞 코인을 지난 코인으로
    const day = new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 10);
    await post(who.friend, { one: { ...coin("ripple"), since: "2026-12-04" } }); await post(who.friend, { one: { ...coin("ripple"), since: day } }); assert.equal((await get(who.friend)).one.since, "2026-12-04");
    await post(who.friend, { one: { ...coin("cardano"), since: "2999-01-01" } }); const j = await get(who.friend);
    assert.deepEqual([j.one.id, j.one.since, j.past[0].id, j.past[0].since, j.past[0].until, j.fav], ["cardano", day, "ripple", "2026-12-04", day, []]); assert.ok(sent.at(-1).some((x) => x.id === "cardano"));
    assert.ok(!/friend|sister|boss/.test(JSON.stringify(sent)), "아이디를 보내지 않음");
    // 견주기 표: 체크한 것만 모으고, 끈 것은 표에만 남고, 아이디마다 따로
    r = await post(who.friend, { cmp: [coin("bitcoin"), { ...coin("tron"), on: true }, { ...coin("litecoin"), on: false }] }); assert.deepEqual([r[0], r[1].dispatched], [200, true]);
    assert.ok(sent.at(-1).some((x) => x.id === "tron") && !sent.at(-1).some((x) => x.id === "litecoin")); assert.deepEqual((await get(who.friend)).cmp.map((x) => [x.id, x.on]), [["bitcoin", true], ["tron", true], ["litecoin", false]]);
    assert.equal((await get(who.friend)).one.id, "cardano", "추적 코인은 그대로"); assert.equal((await get(who.sister)).cmp, null);
    await post(who.friend, { cmp: [coin("bitcoin"), { ...coin("tron"), on: false }] }); assert.ok(!sent.at(-1).some((x) => x.id === "tron"), "체크를 끄면 모으기를 멈춤");
    assert.equal((await post(who.friend, { cmp: Array.from({ length: 13 }, (_, i) => coin("c" + i)) }))[0], 400, "12종까지"); assert.equal((await post(who.friend, { cmp: [{ id: "<x>", s: "X" }] }))[0], 400);
    // 모두 합쳐 40종까지
    for (let i = 0; i < 40; i++) E.USERS.m.set("cone:x" + i, JSON.stringify({ one: coin("z" + i) }));
    assert.equal((await post(who.sister, { fav: [coin("stellar"), coin("extra")] }))[0], 400); assert.equal((await post(who.sister, { fav: [] }))[0], 200, "꽉 차도 뺄 수 있음"); assert.ok(sent.at(-1).length <= 40);
    for (let i = 0; i < 40; i++) E.USERS.m.delete("cone:x" + i);
    await api(W, E, c, "/api/users/friend", "DELETE"); assert.ok(!E.USERS.m.has("cfav:friend") && !E.USERS.m.has("cone:friend") && !E.USERS.m.has("ccmp:friend") && !sent.at(-1).some((x) => x.id === "cardano"), "계정을 지우면 코인도 지움");
  } finally { globalThis.fetch = old; }
});
test("GitHub 이 파일을 안 줄 때: API → 보관한 사본 → 까닭을 적은 안내 화면, 옛 main 복사본은 쓰지 않음", async () => {
  const W = await worker(), E = env({ GH_TOKEN: "tok" }), old = globalThis.fetch, asked = [], meta = new Map();
  E.USERS.getWithMetadata = async (k) => ({ value: E.USERS.m.get(k) ?? null, metadata: meta.get(k) || null });
  const put = E.USERS.put; E.USERS.put = async (k, v, o) => { if (o?.metadata) meta.set(k, o.metadata); return put(k, v, o); };
  E.USERS.list = async ({ prefix }) => ({ keys: [...E.USERS.m.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name, metadata: meta.get(name) })), list_complete: true });
  let raw = 200, gh = 200;
  globalThis.fetch = async (u, o) => {
    u = String(u); asked.push([u, o?.headers?.Authorization]);
    if (u.startsWith("https://raw.")) { if (u.includes("/data/docs/review_ai") || u.includes("/none.json")) return new Response("", { status: 404 }); return raw ? new Response(raw === 200 ? "RAW" : "", { status: raw }) : Promise.reject(new Error("끊김")); }
    if (u.includes("/contents/docs")) return new Response(gh === 200 ? "API" : "", { status: gh });
    return new Response(null, { status: 204 });
  };
  try {
    const c = cookie(await login(W, E, "boss", "right-password")), get = async (p) => { asked.length = 0; const r = await api(W, E, c, p); return [r.status, await r.text(), r.headers.get("X-Board-Source"), r.headers.get("X-Board-Why")]; };
    assert.deepEqual((await get("/")).slice(0, 3), [200, "RAW", "raw"]);
    assert.ok(!asked.some((x) => x[1]), "raw 에는 열쇠를 보내지 않음");
    assert.equal((await get("/none.json"))[0], 404);
    raw = 429; assert.deepEqual(await get("/review.json"), [200, "API", "api", "raw 429"]);
    assert.ok(asked.at(-1)[0].includes("/contents/docs/review.json?ref=data") && asked.at(-1)[1] === "Bearer tok");
    assert.ok((await get("/review_ai.json"))[1] === "API" && asked.at(-1)[0].includes("ref=main"));
    gh = 403; let r = await get("/review.json"); assert.equal(r[0], 503); assert.match(r[3], /raw 429, api 403/); assert.ok(!asked.some((x) => x[0].includes("/main/")), "옛 복사본을 보지 않음");
    r = await get("/"); assert.equal(r[0], 503); assert.match(r[1], /지워지지 않았어요[\s\S]*raw 429, api 403/);
    raw = 0; assert.match((await get("/"))[1], /raw timeout/);
    // 예약 실행이 사본을 채우고, 모두 막히면 그 사본을 보여 줌
    raw = 200; const tick = async () => { const L = []; await W.scheduled({ scheduledTime: Date.UTC(2026, 11, 25, 4, 30) }, E, { waitUntil: (p) => L.push(p) }); await Promise.all(L); };
    const files = () => E.USERS.puts.filter((k) => k.startsWith("file:")).length;
    await tick(); assert.equal(files(), 8); assert.ok(E.USERS.m.has("file:/index.html"));
    for (let i = 0; i < 9; i++) await tick(); const full = files(); await tick(); assert.equal(files() - full, 2, "다 채운 뒤에는 2개씩");
    E.USERS.m.set("file:/index.html", "SAVED"); raw = 429; r = await get("/"); assert.deepEqual(r.slice(0, 2), [200, "SAVED"]); assert.match(r[2], /^saved 20/);
  } finally { globalThis.fetch = old; }
});
