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

const SECRET_KEY_PATTERN = /(key|token|secret|password|auth|cookie|bearer)/i;

export function sanitizeMeta(meta = {}) {
  const safe = {};
  for (const [k, v] of Object.entries(meta || {})) {
    if (SECRET_KEY_PATTERN.test(k)) continue;
    safe[k] = v;
  }
  return safe;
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
    is_main_fact_eligible: verification_status !== VERIFICATION_STATUS.RUMOR,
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
