// 점검 묶음용 화면·음성 견본 (collector/boardcheck.py 가 불러요). 로그인하지 않은 로컬 화면만 열고 바깥 접속은 막아요.
// node boardshots.js <로컬 주소> <저장 폴더> <{"탭": "이름"}>
const { chromium } = require("playwright");
const fs = require("fs"), path = require("path");
const [, , URL_, OUT, CATS] = process.argv;
(async () => {
  const b = await chromium.launch(), cats = JSON.parse(CATS), shots = new Set(), errors = [];
  for (const [tag, o] of [["PC", { viewport: { width: 1280, height: 1500 } }], ["휴대폰", { viewport: { width: 390, height: 1500 }, isMobile: true, deviceScaleFactor: 2 }]]) {
    const p = await (await b.newContext({ locale: "ko-KR", timezoneId: "Asia/Seoul", ...o })).newPage();
    p.on("pageerror", (e) => errors.push(tag + " " + e.message));
    await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    // 누가 무엇을 갖고 있는지 알 수 있는 말(종목 메모, '보유' 이름표)은 화면에서도 빼요. 파일은 고치지 않아요.
    await p.route(/\/(watch|watch_list)\.json/, async (r) => {
      const j = await (await r.fetch()).json(), strip = (o) => { if (Array.isArray(o)) o.forEach(strip); else if (o && typeof o === "object") for (const k of Object.keys(o)) { if (["note", "memo"].includes(k) && typeof o[k] === "string" && o[k].includes("보유")) delete o[k]; else strip(o[k]); } };
      strip(j); r.fulfill({ contentType: "application/json; charset=utf-8", body: JSON.stringify(j) });
    });
    // 음성 글을 뽑으려고 화면 안쪽 함수를 시험용 이름으로 꺼내요(파일은 고치지 않음)
    await p.route("**/index.html", async (r) => {
      const h = (await (await r.fetch()).text()).replaceAll("내 보유·감시 종목", "감시 종목"), i = h.lastIndexOf("const sbCache={};");
      r.fulfill({ contentType: "text/html; charset=utf-8", body: i < 0 ? h : h.slice(0, i) + "window.__x={stockBriefLines,normalizeKoreanTTS,lex:ttsLexLoad,sbLoad,ver:()=>TTS_NORM_VER};" + h.slice(i) });
    });
    await p.goto(URL_);
    await p.waitForTimeout(2500);
    for (const [c, name] of Object.entries(cats)) {
      const ok = await p.evaluate((c) => { const e = document.querySelector(`[data-c="${c}"]`); if (e) e.click(); return !!e; }, c);
      if (!ok) { errors.push(`${tag} ${name} 탭을 찾지 못함`); continue; }
      await p.waitForTimeout(900);
      if (tag === "휴대폰") await p.evaluate(() => { const e = document.getElementById("corr"); if (e) e.scrollIntoView({ block: "start" }); scrollBy(0, -150); });
      await p.evaluate(() => { const w = document.createTreeWalker(document.body, 4); for (let n; (n = w.nextNode());) if (n.data.includes("보유감시")) n.data = n.data.replaceAll("보유감시", "종목감시"); });
      const own = await p.evaluate(() => { const L = [...document.querySelectorAll("body *")].filter((e) => !e.children.length && e.offsetParent && /내 보유|(내가|장기) 보유(?!자)|(?<!큰손 )보유 종목|보유감시/.test(e.textContent) && e.textContent.trim().length < 30 && !e.closest("a")); return L.length ? L[0].textContent.trim() : ""; });
      if (own) { errors.push(`${tag} ${name}: 보유 여부가 보여서 찍지 않음(${own})`); continue; }
      await p.screenshot({ path: path.join(OUT, `${tag}_${name.replace(/[\\/:*?"<>| ]/g, "_")}.jpg`), type: "jpeg", quality: 80 });
      if (tag === "PC") shots.add(name);
    }
    if (tag === "PC") {
      const ids = await p.evaluate(async () => (await (await fetch("watch.json")).json()).items.filter((x) => x.type === "kr").map((x) => [x.id, x.name]));
      const V = await p.evaluate(async (ids) => {
        const X = window.__x; if (!X) return null;
        await X.lex(); await X.sbLoad("kr");
        return ids.map(([id, name]) => { const L = X.stockBriefLines("kr:" + id, "", null) || []; return { name, ver: X.ver(), raw: L, norm: L.map(X.normalizeKoreanTTS) }; });
      }, ids);
      if (!V) errors.push("음성 글을 뽑지 못함");
      else fs.writeFileSync(path.join(OUT, "음성_글.md"), V.map((v) => `## ${v.name} (TTS_NORM_VER ${v.ver})\n\n${v.raw.map((t, i) => `- 화면 글: ${t}\n  - 읽는 글: ${v.norm[i]}`).join("\n")}\n`).join("\n"));
    }
  }
  await b.close();
  console.log(JSON.stringify({ shots: [...shots], errors }));
})().catch((e) => { console.error(e.message); process.exit(1); });
