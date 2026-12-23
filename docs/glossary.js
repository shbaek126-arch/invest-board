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

    return this.items.filter((item) => {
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
  }
}
