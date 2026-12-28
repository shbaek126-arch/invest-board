# 인베스트 보드 · 마켓 시황 & 인사이트

국내주식·미국주식·가상자산의 **시세, 뉴스, 분석**을 한 화면에 모아 보고, 비서 **보이토스**가 흐름을 정리해 주는 개인 투자 보드입니다. PC·태블릿·휴대폰 브라우저에서 로그인해서 열립니다.

- 시세: 국내주식·미국주식·해외지표·코인 실시간 시세와 내 관심 종목
- 뉴스: 텔레그램 채널과 언론사 뉴스를 시장별로 모아 보기 · 속보 · 관심 종목 뉴스 · 분야 고르기
- 보이토스: 비서 브리핑과 인사이트, 🔊 음성 브리핑, 확인 보고
- 분석 탭: 📐 투자지표 · 🪙 가상자산 동향 · 🏭 산업 흐름 · 🚢 수출입 동향 · 🏦 기관·수급 · 🧩 국내 테마
- 종목 탭: 🔭 종목 감시 · 💼 모의투자 · 👥 지분구조 · 🏢 회사 프로필 · 🔎 종목 발굴 · 🌱 투자검토 · 🧿 코인 추적_1종
- 자료는 GitHub Actions가 주기적으로 모으고, Cloudflare 워커(`relay/worker.js`)가 화면과 로그인을 맡습니다.

## 설정 (GitHub 웹에서 파일 열고 연필 아이콘으로 수정)
- `collector/channels.txt` : 텔레그램 뉴스 채널. `표시이름|채널아이디|분류(가상자산/국내주식/미국주식)`
  채널아이디는 채널 정보의 링크 `t.me/XXXX`의 XXXX. **공개 채널만** 됩니다.
  줄을 지우면 이미 모아 둔 그 채널의 글도 다음 수집 때 함께 지워집니다.
- `collector/feeds.txt` : 언론사 뉴스 RSS
- `collector/institutions.txt` : 🏦 세계 금융기관 동향 검색어
- `docs/coins.json` : 시세 패널의 코인과 뉴스 검색어
- `collector/screen_spec.yaml` : 🔎 종목 발굴 조건
- 관심 종목·🔭 감시 종목은 화면에서 바꾸면 **로그인한 계정**에 저장돼서 PC·휴대폰 어디서나 같게 보입니다.
- 자주 바뀌는 수집 자료는 `main`이 아니라 **`data` 브랜치**에 있습니다(자세한 내용은 `CLAUDE.md`).

## 처음 켜기
1. **Cloudflare 워커** `invest-relay` 에 `relay/worker.js` 내용을 붙여 넣고 Deploy
   - 비밀값(Settings → Variables and Secrets): `ADMIN_ID`, `ADMIN_PASSWORD`(관리자 로그인), `GH_TOKEN`(수집 작업을 깨우는 GitHub 토큰)
   - KV 연결: 이름 `USERS` (사용자·관심 종목 저장)
   - 예약(Triggers → Cron): `*/10 * * * *` — 10분마다 GitHub 수집 작업을 깨웁니다.
2. **GitHub 비밀값**(Settings → Secrets and variables → Actions): `ANTHROPIC_API_KEY`(보이토스), `DART_API_KEY`(국내 공시), `FRED_API_KEY`(미국 지표)
3. Actions 탭 → 뉴스 수집 → Run workflow 로 첫 수집
4. 몇 분 뒤 워커 주소(`https://invest-relay.<계정>.workers.dev/`)에 접속해 로그인
   (휴대폰은 홈 화면에 추가하면 앱처럼 쓰기 편함. 옛 GitHub Pages 주소는 쓰지 않습니다.)
