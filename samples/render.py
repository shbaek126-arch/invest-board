"""속도 전후 견본 (이 브랜치 전용). before=지금(구간 통째로), after=문장마다(paced). 문장별 속도도 잰다."""
import asyncio, json, pathlib, subprocess, sys
sys.path.insert(0, "collector")
import ttsnorm
from ttsnorm import speak, paced, pieces  # noqa: E402
import edge_tts  # noqa: E402
V = "ko-KR-SunHiNeural"
out = pathlib.Path("samples/out"); out.mkdir(exist_ok=True)
S = json.load(open("samples/samples.json", encoding="utf-8"))


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True).stdout or 0)


async def main():
    rep = []
    for name, paras in S.items():
        parts = []
        for i, t in enumerate(paras):
            q = out / f"_{name}{i}.mp3"
            await edge_tts.Communicate(speak(t), V, rate="+6%").save(str(q))
            parts.append(q)
        g = out / "_g.mp3"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", "0.6", "-i", "anullsrc=r=24000:cl=mono", str(g)], check=True)
        (out / "_l.txt").write_text("".join(f"file '{q.name}'\nfile '{g.name}'\n" for q in parts))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(out / "_l.txt"),
                        "-ar", "24000", "-ac", "1", "-b:a", "64k", str(out / f"{name}-before.mp3")], check=True)
        for q in parts + [g, out / "_l.txt"]:
            q.unlink()
        await paced(paras, out / f"{name}-after.mp3", V, para_gaps=[0.9] * len(paras))
        for t, _ in pieces(speak(" ".join(paras)))[:40]:
            q = out / "_m.mp3"
            n0 = len(t.replace(" ", "")); r = f"{max(round(6 - max(0, n0 - 18) * 0.35), -4):+d}%"
            await edge_tts.Communicate(t, V, rate=r).save(str(q))
            n = len(t.replace(" ", ""))
            rep.append(f"{name}\t{n / max(dur(q), .1):.2f}\t{t[:40]}")
            q.unlink()
        rep.append(f"{name}\tbefore {dur(out / f'{name}-before.mp3'):.1f}s after {dur(out / f'{name}-after.mp3'):.1f}s")
    (out / "report.txt").write_text("\n".join(rep))

asyncio.run(main())

