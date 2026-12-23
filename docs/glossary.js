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

// 이름·별칭이 검색어와 맞는 용어를 먼저: 0 똑같음, 1 앞부분이 같음, 2 이름에 들어 있음, 3 뜻풀이에 있음, 4 구간·파급·연결 설명에만 있음
function rank(item, q) {
  const tokens = q.split(" ");
  const tight = (s) => normalize(s).replace(/ /g, "");
  q = tight(q);
  const names = [item.term, ...item.term.split(/[\s()·/,]+/), ...(item.aliases || [])].map(tight).filter(Boolean);
  if (names.includes(q)) return 0;
  if (names.some((n) => n.startsWith(q))) return 1;
  if (names.some((n) => n.includes(q)) || (tokens.length > 1 && tokens.every((t) => names.some((n) => n.includes(t))))) return 2;
  return tokens.every((t) => item._core.includes(t)) ? 3 : 4;
}

// 새 칸(해석 구간·파급·교차 확인·연결·함께 볼 자료·태그)의 글을 검색에 넣어요
function deepText(item) {
  const list = (k) => (Array.isArray(item[k]) ? item[k] : []);
  return [
    item.usage_context,
    ...list("regime_bands").flatMap((b) => [b.label, b.range_text, b.basis_note, b.typical_reading]),
    ...list("transmission").flatMap((t) => [t.trigger, ...(t.impacts || []).flatMap((i) => [i.target, i.direction, i.mechanism])]),
    ...list("cross_checks").flatMap((c) => [c.with_indicator, c.aligned_meaning, c.diverging_meaning]),
    ...list("network_edges").flatMap((e) => [e.target_term, e._name, e.relation, e.note]),
    ...list("co_watch").flatMap((w) => [w.name, w.why, w.query]),
    ...list("tags"),
  ];
}

// 상대 쪽에서 본 관계. 'A 가 B 보다 선행'이면 B 에서 볼 때 A 는 먼저 움직이는 쪽이라 B 는 후행이에요
const FLIP = { "선행": "후행", "후행": "선행" };

export class GlossaryEngine {
  constructor(terms = []) {
    const nameOf = new Map(terms.map((t) => [t.id, t.term]));
    this.items = terms.map((item) => {
      const core = [item.term, ...(item.aliases || []), item.category, item.summary, item.how_to_read, item.flow_signal, item.caveat];
      const edges = (item.network_edges || []).map((e) => ({ ...e, _name: nameOf.get(e.target_id) || "" }));
      return {
        ...item,
        _core: normalize(core.join(" ")),
        _blob: normalize([...core, ...deepText({ ...item, network_edges: edges })].join(" ")),
        _chosung: toChosung(`${item.term} ${(item.aliases || []).join(" ")}`),
      };
    });
    this.byId = new Map(this.items.map((t) => [t.id, t]));

    // 역방향 표: network_edges 와 related 로만 만들어요. 본문 링크(inline_refs)는 누르기 보조용이라 넣지 않아요.
    this._reverse = new Map(this.items.map((t) => [t.id, []]));
    for (const t of this.items) {
      for (const link of this._forward(t)) this._reverse.get(link.id).push({ ...link, id: t.id, term: t.term, relation: FLIP[link.relation] || link.relation });
    }
  }

  get(id) {
    return this.byId.get(id) || null;
  }

  _forward(item) {
    const known = (id) => id !== item.id && this.byId.has(id);
    const edges = (item.network_edges || []).filter((e) => known(e.target_id))
      .map((e) => ({ id: e.target_id, term: this.byId.get(e.target_id).term, via: "network_edges", relation: e.relation, note: e.note }));
    const related = (item.related || []).filter(known)
      .map((id) => ({ id, term: this.byId.get(id).term, via: "related", relation: null, note: "" }));
    return [...edges, ...related];
  }

  // 이어진 지표·용어. forward = 이 용어가 가리키는 곳, reverse = 이 용어를 가리키는 곳(둘 다 network_edges·related 기준).
  // relation 은 언제나 '이 용어' 쪽에서 본 관계예요.
  connections(id) {
    const item = this.byId.get(id);
    if (!item) return { forward: [], reverse: [] };
    return { forward: this._forward(item), reverse: this._reverse.get(id).slice() };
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
