// 분석 묶음·준비 중 항목·뉴스분야 화면 회귀 테스트.   node --test tests/test_monitor.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-23T12:30:00Z", at = "2026-12-23T10:00:00+09:00";
const art = (n, title, market = "경제") => ({ id: "rss:" + n, time: "2026-12-23T11:00:00Z", title, summary: "", source: "시험신문", url: "https://a.example/" + n, market });
const card = (id, name, d = at) => ({ id, name, vtxt: "3.57%p", value: 3.57, chg: { m: "-0.19%p" }, as_of_timestamp: d, max_age_hours: 168, source_tier: "aggregator_api", source_url: "https://a.example/s" });
const ag = (o) => ({ id: "1", name: "가나전자", prec: "day", guess: false, resolved: true, kind: "실적", note: "", as_of_timestamp: at, max_age_hours: 336, source_tier: "primary_filing", source_url: "https://a.example/d", ...o });
const DATA = {
  "/news.json": { updated: NOW, sources: [], items: [art(1, "HBM 증설", "국내주식"), art(2, "수전해 설비 확대"), art(3, "한은, 기준금리 동결"), art(4, "축제 소식", "사회")] },
  "/topic_news.json": { updated: NOW, items: [art(9, "전고체 배터리 양산 준비", "IT·과학")] },
  "/indicators.json": { updated: "2026-12-23T12:00:00Z", cards: [{ ...card("hy", "하이일드 스프레드"), lv: "mid" }, card("credit", "신용융자 잔고", "2026-12-01T00:00:00+09:00"), card("fedbs", "연준 보유 증권"), card("deposit", "예탁금"), card("stable", "스테이블코인 시가총액")] },
  "/feeds.json": { updated: "2026-12-23T12:00:00Z", errors: {}, items: { us_treasury: [2, 5, 10, 30].map((y) => ({ id: "ust" + y, n: `미국 국채 ${y}년물 입찰 응찰률`, v: "2.54배", value: 2.54, sub: "앞선 6번 평균 2.41배", as_of_timestamp: "2026-10-08T13:00:00-05:00", max_age_hours: 1080, source_tier: "primary_filing", source_url: "https://a.example/t" })), tariff: [["fr2026-24600", "Technical Corrections to the Harmonized Tariff Schedule"], ["frX", "Request for Comments on Something New"]].map(([id, v]) => ({ id, n: "미국 관세 공식 문서", v, en: true, sub: "12월 4일 관보 게재", as_of_timestamp: at, max_age_hours: 4440, source_tier: "primary_filing", source_url: "https://a.example/f" })) } },
  "/agenda.json": { updated: "2026-12-23T11:00:00Z", items: [ag({ d: "2027-01-20", t: "4분기 실적 발표" }), ag({ d: "2027-02-02", t: "실적 발표(예상)", guess: true, resolved: false, source_tier: "ESTIMATE", source_url: null }), ag({ d: "2026-12-01", t: "지난 실적" }),
    ag({ d: "2027-01-25", t: "관세 인상안 공청회", kind: "위험", note: "현재 13.1%에서 17%", source_tier: "TIER_2_PRESS" })] },
};

test("분석 묶음·뉴스분야·세 항목", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let feeds = true;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      if (!feeds && ["/feeds.json", "/indicators.json", "/agenda.json", "/data/event_ai.json", "/data/event_calendar.json"].includes(path)) throw 0;
      const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1920, height: 950 }, { width: 1300, height: 900 }, { width: 1000, height: 900 }, { width: 390, height: 844 }]) {
      feeds = true;
      const p = await browser.newPage({ viewport }), errors = [];
      await p.clock.setFixedTime(new Date(NOW)); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      // 예전에 저장한 내 분야·선택이 그대로 남는지
      await p.addInitScript(() => { if (!localStorage.getItem("mytopics")) { localStorage.setItem("mytopics", '["수소","로봇"]'); localStorage.setItem("topics", '["수소"]'); } });
      await p.goto(url);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q);
      const n = (k) => p.textContent(`#filters [data-topic="${k}"] i`);
      await p.waitForFunction(() => document.querySelector('#filters [data-topic="배터리·에너지"] i')?.textContent === "1");
      // 왼쪽 세로 메뉴: 묶음, 접힌 뉴스 줄, 본문 높이
      const wide = viewport.width > 1100, vis = (q) => p.evaluate((q) => !!document.querySelector(q).offsetParent, q);
      const G = await p.evaluate(() => [...document.querySelectorAll("#filters section")].map((b) => ({ n: b.getAttribute("aria-label"), k: [...b.querySelectorAll("[data-c]")].map((x) => x.dataset.c) })));
      assert.deepEqual(G.map((g) => g.n), ["거시·해석", "산업·수급", "종목·기업·검증", "디지털자산", "모의투자 연습", "NEWS"]);
      assert.deepEqual(G[3].k, ["crypto", "xrp"]); assert.deepEqual(G[4].k, ["vinv", "my_pattern_chart"]);
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      // 묶음 제목은 항목 글씨보다 커야 해요(2026-12-24 사용자 요청)
      assert.ok(await p.evaluate(() => { const f = (q) => parseFloat(getComputedStyle(document.querySelector(q)).fontSize); return f("#filters h6") >= f("#filters .si") + 2; }));
      if (wide) {
        const box = () => p.evaluate(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), s = r("#side"), n = r("#newsgrid"), h = r(".sheet.news"); return { left: s.right <= h.left, h: Math.min(n.bottom, innerHeight) - n.top, w: n.width, over: [...document.querySelectorAll("#filters .si")].some((x) => x.offsetParent && x.scrollWidth > x.clientWidth + 1) }; });
        const b0 = await box(); assert.ok(b0.left && b0.h > viewport.height * 0.6 && !b0.over, JSON.stringify(b0));
        // 시세 접기·펼치기: 창이 좁으면 처음부터 접혀 있고, 고른 상태를 기억해요
        assert.equal(await vis(".mkp"), viewport.width > 1500);
        // 접기 단추는 눈에 띄게: 글자 '시세 접기', 높이 34px 이상, 배경을 채움, 제목 줄 안
        if (viewport.width > 1500) { const fb = await p.evaluate(() => { const b = document.querySelector("#mkfold"), r = b.getBoundingClientRect(), m = document.querySelector(".mkp").getBoundingClientRect(); return { t: b.textContent, h: r.height, bg: getComputedStyle(b).backgroundColor, in: r.right <= m.right && r.left >= m.left }; });
          assert.ok(/시세 접기/.test(fb.t) && fb.h >= 34 && fb.bg !== "rgba(0, 0, 0, 0)" && fb.in, JSON.stringify(fb));
          await p.click("#mkfold"); assert.ok((await box()).w > b0.w + 200); assert.equal(await p.evaluate(() => localStorage.getItem("mkoff")), "true"); }
        // 접힌 칸은 눈에 띄게 남아요: 폭 120px 이상, 금색 펼치기 단추, 종목 이름
        const st = await p.evaluate(() => ({ w: document.querySelector("#mkopen").offsetWidth, t: document.querySelector("#mkopen>b").textContent, n: document.querySelectorAll("#mkmini>i").length }));
        assert.ok(st.w >= 120 && /펼치기/.test(st.t) && st.n > 0, JSON.stringify(st));
        await p.click("#mkopen"); assert.equal(await vis(".mkp"), true); assert.equal(await p.evaluate(() => localStorage.getItem("mkoff")), "false");
        // 칸 폭 조절: 끌면 바뀌고 기억하며, 너무 좁아지지 않고, 처음 폭으로 돌아가요
        const W = () => p.evaluate(() => [".mkp", "#side", ".sheet.news"].map((q) => document.querySelector(q).offsetWidth));
        const drag = async (k, dx) => { const r = await p.locator(`[data-spl="${k}"]`).boundingBox(); await p.mouse.move(r.x + 7, r.y + 300); await p.mouse.down(); await p.mouse.move(r.x + 7 + dx / 2, r.y + 300); await p.mouse.move(r.x + 7 + dx, r.y + 300); await p.mouse.up(); };
        const w0 = await W(); assert.equal(await vis("#wreset"), false);
        await drag("s", 40); let w = await W(); assert.deepEqual([w[0], w[1], w[2]], [w0[0], w0[1] + 40, w0[2] - 40]);
        await drag("m", 30); w = await W(); assert.deepEqual([w[0], w[1]], [w0[0] + 30, w0[1] + 40]);
        assert.deepEqual(await p.evaluate(() => JSON.parse(localStorage.getItem("colw"))), { m: w0[0] + 30, s: w0[1] + 40 });
        await drag("m", 2000); assert.ok((await W())[2] >= 480, "본문이 눌리지 않아요"); assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
        await drag("m", -2000); await drag("s", -2000); w = await W(); assert.deepEqual([w[0], w[1]], [380, 170]);
        // 등락률·거래대금은 칸 폭과 상관없이 둘 중 한 자리에 꼭 보여요
        const val = () => p.evaluate(() => { seedRow(); const t = document.querySelector("#mkt tr.row"), v = [".volin", "td.vol"].map((q) => !!t.querySelector(q)?.offsetParent), s = document.querySelector("#mkscroll"); return { v, fit: s.scrollWidth <= s.clientWidth + 1 }; });
        await p.evaluate(() => { window.seedRow = () => { document.querySelector("#mkt").innerHTML = '<tr class="row"><td class="st"></td><td class="nm"><b><span class="nmt">가나전자</span></b></td><td class="r px mono">1,187,000원</td><td class="r"><span class="chg mono up">▲ 10.53%</span><small class="volin mono">1조 3,145억원</small></td><td class="r vol mono">1조 3,145억원</td></tr>'; }; });
        assert.deepEqual(await val(), { v: [true, false], fit: true }); await drag("m", 200); assert.deepEqual(await val(), { v: [false, true], fit: true });
        await p.dblclick('[data-spl="m"]'); await p.dblclick('[data-spl="s"]'); assert.equal((await W())[1], w0[1]);
        await p.focus('[data-spl="s"]'); await p.keyboard.press("ArrowRight"); assert.equal((await W())[1], w0[1] + 20);
        await p.click("#wreset"); assert.deepEqual(await W(), w0); assert.equal(await vis("#wreset"), false);
        const f = '[data-sf="일반"]'; assert.equal(await p.getAttribute(f, "aria-expanded"), "false"); await p.click(f); assert.equal(await vis('#filters [data-c="경제"]'), true); await p.click(f); assert.equal(await vis('#filters [data-c="경제"]'), false);
      } else {
        assert.equal(await vis("#filters"), false); await p.click("#mbar"); assert.equal(await vis('#filters [data-c="liq"]'), true); await p.click('#filters [data-c="gauge"]'); assert.equal(await vis("#filters"), false); assert.match(await p.textContent("#mbar"), /투자지표/); await p.waitForTimeout(900); const top = await p.evaluate(() => document.querySelector("#side").getBoundingClientRect().top); assert.ok(top >= 0 && top < 260, `고른 뒤 메뉴 줄이 보여야 해요: ${top}`); await click('#filters [data-c="all"]'); await click("#filters [data-topic='수소']");
      }
      // 뉴스분야: 숫자, 0건, 기준 안내, 예전 선택
      assert.equal(await p.getAttribute('#filters [data-topic="수소"]', "aria-pressed"), "true");
      assert.deepEqual([await n("반도체·AI"), await n("수소·모빌리티"), await n("금리·정책·규제"), await n("원자재·환율")], ["1", "1", "1", "0"]);
      assert.match(await p.textContent(".cntn"), /묶기 전 기사 수.*최근 4건 대상.*7일치/s);
      await click("[data-nunt], #filters [data-topic='수소']");
      await click('#filters [data-topic="원자재·환율"]'); assert.match(await p.textContent("#news"), /원자재·환율.*기사가 없어요/s);
      await click('#filters [data-topic="배터리·에너지"]'); assert.match(await p.textContent("#news"), /전고체 배터리 양산/);
      assert.equal(await p.evaluate(() => localStorage.getItem("mytopics")), '["수소","로봇"]');
      // 분석 화면에서도 분야 줄이 보이고, 누르면 뉴스로 가요
      await click('#filters [data-c="liq"]'); await p.waitForSelector("#mon [data-mons]");
      // 접힌 줄은 무엇인지 이름이 보이고, 눌러도 화면이 위로 튀지 않고 그 자리에서 열려요(2026-12-24 사용자 요청)
      await p.waitForSelector("#mon .monmore"); assert.match(await p.textContent("#mon .monmore>summary"), /나머지 1건 더 보기.*30년물.*이미 받은 자료/s);
      const at0 = () => p.evaluate(() => { const s = document.querySelector("#mon .monmore>summary"); return [s.parentElement.open, Math.round(s.getBoundingClientRect().top), Math.round(document.querySelector("#newsgrid").scrollTop + scrollY)]; });
      await p.evaluate(() => document.querySelector("#mon .monmore>summary").scrollIntoView({ block: "center" })); await p.waitForTimeout(200);
      const y0 = await at0(); assert.ok(y0[2] > 0); await p.locator("#mon .monmore>summary>b").click(); await p.waitForTimeout(200); assert.deepEqual(await at0(), [true, y0[1], y0[2]]);
      assert.match(await p.textContent("#mon .evtop"), /준비 중인 자료는 국내 신용/); assert.equal(await p.evaluate(() => [...document.querySelectorAll("[data-monoff]")].every((x) => /지금 상황.*없어서 못 보는 것/s.test(x.textContent))), true);
      assert.equal(await n("금리·정책·규제"), "1");
      assert.match(await p.textContent("#nttl"), /신용·유동성 모니터/);
      const txt = () => p.textContent("#mon");
      for (const [id, want] of [["liq", /하이일드 스프레드.*3\.57%p.*신용융자 잔고.*오래된 값/s], ["policy", /연방|FOMC.*관세 인상안 공청회.*2027/s], ["earn", /4분기 실적 발표.*D-28.*예상/s]]) {
        await click(`#filters [data-c="${id}"]`); await p.waitForFunction((id) => document.getElementById("mon").dataset.mon === id, id);
        assert.deepEqual(await p.$$eval("#mon [data-mons]", (L) => L.map((x) => x.dataset.mons)), ["fact", "risk", "next"]);
        assert.match(await txt(), want); assert.match(await txt(), /최종 갱신 시각.*2026년.*준비 중인 자료/s); assert.doesNotMatch(await txt(), /undefined|NaN|null|PENDING|13\.1%|지난 실적/);
      }
      // 짧은 표기를 풀어 쓰고 판단까지 이어져요(2026-12-27 사용자 요청)
      await click('#filters [data-c="liq"]'); await p.waitForFunction(() => document.getElementById("mon").dataset.mon === "liq");
      assert.match(await p.textContent("[data-montake]"), /가운데 자리예요|가운데예요.*판단에 쓰는 법/s);
      assert.match(await p.textContent('[data-monf="us_treasury"]'), /평균보다 주문이 많았어요.*무슨 뜻.*250억.*이렇게 되면.*판단에 쓰는 법/s);
      await click('#filters [data-c="policy"]'); await p.waitForFunction(() => document.getElementById("mon").dataset.mon === "policy");
      assert.match(await p.textContent('[data-monf="banks"]'), /12대 0\).*무슨 뜻.*25만 원.*12명이 모두 찬성.*이렇게 되면 이렇게 돼요.*판단에 쓰는 법/s);
      assert.match(await p.textContent('[data-monf="tariff"]'), /관세 품목표의 기술적인 고침.*원문 제목: Technical.*의견 요청/s);
      const say = await p.evaluate(() => monLines().join(" ")); assert.match(say, /12명이 모두 찬성/); assert.doesNotMatch(say, /12대 0\)|undefined|Technical/);
      await click('#filters [data-c="earn"]'); await p.waitForFunction(() => document.getElementById("mon").dataset.mon === "earn");
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      assert.equal(await p.$("[data-montracks]"), null); await click('#filters [data-c="policy"]'); await p.waitForSelector("[data-montracks]");
      assert.match(await p.textContent("[data-montracks]"), /아직 확정되지 않았어요.*한국 영향.*확인할 점.*언론 보도/s); await click('#filters [data-c="earn"]');
      const y = p.url(); await click("#mon .evchips [data-c]"); assert.equal(p.url(), y);
      await click('#filters [data-topic="금리·정책·규제"]'); assert.match(await p.textContent("#news"), /기준금리 동결/);
      await click('#filters [data-c="vinv"]'); await p.waitForFunction(() => /가설 검증·모의투자 연습 도구/.test(document.getElementById("vpv").textContent));
      // 머리글 뉴스 검색: 분석 화면에서 쳐도 뉴스 목록으로 옮겨 결과를 보이고, 보던 화면으로 돌아가요 (2026-12-23 사용자 신고)
      await click('#filters [data-c="policy"]'); await p.waitForFunction(() => !document.getElementById("mon").hidden);
      if (viewport.width <= 760) await p.click("#qbtn");
      await p.click("#q"); await p.keyboard.type("전고체"); await p.keyboard.press("Enter");
      assert.equal(await p.evaluate(() => document.getElementById("mon").hidden), true);
      assert.match(await p.textContent("#news"), /전고체 배터리 양산/); assert.doesNotMatch(await p.textContent("#news"), /기준금리/);
      assert.match(await p.textContent("#nfil"), /검색어 전고체.*검색 전 화면.*전고체 관련 항목/s);
      await click("[data-qback]"); assert.equal(await p.evaluate(() => document.getElementById("mon").hidden), false); assert.equal(await p.inputValue("#q"), "");
      // 뉴스 한 분류를 보다가 찾아도 보드 전체에서 찾고, 지우면 보던 분류로 돌아가요. 검색하다 분류를 누르면 그 안에서만 찾고, 다시 넓힐 수 있어요
      await click('#filters [data-c="국내주식"]'); await p.fill("#q", "축제"); await p.waitForFunction(() => /축제 소식/.test(document.querySelector("#news").textContent));
      await p.fill("#q", ""); await p.waitForFunction(() => /국내주식/.test(document.querySelector("#nttl").textContent)); assert.equal(await p.$("[data-qback]"), null);
      await p.fill("#q", "축제"); await p.waitForFunction(() => /축제 소식/.test(document.querySelector("#news").textContent)); await click('#filters [data-c="국내주식"]'); assert.match(await p.textContent("#news"), /기사가 없어요/);
      await click("[data-qall]"); assert.match(await p.textContent("#news"), /축제 소식/);
      await click('#filters [data-c="policy"]'); assert.equal(await p.inputValue("#q"), "");
      // 자료를 하나도 못 받으면 준비 중
      feeds = false; await p.reload(); await p.waitForSelector('#filters [data-c="earn"]', { state: "attached" }); await click('#filters [data-c="earn"]'); await p.waitForSelector("#mon [data-mons]");
      assert.equal(await p.textContent("[data-monst]"), "준비 중"); assert.match(await txt(), /최종 갱신 시각 미확인/); assert.equal((await p.$$("[data-monoff]")).length, 4);
      assert.deepEqual(errors, []);
      await p.close();
    }
  } finally { await browser.close(); server.close(); }
});

test("경제용어는 본문 칸에서 열려요", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try { const b = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1920, height: 950 }, { width: 390, height: 844 }]) {
      const p = await browser.newPage({ viewport }), errors = [], wide = viewport.width > 1100;
      p.on("pageerror", (e) => errors.push(e.message)); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort()); await p.goto(url);
      const go = async (c) => { if (!wide) await p.click("#mbar"); await p.click(`#filters [data-c="${c}"]`); };
      const vis = (q) => p.evaluate((q) => !!document.querySelector(q).offsetParent, q);
      await p.waitForSelector('#filters [data-c="gls"]', { state: "attached" }); await go("gls");
      const el = await p.waitForSelector("#gls iframe"), f = await el.contentFrame(); await f.waitForSelector(".card");
      assert.equal(p.url(), url); assert.match(await p.textContent("#nttl"), /경제용어/);
      assert.deepEqual([await vis("#gls"), await vis("#newsgrid"), await vis("#brf")], [true, false, false]);
      assert.equal(await f.evaluate(() => [...document.querySelectorAll(".back, h1")].some((x) => x.offsetParent)), false);
      assert.equal(await f.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      const box = await el.boundingBox(); assert.ok(box.height >= 420 && box.width > (wide ? 1000 : 330), JSON.stringify(box));
      if (!wide) assert.ok(await f.evaluate(() => document.querySelector(".card").getBoundingClientRect().top) < 320);
      // 뜻은 칸 안의 옆 창으로 열리고, 뒤로 가면 검색하던 곳으로 돌아와요
      await f.fill("#q", "PER"); await f.waitForFunction(() => /PER/.test(document.querySelector(".card .title").textContent));
      await f.click(".card [data-term]"); assert.equal(await f.isVisible("#drawer"), true);
      await p.evaluate(() => history.back()); await f.waitForSelector("#drawer", { state: "hidden" }); assert.equal(p.url(), url);
      // 다른 항목에 다녀와도 검색어가 남고, 새로고침해도 사전이 열려요
      await go("liq"); assert.deepEqual([await vis("#gls"), await vis("#newsgrid"), await vis("#mon")], [false, true, true]);
      await go("gls"); assert.equal(await f.inputValue("#q"), "PER"); assert.equal(await p.locator("#gls iframe").count(), 1);
      await p.reload(); await p.waitForSelector("#gls iframe"); assert.equal(await vis("#newsgrid"), false);
      // 위쪽 뉴스 검색을 하면 결과가 보여야 해요
      if (wide) { await p.fill("#q", "금리"); await p.waitForFunction(() => document.querySelector("#newsgrid").offsetParent); assert.equal(await vis("#gls"), false); }
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
