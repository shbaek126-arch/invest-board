#!/usr/bin/env bash
# 머지 전 회귀 게이트 (CLAUDE.md '필수 원칙' 4번). 하나라도 실패하면 멈춰요.
#   bash tests/gate.sh
# 처음 한 번: python3 collector/datasync.py pull (자료), cd src && npm install (zod 비교 테스트)
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== 1/5 주식: watchresearch.py --check"
python3 collector/watchresearch.py --check
echo "== 2/5 가상자산 v2: Zod·단위 테스트"
if [ ! -d src/node_modules/zod ]; then echo "  (zod 없음 → cd src && npm install 을 먼저 돌려 주세요. Zod 비교 테스트는 건너뛰어져요)"; fi
node --test tests/test_crypto_board_v2.mjs
echo "== 3/5 TTS 정규화 회귀"
python3 tests/test_ttsnorm.py
echo "== 4/5 RSI·OBV 인사이트 플래그·표본 경고"
python3 tests/test_techins.py
echo "== 5/5 공시 다중 정정 경고(정정 차수·정정요구·굵은 빨간색)"
python3 tests/test_amend.py
echo "게이트 통과"
