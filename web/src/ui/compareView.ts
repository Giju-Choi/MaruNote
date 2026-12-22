import { applyWhitespaceOnlyChanges, computeLineDiff, type InlineDiffPart } from '../core/diffEngine';
import { iconSvg } from '../core/icons';
import type { CompareTabData } from '../core/types';

function esc(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function renderInlineParts(parts: InlineDiffPart[] | undefined, fallback: string): string {
  if (!parts || parts.length === 0) return esc(fallback) || '&nbsp;';
  return parts
    .map((p) => {
      if (p.kind === 'del') return `<mark class="diff-hl-del">${esc(p.text)}</mark>`;
      if (p.kind === 'add') return `<mark class="diff-hl-add">${esc(p.text)}</mark>`;
      return esc(p.text);
    })
    .join('');
}

export interface CompareViewCallbacks {
  onSwap: (data: CompareTabData) => void;
  onRefresh: (data: CompareTabData) => void;
  onApplyWhitespaceToOriginal?: (sourceTabId: string, mergedText: string, appliedCount: number, skippedTextCount: number) => void;
  onSaveDraftToOriginal?: (sourceTabId: string) => void;
}

export class CompareView {
  private container: HTMLElement;
  private cb: CompareViewCallbacks;
  private layout: 'side' | 'unified' = window.innerWidth < 720 ? 'unified' : 'side';
  private activeHunkIdx = 0;

  constructor(container: HTMLElement, cb: CompareViewCallbacks) {
    this.container = container;
    this.cb = cb;
  }

  public render(data: CompareTabData): void {
    const diff = computeLineDiff(data.leftText, data.rightText);
    const totalHunks = diff.hunkRowIndices.length;
    if (this.activeHunkIdx >= totalHunks) this.activeHunkIdx = 0;

    const isDraftMode = data.mode === 'original-vs-draft' && Boolean(data.sourceTabId);
    const statsText =
      totalHunks === 0
        ? '차이 없음 (동일)'
        : `+${diff.stats.added}  -${diff.stats.removed}  ~${diff.stats.changed}`;

    const draftButtons = isDraftMode
      ? `<button type="button" class="small-btn" id="cmp-apply-ws" title="텍스트는 제외하고 공백·줄바꿈 변경만 원문에 반영">공백·줄바꿈만 반영</button>
         <button type="button" class="small-btn accent" id="cmp-save-all" title="수정본 전체를 원문으로 저장">수정본 저장</button>`
      : '';

    const activeRowIdx = totalHunks > 0 ? diff.hunkRowIndices[this.activeHunkIdx] : -1;

    let bodyHtml = '';
    if (diff.rows.length === 0) {
      bodyHtml = `<div class="empty-state" style="min-height:40vh;"><p>두 문서가 모두 비어 있습니다.</p></div>`;
    } else if (this.layout === 'side') {
      const rowsHtml = diff.rows
        .map((row, idx) => {
          const isCurrent = idx === activeRowIdx ? 'is-hunk-focus' : '';
          const leftCls = row.kind === 'del' ? 'diff-del' : row.kind === 'replace' ? 'diff-chg' : '';
          const rightCls = row.kind === 'add' ? 'diff-add' : row.kind === 'replace' ? 'diff-chg' : '';
          const lContent = row.kind === 'replace' ? renderInlineParts(row.leftParts, row.leftText) : esc(row.leftText) || '&nbsp;';
          const rContent = row.kind === 'replace' ? renderInlineParts(row.rightParts, row.rightText) : esc(row.rightText) || '&nbsp;';
          return `<tr class="diff-row ${isCurrent}" data-diff-row="${idx}">
            <td class="diff-ln ${leftCls}">${row.leftLineNo ?? ''}</td>
            <td class="diff-code ${leftCls}">${lContent}</td>
            <td class="diff-ln diff-split-border ${rightCls}">${row.rightLineNo ?? ''}</td>
            <td class="diff-code ${rightCls}">${rContent}</td>
          </tr>`;
        })
        .join('');
      bodyHtml = `
        <table class="diff-table">
          <thead>
            <tr>
              <th colspan="2" class="diff-head-left">A · ${esc(data.leftTitle)}</th>
              <th colspan="2" class="diff-head-right diff-split-border">B · ${esc(data.rightTitle)}</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      `;
    } else {
      const rowsHtml = diff.rows
        .flatMap((row, idx) => {
          const isCurrent = idx === activeRowIdx ? 'is-hunk-focus' : '';
          if (row.kind === 'equal') {
            return [`<tr class="diff-row" data-diff-row="${idx}">
              <td class="diff-ln">${row.leftLineNo ?? ''}</td>
              <td class="diff-ln">${row.rightLineNo ?? ''}</td>
              <td class="diff-sign"> </td>
              <td class="diff-code">${esc(row.leftText) || '&nbsp;'}</td>
            </tr>`];
          }
          if (row.kind === 'del') {
            return [`<tr class="diff-row ${isCurrent}" data-diff-row="${idx}">
              <td class="diff-ln diff-del">${row.leftLineNo ?? ''}</td>
              <td class="diff-ln diff-del"></td>
              <td class="diff-sign diff-del">-</td>
              <td class="diff-code diff-del">${esc(row.leftText) || '&nbsp;'}</td>
            </tr>`];
          }
          if (row.kind === 'add') {
            return [`<tr class="diff-row ${isCurrent}" data-diff-row="${idx}">
              <td class="diff-ln diff-add"></td>
              <td class="diff-ln diff-add">${row.rightLineNo ?? ''}</td>
              <td class="diff-sign diff-add">+</td>
              <td class="diff-code diff-add">${esc(row.rightText) || '&nbsp;'}</td>
            </tr>`];
          }
          return [
            `<tr class="diff-row ${isCurrent}" data-diff-row="${idx}">
              <td class="diff-ln diff-del">${row.leftLineNo ?? ''}</td>
              <td class="diff-ln diff-del"></td>
              <td class="diff-sign diff-del">-</td>
              <td class="diff-code diff-del">${renderInlineParts(row.leftParts, row.leftText)}</td>
            </tr>`,
            `<tr class="diff-row ${isCurrent}">
              <td class="diff-ln diff-add"></td>
              <td class="diff-ln diff-add">${row.rightLineNo ?? ''}</td>
              <td class="diff-sign diff-add">+</td>
              <td class="diff-code diff-add">${renderInlineParts(row.rightParts, row.rightText)}</td>
            </tr>`,
          ];
        })
        .join('');
      bodyHtml = `
        <table class="diff-table unified">
          <thead>
            <tr>
              <th colspan="4">A: ${esc(data.leftTitle)} &nbsp;↔&nbsp; B: ${esc(data.rightTitle)}</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      `;
    }

    this.container.innerHTML = `
      <div class="compare-toolbar">
        <div class="compare-meta">
          <span class="compare-badge">${isDraftMode ? '원문 ↔ 수정본' : '파일 비교'}</span>
          <span class="compare-stats ${totalHunks === 0 ? 'is-equal' : ''}">${statsText}</span>
          ${totalHunks > 0 ? `<span class="find-meta" id="cmp-hunk-pos">${this.activeHunkIdx + 1} / ${totalHunks}</span>` : ''}
        </div>
        <div class="compare-actions">
          <button type="button" class="small-btn" id="cmp-prev" ${totalHunks === 0 ? 'disabled' : ''}>이전 차이</button>
          <button type="button" class="small-btn" id="cmp-next" ${totalHunks === 0 ? 'disabled' : ''}>다음 차이</button>
          <button type="button" class="small-btn ${this.layout === 'side' ? 'accent' : ''}" id="cmp-layout">${this.layout === 'side' ? '나란히' : '통합'}</button>
          ${!isDraftMode ? `<button type="button" class="small-btn" id="cmp-swap">좌우 교환</button>` : ''}
          <button type="button" class="small-btn" id="cmp-refresh" title="최신 내용으로 새로고침">${iconSvg('refresh', 13)} 새로고침</button>
          ${draftButtons}
        </div>
      </div>
      <div class="compare-scroll" id="compare-scroll">${bodyHtml}</div>
    `;

    const jumpTo = (delta: 1 | -1) => {
      if (totalHunks === 0) return;
      this.activeHunkIdx = (this.activeHunkIdx + delta + totalHunks) % totalHunks;
      this.render(data);
      const rowIdx = diff.hunkRowIndices[this.activeHunkIdx];
      const target = this.container.querySelector<HTMLElement>(`[data-diff-row="${rowIdx}"]`);
      target?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };

    this.container.querySelector('#cmp-prev')?.addEventListener('click', () => jumpTo(-1));
    this.container.querySelector('#cmp-next')?.addEventListener('click', () => jumpTo(1));
    this.container.querySelector('#cmp-layout')?.addEventListener('click', () => {
      this.layout = this.layout === 'side' ? 'unified' : 'side';
      this.render(data);
    });
    this.container.querySelector('#cmp-swap')?.addEventListener('click', () => this.cb.onSwap(data));
    this.container.querySelector('#cmp-refresh')?.addEventListener('click', () => this.cb.onRefresh(data));

    this.container.querySelector('#cmp-apply-ws')?.addEventListener('click', () => {
      if (!data.sourceTabId || !this.cb.onApplyWhitespaceToOriginal) return;
      const result = applyWhitespaceOnlyChanges(data.leftText, data.rightText);
      this.cb.onApplyWhitespaceToOriginal(
        data.sourceTabId,
        result.merged,
        result.appliedCount,
        result.nonWhitespaceDiffCount,
      );
    });

    this.container.querySelector('#cmp-save-all')?.addEventListener('click', () => {
      if (!data.sourceTabId || !this.cb.onSaveDraftToOriginal) return;
      this.cb.onSaveDraftToOriginal(data.sourceTabId);
    });
  }
}
