# 🔎 새 종목 발굴 스크리닝

`SPEC.md`(종목 발굴 마스터 스펙 v2.0)를 그대로 실행하는 파이썬 코드예요.
결과는 보드의 **분석 화면 → 🔎 종목 발굴** 탭에 나와요.

## 실행
```
python collector/datasync.py pull          # 최신 자료 받기
python collector/discover.py               # 한국·미국 전체 (30~60분)
python collector/discover.py --market kr --limit 50   # 시험: 한국 시가총액 상위 50곳
python collector/discover.py --ai-dump /tmp/ai.json   # 4단계 채점이 필요한 회사 글 모으기
```
GitHub Actions `새 종목 발굴`(.github/workflows/discover.yml)이 매주 일요일 새벽 3시 17분(한국 시간)에 돌아요. 한쪽 시장을 못 받았거나 공시를 못 읽은 회사가 있으면 보이토스 점검(health.py)이 두 시간마다, 한 주에 네 번까지 다시 돌려요.
Actions 화면에서 `Run workflow` 로 바로 돌릴 수도 있어요.

## 조건 바꾸기·추가하기
- 숫자 기준: `collector/screen_spec.yaml` 숫자만 바꾸면 다음 실행부터 적용돼요.
- 새 조건: `screen_spec.yaml` 에 숫자를 넣고 `rules.py` 의 `Checker` 에 `self.add(단계, "이름", "설명", 통과여부, 값, 기준)` 한 줄을 넣어요.
  `hard=False` 로 넣으면 탈락이 아니라 '점검·우대' 표시만 해요.

## 구조 (스펙의 단계 순서)
| 파일 | 하는 일 |
|---|---|
| `kr.py` | 한국: 네이버 증권(종목·시가총액·시세), FnGuide(연결·별도 재무제표, ROIC·유동·당좌·이자보상·회전율), DART(공시 이력, 사업보고서 글). `DART_API_KEY` 가 있으면 OpenDART 로 5년 감사의견 |
| `us.py` | 미국: 나스닥 종목 검색(시가총액·업종·상장 연도), SEC EDGAR XBRL(10-K 재무), SEC submissions(8-K 4.01·4.02·5.01·3.01, NT 10-K, 정정, 이전 이름), 10-K 글 |
| `rules.py` | 1단계(지뢰 제거) · 2단계(재무 질) · 3단계(시장별 숫자) · 5단계(PER·PBR 5년 밴드, PEG, EV/EBITDA 업종 비교, 외국인 지분율, 공매도) 검사 |
| `insight.py` | 숫자 인사이트(AI 없이) + 4단계 정성 평가(19개 항목 100점 채점·근거 문장, Claude) |
| `../discover.py` | 전체 순서, 단계별 통과 수(Funnel Report), `docs/discover.json` 저장 |

자료를 받는 비용 때문에 실제 순서는 **시가총액 → 3단계 → 2단계 → 1단계(재무) → 1단계(공시) → 거래대금·상장 기간·주주 환원 → 5단계**예요.
결과는 스펙 순서(1 → 2·3 → 4·5)로 거른 것과 같아요.

## 라이브러리 선택
스펙이 예로 든 FinanceDataReader·pykrx(한국거래소 정보데이터시스템)와 yfinance(야후)는 GitHub Actions 서버에서 로그인 요구·접속 차단이 잦아서,
같은 자료를 주는 네이버 증권·FnGuide·DART·SEC EDGAR·나스닥을 직접 읽어요. OpenDartReader 가 쓰는 OpenDART 는 `DART_API_KEY` 가 있을 때 써요.

## 자동으로 확인하기 어려운 조건
- 특수관계인 내부거래 비중, 경영진 범죄(미국), 임직원 리뷰, 특허 분쟁: 4단계 정성 평가에서 사업보고서·알려진 사실로 채점하고 '확인 필요'를 표시해요.
- 감사의견(한국, 키 없을 때): '감사의견 거절·한정·부적정·계속기업·내부회계 비적정' 공시 제목으로 확인해요.
- 한국 공매도 잔고: 한국거래소 자료가 로그인 뒤에만 열려서 아직 넣지 못했어요.

## 4단계 정성 평가
- `ANTHROPIC_API_KEY` 가 있으면 실행 중에 바로 채점해요(모델은 `screen_spec.yaml` 의 qualitative.model).
- 없으면 매주 예약 작업이 `--ai-dump` 로 글을 모아 같은 형식으로 `docs/discover_ai.json`(main 에 커밋)을 채워요.
