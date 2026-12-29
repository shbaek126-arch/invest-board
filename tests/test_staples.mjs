// 필수 소비재 화면 회귀 테스트 (2026-12-29 사용자 요청).   node --test tests/test_staples.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-29T03:00:00Z", ag = (id, name, d, t, guess) => ({ id, name, d, prec: "day", guess, kind: "실적", t, note: "", source_url: guess ? null : "https://a.example/" });

test("필수 소비재 화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const fix = execFileSync("python3", [fileURLToPath(new URL("./test_staples.py", import.meta.url)), "--fixture"], { maxBuffer: 5e7 }).toString();
  const DATA = { "/staples.json": fix, "/agenda.json": JSON.stringify({ updated: NOW, items: [ag("COCO", "비타코코", "2027-02-18", "실적 발표(예상)", true), ag("004370", "농심", "2027-02-10", "실적 발표(예상)", true), ag("999999", "남의종목", "2027-01-05", "실적 발표", false)] }) };
  const types = { html: "text/html", js: "text/javascript", json: "application/json" }, posts = [], puts = [];
  let on = true, base = true, track, list;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    const body = (fn) => { let b = ""; req.on("data", (x) => (b += x)); req.on("end", () => fn(JSON.parse(b))); };
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path === "/api/track") return req.method === "GET" ? js(track) : body((j) => { posts.push(j); track = j; js({ ok: true, dispatched: true }); });
    if (path === "/api/watch") return req.method === "GET" ? js({ list }) : body((j) => { puts.push(j.list); list = j.list; js({ ok: true }); });
    try {
      if ((path === "/staples.json" && !on) || (path === "/data/staples_firms.json" && !base)) throw 0;
      const b = DATA[path] || readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1920, height: 950 }, { width: 1000, height: 900 }, { width: 390, height: 844 }]) {
      on = base = true; track = { start: "2026-12-04", current: [], past: [] }; list = ["kr:005930"]; posts.length = puts.length = 0;
      const p = await browser.newPage({ viewport }), errors = []; p.setDefaultTimeout(8000);
      await p.addInitScript(() => localStorage.setItem("abseen", "1"));
      await p.clock.install({ time: new Date(NOW) }); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(url); await p.waitForFunction(() => document.querySelector("#acct")?.textContent.includes("👤") && document.querySelector('#filters [data-c="staples"]') && !trkList().loading);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), txt = (q) => p.textContent(q), here = p.url();
      await click('#filters [data-c="staples"]'); await p.waitForSelector("#stp .stgrid");
      assert.match(await txt("#stp .stlead"), /^생활용품·음료·가공식품·편의점·뷰티 등 회전이 빠른 필수소비재의 출하량\(Volume\), 가격 전가력, 원가·마진 회복, 밸류에이션 부담을 미국·국내 함께 점검하고, .*세계 흐름까지 이어서 보는 화면입니다\.$/);
      const W = await txt("#stp"); assert.match(W, /🌐 세계 흐름.*신흥국.*판매량 늘어남.*북미.*회사마다 엇갈림.*한국 수출.*화장품.*무슨 뜻.*판단에 쓰는 법.*세계 식품 원료값.*설탕.*전망.*세부 섹터/s); assert.equal(await p.locator("#stp .stwg .stc").count(), 4); assert.match(await txt("#nttl"), /필수 소비재/);
      await p.evaluate(() => document.querySelectorAll("#stp details").forEach((d) => { d.open = true; }));
      assert.equal(await p.locator("#stp .stc:not(.stwg .stc)").count(), 24); assert.equal(await p.locator("#stp [data-stps]").count(), 6);
      const fit = async () => { await p.waitForTimeout(250); return p.evaluate(() => { const b = document.querySelector("#newsgrid"); return document.documentElement.scrollWidth <= innerWidth + 1 && b.scrollWidth <= b.clientWidth + 1; }); };
      assert.ok(await fit(), `${viewport.width}px 넘침`);
      // 섹터·시장 거르기: 화면 자리는 그대로
      for (const [s, n] of [["home", 5], ["drink", 6], ["food", 6], ["store", 3], ["beauty", 4]]) { await click(`[data-stps="${s}"]`); assert.equal(await p.locator("#stp .stc:not(.stwg .stc)").count(), n, s); assert.match(await txt("#stp .cmdd"), /무슨 뜻.*이렇게 읽어요.*이렇게 되면.*판단에 쓰는 법.*환율/s); assert.ok(await fit(), s); }
      await click('[data-stps="drink"]'); await click('[data-stpm="kr:"]'); assert.equal(await p.locator("#stp .stc:not(.stwg .stc)").count(), 1); await click('[data-stpm=""]');
      // 산출 방식·구조변화 꼬리표와 거르기
      const card = (k) => txt(`.stc:has([data-stpk="${k}"])`); await click('[data-stps=""]');
      assert.match(await card("us:KDP"), /물량이 이끔.*제품 구성 섞임.*구조변화 포함/s); assert.doesNotMatch(await card("us:KDP"), /이익률 눌림/); assert.match(await card("us:PG"), /물량이 이끔.*출하량만.*이익률 눌림/s); assert.match(await card("us:MNST"), /상자 수로 계산/); assert.match(await card("us:SJM"), /둘 다 약함.*제품 구성 섞임/s);
      for (const [f, n] of [["vol_pure", 4], ["vol_mix", 3], ["cases_proxy", 1], ["unknown", 16], ["shift", 4], ["", 24]]) { await click(`[data-stpf="${f}"]`); assert.equal(await p.locator("#stp .stc:not(.stwg .stc)").count(), n, f); assert.equal(await p.getAttribute(`[data-stpf="${f}"]`, "aria-pressed"), "true"); assert.ok(await fit(), f); }
      await click('[data-stpf="vol_mix"]'); await click('.stpkt [data-stpk="kr:004370"]'); assert.equal(await p.getAttribute('[data-stpf=""]', "aria-pressed"), "true", "거르기 밖의 회사를 고르면 거르기가 풀려요");
      assert.match(await txt("#stpd"), /공시 대조.*미확인\(공시 대조 필요\).*물량.*미확인/s); assert.equal(await p.locator("#stp .stpkt tbody tr").count(), 13); assert.match(await txt("#stp .stpkt tbody"), /농심.*0\/6.*미확인\(공시 대조 필요\)/s);
      await click('[data-stpk="us:KDP"]'); assert.match(await txt("#stpd"), /-6\.3%p.*'구조변화 포함'으로 따로.*JDE 피츠/s); assert.equal(await p.locator("#stp .stnp").count(), 2);
      // 사실·해석·점검, 외부 리서치 꼬리표
      await click('[data-stpk="us:KO"]'); assert.match(await txt("#stpd"), /코카콜라.*사실.*출하량.*\+5%.*매출총이익률.*확인 필요.*해석.*점검/s);
      assert.match(await txt('.stc:has([data-stpk="us:KO"])'), /외부 리서치 관심 리스트/); assert.doesNotMatch(await txt('.stc:has([data-stpk="kr:005300"])'), /외부 리서치/);
      await click('[data-stps="beauty"]'); await click('[data-stpk="kr:278470"]'); assert.match(await txt("#stpd"), /데이터 연동 예정 \/ 기준일 미확정.*선행 PER/s);
      await click('[data-stpk="us:ELF"]'); assert.match(await txt("#stpd"), /EBIT.*데이터 연동 예정 \/ 기준일 미확정/s); assert.ok(await fit());
      // 관심종목: 시세 칸 ★와 같은 목록, 두 번 누르면 빠지고 겹치지 않는다
      const w = '[data-stpw="us:KDP"]', t = '[data-stpt="us:KDP"]', prs = (q) => p.getAttribute(q, "aria-pressed");
      await click('[data-stps=""]'); assert.equal(await prs(w), "false"); await click(w); assert.equal(await prs(w), "true");
      assert.deepEqual(await p.evaluate(() => JSON.parse(localStorage.getItem("watch2"))), ["kr:005930", "us:KDP.O"]); await p.clock.runFor(1500); await p.waitForFunction(() => true); assert.deepEqual(puts.at(-1).filter((x) => /^(kr|us):/.test(x)), ["kr:005930", "us:KDP.O"]);
      await p.evaluate(() => { const b = document.createElement("button"); b.dataset.star = "us:KDP.O"; document.body.append(b); b.click(); b.remove(); }); assert.equal(await prs(w), "false", "시세 칸의 ★로 빼면 여기서도 빠져요");
      await click(w); assert.equal(await p.evaluate(() => JSON.parse(localStorage.getItem("watch2")).filter((x) => x === "us:KDP.O").length), 1);
      // 추적관찰: 종목 감시 목록 그대로. 일정 거르기와 이어진다
      assert.equal(await prs('[data-stpev="trk"]'), "true"); assert.match(await txt("#stp"), /추적관찰에 넣은 업체가 없어요/);
      await click(t); await p.waitForFunction((q) => document.querySelector(q).getAttribute("aria-pressed") === "true", t); await p.waitForFunction(() => !/저장하는 중/.test(document.querySelector("#stp .wmsg").textContent));
      assert.equal(posts.length, 1); assert.deepEqual([posts[0].current[0].id, posts[0].current[0].type, posts[0].current[0].ticker], ["KDP.O", "us", "KDP"]);
      await p.evaluate(() => { const it = { t: "us", id: "KDP.O", code: "KDP", name: "x" }; trkAdd("us:KDP.O", it); trkAdd("us:KDP.O", it); }); assert.equal(await p.evaluate(() => trkList().current.length), 1, "두 번 넣어도 하나");
      await click(t); await p.waitForFunction(() => !trkList().current.length && trkList().past.length === 1); assert.equal(await prs(t), "false");
      await click(t); await p.waitForFunction(() => trkList().current.length === 1 && !trkList().past.length);   // 다시 넣으면 지난 목록에서 돌아온다
      await p.waitForFunction(() => !/저장하는 중/.test(document.querySelector("#stp .wmsg").textContent));
      await click('[data-stpt="us:COCO"]'); await p.waitForFunction(() => trkList().current.length === 2 && !/저장하는 중/.test(document.querySelector("#stp .wmsg").textContent));
      const evs = () => p.$$eval("#stp .stpwt tbody tr", (r) => r.map((x) => x.textContent));
      let E = await evs(); assert.equal(E.length, 1); assert.match(E[0], /비타코코.*예상/s); assert.match(await txt("#stp"), /아직 확인되지 않은 곳: 큐리그 닥터페퍼/);
      await click('[data-stpev="star"]'); assert.equal((await evs()).length, 0);
      await click('[data-stpev="all"]'); E = await evs(); assert.equal(E.length, 3); assert.match(E[0], /P&G.*22:30/s); assert.doesNotMatch(E.join(), /남의종목/); assert.ok(await fit());
      // 종목 감시 화면에서 빼면 이 화면도 바뀐다
      await p.evaluate(() => trkDel("COCO.O")); await p.waitForFunction(() => document.querySelector('[data-stpt="us:COCO"]').getAttribute("aria-pressed") === "false");
      // 지표해석의 필수소비재 일정
      await click('#filters [data-c="events"]'); await p.waitForSelector('[data-evf="stp"]'); await click('[data-evf="stp"]'); await p.waitForFunction(() => /P&G/.test(document.querySelector("#evt").textContent)); assert.equal(await prs('[data-evf="stp"]'), "true"); assert.ok(await fit());
      await click('#filters [data-c="staples"]'); await p.waitForSelector("#stp .strp");
      // 기관 리포트: 배지, 달라진 점, 지난 발행 보존, 외부 인용 메모
      const rep = await txt("#stp .strp"); assert.match(rep, /기준 발행일 2026년 12월 27일.*가장 최근 발행.*원문 미확인.*새로 이름이 나온 곳: 처치앤드드와이트, e\.l\.f\. 뷰티, J\.M\. 스머커, 케이시스.*이번에 이름이 없는 곳: 콜게이트, 콘스텔레이션 브랜즈.*7곳.*외부 인용 메모/s); assert.equal(await p.locator("#stp .strp .strs").count(), 2);
      assert.equal(await p.locator("#stp details .strp").count(), 1); assert.match(await txt("#stp details .strp"), /이전 발행.*콜게이트/s);
      const all = await txt("#stp"); assert.match(all, /유한킴벌리.*분류 보류/s); assert.doesNotMatch(all, /undefined|NaN|PENDING|null|\[object/); assert.doesNotMatch(all, /(?:목표가|목표주가)\s*\d|매수하세요/);
      // 음성: 괄호·내부 낱말 없이 문장으로
      for (const s of ["", "beauty", "home"]) { const L = await p.evaluate((s) => { stpSec = s; return speakLines(); }, s); for (const x of L) { assert.doesNotMatch(x, /[()]|PENDING|undefined|null|NaN/, x); assert.match(x, /[.!?]$/, x); } }
      // 뉴스분야로 이어진다. 주소는 바뀌지 않는다
      await click('#stp [data-topic="필수소비재·유통"]'); await p.waitForFunction(() => /필수소비재·유통/.test(document.querySelector("#nttl").textContent)); assert.match(await txt(".cntn"), /필수소비재·유통은.*따로 세는/); assert.equal(p.url(), here);
      // 자료를 못 받으면 빈 화면 대신 알려 준다
      on = false; await click('#filters [data-c="staples"]'); await p.evaluate(() => { STP = null; stpSec = ""; renderStp(); }); await p.waitForFunction(() => document.querySelectorAll("#stp .stc:not(.stwg .stc)").length === 24); assert.match(await txt("#stp"), /시세와 실적: 데이터 연동 예정 \/ 기준일 미확정/); assert.doesNotMatch(await txt("#stp"), /undefined|NaN|null/);
      base = false; await p.evaluate(() => { STP = null; renderStp(); }); await p.waitForFunction(() => /자료를 못 받았어요/.test(document.querySelector("#stp").textContent)); assert.match(await txt("#stp"), /데이터 연동 예정/);
      assert.deepEqual(errors, []); await p.close();
    }
    // 12개가 차면 더 넣지 못하고 까닭을 알려 준다
    on = base = true; track = { start: "2026-12-04", past: [], current: Array.from({ length: 12 }, (_, i) => ({ id: "00000" + i, type: "kr", name: "x" + i })) };
    const p = await browser.newPage(); p.setDefaultTimeout(8000); await p.addInitScript(() => localStorage.setItem("abseen", "1")); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(url); await p.waitForFunction(() => document.querySelector('#filters [data-c="staples"]') && !trkList().loading && trkList().current.length === 12);
    await p.evaluate(() => document.querySelector('#filters [data-c="staples"]').click()); await p.waitForSelector('[data-stpt="us:PG"]');
    assert.equal(await p.locator('[data-stpt="us:PG"]').isDisabled(), true); assert.match(await p.getAttribute('[data-stpt="us:PG"]', "title"), /12개까지/);
  } finally { await browser.close(); server.close(); }
});
