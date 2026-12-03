// 투자 뉴스 보드 (Cloudflare Workers 무료 플랜용)
// 1) 화면 제공: https://<내 워커 주소>/ 로 들어오면 GitHub 저장소 docs 폴더의 화면·데이터를 보여줍니다.
//    Cloudflare Access 로 이 워커를 보호하면, 허용한 이메일로 로그인한 사람만 볼 수 있습니다.
// 2) 시세 중계: https://<내 워커 주소>/?u=<네이버 시세 주소(URL 인코딩)>
// 3) 10분마다 GitHub 뉴스 수집 깨우기 (아래 wakeCollector)
// 4) 접속 코드 잠금: Settings → Variables and Secrets 에 ACCESS_CODES(Secret) 를 넣으면
//    그 코드를 아는 사람만 들어올 수 있습니다. 여러 명이면 쉼표로 구분 (예: 코드1,코드2).
//    한 사람의 코드를 지우면 그 사람만 다시 못 들어옵니다. 로그인은 90일 유지됩니다.

const ALLOWED_HOSTS = [
  "polling.finance.naver.com",
  "m.stock.naver.com",
  "api.stock.naver.com",
  "ac.stock.naver.com",
];
const ALLOWED_ORIGINS = [
  "https://shbaek126-arch.github.io",
  "http://localhost:8000",
];

// (선택) 10분마다 GitHub 뉴스 수집을 깨우는 예약 실행.
// Settings → Variables and Secrets 에 GH_TOKEN(Secret) 을 넣고, Triggers → Cron Triggers 에 */10 * * * * 를 추가하면 동작합니다.
async function wakeCollector(env) {
  if (!env.GH_TOKEN) return;
  await fetch("https://api.github.com/repos/shbaek126-arch/invest-board/actions/workflows/collect.yml/dispatches", {
    method: "POST",
    headers: {
      "Authorization": "Bearer " + env.GH_TOKEN,
      "Accept": "application/vnd.github+json",
      "User-Agent": "invest-relay",
    },
    body: JSON.stringify({ ref: "main" }),
  });
}

const REPO_RAW = "https://raw.githubusercontent.com/shbaek126-arch/invest-board/main/docs";
const TYPES = {
  html: "text/html; charset=utf-8", json: "application/json; charset=utf-8", js: "text/javascript; charset=utf-8",
  css: "text/css; charset=utf-8", png: "image/png", svg: "image/svg+xml", ico: "image/x-icon", txt: "text/plain; charset=utf-8",
};

// 화면·데이터 파일을 GitHub 에서 가져와 전달 (1분 단위로 새로 받음)
async function serveSite(url) {
  let path = decodeURIComponent(url.pathname);
  if (path === "/" || path === "") path = "/index.html";
  if (path.includes("..")) return new Response("not found", { status: 404 });
  if (path === "/config.json") {
    return new Response(JSON.stringify({ relay: url.origin }), { headers: { "Content-Type": TYPES.json, "Cache-Control": "no-cache" } });
  }
  const ext = (path.split(".").pop() || "").toLowerCase();
  const bust = Math.floor(Date.now() / 60000);
  const r = await fetch(`${REPO_RAW}${path}?t=${bust}`, { cf: { cacheTtl: 60, cacheEverything: true } });
  if (!r.ok) return new Response("not found", { status: 404 });
  return new Response(r.body, {
    headers: {
      "Content-Type": TYPES[ext] || "application/octet-stream",
      "Cache-Control": "no-cache",
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "no-referrer",
    },
  });
}


// ---------- 접속 코드 잠금 ----------
const COOKIE = "ib_auth";
const DAYS = 90;
const enc = new TextEncoder();
function codesOf(env) {
  return String(env.ACCESS_CODES || "").split(",").map((c) => c.trim()).filter(Boolean);
}
async function sign(code, exp) {
  const key = await crypto.subtle.importKey("raw", enc.encode("ib:" + code), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(String(exp)));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function safeEq(a, b) {
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}
async function loggedIn(request, codes) {
  const m = (request.headers.get("Cookie") || "").match(new RegExp(COOKIE + "=(\\d+)\\.([0-9a-f]{64})"));
  if (!m || Number(m[1]) < Date.now()) return false;
  for (const c of codes) if (safeEq(await sign(c, m[1]), m[2])) return true;
  return false;
}
function loginPage(msg, status = 200) {
  const html = `<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>투자 뉴스 보드</title><style>
:root{color-scheme:light dark}body{margin:0;min-height:100vh;display:grid;place-items:center;background:light-dark(#e7e4df,#141311);color:light-dark(#141414,#ece9e3);font:15px/1.5 "Malgun Gothic","맑은 고딕","Apple SD Gothic Neo",system-ui,sans-serif}
form{background:light-dark(#fff,#1e1d1b);border:1px solid light-dark(#c9c5bd,#3d3a36);padding:28px 24px;width:min(340px,calc(100vw - 32px));box-sizing:border-box}
h1{margin:0 0 4px;font-size:19px}h1 span{display:inline-block;width:10px;height:10px;background:#e0492c;margin-right:8px}
p{margin:0 0 16px;color:light-dark(#6b6862,#9d9991);font-size:13px}input{width:100%;box-sizing:border-box;font:inherit;font-size:16px;padding:10px;border:1px solid light-dark(#c9c5bd,#3d3a36);background:transparent;color:inherit}
button{margin-top:10px;width:100%;padding:10px;font:inherit;font-weight:700;border:0;background:light-dark(#1c1b19,#ece9e3);color:light-dark(#fff,#141414);cursor:pointer}
.err{color:light-dark(#c8371e,#ff7a5c);margin:10px 0 0;font-size:13px}</style></head><body>
<form method="post" action="/login"><h1><span></span>투자 뉴스 보드</h1><p>허락받은 사람만 볼 수 있어요. 접속 코드를 넣어 주세요.</p>
<input name="code" type="password" autocomplete="current-password" placeholder="접속 코드" autofocus required>
<button type="submit">들어가기</button>${msg ? `<p class="err">${msg}</p>` : ""}</form></body></html>`;
  return new Response(html, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Frame-Options": "DENY" } });
}
async function handleLogin(request, codes) {
  const form = await request.formData().catch(() => null);
  const code = String((form && form.get("code")) || "").trim();
  const ok = code && codes.some((c) => safeEq(c, code));
  if (!ok) {
    await new Promise((r) => setTimeout(r, 1500)); // 마구 넣어보기 늦추기
    return loginPage("코드가 맞지 않아요. 다시 확인해 주세요.", 401);
  }
  const exp = Date.now() + DAYS * 864e5;
  return new Response(null, {
    status: 303,
    headers: {
      "Location": "/",
      "Set-Cookie": `${COOKIE}=${exp}.${await sign(code, exp)}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; Secure; SameSite=Lax`,
      "Cache-Control": "no-store",
    },
  });
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(wakeCollector(env));
  },

  async fetch(request, env) {
    const here = new URL(request.url);
    const codes = codesOf(env || {});
    if (codes.length) {
      if (here.pathname === "/login" && request.method === "POST") return handleLogin(request, codes);
      if (here.pathname === "/logout") {
        return new Response(null, { status: 303, headers: { "Location": "/", "Set-Cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax` } });
      }
      if (!(await loggedIn(request, codes))) {
        if (here.searchParams.get("u") || /\.json$/.test(here.pathname)) return new Response("login required", { status: 401 });
        return loginPage("");
      }
    }
    const allowed = [...ALLOWED_ORIGINS, here.origin];
    const origin = request.headers.get("Origin") || "";
    const allowOrigin = allowed.includes(origin) ? origin : here.origin;
    const cors = {
      "Access-Control-Allow-Origin": allowOrigin,
      "Access-Control-Allow-Methods": "GET, OPTIONS",
      "Vary": "Origin",
    };
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });
    if (origin && !allowed.includes(origin)) {
      return new Response("forbidden origin", { status: 403, headers: cors });
    }
    const target = here.searchParams.get("u");
    if (!target) return serveSite(here);
    let url;
    try { url = new URL(target); } catch { return new Response("bad url", { status: 400, headers: cors }); }
    if (url.protocol !== "https:" || !ALLOWED_HOSTS.includes(url.hostname)) {
      return new Response("host not allowed", { status: 403, headers: cors });
    }
    const upstream = await fetch(url.toString(), {
      headers: { "User-Agent": "Mozilla/5.0", "Referer": "https://m.stock.naver.com/" },
      cf: { cacheTtl: 3, cacheEverything: true },
    });
    const body = await upstream.text();
    return new Response(body, {
      status: upstream.status,
      headers: { ...cors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "max-age=3" },
    });
  },
};
