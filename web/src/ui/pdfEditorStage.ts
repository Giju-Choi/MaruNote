import type { PDFDocumentProxy } from 'pdfjs-dist';
import { iconSvg } from '../core/icons';
import {
  PDF_COLOR_SWATCHES,
  applyPdfPageOp,
  bakePdfAnnotations,
  getAnnotationBounds,
  loadPdfStyleMemory,
  savePdfStyleMemory,
  type PdfAnnotation,
  type PdfFontFamily,
  type PdfFreeTextAnnotation,
  type PdfPageOp,
  type PdfStyleMemory,
  type PdfTool,
} from '../core/pdfEditor';
import { openPdfDocument, renderPdfPageToCanvas } from '../core/pdfViewer';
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
          <button type="button" class="small-btn" id="btn-pdf-rot-l" title="왼쪽 90° 회전">${iconSvg('rotateLeft', 14)}</button>
          <button type="button" class="small-btn" id="btn-pdf-rot-r" title="오른쪽 90° 회전">${iconSvg('rotateRight', 14)}</button>
          <button type="button" class="small-btn danger" id="btn-pdf-del-page" title="현재 페이지 삭제">페이지 삭제</button>
          <button type="button" class="small-btn accent" id="btn-pdf-save" title="주석·편집 반영 저장 (Ctrl+S)">PDF 저장</button>
          <button type="button" class="small-btn" id="btn-pdf-to-md">MD로 변환</button>
        </div>
      </div>
      <div class="pdf-canvas-scroll">
        <div class="pdf-page-wrap" id="pdf-page-wrap">
          <canvas class="pdf-canvas" id="pdf-canvas"></canvas>
          <canvas class="pdf-overlay-canvas" id="pdf-overlay-canvas"></canvas>
        </div>
      </div>
    `;

    this.baseCanvas = this.container.querySelector('#pdf-canvas') as HTMLCanvasElement;
    this.overlayCanvas = this.container.querySelector('#pdf-overlay-canvas') as HTMLCanvasElement;
    this.pageLabelEl = this.container.querySelector('#pdf-page-label') as HTMLElement;
    this.zoomLabelEl = this.container.querySelector('#pdf-zoom-label') as HTMLElement;

    this.bindControls();
    this.bindCanvasPointers();
  }

  private bindControls(): void {
    this.container.querySelector('#btn-pdf-prev')?.addEventListener('click', () => this.changePage(-1));
    this.container.querySelector('#btn-pdf-next')?.addEventListener('click', () => this.changePage(1));
    this.container.querySelector('#btn-pdf-zoom-out')?.addEventListener('click', () => this.changeZoom(-0.2));
    this.container.querySelector('#btn-pdf-zoom-in')?.addEventListener('click', () => this.changeZoom(0.2));
    this.container.querySelector('#btn-pdf-undo')?.addEventListener('click', () => this.undo());
    this.container.querySelector('#btn-pdf-redo')?.addEventListener('click', () => this.redo());
    this.container.querySelector('#btn-pdf-rot-l')?.addEventListener('click', () => void this.runPageOp('rotate', -90));
    this.container.querySelector('#btn-pdf-rot-r')?.addEventListener('click', () => void this.runPageOp('rotate', 90));
    this.container.querySelector('#btn-pdf-del-page')?.addEventListener('click', () => void this.runPageOp('delete'));
    this.container.querySelector('#btn-pdf-save')?.addEventListener('click', () => void this.saveCurrent());
    this.container.querySelector('#btn-pdf-to-md')?.addEventListener('click', () => void this.cb.onConvertToMarkdown());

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
    if (changedTab) {
      this.selectedId = null;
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

  private async runPageOp(type: 'rotate' | 'delete', deltaDeg?: 90 | -90): Promise<void> {
    const tab = this.activeTab;
    if (!tab || !tab.pdfBytes) return;
    if (type === 'delete' && !window.confirm(`현재 ${tab.pdfPage}페이지를 삭제할까요?`)) return;
    try {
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
            hit.type === 'freetext' &&
            this.pendingDoubleClickId &&
            this.pendingDoubleClickId.id === hit.id &&
            now - this.pendingDoubleClickId.ts < 380
          ) {
            this.pendingDoubleClickId = null;
            this.openFreeTextModal(hit);
            return;
          }
          this.pendingDoubleClickId = { id: hit.id, ts: now };
          this.selectedId = hit.id;
          this.pushHistory();
          const clone: PdfAnnotation = hit.type === 'ink'
            ? { ...hit, points: hit.points.map((p) => ({ ...p })) }
            : { ...hit };
          this.dragState = { kind: 'move', id: hit.id, startX: pt.x, startY: pt.y, origAnn: clone };
          this.overlayCanvas.setPointerCapture(e.pointerId);
          this.redrawOverlay();
        } else {
          this.selectedId = null;
          this.redrawOverlay();
        }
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
        this.openFreeTextModal(undefined, {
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
    for (const ann of anns) {
      if (ann.type === 'highlight') {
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

  private openFreeTextModal(
    existing?: PdfFreeTextAnnotation,
    createRect?: { x: number; y: number; width: number; height: number; redactBg: boolean },
  ): void {
    const tab = this.activeTab;
    if (!tab || !tab.pdfAnnotations) return;
    const isEdit = Boolean(existing);
    const initText = existing?.text ?? '';
    const initSize = existing?.fontSize ?? this.style.fontSize;
    const initFam = existing?.fontFamily ?? this.style.fontFamily;
    const initBold = existing?.bold ?? this.style.bold;
    const initColor = existing?.color ?? this.style.color;
    const initRedact = existing?.redactBg ?? createRect?.redactBg ?? false;

    const modal = this.cb.modalEl;
    modal.innerHTML = `
      <div class="modal-card" style="max-width:440px;">
        <div class="modal-header">
          <h2 class="modal-title">${isEdit ? '텍스트 상자 수정' : initRedact ? '원본 텍스트 대체' : '텍스트 상자 추가'}</h2>
          <button type="button" class="icon-btn" id="pdf-dlg-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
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
