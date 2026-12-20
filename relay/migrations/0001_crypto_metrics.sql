-- 가상자산 가드레일 v2 지표 저장소 (Cloudflare D1, 2026-12-21)
-- 핸드오프 DDL 에 max_age_hours 한 칸을 더했어요: 저장한 지표를 다시 읽을 때도 만료 판정(isObservationStale)을 하려면 필요해요.
-- 보관 기간은 워커가 지표를 넣을 때 source_tier 별로 지워요(primary_filing_onchain 365일 · aggregator_api 90일 · media_summary 30일).
CREATE TABLE IF NOT EXISTS crypto_metrics (
  asset TEXT NOT NULL,
  layer TEXT NOT NULL,
  metric_key TEXT NOT NULL,
  source_tier TEXT NOT NULL,
  as_of_timestamp TEXT NOT NULL,
  value REAL NOT NULL,
  unit TEXT NOT NULL,
  source_url TEXT NOT NULL,
  max_age_hours REAL NOT NULL,
  PRIMARY KEY (asset, metric_key, source_tier, as_of_timestamp)
);
CREATE INDEX IF NOT EXISTS idx_crypto_metrics_lookup ON crypto_metrics (asset, metric_key, as_of_timestamp DESC);
