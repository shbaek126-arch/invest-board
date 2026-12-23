const CHOSUNG = [
  "ㄱ","ㄲ","ㄴ","ㄷ","ㄸ","ㄹ","ㅁ","ㅂ","ㅃ","ㅅ","ㅆ","ㅇ","ㅈ","ㅉ","ㅊ","ㅋ","ㅌ","ㅍ","ㅎ"
];

function toChosung(str = "") {
  let out = "";
  for (const ch of str) {
    const code = ch.charCodeAt(0);
    if (code >= 0xac00 && code <= 0xd7a3) {
      out += CHOSUNG[Math.floor((code - 0xac00) / 588)];
    } else {
      out += ch.toLowerCase();
    }
  }
  return out;
}

function normalize(str = "") {
  return String(str).toLowerCase().replace(/\s+/g, " ").trim();
}

// 이름·별칭이 검색어와 맞는 용어를 먼저: 0 똑같음, 1 앞부분이 같음, 2 이름에 들어 있음, 3 설명에만 있음
function rank(item, q) {
  const tight = (s) => normalize(s).replace(/ /g, "");
  q = tight(q);
  const names = [item.term, ...item.term.split(/[\s()·/,]+/), ...(item.aliases || [])].map(tight).filter(Boolean);
  if (names.includes(q)) return 0;
  if (names.some((n) => n.startsWith(q))) return 1;
  return names.some((n) => n.includes(q)) ? 2 : 3;
}

export class GlossaryEngine {
  constructor(terms = []) {
    this.items = terms.map((item) => {
      const searchBlob = normalize([
        item.term,
        ...(item.aliases || []),
        item.category,
        item.summary,
        item.how_to_read,
        item.flow_signal,
        item.caveat,
      ].join(" "));
      return {
        ...item,
        _blob: searchBlob,
        _chosung: toChosung(`${item.term} ${(item.aliases || []).join(" ")}`),
      };
    });
  }

  search({ query = "", category = "전체" } = {}) {
    const q = normalize(query);
    const tokens = q ? q.split(" ") : [];

    const found = this.items.filter((item) => {
      if (category && category !== "전체" && item.category !== category) {
        return false;
      }
      if (!tokens.length) return true;

      return tokens.every((tok) => {
        const choTok = toChosung(tok);
        const isPureChosung = /^[ㄱ-ㅎ]+$/.test(tok);
        if (isPureChosung) {
          return item._chosung.includes(choTok);
        }
        // 완성된 낱말('금리')은 글자 그대로만, 자모가 섞인 말('금ㄹ')만 초성으로도 찾아요 ('금리'가 '거래'에 걸리지 않게)
        return item._blob.includes(tok) || (/[ㄱ-ㅎ]/.test(tok) && item._chosung.includes(choTok));
      });
    });
    if (!q) return found;
    return found.map((item) => [rank(item, q), item]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
  }
}
