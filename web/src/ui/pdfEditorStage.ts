import type { PDFDocumentProxy } from 'pdfjs-dist';
import { iconSvg } from '../core/icons';
import {
  PDF_COLOR_SWATCHES,
  applyPdfPageOp,
  bakePdfAnnotations,
  extractPdfPages,
  getAnnotationBounds,
  loadPdfStyleMemory,
  mergePdfBytes,
  parsePageRangeSpec,
  savePdfStyleMemory,
  type PdfAnnotation,
  type PdfFontFamily,
  type PdfFreeTextAnnotation,
  type PdfNoteAnnotation,
  type PdfPageOp,
  type PdfStyleMemory,
  type PdfTool,
} from '../core/pdfEditor';
import {
  inspectPdfTextAtRegion,
  openPdfDocument,
  readExistingPdfNotes,
  renderPdfPageToCanvas,
  searchPdfText,
  type PdfExistingNote,
  type PdfSearchMatch,
} from '../core/pdfViewer';
import type { DocumentTabState } from '../core/types';

interface PdfSnapshot {
  bytes: Uint8Array;
  annotations: PdfAnnotation[];
}

interface PdfHistory {
  undo: PdfSnapshot[];
  redo: PdfSnapshot[];
}

function cloneAnnotations(list: PdfAnnotation[]): PdfAnnotation[] {
  return list.map((a) =>
    a.type === 'ink'
      ? { ...a, points: a.points.map((p) => ({ ...p })) }
      : { ...a },
  );
}

function esc(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

export interface PdfEditorStageCallbacks {
  onSaveBytes: (tab: DocumentTabState, bytes: Uint8Array) => Promise<void>;
  onOpenExtractedPdf: (filename: string, bytes: Uint8Array) => void;
  onConvertToMarkdown: () => Promise<void>;
  onDirtyChange: () => void;
  onToast: (message: string, isError?: boolean) => void;
  modalEl: HTMLElement;
}

export class PdfEditorStage {
  private container: HTMLElement;
  private cb: PdfEditorStageCallbacks;

  private pdfDocCache: { tabId: string; proxy: PDFDocumentProxy; bytesRef: Uint8Array } | null = null;
  private renderToken = 0;
  private pageViewSizes = new Map<string, Map<number, { width: number; height: number }>>();
  private histories = new Map<string, PdfHistory>();
  private stampImgCache = new Map<string, HTMLImageElement>();
  private existingNotes: PdfExistingNote[] = [];
  private searchMatches: PdfSearchMatch[] = [];
  private searchIdx = 0;

  private activeTab: DocumentTabState | null = null;
  private tool: PdfTool = 'select';
  private style: PdfStyleMemory = loadPdfStyleMemory('default');
  private selectedId: string | null = null;

  // Interaction state
  private dragState:
    | null
    | { kind: 'move'; id: string; startX: number; startY: number; origAnn: PdfAnnotation }
    | { kind: 'resize'; id: string; startX: number; startY: number; origBounds: { x: number; y: number; width: number; height: number } }
    | { kind: 'draw-rect'; startX: number; startY: number; curX: number; curY: number }
    | { kind: 'draw-ink'; points: Array<{ x: number; y: number }> } = null;

  private baseCanvas!: HTMLCanvasElement;
  private overlayCanvas!: HTMLCanvasElement;
  private pageLabelEl!: HTMLElement;
  private zoomLabelEl!: HTMLElement;
  private searchBarEl!: HTMLElement;
  private searchInputEl!: HTMLInputElement;
  private searchMetaEl!: HTMLElement;
  private notePopupEl!: HTMLElement;
  private toolbarBuilt = false;
  private pendingDoubleClickId: { id: string; ts: number } | null = null;

  constructor(container: HTMLElement, cb: PdfEditorStageCallbacks) {
    this.container = container;
    this.cb = cb;
  }

  public disposeTab(tabId: string): void {
    this.histories.delete(tabId);
    this.pageViewSizes.delete(tabId);
    if (this.pdfDocCache?.tabId === tabId) {
      void this.pdfDocCache.proxy.destroy();
      this.pdfDocCache = null;
    }
    if (this.activeTab?.tabId === tabId) {
      this.activeTab = null;
      this.selectedId = null;
    }
  }

  public disposeAll(): void {
    this.histories.clear();
    this.pageViewSizes.clear();
    if (this.pdfDocCache) {
      void this.pdfDocCache.proxy.destroy();
      this.pdfDocCache = null;
    }
    this.activeTab = null;
    this.selectedId = null;
  }

  private buildDom(): void {
    if (this.toolbarBuilt) return;
    this.toolbarBuilt = true;
    const tools: Array<{ id: PdfTool; label: string; icon: Parameters<typeof iconSvg>[0] }> = [
      { id: 'select', label: '선택', icon: 'cursor' },
      { id: 'freetext', label: '글상자', icon: 'textBox' },
      { id: 'replace', label: '대체', icon: 'replaceText' },
      { id: 'highlight', label: '형광펜', icon: 'highlight' },
      { id: 'underline', label: '밑줄', icon: 'underline' },
      { id: 'strikeout', label: '취소선', icon: 'strike' },
      { id: 'note', label: '메모', icon: 'stickyNote' },
      { id: 'ink', label: '펜', icon: 'pen' },
      { id: 'stamp', label: '도장', icon: 'stamp' },
      { id: 'eraser', label: '지우개', icon: 'eraser' },
    ];
    const swatches = PDF_COLOR_SWATCHES.map(
      (s) =>
        `<button type="button" class="pdf-swatch" data-pdf-color="${s.hex}" title="${s.label}" style="background:${s.hex};" aria-label="${s.label}"></button>`,
    ).join('');

    this.container.innerHTML = `
      <div class="pdf-toolbar">
        <div class="pdf-tool-group">
          <button type="button" class="small-btn" id="btn-pdf-prev">이전</button>
          <span class="find-meta" id="pdf-page-label">1 / 1</span>
          <button type="button" class="small-btn" id="btn-pdf-next">다음</button>
          <span class="fmt-sep"></span>
          <button type="button" class="small-btn" id="btn-pdf-zoom-out">-</button>
          <span class="find-meta" id="pdf-zoom-label">120%</span>
          <button type="button" class="small-btn" id="btn-pdf-zoom-in">+</button>
          <button type="button" class="small-btn" id="btn-pdf-search" title="PDF 본문 검색 (Ctrl+F)">${iconSvg('search', 13)} 검색</button>
        </div>
        <div class="pdf-tool-group">
          ${tools
            .map(
              (t) =>
                `<button type="button" class="small-btn pdf-tool-btn" data-pdf-tool="${t.id}" title="${t.label}">${iconSvg(t.icon, 14)}<span>${t.label}</span></button>`,
            )
            .join('')}
        </div>
        <div class="pdf-tool-group">
          ${swatches}
          <select class="pdf-select" id="pdf-font-family" title="글꼴">
            <option value="sans">고딕</option>
            <option value="serif">명조</option>
            <option value="mono">고정폭</option>
          </select>
          <select class="pdf-select" id="pdf-font-size" title="글자 크기">
            ${[10, 12, 14, 16, 18, 22, 26, 32, 36].map((n) => `<option value="${n}">${n}pt</option>`).join('')}
          </select>
          <button type="button" class="small-btn" id="btn-pdf-bold" title="굵게" style="font-weight:800;">B</button>
          <select class="pdf-select" id="pdf-pen-width" title="펜 굵기">
            <option value="2">2px</option>
            <option value="3">3px</option>
            <option value="5">5px</option>
            <option value="8">8px</option>
          </select>
        </div>
        <div class="pdf-tool-group">
          <button type="button" class="small-btn" id="btn-pdf-undo" title="실행 취소 (Ctrl+Z)">${iconSvg('undo', 14)}</button>
          <button type="button" class="small-btn" id="btn-pdf-redo" title="다시 실행 (Ctrl+Y)">${iconSvg('redo', 14)}</button>
          <button type="button" class="small-btn" id="btn-pdf-move-l" title="페이지 앞으로 이동">◀</button>
          <button type="button" class="small-btn" id="btn-pdf-move-r" title="페이지 뒤로 이동">▶</button>
          <button type="button" class="small-btn" id="btn-pdf-rot-l" title="왼쪽 90° 회전">${iconSvg('rotateLeft', 14)}</button>
          <button type="button" class="small-btn" id="btn-pdf-rot-r" title="오른쪽 90° 회전">${iconSvg('rotateRight', 14)}</button>
          <button type="button" class="small-btn" id="btn-pdf-merge" title="다른 PDF 병합">${iconSvg('merge', 13)} 병합</button>
          <button type="button" class="small-btn" id="btn-pdf-extract" title="페이지 범위 추출">${iconSvg('extract', 13)} 추출</button>
          <button type="button" class="small-btn danger" id="btn-pdf-del-page" title="현재 페이지 삭제">삭제</button>
          <button type="button" class="small-btn accent" id="btn-pdf-save" title="주석·편집 반영 저장 (Ctrl+S)">PDF 저장</button>
          <button type="button" class="small-btn" id="btn-pdf-to-md">MD로 변환</button>
        </div>
      </div>
      <div class="find-bar is-hidden" id="pdf-search-bar">
        <input type="search" class="find-input" id="pdf-search-input" placeholder="PDF 본문 검색..." />
        <span class="find-meta" id="pdf-search-meta">0건</span>
        <button type="button" class="small-btn" id="btn-pdf-search-prev">이전</button>
        <button type="button" class="small-btn" id="btn-pdf-search-next">다음</button>
        <button type="button" class="icon-btn" id="btn-pdf-search-close" aria-label="검색 닫기">${iconSvg('close', 16)}</button>
      </div>
      <div class="pdf-canvas-scroll">
        <div class="pdf-page-wrap" id="pdf-page-wrap">
          <canvas class="pdf-canvas" id="pdf-canvas"></canvas>
          <canvas class="pdf-overlay-canvas" id="pdf-overlay-canvas"></canvas>
          <div class="pdf-note-popup is-hidden" id="pdf-note-popup"></div>
        </div>
      </div>
    `;

    this.baseCanvas = this.container.querySelector('#pdf-canvas') as HTMLCanvasElement;
    this.overlayCanvas = this.container.querySelector('#pdf-overlay-canvas') as HTMLCanvasElement;
    this.pageLabelEl = this.container.querySelector('#pdf-page-label') as HTMLElement;
    this.zoomLabelEl = this.container.querySelector('#pdf-zoom-label') as HTMLElement;
    this.searchBarEl = this.container.querySelector('#pdf-search-bar') as HTMLElement;
    this.searchInputEl = this.container.querySelector('#pdf-search-input') as HTMLInputElement;
    this.searchMetaEl = this.container.querySelector('#pdf-search-meta') as HTMLElement;
    this.notePopupEl = this.container.querySelector('#pdf-note-popup') as HTMLElement;

    this.bindControls();
    this.bindCanvasPointers();
  }

  private bindControls(): void {
    this.container.querySelector('#btn-pdf-prev')?.addEventListener('click', () => this.changePage(-1));
    this.container.querySelector('#btn-pdf-next')?.addEventListener('click', () => this.changePage(1));
    this.container.querySelector('#btn-pdf-zoom-out')?.addEventListener('click', () => this.changeZoom(-0.2));
    this.container.querySelector('#btn-pdf-zoom-in')?.addEventListener('click', () => this.changeZoom(0.2));
    this.container.querySelector('#btn-pdf-search')?.addEventListener('click', () => this.openSearchBar());
    this.container.querySelector('#btn-pdf-undo')?.addEventListener('click', () => this.undo());
    this.container.querySelector('#btn-pdf-redo')?.addEventListener('click', () => this.redo());
    this.container.querySelector('#btn-pdf-move-l')?.addEventListener('click', () => void this.runPageOp('move', undefined, -1));
    this.container.querySelector('#btn-pdf-move-r')?.addEventListener('click', () => void this.runPageOp('move', undefined, 1));
    this.container.querySelector('#btn-pdf-rot-l')?.addEventListener('click', () => void this.runPageOp('rotate', -90));
    this.container.querySelector('#btn-pdf-rot-r')?.addEventListener('click', () => void this.runPageOp('rotate', 90));
    this.container.querySelector('#btn-pdf-merge')?.addEventListener('click', () => this.runMergePicker());
    this.container.querySelector('#btn-pdf-extract')?.addEventListener('click', () => this.openExtractModal());
    this.container.querySelector('#btn-pdf-del-page')?.addEventListener('click', () => void this.runPageOp('delete'));
    this.container.querySelector('#btn-pdf-save')?.addEventListener('click', () => void this.saveCurrent());
    this.container.querySelector('#btn-pdf-to-md')?.addEventListener('click', () => void this.cb.onConvertToMarkdown());

    this.searchInputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        if (this.searchMatches.length === 0 || this.searchInputEl.dataset.lastQuery !== this.searchInputEl.value) {
          void this.runSearch(this.searchInputEl.value);
        } else {
          this.stepSearch(e.shiftKey ? -1 : 1);
        }
      } else if (e.key === 'Escape') {
        this.closeSearchBar();
      }
    });
    this.container.querySelector('#btn-pdf-search-prev')?.addEventListener('click', () => {
      if (this.searchInputEl.dataset.lastQuery !== this.searchInputEl.value) {
        void this.runSearch(this.searchInputEl.value);
      } else {
        this.stepSearch(-1);
      }
    });
    this.container.querySelector('#btn-pdf-search-next')?.addEventListener('click', () => {
      if (this.searchInputEl.dataset.lastQuery !== this.searchInputEl.value) {
        void this.runSearch(this.searchInputEl.value);
      } else {
        this.stepSearch(1);
      }
    });
    this.container.querySelector('#btn-pdf-search-close')?.addEventListener('click', () => this.closeSearchBar());

    this.container.querySelectorAll<HTMLButtonElement>('[data-pdf-tool]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextTool = btn.dataset.pdfTool as PdfTool;
        if (nextTool === 'stamp') {
          this.openStampDialog();
          return;
        }
        this.tool = nextTool;
        this.syncToolbarUi();
      });
    });

    this.container.querySelectorAll<HTMLButtonElement>('[data-pdf-color]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.style.color = btn.dataset.pdfColor ?? '#111827';
        this.persistStyle();
        this.syncToolbarUi();
      });
    });

    this.container.querySelector('#pdf-font-family')?.addEventListener('change', (e) => {
      this.style.fontFamily = (e.target as HTMLSelectElement).value as PdfFontFamily;
      this.persistStyle();
    });
    this.container.querySelector('#pdf-font-size')?.addEventListener('change', (e) => {
      this.style.fontSize = Number((e.target as HTMLSelectElement).value) || 14;
      this.persistStyle();
    });
    this.container.querySelector('#btn-pdf-bold')?.addEventListener('click', () => {
      this.style.bold = !this.style.bold;
      this.persistStyle();
      this.syncToolbarUi();
    });
    this.container.querySelector('#pdf-pen-width')?.addEventListener('change', (e) => {
      this.style.penWidth = Number((e.target as HTMLSelectElement).value) || 3;
      this.persistStyle();
    });
  }

  public openSearchBar(): void {
    this.buildDom();
    this.searchBarEl.classList.remove('is-hidden');
    this.searchInputEl.focus();
    this.searchInputEl.select();
  }

  private closeSearchBar(): void {
    this.searchBarEl.classList.add('is-hidden');
    this.searchMatches = [];
    this.searchIdx = 0;
    this.redrawOverlay();
  }

  private async runSearch(query: string): Promise<void> {
    if (!this.pdfDocCache) return;
    const clean = query.trim();
    this.searchInputEl.dataset.lastQuery = query;
    if (!clean) {
      this.searchMatches = [];
      this.searchMetaEl.textContent = '0건';
      this.redrawOverlay();
      return;
    }
    this.searchMatches = await searchPdfText(this.pdfDocCache.proxy, clean);
    this.searchIdx = 0;
    if (this.searchMatches.length === 0) {
      this.searchMetaEl.textContent = '0건';
      this.cb.onToast('일치하는 PDF 텍스트가 없습니다.');
      this.redrawOverlay();
      return;
    }
    this.searchMetaEl.textContent = `1 / ${this.searchMatches.length}`;
    const first = this.searchMatches[0];
    if (this.activeTab && first.page !== this.activeTab.pdfPage) {
      this.activeTab.pdfPage = first.page;
      await this.render(this.activeTab);
    } else {
      this.redrawOverlay();
    }
  }

  private stepSearch(delta: 1 | -1): void {
    if (this.searchMatches.length === 0 || !this.activeTab) return;
    this.searchIdx = (this.searchIdx + delta + this.searchMatches.length) % this.searchMatches.length;
    this.searchMetaEl.textContent = `${this.searchIdx + 1} / ${this.searchMatches.length}`;
    const hit = this.searchMatches[this.searchIdx];
    if (hit.page !== this.activeTab.pdfPage) {
      this.activeTab.pdfPage = hit.page;
      void this.render(this.activeTab);
    } else {
      this.redrawOverlay();
    }
  }

  private hideNotePopup(): void {
    if (this.notePopupEl) this.notePopupEl.classList.add('is-hidden');
  }

  private showNotePopup(
    note: { x: number; y: number; width: number; height: number; author: string; text: string },
    editable?: PdfNoteAnnotation,
  ): void {
    const zoom = this.activeTab?.pdfZoom || 1;
    const left = Math.max(8, Math.min((note.x + note.width + 6) * zoom, this.overlayCanvas.clientWidth - 230));
    const top = Math.max(8, note.y * zoom);
    this.notePopupEl.style.left = `${left}px`;
    this.notePopupEl.style.top = `${top}px`;
    this.notePopupEl.innerHTML = `
      <div class="pdf-note-popup-head">
        <strong>${esc(note.author)}</strong>
        <button type="button" class="entry-act-btn" id="pdf-np-close" style="width:20px;height:20px;">×</button>
      </div>
      <div class="pdf-note-popup-body">${esc(note.text).replace(/\n/g, '<br/>')}</div>
      ${editable ? `<div style="text-align:right;margin-top:6px;"><button type="button" class="small-btn" id="pdf-np-edit" style="height:22px;font-size:11px;">수정</button></div>` : ''}
    `;
    this.notePopupEl.classList.remove('is-hidden');
    this.notePopupEl.querySelector('#pdf-np-close')?.addEventListener('click', () => this.hideNotePopup());
    this.notePopupEl.querySelector('#pdf-np-edit')?.addEventListener('click', () => {
      this.hideNotePopup();
      if (editable) this.openNoteModal(editable);
    });
  }

  private persistStyle(): void {
    const key = this.activeTab ? `${this.activeTab.provider}:${this.activeTab.name}` : 'default';
    savePdfStyleMemory(key, this.style);
  }

  private syncToolbarUi(): void {
    this.container.querySelectorAll<HTMLButtonElement>('[data-pdf-tool]').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.pdfTool === this.tool);
    });
    this.container.querySelectorAll<HTMLButtonElement>('[data-pdf-color]').forEach((btn) => {
      btn.classList.toggle('is-active', (btn.dataset.pdfColor ?? '').toLowerCase() === this.style.color.toLowerCase());
    });
    const ff = this.container.querySelector<HTMLSelectElement>('#pdf-font-family');
    if (ff) ff.value = this.style.fontFamily;
    const fs = this.container.querySelector<HTMLSelectElement>('#pdf-font-size');
    if (fs) fs.value = String(this.style.fontSize);
    const pw = this.container.querySelector<HTMLSelectElement>('#pdf-pen-width');
    if (pw) pw.value = String(this.style.penWidth);
    const boldBtn = this.container.querySelector<HTMLButtonElement>('#btn-pdf-bold');
    boldBtn?.classList.toggle('accent', this.style.bold);

    if (this.overlayCanvas) {
      this.overlayCanvas.style.cursor =
        this.tool === 'select' ? 'default' : this.tool === 'eraser' ? 'not-allowed' : 'crosshair';
    }
  }

  public async render(tab: DocumentTabState): Promise<void> {
    this.buildDom();
    if (!tab.pdfBytes) return;
    if (!tab.pdfAnnotations) tab.pdfAnnotations = [];

    const changedTab = this.activeTab?.tabId !== tab.tabId;
    this.activeTab = tab;
    this.hideNotePopup();
    if (changedTab) {
      this.selectedId = null;
      this.searchMatches = [];
      this.searchIdx = 0;
      this.searchBarEl.classList.add('is-hidden');
      this.style = loadPdfStyleMemory(`${tab.provider}:${tab.name}`);
      this.syncToolbarUi();
    } else {
      this.syncToolbarUi();
    }

    const token = ++this.renderToken;
    try {
      if (
        !this.pdfDocCache ||
        this.pdfDocCache.tabId !== tab.tabId ||
        this.pdfDocCache.bytesRef !== tab.pdfBytes
      ) {
        if (this.pdfDocCache) await this.pdfDocCache.proxy.destroy();
        const proxy = await openPdfDocument(tab.pdfBytes);
        if (token !== this.renderToken) {
          await proxy.destroy();
          return;
        }
        this.pdfDocCache = { tabId: tab.tabId, proxy, bytesRef: tab.pdfBytes };
      }

      const proxy = this.pdfDocCache.proxy;
      tab.pdfPage = Math.max(1, Math.min(tab.pdfPage, proxy.numPages));
      this.pageLabelEl.textContent = `${tab.pdfPage} / ${proxy.numPages}`;
      this.zoomLabelEl.textContent = `${Math.round(tab.pdfZoom * 100)}%`;

      const page = await proxy.getPage(tab.pdfPage);
      const vp1 = page.getViewport({ scale: 1 });
      let sizeMap = this.pageViewSizes.get(tab.tabId);
      if (!sizeMap) {
        sizeMap = new Map();
        this.pageViewSizes.set(tab.tabId, sizeMap);
      }
      sizeMap.set(tab.pdfPage, { width: vp1.width, height: vp1.height });

      await renderPdfPageToCanvas(proxy, tab.pdfPage, this.baseCanvas, tab.pdfZoom);
      if (token !== this.renderToken) return;

      try {
        this.existingNotes = await readExistingPdfNotes(proxy, tab.pdfPage);
      } catch {
        this.existingNotes = [];
      }
      if (token !== this.renderToken) return;

      this.syncOverlaySize();
      this.redrawOverlay();
    } catch (err) {
      this.cb.onToast(err instanceof Error ? err.message : 'PDF를 렌더링하지 못했습니다.', true);
    }
  }

  private syncOverlaySize(): void {
    const w = parseInt(this.baseCanvas.style.width || '0', 10) || this.baseCanvas.clientWidth;
    const h = parseInt(this.baseCanvas.style.height || '0', 10) || this.baseCanvas.clientHeight;
    const dpr = Math.max(1, Math.min(window.devicePixelRatio || 1, 2.5));
    this.overlayCanvas.width = Math.max(1, Math.floor(w * dpr));
    this.overlayCanvas.height = Math.max(1, Math.floor(h * dpr));
    this.overlayCanvas.style.width = `${w}px`;
    this.overlayCanvas.style.height = `${h}px`;
  }

  private getPointerPagePt(e: PointerEvent): { x: number; y: number } {
    const rect = this.overlayCanvas.getBoundingClientRect();
    const zoom = this.activeTab?.pdfZoom || 1;
    return {
      x: (e.clientX - rect.left) / zoom,
      y: (e.clientY - rect.top) / zoom,
    };
  }

  private pushHistory(): void {
    if (!this.activeTab || !this.activeTab.pdfBytes) return;
    let hist = this.histories.get(this.activeTab.tabId);
    if (!hist) {
      hist = { undo: [], redo: [] };
      this.histories.set(this.activeTab.tabId, hist);
    }
    hist.undo.push({
      bytes: this.activeTab.pdfBytes.slice(),
      annotations: cloneAnnotations(this.activeTab.pdfAnnotations ?? []),
    });
    if (hist.undo.length > 40) hist.undo.shift();
    hist.redo = [];
  }

  public undo(): boolean {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes) return false;
    const hist = this.histories.get(tab.tabId);
    if (!hist || hist.undo.length === 0) return false;
    hist.redo.push({
      bytes: tab.pdfBytes.slice(),
      annotations: cloneAnnotations(tab.pdfAnnotations ?? []),
    });
    const prev = hist.undo.pop()!;
    const bytesChanged = prev.bytes.byteLength !== tab.pdfBytes.byteLength;
    tab.pdfBytes = prev.bytes;
    tab.pdfAnnotations = prev.annotations;
    tab.dirty = (tab.pdfAnnotations.length > 0) || bytesChanged;
    this.selectedId = null;
    this.cb.onDirtyChange();
    void this.render(tab);
    return true;
  }

  public redo(): boolean {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes) return false;
    const hist = this.histories.get(tab.tabId);
    if (!hist || hist.redo.length === 0) return false;
    hist.undo.push({
      bytes: tab.pdfBytes.slice(),
      annotations: cloneAnnotations(tab.pdfAnnotations ?? []),
    });
    const next = hist.redo.pop()!;
    tab.pdfBytes = next.bytes;
    tab.pdfAnnotations = next.annotations;
    tab.dirty = true;
    this.selectedId = null;
    this.cb.onDirtyChange();
    void this.render(tab);
    return true;
  }

  public deleteSelected(): boolean {
    const tab = this.activeTab;
    if (!tab || !tab.pdfAnnotations || !this.selectedId) return false;
    const idx = tab.pdfAnnotations.findIndex((a) => a.id === this.selectedId);
    if (idx === -1) return false;
    this.pushHistory();
    tab.pdfAnnotations.splice(idx, 1);
    this.selectedId = null;
    tab.dirty = true;
    this.cb.onDirtyChange();
    this.redrawOverlay();
    return true;
  }

  private changePage(delta: number): void {
    const tab = this.activeTab;
    if (!tab || !this.pdfDocCache) return;
    const next = Math.max(1, Math.min(tab.pdfPage + delta, this.pdfDocCache.proxy.numPages));
    if (next === tab.pdfPage) return;
    tab.pdfPage = next;
    this.selectedId = null;
    void this.render(tab);
  }

  private changeZoom(delta: number): void {
    const tab = this.activeTab;
    if (!tab) return;
    tab.pdfZoom = Math.max(0.6, Math.min(2.6, Math.round((tab.pdfZoom + delta) * 10) / 10));
    void this.render(tab);
  }

  private async runPageOp(
    type: 'rotate' | 'delete' | 'move',
    deltaDeg?: 90 | -90,
    direction?: -1 | 1,
  ): Promise<void> {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes) return;
    if (type === 'delete' && !window.confirm(`현재 ${tab.pdfPage}페이지를 삭제할까요?`)) return;
    try {
      const total = this.pdfDocCache?.proxy.numPages ?? 1;
      if (type === 'move') {
        const dir = direction ?? 1;
        const targetPage = tab.pdfPage + dir;
        if (targetPage < 1 || targetPage > total) return;
        this.pushHistory();
        const oldPage = tab.pdfPage;
        const nextBytes = await applyPdfPageOp(tab.pdfBytes, { type: 'move', page: oldPage, direction: dir });
        if (tab.pdfAnnotations) {
          tab.pdfAnnotations = tab.pdfAnnotations.map((a) =>
            a.page === oldPage ? { ...a, page: targetPage } : a.page === targetPage ? { ...a, page: oldPage } : a,
          );
        }
        tab.pdfPage = targetPage;
        tab.pdfBytes = nextBytes;
        tab.dirty = true;
        this.selectedId = null;
        this.cb.onDirtyChange();
        await this.render(tab);
        this.cb.onToast(`${oldPage}페이지를 ${targetPage}페이지 위치로 이동했습니다.`);
        return;
      }

      this.pushHistory();
      const op: PdfPageOp =
        type === 'rotate'
          ? { type: 'rotate', page: tab.pdfPage, deltaDeg: deltaDeg ?? 90 }
          : { type: 'delete', page: tab.pdfPage };
      const nextBytes = await applyPdfPageOp(tab.pdfBytes, op);
      if (type === 'delete' && tab.pdfAnnotations) {
        const deletedPage = tab.pdfPage;
        tab.pdfAnnotations = tab.pdfAnnotations
          .filter((a) => a.page !== deletedPage)
          .map((a) => (a.page > deletedPage ? { ...a, page: a.page - 1 } : a));
        tab.pdfPage = Math.max(1, tab.pdfPage - 1);
      }
      tab.pdfBytes = nextBytes;
      tab.dirty = true;
      this.selectedId = null;
      this.cb.onDirtyChange();
      await this.render(tab);
      this.cb.onToast(type === 'rotate' ? '페이지를 회전했습니다.' : '페이지를 삭제했습니다.');
    } catch (err) {
      this.cb.onToast(err instanceof Error ? err.message : '페이지 작업에 실패했습니다.', true);
    }
  }

  private runMergePicker(): void {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes) return;
    const inp = document.createElement('input');
    inp.type = 'file';
    inp.accept = '.pdf,application/pdf';
    inp.multiple = true;
    inp.onchange = async () => {
      const files = Array.from(inp.files ?? []);
      if (files.length === 0 || !tab.pdfBytes) return;
      try {
        this.pushHistory();
        const extraBytes = await Promise.all(
          files.map(async (f) => new Uint8Array(await f.arrayBuffer())),
        );
        const merged = await mergePdfBytes(tab.pdfBytes, extraBytes);
        tab.pdfBytes = merged;
        tab.dirty = true;
        this.cb.onDirtyChange();
        await this.render(tab);
        this.cb.onToast(`${files.length}개 PDF를 뒤에 병합했습니다. 저장(Ctrl+S)하여 반영하세요.`);
      } catch (err) {
        this.cb.onToast(err instanceof Error ? err.message : 'PDF 병합에 실패했습니다.', true);
      }
    };
    inp.click();
  }

  private openExtractModal(): void {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes || !this.pdfDocCache) return;
    const total = this.pdfDocCache.proxy.numPages;
    const modal = this.cb.modalEl;
    modal.innerHTML = `
      <div class="modal-card" style="max-width:400px;">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('extract', 17)} PDF 페이지 추출</h2>
          <button type="button" class="icon-btn" id="ext-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
          <div style="font-size:12px;color:var(--muted);margin-bottom:8px;">전체 <strong>${total}페이지</strong> 중 새 PDF로 추출할 범위를 입력하세요.</div>
          <input type="text" class="cloud-key-input" id="ext-range-input" value="${tab.pdfPage}" placeholder="예: 1-3, 5" />
        </div>
        <div class="modal-footer">
          <button type="button" class="small-btn" id="ext-cancel">취소</button>
          <button type="button" class="small-btn accent" id="ext-ok">추출해서 열기</button>
        </div>
      </div>
    `;
    modal.classList.remove('is-hidden');
    const close = () => modal.classList.add('is-hidden');
    modal.querySelector('#ext-close')?.addEventListener('click', close);
    modal.querySelector('#ext-cancel')?.addEventListener('click', close);
    modal.querySelector('#ext-ok')?.addEventListener('click', async () => {
      const spec = (modal.querySelector('#ext-range-input') as HTMLInputElement)?.value ?? '';
      try {
        const pages = parsePageRangeSpec(spec, total);
        const extracted = await extractPdfPages(tab.pdfBytes!, pages);
        const stem = tab.name.replace(/\.pdf$/i, '');
        const outName = `${stem}_p${spec.replace(/[^\d,-]/g, '').replace(/,/g, '_')}.pdf`;
        this.cb.onOpenExtractedPdf(outName, extracted);
        close();
        this.cb.onToast(`"${outName}" (${pages.length}페이지)을 새 탭으로 열었습니다.`);
      } catch (err) {
        this.cb.onToast(err instanceof Error ? err.message : 'PDF 추출에 실패했습니다.', true);
      }
    });
  }

  public async saveCurrent(): Promise<void> {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes) return;
    try {
      const anns = tab.pdfAnnotations ?? [];
      const sizeMap = this.pageViewSizes.get(tab.tabId);
      const nextBytes = anns.length > 0 ? await bakePdfAnnotations(tab.pdfBytes, anns, sizeMap) : tab.pdfBytes;
      tab.pdfBytes = nextBytes;
      tab.pdfAnnotations = [];
      tab.dirty = false;
      this.selectedId = null;
      await this.cb.onSaveBytes(tab, nextBytes);
      this.cb.onDirtyChange();
      await this.render(tab);
      this.cb.onToast('PDF를 저장했습니다.');
    } catch (err) {
      this.cb.onToast(err instanceof Error ? err.message : 'PDF 저장에 실패했습니다.', true);
    }
  }

  private findAnnotationAt(pt: { x: number; y: number }): PdfAnnotation | null {
    const tab = this.activeTab;
    if (!tab || !tab.pdfAnnotations) return null;
    const pageAnns = tab.pdfAnnotations.filter((a) => a.page === tab.pdfPage);
    for (let i = pageAnns.length - 1; i >= 0; i -= 1) {
      const b = getAnnotationBounds(pageAnns[i]);
      if (pt.x >= b.x - 4 && pt.x <= b.x + b.width + 4 && pt.y >= b.y - 4 && pt.y <= b.y + b.height + 4) {
        return pageAnns[i];
      }
    }
    return null;
  }

  private isOnSeHandle(ann: PdfAnnotation, pt: { x: number; y: number }): boolean {
    if (ann.type === 'ink') return false;
    const b = getAnnotationBounds(ann);
    const tol = 10 / (this.activeTab?.pdfZoom || 1);
    return Math.abs(pt.x - (b.x + b.width)) <= tol && Math.abs(pt.y - (b.y + b.height)) <= tol;
  }

  private bindCanvasPointers(): void {
    this.overlayCanvas.addEventListener('pointerdown', (e) => {
      const tab = this.activeTab;
      if (!tab || !tab.pdfAnnotations) return;
      const pt = this.getPointerPagePt(e);

      if (this.tool === 'eraser') {
        const hit = this.findAnnotationAt(pt);
        if (hit) {
          this.pushHistory();
          tab.pdfAnnotations = tab.pdfAnnotations.filter((a) => a.id !== hit.id);
          if (this.selectedId === hit.id) this.selectedId = null;
          tab.dirty = true;
          this.cb.onDirtyChange();
          this.redrawOverlay();
        }
        return;
      }

      if (this.tool === 'select') {
        this.hideNotePopup();
        if (this.selectedId) {
          const cur = tab.pdfAnnotations.find((a) => a.id === this.selectedId && a.page === tab.pdfPage);
          if (cur && this.isOnSeHandle(cur, pt)) {
            this.pushHistory();
            this.dragState = {
              kind: 'resize',
              id: cur.id,
              startX: pt.x,
              startY: pt.y,
              origBounds: getAnnotationBounds(cur),
            };
            this.overlayCanvas.setPointerCapture(e.pointerId);
            return;
          }
        }
        const hit = this.findAnnotationAt(pt);
        if (hit) {
          const now = Date.now();
          if (
            (hit.type === 'freetext' || hit.type === 'note') &&
            this.pendingDoubleClickId &&
            this.pendingDoubleClickId.id === hit.id &&
            now - this.pendingDoubleClickId.ts < 380
          ) {
            this.pendingDoubleClickId = null;
            if (hit.type === 'freetext') void this.openFreeTextModal(hit);
            else this.openNoteModal(hit);
            return;
          }
          this.pendingDoubleClickId = { id: hit.id, ts: now };
          this.selectedId = hit.id;
          if (hit.type === 'note') {
            this.showNotePopup(
              { x: hit.x, y: hit.y, width: hit.width, height: hit.height, author: '메모', text: hit.text },
              hit,
            );
          }
          this.pushHistory();
          const clone: PdfAnnotation = hit.type === 'ink'
            ? { ...hit, points: hit.points.map((p) => ({ ...p })) }
            : { ...hit };
          this.dragState = { kind: 'move', id: hit.id, startX: pt.x, startY: pt.y, origAnn: clone };
          this.overlayCanvas.setPointerCapture(e.pointerId);
          this.redrawOverlay();
        } else {
          // Check existing Desktop PDF /Text notes
          const existingHit = this.existingNotes.find(
            (n) => pt.x >= n.x - 4 && pt.x <= n.x + n.width + 4 && pt.y >= n.y - 4 && pt.y <= n.y + n.height + 4,
          );
          if (existingHit) {
            this.showNotePopup({
              x: existingHit.x,
              y: existingHit.y,
              width: existingHit.width,
              height: existingHit.height,
              author: existingHit.author,
              text: existingHit.contents,
            });
          }
          this.selectedId = null;
          this.redrawOverlay();
        }
        return;
      }

      if (this.tool === 'note') {
        this.hideNotePopup();
        this.openNoteModal(undefined, { x: pt.x, y: pt.y });
        return;
      }

      if (this.tool === 'ink') {
        this.dragState = { kind: 'draw-ink', points: [pt] };
        this.overlayCanvas.setPointerCapture(e.pointerId);
        return;
      }

      this.dragState = { kind: 'draw-rect', startX: pt.x, startY: pt.y, curX: pt.x, curY: pt.y };
      this.overlayCanvas.setPointerCapture(e.pointerId);
    });

    this.overlayCanvas.addEventListener('pointermove', (e) => {
      const tab = this.activeTab;
      if (!tab || !tab.pdfAnnotations) return;
      const pt = this.getPointerPagePt(e);

      if (!this.dragState) {
        if (this.tool === 'select') {
          const hit = this.findAnnotationAt(pt);
          const sel = this.selectedId ? tab.pdfAnnotations.find((a) => a.id === this.selectedId) : null;
          if (sel && sel.page === tab.pdfPage && this.isOnSeHandle(sel, pt)) {
            this.overlayCanvas.style.cursor = 'nwse-resize';
          } else {
            this.overlayCanvas.style.cursor = hit ? 'move' : 'default';
          }
        }
        return;
      }

      if (this.dragState.kind === 'move') {
        const dx = pt.x - this.dragState.startX;
        const dy = pt.y - this.dragState.startY;
        const dragId = this.dragState.id;
        const target = tab.pdfAnnotations.find((a) => a.id === dragId);
        if (!target) return;
        if (target.type === 'ink' && this.dragState.origAnn.type === 'ink') {
          target.points = this.dragState.origAnn.points.map((p) => ({ x: p.x + dx, y: p.y + dy }));
        } else if (target.type !== 'ink' && this.dragState.origAnn.type !== 'ink') {
          target.x = this.dragState.origAnn.x + dx;
          target.y = this.dragState.origAnn.y + dy;
        }
        tab.dirty = true;
        this.redrawOverlay();
      } else if (this.dragState.kind === 'resize') {
        const dx = pt.x - this.dragState.startX;
        const dy = pt.y - this.dragState.startY;
        const target = tab.pdfAnnotations.find((a) => a.id === (this.dragState as { id: string }).id);
        if (!target || target.type === 'ink') return;
        target.width = Math.max(24, this.dragState.origBounds.width + dx);
        target.height = Math.max(14, this.dragState.origBounds.height + dy);
        tab.dirty = true;
        this.redrawOverlay();
      } else if (this.dragState.kind === 'draw-rect') {
        this.dragState.curX = pt.x;
        this.dragState.curY = pt.y;
        this.redrawOverlay();
      } else if (this.dragState.kind === 'draw-ink') {
        this.dragState.points.push(pt);
        this.redrawOverlay();
      }
    });

    this.overlayCanvas.addEventListener('pointerup', (e) => {
      const tab = this.activeTab;
      if (!tab || !tab.pdfAnnotations || !this.dragState) return;
      const ds = this.dragState;
      this.dragState = null;
      try {
        this.overlayCanvas.releasePointerCapture(e.pointerId);
      } catch {
        // Ignore if not captured
      }

      if (ds.kind === 'move' || ds.kind === 'resize') {
        this.cb.onDirtyChange();
        this.redrawOverlay();
        return;
      }

      if (ds.kind === 'draw-ink') {
        if (ds.points.length >= 2) {
          this.pushHistory();
          tab.pdfAnnotations.push({
            id: `pdf-ann-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
            type: 'ink',
            page: tab.pdfPage,
            points: ds.points,
            color: this.style.color,
            strokeWidth: this.style.penWidth,
          });
          tab.dirty = true;
          this.cb.onDirtyChange();
        }
        this.redrawOverlay();
        return;
      }

      const x = Math.min(ds.startX, ds.curX);
      const y = Math.min(ds.startY, ds.curY);
      const w = Math.abs(ds.curX - ds.startX);
      const h = Math.abs(ds.curY - ds.startY);

      if (this.tool === 'freetext' || this.tool === 'replace') {
        const boxW = w >= 20 ? w : 180;
        const boxH = h >= 14 ? h : 44;
        void this.openFreeTextModal(undefined, {
          x,
          y,
          width: boxW,
          height: boxH,
          redactBg: this.tool === 'replace',
        });
        return;
      }

      if (w < 6 && h < 6) {
        this.redrawOverlay();
        return;
      }

      if (this.tool === 'highlight' || this.tool === 'underline' || this.tool === 'strikeout') {
        this.pushHistory();
        const color =
          this.tool === 'highlight' && this.style.color === '#111827'
            ? '#FACC15'
            : this.style.color;
        tab.pdfAnnotations.push({
          id: `pdf-ann-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          type: this.tool,
          page: tab.pdfPage,
          x,
          y,
          width: Math.max(12, w),
          height: Math.max(10, h),
          color,
        });
        tab.dirty = true;
        this.cb.onDirtyChange();
        this.redrawOverlay();
      }
    });
  }

  private redrawOverlay(): void {
    const tab = this.activeTab;
    const ctx = this.overlayCanvas.getContext('2d');
    if (!ctx || !tab) return;
    const dpr = Math.max(1, Math.min(window.devicePixelRatio || 1, 2.5));
    const zoom = tab.pdfZoom || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, this.overlayCanvas.width / dpr, this.overlayCanvas.height / dpr);

    const anns = (tab.pdfAnnotations ?? []).filter((a) => a.page === tab.pdfPage);

    // Search match highlights
    this.searchMatches.forEach((m, idx) => {
      if (m.page !== tab.pdfPage) return;
      ctx.save();
      ctx.fillStyle = idx === this.searchIdx ? '#F97316' : '#FACC15';
      ctx.globalAlpha = idx === this.searchIdx ? 0.45 : 0.28;
      ctx.fillRect(m.x * zoom, m.y * zoom, m.width * zoom, m.height * zoom);
      if (idx === this.searchIdx) {
        ctx.globalAlpha = 0.9;
        ctx.strokeStyle = '#EA580C';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(m.x * zoom, m.y * zoom, m.width * zoom, m.height * zoom);
      }
      ctx.restore();
    });

    // Existing Desktop PDF /Text sticky note icons
    for (const en of this.existingNotes) {
      ctx.save();
      const x = en.x * zoom;
      const y = en.y * zoom;
      const w = Math.max(20, en.width * zoom);
      const h = Math.max(20, en.height * zoom);
      ctx.fillStyle = 'rgba(254, 240, 138, 0.85)';
      ctx.strokeStyle = '#B45309';
      ctx.lineWidth = 1.2;
      ctx.fillRect(x, y, w, h);
      ctx.strokeRect(x, y, w, h);
      ctx.beginPath();
      ctx.moveTo(x + w * 0.22, y + h * 0.35);
      ctx.lineTo(x + w * 0.78, y + h * 0.35);
      ctx.moveTo(x + w * 0.22, y + h * 0.62);
      ctx.lineTo(x + w * 0.66, y + h * 0.62);
      ctx.stroke();
      ctx.restore();
    }

    for (const ann of anns) {
      if (ann.type === 'note') {
        ctx.save();
        const x = ann.x * zoom;
        const y = ann.y * zoom;
        const w = ann.width * zoom;
        const h = ann.height * zoom;
        ctx.fillStyle = ann.color || '#FACC15';
        ctx.strokeStyle = '#92400E';
        ctx.lineWidth = 1.4;
        ctx.fillRect(x, y, w, h);
        ctx.strokeRect(x, y, w, h);
        ctx.beginPath();
        ctx.moveTo(x + w * 0.2, y + h * 0.35);
        ctx.lineTo(x + w * 0.8, y + h * 0.35);
        ctx.moveTo(x + w * 0.2, y + h * 0.62);
        ctx.lineTo(x + w * 0.68, y + h * 0.62);
        ctx.stroke();
        ctx.restore();
      } else if (ann.type === 'highlight') {
        ctx.save();
        ctx.fillStyle = ann.color;
        ctx.globalAlpha = 0.35;
        ctx.fillRect(ann.x * zoom, ann.y * zoom, ann.width * zoom, ann.height * zoom);
        ctx.restore();
      } else if (ann.type === 'underline' || ann.type === 'strikeout') {
        ctx.save();
        ctx.strokeStyle = ann.color;
        ctx.lineWidth = Math.max(1.5, 2 * zoom);
        const ly = ann.type === 'underline' ? (ann.y + ann.height - 2) * zoom : (ann.y + ann.height / 2) * zoom;
        ctx.beginPath();
        ctx.moveTo(ann.x * zoom, ly);
        ctx.lineTo((ann.x + ann.width) * zoom, ly);
        ctx.stroke();
        ctx.restore();
      } else if (ann.type === 'ink') {
        if (ann.points.length < 2) continue;
        ctx.save();
        ctx.strokeStyle = ann.color;
        ctx.lineWidth = ann.strokeWidth * zoom;
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.beginPath();
        ctx.moveTo(ann.points[0].x * zoom, ann.points[0].y * zoom);
        for (let i = 1; i < ann.points.length; i += 1) {
          ctx.lineTo(ann.points[i].x * zoom, ann.points[i].y * zoom);
        }
        ctx.stroke();
        ctx.restore();
      } else if (ann.type === 'stamp') {
        let img = this.stampImgCache.get(ann.imageDataUrl);
        if (!img) {
          img = new Image();
          img.onload = () => this.redrawOverlay();
          img.src = ann.imageDataUrl;
          this.stampImgCache.set(ann.imageDataUrl, img);
        }
        if (img.complete && img.naturalWidth > 0) {
          ctx.drawImage(img, ann.x * zoom, ann.y * zoom, ann.width * zoom, ann.height * zoom);
        }
      } else if (ann.type === 'freetext') {
        if (ann.redactBg) {
          ctx.fillStyle = ann.bgColor ?? '#FFFFFF';
          ctx.fillRect(ann.x * zoom, ann.y * zoom, ann.width * zoom, ann.height * zoom);
        }
        ctx.save();
        const family =
          ann.fontFamily === 'serif'
            ? '"Noto Serif KR", Georgia, serif'
            : ann.fontFamily === 'mono'
              ? '"D2Coding", Consolas, monospace'
              : '"Pretendard", "Malgun Gothic", sans-serif';
        const fSize = ann.fontSize * zoom;
        ctx.font = `${ann.bold ? '700' : '400'} ${fSize}px ${family}`;
        ctx.fillStyle = ann.color;
        ctx.textBaseline = 'top';
        const pad = 2 * zoom;
        const maxW = Math.max(12, ann.width * zoom - pad * 2);
        let y = ann.y * zoom + pad;
        for (const rawLine of ann.text.split('\n')) {
          let line = '';
          for (const ch of rawLine) {
            if (line && ctx.measureText(line + ch).width > maxW) {
              ctx.fillText(line, ann.x * zoom + pad, y);
              y += fSize * 1.3;
              line = ch;
            } else {
              line += ch;
            }
          }
          ctx.fillText(line, ann.x * zoom + pad, y);
          y += fSize * 1.3;
        }
        ctx.restore();
      }

      if (ann.id === this.selectedId) {
        const b = getAnnotationBounds(ann);
        ctx.save();
        ctx.strokeStyle = '#2563EB';
        ctx.lineWidth = 1.5;
        ctx.setLineDash([5, 3]);
        ctx.strokeRect(b.x * zoom, b.y * zoom, b.width * zoom, b.height * zoom);
        if (ann.type !== 'ink') {
          ctx.setLineDash([]);
          ctx.fillStyle = '#2563EB';
          ctx.fillRect((b.x + b.width) * zoom - 5, (b.y + b.height) * zoom - 5, 10, 10);
        }
        ctx.restore();
      }
    }

    // Active preview stroke/rect
    if (this.dragState?.kind === 'draw-rect') {
      const ds = this.dragState;
      const x = Math.min(ds.startX, ds.curX) * zoom;
      const y = Math.min(ds.startY, ds.curY) * zoom;
      const w = Math.abs(ds.curX - ds.startX) * zoom;
      const h = Math.abs(ds.curY - ds.startY) * zoom;
      ctx.save();
      ctx.strokeStyle = '#2563EB';
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(x, y, w, h);
      ctx.restore();
    } else if (this.dragState?.kind === 'draw-ink' && this.dragState.points.length >= 2) {
      const pts = this.dragState.points;
      ctx.save();
      ctx.strokeStyle = this.style.color;
      ctx.lineWidth = this.style.penWidth * zoom;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      ctx.moveTo(pts[0].x * zoom, pts[0].y * zoom);
      for (let i = 1; i < pts.length; i += 1) {
        ctx.lineTo(pts[i].x * zoom, pts[i].y * zoom);
      }
      ctx.stroke();
      ctx.restore();
    }
  }

  private async openFreeTextModal(
    existing?: PdfFreeTextAnnotation,
    createRect?: { x: number; y: number; width: number; height: number; redactBg: boolean },
  ): Promise<void> {
    const tab = this.activeTab;
    if (!tab || !tab.pdfAnnotations) return;
    const isEdit = Boolean(existing);
    const initRedact = existing?.redactBg ?? createRect?.redactBg ?? false;

    let detectedHint = '';
    let initText = existing?.text ?? '';
    let initSize = existing?.fontSize ?? this.style.fontSize;
    let initFam = existing?.fontFamily ?? this.style.fontFamily;
    let initBold = existing?.bold ?? this.style.bold;
    const initColor = existing?.color ?? this.style.color;

    if (!isEdit && createRect && this.pdfDocCache) {
      try {
        const detected = await inspectPdfTextAtRegion(this.pdfDocCache.proxy, tab.pdfPage, createRect);
        if (detected) {
          initSize = detected.fontSize;
          initFam = detected.fontFamily;
          initBold = detected.bold;
          if (initRedact && detected.text) initText = detected.text;
          const famLabel = detected.fontFamily === 'serif' ? '명조' : detected.fontFamily === 'mono' ? '고정폭' : '고딕';
          detectedHint = `<div class="pdf-style-pill">원본 스타일 감지: ${famLabel} · ${detected.fontSize}pt${detected.bold ? ' · 굵게' : ''}</div>`;
        }
      } catch {
        // Fallback silently to remembered style
      }
    }

    const modal = this.cb.modalEl;
    modal.innerHTML = `
      <div class="modal-card" style="max-width:440px;">
        <div class="modal-header">
          <h2 class="modal-title">${isEdit ? '텍스트 상자 수정' : initRedact ? '원본 텍스트 대체' : '텍스트 상자 추가'}</h2>
          <button type="button" class="icon-btn" id="pdf-dlg-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
          ${detectedHint}
          <textarea class="cloud-key-input" id="pdf-dlg-text" rows="4" placeholder="추가할 텍스트를 입력하세요 (한글 지원)..." style="resize:vertical;">${esc(initText)}</textarea>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center;">
            <select class="pdf-select" id="pdf-dlg-fam">
              <option value="sans" ${initFam === 'sans' ? 'selected' : ''}>고딕</option>
              <option value="serif" ${initFam === 'serif' ? 'selected' : ''}>명조</option>
              <option value="mono" ${initFam === 'mono' ? 'selected' : ''}>고정폭</option>
            </select>
            <input type="number" class="pdf-select" id="pdf-dlg-size" min="8" max="60" value="${initSize}" style="width:68px;" />
            <label style="display:inline-flex;align-items:center;gap:4px;font-size:12.5px;">
              <input type="checkbox" id="pdf-dlg-bold" ${initBold ? 'checked' : ''} /> 굵게
            </label>
            <input type="color" id="pdf-dlg-color" value="${initColor}" style="width:32px;height:28px;border:none;background:none;padding:0;" />
          </div>
          <label style="display:flex;align-items:center;gap:6px;margin-top:10px;font-size:12.5px;">
            <input type="checkbox" id="pdf-dlg-redact" ${initRedact ? 'checked' : ''} />
            <strong>원본 텍스트 지우고 대체 (흰 배경 덮기)</strong>
          </label>
        </div>
        <div class="modal-footer">
          ${isEdit ? `<button type="button" class="small-btn danger" id="pdf-dlg-delete" style="margin-right:auto;">삭제</button>` : ''}
          <button type="button" class="small-btn" id="pdf-dlg-cancel">취소</button>
          <button type="button" class="small-btn accent" id="pdf-dlg-ok">적용</button>
        </div>
      </div>
    `;
    modal.classList.remove('is-hidden');
    const txtEl = modal.querySelector<HTMLTextAreaElement>('#pdf-dlg-text');
    txtEl?.focus();

    const close = () => modal.classList.add('is-hidden');
    modal.querySelector('#pdf-dlg-close')?.addEventListener('click', close);
    modal.querySelector('#pdf-dlg-cancel')?.addEventListener('click', close);
    modal.querySelector('#pdf-dlg-delete')?.addEventListener('click', () => {
      if (existing) {
        this.pushHistory();
        tab.pdfAnnotations = tab.pdfAnnotations!.filter((a) => a.id !== existing.id);
        this.selectedId = null;
        tab.dirty = true;
        this.cb.onDirtyChange();
        this.redrawOverlay();
      }
      close();
    });
    modal.querySelector('#pdf-dlg-ok')?.addEventListener('click', () => {
      const text = txtEl?.value ?? '';
      const fontFamily = (modal.querySelector('#pdf-dlg-fam') as HTMLSelectElement).value as PdfFontFamily;
      const fontSize = Math.max(8, Math.min(60, Number((modal.querySelector('#pdf-dlg-size') as HTMLInputElement).value) || 14));
      const bold = (modal.querySelector('#pdf-dlg-bold') as HTMLInputElement).checked;
      const color = (modal.querySelector('#pdf-dlg-color') as HTMLInputElement).value;
      const redactBg = (modal.querySelector('#pdf-dlg-redact') as HTMLInputElement).checked;

      this.style = { ...this.style, fontFamily, fontSize, bold, color };
      this.persistStyle();
      this.syncToolbarUi();

      if (!text.trim() && !redactBg) {
        close();
        return;
      }

      this.pushHistory();
      if (existing) {
        existing.text = text;
        existing.fontFamily = fontFamily;
        existing.fontSize = fontSize;
        existing.bold = bold;
        existing.color = color;
        existing.redactBg = redactBg;
        existing.bgColor = '#FFFFFF';
        this.selectedId = existing.id;
      } else if (createRect) {
        const id = `pdf-ann-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
        tab.pdfAnnotations!.push({
          id,
          type: 'freetext',
          page: tab.pdfPage,
          x: createRect.x,
          y: createRect.y,
          width: createRect.width,
          height: createRect.height,
          text,
          fontFamily,
          fontSize,
          bold,
          color,
          redactBg,
          bgColor: '#FFFFFF',
        });
        this.selectedId = id;
      }
      this.tool = 'select';
      tab.dirty = true;
      this.cb.onDirtyChange();
      this.syncToolbarUi();
      this.redrawOverlay();
      close();
    });
  }

  private openNoteModal(
    existing?: PdfNoteAnnotation,
    createPt?: { x: number; y: number },
  ): void {
    const tab = this.activeTab;
    if (!tab || !tab.pdfAnnotations) return;
    const isEdit = Boolean(existing);
    const initText = existing?.text ?? '';
    const initColor = existing?.color ?? '#FACC15';

    const modal = this.cb.modalEl;
    modal.innerHTML = `
      <div class="modal-card" style="max-width:400px;">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('stickyNote', 16)} ${isEdit ? '스티커 메모 수정' : '스티커 메모 추가'}</h2>
          <button type="button" class="icon-btn" id="note-dlg-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
          <textarea class="cloud-key-input" id="pdf-note-text" rows="4" placeholder="메모 내용을 입력하세요 (한글 지원)..." style="resize:vertical;">${esc(initText)}</textarea>
          <div style="display:flex;align-items:center;gap:8px;margin-top:8px;">
            <span style="font-size:12px;color:var(--muted);">색상</span>
            <input type="color" id="pdf-note-color" value="${initColor}" style="width:32px;height:26px;border:none;background:none;padding:0;" />
          </div>
        </div>
        <div class="modal-footer">
          ${isEdit ? `<button type="button" class="small-btn danger" id="note-dlg-del" style="margin-right:auto;">삭제</button>` : ''}
          <button type="button" class="small-btn" id="note-dlg-cancel">취소</button>
          <button type="button" class="small-btn accent" id="note-dlg-ok">저장</button>
        </div>
      </div>
    `;
    modal.classList.remove('is-hidden');
    const txtEl = modal.querySelector<HTMLTextAreaElement>('#pdf-note-text');
    txtEl?.focus();

    const close = () => modal.classList.add('is-hidden');
    modal.querySelector('#note-dlg-close')?.addEventListener('click', close);
    modal.querySelector('#note-dlg-cancel')?.addEventListener('click', close);
    modal.querySelector('#note-dlg-del')?.addEventListener('click', () => {
      if (existing) {
        this.pushHistory();
        tab.pdfAnnotations = tab.pdfAnnotations!.filter((a) => a.id !== existing.id);
        this.selectedId = null;
        tab.dirty = true;
        this.cb.onDirtyChange();
        this.redrawOverlay();
      }
      close();
    });
    modal.querySelector('#note-dlg-ok')?.addEventListener('click', () => {
      const text = (txtEl?.value ?? '').trim();
      const color = (modal.querySelector('#pdf-note-color') as HTMLInputElement)?.value || '#FACC15';
      if (!text) {
        this.cb.onToast('메모 내용을 입력해 주세요.', true);
        return;
      }
      this.pushHistory();
      if (existing) {
        existing.text = text;
        existing.color = color;
        this.selectedId = existing.id;
      } else if (createPt) {
        const id = `pdf-note-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
        tab.pdfAnnotations!.push({
          id,
          type: 'note',
          page: tab.pdfPage,
          x: createPt.x,
          y: createPt.y,
          width: 26,
          height: 26,
          text,
          color,
        });
        this.selectedId = id;
      }
      this.tool = 'select';
      tab.dirty = true;
      this.cb.onDirtyChange();
      this.syncToolbarUi();
      this.redrawOverlay();
      close();
    });
  }

  private openStampDialog(): void {
    const tab = this.activeTab;
    if (!tab || !tab.pdfAnnotations) return;
    const modal = this.cb.modalEl;
    modal.innerHTML = `
      <div class="modal-card" style="max-width:440px;">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('stamp', 17)} 이미지 / 서명 도장 삽입</h2>
          <button type="button" class="icon-btn" id="st-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
          <div style="font-size:12px;color:var(--muted);margin-bottom:6px;">아래 칸에 직접 서명하거나, PNG/JPG 도장 이미지를 선택하세요.</div>
          <canvas id="st-sig-canvas" width="380" height="140" style="width:100%;height:140px;background:#FFFFFF;border:1px dashed var(--border-strong);border-radius:6px;touch-action:none;"></canvas>
          <div style="display:flex;gap:6px;margin-top:8px;">
            <button type="button" class="small-btn" id="st-clear">서명 지우기</button>
            <button type="button" class="small-btn" id="st-pick-img">이미지 파일 선택 (PNG/JPG)</button>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="small-btn" id="st-cancel">취소</button>
          <button type="button" class="small-btn accent" id="st-insert-sig">서명 삽입</button>
        </div>
      </div>
    `;
    modal.classList.remove('is-hidden');

    const close = () => modal.classList.add('is-hidden');
    const sigCanvas = modal.querySelector('#st-sig-canvas') as HTMLCanvasElement;
    const sctx = sigCanvas.getContext('2d')!;
    sctx.strokeStyle = '#111827';
    sctx.lineWidth = 3;
    sctx.lineCap = 'round';
    sctx.lineJoin = 'round';
    let drawing = false;
    let hasInk = false;

    const getSigPt = (ev: PointerEvent) => {
      const r = sigCanvas.getBoundingClientRect();
      return {
        x: ((ev.clientX - r.left) / r.width) * sigCanvas.width,
        y: ((ev.clientY - r.top) / r.height) * sigCanvas.height,
      };
    };
    sigCanvas.addEventListener('pointerdown', (ev) => {
      drawing = true;
      hasInk = true;
      const p = getSigPt(ev);
      sctx.beginPath();
      sctx.moveTo(p.x, p.y);
      sigCanvas.setPointerCapture(ev.pointerId);
    });
    sigCanvas.addEventListener('pointermove', (ev) => {
      if (!drawing) return;
      const p = getSigPt(ev);
      sctx.lineTo(p.x, p.y);
      sctx.stroke();
    });
    sigCanvas.addEventListener('pointerup', () => {
      drawing = false;
    });

    const placeStamp = (dataUrl: string, width = 150, height = 56) => {
      this.pushHistory();
      const id = `pdf-stamp-${Date.now()}`;
      tab.pdfAnnotations!.push({
        id,
        type: 'stamp',
        page: tab.pdfPage,
        x: 60,
        y: 80,
        width,
        height,
        imageDataUrl: dataUrl,
      });
      this.selectedId = id;
      this.tool = 'select';
      tab.dirty = true;
      this.cb.onDirtyChange();
      this.syncToolbarUi();
      this.redrawOverlay();
      close();
    };

    modal.querySelector('#st-close')?.addEventListener('click', close);
    modal.querySelector('#st-cancel')?.addEventListener('click', close);
    modal.querySelector('#st-clear')?.addEventListener('click', () => {
      sctx.clearRect(0, 0, sigCanvas.width, sigCanvas.height);
      hasInk = false;
    });
    modal.querySelector('#st-insert-sig')?.addEventListener('click', () => {
      if (!hasInk) {
        this.cb.onToast('서명을 그려 주세요.', true);
        return;
      }
      placeStamp(sigCanvas.toDataURL('image/png'), 150, 56);
    });
    modal.querySelector('#st-pick-img')?.addEventListener('click', () => {
      const inp = document.createElement('input');
      inp.type = 'file';
      inp.accept = 'image/png,image/jpeg';
      inp.onchange = () => {
        const file = inp.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          const url = String(reader.result ?? '');
          if (url) placeStamp(url, 120, 120);
        };
        reader.readAsDataURL(file);
      };
      inp.click();
    });
  }
}
