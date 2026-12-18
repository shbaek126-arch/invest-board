"""견본 음성 만들기(임시): samples.json 의 {이름: [[조각, 뒤 쉼], ...]} 을 선희 음성 mp3 로. 워커 /api/tts 와 같은 방식(조각마다 읽고 쉼을 넣어 잇기)."""
import asyncio, json, subprocess, sys
from pathlib import Path
import edge_tts

D = Path(__file__).parent
VOICE = "ko-KR-SunHiNeural"


def rate(t):  # relay/worker.js ttsRate 와 같은 규칙
    n = len(t.replace(" ", ""))
    return f"{max(round(6 - max(0, n - 18) * 0.35), 6 - 10):+d}%"


async def one(name, pieces):
    tmp = D / f"_{name}"
    tmp.mkdir(exist_ok=True)
    lst = []
    for i, (t, gap) in enumerate(pieces):
        f = tmp / f"{i}.mp3"
        for k in range(3):
            try:
                await edge_tts.Communicate(t, VOICE, rate=rate(t)).save(str(f))
                break
            except Exception as e:
                print("retry", e); await asyncio.sleep(2)
        lst.append(f"file '{f.resolve()}'\n")
        if gap:
            g = tmp / f"g{i}.mp3"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", str(gap), "-i", "anullsrc=r=24000:cl=mono", "-b:a", "48k", str(g)], check=True)
            lst.append(f"file '{g.resolve()}'\n")
    (tmp / "l.txt").write_text("".join(lst))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(tmp / "l.txt"), "-ar", "24000", "-ac", "1", "-b:a", "64k", str(D / f"{name}.mp3")], check=True)
    subprocess.run(["rm", "-rf", str(tmp)])


async def main():
    S = json.loads((D / "samples.json").read_text())
    for k, v in S.items():
        await one(k, v)
        print("done", k)

asyncio.run(main())
