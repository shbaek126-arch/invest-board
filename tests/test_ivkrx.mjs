// 한국거래소에서 직접 받은 파일로 12가지 투자자 보기 (2026-12-31 사용자 선택). 숫자는 모두 지어낸 값이에요.   node --test tests/test_ivkrx.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const HEAD = ["일자", "금융투자", "보험", "투신", "사모", "은행", "기타금융", "연기금 등", "기타법인", "개인", "외국인", "기타외국인", "전체"];
const day = (i) => new Date(Date.UTC(2026, 0, 5) + i * 864e5).toISOString().slice(0, 10);
// 하루 값(억): 연기금은 줄곧 5, 투신 3, 금융투자 −2, 외국인 9, 기타외국인 1, 기타법인 1, 개인이 나머지. i 마다 크기만 달라져요
const kv = (i) => { const m = 1 + (i % 3), v = [-2, 1, 3, 0, 0, 0, 5, 1, 0, 9, 1].map((x) => x * m); v[8] = -v.reduce((a, b) => a + b, 0); return v; };
const csv = (from, to, { head = HEAD, unit = 1e8, map = (v) => v } = {}) => [head, ...Array.from({ length: to - from }, (_, k) => to - 1 - k).map((i) => { const v = map(kv(i)).map((x) => x * unit); return [day(i).replace(/-/g, "/"), ...v, v.reduce((a, b) => a + b, 0)]; })].map((r) => r.map((x) => `"${x}"`).join(",")).join("\r\n");
const euckr = (t) => execFileSync("python3", ["-c", "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read().decode('utf-8').encode('cp949'))"], { input: t });
const file = (n, k = 1) => JSON.stringify({ c: "111111", n, rows: Array.from({ length: 260 }, (_, i) => { const v = kv(i), f = (v[9] + v[10]) * k, o = v.slice(0, 7).reduce((a, b) => a + b, 0) * k; return [day(i).replace(/-/g, ""), f, o, v[8] * k, 12, 1000 + i, ...(i < 200 ? [1] : [])]; }) });
const stock = (c, n) => ({ c, n, mk: "P", cap: 1000, sec: "반도체", ind: "반도체", f: [1, 1, 1, 1, 1, 1], o: [1, 1, 1, 1, 1, 1], i: [1, 1, 1, 1, 1, 1], st: [1, 1, 1], fr: [1, 1, 1, 1], px: 1, ch20: 1, d: "20260921", days: 260, spark: [] });

test("거래소는 자동 수집을 금지하니 수집기와 워커가 부르지 않아요", () => {
  const root = new URL("..", import.meta.url), list = execFileSync("git", ["ls-files", "collector", "relay", ".github"], { encoding: "utf8", cwd: root }).trim().split("\n");
  assert.deepEqual(list.filter((f) => /\.(py|js|yml|txt)$/.test(f) && readFileSync(new URL(f, root), "utf8").includes("data.krx.co.kr")), []);
});

test("받은 파일로 12가지 보기", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const DATA = {
    "/flows.json": JSON.stringify({ investors: { KOSPI: Array.from({ length: 30 }, (_, i) => [day(230 + i).replace(/-/g, ""), 1, 1, 1, 1]), KOSDAQ: [] }, detail_names: [], deposit: [] }),
    "/whobuys.json": JSON.stringify({ periods: [1, 5, 20, 60, 120, 250], asof: "20260921", stocks: [stock("111111", "가나전자"), stock("222222", "다라화학"), stock("333333", "못받음")], sectors: [], nps: {} }),
    "/inv/111111.json": file("가나전자"), "/inv/222222.json": file("다라화학", -7),
    "/watch.json": JSON.stringify({ updated: "2026-09-21T09:00:00Z", start: "2026-01-01", failed: [], items: [] }),
  };
  const types = { html: "text/html", js: "text/javascript", json: "application/json" }, sent = [];
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (req.method !== "GET") { let b = ""; req.on("data", (x) => { b += x; }); req.on("end", () => { sent.push(b); js({}); }); return; }
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path === "/api/track") return js({ start: "2026-01-01", current: [], past: [] });
    if (path === "/api/watch") return js({ list: [] });
    try { if (path === "/inv/333333.json") throw 0; const b = DATA[path] || readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    for (const viewport of [{ width: 1600, height: 950 }, { width: 390, height: 844 }]) {
      const cx = await browser.newContext({ viewport }), p = await cx.newPage(), errors = []; p.setDefaultTimeout(8000); p.on("pageerror", (e) => errors.push(e.message)); p.on("dialog", (d) => d.accept());
      await p.addInitScript(() => localStorage.setItem("abseen", "1")); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      await p.waitForFunction(() => document.querySelector('#filters [data-c="money"]') && typeof trkList === "function" && !trkList().loading);
      await p.waitForTimeout(300); await p.evaluate(() => document.querySelector('#filters [data-c="money"]').click()); await p.waitForSelector("#ivp .ivkb");
      const pick = async (c, nm) => { await p.selectOption("#ivp [data-ivsel]", c); await p.waitForFunction((n) => document.querySelector("#ivp h3").textContent.includes(n) && !/불러오는 중/.test(document.querySelector("#ivp").textContent), nm); };
      const put = async (t, name = "data_1.csv") => { const old = await p.evaluate(() => { const m = document.querySelector("#ivp .ivkm"); if (m) m.dataset.old = 1; return 1; }); assert.ok(old); const [fc] = await Promise.all([p.waitForEvent("filechooser"), p.click("#ivp [data-ivkf]")]); await fc.setFiles({ name, mimeType: "text/csv", buffer: Buffer.isBuffer(t) ? t : euckr(t) }); await p.waitForFunction(() => { const m = document.querySelector("#ivp .ivkm[role=status]"); return m && !m.dataset.old; }); return p.textContent("#ivp .ivkm[role=status]"); };
      const rows = () => p.evaluate(() => [...document.querySelectorAll("#ivp .ivkb .wflt tbody tr")].map((r) => [...r.cells].map((c) => c.textContent.trim())));
      await pick("111111", "가나전자");
      const T = await p.textContent("#ivp .ivkb"); assert.match(T, /아직 넣은 파일이 없어요/); assert.match(T, /일별추이.*거래대금.*순매수.*상세보기.*1년.*CSV/s); assert.match(T, /서버로 보내지 않아요/);
      // 잘못 받은 파일은 무엇을 바꿀지 알려 줘요
      assert.match(await put('"투자자구분","거래량"\r\n"금융투자","1"'), /일별추이/);
      assert.match(await put(csv(0, 30, { head: ["일자", "기관 합계", "기타법인", "개인", "외국인 합계", "전체"] })), /상세보기/);
      assert.match(await put(csv(0, 30, { map: (v) => v.map(Math.abs) })), /순매수가 아닌/);
      assert.match(await put(Buffer.from("PK\x03\x04abc"), "a.xlsx"), /엑셀 파일/);
      assert.match(await put(csv(0, 5).replace('"-200000000"', '"-"')), /읽지 못했어요/);
      assert.equal((await rows()).length, 0);
      // 맞는 파일: 12가지 숫자·추세·그래프
      assert.match(await put(csv(10, 250)), /240일치를 넣었어요/);
      let R = await rows(); assert.deepEqual(R.map((r) => r[0]), ["외국인", "기타외국인", "개인", "기관 합계", "금융투자", "연기금 등", "투신", "사모", "보험", "은행", "기타금융", "기타법인"]);
      const sum = (n, k, to = 250) => Array.from({ length: n }, (_, i) => kv(to - 1 - i)[k]).reduce((a, b) => a + b, 0);
      assert.equal(R[5][3], `+${sum(20, 6)}억`); assert.equal(R[5][7], "계속 사는 중"); assert.equal(R[4][7], "계속 파는 중"); assert.equal(R[7][7], "뚜렷한 방향 없음"); assert.equal(R[5][6], `+${sum(240, 6).toLocaleString()}억`, "1년으로 받은 파일은 240일쯤이에요");
      assert.match(await p.textContent("#ivp .ivkb"), /보드의 기록은 .*까지 있고, 넣은 파일은/);
      assert.match(await p.textContent("#ivp .ivkb .ivx"), /가장 많이 산 쪽은 외국인.*그 안에서 연기금 등.*몫이 가장 커요/s);
      assert.match(await p.textContent("#ivp .ivkb .lleg"), /연기금 등/); await p.click('#ivp [data-ivk="보험"]'); assert.match(await p.textContent("#ivp .ivkb .lleg"), /보험/);
      // 이어 넣기: 겹치면 이어지고, 새로고침해도 남아요
      assert.match(await put(csv(240, 260, { unit: 1e2 })), /20일치를 넣었어요/); R = await rows(); assert.equal(R[5][3], `+${sum(20, 6, 260)}억`);
      // 다른 종목의 파일은 넣지 않아요
      await pick("222222", "다라화학"); assert.match(await put(csv(10, 250)), /맞지 않아서 넣지 않았어요/); assert.equal((await rows()).length, 0);
      // 견줄 기록이 없으면 확인하지 못했다고 적어요
      await pick("333333", "못받음"); await put(csv(200, 250)); assert.equal((await rows())[5][6], "-"); assert.match(await p.textContent("#ivp .ivkb"), /맞는지 확인하지 못했어요/);
      // 끊긴 파일은 뒤쪽만
      await put(csv(100, 130)); assert.match(await p.textContent("#ivp .ivkb"), /끊긴 곳 뒤만/);
      await pick("111111", "가나전자"); assert.equal((await rows()).length, 12);
      await p.waitForTimeout(250); assert.ok(await p.evaluate(() => { const e = document.querySelector("#ivp"); return e.scrollWidth <= e.clientWidth + 1; }), `${viewport.width}px 넘침`);
      // 아이디마다 따로, 서버로 보내지 않음, 지우기
      assert.ok(await p.evaluate(() => Object.keys(localStorage).includes("ivk:tester")));
      await p.click("#ivp [data-ivkx]"); assert.equal((await rows()).length, 0);
      assert.ok(sent.every((b) => !/연기금|ivk/.test(b)));
      assert.deepEqual(errors, []); await cx.close();
    }
  } finally { await browser.close(); server.close(); }
});
