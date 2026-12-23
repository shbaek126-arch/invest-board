# 인베스트 보드 — 작업 전에 꼭 읽기

## 수집 자료는 `data` 브랜치에 있어요 (2026-12-05부터)
- 저장소가 커지지 않게, 자주 바뀌는 수집 자료(docs/*.json 대부분, docs/market/, docs/audio/의 브리핑 mp3, data/ 캐시)는
  main 이 아니라 **`data` 브랜치**에 커밋 하나로 덮어써요(이전 기록 없음).
- main 에 남아 있는 같은 이름의 파일은 옛 복사본이에요. **자료를 읽거나 화면을 시험하기 전에 먼저**
  `python3 collector/datasync.py pull` 을 실행해서 최신 자료를 받아 오세요.
  (`briefing.py --dump`, `hangyeol.py` 는 Actions 밖에서 돌리면 알아서 한 번 받아 와요.)
- main 에서 사람이·예약 작업이 직접 쓰는 파일만 main 에 커밋해요:
  `docs/index.html`, `docs/advisor.json`, `docs/briefing_ai.json`, `docs/news_why.json`, `docs/coins.json`, `docs/discover_ai.json`, `docs/review_ai.json`, `docs/profile_ai.json`, `docs/checks_ai.json`(보이토스 확인 보고), `docs/watch_ai.json`(🧭 종목별 종합 점검), `docs/watch_research.json`(🔬 종목 딥리서치·교차검증), `docs/industry_ai.json`(🩺 산업 진단), `docs/data/event_guide.json`·`event_calendar.json`·`event_ai.json`·`event_backlog.json`(🗓️ 지표해석), `docs/data/monitor_guide.json`(신용·정책·실적 세 항목의 읽는 법), `docs/tts_lexicon.json`(음성 발음 사전), 코드(collector/, relay/, .github/).
  그 밖의 수집 자료 파일은 main 에 커밋하지 마세요.
- 수집 workflow 는 `python collector/datasync.py pull` → 수집 → `python collector/datasync.py push "메시지" 파일...` 순서로 돌아요.
- 화면은 Cloudflare 워커(relay/worker.js)가 raw.githubusercontent.com 의 data 브랜치 → main 순서로 찾아서 보여 줘요.
  수집 상태 점검은 `git fetch origin data` 뒤 `git show origin/data:docs/news.json` 처럼 data 브랜치에서 보세요.

## 필수 원칙 (2026-12-21 사용자 고정 규칙 — 모든 수정·PR·핸드오프에 적용)
PR 을 올릴 때는 `.github/pull_request_template.md` 체크리스트를 채우고, 머지 전에 `bash tests/gate.sh` 를 통과시켜요.

1. **데이터 무결성·출처 (주식·가상자산 공통)**
   - 모든 지표·서술에 `as_of_timestamp`, `max_age_hours`, `source_tier`, `source_url` 필수.
   - 미확정·추정치는 `PENDING_SOURCE` / `resolved: false` / `ESTIMATE` 로 격리.
   - 미열람 공시, 한 매체 제목·보도를 확정 수취액·판결·구조적 추세로 올리지 않기(기존 `s#` 출처 체계 유지).
   - Gemini 교차검증 이견(`model_disagreements`)은 반영한 뒤에도 지우지 않고 남기기.
2. **가상자산 v2 엔진 (`src/lib/cryptoBoardV2.js` ↔ `relay/worker.js` CRYPTO-BOARD-V2 묶음, 기준 명세 `cryptoBoardV2.zod.ts`)**
   - v1 이름은 `@deprecated` 별칭만. 검증 실패는 `400` + 명시적 에러.
   - 판정에는 `primary_filing_onchain`(KV 6h / D1 365d)·`aggregator_api`(1h / 90d)만. `media_summary`(24h / 30d)는 값·만료 건수 모두 verdict 에서 뺌.
   - 만료 지표 1건 이상 → `STALE_DATA_WARNING` + `allow_weight_increase: false` (입력값으로 상쇄 불가). 상한+밴드 초과 → `CAP_BREACH_REBALANCE`.
   - 관측값은 `collector/cryptoobs.py`(crypto.yml, 3시간마다, AI·열쇠 없음)가 `docs/crypto_obs.json`(data 브랜치)에 발행사·재단 자료 → 규제기관·거래소 공지 → 현물 집계 순으로 모으고, 워커 `cbSync` 가 받아 D1 에 넣어요. 못 받은 값은 추정하지 않고 빼요. `regulatory_coupling_risk` 는 공식 기준이 정해질 때까지 `PENDING_SOURCE`(값 없음)라 코인별 판정이 나오지 않아요. 계산식을 바꾸면 화면의 식도 함께 바꿔요.
   - XRP/SOL/XLM 킬 크라이테리아는 원문 근거 확정 전 `PENDING_SOURCE`, `threshold: null`.
   - GENIUS(2027-01-18)는 기관별 상태 분리(OCC·FDIC 최종 / 연준·FinCEN 검토·제안), CLARITY 는 날짜 없는 입법 재추진 트랙.
3. **TTS 브리핑**
   - 화면 글은 그대로 두고 음성 직전에만 `collector/ttsnorm.py` / 화면 `normalizeKoreanTTS` + `docs/tts_lexicon.json` 적용. 규칙·사전이 바뀌면 `TTS_NORM_VER`(lexicon version, 워커 상수)를 올려 옛 캐시를 무효화.
   - 모든 음성은 **문장 단위로** 만들고 쉼표에서 나누지 않아요(2026-12-22 사용자 견본 비교 뒤 결정). 조각마다 앞뒤에 붙는 무음은 잘라 내고 문장 0.42~0.58초(길이에 따라)·문단 0.8초만 넣어요. 문장 안에서 엔진이 끊는 자리는 `ttsnorm.smooth` 가 쉼표 0.26초·그 밖 0.13초로 줄이고, `SK하이닉스` 처럼 약어와 붙은 이름은 띄우지 않아요(2026-12-23 사용자 요청). 빠르기는 +3%, 55자가 넘게 남은 문장만 -2%(2026-12-24). 값은 `RATE_LONG`·`PAUSE_LONG`·`EASE_LEN` 과 `ttsnorm.py` `RATE`·`PAUSE_*`·`sent_pause`, 화면 `sbPieces`, 워커 `TTS_RATE`·`azSpeak` 를 함께 맞춰요. `ttsnorm.ease`(화면 `ttsEase`)는 55자가 넘는 문장을 지난 일을 말하는 이음말(…ㅆ고, …ㅆ지만, …ㅆ는데) 자리에서 두 문장으로 나누고 `석 달`→`석달`처럼 붙여요(2026-12-24 사용자 요청). 뒤쪽이 전한 말(…다는, …대요)·까닭이면 뜻이 달라지니 나누지 않아요. CLARITY→클라리티, GENIUS→지니어스처럼 낱말로 읽는 영어는 사전에 넣어요. 영어 기사 제목은 읽지 않고 `영어 기사`라고 말해요. 엔진이 잘 읽는 약어(ETF·AI·CEO)와 소수는 한글로 바꾸지 않아요.
   - 음성 대본은 제목·괄호·콜론으로 끊지 않고 문장으로 이어요(2026-12-22 사용자 요청): 감시 신호·공시는 `collector/voice.py`(`watch.json` 의 `say`), 공시 뜻풀이는 `tts_lexicon.json` 의 `disc` 표(화면 `sbDiscInfo` 와 같은 규칙)로 '…공시가 나왔는데, …는 내용이에요'처럼 말해요. 표에 없는 공시는 내용을 지어내지 않아요. 회귀 테스트 `tests/test_voice.py`.
   - 모든 브리핑은 끝인사로 마쳐요(2026-12-22 사용자 요청): 화면 자료를 읽는 음성(종목 🔊·지분구조·회사 프로필 등)은 `여기까지 참고용 정보였고, 브리핑을 마칠게요.`, 나머지는 `오늘 브리핑은 여기까지예요.`(`ttsnorm.closing`, 화면 `speakLines`).
   - `0건`→`영건` 계열, `%p`·`bp`·부호·티커 예외 사전 유지.
   - `/api/crypto-board` 의 `briefing_lines` 도 화면 `sbAudio`→`sbPieces`(같은 정규화)로 재생하고, `PENDING_SOURCE` 같은 내부 상태 낱말이 문장에 들어가지 않게.
4. **운영·머지 게이트**
   - D-day 는 서버·화면 모두 **한국 시간(KST) 날짜** 기준 달력 일수 차이로 셈(`regulatoryEvents`, 자정 전후 오차 방지).
   - 머지 전 회귀 게이트: `python3 collector/watchresearch.py --check`(주식), `node --test tests/test_crypto_board_v2.mjs`(가상자산 Zod·단위), `python3 tests/test_ttsnorm.py`(TTS). 한 번에: `bash tests/gate.sh`.

   - 투자지표 해설(`collector/indicators_guide*.py`)은 상태와 확인할 점만 적고 '사세요·비중을 줄이세요·나눠 담으세요' 같은 지시 말투를 쓰지 않아요(2026-12-22 사용자 요청). `boardcheck.DIRECT` 가 찾고 `tests/test_boardcheck.py` 가 막아요.

5. **지표 카드 UI 기준 (RSI·OBV 판독, 2026-12-21 사용자 보완)**
   - 카드 출력에는 실전 해석 3문장(국면·위치 / 수급 질 / 확인 트리거)과 함께 **판단 스탠스**(`공시 확인 대기` / `조건 점검 구간` / `수급 약화 경계`, 상태 표현이며 매매 지시 아님. 2026-12-22 사용자 요청으로 옛 이름 `관망`·`조건부 재평가`·`이탈 경계`를 바꿈)와 **무효화 조건**(숫자 기준 1줄)을 필수 슬롯으로 둔다(`collector/techins.py` `stance_of`·`invalidation`).
   - `이벤트 드리븐`이 켜지면 차트 판정보다 공시·기사 원문 확인이 먼저(스탠스 `공시 확인 대기`), `RVOL < 1.0`이면 OBV 평균선 위라도 `약한 동행(확인 필요)`으로 낮추고, `RVOL < 0.5`는 `유동성 공백(신뢰도 낮음)`(스탠스 `조건 점검 구간`). `원문 확인 대기`와 `유동성 얇음`은 이유가 달라 꼬리표(`stance.tags`)를 따로 붙인다.
   - 추세 배지와 OBV 평균선 위치가 엇갈리면 '단기 조정 vs 중기 수급 유지' 같은 충돌 사유를 한 줄 병기.
   - 과거 70/30 통계 `n < 10`은 통계 유의성 부족(참고용) 각주로만 쓰고 판정에 쓰지 않는다.
   - 음성(`briefing_lines`)은 3문장만 읽되 스탠스·무효화 조건·원문 우선 경고는 빠뜨리지 않는다(`tests/test_techins.py`).

6. **공시 정정 경고 (2026-12-21 사용자 요청)**
   - 국내 감시 종목 공시는 `collector/amend.py` 가 같은 서류의 정정을 묶어 `disc[].am`(정정 차수 `amendment_round`, 정정요구·명령, 정정사항 전→후, 굵은 빨간색 추가 기재)과 `amend_alert` 를 붙여요. 등급(2026-12-22 사용자 요청, `grade_of`)은 셋이에요: **고위험 정정**(금감원 정정요구·명령 이력, 또는 증자·합병 같은 큰 결정 서류의 합병·분할비율 / 발행가액(전환·교환가액 포함) / 모집규모 / 일정 지연 / 핵심 투자위험 변경 / 거래 해지·철회·중단 / 서류 종류와 상관없이 납입일·투자 종료일 같은 날짜의 365일 이상 지연(금전대여·보증 기간 연장은 제외). 이 밖의 이유로 올리지 않음) / **다중 정정 주의**(납입일과 그에 따른 날짜만 365일 미만으로 바뀐 것, 그 밖에 거듭된 정정) / **다중 정정(내용 확인 전)**(본문이나 바뀐 날짜를 못 읽음, 주의로 낮추지 않음). 고위험 수는 늘 '종목 N곳(서류 M건)'으로 함께 적어요(`summary.high`·`high_docs`).
   - 정정마다 차수·정정 주체(`by`: 당국 요구/자진/미확인)·바로 앞 서류(`prev`)·본문 읽음 여부(`parsed`)를 남겨요. 각주(주1·주2)는 첫 쪽에서, 핵심투자위험은 바로 앞 서류와 줄 단위로 견줘 읽어요.
   - **전체 종목**(국내·미국·코인, 발굴·투자검토·프로필·지분구조 포함)은 `collector/amend_all.py`(amend.yml, 하루 한 번, AI 없음)가 `docs/amend.json` 에 모아요. 못 받은 종목은 빼지 않고 `보류`·`미확인`으로 세고, 코인은 `대상 아님`. 미국은 SEC `/A` 건수만 세므로 `body: 본문 미열람`·`resolved: false`.
   - 제목이 같은 공급계약 정정은 `amend.deals` 가 계약일자·상대방·계약명·금액으로 계약별로 나눠요. 하나라도 어긋나면 묶지 않고 따로 두고, 양식에 없는 계약번호는 비워 둬요.
   - 일봉 `큰 변동`의 원인은 `원인 미확인(공시·거래소 공지 대조 전)`으로만 적어요(시간외·대체거래소 추정 금지). 가상자산은 `대상 아님`이고 관측 상태는 `amend.json` 의 `crypto` 에 요약해요. 새 종목 출처가 생기면 `ownership.universe()` 에 넣어요.
   - 원문(DART '정정신고(보고)' 첫 쪽)을 못 읽은 칸은 추정하지 않고 `resolved: false` + 화면 '원문 확인 필요'. 회귀 테스트 `tests/test_amend.py`(게이트 5/7).
   - 각주 본문·핵심투자위험 알림문을 못 읽었으면 `am.unread` 로 남기고 화면·음성 모두 '원문 미확인(알림문/각주 별도 확인)'을 꼭 보여요. 음성은 `watch.json` 의 `briefing_lines`(정정된 핵심 항목 요약). 화면 목록(최근 40건)보다 앞선 정정은 `amend_out` → '조회 기간 외 정정 N건 존재(별도 확인 필요)'.

7. **정정 이력(append-only)·보류 표기 (2026-12-22 사용자 요청)**
   - 19개 분석 항목의 지난 값이 바뀌면 `collector/corrections.py`(health.yml, 1시간마다, AI 없음)가 `docs/corrections/YYYY-MM.json`(data 브랜치)에 일시·항목·사유·전/후와 출처 4칸을 한 줄씩 더해요. **앞 줄은 고치거나 지우지 않아요**(`datasync.py push` 가 거절). 새 분석 항목·자료 파일을 만들면 `PLAN` 에도 넣어요.
   - 사유를 모르면 '사유 미확인'. 2026-12-22 뒤 줄(`v: 2`)에는 `round`·`by`·`parsed`·`prev_ref`(바로 앞 서류 주소 또는 이전 값의 sha256 앞자리)가 꼭 있어요. 옛 줄에는 뒤늦게 채우지 않아요. 가상투자 수량·평단가 등 개인 값은 넣지 않아요.
   - 수집 실패를 조용히 지난 값으로 메우지 않아요: `watch.json` 의 `missing`(보류·미확인), 화면 '⏸ 이번에 못 받은 자료'. 회귀 테스트 `tests/test_corrections.py`(게이트 6/7).
   - DART 접수번호 날짜와 접수일이 다음 영업일로 어긋난 출처는 `date_check`(사유·`status: 보류`·`resolved: false`)를 적어야 `--check` 경고가 사라져요.

8. **외부 검토에 로그인 정보를 주지 않기 (2026-12-22 사용자 요청)**
   - 외부 AI(Gemini 등)나 외부 사람에게 아이디·비밀번호를 주지 않아요. 한시적 계정·비밀번호, 로그인 쿠키, 토큰, 로그인된 브라우저를 넘기는 방식도 쓰지 않아요.
   - 대신 `python3 collector/boardcheck.py --out 폴더` 로 만든 점검 묶음(전체 종목·19개 항목 상태·검사·토큰/캐시·로그인 없는 화면·음성 글·`7_검수로그`(등급 사유, 권유성 표현))을 줘요. 먼저 `datasync.py pull`, 결과는 저장소에 커밋하지 않아요.
   - 묶음의 글은 `boardcheck.mask` 가 이메일·인증 머리글·서비스 열쇠·비밀값 칸·전화번호·가상투자 값·환경 비밀값을 가리고, 남은 것이 있으면 zip 을 만들지 않아요. 그림은 로그인하지 않은 로컬 화면만 찍어요. 누가 무엇을 갖고 있는지 드러나는 말('보유' 이름표·종목 메모)은 `boardshots.js` 가 빼고, 남아 있으면 그 탭은 찍지 않아요. 규칙을 느슨하게 바꾸지 말고, 새 개인 값이 생기면 `RULES` 에 더해요.
   - 로그인해야 보이는 곳은 `ROUTES` 체크리스트로 빠진 채 적어요. 워커에 경로를 더하면 `ROUTES` 에도 넣어요(회귀 테스트 `tests/test_boardcheck.py`, 게이트 7/7). 꼭 화면이 필요하면 로컬에서 지어낸 값으로, 이름·숫자를 가려 찍어요.

9. **빈틈 메우기 묶음 (2026-12-22 사용자 요청)**
   - `cardcheck.py`: 투자검토 카드 글이 최근 분기 실적(`docs/card_fin.json`)과 어긋나는지 대조. 새 분기 보고서가 나오고 14일이 지나도록 안 고치면 `--check` 가 실패해요.
   - `agenda.py`(watch.yml) → `docs/agenda.json`: 종목·시장 일정. 공식 날짜가 없는 것은 `guess: true`·`ESTIMATE` 로 두고 화면에 '예상'을 붙여요. 종합 점검(`watch_ai.json`)의 `dates` 도 여기로 들어와요.
   - `scoreboard.py`(perf.yml, 하루 한 번) → `docs/score.json`: 발굴·투자검토·RSI·OBV 판정의 5·20·60거래일 뒤 결과. **적은 판정과 채운 결과는 고치지 않아요**(`kept`). 10건 미만은 '참고용'.
   - `alert.py`(watch.yml) → 텔레그램. Secrets `TG_TOKEN`·`TG_CHAT` 이 없으면 보내지 않아요. 공개 자료만 쓰고 보유 여부·금액은 넣지 않아요. 보낸 기록 `docs/alerts.json`.
   - 화면 '묶어서 보는 위험'의 비중은 가상투자 값으로 **화면 안에서만** 계산해요(저장·전송 금지).
   - 워커: 로그인 잠금(같은 곳 10번·같은 아이디 30번, 15분)과 하루 한 번 KV→D1 백업(14일). 백업 값(가상투자·비밀번호)은 관리자 화면에도 보여 주지 않아요. 회귀 테스트 `tests/test_worker_auth.mjs`, `tests/test_scoreboard.py`(게이트 9/9).
   - 이름이 겹치는 회사 기사는 `watch.py` 의 `NAMESAKE` 에 넣어 걸러요(340570 티앤엘 ↔ 금호티앤엘).

   - **재검색·보류·교체 (2026-12-23 사용자 요청)**: `discover.json`·`review.json` 은 시장마다 `markets.kr/us`(`ok`·`as_of_timestamp`·`held`)를 따로 적어요. 한쪽을 못 받으면 지난 결과와 **지난 날짜**를 그대로 둬요. 공시를 못 읽은 회사는 통과·후보가 아니라 `hold`(보류)예요. 드나든 종목과 이유는 `changes`, 견주는 명단은 `base`(보류·자료 없음은 빠짐으로 세지 않음). 덜 끝나면 `health.py` 가 두 시간마다, 한 주 네 번까지 다시 돌려요(`screener/track.py`).
   - 미국 종목 목록은 나스닥이 먼저이고, 응답이 없으면 네이버 해외주식(`us.naver_list`)이에요. 예비 목록에 없는 업종·상장 시기는 SEC 자료(`us.fill`)로 채우고, 못 채운 회사는 `blank`(보류)예요. 쓴 목록은 `markets.us.list`·`backup` 과 화면에 적어요.
   - 관찰 카드 자동 교체는 `collector/cardswap.py` 규칙(최근 1년 안의 풀리지 않은 위험 공시, 불성실공시 지정은 제외 → 위험 신호 확인 → 두 주 연속 조건 미달 → 8주 동안 확인된 조건 없음)으로만 해요. 들어올 회사는 공시와 최근 분기 실적까지 확인된 곳만(누적 매출 증가, 최근 분기 매출 −30%까지). 한 주 3곳까지, `pin`(사용자가 고르거나 되살린 카드)은 빼지 않고, 기록은 `review_ai.json` 의 `swaps`. 카드를 손으로 `past` 에 옮기지 않아요. 회귀 테스트 `tests/test_cardswap.py`(게이트 8/10).

10. **종목별 수급의 기준일 (2026-12-22 사용자 요청)**
   - 네이버의 기관 종목별 순매수는 그날 저녁 20시 30~40분대(KST)에야 바뀌고, 그 전에는 앞 거래일 값이 와요. `flows.py` 는 순위 목록마다 `asof`·`late`·`est`·`status` 를 남겨요. `late` 이거나 기준일을 모르는 '오늘' 목록은 `PENDING_SOURCE` 이고, 브리핑 묶음에는 종목을 넘기지 않아요. 회귀 테스트 `tests/test_flows.py`.

11. **투자지표 출처 칸·사후 점검 (2026-12-22 사용자 요청)**
   - 투자지표 카드의 출처 네 칸은 `indicators.py` 의 `SOURCE` 표에서 붙어요. 새 지표는 `SPECS` 와 `SOURCE` 에 함께 넣어요(회귀 테스트 `tests/test_indicators.py`). 값이 없는 카드는 `PENDING_SOURCE`, 예비 출처로 받으면 그 주소로 바뀌어요.
   - 정기 사후 점검은 `boardcheck.py --out 묶음 --no-screens` 뒤 `python3 collector/postclose.py --bundle 묶음 --out 결과`. D1 은 로그인해야 보여서 늘 '미확인'으로 남겨요. 결과는 커밋하지 않아요.

   - **분야 뉴스 (2026-12-23 사용자 요청)**: 반도체·2차전지·전고체 배터리·수소는 `collector/topicnews.py`(collect.yml, 1시간에 한 번)가 분야 이름으로 직접 검색해 `docs/topic_news.json`(data 브랜치)에 7일 보관해요. 분야 낱말은 화면 `TOPICS` 와 `news_brief.py` `TOPICS` 를 똑같이 맞추고, 언론사는 `OUTLETS` 에 있는 곳만 담아요. 요약은 담지 않고 분야마다 상한(`cap`)을 둬요. 업계 전문 매체는 `collector/topic_press.txt`(16개 분야, 한 줄에 사이트 4개까지, 8시간마다)에서 받고, 산업 분석용 90일 목록은 `docs/industry_news.json`(data 브랜치, 화면은 안 읽음)이에요. 기사 건수를 산업 성장의 근거로 쓰지 않아요. 회귀 테스트 `tests/test_topicnews.py`.

12. **경제용어 사전 (2026-12-23 사용자 요청)**
   - 보드 용어만이 아니라 경제용어 전반을 모으는 곳이에요. 원본은 `data/glossary_parts/*.json`(영역별, 분류 이름은 파일의 `categories` 에만 적음)이고, 고친 뒤 `python3 scripts/build_glossary.py --strict` 로 `data/glossary.json`·`docs/data/glossary.json` 을 함께 만들어 main 에 커밋해요. 만들어진 두 파일은 손으로 고치지 않아요. 게이트(`--check`)는 파일을 쓰지 않고, 원본만 고치고 다시 만들지 않았으면 실패해요. 두 용어가 서로를 적은 관계가 어긋나도(동행 ↔ 후행 등) 실패해요.
   - 숫자 구간(`regime_bands`)에는 `basis_note`(기준 시기·전제·변동 가능성, 공백 빼고 10자 이상)가 꼭 있고, 파급·연결은 조건부로 써요. 매매 추천·목표가·비중 조언은 넣지 않아요.
   - 역방향 연결은 `network_edges`·`related` 로만 계산해요. `inline_refs`(본문 링크)는 누르기 보조용이에요.
   - 화면에서 용어를 누르면 페이지를 옮기지 않고(`location.href`·`?term=` 금지) `history.pushState` 스택의 옆 창으로 열어 읽던 자리를 지켜요. 닫기·뒤로는 `canGo` 로 돌아갈 곳이 사전 화면인지 확인하고, 아니면 그 자리에서 닫아요. 회귀 테스트 `tests/test_glossary.py`·`tests/test_glossary.mjs`(게이트 10/10).
   - 높낮이를 말하는 용어에는 `baseline`(화면 '기준' 줄, 2026-12-23 사용자 요청)이 꼭 있어요. 정해진 숫자가 있으면 그 숫자를, 없으면 '정해진 숫자는 없습니다'와 무엇에 견주는지(업종 평균·지난 5년·지난해 같은 달)를 적어요. `flow_signal` 은 '값이 낮아지면'으로 끝내지 말고 얼마에서 얼마로 바뀌면 무슨 뜻인지, 반대쪽은 어떤지까지 적어요.
   - 용어마다 카드에 바로 보이는 `examples`(1~3개, 2026-12-23 사용자 요청)가 꼭 있어요: `case`(실제 숫자나 상황) · `level`('낮은 편'·'높은 편' 같은 꼬리표, 14자까지) · `read`(읽는 법). 높고 낮음은 견주는 기준(업종 평균·평소 값 등)을 함께 적고, 해석 구간이 둘 이상이면 낮은 예와 높은 예를 모두 적어요. 숫자는 가상의 값이고, 세율 숫자와 권유는 넣지 않아요.

13. **표 정렬과 읽는 법 (2026-12-23 사용자 요청)**
   - 머리글이 있는 표는 `class` 에 `srt`(머리글을 누르면 정렬) 또는 `nst`(날짜 기록·연도별 실적처럼 정렬할 뜻이 없음)를 꼭 달아요. 칸 글자만으로 값을 알 수 없으면 `td` 에 `data-v`, 원화·달러가 섞이면 `srtWon` 을 써요. 자료 없음은 늘 맨 아래, 일부만 보여 주는 표는 `data-part`(보이는 줄 안에서만 정렬했다는 안내).
   - 정렬 단추·표의 칸·발굴 조건을 새로 만들면 `docs/data/read_guide.json`(main 에 직접 커밋)에 읽는 법도 함께 넣어요: 무엇인지 / 높은·낮은 순의 뜻 / 참고하는 법 / 조심할 점. 상태와 확인할 점만 적고 사고팔라는 말투는 쓰지 않아요. 용어사전과 뜻이 어긋나지 않게 해요. 회귀 테스트 `tests/test_read_guide.py`·`tests/test_table_sort.mjs`(게이트 11/11).
   - **맞춤 통일 (2026-12-23 사용자 요청)**: 모든 표에서 글은 왼쪽, 배지·단추·작은 그래프·순위는 가운데, 숫자는 오른쪽이고, 칸 제목은 아래 값과 같은 쪽이에요. 화면의 `alTable` 이 칸의 값을 보고 모든 표에 똑같이 붙이므로(`al-l`·`al-c`·`al-r`) 표마다 `text-align` 을 따로 적지 않아요. 값이 아직 없는 숫자 칸은 `class="r"`, 자동 판단이 맞지 않는 칸은 `th` 에 `data-al="l|c|r"` 을 써요. 회귀 테스트 `tests/test_table_align.mjs`(게이트 11/11).

14. **산업 진단 (2026-12-23 사용자 요청)**
   - 산업 흐름 탭의 첫 화면이에요. 산업마다 커지는지 멈췄는지(`확대`·`확대 둔화`·`정체`·`위축`·`엇갈림`·`상용화 전`)와 그 까닭을 `docs/industry_ai.json`(main 에 직접 커밋)에 적어요. 기사 건수나 주가로 판정하지 않고, 업계 전문지와 공식 자료의 본문을 열어 읽어요.
   - 까닭은 여섯 가지(비용·가격 / 법과 정책 / 인프라 / 수요 / 기업·경쟁 / 기술·양산)를 빠짐없이 따져요. 확인하지 못한 까닭은 `미확인`으로 두고 `gaps` 에 적어요. 판정과 `주된 까닭`은 서로 다른 매체 두 곳 이상이 뒷받침할 때만 써요. 출처마다 다른 숫자는 `conflicts` 에 함께 남겨요.
   - 지난 판정(`history`)은 고치거나 지우지 않고 덧붙이기만 해요.
   - 예약 작업이 매주 수요일·토요일 03:17(KST)에 오래된 산업부터 두 곳씩 다시 조사해요: `python3 collector/industry.py --dump 파일 --n 2` → 조사 → `--check`. 10일 넘게 묵으면 `health.py` 가 알려요. 산업을 더할 때는 `items` 에 같은 모양으로 넣고, 이름은 `topicnews.py` 의 분야 이름과 맞춰요. 산업이 늘면 예약 작업의 `--n` 이나 횟수도 함께 늘려요. 회귀 테스트 `tests/test_industry.py`(게이트 9/11).

15. **지표해석·이벤트 일정 (2026-12-23 사용자 요청)**
   - 국내·해외 발표 일정과 읽는 법을 모은 탭이에요. 발표마다 확인 순서 / 결과별 뜻 / 단기 흔들림·장기 하락·경제위기 구분 / 대응 전 점검 순서 / 헷갈리기 쉬운 점을 빠짐없이 적어요(`docs/data/event_guide.json`, main 에 직접 커밋). 확인 순서(`look`, 사건은 `first`)에는 항목마다 '이런 결과면 이렇게 돼요'(`look_if`·`first_if` 의 `when`·`then`)를 둘 이상 붙이고, 조건부로 써요(2026-12-23 사용자 요청). '대응'은 점검할 것만 적고 사고팔라는 말투는 쓰지 않아요.
   - 날짜는 `collector/events.py` 의 `SCHED` 한 곳에만 적고 `--build` 로 `event_calendar.json` 을 다시 만들어요(손으로 고치지 않음). 보드의 '다가오는 일정'(`agenda.py`)도 여기서 읽어요. 공식 일정표가 없는 날짜는 예상일(`guess`·`resolved: false`)로 두고, 한국 시간 변환은 코드가 해요.
   - 국면 판정은 주가·변동성 / 일자리·수출 / 돈줄·신용 세 층의 점검표(`RULES`, AI 없음)로만 정해요. 자료가 절반 넘게 비면 `판독 보류`. 장단기 금리 역전은 `앞날 신호`로 따로 두고 판정에 넣지 않으며, 엔화는 주가·변동성 층이에요(2026-12-23). 기준 숫자를 바꾸면 화면의 설명도 함께 바꿔요. 결과는 `docs/events.json`(data 브랜치, indicators.yml).
   - 일정표 검증(2026-12-23 사용자 요청): `--verify` 가 요일·셋째 금요일·휴장일·겹침·빠진 주와 분기·GDP 와 PCE 짝·소관 기관 주소(`OWNER`)를 봐요. 틀린 것(`error`)은 게이트를 막고, 원문으로 확정하지 못한 것은 `needs_review`·`review`(화면 '확인 필요')로 남겨요. 기관이 그해 일정을 아직 내지 않은 것은 `review_status: unannounced`('일정 미고시(확인 필요)')로 나눠요. 휴일이라 규칙대로 앞당긴 날은 `tags: rule_based_holiday_shift`, 같은 시각에 나오는 지표는 `BUNDLE`(읽는 법은 `event_guide.json` 의 `bundles`)이에요. mods.go.kr 은 국가데이터처(옛 통계청)의 주소예요. 새 해 일정을 넣으면 `US_MKT`·`US_OFF`·`COVER` 도 함께 고쳐요.
   - 국면 이름 옆에는 늘 범위 한계(`SCOPE`)를 보여요. 보조 표시는 상태를 바꾸지 않아요: 낙폭 심화(`depth`, 경고선의 1.5배)와 고점 뒤 경과 기간, `이상치·기저효과 점검`(`flags`, 1년 전보다 ±50%), 읽는 법 메모(`memo`). 금리 역전은 10년-2년과 10년-3개월(FRED `T10Y3M`)을 나란히(`pair`) 보이고, 못 받은 쪽만 '미확인'으로 둬요.
   - 풀이마다 원문 확인 배지(`공식 확인`·`부분 미확인`·`미검증`)가 붙어요. 발표 기관 원문을 열지 않았으면 언론이 여럿이어도 `미검증`이고, 나중에 원문을 열면 풀이는 그대로 두고 `source_checks` 뒤에 더한 다음 `--stamp` 를 돌려요. 큰 흐름은 `사실`·`해석`·`조건`으로 나누고 해석에는 확인 못 한 것(`limit`)을 적어요.
   - 자료를 아직 잇지 못한 지표는 `event_guide.json` 의 `planned`(값 없음, `PENDING_SOURCE`)에 둬요. 원문으로 확인하지 못한 것과 뒤로 미룬 일은 `docs/data/event_backlog.json` 에만 적고(2026-12-23 사용자 요청, 추가 역검증 요청서는 만들지 않음), 끝나면 지우지 않고 '확인 끝'으로 바꿔요.
   - 발표 결과 풀이(`event_ai.json` 의 `readings`)는 뒤에만 더해요. 본문을 연 출처만 쓰고, 한 번의 발표로 '추세 변화 신호'라고 하지 않아요: `python3 collector/events.py --dump 파일` → 조사 → `--check`. 이유(`why`, 금색)·시장 반응(`market`, 청록)·함께 볼 점(`extra`)은 칸을 나눠 적고, 이유를 못 찾았으면 지어내지 않아요(2026-12-23 사용자 요청). 나누기 전 풀이는 `readings` 를 그대로 두고 `views` 에 나눠 담아요. 회귀 테스트 `tests/test_events.py`·`tests/test_events.mjs`(게이트 9/11).
   - **지표로 보는 인사이트 (2026-12-23 사용자 요청)**: 지표해석 탭 안의 둘째 칸이에요. 발표 하나가 아니라 주간·월간·분기·6개월·1년 동안 쌓인 방향을 `collector/horizons.py`(indicators.yml, AI 없음)가 `docs/horizons.json`(data 브랜치)에 적어요. 기간의 처음 값이 없거나 오래된 값은 채우지 않고 `missing_or_pending_count` 로 세요.
   - 층의 지표가 최소 수(`LAYER`)에 못 미치거나, 발표 결과 풀이가 그 기간을 다 덮지 못하거나, 국내 신용·고용처럼 아직 잇지 못한 줄에는 '누적 표본 부족(보류 N건 포함)'을 꼭 붙여요. 변화로 보는 폭(`ITEMS`·`HZ`)은 보드가 정한 선이에요. 처음보다 올랐어도 고점에서 20% 넘게 밀렸으면 '나아짐'으로 세지 않아요.
   - 주마다 한 줄씩 쌓는 판독(`log`)은 고치거나 지우지 않아요. 읽는 법은 페이지를 옮기지 않고 그 자리에서 열고, 닫으면 읽던 자리로 돌아가요. `planned` 의 국내 지표를 이으면 `ITEMS` 에 넣고 `PLAN` 에서 빼요. 회귀 테스트 `tests/test_horizons.py`·`tests/test_horizons.mjs`(게이트 9/11).

16. **분석 묶음·준비 중 항목·뉴스분야 (2026-12-23 사용자 요청)**
   - 분석 항목은 화면 `AGRP` 의 네 묶음(거시·해석 / 산업·수급 / 종목·기업·검증 / 디지털자산)로 묶어요. 새 분석 항목은 `CATS`·`AGRP`·`ANA`·`corrections.py` `CATS`(와 `PLAN`)에 함께 넣어요. 화면은 [시세 | 왼쪽 세로 메뉴(`#side`) | 본문] 세 칸이에요(2026-12-23 사용자 선택 B안). 본문 위쪽에 버튼 줄을 다시 쌓지 않아요. 시세 칸은 접고 펼 수 있고(`mkoff` 로 기억, 창이 1500px 아래면 처음에 접힘, 접어도 132px 은 남겨 펼치기 단추와 종목 등락률을 보임), 칸 사이 경계(`.spl`)를 끌어 폭을 바꿔요(`colw` 로 기억, 본문은 480px 아래로 안 줄고 두 번 누르거나 `#wreset` 으로 처음 폭). 시세 표의 거래대금은 칸이 530px 아래면 등락률 아래 줄(`.volin`)에, 넓으면 따로 한 칸으로 늘 보여요. 1100px 아래와 휴대폰은 메뉴를 한 줄(`#mbar`)로 접어 둬요.
   - `가상투자(모의투자)`는 디지털자산이 아니라 종목·기업·검증 쪽이에요. "실제 코인·종목 매매가 아닌 가설 검증·모의투자 연습 도구"라는 설명(`VP_WHAT`)을 빼지 않고, 화면 열쇠 `vinv` 와 저장 열쇠 `vpf` 는 바꾸지 않아요.
   - 신용·유동성 모니터(`liq`), 정책·규제·관세 레이더(`policy`), 실적·가이던스 캘린더(`earn`)는 모두 [사실 요약 / 전이·리스크 조건 / 다음 확인 포인트]예요. 글과 자료 연결 상태는 `docs/data/monitor_guide.json`(main 에 직접 커밋)에 두고 숫자는 적지 않아요. 아직 잇지 않은 자료는 `state: planned`·`PENDING_SOURCE`(화면 '준비 중', 최종 갱신 시각 미확인)로 두고, 이으면 `linked` 로 바꿔요. 관세율은 공식 고시를 잇기 전에는 숫자를 적지 않아요.
   - 뉴스분야 묶음은 화면 `TGROUPS` 다섯 개(분석 화면에서도 왼쪽 메뉴에 있음)이고, 사용자가 고른 분야는 `내 분야` 줄에 따로 있어요(계정 저장은 내 분야만). 작은 분야가 없는 두 묶음의 낱말은 `news_brief.py` `GROUPS` 와 똑같이 맞춰요. 숫자를 세는 기준 안내(`cntNote`)와 0건 표시를 없애지 않아요. 회귀 테스트 `tests/test_monitor.py`·`tests/test_monitor.mjs`(게이트 9/11).

17. **검색창 (2026-12-23 사용자 요청)**
   - 검색은 조용히 아무 일도 없는 것처럼 보이면 안 돼요. 결과를 보이거나, 없으면 어디에서 찾았고 왜 없는지 적어요. 머리글 검색은 뉴스에서 찾고, 분석 화면에서 치면 뉴스 목록(투자+일반 모두)으로 옮긴 뒤 '← 검색 전 화면' 단추를 남겨요.
   - 종목·테마 이름은 `qn` 으로 띄어쓰기와 대소문자를 가리지 않고 찾고, 뉴스는 띄어 쓴 낱말이 모두 든 기사를 찾아요(`qHit`). 다시 그리는 화면 안의 검색창은 `QBOX` 에 넣어 치던 글자를 지켜요. 새 검색창은 `tests/test_search.mjs`(게이트 9/11)에도 넣어요.
   - 검색 결과 위 '관련 항목' 줄(`qRelHtml`)에는 이름·별칭·분야 낱말이 검색어와 맞는 산업 진단·테마·감시 종목·시세·분석 화면·용어만 넣어요. 검색 전에 보던 화면은 관련 항목이 아니라서 이름 없이 '← 검색 전 화면'으로 따로 둬요. 새 분석 화면을 만들면 `QCAT` 에 낱말을 더해요.
