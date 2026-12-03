// 투자 뉴스 보드 (Cloudflare Workers 무료 플랜용)
// 1) 화면 제공: https://<내 워커 주소>/ 로 들어오면 GitHub 저장소 docs 폴더의 화면·데이터를 보여줍니다.
//    Cloudflare Access 로 이 워커를 보호하면, 허용한 이메일로 로그인한 사람만 볼 수 있습니다.
// 2) 시세 중계: https://<내 워커 주소>/?u=<네이버 시세 주소(URL 인코딩)>
// 3) 10분마다 GitHub 뉴스 수집 깨우기 (아래 wakeCollector)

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

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(wakeCollector(env));
  },

  async fetch(request) {
    const here = new URL(request.url);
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
