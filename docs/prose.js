/* 설명 글 줄바꿈 (2026-12-24 사용자 요청): 문장을 옆으로 이어 오른쪽 공간을 쓰고, 문장 사이에는 빈칸을 넓게 둬요.
   오른쪽 끝에서 잘리는 문장은 통째로 다음 줄로 내려가고, 긴 괄호 설명도 한 덩어리로 움직여요.
   보드(index.html)와 용어사전(glossary.html)이 함께 써요. 글자는 고치지 않고 문장을 감싸기만 해서(문장 .psn, 사이 빈칸 .psg)
   음성·검색·표 정렬이 읽는 글은 그대로예요. 빼고 싶은 곳은 data-nosb 를 달아요(회귀 테스트 tests/test_prose.mjs). */
(() => {
  const SKIP = "script,style,textarea,select,svg,.news td.h,[contenteditable],[data-nosb]";
  const MIN = 16;      // 이보다 짧은 글은 나누지 않아요
  const ASIDE = 30;    // 문장 가운데 괄호는 이만큼 길 때만 따로 내려요
  const TAIL = 12;     // '…해요(…)' 처럼 문장 끝에 붙은 괄호는 이만큼이면 내려요
  const KEEP = 14;     // '(베트남 18:50)' 처럼 짧은 괄호는 가운데서 갈라지지 않게 묶어요
  const END = /[.!?]+[)\]'"’”」』]*\s+(?=\S)/g;

  /* 글 하나에서 줄을 바꿀 자리와 묶어 둘 괄호를 찾아요. "\n" 은 이미 줄이 바뀐 자리예요 */
  function plan(s) {
    const cuts = new Set(), keep = [], par = [], open = [];
    if (s.trim().length < MIN) return { cuts: [], keep };
    for (let i = 0; i < s.length; i++) {
      if (s[i] === "\n") open.length = 0;
      else if (s[i] === "(") open.push(i);
      else if (s[i] === ")" && open.length) { const a = open.pop(); if (!open.length) par.push([a, i]); }
    }
    const out = [], inside = (i) => par.find(([a, b]) => i > a && i <= b);
    for (const [a, b] of par) {
      const n = b - a - 1, pre = s.slice(0, a), next = s[b + 1];
      const tail = /[요다죠]$/.test(pre) && (next === undefined || /[.,\n]/.test(next)), own = /[.!?]\s+$/.test(pre);
      if (own) out.push(a);
      else if (/\S/.test(pre.split("\n").pop()) && ((tail && n >= TAIL) || (n >= ASIDE && (next === undefined || /[.,\s]/.test(next))))) {
        out.push(a); cuts.add(a);
        const m = /^[.,]*[^\S\n]+(?=\S)/.exec(s.slice(b + 1)); if (m && s[b + 1 + m[0].length] !== "·") cuts.add(b + 1 + m[0].length);
      } else if (n <= KEEP && !s.slice(a, b).includes("\n")) keep.push([a, b + 1]);
    }
    for (const m of s.matchAll(END)) {
      const at = m.index + m[0].length, c = s[m.index - 1] || "", c2 = s[m.index - 2] || " ", nx = s[at], q = inside(m.index);
      if (m[0].includes("\n") || nx === "·" || nx === ")" || nx === ",") continue;
      if (q && at <= q[1] && !out.includes(q[0])) continue;                 // 내리지 않은 괄호 안은 나누지 않아요
      if (!/[가-힣%)\]'"’”」』\d]/.test(c)) continue;                          // U.S. · vs. 같은 영어 줄임말
      if (/\d/.test(c) && (/\d/.test(nx) || !/\S\S\s*\S*\d$/.test(s.slice(0, m.index).split("\n").pop()))) continue; // 2026. 12. 24 · 1. 제목
      if (/[가나다라마바사아자차카타파하]/.test(c) && /[\s\n]/.test(c2)) continue; // 가. 나. 차례
      cuts.add(at);
    }
    return { cuts: [...cuts].filter((i) => i > 0 && i < s.length && s[i - 1] !== "\n" && s[i] !== "\n").sort((x, y) => x - y), keep };
  }

  const css = document.createElement("style");
  css.textContent = ".psn{display:inline-block;vertical-align:top;text-indent:0}.psg{word-spacing:1.3em}.pn{white-space:nowrap}[data-pw]{word-break:keep-all;overflow-wrap:anywhere}";
  document.head.append(css);

  const flows = (e) => getComputedStyle(e).display === "inline";
  /* 줄이 함께 흐르는 글(글자 마디들)을 순서대로 이어요 */
  function gather(box) {
    let s = ""; const L = [];
    const walk = (e) => { for (const n of e.childNodes) {
      if (n.nodeType === 3) { L.push([n, s.length]); s += n.data.replace(/\n/g, " "); }
      else if (n.nodeType !== 1) continue;
      else if (n.tagName === "BR" || n.classList.contains("psg") || n.classList.contains("psn")) s += "\n";
      else if (n.matches(SKIP)) s += "￼";
      else if (flows(n)) walk(n);
      else s += getComputedStyle(n).display.startsWith("inline") ? "￼" : "\n";
    } };
    walk(box); return { s, L };
  }
  function apply({ box, L, p }) {
    const find = (i) => { for (let k = L.length - 1; k >= 0; k--) if (L[k][1] <= i && i < L[k][1] + L[k][0].data.length) return L[k]; };
    const E = [...p.cuts.map((i) => [i, 0]), ...p.keep.map(([a, b]) => [a, b])].sort((x, y) => y[0] - x[0] || y[1] - x[1]);
    const marks = [];
    for (const [i, end] of E) {
      const hit = find(i); if (!hit) continue;
      const [n, at] = hit, o = i - at;
      if (end) {
        if (end - at > n.data.length || n.parentElement.classList.contains("pn")) continue;
        const t = o ? n.splitText(o) : n; t.splitText(end - i);
        const w = document.createElement("span"); w.className = "pn"; t.replaceWith(w); w.append(t);
        if (!o) hit[0] = w.firstChild;
        continue;
      }
      let r = o ? n.splitText(o) : n;
      while (r.parentNode !== box && !prev(r)) r = r.parentNode;
      marks.push(r);
    }
    // 같은 부모 안에서 줄이 바뀌는 곳(<br>·블록)까지를 한 도막으로 보고, 도막을 문장별로 감싸요
    const cut = new Set(marks);
    for (const par of new Set(marks.map((m) => m.parentNode))) {
      const runs = [[]];
      for (const n of [...par.childNodes]) {
        if (n.nodeType === 1 && (n.tagName === "BR" || stops(n))) runs.push([]); else runs[runs.length - 1].push(n);
      }
      for (const run of runs) {
        if (!run.some((n) => cut.has(n))) continue;
        const parts = [[]]; for (const n of run) { if (cut.has(n) && parts[parts.length - 1].length) parts.push([]); parts[parts.length - 1].push(n); }
        parts.forEach((part, k) => {
          const w = document.createElement("span"); w.className = "psn"; part[0].before(w); w.append(...part);
          if (k === parts.length - 1) return;
          // 문장 뒤 빈칸은 밖으로 빼서 넓혀요. 줄 끝에 오면 저절로 사라져요
          let t = w; while (t.lastChild) t = t.lastChild;
          const m = t.nodeType === 3 && /\s+$/.exec(t.data); if (!m) return;
          const g = document.createElement("span"); g.className = "psg"; g.append(t.splitText(m.index)); w.after(g);
        });
      }
    }
  }
  const stops = (n) => n.classList.contains("psn") || n.classList.contains("psg") || !getComputedStyle(n).display.startsWith("inline");
  const prev = (n) => { let x = n.previousSibling; while (x && !x.textContent && x.nodeType !== 1) x = x.previousSibling; return x; };

  /* 작은 제목 눈에 띄게 (2026-12-27 사용자 요청): 줄 맨 앞의 굵은 말("이유", "영향")이 뒤 글과 색이 같으면 묻혀서 안 보여요.
     짧으면 동그란 색 이름표(.lbk), 길거나 숫자가 들었으면 색 글자(.lbkc)로 바꿔요. 뒤 글이 이미 색 글자면 속을 채운 이름표(.lbks)예요.
     종목 이름·숫자·문장 속 강조('기관</b>은')는 제목이 아니라서 그대로 두고, 글자는 고치지 않아요. 빼려면 data-nolbk 를 달아요. */
  const TAG = 14, TAGMAX = 44;
  const hue = (c) => { const m = (c.match(/[\d.]+/g) || []).slice(0, 3).map(Number); return m.length === 3 && Math.max(...m) - Math.min(...m) >= 60; };
  const inl = (n) => n.nodeType === 3 || (n.nodeType === 1 && n.tagName !== "BR" && flows(n));
  function label(b) {
    if (b.classList.contains("lbk") || b.classList.contains("lbkc") || b.classList.contains("mono") || b.childElementCount || b.closest("td,th,button,summary,h1,h2,h3,h4,h5,svg,[data-nolbk]")) return;
    const t = b.textContent.trim(); if (!t || t.length > TAGMAX || (/^[\d$₩+\-−.,%\s]/.test(t) && !/\s[가-힣]{2,}/.test(t)) || !/[가-힣A-Za-z]/.test(t)) return;
    let n = b.nextSibling; while (n && n.nodeType === 8) n = n.nextSibling;
    if (!n || n.nodeType !== 3 || !(/^\s+[^\s·|/)]/.test(n.data) || /^\s*:\s*\S/.test(n.data) || (/^\s+$/.test(n.data) && n.nextSibling && n.nextSibling.nodeType === 1))) return;
    let rest = "", say = ""; for (let x = n; x && x.nodeName !== "BR" && (x.nodeType !== 1 || getComputedStyle(x).display.startsWith("inline")); x = x.nextSibling) { rest += x.textContent; if (x.nodeType === 3 || !x.matches("i,em,.trtag")) say += x.textContent; }
    if (rest.trim().length < 6 || !say.trim()) return; // 뒤에 배지만 있으면 카드 제목이에요
    for (let x = b.previousSibling; x && x.nodeName !== "BR"; x = x.previousSibling) if (x.nodeType !== 8 && x.textContent.trim()) return;
    const p = b.parentElement; if (inl(p) && p.tagName !== "SPAN") return;
    if (/flex|grid/.test(getComputedStyle(p).display)) return;
    const c = getComputedStyle(b); if (c.display !== "inline" || c.borderTopWidth !== "0px" || !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(c.backgroundColor)) return;
    const same = c.color === getComputedStyle(p).color, own = hue(c.color);
    if (t.length > TAG || /[,\d]/.test(t) || /^\s*:/.test(n.data)) { if (!own) b.classList.add("lbkc"); return; }
    b.classList.add("lbk"); if (!own) b.classList.add("lbkt"); else if (same) b.classList.add("lbks");
  }
  css.textContent += ".lbk{display:inline-block;font-weight:700;font-size:.92em;line-height:1.45;padding:0 8px;margin-right:2px;border-radius:10px;white-space:nowrap;background:color-mix(in srgb,currentColor 17%,transparent)}.lbk.lbkt,.lbkc{color:var(--teal,#3cc4b4)!important}.lbk.lbks{background:currentColor;-webkit-text-fill-color:var(--sheet,#0d182a)}";

  /* 설명은 제목 첫 글자 밑에서 시작 (2026-12-28 사용자 요청): 📢 같은 아이콘은 왼쪽 자리(.ihi)에 따로 두고,
     줄이 바뀐 글과 제목 아래 설명(.ihd)은 아이콘 밑이 아니라 첫 글자 밑에 맞춰요. 글자는 고치지 않고 감싸기만 해요.
     표·그래프·단추 줄·테두리가 있는 카드는 제자리에 두고, 빼려면 data-nohg 를 달아요(회귀 테스트 tests/test_hang.mjs). */
  const ICON = /^\s*((?:\p{Extended_Pictographic}|[★☆◆◇■□●○◐▶▷✓✕])[\uFE0F\u200D\p{Extended_Pictographic}]*)(?:\s+|$)/u, SYM = /^[★☆◆◇■□●○◐▶▷✓✕]/;
  const HOLD = "p,li,dd,dt,h2,h3,h4,h5,h6,summary,div,small,label,figcaption,section", NOHG = "script,style,textarea,select,svg,button,nav,[contenteditable],[data-nohg]";
  const HEAD = /^(H[2-6]|DT|SUMMARY)$/, em = (e, r) => parseFloat(getComputedStyle(e).fontSize) * r;
  const boxed = (c) => c.borderTopWidth !== "0px" || c.borderLeftWidth !== "0px" || c.borderBottomWidth !== "0px" || !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(c.backgroundColor);
  const lineOf = (e) => { while (e && e !== document.body && (flows(e) || e.classList.contains("psn") || (e.tagName === "SPAN" && getComputedStyle(e).display === "inline-block" && !boxed(getComputedStyle(e))))) e = e.parentElement; return e; };
  function unhang(box) { box.classList.remove("ihb"); box.style.paddingLeft = box.dataset.hg || ""; delete box.dataset.hg; }
  function hang(box) {
    if (box.classList.contains("ihb")) { if (box.querySelector(".ihi")) return; unhang(box); }
    if (!box.matches(HOLD) || box.closest(NOHG)) return;
    const c = getComputedStyle(box); const flex = /flex/.test(c.display); if (/grid/.test(c.display) || (flex && (!/^H/.test(box.tagName) || !/^(normal|start|flex-start)$/.test(c.justifyContent))) || /^(center|right|end)$/.test(c.textAlign) || c.textIndent !== "0px" || c.whiteSpace.startsWith("pre")) return;
    // 앞에 ▶ 표시가 붙는 제목은 아이콘 자리만 잡고, 안에 든 설명 줄(small)을 첫 글자 밑으로 옮겨요
    const mark = (c.display === "list-item" && c.listStyleType !== "none" && c.listStylePosition === "inside") || !/^(none|normal)$/.test(getComputedStyle(box, "::before").content);
    const subs = mark ? [...box.children].filter((d) => d.tagName === "SMALL" && getComputedStyle(d).display === "block" && !d.classList.contains("ihd")) : []; if (mark && (!subs.length || box.querySelector(".ihi"))) return;
    const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT); let t; while ((t = w.nextNode()) && !t.data.trim()); if (!t) return;
    const m = ICON.exec(t.data); if (!m || lineOf(t.parentElement) !== box) return;
    for (let e = t.parentElement; e !== box; e = e.parentElement) if (!e.classList.contains("psn") && boxed(getComputedStyle(e))) return; // 배지 안의 아이콘
    let rest = t; if (m[0].length === t.data.length) { while ((rest = w.nextNode()) && !rest.data.trim() && rest.data.length === 0); if (!rest || lineOf(rest.parentElement) !== box) return; }
    if (flex && (rest !== t || t.parentElement !== box)) return;
    const r = SYM.test(m[1]) ? 1.2 : 1.45, i = document.createElement("span"); i.className = "ihi"; i.style.setProperty("--hg", r + "em");
    const width = em(t.parentElement, r);
    if (rest === t) t.splitText(m[0].length); else { const sp = /^\s+/.exec(rest.data); if (sp) { const k = rest; k.splitText(sp[0].length); t.after(i); i.append(t, k); } }
    if (!i.firstChild) { t.before(i); i.append(t); }
    if (rest !== t && i.parentElement !== box && !i.parentElement.contains(rest)) i.parentElement.style.marginRight = "0";
    if (flex) { const g = document.createElement("span"); i.before(g); g.append(i, i.nextSibling); } // 가로로 늘어놓은 제목은 아이콘과 이름이 한 덩어리
    if (mark) { i.style.marginLeft = "0"; subs.forEach((d) => shift(d, width)); return; }
    box.dataset.hg = box.style.paddingLeft; box.style.paddingLeft = parseFloat(c.paddingLeft) + width + "px"; box.classList.add("ihb"); box.hgW = width;
  }
  /* 제목 아래 글만: 표·그래프·단추·카드가 들었거나 가운데 맞춤이면 그대로 둬요 */
  const card = (e) => { const c = getComputedStyle(e); return !/^(transparent|rgba\(0, 0, 0, 0\))$/.test(c.backgroundColor) || (c.borderLeftWidth !== "0px" && c.borderRightWidth !== "0px"); };
  const plain = (d) => { if (!/^(P|UL|OL|DL|DD|SMALL|DIV)$/.test(d.tagName) || d.matches(NOHG) || d.querySelector("table,svg,canvas,input,select,img,iframe")) return false;
    const c = getComputedStyle(d); return !/inline|none/.test(c.display) && !card(d) && c.position !== "absolute" && !/^(center|right|end)$/.test(c.textAlign) && !(/flex|grid/.test(c.display) && [...d.children].some(card)) && ![...d.querySelectorAll("div,section,li,dl")].some(card); };
  const shift = (d, w) => { d.style.marginLeft = parseFloat(getComputedStyle(d).marginLeft) + w + "px"; d.classList.add("ihd"); };
  const back = (d) => { d.classList.remove("ihd"); d.style.marginLeft = ""; };
  /* 제목 옆에 있다가 좁아지면 아래로 내려오는 설명: 내려왔을 때만 맞춰요 */
  const fold = (row) => { const t = row.hgT; if (!t || !t.isConnected || !t.offsetWidth) return; const L = [...row.children].filter((d) => d !== t && /^(SMALL|P|SPAN)$/.test(d.tagName) && !card(d));
    L.forEach((d) => d.classList.contains("ihd") && back(d)); if (!t.querySelector(".ihi")) return;
    const a = t.getBoundingClientRect(), low = L.filter((d) => { const b = d.getBoundingClientRect(); return b.width && b.top >= a.bottom - 6 && Math.abs(b.left - a.left) < 4; }); low.forEach((d) => shift(d, t.hgW)); };
  const RO = window.ResizeObserver ? new ResizeObserver((E) => E.forEach((e) => fold(e.target))) : null;
  function under(t) {
    const on = t.classList.contains("ihb") && t.querySelector(".ihi"); let e = t;
    for (let k = 0; k < 2; k++) { const p = e.parentElement, c = p && getComputedStyle(p), row = p && /flex/.test(c.display) && !c.flexDirection.startsWith("column"); if (!row && !(p && p.tagName === "SUMMARY")) break;
      if (row && e === t && c.flexWrap === "wrap" && RO) { p.hgT = t; fold(p); RO.observe(p); } e = p; }
    if (e.tagName !== "HEADER") down(e.nextElementSibling, t, on, e !== t && e.tagName !== "SUMMARY"); // 화면 맨 위 제목 줄은 바로 아래 글만 맞추고 본문 묶음은 밀지 않아요
  }
  function down(d, t, on, top) {
    for (; d && !HEAD.test(d.tagName) && !(top && !/^(P|UL|OL|DL|SMALL)$/.test(d.tagName)); d = d.nextElementSibling) {
      if (t.tagName === "P" && !d.matches("p.sm:not(.ihb)")) break;
      if (d.classList.contains("ihd")) { if (!on) back(d); continue; }
      if (on && !d.style.marginLeft && plain(d)) shift(d, t.hgW);
      else if (d.tagName === "DIV" && !d.matches(NOHG) && getComputedStyle(d).display === "block" && !card(d)) down(d.firstElementChild, t, on); // 카드가 섞인 묶음은 그 안의 글만
    }
  }
  css.textContent += ".ihi{display:inline-block;width:var(--hg);margin-left:calc(var(--hg)*-1);text-indent:0;white-space:nowrap;text-align:left}";
  function hangs(roots) {
    const B = new Set(), H = new Set();
    for (const r of roots) { if (!r.isConnected) continue; const e = r.nodeType === 1 ? r : r.parentElement; if (!e || e.closest(NOHG)) continue;
      const b = lineOf(e); if (b) B.add(b);
      const w = document.createTreeWalker(r, NodeFilter.SHOW_TEXT); let t = r.nodeType === 3 ? r : w.nextNode();
      for (; t; t = w.nextNode()) if (ICON.test(t.data)) { const x = lineOf(t.parentElement); if (x) B.add(x); }
      if (e.parentElement) for (const h of e.parentElement.children) if (HEAD.test(h.tagName)) H.add(h);
      e.querySelectorAll("h2,h3,h4,h5,h6,dt,summary").forEach((h) => H.add(h)); if (HEAD.test(e.tagName)) H.add(e); }
    B.forEach((b) => { if (b !== document.body) hang(b); if (HEAD.test(b.tagName) || (b.tagName === "P" && b.classList.contains("ihb"))) H.add(b); }); H.forEach(under);
  }

  function run(roots) {
    for (const r of roots) if (r.isConnected && r.nodeType === 1) { if (r.tagName === "B" || r.tagName === "STRONG") label(r); r.querySelectorAll("b,strong").forEach(label); }
    const boxes = new Set();
    const add = (t) => {
      if (!/[.!?(]/.test(t.data)) return;
      let e = t.parentElement; if (!e || e.closest(SKIP)) return;
      while (e && e !== document.body && flows(e)) e = e.parentElement;
      if (e) boxes.add(e);
    };
    for (const r of roots) {
      if (!r.isConnected) continue;
      if (r.nodeType === 3) { add(r); continue; }
      const w = document.createTreeWalker(r, NodeFilter.SHOW_TEXT); while (w.nextNode()) add(w.currentNode);
    }
    const jobs = [], wide = [];
    for (const box of boxes) {
      if (box.textContent.trim().length < MIN || box.tagName === "BUTTON") continue;
      const c = getComputedStyle(box); if (/flex|grid/.test(c.display) || /^(pre|nowrap)/.test(c.whiteSpace) || (c.webkitLineClamp && c.webkitLineClamp !== "none")) continue; // 두 줄만 보여 주는 미리보기는 그대로
      if (!box.closest("td,th")) wide.push(box); // 낱말 가운데서 줄이 갈라지지 않게
      const { s, L } = gather(box), p = plan(s); if (box.closest("td,th")) p.keep.length = 0; if (p.cuts.length || p.keep.length) jobs.push({ box, L, p });
    }
    wide.forEach((b) => b.setAttribute("data-pw", "")); jobs.forEach(apply); hangs(roots);
  }
  const tidy = (M) => { const S = new Set(); for (const m of M) for (const n of m.addedNodes) if (n.nodeType === 1 || n.nodeType === 3) S.add(n); if (S.size) { run(S); mo.takeRecords(); } };
  const mo = new MutationObserver(tidy);
  window.proseNow = () => tidy(mo.takeRecords()); // 다시 그리자마자 자리를 재는 코드는 먼저 불러서 줄 맞춤을 끝내요
  const start = () => { run([document.body]); mo.observe(document.body, { childList: true, subtree: true }); };
  window.prosePlan = plan;
  if (document.body && document.readyState !== "loading") start(); else document.addEventListener("DOMContentLoaded", start);
})();
