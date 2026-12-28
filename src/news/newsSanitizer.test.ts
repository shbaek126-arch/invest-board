// 뉴스에 기사 글이 남지 않는지 확인해요 (2026-12-28 사용자 요청).   node --test src/news/newsSanitizer.test.ts
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  buildFactTag,
  buildNewsBoardPayload,
  buildSafeBriefingScript,
  cleanHeadline,
  isSafeHttpUrl,
  sanitizeNewsBatch,
  type RawNewsItem,
} from './newsSanitizer.ts';
import { renderNewsRowHtml } from './renderNewsRow.ts';

const RAW: RawNewsItem[] = [
  {
    id: '1',
    publishedAt: '2026-12-28 22:11',
    category: '가상자산',
    title: '[멕시코=심영재 특파원] 비트코인 한때 4만8000달러 하회…미 코인주 하락',
    sourceName: '블록미디어',
    url: 'https://example.com/1',
    telegramUrl: 'https://t.me/example/1',
    byline: '심영재 특파원',
    leadExcerpt: '비트코인(BTC)이 5만달러 안착에 실패하고...',
    summaryBullets: ['요약 한 줄'],
    telegramMirrorText: '복사본',
    watchTags: ['비트코인'],
    duplicateCount: 2,
  },
  { id: '2', publishedAt: '2026-12-28 21:55', category: '국내주식', title: '- 한국경제TV', sourceName: '한국경제TV', url: 'https://example.com/2' },
  { id: '3', publishedAt: '2026-12-28 21:50', category: '가상자산', title: '비트코인 한때 4만8000달러 하회, 미 코인주 하락', sourceName: '다른신문', url: 'https://example.com/3' },
  { id: '4', publishedAt: '2026-12-28 21:40', category: '경제', title: '주소가 이상한 기사', sourceName: '시험신문', url: 'javascript:alert(1)' },
];
const batch = sanitizeNewsBatch(RAW);

test('제목에서 기자 이름표와 앞 기호를 떼고, 출처 이름뿐인 제목은 빼요', () => {
  const cases: Array<[string, string, string | null]> = JSON.parse(readFileSync(new URL('../../tests/news_titles.json', import.meta.url), 'utf8'));
  for (const [title, source, want] of cases) assert.equal(cleanHeadline(title, source), want, title);
  assert.equal(cleanHeadline('- 한국경제TV'), null);
  assert.equal(cleanHeadline(undefined), null);
});

test('발췌 칸을 버리고 겹친 제목과 열 수 없는 주소를 빼요', () => {
  assert.equal(batch.length, 1);
  for (const k of ['byline', 'leadExcerpt', 'summaryBullets', 'telegramMirrorText']) assert.equal(k in batch[0], false, k);
  assert.equal(isSafeHttpUrl('javascript:alert(1)'), undefined);
});

test('꼬리표는 제목 낱말로만, 두 개까지', () => {
  const tag = (t: string) => buildFactTag(t, '경제');
  assert.equal(batch[0].factTag, 'BTC');
  assert.equal(tag('스트래티지, 비트코인 추가 매입 없이 STRC 우선주 바이백'), 'BTC·우선주·바이백');
  assert.equal(tag('마이클 세일러, 새 책 낸다'), '경제');
  assert.equal(tag('2억달러 규모 공급계약 체결'), '수주·계약');
  assert.equal(tag('원·달러 환율 급등'), '거시·환율');
  assert.equal(tag('통계 리플레이'), '경제');
  assert.equal(tag('연말 선물 고르는 법'), '경제');
  assert.equal(tag('롱 포지션 대거 청산'), '경제');
  assert.equal(tag('무역전쟁 다시 불붙나'), '관세·무역');
});

test('브리핑 글에는 제목과 출처만 있고 발췌가 없어요', () => {
  const script = buildSafeBriefingScript(batch);
  assert.equal(script.includes('5만달러 안착'), false);
  assert.equal(script.includes('블록미디어'), true);
  const p = buildNewsBoardPayload({ rawItems: RAW, updatedAtLabel: '22:11', healthLogs: [
    { sourceName: 'a', status: 'failed', reason: 'HTTP_5XX', checkedAt: '' }, { sourceName: 'b', status: 'inspect', checkedAt: '' }] });
  assert.deepEqual([p.items.length, p.failedCount, p.inspectCount, p.briefingScript], [1, 1, 1, script]);
});

test('화면 한 줄에 발췌가 없고 글자를 안전하게 바꿔요', () => {
  const view = { dateLabel: '2026년 12월 28일', timeLabel: '22:11', categoryClass: 'k-coin' };
  const html = renderNewsRowHtml(batch[0], view);
  assert.doesNotMatch(html, /심영재|5만달러 안착|요약 한 줄|복사본|<p>/);
  assert.match(html, /href="https:\/\/example\.com\/1".*★ 비트코인.*https:\/\/t\.me\/example\/1.*같은 소식 2건 더/s);
  assert.match(renderNewsRowHtml({ ...batch[0], title: '<img onerror=x>' }, view), /&lt;img onerror=x&gt;/);
});
