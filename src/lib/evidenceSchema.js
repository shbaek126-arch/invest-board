// 근거(evidence) 공통 형식 — 공시·무역통계 / 언론 / 텔레그램을 한 모양으로 맞추고
// 출처 등급(source_tier)과 확인 단계(verification_status)를 붙여요.
// 비밀값(키·토큰·비밀번호 등)은 meta 에서 이름으로 걸러 내요.

export const SOURCE_TIER = Object.freeze({
  TIER_1_FILING_TRADE: "TIER_1_FILING_TRADE", // DART, SEC, 산업통상부 수출입 등
  TIER_2_PRESS: "TIER_2_PRESS",               // 언론사, 증권사 리포트
  TIER_3_TELEGRAM: "TIER_3_TELEGRAM",         // 텔레그램 채널
});

export const VERIFICATION_STATUS = Object.freeze({
  VERIFIED: "VERIFIED",           // 공시·무역통계 등 1차 확정 데이터
  CORROBORATED: "CORROBORATED",   // 2개 이상 독립 소스 교차 확인
  SINGLE_SOURCE: "SINGLE_SOURCE", // 언론·리포트 한 곳만 보도 (단독 보도, 교차 확인 전)
  RUMOR: "RUMOR",                 // 텔레그램 단독·미확인 단서 (메인 팩트 격리)
});

// 비밀값 칸 이름 (2026-12-18 정밀화): 'key'·'auth' 한 낱말만으로는 지우지 않아요.
// (예: 공시의 key, author, monkey 는 남기고 api_key, apiKey, access_token, client_secret, Authorization 은 지움)
// 칸 이름을 소문자·밑줄 낱말로 나눈 뒤(apiKey → api_key) 아래 이름과 맞으면 지워요.
export const SECRET_KEY_NAMES = Object.freeze([
  "api_key", "apikey", "access_key", "secret_key", "private_key", "client_secret",
  "access_token", "refresh_token", "id_token", "auth_token", "bearer_token", "session_token", "token",
  "secret", "password", "passwd", "pwd", "authorization", "cookie", "set_cookie", "bearer",
]);
const SECRET_SET = new Set(SECRET_KEY_NAMES);

export function normalizeKeyName(k = "") {
  return String(k)
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/[^A-Za-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase();
}

export function isSecretKey(k = "") {
  const n = normalizeKeyName(k);
  if (!n) return false;
  if (SECRET_SET.has(n)) return true;
  // 끝이 비밀값 이름이면 지움: github_token, dart_api_key, admin_password, x_api_key, user_cookie
  for (const s of SECRET_SET) if (n.endsWith("_" + s)) return true;
  return false;
}

export function sanitizeMeta(meta = {}) {
  const safe = {};
  for (const [k, v] of Object.entries(meta || {})) {
    if (isSecretKey(k)) continue;
    safe[k] = v;
  }
  return safe;
}

export function isMainEligible(status) {
  return status === VERIFICATION_STATUS.VERIFIED || status === VERIFICATION_STATUS.CORROBORATED;
}

// 쓰임: main(메인 사실) · support(보조 참고: 단독 보도·확인 전) · lead(격리 단서)
export function usageOf(status) {
  if (isMainEligible(status)) return "main";
  return status === VERIFICATION_STATUS.RUMOR ? "lead" : "support";
}

export function normalizeEvidenceItem(raw = {}) {
  const sourceType = (raw.sourceType || raw.source_type || "press").toLowerCase();

  let source_tier = SOURCE_TIER.TIER_2_PRESS;
  // 언론은 한 곳만 보도하면 '단독 보도', 다른 출처로 확인되면(raw.corroborated) '교차 확인'
  let verification_status = raw.corroborated
    ? VERIFICATION_STATUS.CORROBORATED
    : VERIFICATION_STATUS.SINGLE_SOURCE;

  if (
    sourceType === "dart" ||
    sourceType === "sec" ||
    sourceType === "trade" ||
    sourceType === "customs"
  ) {
    source_tier = SOURCE_TIER.TIER_1_FILING_TRADE;
    verification_status = VERIFICATION_STATUS.VERIFIED;
  } else if (sourceType === "telegram" || sourceType === "tg") {
    source_tier = SOURCE_TIER.TIER_3_TELEGRAM;
    verification_status = raw.corroborated
      ? VERIFICATION_STATUS.CORROBORATED
      : VERIFICATION_STATUS.RUMOR;
  }

  const publishedAt = raw.publishedAt || raw.published_at || null;
  const observedAt = raw.observedAt || raw.observed_at || new Date().toISOString();

  return {
    id:
      raw.id ||
      `${sourceType}:${hashText(`${raw.url || ""}|${raw.title || ""}|${publishedAt || ""}`)}`,
    source_tier,
    source_name: raw.sourceName || raw.source_name || sourceType,
    verification_status,
    published_at: publishedAt,
    observed_at: observedAt,
    entities: Array.isArray(raw.entities) ? [...new Set(raw.entities.filter(Boolean))] : [],
    claim_type: raw.claimType || raw.claim_type || "general", // filing | capex | contract | trade | price | rumor
    title: (raw.title || "").trim(),
    summary: (raw.summary || "").trim(),
    url_or_ref: raw.url || raw.url_or_ref || "",
    // 메인 사실 = 확정(VERIFIED) + 교차 확인(CORROBORATED). 단독 보도·단서는 메인 집계에서 빠져요.
    is_main_fact_eligible: isMainEligible(verification_status),
    usage: usageOf(verification_status),
    meta: sanitizeMeta(raw.meta),
  };
}

export function hashText(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16);
}
