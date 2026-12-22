// 화면(docs/index.html)의 normalizeKoreanTTS 를 떼어 내 tests/tts_cases.json 을 돌려 결과를 JSON 으로 찍어요.
// python3 tests/test_ttsnorm.py 가 불러 써요. 혼자 돌릴 때: node tests/ttsnorm_js_check.js
const fs = require("fs"), path = require("path");
const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "docs/index.html"), "utf8");
const m = html.match(/\/\* TTSNORM-BEGIN[\s\S]*?\/\* TTSNORM-END \*\//);
if (!m) { console.error("TTSNORM 표시를 index.html 에서 못 찾음"); process.exit(2); }
const lex = JSON.parse(fs.readFileSync(path.join(root, "docs/tts_lexicon.json"), "utf8"));
const cases = JSON.parse(fs.readFileSync(path.join(root, "tests/tts_cases.json"), "utf8")).cases;
const sp = html.match(/\/\* SBPIECES-BEGIN[\s\S]*?\/\* SBPIECES-END \*\//);
if (!sp) { console.error("SBPIECES 표시를 index.html 에서 못 찾음"); process.exit(2); }
const run = new Function("lex", "cases", m[0] + "\n" + sp[0] + "\nttsLexSet(lex);return {ver:TTS_NORM_VER,out:cases.map(c=>normalizeKoreanTTS(c.in)),pieces:cases.map(c=>sbPieces([c.in,c.in]))};");
process.stdout.write(JSON.stringify(run(lex, cases)));
