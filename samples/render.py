"""전후 비교 음성 견본 만들기 (이 브랜치 전용, main 에 합치지 않음)."""
import asyncio, json, pathlib, subprocess, sys
sys.path.insert(0, "collector")
import news_brief as nb  # noqa: E402
from ttsnorm import speak  # noqa: E402
import edge_tts  # noqa: E402

out = pathlib.Path("/tmp/samples"); out.mkdir(exist_ok=True)
S = json.load(open("samples/samples.json", encoding="utf-8"))


async def main():
    sem = asyncio.Semaphore(4)
    for name, v in S.items():
        p = out / f"{name}.mp3"
        if v["mode"] == "gap":
            await nb.tts_lines(v["lines"], p, sem)
        else:
            # 'one' = 지금처럼 한 번에, 'now' = 지금 브리핑처럼 구간마다 읽고 0.6초 쉼
            if v["mode"] == "one" and not name.startswith("3-"):
                await edge_tts.Communicate(speak(nb.speakable(" ".join(v["lines"]))), nb.VOICE, rate="+6%").save(str(p))
            else:
                parts = []
                for i, t in enumerate(v["lines"]):
                    q = out / f"_{name}{i}.mp3"
                    await edge_tts.Communicate(speak(t), nb.VOICE, rate="+6%").save(str(q))
                    parts.append(q)
                g = out / "_gap.mp3"; nb._silence(g, 0.6)
                lst = out / "_l.txt"
                lst.write_text("".join(f"file '{q}'\nfile '{g}'\n" for q in parts))
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                                "-ar", "24000", "-ac", "1", "-b:a", "64k", str(p)], check=True)
                for q in parts + [g, lst]:
                    q.unlink()
        print(name, p.stat().st_size)

asyncio.run(main())

