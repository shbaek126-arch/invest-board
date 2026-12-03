# invest-board · 투자 뉴스 보드

텔레그램 뉴스 채널과 코인 시세를 **엑셀 형식 화면** 하나로 보는 웹페이지입니다. PC·태블릿·휴대폰 브라우저에서 모두 열립니다.

- 왼쪽: 관심 종목 시세 (업비트 원화, 업비트에 없는 코인은 CoinGecko 달러) · 5초마다 갱신
- 오른쪽: 뉴스 표 (시장 / 시각 / 헤드라인 / 요약) · 분류: 전체·국내주식·미국주식·가상자산·관심 종목
- 코인 행을 누르면 그 코인 뉴스만, 위 검색창으로 검색
- 뉴스는 GitHub Actions가 10분마다 공개 텔레그램 채널을 읽어 `docs/news.json`에 저장

## 설정 (GitHub 웹에서 파일 열고 연필 아이콘으로 수정)
- `collector/channels.txt` : 텔레그램 채널. `표시이름|채널아이디|분류(가상자산/국내주식/미국주식)`
  채널아이디는 채널 정보의 링크 `t.me/XXXX`의 XXXX. **공개 채널만** 됩니다.
- `docs/coins.json` : 시세 패널·관심 탭의 코인과 뉴스 검색어
- `collector/feeds.txt` : 추가 뉴스 사이트 RSS (선택)
- 화면에서 `종목 추가`로 넣은 코인은 그 브라우저에만 저장됩니다.

## 처음 켜기
1. Settings → Pages → Source: `Deploy from a branch`, Branch: `main` / `/docs` → Save
2. Actions 탭 → 뉴스 수집 → Run workflow
3. 몇 분 뒤 `https://<아이디>.github.io/invest-board/` 접속 (휴대폰은 홈 화면에 추가하면 앱처럼 쓰기 편함)
