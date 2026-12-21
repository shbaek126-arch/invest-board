## 무엇을 바꿨나


## 필수 원칙 체크 (CLAUDE.md '필수 원칙', 해당 없는 줄은 '해당 없음'이라고 적기)
**1. 데이터 무결성·출처**
- [ ] 새·바뀐 지표·서술마다 `as_of_timestamp` · `max_age_hours` · `source_tier` · `source_url` 이 있다
- [ ] 미확정·추정치는 `PENDING_SOURCE` / `resolved: false` / `ESTIMATE` 로 격리했다
- [ ] 미열람 공시·한 매체 보도를 확정 금액·판결·구조적 추세로 올리지 않았다 (`s#` 출처 체계 유지)
- [ ] `model_disagreements`(Gemini 이견)를 지우지 않았다

**2. 가상자산 v2 엔진**
- [ ] v1 이름은 `@deprecated` 별칭만, 검증 실패는 `400` + 명시적 에러
- [ ] 판정은 `primary_filing_onchain`·`aggregator_api` 만, `media_summary` 는 값·만료 건수 모두 제외
- [ ] 만료 1건 이상 → `STALE_DATA_WARNING` + `allow_weight_increase: false`(상쇄 불가), 상한+밴드 초과 → `CAP_BREACH_REBALANCE`
- [ ] 킬 크라이테리아는 근거 확정 전 `PENDING_SOURCE` · `threshold: null`
- [ ] GENIUS 기관별 상태 분리, CLARITY 는 날짜 없는 재추진 트랙
- [ ] `src/lib/cryptoBoardV2.js` 와 `relay/worker.js` CRYPTO-BOARD-V2 묶음이 같다 (워커를 바꿨으면 Cloudflare 붙여 넣기 안내)

**3. TTS**
- [ ] 화면 글은 그대로, 음성 직전에만 정규화 (`ttsnorm.py` ↔ `normalizeKoreanTTS`, `tts_lexicon.json`)
- [ ] 규칙·사전이 바뀌었으면 `TTS_NORM_VER`(lexicon version·워커 상수)를 올렸다
- [ ] 읽는 문장에 내부 상태 낱말(`PENDING_SOURCE` 등)이 없다

**4. 운영·머지 게이트**
- [ ] D-day 는 한국 시간(KST) 날짜 기준
- [ ] `bash tests/gate.sh` 통과 (watchresearch --check · 가상자산 Zod/단위 · TTS 회귀) — 결과를 아래에 붙이기

## 게이트 결과

