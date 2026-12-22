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
    // 음성 글을 뽑으려고 화면 안쪽 함수를 시험용 이름으로 꺼내요(파일은 고치지 않음)
    await p.route("**/index.html", async (r) => {
      const h = await (await r.fetch()).text(), i = h.lastIndexOf("const sbCache={};");
      r.fulfill({ contentType: "text/html; charset=utf-8", body: i < 0 ? h : h.slice(0, i) + "window.__x={stockBriefLines,normalizeKoreanTTS,lex:ttsLexLoad,sbLoad,ver:()=>TTS_NORM_VER};" + h.slice(i) });
    });
    await p.goto(URL_);
    await p.waitForTimeout(2500);
    for (const [c, name] of Object.entries(cats)) {
      const ok = await p.evaluate((c) => { const e = document.querySelector(`[data-c="${c}"]`); if (e) e.click(); return !!e; }, c);
      if (!ok) { errors.push(`${tag} ${name} 탭을 찾지 못함`); continue; }
      await p.waitForTimeout(900);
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
