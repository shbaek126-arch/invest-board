// 투자 뉴스 보드 시세 중계 서버 (Cloudflare Workers 무료 플랜용)
// 네이버 증권 시세를 받아 투자 뉴스 보드 페이지에만 전달합니다.
// 사용: https://<내 워커 주소>/?u=<네이버 시세 주소(URL 인코딩)>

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

export default {
  async fetch(request) {
    const origin = request.headers.get("Origin") || "";
    const allowOrigin = ALLOWED_ORIGINS.includes(origin) ? origin : ALLOWED_ORIGINS[0];
    const cors = {
      "Access-Control-Allow-Origin": allowOrigin,
      "Access-Control-Allow-Methods": "GET, OPTIONS",
      "Vary": "Origin",
    };
    if (request.method === "OPTIONS") return new Response(null, { headers: cors });
    if (origin && !ALLOWED_ORIGINS.includes(origin)) {
      return new Response("forbidden origin", { status: 403, headers: cors });
    }
    const target = new URL(request.url).searchParams.get("u");
    if (!target) return new Response("ok", { headers: cors });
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
