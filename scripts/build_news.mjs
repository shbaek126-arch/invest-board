// src/news/*.ts 에서 타입만 지워 docs/index.html 의 NEWS-SAFE 묶음에 넣어요. 화면과 테스트가 같은 코드를 쓰게 하려는 거예요.
//   node scripts/build_news.mjs          묶음을 다시 만들기
//   node scripts/build_news.mjs --check  다시 만들지 않았으면 실패 (파일은 쓰지 않음)
import { readFileSync, writeFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";

const at = (p) => new URL("../" + p, import.meta.url), PAGE = at("docs/index.html");
const EXPORTS = "cleanHeadline,sanitizeNewsItem,buildSafeBriefingScript,renderNewsRowHtml";
const code = ["src/news/newsSanitizer.ts", "src/news/renderNewsRow.ts"]
  .map((f) => stripTypeScriptTypes(readFileSync(at(f), "utf8")))
  .join("\n").replace(/^import .*$/gm, "").replace(/^export /gm, "")
  .split("\n").map((l) => l.trimEnd()).filter((l) => l && l !== ";").join("\n");
const block = `/* NEWS-SAFE-BEGIN src/news/*.ts 로 만든 묶음이에요. 여기를 고치지 말고 원본을 고친 뒤 node scripts/build_news.mjs */
const NewsSafe=(()=>{
${code}
return{${EXPORTS}}})();
/* NEWS-SAFE-END */`;
const page = readFileSync(PAGE, "utf8"), rx = /\/\* NEWS-SAFE-BEGIN[\s\S]*?NEWS-SAFE-END \*\//;
if (!rx.test(page)) throw new Error("docs/index.html 에 NEWS-SAFE 묶음 자리가 없어요");
const next = page.replace(rx, () => block);
if (process.argv.includes("--check")) {
  if (next !== page) { console.error("src/news 를 고쳤으면 node scripts/build_news.mjs 를 돌려 주세요"); process.exit(1); }
  console.log("뉴스 묶음: 원본과 같아요");
} else { writeFileSync(PAGE, next); console.log("뉴스 묶음을 다시 만들었어요"); }
