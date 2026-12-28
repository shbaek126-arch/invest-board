/* 뉴스 한 줄 그리기. SafeNewsItem 만 받아서 기사 글이 화면에 나올 길이 없어요 (2026-12-28 사용자 요청).
   줄의 칸 이름(t·c·h·s)과 '기사 ↗' 표시(toMark 가 붙임)는 보드의 다른 화면과 같은 것을 써요. */
import type { SafeNewsItem } from './newsSanitizer.ts';

export interface NewsRowView {
  rowAttrs?: string;      // <tr> 에 붙일 class·data-*
  dateLabel: string;
  timeLabel: string;
  categoryClass: string;
  breaking?: boolean;
  dupAttrs?: string;      // '같은 소식' 단추에 붙일 data-*·aria-*
  dupOpen?: boolean;
  mark?: (text: string) => string; // 검색어 강조. 글자는 이 함수가 안전하게 바꿔요
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function renderNewsRowHtml(item: SafeNewsItem, view: NewsRowView): string {
  const link = (url: string, html: string): string => `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${html}</a>`;
  const host = item.telegramUrl ? new URL(item.url).hostname.replace(/^www\./, '') : '';
  const telegram = item.telegramUrl
    ? `<small class="tgo">원문 ${escapeHtml(host)} · ${link(item.telegramUrl, '텔레그램 글')}</small>`
    : '';
  const watch = item.watchTags.map((tag) => `<span>★ ${escapeHtml(tag)}</span>`).join('');
  const dup = item.duplicateCount > 0
    ? `<button class="dupb" type="button" ${view.dupAttrs || ''}>같은 소식 ${item.duplicateCount}건 더 ${view.dupOpen ? '▴' : '▾'}${item.duplicateSource ? ` <small>${escapeHtml(item.duplicateSource)}</small>` : ''}</button>`
    : '';
  return `<tr ${view.rowAttrs || ''}><td class="t mono" title="기사 등록 시각(한국 시간)"><small>${escapeHtml(view.dateLabel)}</small>${escapeHtml(view.timeLabel)}</td>`
    + `<td class="c"><span class="tag ${escapeHtml(view.categoryClass)}">${escapeHtml(item.category)}</span></td>`
    + `<td class="h">${view.breaking ? '<span class="brk">속보</span>' : ''}${link(item.url, (view.mark || escapeHtml)(item.title))}`
    + `<span class="src">${escapeHtml(item.sourceName)}</span>`
    + `<div class="chips nmeta"><span class="ftg">${escapeHtml(item.factTag)}</span>${watch}${telegram}${dup}</div></td>`
    + `<td class="s">${escapeHtml(item.sourceName)}</td></tr>`;
}
