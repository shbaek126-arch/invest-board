"""목소리 비교 견본 만들기 (한 번만 쓰는 도구). /tmp/samples 에 mp3 를 만든다."""
import asyncio
import os
import re
import subprocess
import traceback

import edge_tts

OUT = "/tmp/samples"
os.makedirs(OUT, exist_ok=True)
TEXT = ("보이토스예요. 오늘 오전 노트를 쓰고 몇 시간 만에 시장이 크게 바뀌어서 저녁 노트로 다시 정리할게요. "
        "코스피가 오전에는 3퍼센트 오르다가 오후에 5퍼센트 급락했어요. 7일 연속 오르던 흐름이 여기서 끊겼어요. "
        "좋은 소식도 있어요. 다 같이 오르던 흐름이 끝나면서 처음으로 옥석이 갈렸어요. "
        "앞으로 며칠은 두 가지를 같이 봐요. 외국인이 다시 사러 오는지, 그리고 오늘 버틴 테마가 계속 상위를 지키는지예요.")


async def edge(name, voice, rate="+0%", pitch="+0Hz", split=False):
    try:
        if not split:
            await edge_tts.Communicate(TEXT, voice, rate=rate, pitch=pitch).save(f"{OUT}/{name}.mp3")
        else:  # 문장마다 따로 읽고 사이에 짧은 쉼을 넣는다
            parts = [p for p in re.split(r"(?<=[.?!])\s+", TEXT) if p]
            files = []
            for i, p in enumerate(parts):
                f = f"/tmp/part{i}.mp3"
                await edge_tts.Communicate(p, voice, rate=rate, pitch=pitch).save(f)
                files.append(f)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", "0.35",
                            "-i", "anullsrc=r=24000:cl=mono", "/tmp/gap.mp3"], check=True)
            with open("/tmp/list.txt", "w") as fh:
                fh.write("".join(f"file '{f}'\nfile '/tmp/gap.mp3'\n" for f in files))
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "/tmp/list.txt",
                            "-ar", "24000", "-ac", "1", "-b:a", "64k", f"{OUT}/{name}.mp3"], check=True)
        print("OK", name)
    except Exception:
        print("FAIL", name)
        traceback.print_exc()


async def main():
    await edge("1-sunhi-now", "ko-KR-SunHiNeural")
    await edge("2-sunhi-calm", "ko-KR-SunHiNeural", rate="-6%", pitch="-2Hz", split=True)
    await edge("3-hyunsu-male", "ko-KR-HyunsuMultilingualNeural")
    for v in ["en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural",
              "fr-FR-VivienneMultilingualNeural", "de-DE-SeraphinaMultilingualNeural"]:
        await edge("4-" + v.split("-")[2].replace("MultilingualNeural", "").lower(), v)


asyncio.run(main())
