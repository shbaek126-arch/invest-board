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
    wide.forEach((b) => b.setAttribute("data-pw", "")); jobs.forEach(apply);
  }
  const mo = new MutationObserver((M) => { const S = new Set(); for (const m of M) for (const n of m.addedNodes) if (n.nodeType === 1 || n.nodeType === 3) S.add(n); if (S.size) { run(S); mo.takeRecords(); } });
  const start = () => { run([document.body]); mo.observe(document.body, { childList: true, subtree: true }); };
  window.prosePlan = plan;
  if (document.body && document.readyState !== "loading") start(); else document.addEventListener("DOMContentLoaded", start);
})();
