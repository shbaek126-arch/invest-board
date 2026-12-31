#!/usr/bin/env bash
# 머지 전 회귀 게이트 (CLAUDE.md '필수 원칙' 4번). 하나라도 실패하면 멈춰요.
#   bash tests/gate.sh
# 처음 한 번: python3 collector/datasync.py pull (자료), cd src && npm install (zod 비교 테스트)
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== 1/11 주식: watchresearch.py --check"
python3 collector/watchresearch.py --check
python3 tests/test_watchresearch.py
echo "== 2/11 가상자산 v2: Zod·단위 테스트"
if [ ! -d src/node_modules/zod ]; then echo "  (zod 없음 → cd src && npm install 을 먼저 돌려 주세요. Zod 비교 테스트는 건너뛰어져요)"; fi
node --test tests/test_crypto_board_v2.mjs
python3 tests/test_crypto_long.py
python3 tests/test_crypto_news.py
python3 tests/test_coinpool.py
echo "== 3/11 TTS 정규화 회귀"
python3 tests/test_ttsnorm.py
python3 tests/test_voice.py
echo "== 4/11 RSI·OBV 인사이트 플래그·표본 경고"
python3 tests/test_techins.py
echo "== 5/11 공시 다중 정정 경고(정정 차수·정정요구·굵은 빨간색)"
python3 tests/test_amend.py
echo "== 6/11 정정 이력 장부(append-only)·보류 표기·조회 기간 외 정정"
python3 tests/test_corrections.py
node --test tests/test_corr_view.mjs
echo "== 7/11 로그인 없는 점검 묶음(인증 정보 가림·경로 분류)"
python3 tests/test_boardcheck.py
echo "== 8/11 투자검토 카드 ↔ 최근 분기 실적"
python3 tests/test_cardcheck.py
python3 collector/cardcheck.py --check
python3 tests/test_cardswap.py
python3 tests/test_review_req.py
python3 tests/test_note_stocks.py
python3 collector/sprout.py --check
python3 tests/test_sprout.py
node --test tests/test_sprout.mjs
echo "== 9/11 판정 성적·일정·알림·이름 겹침·산업 진단·지표해석·기간별 인사이트·분석 묶음과 뉴스분야·종목별 수급 기준일·투자지표 출처 칸·사후 점검, 로그인 잠금·백업"
python3 tests/test_uscap.py
python3 tests/test_grow.py
node --test tests/test_grow.mjs
python3 tests/test_inst.py
node --test tests/test_inst.mjs
python3 tests/test_scoreboard.py
node --test tests/test_score_view.mjs
python3 tests/test_trigger.py
node --test tests/test_trigger.mjs
python3 tests/test_flows.py
python3 tests/test_invfile.py
node --test tests/test_invtrend.mjs
node --test tests/test_ivkrx.mjs
python3 tests/test_krclose.py
python3 tests/test_feeds.py
python3 tests/test_excerpt.py
node scripts/build_news.mjs --check
node --test src/news/newsSanitizer.test.ts
python3 tests/test_tgkeep.py
python3 collector/permits.py --check
python3 tests/test_permits.py
python3 tests/test_origurl.py
node --test tests/test_permits.mjs
python3 tests/test_topicnews.py
python3 tests/test_newsnoise.py
python3 collector/industry.py --check
python3 tests/test_industry.py
node --test tests/test_industry_view.mjs
python3 collector/themeflow.py --check
python3 tests/test_themeflow.py
node --test tests/test_themeflow.mjs
python3 collector/events.py --check
python3 tests/test_events.py
node --test tests/test_events.mjs
python3 collector/horizons.py --check
python3 tests/test_horizons.py
node --test tests/test_horizons.mjs
python3 collector/profiledeep.py --check
python3 tests/test_profile_deep.py
node --test tests/test_profile_deep.mjs
python3 collector/commodities.py --check
python3 tests/test_commodities.py
node --test tests/test_commodities.mjs
python3 collector/staples.py --check
python3 tests/test_staples.py
node --test tests/test_staples.mjs
python3 collector/mypattern.py --check
python3 tests/test_mypattern.py
node --test tests/test_mypattern.mjs
python3 collector/krx.py --check
python3 tests/test_krx.py
python3 collector/krxpx.py --check
python3 tests/test_krxpx.py
node --test tests/test_krx.mjs
python3 tests/test_xrp.py
python3 collector/cointrack.py --check
python3 tests/test_cointrack.py
node --test tests/test_cointrack.mjs
node --test tests/test_xrpetf.mjs
python3 tests/test_monitor.py
node --test tests/test_monitor.mjs
node --test tests/test_search.mjs
node --test tests/test_hgmap.mjs
node --test tests/test_own_big.mjs
node --test tests/test_gauge_say.mjs
python3 tests/test_indicators.py
python3 tests/test_gaugewatch.py
python3 tests/test_postclose.py
node --test tests/test_worker_auth.mjs
node --test tests/test_personal.mjs
node --test tests/test_mycoins.mjs
python3 collector/cryptolaws.py --check
python3 tests/test_cryptolaws.py
node --test tests/test_cryptolaws.mjs
node --test tests/test_watchnews.mjs
echo "== 10/11 용어사전: 형식·권유 표현·구간 기준·깨진 참조·고립 용어(경고도 실패)·묵은 결과 파일, 양방향 연결, 화면"
python3 scripts/build_glossary.py --strict --check
python3 tests/test_glossary.py
node --test tests/test_glossary.mjs
echo "== 11/11 표 정렬·맞춤·이름 줄 고정·읽는 법(정렬 표시 빠진 표, 조건마다 읽는 법, 권유 말투, 화면)"
python3 tests/test_read_guide.py
node --test tests/test_table_sort.mjs
node --test tests/test_table_align.mjs
node --test tests/test_table_sticky.mjs
node --test tests/test_prose.mjs
node --test tests/test_hang.mjs
node --test tests/test_fit.mjs
node --test tests/test_tips.mjs
node --test tests/test_goback.mjs
node --test tests/test_naverpc.mjs
node --test tests/test_refresh.mjs
node --test tests/test_about.mjs
node --test tests/test_fold_click.mjs
node --test tests/test_vinv_order.mjs
echo "게이트 통과"
