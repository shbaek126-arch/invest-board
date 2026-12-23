# 경제용어 사전 확인 메모

화면에 나오지 않는 관리용 메모예요. 용어를 고칠 때 먼저 읽고, 확인이 끝난 줄은 날짜와 원문 주소를 적고 체크해요.

## 결과 파일의 구조 (2026-12-23, PR 209 합친 뒤)
`docs/data/glossary.json` 은 `wc -l` 로 437줄이에요.

| 줄 | 내용 |
|---|---|
| 1~62 | 판 번호·원칙·만든 시각·원본 파일 목록·분류 목록·용어 수(`count`), `"terms": [` 여는 줄 |
| 63~435 | 용어 373개(한 줄에 하나) |
| 436~437 | 닫는 괄호 두 줄 |

줄 수는 용어나 분류를 더하면 달라져요. 자료가 온전한지는 줄 수가 아니라 `python3 scripts/build_glossary.py --strict --check` 와 `count` 로 확인해요.

## 연결 대상(id)을 함께 쓰는 곳
- `overhang`(오버행)은 주식과 가상자산이 함께 쓰는 id 예요. `exchange-reserve` 의 '매도 가능 물량'이 여기로 이어지는 것은 의도한 연결이라, 따로 id 를 만들지 않았어요. 뜻풀이에 가상자산에서의 쓰임을 적어 두었어요.
- `transmission` 의 `target` 은 문장에 맞춘 표시 이름이라 용어 이름과 다를 수 있어요. 연결은 `target_id` 로만 해요. 사전에 없는 대상은 `target_id` 를 비워 둬요.

## 원문 확인 보류 목록
틀렸다는 뜻이 아니라, 원문을 열어 확인하지 못했다는 뜻이에요. 확인하기 전에는 숫자를 바꾸지 않아요.

### 관행으로 쓰는 숫자
- [ ] `mvrv`: 과열 참고 3.5
- [ ] `funding-rate`: 8시간마다 0.01%(연 11%가량)
- [ ] `vix`: 20은 1990년 이후 긴 평균에 가까운 값, 30 경계
- [ ] `credit-spread`: 미국 하이일드 4·5·8%포인트
- [ ] `fear-greed`: CNN 과 Alternative.me 의 정확한 구간 경계
- [ ] `jeonse`: 전세가율 80%
- [ ] `jobless-claims`: 4주 평균 30만 건
- [ ] `debt-ratio` 100·200%, `current-ratio` 100·200%, `interest-coverage` 3배

### 제도와 정의
- [ ] `circuit-breaker`: 장 끝나기 40분 전 조건의 코스피용 원문(코스닥용은 확인함)
- [ ] `sidecar`: '장 시작 5분 뒤부터'
- [ ] `deposit-insurance`: 우체국 예금을 보호하는 제도
- [ ] `fiscal-balance`: 관리재정수지의 공식 정의
- [ ] `dollar-index` 기준 시점, `external-debt` 100% 규칙, `pce` 2012년 목표
- [ ] `emerging-markets`: FTSE 의 한국 분류
- [ ] `genius-act`: 연준·FinCEN 의 지금 단계
- [ ] `periodic-report`: 미국 반기보고 선택안(2026년 5월 제안)이 확정됐는지
- [ ] `settlement`: 한국의 결제일 단축(T+1) 일정

### 세금 (세율 숫자는 적지 않았고, 설명을 최신 법령과 대조하지 못함)
- [ ] `stock-tax`
- [ ] `inheritance-tax`
- [ ] `property-tax`
- [ ] `corporate-tax`
- [ ] `income-vat-tax`
- [ ] `pension-isa`

이미 원문을 확인한 용어는 각 용어의 `source_note` 에 주소가 있어요.
