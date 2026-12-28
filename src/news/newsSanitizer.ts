/* 뉴스 한 건을 화면에 낼 수 있는 모양(SafeNewsItem)으로 줄여요. 제목·출처·원문 링크와 보드가 붙인 짧은 꼬리표만 남겨요 (2026-12-28 사용자 요청).
   - 화면(docs/index.html)의 NEWS-SAFE 묶음은 이 파일과 renderNewsRow.ts 로 만들어요. 고친 뒤 `node scripts/build_news.mjs` 를 돌려요.
   - cleanHeadline 은 수집기의 collector/excerpt.py headline 과 같은 규칙이에요. 두 쪽 모두 tests/news_titles.json 으로 확인해요. */

export type NewsCategory =
  | '국내주식' | '미국주식' | '가상자산' | '속보' | '기관'
  | '경제' | '부동산' | '정치' | '사회' | '국제' | 'IT·과학' | '문화·생활' | '기타';

export type FailureReason =
  | 'HTTP_403_429'
  | 'HTTP_5XX'
  | 'ROBOTS_OR_POLICY'
  | 'URL_EXPIRED'
  | 'PARSE_EMPTY_TITLE'
  | 'NETWORK_TIMEOUT'
  | 'UNKNOWN';

export interface SourceHealthLog {
  sourceName: string;
  status: 'ok' | 'failed' | 'inspect';
  reason?: FailureReason;
  httpStatus?: number;
  checkedAt: string;
  detail?: string;
}

export interface RawNewsItem {
  id: string;
  publishedAt: string;
  category: NewsCategory;
  title?: string;
  sourceName: string;
  url: string;
  telegramUrl?: string;
  watchTags?: string[];
  duplicateCount?: number;
  duplicateSource?: string;
  // 저장·화면 단계에서 반드시 버리는 칸. 수집기는 자료 파일에 쓰기 전에 지워요(collector/excerpt.py DROP)
  byline?: string;
  leadExcerpt?: string;
  summaryBullets?: string[];
  telegramMirrorText?: string;
}

export interface SafeNewsItem {
  id: string;
  publishedAt: string;
  category: NewsCategory;
  title: string;
  sourceName: string;
  url: string;
  telegramUrl?: string;
  watchTags: string[];
  factTag: string; // 최대 2개 (예: "BTC·우선주·바이백")
  duplicateCount: number;
  duplicateSource?: string;
}

export interface NewsBoardPayload {
  updatedAtLabel: string;
  failedCount: number;
  inspectCount: number;
  healthLogs: SourceHealthLog[];
  items: SafeNewsItem[];
  briefingScript: string;
}

// '기자'로 끝나는 괄호만 떼요. [기자수첩]·'규탄 기자회견'처럼 제목에 든 말은 그대로 둬요
const BYLINE_BRACKET = /[[(【][^[\]()【】]{0,25}(?:특파원|기자|통신원)[\])】]/g;
const OUTLET_BRACKET = /[[(【](?:[가-힣·\s]{1,12}=\s*)?(?:뉴스1|연합뉴스|뉴시스|이데일리|블록미디어|매일경제|한국경제|매경|한경|동아일보|경향신문)[\])】]/g;
const BYLINE_PREFIX = /^[가-힣]{2,4}\s*(?:특파원|기자|통신원)\s*(?:[=:|/]\s*|$)/;
const BULLET_LEAD = /^(?:[•▪▶]\s*|❇️?\s*|[-*]\s+)+/;

const squash = (s: string): string => s.replace(/\s+/g, ' ').trim();
const nameKey = (s: string): string => s.toLowerCase().replace(/[^a-z0-9가-힣]/g, '');

export function isSafeHttpUrl(raw?: string): string | undefined {
  if (!raw) return undefined;
  try {
    const parsed = new URL(raw.trim());
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.toString() : undefined;
  } catch {
    return undefined;
  }
}

/** 기자 이름표와 앞 기호를 뗀 제목. 남는 것이 없거나 출처 이름뿐이면 null */
export function cleanHeadline(rawTitle?: string, sourceName = ''): string | null {
  const raw = squash(rawTitle || '');
  const cleaned = squash(
    squash(raw.replace(BULLET_LEAD, '').replace(BYLINE_BRACKET, ' ').replace(OUTLET_BRACKET, ' '))
      .replace(BYLINE_PREFIX, '')
  );
  const key = nameKey(cleaned);
  if (!key) return null;
  // 제목이 비면 구글 뉴스가 '- 매체명'만 돌려줘요
  if (/^-\s/.test(raw) && /^[^-]{2,40}$/.test(cleaned) && !/\s\S+\s/.test(cleaned)) return null;
  if (sourceName && key === nameKey(sourceName)) return null;
  return cleaned;
}

// 제목에 나온 낱말만 보고 붙여요. 방향이나 좋고 나쁨은 말하지 않아요. 앞에서부터 두 개까지
const FACT_RULES: Array<[RegExp, string]> = [
  [/비트코인|(?<![A-Za-z])(?:BTC|bitcoin)(?![A-Za-z])/i, 'BTC'],
  [/이더리움|(?<![A-Za-z])(?:ETH|ethereum)(?![A-Za-z])/i, 'ETH'],
  [/엑스알피|(?<![가-힣])리플(?!레이|렛)|(?<![A-Za-z])XRP(?![A-Za-z])/i, 'XRP'],
  [/솔라나|(?<![A-Za-z])SOL(?![A-Za-z])/, 'SOL'],
  [/스텔라루멘|(?<![A-Za-z])XLM(?![A-Za-z])/, 'XLM'],
  [/바이백|재매입|우선주|자사주|(?<![A-Za-z])STRC(?![A-Za-z])/, '우선주·바이백'],
  [/공습|군사|외교|휴전|파병|침공|(?<!무역 ?)(?<!관세 ?)(?<!가격 ?)전쟁/, '지정학'],
  [/금리|연준|FOMC|금통위|환율|국채|채권|물가|달러 ?(?:강세|약세|인덱스)|(?<![A-Za-z])(?:Fed|CPI|PCE)(?![A-Za-z])/, '거시·환율'],
  [/반도체|HBM|D램|파운드리|삼성전자|하이닉스|엔비디아|TSMC|(?<![A-Za-z])(?:nvidia|semiconductor)/i, '반도체'],
  [/규제|법안|개정안|세제|인지세|과징금|스테이블코인|(?<![A-Za-z])(?:RWA|SEC)(?![A-Za-z])/, '규제·제도'],
  [/해킹|탈취|침해 ?사고|정보 ?유출|보안|(?<![A-Za-z])(?:hack|exploit)/i, '보안'],
  [/코스피|코스닥|나스닥|S&P ?500|다우 ?지수|뉴욕증시|순매수|순매도|지수 ?선물/i, '증시·수급'],
  [/실적|영업이익|영업손실|순이익|어닝|(?<![A-Za-z])earnings/i, '실적'],
  [/수주|공급 ?계약|계약 ?체결/, '수주·계약'],
  [/합병|M&A|(?:지분|회사|경영권|기업) ?인수/, '인수·합병'],
  [/관세|무역|수출|(?<![A-Za-z])tariff/i, '관세·무역'],
  [/소송|재판|판결|기소|압수수색/, '소송·수사'],
  [/(?<![A-Za-z])ETF/, 'ETF'],
  [/상장 ?(?:폐지|심사|예비|추진|승인)|신규 ?상장|(?<![A-Za-z])IPO(?![A-Za-z])/, '상장'],
  [/증설|착공|신공장/, '증설·투자'],
  [/신약|임상|(?<![A-Za-z])FDA(?![A-Za-z])/, '신약·임상'],
  [/부동산|아파트|분양|재건축|전세/, '부동산'],
];

export function buildFactTag(title: string, category: NewsCategory): string {
  const tags = FACT_RULES.filter(([rx]) => rx.test(title)).slice(0, 2).map(([, label]) => label);
  return tags.length ? tags.join('·') : category;
}

export function sanitizeNewsItem(raw: RawNewsItem): SafeNewsItem | null {
  const sourceName = (raw.sourceName || '').trim();
  const title = cleanHeadline(raw.title, sourceName);
  const url = isSafeHttpUrl(raw.url);
  if (!title || !url) return null;
  return {
    id: raw.id,
    publishedAt: raw.publishedAt.trim(),
    category: raw.category,
    title,
    sourceName,
    url,
    telegramUrl: isSafeHttpUrl(raw.telegramUrl),
    watchTags: [...new Set((raw.watchTags || []).map((t) => t.trim()).filter(Boolean))].slice(0, 4),
    factTag: buildFactTag(title, raw.category),
    duplicateCount: Math.max(0, Math.floor(raw.duplicateCount ?? 0)),
    duplicateSource: raw.duplicateSource?.trim() || undefined,
  };
}

export function sanitizeNewsBatch(rawItems: RawNewsItem[]): SafeNewsItem[] {
  const seen = new Set<string>();
  const output: SafeNewsItem[] = [];
  for (const raw of rawItems) {
    const item = sanitizeNewsItem(raw);
    if (!item) continue;
    const key = nameKey(item.title);
    if (seen.has(key)) continue;
    seen.add(key);
    output.push(item);
  }
  return output;
}

/** 읽어 줄 문장. 음성이 끊기지 않게 번호·줄표 없이 문장으로 이어요 (CLAUDE.md 3번) */
export function buildSafeBriefingScript(items: SafeNewsItem[], maxItems = 8): string {
  const selected = items.slice(0, maxItems);
  if (!selected.length) return '최근 반영된 주요 헤드라인이 없어요.';
  return `주요 헤드라인이에요. ${selected.map((x) => `${x.sourceName} 기사예요. ${x.title.replace(/[.\s]+$/, '')}.`).join(' ')}`;
}

export function buildNewsBoardPayload(params: {
  rawItems: RawNewsItem[];
  healthLogs: SourceHealthLog[];
  updatedAtLabel: string;
}): NewsBoardPayload {
  const items = sanitizeNewsBatch(params.rawItems);
  const count = (status: SourceHealthLog['status']): number => params.healthLogs.filter((l) => l.status === status).length;
  return {
    updatedAtLabel: params.updatedAtLabel,
    failedCount: count('failed'),
    inspectCount: count('inspect'),
    healthLogs: params.healthLogs,
    items,
    briefingScript: buildSafeBriefingScript(items),
  };
}
