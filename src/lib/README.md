# [B] 근거 모듈 (src/lib/evidenceSchema.js + evidenceAdapters.js)

- `src/lib/evidenceSchema.js`: 보내 주신 코드에 **`SINGLE_SOURCE`(단독 보도)** 단계를 더했어요(2026-12-18 결정). 언론 기사는 처음엔 단독 보도이고, 다른 출처로 확인되면 교차 확인이 돼요. `hashText` 도 export 했어요.
- `src/lib/evidenceAdapters.js`: 지금 수집기가 만든 JSON 을 공통 형식으로 바꾸는 어댑터예요.

| 어댑터 | 읽는 자료 | 출처 등급 / 확인 단계 |
|---|---|---|
| `fromNewsItem` | news.json `items[]` (`rss:` 언론, `tg:` 텔레그램) | 언론 TIER_2·SINGLE_SOURCE / 텔레그램 TIER_3·RUMOR |
| `fromWatchDisclosure` | watch.json `items[].disc[]` (국내 DART, 미국 SEC) | TIER_1 / VERIFIED |
| `fromWatchNews` | watch.json `items[].news[]` | TIER_2·SINGLE_SOURCE |
| `fromOwnershipEvent` | ownership.json `items[].events[]` (DART 접수번호 → 링크) | TIER_1 / VERIFIED |
| `fromTradeMonth`, `fromTradeProduct` | trade.json `months[]`, `items[]` | TIER_1 / VERIFIED |
| `crossCorroborate` | 위 결과 전체 | 같은 이야기를 다른 매체(언론·공시)가 1곳 이상 더 다뤘으면 언론 단독·텔레그램 단서를 CORROBORATED 로 올림 |
| `buildEvidence`, `splitMainAndLeads` | 네 파일 한 번에 | 메인 사실 / 단독 보도 / 단서(격리) 나누기 |

## 실제 자료로 돌려 본 결과 (2026-12-18 data 브랜치, 0.9초)
- 근거 9,522건: 공시·무역 확정 4,605 / 언론 교차 확인 488, 단독 보도 3,686 / 텔레그램 교차 확인 66, 단서 677.
- 메인 사실(확정+교차 확인) 5,159건, 단독 보도 3,686건, 단서 677건.
- 교차 확인 예: "일본은행, 기준금리 1.5%로 인상" ← KBS·SBS·한국경제·블루밍비트.
- 같은 매체의 여러 코너('연합뉴스 경제'·'연합뉴스 국제')는 한 곳으로 세요.

## 정해야 할 점 / 주의
1. (반영함) 언론 한 곳만 보도한 기사는 `SINGLE_SOURCE` 예요. `is_main_fact_eligible` 은 true 로 두었지만, `splitMainAndLeads` 는 따로 `single` 칸으로 나눠서 "출처 한 곳"이라고 표시해 쓰게 했어요.
2. `sanitizeMeta` 규칙의 `key` 때문에 공시의 `key`(중요 공시 표시) 칸 이름이 지워져요. 어댑터에서는 `is_major_filing` 으로 바꿔 담았어요. `author` 같은 이름도 `auth` 에 걸려요.
3. 텔레그램끼리는 같은 기사를 옮겨 적는 일이 많아, 텔레그램 둘만으로는 올리지 않게 했어요(`needNonTelegram`).
4. 이 저장소에는 빌드 도구가 없어서 Worker 는 한 파일로 붙여 넣어요. 이 모듈을 Worker 에서 쓰려면 worker.js 안에 붙여 넣거나, 화면(index.html)에서 `<script type="module">` 로 쓰거나, 같은 규칙을 Python 으로 옮겨 수집 단계에서 `docs/evidence.json` 을 만드는 방법이 있어요.

## 직접 돌려 보기
```
python3 collector/datasync.py pull
node -e 'import("./src/lib/evidenceAdapters.js").then(async m=>{const fs=await import("node:fs");const r=f=>JSON.parse(fs.readFileSync("docs/"+f));const ev=m.buildEvidence({news:r("news.json"),watch:r("watch.json"),ownership:r("ownership.json"),trade:r("trade.json")});const s=m.splitMainAndLeads(ev);console.log(ev.length,s.main.length,s.single.length,s.leads.length)})'
```
