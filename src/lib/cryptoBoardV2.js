// 가상자산(XRP·SOL·XLM) 리서치·가드레일 엔진 v2 — 단일 소스 (2026-12-21)
//
// - 기준 명세: src/lib/cryptoBoardV2.zod.ts (Zod 스키마·판정 함수 원문). 이 파일은 같은 규칙을 의존성 없이 옮긴 판이에요.
//   워커(relay/worker.js)는 빌드 도구 없이 손으로 붙여 넣기 때문에 zod 를 import 할 수 없어서예요.
// - 아래 CRYPTO-BOARD-V2-BEGIN … END 사이는 relay/worker.js 에 글자 그대로 들어가 있어요.
//   한쪽을 고치면 다른 쪽도 똑같이 고치고 `node --test tests/test_crypto_board_v2.mjs` 로 확인해요(두 판 비교 테스트 포함).
// - 원칙: 매수·매도 추천·목표가 금지, 시세 추정 금지, 모든 지표는 as_of_timestamp + max_age_hours + source_tier + source_url 필수.
//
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

// ---- v1 이름 (중복 제거, 호환용 별칭만) ----
/** @deprecated v2 로 통합됨 — parseMetricObservationV2 / MetricObservationV2Schema 를 쓰세요 */
export const parseMetricObservation = parseMetricObservationV2;
/** @deprecated v2 로 통합됨 — parseGuardrailStateV2 / GuardrailStateV2Schema 를 쓰세요 */
export const parseGuardrailState = parseGuardrailStateV2;
/** @deprecated v2 로 통합됨 — evaluateCryptoBoardV2 를 쓰세요 */
export const evaluateCryptoBoard = evaluateCryptoBoardV2;

export {
  CB_ASSETS, CB_TIERS, CB_LAYERS, CB_UNITS, CACHE_POLICY, CryptoBoardValidationError,
  parseMetricObservationV2, parseGuardrailStateV2, isObservationStale, evaluateCryptoBoardV2,
  summarizeObservations, CB_REGIME_KEYS, cbValidateRegime, KILL_CRITERIA_CATEGORIES, killCriteriaStatus, REGULATORY_EVENTS, regulatoryEvents, cbKstDate, CB_DDAY_TZ,
  CAUSAL_CHAIN, buildCryptoBoardResponse, cryptoBoardBriefingLines,
};
