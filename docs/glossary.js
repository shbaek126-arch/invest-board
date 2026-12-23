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

const tight = (s) => normalize(s).replace(/ /g, "");

// 검색어와 가까운 용어를 먼저:
// 0 대표 이름과 똑같음(괄호 앞 이름·link_names), 1 별칭과 똑같음, 2 이름 속 한 낱말과 똑같음,
// 3 앞부분이 같음, 4 이름에 들어 있음, 5 뜻풀이에 있음, 6 구간·파급·연결 설명에만 있음
function rank(item, tokens) {
  const q = tokens.join("");
  const { heads, aliases, words } = item._names;
  if (heads.includes(q)) return 0;
  if (aliases.includes(q)) return 1;
  if (words.includes(q)) return 2;
  const names = [...heads, ...aliases, ...words];
  if (names.some((n) => n.startsWith(q))) return 3;
  if (names.some((n) => n.includes(q)) || (tokens.length > 1 && tokens.every((t) => names.some((n) => n.includes(t))))) return 4;
  return tokens.every((t) => item._core.includes(t)) ? 5 : 6;
}

const spaced = (tok) => new RegExp("(?:^|[^0-9a-z가-힣])" + [...tok].map((c) => c.replace(/[^0-9a-z가-힣]/g, "\\$&")).join(" ?"));

// 결과가 하나도 없을 때만: '기준금리란?' → '기준금리', '미국금리' → '미국' + '금리'
const TAIL = /(?:이란|에서|으로|란|은|는|이|가|을|를|의|도|로|와|과)$/;
function loosen(tokens, has) {
  const out = [];
  for (const raw of tokens) {
    const tok = raw.replace(/^[^0-9a-z가-힣ㄱ-ㅎ]+|[^0-9a-z가-힣ㄱ-ㅎ%]+$/g, "");
    if (!tok) continue;
    const base = tok.replace(TAIL, "");
    if (has(tok)) out.push(tok);
    else if (base.length >= 2 && has(base)) out.push(base);
    else {
      let cut = 0;
      for (let i = tok.length - 2; i >= 2 && !cut; i--) if (has(tok.slice(0, i)) && has(tok.slice(i))) cut = i;
      if (!cut) return [];
      out.push(tok.slice(0, cut), tok.slice(cut));
    }
  }
  return out;
}

// 새 칸(예시·해석 구간·파급·교차 확인·연결·함께 볼 자료·태그)의 글을 검색에 넣어요
function deepText(item) {
  const list = (k) => (Array.isArray(item[k]) ? item[k] : []);
  return [
    item.usage_context,
    ...list("examples").flatMap((x) => [x.case, x.level, x.read]),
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
      const core = [item.term, ...(item.aliases || []), item.category, item.summary, item.how_to_read, item.baseline, item.flow_signal, item.caveat];
      const edges = (item.network_edges || []).map((e) => ({ ...e, _name: nameOf.get(e.target_id) || "" }));
      const blob = normalize([...core, ...deepText({ ...item, network_edges: edges })].join(" "));
      const base = item.term.replace(/\([^)]*\)/g, "");
      const uniq = (list) => [...new Set(list.map(tight).filter(Boolean))];
      return {
        ...item,
        _names: {
          heads: uniq([item.term, base, ...(item.link_names || [])]),
          aliases: uniq(item.aliases || []),
          words: uniq(item.term.split(/[\s()·/,]+/)),
        },
        _core: normalize(core.join(" ")),
        _blob: blob,
        _tight: blob.replace(/ /g, ""),
        _chosung: toChosung(`${item.term} ${(item.aliases || []).join(" ")}`),
      };
    });
    this.byId = new Map(this.items.map((t) => [t.id, t]));

    // 역방향 표: network_edges 와 related 로만 만들어요. 본문 링크(inline_refs)는 누르기 보조용이라 넣지 않아요.
    this._reverse = new Map(this.items.map((t) => [t.id, []]));
    for (const t of this.items) {
      for (const { _idx, ...link } of this._forward(t)) this._reverse.get(link.id).push({ ...link, id: t.id, term: t.term, relation: FLIP[link.relation] || link.relation });
    }
  }

  get(id) {
    return this.byId.get(id) || null;
  }

  // _idx = 원래 network_edges 배열에서의 자리(본문 링크 inline_refs 의 주소와 맞추는 데 써요)
  _forward(item) {
    const known = (id) => id !== item.id && this.byId.has(id);
    const edges = (item.network_edges || []).map((e, _idx) => ({ ...e, _idx })).filter((e) => known(e.target_id))
      .map((e) => ({ id: e.target_id, term: this.byId.get(e.target_id).term, via: "network_edges", relation: e.relation, note: e.note, _idx: e._idx }));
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
    const pool = category && category !== "전체" ? this.items.filter((t) => t.category === category) : this.items;
    if (!q) return pool.slice();

    let tokens = q.split(" ");
    const all = (list) => pool.filter((item) => list.every((tok) => this._has(item, tok)));
    let found = all(tokens);
    if (!found.length) {
      const loose = loosen(tokens, (tok) => pool.some((item) => this._has(item, tok)));
      if (loose.length) found = all(tokens = loose);
      // 그래도 없으면 세 글자 붙여 쓴 말('새일감' → '새 일감')도 본문에서 찾아요. 늘 허용하면 '과매수'가 '평가의견과 매수청구'에 걸려서 마지막에만, 낱말 첫머리부터 견줘요
      if (!found.length) found = pool.filter((item) => tokens.every((tok) => this._has(item, tok) || (tok.length === 3 && spaced(tok).test(item._blob))));
    }
    return found.map((item) => [rank(item, tokens), item]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
  }

  _has(item, tok) {
    if (/^[ㄱ-ㅎ]+$/.test(tok)) return item._chosung.includes(tok);
    // 완성된 낱말('금리')은 글자 그대로만, 자모가 섞인 말('금ㄹ')만 초성으로도 찾아요 ('금리'가 '거래'에 걸리지 않게)
    if (item._blob.includes(tok) || (/[ㄱ-ㅎ]/.test(tok) && item._chosung.includes(toChosung(tok)))) return true;
    // 붙여 쓴 말('유동성함정'). 짧은 말까지 본문을 붙여 견주면 '현금 리스크'가 '금리'에 걸려서, 본문은 네 글자부터만 봐요
    return Object.values(item._names).some((list) => list.some((n) => n.includes(tok))) || (tok.length >= 4 && item._tight.includes(tok));
  }
}
