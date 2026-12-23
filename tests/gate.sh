#!/usr/bin/env bash
# 머지 전 회귀 게이트 (CLAUDE.md '필수 원칙' 4번). 하나라도 실패하면 멈춰요.
#   bash tests/gate.sh
# 처음 한 번: python3 collector/datasync.py pull (자료), cd src && npm install (zod 비교 테스트)
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== 1/10 주식: watchresearch.py --check"
python3 collector/watchresearch.py --check
python3 tests/test_watchresearch.py
echo "== 2/10 가상자산 v2: Zod·단위 테스트"
if [ ! -d src/node_modules/zod ]; then echo "  (zod 없음 → cd src && npm install 을 먼저 돌려 주세요. Zod 비교 테스트는 건너뛰어져요)"; fi
node --test tests/test_crypto_board_v2.mjs
python3 tests/test_crypto_long.py
python3 tests/test_crypto_news.py
echo "== 3/10 TTS 정규화 회귀"
python3 tests/test_ttsnorm.py
python3 tests/test_voice.py
echo "== 4/10 RSI·OBV 인사이트 플래그·표본 경고"
python3 tests/test_techins.py
echo "== 5/10 공시 다중 정정 경고(정정 차수·정정요구·굵은 빨간색)"
python3 tests/test_amend.py
echo "== 6/10 정정 이력 장부(append-only)·보류 표기·조회 기간 외 정정"
python3 tests/test_corrections.py
echo "== 7/10 로그인 없는 점검 묶음(인증 정보 가림·경로 분류)"
python3 tests/test_boardcheck.py
echo "== 8/10 투자검토 카드 ↔ 최근 분기 실적"
python3 tests/test_cardcheck.py
python3 collector/cardcheck.py --check
python3 tests/test_cardswap.py
echo "== 9/10 판정 성적·일정·알림·이름 겹침·종목별 수급 기준일·투자지표 출처 칸·사후 점검, 로그인 잠금·백업"
python3 tests/test_scoreboard.py
python3 tests/test_flows.py
python3 tests/test_xrp.py
python3 tests/test_indicators.py
python3 tests/test_postclose.py
node --test tests/test_worker_auth.mjs
echo "== 10/10 용어사전: 형식·권유 표현·구간 기준·깨진 참조·고립 용어(경고도 실패)·묵은 결과 파일, 양방향 연결, 화면"
python3 scripts/build_glossary.py --strict --check
python3 tests/test_glossary.py
node --test tests/test_glossary.mjs
echo "게이트 통과"
