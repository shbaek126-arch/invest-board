"""음성 문장 잇기 회귀 테스트 (2026-12-22 사용자 요청: 신저가·OBV·반대매매·'이런 소식이 있어요').
python3 tests/test_voice.py"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import factbase  # noqa: E402
import news_brief  # noqa: E402
import now_brief  # noqa: E402
import ownership  # noqa: E402
import voice  # noqa: E402

bad = 0


def check(name, ok, info=""):
    global bad
    print(("✓ " if ok else "✗ ") + name + ("" if ok else f"  ({info})"))
    bad += not ok


it = {"name": "XRP (리플)", "chg": {"1d": -1.4, "20d": -19.8}, "trend": {"label": "하락 추세"}, "bal": {"d7": [29, 25]},
      "signals": [[-1, "1년 중 가장 낮은 가격 근처예요(신저가 부근)."],
                  [-1, "OBV: 최근 20일 가격은 +4.1% 올랐는데 거래량 흐름은 빠져나가는 쪽이에요(엇갈림). 오름세 힘이 약할 수 있어요."],
                  [-1, "12/21 공시: 주요사항보고서(전환사채권발행결정)"], [-1, "12/04 급락 -13.5%. 아래 '급등·급락 이유'를 확인해 보세요."]]}
w = voice.watch_say(it)
check("신저가는 흐름과 한 문장", w["flow"] == "가격 흐름은 하락 추세이고, 지금은 최근 1년 중 가장 낮은 신저가 부근까지 내려와 있어요.", w["flow"])
check("음성 문장에 괄호·콜론 없음", not re.search(r"[():]", w["para"] + "".join(s for _, s in w["sig"])), w)
check("OBV 는 무엇인지와 함께 문장으로", any("거래량 흐름을 보여 주는 OBV는 오히려 빠져나가는 쪽이에요" in s and "4.1% 올랐지만" in s for _, s in w["sig"]), w["sig"])
check("급락 신호는 날짜·숫자 유지", ["move", "12월 4일에는 하루에 13.5% 급락했어요."] in w["sig"], w["sig"])
check("공시는 어떤 내용인지까지", any("전환사채 발행 결정 공시가 나왔는데, 나중에 주식으로 바꿀 수 있는" in s for _, s in w["sig"]), w["sig"])
check("모르는 공시는 내용을 지어내지 않음", voice.disc_say("처음 보는 서류(자율공시)", "12월 1일에는") == "12월 1일에는 처음 보는 서류 공시가 나왔어요.")
check("정정 공시는 정정이라고 말함", "고친 정정 공시" in voice.disc_say("[기재정정] 증권신고서(합병)", "12월 1일에는"))

n = ownership.notes_kr({"pledge": 1})
check("반대매매 위험은 조심하라는 문장으로", len(n) == 1 and n[0].endswith("반대매매 위험이 있으니 조심해야 해요."), n)

now = now_brief.datetime.now(now_brief.KST).strftime("%Y-%m-%d")
p2 = now_brief.part2({"items": [{"name": "가나", "chg": {"1d": 0.5}, "disc": [{"d": now, "t": "주요사항보고서(전환사채권발행결정)"}]}]})
check("'이런 소식이 있어요'로 끊지 않음", "이런 소식이 있어요" not in p2 and "가나에서는 전환사채 발행 결정 공시가 새로 나왔는데, 나중에" in p2, p2)
t = news_brief.tell("반도체 수출 최대", 0, "", "지난달 수출이 크게 늘었다.")
check("기사 제목과 내용을 이어 말함", t == "반도체 수출 최대라는 소식인데, 지난달 수출이 크게 늘었어요.", t)

for raw, want in (("(서울=연합뉴스) 이태수 기자 = 걸그룹 뉴진스의 민지가 연기 활동을 펼친다. 끝.", "걸그룹 뉴진스의 민지가 연기 활동을 펼친대요."),
                  ("- 비트마인이 여러 기관과 함께 연합을 출범했다고 밝혔다. 끝.", "비트마인이 여러 기관과 함께 연합을 출범했다고 밝혔어요.")):
    got = news_brief.talk(news_brief.first_sentence(raw, "제목"))
    check("기사 머리·목록 기호는 읽지 않음", got == want, got)

for raw, n in (("트럼프 대통령이 아직 서명할지 말하지 않았어요.", 1), ("서명할지 밝히지 않았어요.", 1), ("서명할지 아직 말하지 못했어요.", 1),
               ("서명 여부를 아직 밝히지 않았어요.", 0), ("값이 왜 오르지 말하지 않았어요.", 0), ("같은지 확인하지 못했어요.", 0)):
    check(f"귀로 들으면 헷갈리는 '…할지 말하지' 찾기: {raw}", len(factbase.hard_to_hear(raw)) == n, factbase.hard_to_hear(raw))

# 화면(sbDiscSay)과 서버(disc_say)가 같은 공시를 같은 문장으로
T = ["주요사항보고서(전환사채권발행결정)", "단일판매ㆍ공급계약체결", "[기재정정] 증권신고서(합병)", "처음 보는 서류(자율공시)",
     "투자판단관련주요경영사항 (ALTB4 라이선스 계약 파트너사 MSD로부터 판매 마일스톤 수령 예정)", "임원ㆍ주요주주특정증권등소유상황보고서", "8-K 수시 보고: 실적 발표", "분기보고서 (2026.09)"]
js = r"""const fs=require("fs");const h=fs.readFileSync(process.argv[1],"utf8");const a=h.indexOf("let SB_DI=null"),b=h.indexOf("function sbDiscLines(");
const hasB=h.match(/const hasB=.*?;\n/s)[0];const lex=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
process.stdout.write(JSON.stringify(new Function("TTSLEX","T",hasB+h.slice(a,b)+"\nreturn T.map(t=>sbDiscSay(t,'12월 1일에는',''))")(lex,JSON.parse(process.argv[3]))))"""
try:
    r = subprocess.run(["node", "-e", js, str(ROOT / "docs/index.html"), str(ROOT / "docs/tts_lexicon.json"), json.dumps(T)], capture_output=True, text=True, check=True)
    for t, x in zip(T, json.loads(r.stdout)):
        check(f"화면 = 서버: {t[:24]}", x == voice.disc_say(t, "12월 1일에는"), (x, voice.disc_say(t, "12월 1일에는")))
except FileNotFoundError:
    print("(node 없음 → 화면 비교는 건너뜀)")
print("모두 통과" if not bad else f"{bad}개 실패")
sys.exit(bool(bad))
