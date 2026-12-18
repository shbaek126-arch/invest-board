# [B] 근거 모듈 (src/lib/evidenceSchema.js + evidenceAdapters.js)

- `src/lib/evidenceSchema.js`: 근거 공통 형식. 확인 단계 `VERIFIED`·`CORROBORATED`·`SINGLE_SOURCE`(단독 보도)·`RUMOR`. **메인 사실(`is_main_fact_eligible`)은 확정·교차 확인만**이고 단독 보도·단서는 빠져요. 비밀값 걸러 내기는 칸 이름 전체(`api_key`, `access_token`, `client_secret`, `password`, `authorization`, `cookie`, `…_token` 등)로 맞춰요. `key`·`author` 같은 이름은 남겨요.
- 같은 규칙의 Python 판: `collector/evidence.py` → `docs/evidence.json` (1시간마다 news_audio.yml, data 브랜치). 두 쪽을 함께 고쳐 주세요.
- `src/lib/evidenceAdapters.js`: 지금 수집기가 만든 JSON 을 공통 형식으로 바꾸는 어댑터예요.

| 어댑터 | 읽는 자료 | 출처 등급 / 확인 단계 |
|---|---|---|
| `fromNewsItem` | news.json `items[]` (`rss:` 언론, `tg:` 텔레그램) | 언론 TIER_2·SINGLE_SOURCE / 텔레그램 TIER_3·RUMOR |
| `fromWatchDisclosure` | watch.json `items[].disc[]` (국내 DART, 미국 SEC) | TIER_1 / VERIFIED |
| `fromWatchNews` | watch.json `items[].news[]` | TIER_2·SINGLE_SOURCE |
| `fromOwnershipEvent` | ownership.json `items[].events[]` (DART 접수번호 → 링크) | TIER_1 / VERIFIED |
| `fromTradeMonth`, `fromTradeProduct` | trade.json `months[]`, `items[]` | TIER_1 / VERIFIED |
| `crossCorroborate` | 위 결과 전체 | 같은 이야기를 다른 매체(언론·공시)가 1곳 이상 더 다뤘으면 언론 단독·텔레그램 단서를 CORROBORATED 로 올림. 가드레일(2026-12-18): 반대 방향 낱말(확대/축소·체결/해지·승인/반려·흑자/적자·상향/하향 등, `CONFLICT_PAIRS`)이 부딪히면 보류, 발행 시각이 수집 시각보다 1시간 넘게 뒤면 보류·근거 제외, 발행 시각 없는 글·요약이 똑같은 옮겨 실은 글은 근거로 안 셈. 보류한 글은 `meta.corroboration_hold = {reason: conflict\|time}` |
| `buildEvidence`, `splitMainAndLeads` | 네 파일 한 번에 | 메인 사실 / 단독 보도 / 단서(격리) 나누기 |

## 실제 자료로 돌려 본 결과 (2026-12-18 data 브랜치, 0.9초)
- 근거 9,522건: 공시·무역 확정 4,605 / 언론 교차 확인 488, 단독 보도 3,686 / 텔레그램 교차 확인 66, 단서 677.
- 메인 사실(확정+교차 확인) 5,159건, 단독 보도 3,686건, 단서 677건.
- 교차 확인 예: "일본은행, 기준금리 1.5%로 인상" ← KBS·SBS·한국경제·블루밍비트.
- 같은 매체의 여러 코너('연합뉴스 경제'·'연합뉴스 국제')는 한 곳으로 세요.

## 쓰임(usage) 칸 (2026-12-18)
- 모든 근거에 `usage`: `main`(메인 사실) · `support`(보조 참고: 단독 보도·확인 전) · `lead`(격리 단서). 브리핑·화면은 support 를 '보조 참고'로만 써요.
- `collector/evidence.py` 가 `docs/evidence_view.json`(종목·이슈별 단계 건수 + 최근 원문 링크, 약 30KB)도 만들어요. 화면 🔬 딥리서치 탭 위 '📎 이 종목 근거 현황'.

## 정해야 할 점 / 주의
1. 언론 한 곳만 보도한 기사는 `SINGLE_SOURCE`, 메인 사실에서 빠져요(`splitMainAndLeads` 의 `single`).
2. 공시의 `key`(중요 공시 표시)는 뜻이 보이게 `is_major_filing` 으로 담아요.
3. 텔레그램끼리는 같은 기사를 옮겨 적는 일이 많아, 텔레그램 둘만으로는 올리지 않게 했어요(`needNonTelegram`).
4. 이 저장소에는 빌드 도구가 없어서 Worker 는 한 파일로 붙여 넣어요. 이 모듈을 Worker 에서 쓰려면 worker.js 안에 붙여 넣거나, 화면(index.html)에서 `<script type="module">` 로 쓰거나, 같은 규칙을 Python 으로 옮겨 수집 단계에서 `docs/evidence.json` 을 만드는 방법이 있어요.

## 직접 돌려 보기
```
python3 collector/datasync.py pull
node -e 'import("./src/lib/evidenceAdapters.js").then(async m=>{const fs=await import("node:fs");const r=f=>JSON.parse(fs.readFileSync("docs/"+f));const ev=m.buildEvidence({news:r("news.json"),watch:r("watch.json"),ownership:r("ownership.json"),trade:r("trade.json")});const s=m.splitMainAndLeads(ev);console.log(ev.length,s.main.length,s.single.length,s.leads.length)})'
```
