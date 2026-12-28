// 투자 뉴스 보드 (Cloudflare Workers 무료 플랜용)
// 1) 화면 제공: https://<내 워커 주소>/ 로 들어오면 GitHub 저장소 docs 폴더의 화면·데이터를 보여줍니다.
//    Cloudflare Access 로 이 워커를 보호하면, 허용한 이메일로 로그인한 사람만 볼 수 있습니다.
// 2) 시세 중계: https://<내 워커 주소>/?u=<네이버 시세 주소(URL 인코딩)>
// 3) 10분마다 GitHub 뉴스 수집 깨우기 (아래 wakeCollector)
// 4) 아이디·비밀번호 로그인
//    - KV 저장소를 USERS 라는 이름으로 연결 (사용자·관심종목·사람마다 감시 목록 track:u:아이디·모의투자 vpf:아이디·관찰 카드 rvw:아이디·관심 코인 cfav:아이디·추적 코인 cone:아이디·견주는 코인 ccmp:아이디 저장)
//    - Secret ADMIN_ID, ADMIN_PASSWORD = 관리자 계정 (관리자는 /admin 에서 사용자 추가·차단)
//    - 셋 중 하나라도 없으면 잠금 없이 열려 있습니다.
//    - 비밀번호를 거듭 틀리면 15분 잠그고, 계정·목록을 하루 한 번 D1(CRYPTO_DB)에 백업해요(2026-12-22)
// 5-1) 가상자산 가드레일 v2: /api/crypto-board (D1 데이터베이스를 CRYPTO_DB 로 연결하면 지표 보관, 아래 설명 참고)

const ALLOWED_HOSTS = [
  "polling.finance.naver.com",
  "m.stock.naver.com",
  "api.stock.naver.com",
  "ac.stock.naver.com",
];
// 5) 미국 경제 지표 중계: https://<내 워커 주소>/fred?id=ICSA&cosd=2024-01-01
//    FRED(미국 연준 경제 자료)가 GitHub 서버의 접속을 막아서, 수집기가 이 길로 받아요(2026-12-14).
//    공개 자료라 로그인 없이 열어 두되, 아래 목록의 지표만, 3시간 캐시로 받아요.
const FRED_IDS = ["ICSA", "BAMLH0A0HYM2", "CPIAUCSL", "UNRATE", "DEXKOUS", "IRLTLT01KRM156N", "DFEDTARU"];
async function handleFred(here) {
  const id = here.searchParams.get("id") || "";
  const cosd = here.searchParams.get("cosd") || "";
  if (!FRED_IDS.includes(id)) return new Response("unknown id", { status: 400 });
  if (cosd && !/^\d{4}-\d{2}-\d{2}$/.test(cosd)) return new Response("bad date", { status: 400 });
  const u = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + id + (cosd ? "&cosd=" + cosd : "");
  try {
    const r = await fetch(u, { headers: { "User-Agent": "Mozilla/5.0 (invest-board relay)" }, cf: { cacheTtl: 10800, cacheEverything: true } });
    const body = await r.text();
    return new Response(body, { status: r.status, headers: { "Content-Type": "text/csv; charset=utf-8", "Cache-Control": "max-age=3600" } });
  } catch (e) {
    return new Response("fred error", { status: 502 });
  }
}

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

// 종목 감시 목록 저장 -> GitHub 감시 수집(watch.yml)에 목록을 넘겨 바로 저장·수집
const TRACK_MAX = 12;
function cleanTrack(x) {
  if (!x || typeof x !== "object") return null;
  const s = (v, n) => (typeof v === "string" ? v.replace(/[<>"'\\]/g, "").trim().slice(0, n) : "");
  const id = s(x.id, 20), type = s(x.type, 5), name = s(x.name, 40);
  if (!id || !name || !["kr", "us", "coin"].includes(type)) return null;
  if (type === "kr" && !/^[0-9A-Z]{6}$/.test(id)) return null;
  if (type === "us" && !/^[A-Z0-9.\-]{1,12}$/.test(id)) return null;
  if (type === "coin" && !/^[A-Z0-9]{2,10}$/.test(id)) return null;
  const arr = (v) => (Array.isArray(v) ? v.map((w) => s(w, 40)).filter(Boolean).slice(0, 3) : []);
  const o = { id, type, name, since: s(x.since, 10), q_ko: arr(x.q_ko), q_en: arr(x.q_en) };
  if (x.until) o.until = s(x.until, 10);
  if (x.memo) o.memo = s(x.memo, 30);
  if (x.ticker) o.ticker = s(x.ticker, 12);
  if (x.cik) o.cik = Number(x.cik) || undefined;
  return o;
}
// 사용자마다 자기 감시 목록을 KV "track:u:<아이디>" 에 둡니다 (2026-12-14). 관리자만의 목록이 아니라
// 아이디가 있는 사람은 누구나 자기 종목을 넣고 뺄 수 있어요. 수집(watch.yml)은 모든 사람 목록을 합친 종목을 한 번에 모읍니다.
// 합친 목록에는 종목 정보만 들어가고 누가 넣었는지·모의투자 값은 넣지 않습니다(저장소가 공개라서).
const TRACK_ALL_MAX = 30; // 모두 합친 감시 종목 수 (수집 시간 때문에)
const trackKey = (id) => "track:u:" + id;
const todayKst = () => new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 10);
function cleanList(b) {
  const current = (Array.isArray(b && b.current) ? b.current : []).map(cleanTrack).filter(Boolean);
  const ids = new Set(current.map((x) => x.id));
  const past = (Array.isArray(b && b.past) ? b.past : []).map(cleanTrack).filter((x) => x && !ids.has(x.id)).slice(0, 60);
  return { start: String((b && b.start) || todayKst()).slice(0, 10), current, past };
}
// 관리자가 아직 새 방식으로 저장한 적 없으면 예전 목록(track:list → 저장소 watch_list.json)을 이어받기
async function legacyAdminList(env) {
  let L = await env.USERS.get("track:list", "json");
  if (!L) { try { const r = await rawFetch("/watch_list.json"); if (r.ok) L = await r.json(); } catch {} }
  return L;
}
async function getTrack(env, me) {
  const L = await env.USERS.get(trackKey(me.id), "json");
  if (L) return { ...L, mine: true };
  if (me.admin) { const old = await legacyAdminList(env); if (old) return { ...cleanList(old), start: old.start || "2026-12-04", mine: true }; }
  return { start: todayKst(), current: [], past: [], mine: true };
}
// 모든 사람 목록을 합쳐 수집할 종목 목록 만들기
async function trackUnion(env) {
  const aid = adminId(env), lists = [];
  let cursor;
  do {
    const r = await env.USERS.list({ prefix: "track:u:", cursor });
    for (const k of r.keys) { const L = await env.USERS.get(k.name, "json"); if (L) lists.push([k.name.slice(8), L]); }
    cursor = r.list_complete ? null : r.cursor;
  } while (cursor);
  if (!lists.some(([id]) => id === aid)) { const old = await legacyAdminList(env); if (old) lists.push([aid, old]); }
  lists.sort((a, b) => (b[0] === aid) - (a[0] === aid)); // 관리자 설정(검색어 등)을 먼저
  const cur = new Map(), past = new Map(), cnt = new Map();
  for (const [id, L] of lists) {
    for (const c of (L.current || []).map(cleanTrack).filter(Boolean)) {
      cnt.set(c.id, (cnt.get(c.id) || 0) + 1);
      const o = cur.get(c.id);
      const adm = id === aid ? true : undefined;
      if (!o) { const n = { ...c, adm }; delete n.memo; delete n.until; cur.set(c.id, n); }
      else { if (c.since && (!o.since || c.since < o.since)) o.since = c.since; if (adm) o.adm = true; }
    }
    for (const c of (L.past || []).map(cleanTrack).filter(Boolean)) {
      const o = past.get(c.id);
      if (!o) { const n = { ...c }; delete n.memo; past.set(c.id, n); }
      else { if (c.since && (!o.since || c.since < o.since)) o.since = c.since; if (c.until && (!o.until || c.until > o.until)) o.until = c.until; }
    }
  }
  const current = [...cur.values()].sort((a, b) => (b.adm ? 1 : 0) - (a.adm ? 1 : 0) || cnt.get(b.id) - cnt.get(a.id)).slice(0, TRACK_ALL_MAX);
  const ids = new Set(current.map((x) => x.id));
  const pastL = [...past.values()].filter((x) => !ids.has(x.id)).sort((a, b) => String(b.until || "").localeCompare(String(a.until || ""))).slice(0, 40);
  current.forEach((x) => { if (!x.adm) delete x.adm; });
  return { start: "2026-12-04", current, past: pastL };
}
async function saveTrack(request, env, me) {
  const b = await request.json().catch(() => null);
  if (!b) return json({ error: "잘못된 목록" }, 400);
  if (Array.isArray(b.current) && b.current.length > TRACK_MAX) return json({ error: `감시 종목은 ${TRACK_MAX}개까지예요` }, 400);
  const list = { ...cleanList(b), updated: new Date().toISOString() };
  const prev = await env.USERS.get(trackKey(me.id), "json");
  await env.USERS.put(trackKey(me.id), JSON.stringify(list));
  // 순서만 바꾼 경우(종목 구성이 같음)에는 다시 모으지 않아요 (2026-12-14 ▲▼ 순서 바꾸기)
  const ids = (L) => (L && Array.isArray(L.current) ? L.current.map((x) => x && x.id).sort().join(",") : null);
  if (prev && ids(prev) === ids(list)) return json({ ok: true, dispatched: null, reordered: true });
  if (!env.GH_TOKEN) return json({ ok: true, dispatched: false });
  const all = await trackUnion(env);
  const r = await fetch("https://api.github.com/repos/shbaek126-arch/invest-board/actions/workflows/watch.yml/dispatches", {
    method: "POST",
    headers: { "Authorization": "Bearer " + env.GH_TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "invest-relay" },
    body: JSON.stringify({ ref: "main", inputs: { list: JSON.stringify(all) } }),
  });
  const got = new Set(all.current.map((x) => x.id));
  const skipped = list.current.filter((x) => !got.has(x.id)).map((x) => x.name); // 전체 한도(30개)에 걸려 아직 못 모으는 종목
  return json({ ok: true, dispatched: r.ok, status: r.status, skipped });
}

// 🌱 투자검토 관찰 카드: 아이디마다 따로 (2026-12-25). 카드 글은 저장소 review_ai.json 하나를 함께 쓰고, 누가 무엇을 보는지는 KV 에만 둬요.
//   관리자 목록 = review_ai.json 의 카드(hid 에 적힌 것은 빼고). 다른 아이디 = KV "rvw:<아이디>".
// 바꿀 때마다 관리자가 아닌 아이디들의 목록을 합쳐(아이디는 빼고) review_req.yml 에 넘겨요. 새 회사의 카드는 일요일 아침 보이토스가 만들어요.
const RVW_MAX = 12, RVW_ALL_MAX = 30; // 한 아이디, 관리자 말고 모두 합쳐서 (카드는 매주 다시 쓰니 작업량 때문에)
const RVW_RX = /^(kr:[0-9A-Z]{6}|us:[A-Z0-9.\-]{1,12})$/;
const rvwKey = (id) => "rvw:" + id;
const getRvw = async (env, id) => (await env.USERS.get(rvwKey(id), "json")) || { list: [], past: [] };
// 관리자 말고 다른 아이디들의 목록 합치기. 방금 바꾼 사람(who)의 목록은 KV 에 늦게 보일 수 있어 mine 으로 받아요
async function rvwOthers(env, who, mine) {
  const lists = mine ? [mine] : [], M = new Map();
  let cursor;
  do {
    const r = await env.USERS.list({ prefix: "rvw:", cursor });
    for (const k of r.keys) if (k.name !== rvwKey(who || "")) { const L = await env.USERS.get(k.name, "json"); if (L) lists.push(L); }
    cursor = r.list_complete ? null : r.cursor;
  } while (cursor);
  for (const L of lists) for (const x of L.list || []) if (RVW_RX.test(x.id) && !M.has(x.id)) M.set(x.id, { id: x.id, name: x.name });
  return [...M.values()];
}
const reviewSend = (env, req) => fetch("https://api.github.com/repos/shbaek126-arch/invest-board/actions/workflows/review_req.yml/dispatches", {
  method: "POST",
  headers: { "Authorization": "Bearer " + env.GH_TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "invest-relay" },
  body: JSON.stringify({ ref: "main", inputs: { req: JSON.stringify({ ...req, at: Date.now() }) } }),
});
// 계정을 지우거나 백업에서 되살린 뒤 합친 목록을 다시 맞추기. 실패해도 다음에 누가 목록을 바꿀 때 맞춰져요
async function reviewSync(env, who, mine) {
  if (env.GH_TOKEN) await reviewSend(env, { act: "sync", others: await rvwOthers(env, who, mine) }).catch(() => {});
}
async function reviewReq(request, env, me) {
  const b = await request.json().catch(() => null);
  const act = b && b.act, id = String((b && b.id) || "");
  if (!["add", "del"].includes(act) || !RVW_RX.test(id)) return json({ error: "잘못된 요청" }, 400);
  const name = String((b && b.name) || "").replace(/[<>"'\\]/g, "").trim().slice(0, 40) || id.split(":")[1];
  if (!env.GH_TOKEN) return json({ error: "GH_TOKEN 이 없어요" }, 500);
  if (me.admin) {
    const r = await reviewSend(env, { act, id, name, others: await rvwOthers(env) });
    return r.ok ? json({ ok: true }) : json({ error: "요청을 못 보냈어요 (" + r.status + ")" }, 502);
  }
  const L = await getRvw(env, me.id), day = todayKst(), had = L.list.find((x) => x.id === id);
  if (act === "add") {
    if (had) return json({ ok: true, ...L });
    if (L.list.length >= RVW_MAX) return json({ error: `관찰 카드는 ${RVW_MAX}곳까지예요. 먼저 하나를 빼 주세요` }, 400);
    L.list = [...L.list, { id, name, d: day }];
    L.past = L.past.filter((x) => x.id !== id);
  } else {
    if (!had) return json({ ok: true, ...L });
    L.list = L.list.filter((x) => x.id !== id);
    L.past = [{ ...had, until: day }, ...L.past.filter((x) => x.id !== id)].slice(0, 40);
  }
  const others = await rvwOthers(env, me.id, L);
  if (act === "add" && others.length > RVW_ALL_MAX) return json({ error: "지금은 모두 합친 관찰 카드가 꽉 찼어요. 자리가 나면 다시 넣어 주세요" }, 400);
  const r = await reviewSend(env, { act: "sync", others });
  if (act === "add" && !r.ok) return json({ error: "요청을 못 보냈어요 (" + r.status + ")" }, 502);
  L.updated = new Date().toISOString();
  await env.USERS.put(rvwKey(me.id), JSON.stringify(L));
  return json({ ok: true, ...L });
}

// ⭐ 관심 코인 8종과 코인 추적 1종: 아이디마다 따로 (2026-12-27). KV "cfav:<아이디>" = {list}, "cone:<아이디>" = {one, past}.
// "ccmp:<아이디>" = {list} 는 코인 추적_1종의 견주기 표. on 이 false 면 표에만 남고 모으지 않아요 (2026-12-28).
// 바꿀 때마다 모두의 코인을 합쳐(아이디는 빼고) coin_req.yml 에 넘기면 바로 한 번 모으고, 그 뒤로는 crypto.yml 이 30분마다 이어서 모아요.
const COIN_MAX = 8, COIN_ALL_MAX = 40, COIN_PAST = 10; // 한 아이디, 모두 합쳐서(coinpool.py MAX 와 같게), 지난 추적 코인
// 고른 적 없는 아이디가 보는 처음 목록. 늘 모아요
const COIN_BASE = [["bitcoin", "BTC", "비트코인"], ["ethereum", "ETH", "이더리움"], ["ripple", "XRP", "XRP"], ["solana", "SOL", "솔라나"]].map(([id, s, n]) => ({ id, s, n }));
// 아무도 고르지 않아도 늘 모으는 코인이자 견주기 표의 처음 목록 (coinpool.py ALWAYS 와 같게)
const COIN_ALWAYS = [...COIN_BASE, ...[["stellar", "XLM", "스텔라루멘"]].map(([id, s, n]) => ({ id, s, n }))], CMP_MAX = 12;
const cfavKey = (id) => "cfav:" + id, coneKey = (id) => "cone:" + id, ccmpKey = (id) => "ccmp:" + id;
function cleanCoin(x) {
  if (!x || typeof x !== "object" || !/^[a-z0-9][a-z0-9._\-]{0,79}$/.test(String(x.id || ""))) return null;
  const s = String(x.s || "").replace(/[^0-9A-Za-z._$\-]/g, "").slice(0, 15).toUpperCase();
  const n = String(x.n || "").replace(/[<>"'\\]/g, "").trim().slice(0, 40);
  return s ? { id: String(x.id), s, n: n || s } : null;
}
async function getCoins(env, id) {
  const [f, o, c] = await Promise.all([cfavKey(id), coneKey(id), ccmpKey(id)].map((k) => env.USERS.get(k, "json")));
  return { fav: f && Array.isArray(f.list) ? f.list : null, one: (o && o.one) || null, past: (o && o.past) || [], cmp: c && Array.isArray(c.list) ? c.list : null };
}
// 모두의 코인 합치기. 방금 바꾼 값은 KV 에 늦게 보일 수 있어 fresh({열쇠: 새 값 또는 null})로 받아요
async function coinUnion(env, fresh = {}) {
  const M = new Map(COIN_ALWAYS.map((c) => [c.id, c])), put = (x) => { const c = cleanCoin(x); if (c && !M.has(c.id)) M.set(c.id, c); };
  const add = (k, v) => { if (v) (k.startsWith("cone:") ? [v.one] : (v.list || []).filter((c) => c && c.on !== false)).forEach(put); };
  for (const prefix of ["cfav:", "cone:", "ccmp:"]) {
    let cursor;
    do {
      const r = await env.USERS.list({ prefix, cursor });
      for (const k of r.keys) if (!(k.name in fresh)) add(k.name, await env.USERS.get(k.name, "json"));
      cursor = r.list_complete ? null : r.cursor;
    } while (cursor);
  }
  for (const [k, v] of Object.entries(fresh)) add(k, v);
  return [...M.values()];
}
const coinSend = (env, list) => fetch("https://api.github.com/repos/shbaek126-arch/invest-board/actions/workflows/coin_req.yml/dispatches", {
  method: "POST",
  headers: { "Authorization": "Bearer " + env.GH_TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "invest-relay" },
  body: JSON.stringify({ ref: "main", inputs: { list: JSON.stringify(list) } }),
});
// 계정을 지우거나 백업에서 되살린 뒤 합친 목록 다시 맞추기. 실패해도 다음에 누가 코인을 바꿀 때 맞춰져요
async function coinSync(env, fresh) {
  if (env.GH_TOKEN) await coinSend(env, (await coinUnion(env, fresh)).slice(0, COIN_ALL_MAX)).catch(() => {});
}
async function saveCoins(request, env, me) {
  const b = await request.json().catch(() => null);
  const isFav = !!b && Array.isArray(b.fav), isCmp = !isFav && !!b && Array.isArray(b.cmp);
  if (!isFav && !isCmp && !(b && b.one)) return json({ error: "잘못된 요청" }, 400);
  const now = await getCoins(env, me.id), at = new Date().toISOString();
  let key, val, before;
  if (isFav) {
    if (b.fav.length > COIN_MAX) return json({ error: `관심 코인은 ${COIN_MAX}종까지예요. 먼저 하나를 빼 주세요` }, 400);
    const list = b.fav.map(cleanCoin);
    if (list.includes(null)) return json({ error: "잘못된 코인" }, 400);
    key = cfavKey(me.id); before = now.fav || COIN_BASE;
    val = { list: list.filter((c, i) => list.findIndex((x) => x.id === c.id) === i), updated: at };
  } else if (isCmp) {
    if (b.cmp.length > CMP_MAX) return json({ error: `견주는 코인은 ${CMP_MAX}종까지예요. 먼저 하나를 빼 주세요` }, 400);
    const list = b.cmp.map((x) => { const c = cleanCoin(x); return c && { ...c, on: x.on !== false }; });
    if (list.includes(null)) return json({ error: "잘못된 코인" }, 400);
    key = ccmpKey(me.id); before = (now.cmp || COIN_ALWAYS).filter((c) => c.on !== false);
    val = { list: list.filter((c, i) => list.findIndex((x) => x.id === c.id) === i), updated: at };
  } else {
    const one = cleanCoin(b.one), day = todayKst(), sd = String(b.one.since || "");
    if (!one) return json({ error: "잘못된 코인" }, 400);
    if (now.one && now.one.id === one.id) return json({ ok: true, dispatched: null, ...now }); // 같은 코인이면 시작일을 그대로 둬요
    one.since = /^\d{4}-\d{2}-\d{2}$/.test(sd) && !isNaN(Date.parse(sd)) && sd <= day ? sd : day;
    key = coneKey(me.id); before = now.one ? [now.one] : [];
    val = { one, past: (now.one ? [{ ...now.one, until: day }, ...now.past] : now.past).slice(0, COIN_PAST), updated: at };
  }
  const had = new Set(before.map((x) => x.id)), next = isFav ? val.list : isCmp ? val.list.filter((c) => c.on) : [val.one], added = next.filter((x) => !had.has(x.id));
  const all = await coinUnion(env, { [key]: val });
  if (added.length && all.length > COIN_ALL_MAX) return json({ error: "지금은 모두 합친 코인이 꽉 찼어요. 자리가 나면 다시 넣어 주세요" }, 400);
  await env.USERS.put(key, JSON.stringify(val));
  const out = { ...now, ...(isFav ? { fav: val.list } : isCmp ? { cmp: val.list } : { one: val.one, past: val.past }) };
  if (!added.length && next.length === before.length && !b.again) return json({ ok: true, dispatched: null, ...out }); // 순서만 바꾼 경우(again 은 화면의 다시 모으기)
  const r = env.GH_TOKEN ? await coinSend(env, all.slice(0, COIN_ALL_MAX)).catch(() => null) : null;
  return json({ ok: true, dispatched: !!(r && r.ok), ...out });
}

// 🔬 딥리서치 초안 요청 (2026-12-21): DRAFT 종목의 '📝 초안 요청' — 관리자만. research_req.yml 이
// docs/watch_research.json settings.queue 에 넣고, 다음 딥리서치 예약 정리가 그 종목 초안을 만들어요.
async function researchReq(request, env, me) {
  if (!me.admin) return json({ error: "딥리서치 초안 요청은 관리자만 할 수 있어요" }, 403);
  const b = await request.json().catch(() => null);
  const id = String((b && b.id) || "").trim();
  if (!/^[0-9A-Z][0-9A-Z.\-]{0,11}$/.test(id)) return json({ error: "잘못된 종목 코드" }, 400);
  const name = String((b && b.name) || "").replace(/[<>"'\\]/g, "").trim().slice(0, 40);
  if (!env.GH_TOKEN) return json({ error: "GH_TOKEN 이 없어요" }, 500);
  const r = await fetch("https://api.github.com/repos/shbaek126-arch/invest-board/actions/workflows/research_req.yml/dispatches", {
    method: "POST",
    headers: { "Authorization": "Bearer " + env.GH_TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "invest-relay" },
    body: JSON.stringify({ ref: "main", inputs: { req: JSON.stringify({ id, name }) } }),
  });
  if (!r.ok) return json({ error: "요청을 못 보냈어요 (" + r.status + ")" }, 502);
  return json({ ok: true });
}

// 💼 모의투자: 사용자마다 종목별 수량(q)·평단가(a)를 KV "vpf:<아이디>" 에만 저장 (저장소·수집에는 절대 보내지 않음)
function cleanVpf(b) {
  const pos = {};
  const src = b && typeof b.pos === "object" && b.pos ? b.pos : {};
  for (const [id, v] of Object.entries(src).slice(0, 80)) {
    if (!/^[0-9A-Z.\-]{1,20}$/.test(id) || !v || typeof v !== "object") continue;
    const ok = (q, a) => q > 0 && q <= 1e12 && a > 0 && a <= 1e12;
    if (Array.isArray(v.lots)) { // 한 종목을 계좌 여러 개로 나눠 넣기 (최대 5개, 이름 12자)
      const lots = v.lots.slice(0, 5).map((l) => ({ n: String((l && l.n) || "").replace(/[<>"'\\]/g, "").trim().slice(0, 12), q: Number(l && l.q), a: Number(l && l.a) })).filter((l) => ok(l.q, l.a));
      if (lots.length) pos[id] = { lots };
      continue;
    }
    const q = Number(v.q), a = Number(v.a);
    if (!ok(q, a)) continue;
    pos[id] = { q, a };
  }
  return { ok: !!(b && b.ok), pos, updated: new Date().toISOString() };
}

const RAW = "https://raw.githubusercontent.com/shbaek126-arch/invest-board";
// 수집 자료는 기록이 쌓이지 않는 'data' 브랜치에 있습니다 (저장소가 커지지 않게).
// 사람이 쓰는 몇 개 파일과 화면(index.html)은 main 에 있습니다. data 에 없으면 main 에서 찾습니다.
// 사람·예약 작업이 main 에 직접 쓰는 파일 (collector/datasync.py 의 MAIN_ONLY 와 같게, 2026-12-18)
const MAIN_ONLY = new Set(["/coin_track_ai.json", "/index.html", "/coins.json", "/advisor.json", "/briefing_ai.json", "/news_why.json",
  "/discover_ai.json", "/review_ai.json", "/profile_ai.json", "/checks_ai.json", "/watch_ai.json", "/watch_research.json", "/industry_ai.json", "/flow_ai.json", "/commodity_ai.json", "/tts_lexicon.json"]);
const TYPES = {
  html: "text/html; charset=utf-8", json: "application/json; charset=utf-8", js: "text/javascript; charset=utf-8",
  css: "text/css; charset=utf-8", png: "image/png", svg: "image/svg+xml", ico: "image/x-icon", txt: "text/plain; charset=utf-8",
  mp3: "audio/mpeg",
};

// 파일 하나를 data 브랜치 → main 순서로 가져오기 (1분 단위로 새로 받음)
// 2026-12-25: GitHub raw 가 Cloudflare 쪽 요청에 가끔 파일을 안 줘서 카드가 비고 첫 화면이 'not found' 로 나왔어요. 그래서 세 길로 받아요:
//   ① raw → ② GitHub API(GH_TOKEN 으로, 시간당 5,000번까지) → ③ 10분마다 돌아가며 KV 에 보관해 둔 사본(file:<경로>)
//   진짜 없는 파일(404)일 때만 다음 브랜치를 봐요. 받기에 실패했다고 main 의 옛 복사본을 보여 주지 않아요.
const GH_API = "https://api.github.com/repos/shbaek126-arch/invest-board/contents/docs";
let ENV = {}; // 요청·예약 실행이 시작될 때 넣어 둬요 (열쇠와 KV)
const SNAP = ["/index.html", "/prose.js", "/glossary.html", "/review_ai.json", "/advisor.json", "/checks_ai.json", "/briefing_ai.json", "/discover_ai.json", "/watch_ai.json", "/industry_ai.json", "/flow_ai.json", "/news_why.json",
  "/profile_ai.json", "/watch_research.json", "/coins.json", "/tts_lexicon.json", "/news.json", "/watch.json", "/review.json", "/discover.json", "/market/idx.json", "/market/kr.json", "/market/us.json", "/market/coins.json",
  "/insights.json", "/briefing.json", "/now_brief.json", "/hangyeol.json", "/themes.json", "/theme_perf.json", "/theme_flow.json", "/flows.json", "/indicators.json", "/events.json", "/horizons.json", "/feeds.json", "/commodities.json", "/commodity_ai.json", "/data/commodity_guide.json", "/data/commodity_firms.json", "/agenda.json", "/crypto.json", "/coin_pool.json", "/coin_index.json", "/coin_px.json", "/coin_track.json", "/coin_track_ai.json", "/xrp.json",
  "/trade.json", "/ownership.json", "/corrections.json", "/health.json", "/score.json", "/card_fin.json", "/data/event_guide.json", "/data/event_calendar.json", "/data/event_ai.json", "/data/monitor_guide.json", "/data/read_guide.json", "/data/glossary.json"];
async function tryFetch(url, init, ms = 8000) { // 답이 늦으면 끊고 다음 길로. 답이 오기 시작한 뒤에는 끊지 않아요
  const c = new AbortController(), t = setTimeout(() => c.abort(), ms);
  try { return await fetch(url, { ...init, signal: c.signal }); } catch { return null; } finally { clearTimeout(t); }
}
const drop = async (r) => { try { await r?.body?.cancel(); } catch {} };
const withSrc = (r, src, why) => { const h = new Headers(r.headers); h.set("X-Board-Source", src); if (why.length) h.set("X-Board-Why", why.join(", ")); return new Response(r.body, { status: 200, headers: h }); };
async function rawFetch(path, ttl = 60, snap = true) {
  const bust = Math.floor(Date.now() / (ttl * 1000)), cf = { cacheEverything: true, cacheTtlByStatus: { "200-299": ttl, "404": ttl, "400-403": -1, "405-599": -1 } }, why = []; // 실패한 답(429 등)은 보관하지 않아요. 예전에는 이것도 1분씩 보관돼 계속 실패했어요
  let missing = true; // 모든 브랜치가 404 라고 답했는지
  for (const br of MAIN_ONLY.has(path) ? ["main"] : ["data", "main"]) {
    const a = await tryFetch(`${RAW}/${br}/docs${path}?t=${bust}`, { cf });
    if (a && a.ok) return withSrc(a, "raw", why);
    await drop(a);
    if (a && a.status === 404) continue;
    why.push("raw " + (a ? a.status : "timeout"));
    if (ENV.GH_TOKEN) {
      const b = await tryFetch(`${GH_API}${path.split("/").map(encodeURIComponent).join("/")}?ref=${br}&t=${bust}`, { cf, headers: { "Authorization": "Bearer " + ENV.GH_TOKEN, "Accept": "application/vnd.github.raw+json", "User-Agent": "invest-relay" } });
      if (b && b.ok) return withSrc(b, "api", why);
      await drop(b);
      if (b && b.status === 404) continue;
      why.push("api " + (b ? b.status : "timeout"));
    }
    missing = false;
    break;
  }
  if (missing) return new Response("not found", { status: 404, headers: why.length ? { "X-Board-Why": why.join(", ") } : {} });
  if (snap && ENV.USERS && SNAP.includes(path)) {
    try {
      const { value, metadata } = await ENV.USERS.getWithMetadata("file:" + path, "stream");
      if (value) return new Response(value, { status: 200, headers: { "X-Board-Source": "saved " + ((metadata && metadata.at) || ""), "X-Board-Why": why.join(", ") } });
    } catch {}
  }
  console.log("파일을 못 받음", path, why.join(", "));
  return new Response("upstream " + why.join(", "), { status: 503, headers: { "X-Board-Why": why.join(", ") } });
}
// 10분마다 가장 오래된 사본 2개만 새로 보관 (하루 KV 쓰기 288번, 무료 한도 1,000번). 처음에는 없는 것을 한 번에 8개씩 채워요
async function snapSave(env) {
  if (!env.USERS) return 0;
  const at = new Map((await env.USERS.list({ prefix: "file:" })).keys.map((k) => [k.name.slice(5), (k.metadata && k.metadata.at) || ""]));
  const none = SNAP.filter((p) => !at.has(p)), old = SNAP.filter((p) => at.has(p)).sort((a, b) => (at.get(a) < at.get(b) ? -1 : 1));
  let n = 0;
  for (const p of none.length ? none.slice(0, 8) : old.slice(0, 2)) {
    const r = await rawFetch(p, 60, false);
    if (!r.ok) { await drop(r); continue; }
    try { const body = await r.arrayBuffer(); if (!body.byteLength) continue; await env.USERS.put("file:" + p, body, { metadata: { at: new Date().toISOString() } }); n++; } catch (e) { console.log("사본 보관 실패", p, e && e.name); }
  }
  return n;
}
// 세 길이 모두 막혔을 때의 첫 화면: 까닭을 적고 20초 뒤 저절로 다시 열어요
const downPage = (why) => new Response(`<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="refresh" content="20"><title>인베스트 보드</title></head><body style="background:#0b1526;color:#dfe7f3;font-family:'Malgun Gothic',sans-serif;padding:40px;line-height:1.7"><h1 style="color:#d9b35a;font-size:20px">보드 파일을 잠시 받지 못하고 있어요</h1><p>자료와 내 목록은 지워지지 않았어요. 20초마다 저절로 다시 열어요.</p><p style="color:#8fa3bf;font-size:13px">까닭: ${escH(why)}</p></body></html>`, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "Retry-After": "20" } });

// 화면·데이터 파일 전달. 내용이 그대로면 304(바뀐 것 없음)만 보내서 다시 받지 않게 합니다.
async function serveSite(url, request) {
  let path = decodeURIComponent(url.pathname);
  if (path === "/" || path === "") path = "/index.html";
  if (path.includes("..")) return new Response("not found", { status: 404 });
  if (path === "/config.json") {
    return new Response(JSON.stringify({ relay: url.origin }), { headers: { "Content-Type": TYPES.json, "Cache-Control": "no-cache" } });
  }
  const ext = (path.split(".").pop() || "").toLowerCase();
  const r = await rawFetch(path);
  const why = r.headers.get("X-Board-Why") || "";
  if (!r.ok) return r.status === 404 ? new Response("not found", { status: 404 }) : path === "/index.html" ? downPage(why) : new Response("upstream " + why, { status: 503, headers: { "Cache-Control": "no-store", "X-Board-Why": why } });
  const headers = {
    "Content-Type": TYPES[ext] || "application/octet-stream",
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Board-Source": r.headers.get("X-Board-Source") || "",
  };
  if (why) headers["X-Board-Why"] = why;
  const etag = r.headers.get("ETag");
  if (etag) {
    headers["ETag"] = etag;
    const tag = (t) => t.trim().replace(/^W\//, "");
    const inm = (request && request.headers.get("If-None-Match")) || "";
    if (inm && inm.split(",").some((t) => tag(t) === tag(etag))) {
      try { await r.body?.cancel(); } catch {}
      return new Response(null, { status: 304, headers });
    }
  }
  return new Response(r.body, { headers });
}

// ---------- 🔊 종목 개별 브리핑: 누르는 순간 선희 음성 만들기 (2026-12-07) ----------
// 화면이 대본 조각 [[글, 뒤 쉼(초)], ...] 을 POST /api/tts 로 보내면, 조각마다 마이크로소프트 음성 서버(edge-tts 와 같은 곳)에서
// 선희 목소리를 받아 사이에 조용한 구간을 넣어 이은 mp3 하나를 돌려줍니다. 같은 대본은 KV 에 이틀 보관해 다시 만들지 않아요.
// 음성 서버 입장권은 GitHub Actions 가 최신 edge-tts 로 48시간치를 미리 계산해 둔 docs/tts_token.json 을 씁니다(1시간마다 갱신).
const TTS_VOICE = "ko-KR-SunHiNeural";
const TTS_RATE = "+3%"; // 모든 브리핑과 같은 빠르기 (collector/ttsnorm.py RATE)
const ttsRate = (t) => (t.length > 55 ? "-2%" : TTS_RATE); // 긴 문장은 조금 천천히 (ttsnorm.py RATE_LONG·EASE_LEN, 2026-12-24)
// 발음 정규화 판 (2026-12-18). 화면이 보낸 판(norm)과 함께 보관 열쇠에 넣어, 규칙이 바뀌면 옛 음성(예: '악재 0건'을 '공건'으로 읽은 것)을 다시 쓰지 않아요.
// 규칙은 화면(docs/index.html normalizeKoreanTTS)과 collector/ttsnorm.py, 낱말은 docs/tts_lexicon.json 에 있어요.
const TTS_NORM_VER = "8"; // 2026-12-25: 숫자를 말하는 그대로 한글로 풀어 쓰기. 화면이 보내는 norm 값에 사전 판이 들어 있어 배포 전에도 옛 음성은 다시 쓰지 않아요
// 예전 화면이 고치지 않은 글을 보내도 '0건' 이 '공건' 으로 읽히지 않게 마지막으로 한 번 더 (홀로 선 0 + 한글 -> 영)
const ttsSafe = (t) => t.replace(/(?<![\d.,])0(?![\d.,])(?=\s?[가-힣])/g, "영");
// 24kHz·48kbps·모노 mp3 의 조용한 프레임 하나(0.024초)
const SIL_FRAME = Uint8Array.from(atob("//NkxHwAAANIAAAAAFVVVVVVVVVMQU1FMy4xMDBVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"), (c) => c.charCodeAt(0));
let ttsTok = null, ttsTokAt = 0;
async function ttsToken() {
  if (!ttsTok || Date.now() - ttsTokAt > 30 * 60e3) {
    const r = await rawFetch("/tts_token.json", 600);
    if (r.ok) { ttsTok = await r.json(); ttsTokAt = Date.now(); }
  }
  if (!ttsTok) throw new Error("입장권 파일 없음");
  const now = Date.now() / 1000, slot = String(Math.floor(now - (now % 300)));
  const gec = ttsTok.slots && ttsTok.slots[slot];
  if (!gec) { ttsTokAt = 0; throw new Error("입장권 기간 지남"); }
  return { ...ttsTok, gec };
}
const xmlEsc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");
const hex32 = () => [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
async function ttsOne(text, tok) {
  const url = `https://${tok.base}/edge/v1?TrustedClientToken=${tok.client_token}&ConnectionId=${hex32()}&Sec-MS-GEC=${tok.gec}&Sec-MS-GEC-Version=${tok.gec_version}`;
  const headers = { ...(tok.headers || {}), Upgrade: "websocket", Cookie: `muid=${hex32().toUpperCase()};` };
  delete headers["Accept-Encoding"];
  const resp = await fetch(url, { headers });
  const ws = resp.webSocket;
  if (!ws) throw new Error("음성 서버 연결 실패 " + resp.status);
  ws.accept();
  const parts = [];
  const done = new Promise((ok, bad) => {
    const timer = setTimeout(() => { try { ws.close(); } catch {} bad(new Error("음성 서버 응답 없음")); }, 25e3);
    ws.addEventListener("message", (ev) => {
      if (typeof ev.data === "string") {
        if (ev.data.includes("Path:turn.end")) { clearTimeout(timer); try { ws.close(1000); } catch {} ok(); }
        return;
      }
      const b = new Uint8Array(ev.data);
      if (b.length < 2) return;
      const hl = (b[0] << 8) | b[1];
      const head = new TextDecoder().decode(b.subarray(2, 2 + hl));
      if (head.includes("Path:audio") && b.length > hl + 2) parts.push(b.slice(hl + 2));
    });
    ws.addEventListener("close", () => { clearTimeout(timer); parts.length ? ok() : bad(new Error("음성 없이 끊김")); });
    ws.addEventListener("error", () => { clearTimeout(timer); bad(new Error("음성 서버 오류")); });
  });
  const ts = new Date().toUTCString().replace("GMT", "GMT+0000 (Coordinated Universal Time)");
  ws.send(`X-Timestamp:${ts}\r\nContent-Type:application/json; charset=utf-8\r\nPath:speech.config\r\n\r\n` +
    `{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n`);
  ws.send(`X-RequestId:${hex32()}\r\nContent-Type:application/ssml+xml\r\nX-Timestamp:${ts}Z\r\nPath:ssml\r\n\r\n` +
    `<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'><voice name='${TTS_VOICE}'><prosody pitch='+0Hz' rate='${TTS_RATE}' volume='+0%'>${xmlEsc(text)}</prosody></voice></speak>`);
  await done;
  if (!parts.length) throw new Error("음성 없음");
  return parts;
}
// (가) 기본 길: 마이크로소프트 번역 앱이 쓰는 음성 통로(HTTPS). 클라우드플레어에서도 막히지 않아요. 선희 목소리 그대로.
let azTok = null;
async function azEndpoint() {
  const now = Date.now() / 1000;
  if (azTok && now < azTok.exp - 180) return azTok;
  const url = "https://dev.microsofttranslator.com/apps/endpoint?api-version=1.0";
  const id = crypto.randomUUID().replace(/-/g, "");
  const date = new Date().toUTCString().replace(/GMT/, "").trim().toLowerCase() + " gmt";
  const msg = `MSTranslatorAndroidApp${encodeURIComponent(url.split("://")[1])}${date}${id}`.toLowerCase();
  const key = await crypto.subtle.importKey("raw", Uint8Array.from(atob("oik6PdDdMnOXemTbwvMn9de/h9lFnfBaCWbGMMZqqoSaQaqUOqjVGm5NqsmjcBI1x+sS9ugjB55HEJWRiFXYFw=="), (c) => c.charCodeAt(0)), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(msg)))));
  const r = await fetch(url, { method: "POST", headers: {
    "Accept-Language": "ko-KR", "X-ClientVersion": "4.0.530a 5fe1dc6c", "X-UserId": "0f04d16a175c411e", "X-HomeGeographicRegion": "ko-KR",
    "X-ClientTraceId": id, "X-MT-Signature": `MSTranslatorAndroidApp::${sig}::${date}::${id}`,
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36 Edg/127.0.0.0",
    "Content-Type": "application/json; charset=utf-8", "Content-Length": "0" } });
  if (!r.ok) throw new Error("번역 앱 통로 입장 실패 " + r.status);
  const d = await r.json();
  const exp = JSON.parse(atob(d.t.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).exp;
  azTok = { r: d.r, t: d.t, exp };
  return azTok;
}
// 이 통로는 문장 끝마다 스스로 1초 가까이 쉬어요. 그래서 넣는 쉼은 짧게: 문단 0.3초, 문장 0, 쉼표 0.06초
const azBreak = (gap) => (gap >= 0.6 ? '<break time="300ms"/>' : gap >= 0.3 ? "" : gap > 0 ? '<break time="60ms"/>' : "");
let azSil = true; // 문장 사이 쉼을 0.5초로 고정(묶음 사이도 뒤 0.4 + 앞 0.1초), 쉼표 0.26초 (안 받아 주면 끄고 다시)
async function azSpeak(group) {
  const ep = await azEndpoint();
  const body = `<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xmlns:mstts="http://www.w3.org/2001/mstts" xml:lang="ko-KR"><voice name="${TTS_VOICE}">` +
    (azSil ? '<mstts:silence type="Sentenceboundary-exact" value="500ms"/><mstts:silence type="Comma-exact" value="260ms"/><mstts:silence type="Leading-exact" value="100ms"/><mstts:silence type="Tailing-exact" value="400ms"/>' : "") +
    group.map(([t, gap]) => `<prosody rate="${ttsRate(t)}">${xmlEsc(t)}</prosody>${azBreak(gap)}`).join("") + "</voice></speak>";
  const r = await fetch(`https://${ep.r}.tts.speech.microsoft.com/cognitiveservices/v1`, { method: "POST", headers: {
    "Authorization": ep.t, "Content-Type": "application/ssml+xml", "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36 Edg/127.0.0.0" }, body });
  if (r.status === 400 && azSil) { azSil = false; return azSpeak(group); }
  if (!r.ok) { if (r.status === 401) azTok = null; throw new Error("번역 앱 통로 음성 실패 " + r.status + " " + (await r.text()).slice(0, 80)); }
  const b = new Uint8Array(await r.arrayBuffer());
  if (b.length < 500) throw new Error("번역 앱 통로 음성 비어 있음");
  return b;
}
async function ttsMakeAz(pieces) {
  // 조각을 8개씩 묶어 한 번에 (쉼은 <break>로), 묶음은 동시에 만들어 순서대로 잇기
  const groups = [];
  for (let i = 0; i < pieces.length; i += 8) groups.push(pieces.slice(i, i + 8));
  const out = await Promise.all(groups.map(async (g, gi) => {
    let err;
    for (let k = 0; k < 2; k++) { try { return await azSpeak(g); } catch (e) { err = e; } }
    throw err;
  }));
  // 묶음 사이 쉼: 앞 묶음 마지막 조각의 쉼은 <break>에 이미 들어 있어요
  return joinBytes(out);
}
function joinBytes(chunks) {
  const total = chunks.reduce((a, c) => a + c.length, 0);
  const mp3 = new Uint8Array(total);
  let o = 0;
  for (const c of chunks) { mp3.set(c, o); o += c.length; }
  return mp3;
}
// (나) 예비 길: edge-tts 와 같은 웹소켓 통로 (GitHub 에서는 되지만 클라우드플레어에서는 음성이 비어 올 때가 있어요)
async function ttsMakeWs(pieces) {
  const tok = await ttsToken();
  const out = new Array(pieces.length);
  let next = 0;
  const worker = async () => {
    while (next < pieces.length) {
      const i = next++;
      let err;
      for (let k = 0; k < 2; k++) {
        try { out[i] = await ttsOne(pieces[i][0], tok); err = null; break; } catch (e) { err = e; }
      }
      if (err) throw err;
    }
  };
  await Promise.all(Array.from({ length: Math.min(5, pieces.length) }, worker));
  const chunks = [];
  pieces.forEach(([, gap], i) => {
    chunks.push(...out[i]);
    const n = Math.round(Math.max(0, (gap || 0) - 1.1) / 0.024); // 이 통로는 조각 앞뒤에 무음이 1.1초쯤 이미 붙어 와요
    for (let k = 0; k < n; k++) chunks.push(SIL_FRAME);
  });
  return joinBytes(chunks);
}
async function ttsMake(pieces) {
  const errs = [];
  for (const [name, fn] of [["az", ttsMakeAz], ["ws", ttsMakeWs]]) {
    try { return { mp3: await fn(pieces), via: name }; } catch (e) { errs.push(name + ": " + (e && e.message)); }
  }
  throw new Error(errs.join(" / "));
}
async function handleTts(request, env) {
  const b = await request.json().catch(() => null);
  const raw = b && Array.isArray(b.pieces) ? b.pieces : null;
  if (!raw || !raw.length || raw.length > 40) return json({ error: "대본이 없거나 너무 길어요" }, 400);
  const pieces = raw.map((p) => [ttsSafe(String((p && p[0]) || "").replace(/[\u0000-\u001f<>]/g, " ").trim().slice(0, 240)), Math.min(1.5, Math.max(0, +(p && p[1]) || 0))]).filter((p) => p[0]);
  if (!pieces.length || pieces.reduce((a, p) => a + p[0].length, 0) > 3000) return json({ error: "대본이 너무 길어요" }, 400);
  const key = "tts:" + [...new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(TTS_VOICE + "|norm" + TTS_NORM_VER + ":" + String((b && b.norm) || "").slice(0, 40) + "|" + JSON.stringify(pieces))))].map((x) => x.toString(16).padStart(2, "0")).join("");
  const hit = env.USERS ? await env.USERS.get(key, "arrayBuffer") : null;
  const send = (buf, cached, via) => new Response(buf, { headers: { "Content-Type": "audio/mpeg", "Cache-Control": "private, max-age=86400", "X-TTS-Cache": cached ? "hit" : "miss", "X-TTS-Via": via || "" } });
  if (hit) return send(hit, true);
  let mp3, via;
  try { ({ mp3, via } = await ttsMake(pieces)); } catch (e) { return json({ error: "선희 음성을 만들지 못했어요: " + (e && e.message) }, 502); }
  if (env.USERS) { try { await env.USERS.put(key, mp3, { expirationTtl: 2 * 86400 }); } catch {} } // 무료 KV 쓰기 한도(하루 1,000번)를 넘으면 보관만 건너뜀
  return send(mp3, false, via);
}

// ---------- 가상자산 가드레일 v2 (/api/crypto-board, 2026-12-21) ----------
// 아래 CRYPTO-BOARD-V2 묶음은 저장소 src/lib/cryptoBoardV2.js 와 글자까지 같아야 해요(tests/test_crypto_board_v2.mjs 가 확인).
// - D1 데이터베이스를 CRYPTO_DB 라는 이름으로 연결하면 지표를 쌓아요(relay/migrations/0001_crypto_metrics.sql).
//   연결 전에도 화면은 열리고, '판정할 지표 없음'으로 솔직히 보여 줘요.
// - 내 레짐 입력(고변동성 비중·상한·현금 완충·긴축 여부)은 KV USERS 'cbstate:아이디' 에만 둬요. 공개 저장소에는 쓰지 않아요.
// - 지표는 수집기 파일(crypto_obs.json)을 워커가 1시간마다 받아 넣어요(cbSync). 손으로 넣기(POST observations + save)는 관리자만. 언론 요약(media_summary)은 저장은 해도 판정에는 쓰지 않아요.
/* CRYPTO-BOARD-V2-BEGIN */
const CB_ASSETS = ["XRP", "SOL", "XLM"];
const CB_TIERS = ["primary_filing_onchain", "aggregator_api", "media_summary"];
const CB_LAYERS = ["macro_flows", "legislation", "value_capture", "entity_governance"];
const CB_UNITS = ["pct", "usd", "ratio", "days"];

const CACHE_POLICY = Object.freeze({
  primary_filing_onchain: Object.freeze({ kv_ttl_seconds: 6 * 3600, d1_retention_days: 365, eligible_for_verdict: true }),
  aggregator_api: Object.freeze({ kv_ttl_seconds: 3600, d1_retention_days: 90, eligible_for_verdict: true }),
  media_summary: Object.freeze({ kv_ttl_seconds: 24 * 3600, d1_retention_days: 30, eligible_for_verdict: false }),
});

// ---- 입력 검증 (Zod 스키마와 같은 규칙) ----
class CryptoBoardValidationError extends Error {
  constructor(schema, issues) {
    super(schema + " 검증 실패: " + issues.map((i) => i.path + " " + i.message).join("; "));
    this.name = "CryptoBoardValidationError";
    this.schema = schema;
    this.issues = issues;
  }
}
// z.string().datetime(): 'Z' 로 끝나는 ISO 8601 (오프셋 없는 UTC). 소수 초는 허용.
const CB_DT_RX = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;
function cbIsDatetime(v) { return typeof v === "string" && CB_DT_RX.test(v) && Number.isFinite(Date.parse(v)); }
function cbIsUrl(v) { if (typeof v !== "string") return false; try { new URL(v); return true; } catch { return false; } }
const cbObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const cbFinite = (v) => typeof v === "number" && Number.isFinite(v);

function cbCheck(issues, path, ok, message) { if (!ok) issues.push({ path, message }); }

function cbObsIssues(o, base = "") {
  const I = [];
  if (!cbObj(o)) return [{ path: base || "(root)", message: "객체가 아니에요" }];
  cbCheck(I, base + "asset", CB_ASSETS.includes(o.asset), "XRP·SOL·XLM 중 하나여야 해요");
  cbCheck(I, base + "layer", CB_LAYERS.includes(o.layer), "macro_flows·legislation·value_capture·entity_governance 중 하나");
  cbCheck(I, base + "metric_key", typeof o.metric_key === "string" && o.metric_key.length >= 1, "비어 있으면 안 돼요");
  cbCheck(I, base + "value", cbFinite(o.value), "유한한 숫자여야 해요");
  cbCheck(I, base + "unit", CB_UNITS.includes(o.unit), "pct·usd·ratio·days 중 하나");
  cbCheck(I, base + "as_of_timestamp", cbIsDatetime(o.as_of_timestamp), "ISO 8601 UTC 시각(…Z)이어야 해요");
  cbCheck(I, base + "max_age_hours", cbFinite(o.max_age_hours) && o.max_age_hours > 0, "0보다 큰 숫자여야 해요");
  cbCheck(I, base + "source_tier", CB_TIERS.includes(o.source_tier), "primary_filing_onchain·aggregator_api·media_summary 중 하나");
  cbCheck(I, base + "source_url", cbIsUrl(o.source_url), "올바른 URL 이어야 해요");
  return I;
}
function parseMetricObservationV2(o) {
  const I = cbObsIssues(o);
  if (I.length) throw new CryptoBoardValidationError("MetricObservationV2Schema", I);
  const { asset, layer, metric_key, value, unit, as_of_timestamp, max_age_hours, source_tier, source_url } = o;
  return { asset, layer, metric_key, value, unit, as_of_timestamp, max_age_hours, source_tier, source_url };
}

function cbAssetIssues(a, base) {
  const I = [];
  if (!cbObj(a)) return [{ path: base, message: "객체가 아니에요" }];
  cbCheck(I, base + ".asset", CB_ASSETS.includes(a.asset), "XRP·SOL·XLM 중 하나여야 해요");
  cbCheck(I, base + ".net_supply_pressure_delta_pct", cbFinite(a.net_supply_pressure_delta_pct), "유한한 숫자여야 해요");
  cbCheck(I, base + ".coupling_gap_pp", cbFinite(a.coupling_gap_pp), "유한한 숫자여야 해요");
  cbCheck(I, base + ".regulatory_coupling_risk", cbFinite(a.regulatory_coupling_risk) && a.regulatory_coupling_risk >= 0 && a.regulatory_coupling_risk <= 100, "0~100 숫자여야 해요");
  return I;
}
function parseGuardrailStateV2(s) {
  const I = [];
  if (!cbObj(s)) throw new CryptoBoardValidationError("GuardrailStateV2Schema", [{ path: "(root)", message: "객체가 아니에요" }]);
  const num = (k, lo, hi, def) => {
    let v = s[k];
    if (v === undefined && def !== undefined) v = def;
    cbCheck(I, k, cbFinite(v) && v >= lo && (hi == null || v <= hi), hi == null ? `${lo} 이상 숫자여야 해요` : `${lo}~${hi} 숫자여야 해요`);
    return v;
  };
  cbCheck(I, "evaluated_at", cbIsDatetime(s.evaluated_at), "ISO 8601 UTC 시각(…Z)이어야 해요");
  const out = {
    evaluated_at: s.evaluated_at,
    high_vol_weight_pct: num("high_vol_weight_pct", 0, 100),
    high_vol_cap_pct: num("high_vol_cap_pct", 0, 100),
    rebalance_band_pp: num("rebalance_band_pp", 0, 20, 2),
    cash_buffer_months: num("cash_buffer_months", 0, null),
    min_cash_buffer_months: num("min_cash_buffer_months", 0, null, 6),
    rates_tightening: s.rates_tightening,
    stale_metrics_count: s.stale_metrics_count,
    assets: [],
  };
  cbCheck(I, "rates_tightening", typeof s.rates_tightening === "boolean", "true/false 여야 해요");
  cbCheck(I, "stale_metrics_count", Number.isInteger(s.stale_metrics_count) && s.stale_metrics_count >= 0, "0 이상 정수여야 해요");
  if (!Array.isArray(s.assets) || s.assets.length < 1) I.push({ path: "assets", message: "자산이 1개 이상 있어야 해요" });
  else s.assets.forEach((a, i) => {
    const ai = cbAssetIssues(a, `assets[${i}]`);
    I.push(...ai);
    if (!ai.length) out.assets.push({ asset: a.asset, net_supply_pressure_delta_pct: a.net_supply_pressure_delta_pct, coupling_gap_pp: a.coupling_gap_pp, regulatory_coupling_risk: a.regulatory_coupling_risk });
  });
  if (I.length) throw new CryptoBoardValidationError("GuardrailStateV2Schema", I);
  return out;
}

// ---- 만료 판정 ----
function isObservationStale(obs, nowMs = Date.now()) {
  const ageHours = (nowMs - Date.parse(obs.as_of_timestamp)) / (1000 * 3600);
  return !Number.isFinite(ageHours) || ageHours > obs.max_age_hours;
}

// ---- 판정 (cryptoBoardV2.zod.ts 의 evaluateCryptoBoardV2 와 같은 규칙) ----
function evaluateCryptoBoardV2(rawState) {
  const state = parseGuardrailStateV2(rawState);
  const flags = [];
  const reasons = [];

  if (state.stale_metrics_count > 0) {
    flags.push("STALE_DATA_WARNING");
    reasons.push(`만료/지연 지표 ${state.stale_metrics_count}건: 비중 확대 잠금`);
  }
  if (state.rates_tightening) {
    flags.push("REGIME_TIGHTENING");
    reasons.push("금리·유동성 긴축 레짐: 할인율 상승");
  }
  if (state.cash_buffer_months < state.min_cash_buffer_months) {
    flags.push("BUFFER_LOW_WARNING");
    reasons.push(`현금 완충(${state.cash_buffer_months}개월) < 기준(${state.min_cash_buffer_months}개월)`);
  }

  const perAssetAlert = { XRP: false, SOL: false, XLM: false };
  let anyImproving = false;
  let anyWidening = false;
  for (const a of state.assets) {
    const widening = a.coupling_gap_pp <= -10 || a.regulatory_coupling_risk >= 70;
    const improving = a.net_supply_pressure_delta_pct > 0 && a.coupling_gap_pp > -5;
    perAssetAlert[a.asset] = widening;
    if (widening) anyWidening = true;
    if (improving) anyImproving = true;
  }
  if (anyWidening) {
    flags.push("DECOUPLING_WIDENING");
    reasons.push("인프라/스테이블코인 성장 대비 토큰 가치 전이 괴리 확대");
  }
  if (anyImproving) {
    flags.push("VALUE_CAPTURE_IMPROVING");
    reasons.push("공급 압력 완화 및 가치 귀속 개선 신호 관측");
  }

  const breachThreshold = state.high_vol_cap_pct + state.rebalance_band_pp;
  if (state.high_vol_weight_pct > breachThreshold) {
    flags.push("CAP_BREACH_REBALANCE");
    reasons.push(`고변동성 비중(${state.high_vol_weight_pct}%) > 상한+밴드(${breachThreshold}%)`);
  }

  let verdict = "KEEP";
  if (
    flags.includes("CAP_BREACH_REBALANCE") ||
    flags.includes("BUFFER_LOW_WARNING") ||
    (flags.includes("REGIME_TIGHTENING") && flags.includes("DECOUPLING_WIDENING"))
  ) {
    verdict = "REVIEW_CAP";
  } else if (flags.includes("STALE_DATA_WARNING") || (anyWidening && !anyImproving)) {
    verdict = "VERIFY_FURTHER";
  }

  return {
    flags,
    verdict,
    reasons,
    per_asset_decoupling_alert: perAssetAlert,
    allow_weight_increase: !flags.includes("STALE_DATA_WARNING") && verdict === "KEEP",
  };
}

// ---- 지표 → 자산별 괴리 지표 + 만료 집계 (media_summary 는 판정에서 뺌) ----
const CB_ASSET_METRICS = ["net_supply_pressure_delta_pct", "coupling_gap_pp", "regulatory_coupling_risk"];
function summarizeObservations(observations, nowMs = Date.now()) {
  const eligible = [], excluded = [];
  for (const o of observations) (CACHE_POLICY[o.source_tier].eligible_for_verdict ? eligible : excluded).push(o);
  const stale = eligible.filter((o) => isObservationStale(o, nowMs));
  const rank = (t) => CB_TIERS.indexOf(t);
  const pick = {};
  for (const o of eligible) {
    if (!CB_ASSET_METRICS.includes(o.metric_key)) continue;
    const k = o.asset + "|" + o.metric_key, cur = pick[k];
    const t = Date.parse(o.as_of_timestamp), ct = cur ? Date.parse(cur.as_of_timestamp) : -Infinity;
    if (!cur || t > ct || (t === ct && rank(o.source_tier) < rank(cur.source_tier))) pick[k] = o;
  }
  const assets = [], missing = {};
  for (const a of CB_ASSETS) {
    const m = CB_ASSET_METRICS.filter((k) => !pick[a + "|" + k]);
    if (m.length) { missing[a] = m; continue; }
    const row = { asset: a };
    for (const k of CB_ASSET_METRICS) row[k] = pick[a + "|" + k].value;
    assets.push(row);
  }
  return {
    assets,
    missing,
    stale_metrics_count: stale.length,
    stale_metrics: stale.map((o) => ({ asset: o.asset, metric_key: o.metric_key, source_tier: o.source_tier, as_of_timestamp: o.as_of_timestamp, max_age_hours: o.max_age_hours })),
    eligible_count: eligible.length,
    excluded_media_summary_count: excluded.length,
    used: Object.values(pick).map((o) => ({ asset: o.asset, metric_key: o.metric_key, source_tier: o.source_tier, source_url: o.source_url, as_of_timestamp: o.as_of_timestamp, stale: isObservationStale(o, nowMs) })),
  };
}

// ---- 킬 크라이테리아 (분기 리뷰). 원문 근거가 확정되기 전에는 임계치를 넣지 않아요 ----
const KILL_CRITERIA_CATEGORIES = Object.freeze([
  { id: "regulatory_legal", label: "규제/법적 이벤트" },
  { id: "stablecoin_onchain_value_transfer", label: "스테이블코인/온체인 가치 전이" },
  { id: "supply_unlock_validator_fee", label: "공급/언락/검증자·수수료 압력" },
]);
// overrides: { XRP: { regulatory_legal: { threshold, source_url, source_tier, as_of_timestamp, note } } }
// 근거 네 가지(threshold·source_url·판정 가능 source_tier·as_of_timestamp)가 모두 있어야만 SOURCED 로 바뀌어요.
function killCriteriaStatus(overrides = {}) {
  const out = {};
  for (const a of CB_ASSETS) {
    const criteria = KILL_CRITERIA_CATEGORIES.map((c) => {
      const o = ((overrides || {})[a] || {})[c.id] || null;
      const sourced = !!o && o.threshold != null && cbIsUrl(o.source_url) && CB_TIERS.includes(o.source_tier) &&
        CACHE_POLICY[o.source_tier].eligible_for_verdict && cbIsDatetime(o.as_of_timestamp);
      return sourced
        ? { id: c.id, label: c.label, status: "SOURCED", threshold: o.threshold, source_url: o.source_url, source_tier: o.source_tier, as_of_timestamp: o.as_of_timestamp, note: o.note || null }
        : { id: c.id, label: c.label, status: "PENDING_SOURCE", threshold: null, source_url: null, source_tier: null, as_of_timestamp: null, note: "분기 리뷰 기준표 원문 근거 확정 전 — 임계치 미입력" };
    });
    out[a] = { review_cycle: "quarterly", status: criteria.every((c) => c.status === "SOURCED") ? "SOURCED" : "PENDING_SOURCE", criteria };
  }
  return out;
}

// ---- 규제 이벤트: GENIUS 는 발효·규칙 전환 마일스톤(기관별 단계 분리), CLARITY 는 입법 재추진 트랙(D-day 없음) ----
const REGULATORY_EVENTS = Object.freeze([
  {
    id: "GENIUS", label: "GENIUS 법 발효·규칙 전환", kind: "EFFECTIVE_MILESTONE", date: "2027-01-18",
    note: "발효일은 제정(2025-07-18) 18개월 뒤와 최종 규칙 공표 120일 뒤 중 이른 날. 발효는 '규칙 전환 시작'이고 기관별 규칙 단계가 서로 달라요.",
    agency_rules_mixed: true,
    agencies: [
      { agency: "OCC", stage: "FINAL", label: "최종 규칙", as_of: "2026-12", source_tier: "media_summary", source_url: "https://www.lexology.com/library/detail.aspx?g=04a88441-7c7c-49ef-9baf-5b0e620ea6aa" },
      { agency: "FDIC", stage: "FINAL", label: "최종 규칙(연방관보 2026-12-14)", as_of: "2026-12-14", source_tier: "primary_filing_onchain", source_url: "https://www.federalregister.gov/documents/2026/12/14/2026-25361/approval-requirements-for-issuance-of-payment-stablecoins-by-subsidiaries-of-fdic-supervised-insured" },
      { agency: "연준(Fed)", stage: "PROPOSED_OR_REVIEW", label: "검토·제안 단계(최종 전)", as_of: "2026-12", source_tier: "media_summary", source_url: "https://financefeeds.com/genius-act-takes-effect-january-18-with-one-month-remaining-and-key-final-rules-still-pending/" },
      { agency: "FinCEN·기타", stage: "PROPOSED_OR_REVIEW", label: "검토·제안 단계(최종 전)", as_of: "2026-12", source_tier: "media_summary", source_url: "https://financefeeds.com/genius-act-takes-effect-january-18-with-one-month-remaining-and-key-final-rules-still-pending/" },
    ],
  },
  {
    id: "CLARITY", label: "CLARITY 법(시장 구조) 입법 재추진", kind: "LEGISLATIVE_RESET", date: null,
    note: "확정 시행일이 없는 입법 트랙이에요. 상원 본회의 토론 개시가 무산돼 이번 의회 회기(2027-01-03 종료)와 함께 다시 발의해야 하는 '리셋' 상태로 봐요(언론 요약 기준, 의회 원문 확인 전).",
    track: "입법 재추진(리셋)",
    agencies: [],
    sources: [{ source_tier: "media_summary", source_url: "https://www.altcoinbuzz.io/did-the-clarity-act-pass-senate-refused-debate" }],
  },
]);
// D-day 는 서버·화면 모두 '한국 시간(KST) 날짜' 기준 달력 일수 차이로 셈 (자정 전후 하루 어긋남 방지, 2026-12-21)
const CB_DDAY_TZ = "KST";
function cbKstDate(nowMs) { return new Date(nowMs + 9 * 3600e3).toISOString().slice(0, 10); }
function regulatoryEvents(nowMs = Date.now()) {
  const today = cbKstDate(nowMs);
  return REGULATORY_EVENTS.map((e) => {
    const d = e.date ? Math.round((Date.parse(e.date + "T00:00:00Z") - Date.parse(today + "T00:00:00Z")) / 864e5) : null;
    return { ...e, d_day: d, d_day_basis: CB_DDAY_TZ, d_day_today: today, d_day_label: d == null ? "D-day 없음(입법 트랙)" : d > 0 ? `D-${d}` : d === 0 ? "D-day" : `D+${-d}` };
  });
}

// ---- 리포트·프롬프트용 인과 사슬 ----
const CAUSAL_CHAIN = Object.freeze([
  "거시·유동성", "규제(GENIUS·CLARITY)", "스테이블코인 우위", "가치 포착 단절", "주체/토크노믹스", "수급", "가드레일",
]);

// 레짐 입력(개인 값)만 GuardrailStateV2Schema 로 검사: 자산·만료 건수는 서버가 채우므로 자리표시 값을 넣어 검사해요
const CB_REGIME_KEYS = ["high_vol_weight_pct", "high_vol_cap_pct", "rebalance_band_pp", "cash_buffer_months", "min_cash_buffer_months", "rates_tightening"];
function cbValidateRegime(s) {
  if (!cbObj(s)) throw new CryptoBoardValidationError("GuardrailStateV2Schema", [{ path: "state", message: "객체가 아니에요" }]);
  const p = parseGuardrailStateV2({
    ...s,
    evaluated_at: s.evaluated_at == null ? "2000-01-01T00:00:00Z" : s.evaluated_at,
    stale_metrics_count: s.stale_metrics_count == null ? 0 : s.stale_metrics_count,
    assets: Array.isArray(s.assets) && s.assets.length ? s.assets : [{ asset: "XRP", net_supply_pressure_delta_pct: 0, coupling_gap_pp: 0, regulatory_coupling_risk: 0 }],
  });
  const out = {};
  for (const k of CB_REGIME_KEYS) out[k] = p[k];
  return out;
}

// ---- /api/crypto-board 응답 만들기 ----
// input: { state: (stale_metrics_count·assets 는 빼도 됨), observations: [] }  personal state 는 호출한 사람의 것만.
function buildCryptoBoardResponse(input, opts = {}) {
  const nowMs = opts.nowMs == null ? Date.now() : opts.nowMs;
  const raw = cbObj(input) ? input : {};
  const obsIn = raw.observations == null ? [] : raw.observations;
  if (!Array.isArray(obsIn)) throw new CryptoBoardValidationError("MetricObservationV2Schema", [{ path: "observations", message: "배열이어야 해요" }]);
  const issues = [];
  obsIn.forEach((o, i) => issues.push(...cbObsIssues(o, `observations[${i}].`)));
  if (issues.length) throw new CryptoBoardValidationError("MetricObservationV2Schema", issues);
  const observations = obsIn.map(parseMetricObservationV2);
  const sum = summarizeObservations(observations, nowMs);
  const st = cbObj(raw.state) ? { ...raw.state } : null;
  const common = {
    kill_criteria_status: killCriteriaStatus(opts.killOverrides),
    regulatory_events: regulatoryEvents(nowMs),
    causal_chain: CAUSAL_CHAIN.slice(),
    cache_meta: {
      policy: CACHE_POLICY,
      observations_total: observations.length,
      eligible_for_verdict: sum.eligible_count,
      excluded_media_summary: sum.excluded_media_summary_count,
      stale_metrics: sum.stale_metrics,
      used_metrics: sum.used,
      missing_metrics: sum.missing,
      ...(opts.cacheMeta || {}),
    },
  };
  if (!st) {
    return { ok: false, error: "NO_STATE", message: "레짐 입력(비중·상한·현금 완충·긴축 여부)이 아직 없어요", flags: [], verdict: null, reasons: [], per_asset_decoupling_alert: { XRP: false, SOL: false, XLM: false }, allow_weight_increase: false, assets: sum.assets, regime: null, ...common };
  }
  if (st.evaluated_at == null) st.evaluated_at = new Date(nowMs).toISOString().replace(/\.\d+Z$/, "Z");
  // 지표가 들어왔으면 만료 건수는 지표에서 센 값과 입력값 중 큰 값 (입력으로 잠금을 풀 수 없게)
  if (observations.length || st.stale_metrics_count == null) st.stale_metrics_count = Math.max(sum.stale_metrics_count, Number.isInteger(st.stale_metrics_count) ? st.stale_metrics_count : 0);
  if (!Array.isArray(st.assets) || !st.assets.length) st.assets = sum.assets;
  if (!st.assets.length) {
    const rg = cbValidateRegime(st); // 지표가 없어도 내 입력값이 틀렸으면 400 으로 알려요
    // 판정은 못 해도 저장한 레짐 값은 돌려줘서 화면이 상한·현금 완충·긴축 상태를 보여 줄 수 있게 (2026-12-23)
    return { ok: false, error: "NO_ELIGIBLE_ASSET_METRICS", message: Object.values(sum.missing).some((m) => m.length < CB_ASSET_METRICS.length) ? "관측값은 모였지만 코인별 판정에 필요한 세 지표 중 근거가 없는 것이 있어 판정하지 않았어요. 언론 요약은 판정에 쓰지 않아요." : "판정에 쓸 수 있는 자산 지표(공시·온체인·집계 API)가 아직 없어요. 언론 요약은 판정에 쓰지 않아요.", flags: st.stale_metrics_count > 0 ? ["STALE_DATA_WARNING"] : [], verdict: null, reasons: ["판정 불가: 자산별 괴리 지표 근거 없음"], per_asset_decoupling_alert: { XRP: false, SOL: false, XLM: false }, allow_weight_increase: false, assets: [], regime: { ...rg, stale_metrics_count: st.stale_metrics_count }, ...common };
  }
  const ev = evaluateCryptoBoardV2(st);
  const s = parseGuardrailStateV2(st);
  return {
    ok: true,
    evaluated_at: s.evaluated_at,
    ...ev,
    assets: s.assets,
    regime: {
      rates_tightening: s.rates_tightening,
      cash_buffer_months: s.cash_buffer_months, min_cash_buffer_months: s.min_cash_buffer_months,
      high_vol_weight_pct: s.high_vol_weight_pct, high_vol_cap_pct: s.high_vol_cap_pct, rebalance_band_pp: s.rebalance_band_pp,
      stale_metrics_count: s.stale_metrics_count,
    },
    ...common,
  };
}

// ---- 음성·브리핑 문장 (판정 근거만: media_summary 는 이미 빠져 있음). 기호 이름은 읽지 않아요 ----
const CB_VERDICT_KO = { KEEP: "유지", VERIFY_FURTHER: "추가 확인 필요", REVIEW_CAP: "상한 점검" };
const CB_ASSET_KO = { XRP: "XRP", SOL: "SOL", XLM: "XLM" };
function cryptoBoardBriefingLines(r) {
  const L = ["가상자산 가드레일 점검이에요."];
  if (!r || !r.ok) {
    L.push(r && r.message ? r.message.replace(/\.?$/, ".") : "판정할 자료가 아직 없어요.");
  } else {
    L.push(`판정은 ${CB_VERDICT_KO[r.verdict]}이고, 비중 확대는 ${r.allow_weight_increase ? "막혀 있지 않아요" : "잠겨 있어요"}.`);
    const g = r.regime;
    L.push(`만료되거나 늦은 지표는 ${g.stale_metrics_count}건이에요.`);
    if (r.flags.includes("CAP_BREACH_REBALANCE")) L.push(`고변동성 비중이 상한에 밴드를 더한 ${g.high_vol_cap_pct + g.rebalance_band_pp}%를 넘었어요.`);
    if (r.flags.includes("BUFFER_LOW_WARNING")) L.push(`현금 완충은 ${g.cash_buffer_months}개월로 기준 ${g.min_cash_buffer_months}개월보다 짧아요.`);
    if (r.flags.includes("REGIME_TIGHTENING")) L.push("금리와 유동성은 긴축 쪽이에요.");
    for (const a of r.assets) {
      const gap = a.coupling_gap_pp;
      L.push(`${CB_ASSET_KO[a.asset]} 지표는 괴리 ${gap > 0 ? "+" : ""}${gap}%p, 순공급 압력 변화 ${a.net_supply_pressure_delta_pct > 0 ? "+" : ""}${a.net_supply_pressure_delta_pct}%, 규제 연동 위험 ${a.regulatory_coupling_risk}점이에요.`);
      if (r.per_asset_decoupling_alert[a.asset]) L.push(`${CB_ASSET_KO[a.asset]} 괴리 경보가 켜져 있어요.`);
    }
  }
  const ge = (r && r.regulatory_events || []).find((e) => e.id === "GENIUS");
  if (ge) L.push(`GENIUS 법은 ${ge.date.slice(0, 4)}년 ${+ge.date.slice(5, 7)}월 ${+ge.date.slice(8, 10)}일 발효 예정인데, 규칙은 OCC와 FDIC만 최종이고 연준 등은 아직 검토나 제안 단계예요.`);
  L.push("CLARITY 법은 확정된 시행일 없이 다시 추진해야 하는 입법 트랙이에요.");
  const pend = r && r.kill_criteria_status ? Object.values(r.kill_criteria_status).filter((x) => x.status === "PENDING_SOURCE").length : 0;
  if (pend) L.push(`분기 리뷰 기준표는 ${pend === 3 ? "세 코인 모두" : pend + "개 코인이"} 원문 근거 확정 전이라 임계치를 넣지 않았어요.`);
  return L;
}
/* CRYPTO-BOARD-V2-END */
const CB_OBS_CACHE = "cbobs:latest";
// 수집기(collector/cryptoobs.py)가 data 브랜치에 올린 관측값을 받아 D1 에 쌓아요(2026-12-22). 수집기에 로그인 정보를 주지 않으려고 워커가 가져오는 방식이에요.
// 모양이 틀린 줄은 건너뛰고, 파일을 못 받으면 빈 목록(지난 D1 값은 그대로이고 오래되면 만료로 세요).
async function cbSync(env) {
  let j = null;
  try { const r = await rawFetch("/crypto_obs.json", 300); if (r.ok) j = await r.json(); } catch {}
  const obs = (j && Array.isArray(j.observations) ? j.observations : []).slice(0, 200).filter((o) => cbObj(o) && !cbObsIssues(o, "").length).map(parseMetricObservationV2);
  if (obs.length && env.CRYPTO_DB) await cbSaveObservations(env, obs);
  return obs;
}
async function cbLoadObservations(env) {
  const meta = { d1_bound: !!env.CRYPTO_DB, kv_hit: false, kv_ttl_seconds: null };
  if (env.USERS) {
    const c = await env.USERS.get(CB_OBS_CACHE, "json");
    if (c && Array.isArray(c.obs)) return { obs: c.obs, meta: { ...meta, kv_hit: true, kv_cached_at: c.at, kv_ttl_seconds: c.ttl } };
  }
  let fileObs = [];
  try { fileObs = await cbSync(env); } catch {}
  if (!env.CRYPTO_DB) return { obs: fileObs, meta: { ...meta, synced: fileObs.length } }; // D1 이 없어도 이번 관측값으로 보여 줘요
  const { results } = await env.CRYPTO_DB.prepare(
    "SELECT c.* FROM crypto_metrics c JOIN (SELECT asset, metric_key, source_tier, MAX(as_of_timestamp) t FROM crypto_metrics GROUP BY asset, metric_key, source_tier) m " +
    "ON c.asset = m.asset AND c.metric_key = m.metric_key AND c.source_tier = m.source_tier AND c.as_of_timestamp = m.t").all();
  const obs = (results || []).map((r) => ({ asset: r.asset, layer: r.layer, metric_key: r.metric_key, value: r.value, unit: r.unit, as_of_timestamp: r.as_of_timestamp, max_age_hours: r.max_age_hours, source_tier: r.source_tier, source_url: r.source_url }));
  // KV 캐시 수명 = 들어 있는 출처 등급 중 가장 짧은 TTL (CACHE_POLICY). 지표가 없으면 10분.
  const ttl = obs.length ? Math.min(...obs.map((o) => (CACHE_POLICY[o.source_tier] || CACHE_POLICY.aggregator_api).kv_ttl_seconds)) : 600;
  if (env.USERS) { try { await env.USERS.put(CB_OBS_CACHE, JSON.stringify({ at: new Date().toISOString(), ttl, obs }), { expirationTtl: Math.max(60, ttl) }); } catch {} }
  return { obs, meta: { ...meta, kv_ttl_seconds: ttl, synced: fileObs.length } };
}
async function cbSaveObservations(env, obs) {
  const db = env.CRYPTO_DB, now = Date.now();
  const ins = db.prepare("INSERT OR REPLACE INTO crypto_metrics (asset, layer, metric_key, source_tier, as_of_timestamp, value, unit, source_url, max_age_hours) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)");
  const del = db.prepare("DELETE FROM crypto_metrics WHERE source_tier = ?1 AND as_of_timestamp < ?2");
  const stmts = obs.map((o) => ins.bind(o.asset, o.layer, o.metric_key, o.source_tier, o.as_of_timestamp, o.value, o.unit, o.source_url, o.max_age_hours));
  for (const t of CB_TIERS) stmts.push(del.bind(t, new Date(now - CACHE_POLICY[t].d1_retention_days * 864e5).toISOString()));
  await db.batch(stmts);
  if (env.USERS) { try { await env.USERS.delete(CB_OBS_CACHE); } catch {} }
}
const cbJson = (r) => json({ ...r, briefing_lines: cryptoBoardBriefingLines(r) }); // 🔊 듣기용 문장 (판정 근거만)
async function handleCryptoBoard(request, env, uid, admin) {
  const stKey = "cbstate:" + uid;
  try {
    if (request.method === "GET") {
      const st = env.USERS ? await env.USERS.get(stKey, "json") : null;
      const { obs, meta } = await cbLoadObservations(env);
      return cbJson(buildCryptoBoardResponse({ state: st, observations: obs }, { cacheMeta: meta }));
    }
    if (request.method !== "POST") return json({ ok: false, error: "METHOD_NOT_ALLOWED" }, 405);
    const b = await request.json().catch(() => null);
    if (!cbObj(b)) return json({ ok: false, error: "BAD_JSON", message: "JSON 객체를 보내 주세요" }, 400);
    let state = b.state == null ? (env.USERS ? await env.USERS.get(stKey, "json") : null) : b.state;
    if (b.state != null) {
      const regime = cbValidateRegime(b.state); // 틀리면 400
      if (b.save && env.USERS) { await env.USERS.put(stKey, JSON.stringify(regime)); state = regime; }
    }
    const posted = b.observations == null ? [] : b.observations;
    if (!Array.isArray(posted) || posted.length > 500) return json({ ok: false, error: "VALIDATION_ERROR", schema: "MetricObservationV2Schema", issues: [{ path: "observations", message: "배열(500개 이하)이어야 해요" }] }, 400);
    const issues = [];
    posted.forEach((o, i) => issues.push(...cbObsIssues(o, `observations[${i}].`)));
    if (issues.length) return json({ ok: false, error: "VALIDATION_ERROR", schema: "MetricObservationV2Schema", issues }, 400);
    let obs, meta;
    if (posted.length && b.save) {
      if (!admin) return json({ ok: false, error: "FORBIDDEN", message: "지표 저장은 관리자만 할 수 있어요" }, 403);
      if (!env.CRYPTO_DB) return json({ ok: false, error: "D1_NOT_BOUND", message: "CRYPTO_DB(D1)가 연결되지 않았어요" }, 503);
      await cbSaveObservations(env, posted.map(parseMetricObservationV2));
      ({ obs, meta } = await cbLoadObservations(env));
    } else if (posted.length) {
      obs = posted; meta = { d1_bound: !!env.CRYPTO_DB, kv_hit: false, evaluated_only: true };
    } else ({ obs, meta } = await cbLoadObservations(env));
    return cbJson(buildCryptoBoardResponse({ state, observations: obs }, { cacheMeta: meta }));
  } catch (e) {
    if (e && e.name === "CryptoBoardValidationError") return json({ ok: false, error: "VALIDATION_ERROR", schema: e.schema, issues: e.issues }, 400);
    return json({ ok: false, error: "SERVER_ERROR", message: String((e && e.message) || e).slice(0, 200) }, 500);
  }
}

// ---------- 아이디·비밀번호 로그인 ----------
const COOKIE = "ib_sess";
const DAYS = 90; // '로그인 상태 유지'를 골랐을 때만 이만큼 유지
const SHORT_H = 12; // 고르지 않으면: 브라우저를 닫으면 끝나는 쿠키 + 12시간 뒤 만료 (PC를 다시 켜면 다시 로그인)
const enc = new TextEncoder();
const ID_RX = /^[a-z0-9][a-z0-9_-]{2,19}$/;
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const unhex = (h) => new Uint8Array(h.match(/../g).map((x) => parseInt(x, 16)));
const authOn = (env) => !!(env && env.USERS && env.ADMIN_ID && env.ADMIN_PASSWORD);
const adminId = (env) => String(env.ADMIN_ID).trim().toLowerCase();

function safeEq(a, b) {
  a = String(a); b = String(b);
  if (a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}
async function hmac(keyText, msg) {
  const key = await crypto.subtle.importKey("raw", enc.encode(keyText), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", key, enc.encode(msg)));
}
// 비밀번호는 PBKDF2(SHA-256, 10만 회)로 바꿔서 저장 — 원래 비밀번호는 어디에도 저장하지 않음
async function hashPw(pw, saltHex) {
  const salt = saltHex ? unhex(saltHex) : crypto.getRandomValues(new Uint8Array(16));
  const key = await crypto.subtle.importKey("raw", enc.encode(pw), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 100000 }, key, 256);
  return `pbkdf2$100000$${hex(salt)}$${hex(bits)}`;
}
async function checkPw(pw, stored) {
  const [, , salt, h] = String(stored || "").split("$");
  if (!salt || !h) return false;
  return safeEq((await hashPw(pw, salt)).split("$")[3], h);
}
const sessKey = (env) => "ib-session:" + env.ADMIN_PASSWORD;

async function makeCookie(env, id, ver, keep) {
  const exp = Date.now() + (keep ? DAYS * 864e5 : SHORT_H * 3600e3);
  const body = `${encodeURIComponent(id)}.${exp}.${ver || 0}`;
  // keep 이 아니면 Max-Age 를 빼서 브라우저를 닫으면 지워지는 쿠키로 만든다.
  // (크롬·엣지의 '이전 세션 이어 열기'는 이런 쿠키도 되살리므로, 표식 자체도 12시간 뒤 끝나게 함)
  return `${COOKIE}=${body}.${await hmac(sessKey(env), body)}; Path=/;${keep ? ` Max-Age=${DAYS * 86400};` : ""} HttpOnly; Secure; SameSite=Lax`;
}
const userCache = new Map(); // 같은 서버 안에서 2분간 사용자 정보 재사용 (KV 읽기 절약)
async function getUser(env, id, fresh) {
  const c = userCache.get(id);
  if (!fresh && c && c.t > Date.now() - 120000) return c.u;
  const u = await env.USERS.get("user:" + id, "json");
  userCache.set(id, { t: Date.now(), u });
  return u;
}
async function currentUser(request, env) {
  const m = (request.headers.get("Cookie") || "").match(new RegExp(COOKIE + "=([^.;]+)\\.(\\d+)\\.(\\d+)\\.([0-9a-f]{64})"));
  if (!m || Number(m[2]) < Date.now()) return null;
  const body = `${m[1]}.${m[2]}.${m[3]}`;
  if (!safeEq(await hmac(sessKey(env), body), m[4])) return null;
  const id = decodeURIComponent(m[1]);
  const keep = Number(m[2]) - Date.now() > SHORT_H * 3600e3;
  if (id === adminId(env)) return { id, admin: true, keep };
  const u = await getUser(env, id);
  if (!u || u.blocked || String(u.ver || 0) !== m[3]) return null;
  return { id, admin: false, keep };
}

function page(title, inner, status = 200, extraHead = "", bodyClass = "") {
  const html = `<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title}</title><meta name="theme-color" content="#0a1424"><style>
:root{color-scheme:light dark;--ink:light-dark(#0e1a2d,#dce5f1);--mute:light-dark(#5a6a82,#8394ad);--rule:light-dark(#c2ccda,#26385a);--sheet:light-dark(#fff,#0d182a);--up:light-dark(#c8371e,#ff6f61);--ok:light-dark(#0f7a73,#3cc4b4);--gold:light-dark(#a8790f,#d9b25a)}
body{margin:0;min-height:100vh;background:light-dark(#e8edf4,#070e1a);color:var(--ink);font:15px/1.5 "Malgun Gothic","맑은 고딕","Apple SD Gothic Neo",system-ui,sans-serif}
.box{background:var(--sheet);border:1px solid var(--rule);padding:24px;width:min(380px,calc(100vw - 32px));box-sizing:border-box;margin:10vh auto}
.wide{width:min(760px,calc(100vw - 32px))}h1{margin:0 0 4px;font-size:19px}h1 span{display:inline-block;width:10px;height:10px;background:var(--gold);margin-right:8px}
h2{font-size:16px;margin:22px 0 8px}p{margin:0 0 14px;color:var(--mute);font-size:13px}label{display:block;font-size:13px;margin:10px 0 4px}
input{width:100%;box-sizing:border-box;font:inherit;font-size:16px;padding:9px;border:1px solid var(--rule);background:transparent;color:inherit}
button{font:inherit;font-weight:700;border:1px solid var(--ink);background:var(--ink);color:var(--sheet);padding:9px 14px;cursor:pointer}
button.ghost{background:transparent;color:var(--ink);border-color:var(--rule);font-weight:400;padding:5px 10px;font-size:13px}
form>button{margin-top:12px;width:100%}.err{color:var(--up);font-size:13px;margin:10px 0 0}.ok{color:var(--ok);font-size:13px;margin:10px 0 0}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:8px 6px;border-bottom:1px solid var(--rule);text-align:left}th{font-size:12px;color:var(--mute);font-weight:500}
.row{display:flex;gap:8px;flex-wrap:wrap}.row input{flex:1;min-width:140px}a{color:inherit}.top{display:flex;justify-content:space-between;align-items:center}
</style>${extraHead}<script>addEventListener("pageshow",e=>{if(e.persisted)location.reload()})</script></head><body class="${bodyClass}">${inner}</body></html>`;
  return new Response(html, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer" } });
}
// 로그인 화면 배경용 공개 시장 데이터 (지수·분야 흐름·헤드라인) — 1~2분 캐시
async function publicData() {
  const get = async (p) => {
    try {
      const r = await rawFetch("/" + p, 120);
      return r.ok ? await r.json() : null;
    } catch { return null; }
  };
  const [idx, ins] = await Promise.all([get("market/idx.json"), get("insights.json")]);
  return { idx: (idx && idx.rows) || [], ins };
}
const escH = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtN = (v) => v == null ? "-" : Number(v).toLocaleString("en-US", { maximumFractionDigits: v < 100 ? 2 : v < 10000 ? 2 : 0 });
const pct = (r) => r == null ? `<i>-</i>` : `<i class="${r > 0 ? "u" : r < 0 ? "d" : ""}">${r > 0 ? "▲" : r < 0 ? "▼" : ""}${Math.abs(r).toFixed(2)}%</i>`;

// 투자 책임 안내 문구(2026-12-24 사용자 요청): 보드 화면 docs/index.html 의 #duty 와 같게
const DUTY = "인베스트 보드의 모든 내용은 투자 참고용 정보이며, 투자를 권유하는 것이 아닙니다. 투자 결정과 그 결과에 대한 책임은 투자자 본인에게 있습니다.";
async function loginPage(msg, status = 200) {
  const { idx, ins } = await publicData();
  const by = Object.fromEntries(idx.map((r) => [r[0], r]));
  const tick = idx.filter((r) => r[3] != null).map((r) => `<span><b>${escH(r[0])}</b> ${fmtN(r[3])} ${pct(r[4])}</span>`).join("");
  const region = (title, names) => `<div class="rg"><h4>${title}</h4>${names.map((n) => by[n]).filter(Boolean).map((r) => `<div class="ln"><span>${escH(r[0])}</span><em>${fmtN(r[3])}</em>${pct(r[4])}</div>`).join("")}</div>`;
  const regions = region("한국", ["코스피", "코스닥", "원/달러 환율"]) + region("미국", ["다우존스", "나스닥 종합", "S&P 500", "VIX 공포지수"]) +
    region("유럽", ["유로스톡스 50", "독일 DAX", "영국 FTSE 100"]) + region("아시아", ["니케이 225", "상해종합", "항셍", "대만 가권", "베트남 VN"]) +
    region("원자재·금리", ["WTI 유가", "국제 금", "구리", "미국 국채 10년 금리"]);
  const secs = ((ins && ins.industry && ins.industry.sectors) || []).slice(0, 15);
  const heat = secs.map((s) => {
    const c = s.change, cls = c >= 1.5 ? "h3" : c >= 1.15 ? "h2" : c <= 0.67 ? "c2" : c < 0.9 ? "c1" : "h0";
    return `<div class="tile ${cls}"><b>${escH(s.name)}</b><small>${s.n24}건 · ${c >= 1.15 ? "▲" : c <= 0.9 ? "▼" : "→"} 평소 ${c}배</small></div>`;
  }).join("");
  const cats = (ins && ins.cats) || {};
  const mood = [["국내주식", "국내"], ["미국주식", "해외"], ["가상자산", "코인"]].map(([k, l]) => {
    const c = cats[k]; if (!c) return "";
    const t = (c.pos + c.neg + c.neutral) || 1, pp = c.pos / t * 100, mp = c.neg / t * 100;
    const v = c.pos + c.neg < 5 ? "관망" : c.pos >= c.neg * 1.5 ? "긍정 우세" : c.neg >= c.pos * 1.5 ? "부정 우세" : "혼조";
    return `<div class="md"><div class="mh"><b>${l}</b><span>${v}</span></div><div class="mb"><i class="p" style="width:${pp}%"></i><i class="n" style="width:${100 - pp - mp}%"></i><i class="m" style="width:${mp}%"></i></div><small>뉴스 ${c.count6}건 · 화제 ${escH((c.top[0] || {}).name || "-")}</small></div>`;
  }).join("");
  const heads = ["국내주식", "미국주식", "가상자산"].flatMap((k) => ((cats[k] || {}).headlines || []).slice(0, 4).map((h) => `<span>${h.breaking ? "<b>속보</b>" : ""}${escH(h.title)}</span>`)).join("");
  const rising = ["국내주식", "미국주식", "가상자산"].flatMap((k) => ((cats[k] || {}).rising || []).slice(0, 4).map((w) => `<span>#${escH(w.word)}</span>`)).join("");
  const now = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 16).replace("T", " ");

  const head = `<style>
body.lg{margin:0;min-height:100vh;overflow:hidden;background:#050b16;color:#dce5f1}
.scene{position:fixed;inset:0;display:grid;grid-template-columns:1.1fr 1.3fr 1fr;grid-template-rows:auto auto 1fr auto;gap:14px;padding:18px 22px;
 background:radial-gradient(ellipse at 30% 20%,#0f2140 0,#071022 55%,#040912 100%);}
.scene::before{content:"";position:absolute;inset:0;background-image:linear-gradient(#13223a 1px,transparent 1px),linear-gradient(90deg,#13223a 1px,transparent 1px);background-size:44px 44px;opacity:.35;pointer-events:none}
.scene>*{position:relative}
.brand{grid-column:1/-1;display:flex;align-items:flex-end;gap:18px;flex-wrap:wrap}
.brand h1{margin:0;font-size:34px;letter-spacing:.02em;color:#f1f5fb}.brand h1 span{display:inline-block;width:14px;height:14px;background:#d9b25a;margin-right:12px;vertical-align:4px}
.brand .tag{font-size:14px;color:#8ea0bb}.steps{display:flex;gap:8px;margin-left:auto}.steps span{border:1px solid #26385a;padding:4px 10px;font-size:12px;color:#c9d5e6;background:#0b1730}
.steps span b{color:#d9b25a;margin-right:6px}
.tk{grid-column:1/-1;overflow:hidden;border-top:1px solid #1d2f4d;border-bottom:1px solid #1d2f4d;background:#08132599;white-space:nowrap}
.tk div{display:inline-block;padding:7px 0;animation:mv 180s linear infinite}.tk span{margin-right:34px;font-size:13px;color:#aebbd0}.tk b{color:#e6edf7;font-weight:600;margin-right:6px}
@keyframes mv{from{transform:translateX(0)}to{transform:translateX(-50%)}}
i{font-style:normal}.u{color:#ff6f61}.d{color:#64a6ff}
.pn{background:#0a162acc;border:1px solid #1d2f4d;padding:12px 14px;overflow:hidden;min-height:0}
.pn h3{margin:0 0 10px;font-size:12px;letter-spacing:.14em;color:#d9b25a;font-weight:700}.pn h3 small{color:#6f819d;letter-spacing:0;font-weight:400;margin-left:8px}
.rgs{display:grid;grid-template-columns:1fr 1fr;gap:10px 16px}.rg h4{margin:0 0 4px;font-size:12px;color:#5fc0cf;font-weight:700}
.ln{display:grid;grid-template-columns:1fr auto auto;gap:8px;font-size:12px;padding:2px 0;border-bottom:1px solid #13223a}.ln span{color:#aebbd0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ln em{font-style:normal;color:#e6edf7;font-variant-numeric:tabular-nums}.ln i{min-width:58px;text-align:right;font-variant-numeric:tabular-nums}
.heat{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:6px}
.tile{padding:9px 10px;border:1px solid #1d2f4d;min-height:44px}.tile b{display:block;font-size:13px;color:#eef3fa}.tile small{font-size:11px;color:#9fb0c8}
.h3{background:#0f6b63}.h2{background:#0d4c4a}.h0{background:#122038}.c1{background:#3a1f2a}.c2{background:#5a2129}
.md{margin-bottom:14px}.mh{display:flex;justify-content:space-between;font-size:13px}.mh span{color:#d9b25a}.mb{display:flex;height:8px;margin:6px 0 4px;background:#13223a}
.mb i{display:block}.mb .p{background:#ff6f61}.mb .n{background:#2a3b57}.mb .m{background:#64a6ff}.md small{font-size:11px;color:#8394ad}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}.tags span{font-size:12px;color:#5fc0cf;border:1px solid #1f4b57;padding:1px 8px}
.nw{grid-column:1/-1;overflow:hidden;white-space:nowrap;border-top:1px solid #1d2f4d;padding-top:8px}
.nw div{display:inline-block;animation:mv 280s linear infinite}.nw span{margin-right:40px;font-size:13px;color:#c9d5e6}.nw b{background:#c8371e;color:#fff;font-size:11px;padding:0 5px;margin-right:6px}
.veil{position:fixed;inset:0;background:linear-gradient(115deg,transparent 45%,#040912cc 80%);pointer-events:none}
.card{position:fixed;right:40px;bottom:40px;width:360px;background:#0a1424f2;border:1px solid #2c4066;box-shadow:0 24px 70px #000a;padding:24px;box-sizing:border-box;backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)}
.card h2{margin:0;font-size:18px;color:#f1f5fb}.card h2 span{display:inline-block;width:9px;height:9px;background:#d9b25a;margin-right:8px;vertical-align:2px}
.card p{margin:6px 0 14px;font-size:13px;color:#8ea0bb}.card label{display:block;font-size:12px;margin:10px 0 4px;color:#aebbd0}
.card input{width:100%;box-sizing:border-box;font:inherit;font-size:16px;padding:10px;border:1px solid #2c4066;background:#060d19;color:#e6edf7}
.card label.keep{display:flex;align-items:center;gap:7px;margin:12px 0 0;font-size:13px;cursor:pointer}.card label.keep input{width:auto;margin:0;accent-color:#d9b25a}.card label.keep small{color:#7f90aa}
.card input:focus{outline:1px solid #d9b25a;border-color:#d9b25a}
.card button{margin-top:14px;width:100%;padding:11px;font:inherit;font-weight:700;border:0;background:#d9b25a;color:#0a1424;cursor:pointer}
.card .err{color:#ff6f61;font-size:13px;margin:10px 0 0}.card .asof{font-size:11px;color:#5f7290;margin-top:8px}
.card .duty{margin:14px 0 0;padding:9px 11px;border:1px solid #d9b25a;background:#d9b25a14;font-size:12.5px;font-weight:700;line-height:1.6;color:#d9b25a;word-break:keep-all;text-align:center}
.card .duty::before{content:"⚠\\FE0E  "}.card .duty::after{content:"  ⚠\\FE0E"}
@media(prefers-reduced-motion:no-preference){.card .duty{animation:duty 1.6s ease-in-out 1s 3}}@keyframes duty{50%{opacity:.15}}
@media(max-width:1100px){.scene{grid-template-columns:1fr 1fr}.pn.mood{display:none}}
@media(max-width:760px){body.lg{overflow:auto}.scene{position:relative;grid-template-columns:1fr;padding:14px 14px 470px;min-height:100vh;box-sizing:border-box}
 .brand h1{font-size:26px}.steps{margin-left:0}.pn.heatp{display:none}.veil{background:linear-gradient(180deg,transparent 40%,#040912 85%)}
 .card{left:12px;right:12px;bottom:12px;width:auto}}
@media(prefers-reduced-motion:reduce){.tk div,.nw div{animation:none}}
</style>`;
  const inner = `<div class="scene" aria-hidden="true">
<div class="brand"><h1><span></span>인베스트 보드</h1><div class="tag">마켓 시황 &amp; 인사이트 · ${now} KST</div>
<div class="steps"><span><b>01</b>시황 확인</span><span><b>02</b>종합 분석</span><span><b>03</b>인사이트</span></div></div>
<div class="tk"><div>${tick}${tick}</div></div>
<div class="pn"><h3>GLOBAL MARKETS<small>세계 시장 한눈에</small></h3><div class="rgs">${regions}</div></div>
<div class="pn heatp"><h3>SECTOR HEATMAP<small>뉴스로 본 분야 흐름</small></h3><div class="heat">${heat}</div></div>
<div class="pn mood"><h3>MARKET MOOD<small>뉴스 분위기</small></h3>${mood}<h3 style="margin-top:16px">TRENDING<small>떠오르는 단어</small></h3><div class="tags">${rising}</div></div>
<div class="nw"><div>${heads}${heads}</div></div>
</div><div class="veil"></div>
<form class="card" method="post" action="/login"><h2><span></span>로그인</h2><p>허락받은 사람만 볼 수 있어요.</p>
<label for="i">아이디</label><input id="i" name="id" autocomplete="username" autocapitalize="none" required autofocus>
<label for="p">비밀번호</label><input id="p" name="pw" type="password" autocomplete="current-password" required>
<label class="keep"><input type="checkbox" name="keep" value="1">로그인 상태 유지 <small>(내 기기에서만, 90일)</small></label>
<button type="submit">들어가기</button>${msg ? `<p class="err">${msg}</p>` : ""}<p class="duty">${DUTY}</p><div class="asof">배경의 지수·뉴스는 공개 자료예요.</div></form>`;
  return page("로그인 · 인베스트 보드", inner, status, head, "lg");
}

// ---------- 로그인 잠금 (2026-12-22) ----------
// 같은 곳에서 10번, 같은 아이디로 30번 넘게 틀리면 15분 동안 로그인을 받지 않아요. 이미 로그인한 기기는 그대로 써요.
// 세는 곳은 D1(CRYPTO_DB)이에요. KV 는 하루 쓰기 한도가 있어 마구 넣어보기에 쓰면 저장 기능이 멈춰요. D1 이 없으면 서버 메모리로만 세요.
// 접속 주소는 그대로 적지 않고 되돌릴 수 없는 값으로 바꿔 적어요.
const LOCK_MS = 15 * 60e3, LOCK_IP = 10, LOCK_ID = 30;
const memFail = new Map();
let lockReady = false;
async function lockTry(env, key, limit) { // 시도를 먼저 세고, 한도를 넘었으면 true
  const now = Date.now(), cut = now - LOCK_MS;
  if (env.CRYPTO_DB) {
    try {
      if (!lockReady) { await env.CRYPTO_DB.prepare("CREATE TABLE IF NOT EXISTS login_fail (k TEXT PRIMARY KEY, n INTEGER NOT NULL, at INTEGER NOT NULL)").run(); lockReady = true; }
      const r = await env.CRYPTO_DB.prepare("INSERT INTO login_fail (k, n, at) VALUES (?1, 1, ?2) ON CONFLICT(k) DO UPDATE SET n = CASE WHEN at < ?3 THEN 1 ELSE n + 1 END, at = CASE WHEN at < ?3 OR n < ?4 THEN ?2 ELSE at END RETURNING n").bind(key, now, cut, limit).first();
      return r.n > limit;
    } catch {}
  }
  if (memFail.size > 5000) memFail.clear();
  const o = memFail.get(key);
  const x = !o || o.at < cut ? { n: 1, at: now } : { n: o.n + 1, at: o.n < limit ? now : o.at };
  memFail.set(key, x);
  return x.n > limit;
}
async function lockClear(env, keys) {
  keys.forEach((k) => memFail.delete(k));
  if (env.CRYPTO_DB) { try { await env.CRYPTO_DB.batch(keys.map((k) => env.CRYPTO_DB.prepare("DELETE FROM login_fail WHERE k = ?1").bind(k))); } catch {} }
}
async function lockKeys(request, env, id) {
  let ip = request.headers.get("CF-Connecting-IP") || "unknown";
  if (ip.includes(":")) ip = ip.split(":").slice(0, 4).join(":"); // IPv6 는 한 집이 주소를 수없이 바꿀 수 있어 앞부분만
  const h = async (t) => (await hmac(sessKey(env), t)).slice(0, 32);
  return { ip: "ip:" + (await h("ip:" + ip)), id: "id:" + (await h("id:" + id.slice(0, 40))) };
}

// ---------- 계정·목록 백업 (2026-12-22) ----------
// KV 의 계정(user:)·관심종목(watch:)·감시 목록(track:)·모의투자(vpf:)·관찰 카드 목록(rvw:)·관심 코인(cfav:)·추적 코인(cone:)·견주는 코인(ccmp:)을 하루 한 번 D1 에 그대로 복사하고 14일 보관해요.
// Cloudflare 밖으로 나가지 않아요. 관리자 화면에는 날짜와 아이디만 보이고, 모의투자 값은 관리자에게도 보여 주지 않아요.
const BK_DAYS = 14, BK_PREFIX = ["user:", "watch:", "track:", "vpf:", "rvw:", "cfav:", "cone:", "ccmp:"];
const bkTable = (env) => env.CRYPTO_DB.prepare("CREATE TABLE IF NOT EXISTS kv_backup (day TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (day, k))").run();
async function kvBackup(env) {
  if (!authOn(env) || !env.CRYPTO_DB) return { ok: false, reason: "D1 이 연결되지 않았어요" };
  await bkTable(env);
  const day = todayKst(), db = env.CRYPTO_DB, now = Date.now();
  if (await db.prepare("SELECT 1 AS x FROM kv_backup WHERE day = ?1 LIMIT 1").bind(day).first()) return { ok: true, day, skipped: true };
  const rows = [];
  for (const prefix of BK_PREFIX) {
    let cursor;
    do {
      const r = await env.USERS.list({ prefix, cursor });
      for (const k of r.keys) { const v = await env.USERS.get(k.name); if (v != null) rows.push([k.name, v]); }
      cursor = r.list_complete ? null : r.cursor;
    } while (cursor);
  }
  if (!rows.length) return { ok: true, day, n: 0 };
  // 한 묶음은 모두 들어가거나 모두 취소돼요. 오래된 것은 새 백업이 들어갈 때만 지워요
  await db.batch([...rows.map(([k, v]) => db.prepare("INSERT OR REPLACE INTO kv_backup (day, k, v, at) VALUES (?1, ?2, ?3, ?4)").bind(day, k, v, now)),
    db.prepare("DELETE FROM kv_backup WHERE at < ?1").bind(now - BK_DAYS * 864e5),
    ...(lockReady ? [db.prepare("DELETE FROM login_fail WHERE at < ?1").bind(now - 864e5)] : [])]);
  return { ok: true, day, n: rows.length };
}
const bkKeys = (id) => ["user:" + id, "watch:" + id, trackKey(id), "vpf:" + id, rvwKey(id), cfavKey(id), coneKey(id), ccmpKey(id)];
async function handleBackup(request, env) { // 관리자만 (부르는 곳에서 확인)
  if (!env.CRYPTO_DB) return json({ error: "D1(CRYPTO_DB)이 연결되지 않아 백업이 없어요" }, 503);
  await bkTable(env);
  const db = env.CRYPTO_DB;
  if (request.method === "GET") {
    const { results } = await db.prepare("SELECT day, k, at FROM kv_backup ORDER BY at DESC, k").all();
    const D = {};
    for (const r of results) {
      const id = r.k.startsWith("track:u:") ? r.k.slice(8) : r.k === "track:list" ? null : r.k.slice(r.k.indexOf(":") + 1);
      const d = (D[r.day] = D[r.day] || { day: r.day, at: new Date(r.at).toISOString(), ids: [] });
      if (id && !d.ids.includes(id)) d.ids.push(id);
    }
    return json({ days: Object.values(D), keep_days: BK_DAYS });
  }
  const b = await request.json().catch(() => ({}));
  const id = String(b.id || "").trim().toLowerCase(), day = String(b.day || "").slice(0, 40);
  if (!id || !day) return json({ error: "아이디와 날짜를 골라 주세요" }, 400);
  const keys = bkKeys(id), old = new Map();
  for (const k of keys) { const r = await db.prepare("SELECT v FROM kv_backup WHERE day = ?1 AND k = ?2").bind(day, k).first(); if (r) old.set(k, r.v); }
  if (!old.size) return json({ error: "그날 백업에 그 아이디가 없어요" }, 404);
  // 되살리기도 되돌릴 수 있게 지금 값을 먼저 백업에 남겨요
  const now = Date.now(), tag = "되살리기 전 " + new Date(now + 9 * 36e5).toISOString().slice(0, 16).replace("T", " "), cur = new Map();
  for (const k of keys) { const v = await env.USERS.get(k); if (v != null) cur.set(k, v); }
  if (cur.size) await db.batch([...cur].map(([k, v]) => db.prepare("INSERT OR REPLACE INTO kv_backup (day, k, v, at) VALUES (?1, ?2, ?3, ?4)").bind(tag, k, v, now)));
  let n = 0;
  for (const [k, v] of old) {
    if (k.startsWith("user:")) { // 지금 있는 계정의 비밀번호·막힘 상태는 옛 값으로 되돌리지 않아요
      if (cur.has(k) || id === adminId(env)) continue;
      const u = JSON.parse(v); u.ver = (u.ver || 0) + 1; // 지우기 전의 로그인은 되살리지 않아요
      await env.USERS.put(k, JSON.stringify(u)); userCache.delete(id);
    } else await env.USERS.put(k, v);
    n++;
  }
  if (old.has(rvwKey(id))) await reviewSync(env, id, JSON.parse(old.get(rvwKey(id))));
  const ck = [cfavKey(id), coneKey(id), ccmpKey(id)].filter((k) => old.has(k));
  if (ck.length) await coinSync(env, Object.fromEntries(ck.map((k) => [k, JSON.parse(old.get(k))])));
  return json({ ok: true, restored: n });
}

async function handleLogin(request, env) {
  const f = await request.formData().catch(() => null);
  const id = String((f && f.get("id")) || "").trim().toLowerCase();
  const pw = String((f && f.get("pw")) || "");
  const keep = !!(f && f.get("keep"));
  let ok = false, ver = 0;
  const lk = await lockKeys(request, env, id);
  if ((await lockTry(env, lk.ip, LOCK_IP)) || (await lockTry(env, lk.id, LOCK_ID))) return loginPage("비밀번호를 여러 번 틀려서 잠시 잠갔어요. 15분 뒤에 다시 해 주세요.", 429);
  if (id && pw) {
    if (id === adminId(env)) ok = safeEq(pw, env.ADMIN_PASSWORD);
    else {
      const u = await getUser(env, id, true);
      if (u && !u.blocked && (await checkPw(pw, u.pw))) { ok = true; ver = u.ver || 0; }
      if (u && u.blocked) { await new Promise((r) => setTimeout(r, 1000)); return loginPage("이 계정은 관리자가 막아 두었어요.", 403); }
    }
  }
  if (!ok) {
    await new Promise((r) => setTimeout(r, 1500)); // 마구 넣어보기 늦추기
    return loginPage("아이디나 비밀번호가 맞지 않아요.", 401);
  }
  await lockClear(env, [lk.ip, lk.id]);
  return new Response(null, { status: 303, headers: { "Location": "/", "Set-Cookie": await makeCookie(env, id, ver, keep), "Cache-Control": "no-store" } });
}
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });

function adminPage(me) {
  const script = `<script>
const $=s=>document.querySelector(s);const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function call(m,u,b){const r=await fetch(u,{method:m,headers:{"Content-Type":"application/json"},body:b?JSON.stringify(b):undefined});const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||"실패");return j}
function msg(el,t,ok){el.className=ok?"ok":"err";el.textContent=t}
async function load(){const j=await call("GET","/api/users");$("#list").innerHTML=j.users.length?j.users.map(u=>\`<tr><td><b>\${esc(u.id)}</b></td><td>\${u.blocked?'<span class="err">막힘</span>':'사용 중'}</td><td>\${esc((u.created||"").slice(0,10))}</td><td class="row"><button class="ghost" data-b="\${esc(u.id)}" data-v="\${u.blocked?0:1}">\${u.blocked?"막기 풀기":"막기"}</button><button class="ghost" data-r="\${esc(u.id)}">비밀번호 바꾸기</button><button class="ghost" data-d="\${esc(u.id)}">삭제</button></td></tr>\`).join(""):'<tr><td colspan="4">아직 추가한 사용자가 없어요.</td></tr>'}
$("#add").onsubmit=async e=>{e.preventDefault();try{await call("POST","/api/users",{id:$("#nid").value,pw:$("#npw").value});msg($("#am"),"추가했어요. 아이디와 비밀번호를 그 사람에게 알려 주세요.",1);$("#nid").value="";$("#npw").value="";load()}catch(x){msg($("#am"),x.message)}};
$("#list").onclick=async e=>{const b=e.target.closest("button");if(!b)return;try{
 if(b.dataset.b){await call("POST","/api/users/"+b.dataset.b,{blocked:b.dataset.v==="1"})}
 else if(b.dataset.r){const p=prompt(b.dataset.r+" 의 새 비밀번호 (8자 이상)");if(!p)return;await call("POST","/api/users/"+b.dataset.r,{pw:p});alert("바꿨어요. 그 사람은 새 비밀번호로 다시 로그인해야 해요.")}
 else if(b.dataset.d){if(!confirm(b.dataset.d+" 계정을 삭제할까요? 관심종목·감시 목록·관찰 카드·관심 코인·모의투자도 함께 지워져요. (백업에는 14일 남아 있다가 지워져요)"))return;await call("DELETE","/api/users/"+b.dataset.d)}
 load()}catch(x){alert(x.message)}};
let BK=[];
async function loadBk(){try{const j=await call("GET","/api/backup");BK=j.days;$("#bd").innerHTML=BK.map((d,i)=>\`<option value="\${i}">\${esc(d.day)}</option>\`).join("");bkIds();
 msg($("#bm"),BK.length?"가장 최근 백업: "+BK[0].day:"아직 백업이 없어요. 하루 안에 첫 백업이 만들어져요.",1)}catch(x){msg($("#bm"),x.message)}}
function bkIds(){const d=BK[$("#bd").value];$("#bi").innerHTML=d?d.ids.map(i=>\`<option>\${esc(i)}</option>\`).join(""):""}
$("#bd").onchange=bkIds;
$("#bg").onclick=async()=>{const d=BK[$("#bd").value],id=$("#bi").value;if(!d||!id)return;if(!confirm(id+" 의 관심종목·감시 목록·관찰 카드·관심 코인·모의투자를 '"+d.day+"' 백업으로 되돌릴까요? 지금 값은 '되살리기 전'으로 따로 남겨 둬요."))return;try{await call("POST","/api/backup",{id,day:d.day});await loadBk();load();msg($("#bm"),"되돌렸어요.",1)}catch(x){msg($("#bm"),x.message)}};
load();loadBk();
</script>`;
  return page("관리 · 인베스트 보드", `<div class="box wide"><div class="top"><h1><span></span>사용자 관리</h1><a href="/">← 보드로</a></div>
<p>관리자(${me.id})만 보는 화면이에요. 사용자를 추가하고, 막거나, 비밀번호를 바꿀 수 있어요. 막으면 그 사람은 바로 다시 들어오지 못해요.</p>
<h2>사용자 추가</h2><form id="add" class="row" style="align-items:flex-end"><div style="flex:1"><label>아이디 (영문 소문자·숫자 3~20자)</label><input id="nid" autocapitalize="none" required></div><div style="flex:1"><label>비밀번호 (8자 이상)</label><input id="npw" required minlength="8"></div><button>추가</button></form><p id="am"></p>
<h2>사용자 목록</h2><table><thead><tr><th>아이디</th><th>상태</th><th>만든 날</th><th></th></tr></thead><tbody id="list"><tr><td colspan="4">불러오는 중</td></tr></tbody></table>
<h2>백업에서 되살리기</h2><p>계정·관심종목·감시 목록·관찰 카드·관심 코인·모의투자를 하루 한 번 Cloudflare 안에 복사하고 14일 보관해요. 여기에는 날짜와 아이디만 보이고, 모의투자 값은 관리자에게도 보이지 않아요.</p>
<div class="row"><select id="bd" aria-label="백업 날짜"></select><select id="bi" aria-label="아이디"></select><button class="ghost" id="bg" type="button">되살리기</button></div><p id="bm"></p>
<p style="margin-top:18px">관리자 비밀번호는 Cloudflare 설정(ADMIN_PASSWORD)에서 바꿔요. 바꾸면 모든 사람이 다시 로그인해야 해요.</p></div>${script}`);
}
function accountPage(me) {
  return page("내 계정 · 인베스트 보드", `<form class="box" id="f"><div class="top"><h1><span></span>내 계정</h1><a href="/">← 보드로</a></div><p>${me.id} 으로 로그인했어요.</p>
<label>지금 비밀번호</label><input id="o" type="password" autocomplete="current-password" required>
<label>새 비밀번호 (8자 이상)</label><input id="n" type="password" autocomplete="new-password" minlength="8" required>
<button>비밀번호 바꾸기</button><p id="m"></p><p><a href="/logout">로그아웃</a></p></form>
<script>document.getElementById("f").onsubmit=async e=>{e.preventDefault();const m=document.getElementById("m");const r=await fetch("/api/password",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({old:document.getElementById("o").value,pw:document.getElementById("n").value})});const j=await r.json().catch(()=>({}));m.className=r.ok?"ok":"err";m.textContent=r.ok?"바꿨어요. 다른 기기에서는 새 비밀번호로 다시 로그인해야 해요.":(j.error||"실패")}</script>`);
}

// 로그인·계정·관심종목·관리 요청 처리. 해당 없으면 null
async function handleAuth(request, env, here) {
  const p = here.pathname, m = request.method;
  if (p === "/login" && m === "POST") return handleLogin(request, env);
  if (p === "/logout") return new Response(null, { status: 303, headers: { "Location": "/", "Cache-Control": "no-store", "Set-Cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax` } });
  const me = await currentUser(request, env);
  if (!me) {
    if (p.startsWith("/api/") || here.searchParams.get("u") || /\.json$/.test(p)) return json({ error: "로그인이 필요해요" }, 401);
    return loginPage("");
  }
  if (m !== "GET" && m !== "HEAD") { // 다른 사이트에서 보낸 요청 막기
    const o = request.headers.get("Origin");
    if (o && o !== here.origin) return json({ error: "forbidden" }, 403);
  }
  if (p === "/api/me") return json({ id: me.id, admin: me.admin });
  if (p === "/api/tts" && m === "POST") return handleTts(request, env);
  if (p === "/api/crypto-board") return handleCryptoBoard(request, env, me.id, me.admin);
  if (p === "/api/watch") {
    if (m === "GET") return json((await env.USERS.get("watch:" + me.id, "json")) || { list: null });
    if (m === "PUT") {
      const b = await request.json().catch(() => null);
      const list = Array.isArray(b && b.list) ? b.list.filter((x) => typeof x === "string" && x.length < 60).slice(0, 300) : null;
      if (!list) return json({ error: "잘못된 목록" }, 400);
      await env.USERS.put("watch:" + me.id, JSON.stringify({ list, updated: new Date().toISOString() }));
      return json({ ok: true });
    }
  }
  if (p === "/api/track") { // 내 감시 목록 (사람마다 따로)
    if (m === "GET") return json(await getTrack(env, me));
    if (m === "POST") return saveTrack(request, env, me);
  }
  if (p === "/api/review") { // 내 관찰 카드 (사람마다 따로, 관리자 목록은 review_ai.json)
    if (m === "GET") return json(me.admin ? { admin: true } : await getRvw(env, me.id));
    if (m === "POST") return reviewReq(request, env, me);
  }
  if (p === "/api/coins") { // 내 관심 코인 8종과 추적 코인 1종 (사람마다 따로)
    if (m === "GET") return json(await getCoins(env, me.id));
    if (m === "POST") return saveCoins(request, env, me);
  }
  if (p === "/api/research-req" && m === "POST") return researchReq(request, env, me);
  if (p === "/api/vpf") { // 내 모의투자 (수량·평단가) — 본인만
    if (m === "GET") return json((await env.USERS.get("vpf:" + me.id, "json")) || { ok: false, pos: {} });
    if (m === "PUT") {
      const v = cleanVpf(await request.json().catch(() => null));
      await env.USERS.put("vpf:" + me.id, JSON.stringify(v));
      return json({ ok: true, saved: Object.keys(v.pos).length, lots: true });
    }
  }
  // ✅ 허락받은 출처는 관리자만(2026-12-28). 답장 원문과 거절한 곳(no: 1)은 공개 저장소가 아니라 KV(permit:notes)에만 둬요. 메일 원본이 따로 있어 백업에는 넣지 않아요
  if (p === "/permits.json" && !me.admin) return json({ error: "관리자만 볼 수 있어요" }, 403);
  if (p === "/api/permit-notes") {
    if (!me.admin) return json({ error: "관리자만 할 수 있어요" }, 403);
    const N = (await env.USERS.get("permit:notes", "json")) || {};
    if (m === "GET") return json({ notes: N });
    if (m === "PUT") {
      const b = await request.json().catch(() => null), k = String((b && b.site) || "").trim().toLowerCase(), t = b && b.text;
      if (!/^[\w.:-]{3,80}$/.test(k) || k === "__proto__" || typeof t !== "string" || t.length > 8000) return json({ error: "답장 내용을 확인해 주세요(8천 자까지)" }, 400);
      const no = !!b.no, name = String(b.name || "").trim().slice(0, 60), day = String(b.day || "");
      if (no && t.trim() && (!name || !/^\d{4}-\d\d-\d\d$/.test(day))) return json({ error: "이름과 답장 받은 날을 적어 주세요" }, 400);
      if (t.trim()) N[k] = { text: t.trim(), at: new Date().toISOString(), ...(no ? { no: 1, name, day } : {}) }; else delete N[k];
      if (Object.keys(N).length > 300) return json({ error: "답장은 300곳까지 넣을 수 있어요" }, 400);
      await env.USERS.put("permit:notes", JSON.stringify(N));
      return json({ ok: true, notes: N });
    }
  }
  if (p === "/account") return accountPage(me);
  if (p === "/api/password" && m === "POST") {
    if (me.admin) return json({ error: "관리자 비밀번호는 Cloudflare 설정에서 바꿔요" }, 400);
    const b = await request.json().catch(() => ({}));
    const u = await getUser(env, me.id, true);
    if (!u || !(await checkPw(String(b.old || ""), u.pw))) { await new Promise((r) => setTimeout(r, 1000)); return json({ error: "지금 비밀번호가 맞지 않아요" }, 400); }
    if (String(b.pw || "").length < 8) return json({ error: "새 비밀번호는 8자 이상이어야 해요" }, 400);
    u.pw = await hashPw(String(b.pw));
    u.ver = (u.ver || 0) + 1; // 다른 기기의 로그인은 끊기
    await env.USERS.put("user:" + me.id, JSON.stringify(u));
    userCache.delete(me.id);
    // 지금 이 기기는 새 로그인 표식을 받아 계속 로그인된 채로 둠
    return new Response(JSON.stringify({ ok: true }), { headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "Set-Cookie": await makeCookie(env, me.id, u.ver, me.keep) } });
  }
  if (p === "/api/backup") {
    if (!me.admin) return json({ error: "관리자만 할 수 있어요" }, 403);
    if (m === "GET" || m === "POST") return handleBackup(request, env);
  }
  if (p === "/admin" || p.startsWith("/api/users")) {
    if (!me.admin) return p === "/admin" ? page("권한 없음", `<div class="box"><p>관리자만 볼 수 있어요. <a href="/">보드로</a></p></div>`, 403) : json({ error: "관리자만 할 수 있어요" }, 403);
    if (p === "/admin") return adminPage(me);
    if (p === "/api/users" && m === "GET") {
      const users = [];
      let cursor;
      do {
        const r = await env.USERS.list({ prefix: "user:", cursor });
        for (const k of r.keys) {
          const u = await env.USERS.get(k.name, "json");
          if (u) users.push({ id: k.name.slice(5), blocked: !!u.blocked, created: u.created });
        }
        cursor = r.list_complete ? null : r.cursor;
      } while (cursor);
      return json({ users });
    }
    if (p === "/api/users" && m === "POST") {
      const b = await request.json().catch(() => ({}));
      const id = String(b.id || "").trim().toLowerCase();
      if (!ID_RX.test(id)) return json({ error: "아이디는 영문 소문자·숫자 3~20자로 해 주세요" }, 400);
      if (id === adminId(env)) return json({ error: "관리자 아이디와 같아요" }, 400);
      if (String(b.pw || "").length < 8) return json({ error: "비밀번호는 8자 이상이어야 해요" }, 400);
      if (await env.USERS.get("user:" + id)) return json({ error: "이미 있는 아이디예요" }, 400);
      await env.USERS.put("user:" + id, JSON.stringify({ pw: await hashPw(String(b.pw)), blocked: false, ver: 0, created: new Date().toISOString() }));
      return json({ ok: true });
    }
    const mm = p.match(/^\/api\/users\/([a-z0-9._-]+)$/);
    if (mm) {
      const id = mm[1], key = "user:" + id;
      const u = await env.USERS.get(key, "json");
      if (!u) return json({ error: "없는 사용자예요" }, 404);
      if (m === "DELETE") { await env.USERS.delete(key); await env.USERS.delete("watch:" + id); await env.USERS.delete(trackKey(id)); await env.USERS.delete("vpf:" + id); const rv = await env.USERS.get(rvwKey(id)); if (rv) { await env.USERS.delete(rvwKey(id)); await reviewSync(env, id); }
        const ck = []; for (const k of [cfavKey(id), coneKey(id), ccmpKey(id)]) if (await env.USERS.get(k)) { await env.USERS.delete(k); ck.push(k); }
        if (ck.length) await coinSync(env, Object.fromEntries(ck.map((k) => [k, null])));
        userCache.delete(id); return json({ ok: true }); }
      if (m === "POST") {
        const b = await request.json().catch(() => ({}));
        if (typeof b.blocked === "boolean") { u.blocked = b.blocked; u.ver = (u.ver || 0) + 1; }
        if (b.pw !== undefined) {
          if (String(b.pw).length < 8) return json({ error: "비밀번호는 8자 이상이어야 해요" }, 400);
          u.pw = await hashPw(String(b.pw)); u.ver = (u.ver || 0) + 1;
        }
        await env.USERS.put(key, JSON.stringify(u));
        userCache.delete(id);
        return json({ ok: true });
      }
    }
    return json({ error: "없는 기능" }, 404);
  }
  return null; // 로그인됨 → 화면·시세로 진행
}

export default {
  async scheduled(event, env, ctx) {
    ENV = env;
    ctx.waitUntil(snapSave(env).catch((e) => console.log("사본 보관 실패", e && e.name)));
    ctx.waitUntil(wakeCollector(env));
    if (new Date(event.scheduledTime || Date.now()).getUTCMinutes() < 10) ctx.waitUntil(cbSync(env).catch(() => {})); // 1시간에 한 번 가드레일 관측값을 D1 에
    if (new Date(event.scheduledTime || Date.now()).getUTCMinutes() < 10) ctx.waitUntil(kvBackup(env).catch((e) => console.log("백업 실패", e && e.name))); // 그날 첫 백업만 만들고 나머지는 건너뜀
  },

  async fetch(request, env) {
    ENV = env;
    const here = new URL(request.url);
    if (here.pathname === "/fred" && request.method === "GET") return handleFred(here);
    if (authOn(env)) {
      const r = await handleAuth(request, env, here);
      if (r) return r;
    } else if (here.pathname === "/api/tts" && request.method === "POST") {
      const o = request.headers.get("Origin");
      if (o && o !== here.origin) return new Response("forbidden", { status: 403 });
      return handleTts(request, env);
    } else if (here.pathname === "/api/crypto-board") {
      const o = request.headers.get("Origin");
      if (request.method !== "GET" && o && o !== here.origin) return new Response("forbidden", { status: 403 });
      return handleCryptoBoard(request, env, "open", false);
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
    if (!target) return serveSite(here, request);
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
