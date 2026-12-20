// 가상자산 가드레일 v2 — Zod 기준 명세 (핸드오프 원문, 2026-12-21)
// 실행 판은 src/lib/cryptoBoardV2.js(의존성 없음, 워커에 그대로 붙여 넣음)이고,
// tests/test_crypto_board_v2.mjs 가 이 파일과 실행 판이 같은 입력에 같은 결과를 내는지 비교해요.
// (돌리려면: cd src && npm install  →  node --test --experimental-strip-types tests/test_crypto_board_v2.mjs)
import { z } from "zod";

export const AssetIdSchema = z.enum(["XRP", "SOL", "XLM"]);
export const SourceTierSchema = z.enum([
  "primary_filing_onchain",
  "aggregator_api",
  "media_summary",
]);

export const MetricObservationV2Schema = z.object({
  asset: AssetIdSchema,
  layer: z.enum(["macro_flows", "legislation", "value_capture", "entity_governance"]),
  metric_key: z.string().min(1),
  value: z.number().finite(),
  unit: z.enum(["pct", "usd", "ratio", "days"]),
  as_of_timestamp: z.string().datetime(),
  max_age_hours: z.number().positive(),
  source_tier: SourceTierSchema,
  source_url: z.string().url(),
});

export const AssetValueCaptureMetricsSchema = z.object({
  asset: AssetIdSchema,
  net_supply_pressure_delta_pct: z.number().finite(),
  coupling_gap_pp: z.number().finite(),
  regulatory_coupling_risk: z.number().min(0).max(100),
});

export const GuardrailStateV2Schema = z.object({
  evaluated_at: z.string().datetime(),
  high_vol_weight_pct: z.number().min(0).max(100),
  high_vol_cap_pct: z.number().min(0).max(100),
  rebalance_band_pp: z.number().min(0).max(20).default(2),
  cash_buffer_months: z.number().min(0),
  min_cash_buffer_months: z.number().min(0).default(6),
  rates_tightening: z.boolean(),
  stale_metrics_count: z.number().int().min(0),
  assets: z.array(AssetValueCaptureMetricsSchema).min(1),
});

export type AssetId = z.infer<typeof AssetIdSchema>;
export type SourceTier = z.infer<typeof SourceTierSchema>;
export type MetricObservationV2 = z.infer<typeof MetricObservationV2Schema>;
export type GuardrailStateV2 = z.infer<typeof GuardrailStateV2Schema>;

export type SignalFlag =
  | "STALE_DATA_WARNING"
  | "REGIME_TIGHTENING"
  | "DECOUPLING_WIDENING"
  | "VALUE_CAPTURE_IMPROVING"
  | "CAP_BREACH_REBALANCE"
  | "BUFFER_LOW_WARNING";

export type BoardVerdict = "KEEP" | "VERIFY_FURTHER" | "REVIEW_CAP";

export const CACHE_POLICY: Record<
  SourceTier,
  { kv_ttl_seconds: number; d1_retention_days: number; eligible_for_verdict: boolean }
> = {
  primary_filing_onchain: { kv_ttl_seconds: 6 * 3600, d1_retention_days: 365, eligible_for_verdict: true },
  aggregator_api: { kv_ttl_seconds: 3600, d1_retention_days: 90, eligible_for_verdict: true },
  media_summary: { kv_ttl_seconds: 24 * 3600, d1_retention_days: 30, eligible_for_verdict: false },
};

export function isObservationStale(
  obs: z.infer<typeof MetricObservationV2Schema>,
  nowMs = Date.now()
): boolean {
  const ageHours = (nowMs - Date.parse(obs.as_of_timestamp)) / (1000 * 3600);
  return !Number.isFinite(ageHours) || ageHours > obs.max_age_hours;
}

export function evaluateCryptoBoardV2(rawState: unknown) {
  const state = GuardrailStateV2Schema.parse(rawState);
  const flags: SignalFlag[] = [];
  const reasons: string[] = [];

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

  const perAssetAlert: Record<AssetId, boolean> = { XRP: false, SOL: false, XLM: false };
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

  let verdict: BoardVerdict = "KEEP";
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

// ---- v1 이름: 중복 정의는 없애고 별칭만 남겨요 ----
/** @deprecated v2 로 통합됨 — MetricObservationV2Schema 를 쓰세요 */
export const MetricObservationSchema = MetricObservationV2Schema;
/** @deprecated v2 로 통합됨 — MetricObservationV2 를 쓰세요 */
export type MetricObservation = MetricObservationV2;
/** @deprecated v2 로 통합됨 — GuardrailStateV2Schema 를 쓰세요 */
export const GuardrailStateSchema = GuardrailStateV2Schema;
/** @deprecated v2 로 통합됨 — GuardrailStateV2 를 쓰세요 */
export type GuardrailState = GuardrailStateV2;
/** @deprecated v2 로 통합됨 — evaluateCryptoBoardV2 를 쓰세요 */
export const evaluateCryptoBoard = evaluateCryptoBoardV2;
