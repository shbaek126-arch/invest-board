"""전후 견본 (이 브랜치 전용). before = main 의 ttsnorm(PR 22), after = 이 브랜치."""
import asyncio, json, pathlib, subprocess, sys, importlib.util
out = pathlib.Path("samples/out"); out.mkdir(exist_ok=True)
S = json.load(open("samples/samples.json", encoding="utf-8"))
subprocess.run("git show origin/main:collector/ttsnorm.py > /tmp/ttsnorm_old.py", shell=True, check=True)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


old, new = load("/tmp/ttsnorm_old.py", "old"), load("collector/ttsnorm.py", "new")
V = "ko-KR-SunHiNeural"


async def main():
    for name, paras in S.items():
        await old.paced(paras, out / f"{name}-before.mp3", V, para_gaps=[0.9] * len(paras))
        await new.paced(paras, out / f"{name}-after.mp3", V, para_gaps=[0.9] * len(paras))
        print(name)

asyncio.run(main())
