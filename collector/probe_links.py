"""임시: 공급계약 공시 본문 읽는 길 시험 (나중에 지움)"""
import re, sys, io, zipfile
sys.path.insert(0, "collector")
from ownership import dart_req, od, DKEY, clean
print("key", bool(DKEY))
for rcp in ["20261203800226", "20261109800366", "20251222900254"]:
    print("=====", rcp)
    try:
        raw = od("document.xml", rcept_no=rcp)
        print("od", raw[:4], len(raw))
        if raw[:2] == b"PK":
            z = zipfile.ZipFile(io.BytesIO(raw)); n = z.namelist(); print(n)
            x = z.read(n[0]).decode("utf-8", "ignore"); print(clean(x)[:1500])
        else:
            print(raw[:300])
    except Exception as e:
        print("od fail", e)
    try:
        t = dart_req("GET", f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp}").text
        for m in re.finditer(r"viewDoc\([^)]*\)", t):
            print("viewDoc", m.group(0))
        print("node?", bool(re.search(r"node1\['dcmNo'\]", t)), len(t))
        m = re.search(r"viewDoc\('(\d+)',\s*'(\d+)',\s*([^,]*),\s*([^,]*),\s*([^,]*),\s*'([^']*)'", t)
        if m:
            u = f"https://dart.fss.or.kr/report/viewer.do?rcpNo={m.group(1)}&dcmNo={m.group(2)}&eleId=0&offset=0&length=0&dtd={m.group(6)}"
            h = dart_req("GET", u).text
            print("viewer", m.group(6), len(h), clean(h)[:1500])
            h2 = dart_req("GET", u.replace("dtd=" + m.group(6), "dtd=dart4.xsd")).text
            print("viewer dart4", len(h2), clean(h2)[:300])
    except Exception as e:
        print("web fail", e)
