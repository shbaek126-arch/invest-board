"""종목 개별 브리핑용 선희 음성 '입장권' 미리 만들기 -> docs/tts_token.json

화면의 🔊 종목 브리핑은 Cloudflare 워커(relay/worker.js /api/tts)가 누르는 순간 선희 음성을 만들어요.
마이크로소프트 음성 서버는 5분마다 바뀌는 입장권(Sec-MS-GEC)을 요구하는데, 만드는 방법이 가끔 바뀌어요.
그래서 계산은 늘 최신 edge-tts(파이썬)에 맡기고, 앞으로 48시간치 입장권을 미리 계산해 data 브랜치에 올려 둡니다.
워커는 이 파일에서 지금 시각의 입장권만 꺼내 씁니다. (news_audio.yml 이 1시간마다 실행)

  python collector/ttstoken.py
"""
import json
import time
from pathlib import Path

from edge_tts import constants as C
from edge_tts import drm

OUT = Path(__file__).resolve().parent.parent / "docs" / "tts_token.json"
HOURS = 48


def main():
    gen = getattr(drm, "generate_sec_ms_gec_v2", None)
    now = time.time()
    start = int(now - now % 300)
    slots = {}
    for k in range(HOURS * 12):
        t = start + k * 300
        if gen:
            tok = gen(t)
        else:  # 예전 방식(edge-tts 7.2 이전)
            drm.DRM.clock_skew_seconds = t - time.time()
            tok = drm.DRM.generate_sec_ms_gec()
        slots[str(t)] = tok
    out = {
        "updated": int(now),
        "client_token": C.TRUSTED_CLIENT_TOKEN,
        "base": C.BASE_URL,
        "gec_version": C.SEC_MS_GEC_VERSION,
        "headers": {k: v for k, v in C.WSS_HEADERS.items() if k not in ("Sec-WebSocket-Version",)},
        "slots": slots,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("입장권", len(slots), "개 저장")


if __name__ == "__main__":
    main()
