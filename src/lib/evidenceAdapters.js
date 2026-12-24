// 지금 수집기(collector/*.py)가 만드는 JSON 을 근거 공통 형식으로 바꾸는 어댑터 (제안)
//   docs/news.json       → 언론사(rss:…)·텔레그램(tg:…) 기사
//   docs/watch.json      → 종목 감시: 공시 disc(국내=DART, 미국=SEC), 종목 기사 news
//   docs/ownership.json  → 지분구조: DART 지분 사건 events(rcp 접수번호)
//   docs/trade.json      → 산업통상부 월 수출입 동향 months / 품목 items
// 이 파일은 읽기만 해요. 수집기 자체는 바꾸지 않아요.
import { normalizeEvidenceItem, VERIFICATION_STATUS, SOURCE_TIER } from "./evidenceSchema.js";

const DART_VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=";

// 제목 낱말로 claim_type 추정 (AI 없음, 앞에서부터 먼저 맞는 것)
const CLAIM_RULES = [
  ["rumor", /(찌라시|루머|카더라|미확인|소문|(인수|매각|합병|퇴진|사임|부도|상장|철수|교체|파산)설)/],
  ["filing", /(공시|보고서|신고서|8-K|10-Q|10-K|13F|Form\s?4)/i],
  ["contract", /(수주|공급계약|계약 체결|단일판매|MOU|협약|기술이전|라이선스)/i],
  ["capex", /(증설|신공장|설비투자|공장 건설|CAPEX|투자 결정|라인 구축)/i],
  ["trade", /(수출|수입|무역수지|관세)/],
  ["price", /(급등|급락|상한가|하한가|신고가|주가|목표가|%\s*(상승|하락))/],
];
export function guessClaimType(title = "") {
  for (const [type, rx] of CLAIM_RULES) if (rx.test(title)) return type;
  return "general";
}

// 기사 제목에 나오는 감시 종목 이름 찾기 (entities)
export function findEntities(text = "", names = []) {
  return names.filter((n) => n && text.includes(n));
}

// ── 1) 뉴스 (docs/news.json items[]) ─────────────────────────────
// { id:"rss:…"|"tg:채널/번호", market, source, time, title, summary, url, link, base, breaking }
export function fromNewsItem(item, { watchNames = [], observedAt } = {}) {
  const isTg = String(item.id || "").startsWith("tg:");
  const text = `${item.title || ""} ${item.summary || ""} ${(item.kw || []).join(" ")}`;
  return normalizeEvidenceItem({
    id: item.id,
    sourceType: isTg ? "telegram" : "press",
    sourceName: item.source,
    publishedAt: item.time,
    observedAt,
    entities: findEntities(text, watchNames),
    claimType: guessClaimType(item.title),
    title: item.title,
    summary: item.summary,
    url: item.url,
    corroborated: false, // 텔레그램은 crossCorroborate() 가 나중에 올려 줌
    meta: {
      market: item.market,
      breaking: !!item.breaking,
      linked_url: item.link || "", // 텔레그램 글이 걸어 둔 원문 기사 주소
    },
  });
}

// ── 2) 종목 감시 공시 (docs/watch.json items[].disc[]) ─────────────
// { d, t, who, u, lv, key }  — 국내(type kr)=DART, 미국(type us)=SEC
// 원래 칸 이름 "key"(중요 공시 표시)는 뜻이 보이게 is_major_filing 으로 담아요.
export function fromWatchDisclosure(stock, disc, { observedAt } = {}) {
  const isUs = stock.type === "us";
  return normalizeEvidenceItem({
    sourceType: isUs ? "sec" : "dart",
    sourceName: isUs ? "SEC EDGAR" : "DART",
    publishedAt: disc.d,
    observedAt,
    entities: [stock.name, stock.id],
    claimType: guessClaimType(disc.t) === "contract" ? "contract" : "filing",
    title: disc.t,
    summary: disc.who && disc.who !== "SEC" ? `제출인: ${disc.who}` : "",
    url: disc.u,
    meta: { stock_id: stock.id, filer: disc.who, tone: disc.lv, is_major_filing: !!disc.key },
  });
}

// ── 3) 종목 감시 기사 (docs/watch.json items[].news[]) ─────────────
// { t, u, s, time, sent, g, b, subj, ... }
export function fromWatchNews(stock, n, { observedAt } = {}) {
  return normalizeEvidenceItem({
    sourceType: "press",
    sourceName: n.s,
    publishedAt: n.time || null,
    observedAt,
    entities: [stock.name, stock.id],
    claimType: guessClaimType(n.t),
    title: n.t,
    url: n.u,
    meta: { stock_id: stock.id, sentiment: n.sent, about_stock: !!n.subj },
  });
}

// ── 4) 지분구조 사건 (docs/ownership.json items[].events[]) ─────────
// { d, k, lb, t, who, rcp }
export function fromOwnershipEvent(co, ev, { observedAt } = {}) {
  return normalizeEvidenceItem({
    sourceType: co.mk === "us" ? "sec" : "dart",
    sourceName: co.mk === "us" ? "SEC EDGAR" : "DART",
    publishedAt: ev.d,
    observedAt,
    entities: [co.name, co.code],
    claimType: "filing",
    title: ev.t,
    summary: [ev.lb, ev.who && `제출인: ${ev.who}`].filter(Boolean).join(" · "),
    url: ev.rcp ? DART_VIEW + ev.rcp : "",
    meta: { stock_id: co.code, event_kind: ev.k, rcp_no: ev.rcp },
  });
}

// ── 5) 수출입 월 총괄 (docs/trade.json months[]) ───────────────────
// { ym, exp, exp_yoy, imp, imp_yoy, bal, daily, url }  금액 단위 억 달러
export function fromTradeMonth(m, { observedAt } = {}) {
  if (m.exp == null) return null; // 비어 있는 달은 근거로 안 씀
  const [y, mo] = m.ym.split("-");
  const pct = (v) => (v == null ? "?" : `${v > 0 ? "+" : ""}${v}%`);
  return normalizeEvidenceItem({
    sourceType: "trade",
    sourceName: "산업통상부 월 수출입 동향(관세청 통관 잠정치)",
    publishedAt: `${m.ym}-01`,
    observedAt,
    claimType: "trade",
    title: `${y}년 ${Number(mo)}월 수출입 동향`,
    summary: [
      `수출 ${m.exp}억 달러(${pct(m.exp_yoy)})`,
      m.imp != null && `수입 ${m.imp}억 달러(${pct(m.imp_yoy)})`,
      m.bal != null && `무역수지 ${m.bal}억 달러`,
    ].filter(Boolean).join(", "),
    url: m.url || "",
    meta: { ym: m.ym, exp: m.exp, exp_yoy: m.exp_yoy, imp: m.imp, imp_yoy: m.imp_yoy, bal: m.bal },
  });
}

// ── 6) 수출입 품목 (docs/trade.json items[]) ───────────────────────
// { name, last, last_ym, yoy, yoy3, trend, tags, share }
export function fromTradeProduct(p, { url = "", observedAt } = {}) {
  return normalizeEvidenceItem({
    sourceType: "trade",
    sourceName: "산업통상부 월 수출입 동향",
    publishedAt: p.last_ym ? `${p.last_ym}-01` : null,
    observedAt,
    entities: [p.name],
    claimType: "trade",
    title: `${p.name} ${p.last_ym} 수출 ${p.last}억 달러 (1년 전보다 ${p.yoy}%)`,
    summary: `최근 3개월 평균 증감률 ${p.yoy3}%, 흐름 ${p.trend}, 수출 비중 ${p.share}%`,
    url,
    meta: { product: p.name, yoy: p.yoy, yoy3: p.yoy3, trend: p.trend, tags: p.tags || [] },
  });
}

// ── 교차 확인: 같은 이야기를 서로 다른 출처가 다뤘는지 세어서 단계를 올려요 ──
//   텔레그램 RUMOR      → 다른 출처 포함 2곳 이상, 그중 언론·공시 1곳 이상이면 CORROBORATED
//   언론 SINGLE_SOURCE  → 텔레그램이 아닌 다른 출처(언론·공시) 1곳 이상이 더 있으면 CORROBORATED
// 같은 이야기 판단 = 제목 두 글자 묶음 겹침(Jaccard) ≥ threshold, 시간 차 windowHours 안.
// 텔레그램 글이 걸어 둔 원문(linked_url)은 같은 출처로 봐서 독립 출처로 세지 않아요.
// 텔레그램끼리는 서로 옮겨 적는 일이 많아서 텔레그램만으로는 올리지 않아요.
// 같은 매체의 여러 코너(예: '연합뉴스 경제'·'연합뉴스 국제')는 매체 이름 첫 낱말로 묶어 한 곳으로 세요.
function bigrams(s = "") {
  const t = s.replace(/[\s\[\]()…·"'“”‘’.,!?:\-]/g, "");
  const out = new Set();
  for (let i = 0; i < t.length - 1; i += 1) out.add(t.slice(i, i + 2));
  return out;
}
const outlet = (name = "") => String(name).trim().split(/\s+/)[0];

// 반대 방향 낱말 짝: 같은 이야기로 묶였어도 한쪽은 A, 다른 쪽은 B 면 서로 다른 말 → 승격 보류.
// 한 제목에 양쪽 낱말이 다 있으면(예: '하락 출발 후 상승 전환') 방향을 모른다고 보고 따지지 않아요. collector/evidence.py 와 같아요.
export const CONFLICT_PAIRS = [
  ["확대", "축소"], ["증가", "감소"], ["상향", "하향"], ["인상", "인하"], ["흑자", "적자"],
  ["호조", "부진"], ["통과", "부결"], ["순매수", "순매도"],
  ["승인|허가", "반려|불허|거절"],
  ["수주|체결", "해지|취소|철회|파기"],
  ["상승|급등|강세", "하락|급락|약세"],
];
const CONFLICT_RX = CONFLICT_PAIRS.map(([a, b]) => [new RegExp(a), new RegExp(b)]);
const FUTURE_SLACK_MS = 3600e3; // 수집 시각보다 1시간 넘게 뒤인 발행 시각은 믿지 않아요
const COPY_MIN = 30; // 요약 글이 30자 넘게 똑같으면 옮겨 실은 글(독립 확인 아님)
export function directions(title = "") {
  return CONFLICT_RX.map(([a, b]) => {
    const ha = a.test(title), hb = b.test(title);
    return ha && !hb ? "A" : hb && !ha ? "B" : "";
  });
}
const conflicts = (da, db) => da.some((x, k) => x && db[k] && x !== db[k]);

// 가드레일:
//  - 반대 방향 낱말이 부딪히면 올리지 않음 (meta.corroboration_hold reason=conflict)
//  - 발행 시각이 수집 시각보다 뒤(역전)면 올리지도, 근거로 세지도 않음 (reason=time)
//  - 발행 시각이 없는 글은 시차를 못 재니 근거로 세지 않음
//  - 요약이 똑같은 글(옮겨 실음)은 독립 출처로 세지 않음
export function crossCorroborate(items, { threshold = 0.45, windowHours = 48, minSources = 2, now = null } = {}) {
  const isTg = (e) => e.source_tier === SOURCE_TIER.TIER_3_TELEGRAM;
  const needs = (e) =>
    (isTg(e) && e.verification_status === VERIFICATION_STATUS.RUMOR) ||
    e.verification_status === VERIFICATION_STATUS.SINGLE_SOURCE;
  const toMs = (s) => (s ? Date.parse(s) : NaN);
  const grams = items.map((e) => bigrams(e.title));
  const ms = items.map((e) => toMs(e.published_at));
  const obs = items.map((e) => toMs(now != null ? now : e.observed_at));
  const future = ms.map((m, k) => !Number.isNaN(m) && !Number.isNaN(obs[k]) && m - obs[k] > FUTURE_SLACK_MS);
  const dirs = items.map((e) => directions(e.title));
  // 두 글자 묶음 → 글 번호 목록 (겹치는 글만 빨리 찾기)
  const index = new Map();
  grams.forEach((g, j) => {
    for (const b of g) {
      if (!index.has(b)) index.set(b, []);
      index.get(b).push(j);
    }
  });
  return items.map((e, i) => {
    if (!needs(e) || !grams[i].size) return e;
    if (future[i]) return { ...e, meta: { ...e.meta, corroboration_hold: { reason: "time" } } };
    const shared = new Map();
    for (const b of grams[i]) for (const j of index.get(b)) if (j !== i) shared.set(j, (shared.get(j) || 0) + 1);
    const outlets = new Set([outlet(e.source_name)]);
    const refs = [];
    const clash = [];
    let nonTg = 0;
    for (const [j, n] of shared) {
      const o = items[j];
      if (n / (grams[i].size + grams[j].size - n) < threshold) continue;
      if (Number.isNaN(ms[i]) || Number.isNaN(ms[j]) || future[j] || Math.abs(ms[i] - ms[j]) > windowHours * 3600e3) continue;
      if (conflicts(dirs[i], dirs[j])) { clash.push(o.id); continue; }
      if (outlets.has(outlet(o.source_name))) continue;
      if (o.url_or_ref && o.url_or_ref === (e.meta && e.meta.linked_url)) continue; // 원문 자체는 독립 확인이 아님
      if ([...e.summary].length >= COPY_MIN && o.summary === e.summary) continue; // 같은 글을 옮겨 실은 것
      outlets.add(outlet(o.source_name));
      refs.push(o.id);
      if (!isTg(o)) nonTg += 1;
    }
    if (clash.length) return { ...e, meta: { ...e.meta, corroboration_hold: { reason: "conflict", with: clash.slice(0, 5) } } };
    if (outlets.size < minSources || nonTg === 0) return e;
    return {
      ...e,
      verification_status: VERIFICATION_STATUS.CORROBORATED,
      is_main_fact_eligible: true,
      usage: "main",
      meta: { ...e.meta, corroborated_by: refs.slice(0, 5) },
    };
  });
}

// ── 한 번에: 네 자료 파일 → 근거 목록 ─────────────────────────────
export function buildEvidence({ news, watch, ownership, trade } = {}, { observedAt = new Date().toISOString() } = {}) {
  const out = [];
  const stocks = (watch && watch.items) || [];
  const watchNames = stocks.map((s) => s.name).filter(Boolean);
  for (const it of (news && news.items) || []) out.push(fromNewsItem(it, { watchNames, observedAt }));
  for (const s of stocks) {
    for (const d of s.disc || []) out.push(fromWatchDisclosure(s, d, { observedAt }));
    for (const n of s.news || []) out.push(fromWatchNews(s, n, { observedAt }));
  }
  for (const co of (ownership && ownership.items) || []) {
    for (const ev of co.events || []) out.push(fromOwnershipEvent(co, ev, { observedAt }));
  }
  if (trade) {
    const months = (trade.months || []).map((m) => fromTradeMonth(m, { observedAt })).filter(Boolean);
    out.push(...months);
    const lastUrl = months.length ? months[months.length - 1].url_or_ref : "";
    for (const p of trade.items || []) out.push(fromTradeProduct(p, { url: lastUrl, observedAt }));
  }
  // 같은 id 는 하나만
  const seen = new Set();
  const uniq = out.filter((e) => (seen.has(e.id) ? false : (seen.add(e.id), true)));
  return crossCorroborate(uniq, { now: observedAt });
}

// 메인 사실 / 단독 보도 / 단서 나누기 (텔레그램 단독은 단서 칸에 격리)
export function splitMainAndLeads(evidence) {
  const is = (st) => (e) => e.verification_status === st;
  return {
    main: evidence.filter((e) => e.is_main_fact_eligible),               // 확정 + 교차 확인
    single: evidence.filter(is(VERIFICATION_STATUS.SINGLE_SOURCE)),     // 언론 단독 보도 (출처 한 곳이라고 표시해서 쓰기)
    leads: evidence.filter(is(VERIFICATION_STATUS.RUMOR)),              // 텔레그램 단독 단서
  };
}
