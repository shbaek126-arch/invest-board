# 인베스트 보드 — 작업 전에 꼭 읽기

## 수집 자료는 `data` 브랜치에 있어요 (2026-12-05부터)
- 저장소가 커지지 않게, 자주 바뀌는 수집 자료(docs/*.json 대부분, docs/market/, docs/audio/의 브리핑 mp3, data/ 캐시)는
  main 이 아니라 **`data` 브랜치**에 커밋 하나로 덮어써요(이전 기록 없음).
- main 에 남아 있는 같은 이름의 파일은 옛 복사본이에요. **자료를 읽거나 화면을 시험하기 전에 먼저**
  `python3 collector/datasync.py pull` 을 실행해서 최신 자료를 받아 오세요.
  (`briefing.py --dump`, `hangyeol.py` 는 Actions 밖에서 돌리면 알아서 한 번 받아 와요.)
- main 에서 사람이·예약 작업이 직접 쓰는 파일만 main 에 커밋해요:
  `docs/index.html`, `docs/advisor.json`, `docs/briefing_ai.json`, `docs/news_why.json`, `docs/coins.json`, `docs/discover_ai.json`, `docs/review_ai.json`, `docs/profile_ai.json`, `docs/checks_ai.json`(보이토스 확인 보고), `docs/watch_ai.json`(🧭 종목별 종합 점검), `docs/watch_research.json`(🔬 종목 딥리서치·교차검증), `docs/tts_lexicon.json`(음성 발음 사전), 코드(collector/, relay/, .github/).
  그 밖의 수집 자료 파일은 main 에 커밋하지 마세요.
- 수집 workflow 는 `python collector/datasync.py pull` → 수집 → `python collector/datasync.py push "메시지" 파일...` 순서로 돌아요.
- 화면은 Cloudflare 워커(relay/worker.js)가 raw.githubusercontent.com 의 data 브랜치 → main 순서로 찾아서 보여 줘요.
  수집 상태 점검은 `git fetch origin data` 뒤 `git show origin/data:docs/news.json` 처럼 data 브랜치에서 보세요.
