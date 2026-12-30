import { getCodeLanguageLabel, highlightCodeHtml } from '../core/codeHighlighter';
import {
  importDelimitedTextToMarkdown,
  importHtmlToMarkdown,
  importPptxBytesToMarkdown,
} from '../core/docImportCodec';
import { importDocxBytesToMarkdown } from '../core/docxCodec';
import { renderDocxBytesToHtml } from '../core/docxViewer';
import { exportDocxFile, exportDocument } from '../core/exporter';
import {
  getFileBadge,
  isCsvOrTsvFilename,
  isDocxFilename,
  isHtmlFilename,
  isLegacyOfficeFilename,
  isPptxFilename,
} from '../core/fileTypes';
import { APP_LOGO_SVG, iconSvg } from '../core/icons';
import { highlightRawDocumentLines } from '../core/markdownHighlighter';
import {
  computeStats,
  extractAllTags,
  extractHeadings,
  normalizeTag,
  parseFrontmatter,
  renderMarkdownHtml,
  setFrontmatterTags,
  toggleTaskAtIndex,
} from '../core/markdown';
import { extractPdfToMarkdown } from '../core/pdfViewer';
import { buildTagHashReport, formatTagReportMarkdown } from '../core/tagReport';
import type {
  AppSettings,
  BreadcrumbItem,
  CompareTabData,
  DocumentTabState,
  EditorMode,
  FileContent,
  FileEntry,
  HeadingItem,
  PersistedSession,
  SidebarTab,
  StorageProviderId,
  ThemeName,
} from '../core/types';
import { DropboxProvider } from '../storage/dropboxProvider';
import {
  EXPLORER_COLOR_PALETTE,
  isFavorite,
  loadExplorerMeta,
  makeItemKey,
  setItemColor,
  setItemRemark,
  toggleFavorite,
  type ExplorerMetaStore,
} from '../storage/explorerMeta';
import { GoogleDriveProvider } from '../storage/gdriveProvider';
import { LocalProvider, isAppleDevice } from '../storage/localProvider';
import {
  cleanUrlAfterOAuth,
  consumePendingRedirect,
  getRedirectUri,
  loadCloudConfig,
  saveCloudConfig,
  tryRelayPopupCallback,
} from '../storage/oauth';
import { OneDriveProvider } from '../storage/onedriveProvider';
import type { StorageProvider } from '../storage/provider';
import { VaultProvider } from '../storage/vaultProvider';
import { CompareView } from './compareView';
import {
  clearSelectionFormatting,
  insertBlockSnippet,
  prefixSelectedLines,
  wrapSelection,
} from './editorHelpers';
import { PdfEditorStage } from './pdfEditorStage';
import { WysiwygController } from './wysiwygController';

const DEFAULT_SETTINGS: AppSettings = {
  theme: 'light',
  zoom: 1,
  syncScroll: true,
  sidebarOpen: true,
  sidebarTab: 'files',
  activeProvider: 'vault',
  folderDoubleClick: false,
};

const SOURCE_BADGES: Record<StorageProviderId, { short: string; label: string }> = {
  vault: { short: '보', label: '보관함' },
  local: { short: '로', label: '로컬' },
  gdrive: { short: 'G', label: 'Drive' },
  onedrive: { short: 'O', label: 'OneDrive' },
  dropbox: { short: 'D', label: 'Dropbox' },
};

function escapeHtml(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function formatEntryTime(iso?: string): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const d = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function isRecentlyModified(iso?: string): boolean {
  if (!iso) return false;
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return false;
  const age = Date.now() - ts;
  return age >= 0 && age < 86_400_000;
}

export class MaruNoteWebApp {
  private root: HTMLElement;
  private vault = new VaultProvider();
  private local = new LocalProvider();
  private gdrive = new GoogleDriveProvider();
  private onedrive = new OneDriveProvider();
  private dropbox = new DropboxProvider();

  private providers: Record<StorageProviderId, StorageProvider>;
  private tabs: DocumentTabState[] = [];
  private activeTabId: string | null = null;
  private settings: AppSettings = { ...DEFAULT_SETTINGS };
  private focusMode = false;

  // Explorer state
  private explorerEntries: FileEntry[] = [];
  private explorerLoading = false;
  private explorerError = '';
  private selectedExplorerFolderId: string | null = null;
  private readonly appleDevice = isAppleDevice();
  private breadcrumbs: Record<StorageProviderId, BreadcrumbItem[]> = {
    vault: [{ id: 'root', name: '보관함' }],
    local: [{ id: 'root', name: isAppleDevice() ? '기기 · iCloud' : '기기 로컬' }],
    gdrive: [{ id: 'root', name: 'Google Drive' }],
    onedrive: [{ id: 'root', name: 'OneDrive' }],
    dropbox: [{ id: '', name: 'Dropbox' }],
  };

  // Tag search state
  private tagQuery = '';
  private vaultDocsCache: Array<{ entry: FileEntry; content: string }> = [];
  private explorerMeta: ExplorerMetaStore = loadExplorerMeta();

  // Scroll sync guard & persistence timer
  private syncingScroll = false;
  private previewTimer: number | null = null;
  private persistTimer: number | null = null;
  private lastFindIdx = -1;
  private lastSidebarClick: { key: string; ts: number } | null = null;

  // DOM refs
  private shellEl!: HTMLElement;
  private sidebarEl!: HTMLElement;
  private sidebarBackdropEl!: HTMLElement;
  private sidebarBodyEl!: HTMLElement;
  private modeSwitchEl!: HTMLElement;
  private formatRibbonEl!: HTMLElement;
  private findBarEl!: HTMLElement;
  private findInputEl!: HTMLInputElement;
  private replaceInputEl!: HTMLInputElement;
  private findMetaEl!: HTMLElement;
  private docTagBarEl!: HTMLElement;
  private editorStageEl!: HTMLElement;
  private paneWysiwygEl!: HTMLElement;
  private wysiwygEditorEl!: HTMLElement;
  private wysiwyg!: WysiwygController;
  private paneEditorEl!: HTMLElement;
  private editorCodeWrapEl!: HTMLElement;
  private editorBackdropEl!: HTMLElement;
  private splitDividerEl!: HTMLElement;
  private panePreviewEl!: HTMLElement;
  private editorEl!: HTMLTextAreaElement;
  private backdropResizeObserver: ResizeObserver | null = null;
  private previewScrollEl!: HTMLElement;
  private previewContentEl!: HTMLElement;
  private pdfStageEl!: HTMLElement;
  private pdfEditorStage!: PdfEditorStage;
  private docxStageEl!: HTMLElement;
  private renderedDocxTabId: string | null = null;
  private compareStageEl!: HTMLElement;
  private compareView!: CompareView;
  private tabsScrollEl!: HTMLElement;
  private statusPathEl!: HTMLElement;
  private statusCursorEl!: HTMLElement;
  private statusStatsEl!: HTMLElement;
  private statusZoomEl!: HTMLElement;
  private statusSyncBtnEl!: HTMLButtonElement;
  private statusNetEl!: HTMLElement;
  private themeBtnEl!: HTMLButtonElement;
  private cloudDotEl!: HTMLElement;
  private exportMenuEl!: HTMLElement;
  private cloudModalEl!: HTMLElement;
  private appModalEl!: HTMLElement;
  private toastContainerEl!: HTMLElement;

  constructor(root: HTMLElement) {
    this.root = root;
    this.providers = {
      vault: this.vault,
      local: this.local,
      gdrive: this.gdrive,
      onedrive: this.onedrive,
      dropbox: this.dropbox,
    };
  }

  async init(): Promise<void> {
    // If this window is an OAuth popup callback, relay params to opener and close immediately
    if (tryRelayPopupCallback()) return;

    this.renderShell();
    this.bindGlobalEvents();
    await this.handleRedirectOAuthIfPresent();
    await this.restoreSessionOrWelcome();

    // Auto-collapse sidebar on narrow portrait tablets on first load
    if (window.innerWidth < 960) {
      this.settings.sidebarOpen = false;
      this.applySidebarVisibility();
    }

    await this.refreshExplorer();
    await this.refreshVaultTagCache();
    this.renderAll();
  }

  private renderShell(): void {
    this.root.innerHTML = `
      <div class="app-shell" id="app-shell">
        <header class="top-header">
          <div class="header-group">
            <button type="button" class="icon-btn" id="btn-sidebar" title="사이드바 열기/닫기" aria-label="사이드바 열기/닫기">
              ${iconSvg('sidebar', 18)}
            </button>
            <div class="brand">
              ${APP_LOGO_SVG}
              <h1>Maru Note</h1>
            </div>
            <button type="button" class="icon-btn" id="btn-new" title="새 문서 (Ctrl+N)" aria-label="새 문서">
              ${iconSvg('filePlus', 17)}
              <span class="hide-narrow">새 문서</span>
            </button>
            <button type="button" class="icon-btn" id="btn-open-local" title="${this.appleDevice ? '기기·iCloud 파일 열기 (Ctrl+O)' : '로컬 파일 열기 (Ctrl+O)'}" aria-label="파일 열기">
              ${iconSvg('folderOpen', 17)}
              <span class="hide-narrow">열기</span>
            </button>
            <button type="button" class="icon-btn" id="btn-save" title="저장 (Ctrl+S)" aria-label="저장">
              ${iconSvg('save', 17)}
              <span class="hide-narrow">저장</span>
            </button>
          </div>

          <div class="header-group header-center">
            <div class="mode-switch" id="mode-switch" role="tablist" aria-label="보기 모드"></div>
          </div>

          <div class="header-group">
            <button type="button" class="icon-btn" id="btn-compare" title="문서 비교 / 원문↔수정본 비교" aria-label="문서 비교">
              ${iconSvg('compare', 17)}
              <span class="hide-narrow">비교</span>
            </button>
            <button type="button" class="icon-btn" id="btn-find" title="찾기/바꾸기 (Ctrl+F)" aria-label="찾기 및 바꾸기">
              ${iconSvg('search', 17)}
            </button>
            <button type="button" class="icon-btn" id="btn-theme" title="테마 전환 (라이트/세피아/다크)" aria-label="테마 전환"></button>
            <div class="dropdown-anchor">
              <button type="button" class="icon-btn" id="btn-export" title="내보내기 및 인쇄" aria-label="내보내기">
                ${iconSvg('download', 17)}
              </button>
              <div class="dropdown-menu is-hidden" id="export-menu" role="menu">
                <button type="button" class="dropdown-item" data-export="md">${iconSvg('file', 16)} 마크다운 (.md)</button>
                <button type="button" class="dropdown-item" data-export="txt">${iconSvg('file', 16)} 텍스트 (.txt)</button>
                <button type="button" class="dropdown-item" data-export="html">${iconSvg('code', 16)} HTML (.html)</button>
                <button type="button" class="dropdown-item" data-export="docx">${iconSvg('file', 16)} Word (.docx)</button>
                <button type="button" class="dropdown-item" data-export="pdf">${iconSvg('printer', 16)} PDF 인쇄 · 저장</button>
              </div>
            </div>
            <button type="button" class="icon-btn" id="btn-focus" title="집중 모드 (F11)" aria-label="집중 모드">
              ${iconSvg('focus', 17)}
            </button>
            <button type="button" class="icon-btn" id="btn-cloud" title="클라우드 저장소 연결 설정" aria-label="클라우드 설정">
              ${iconSvg('cloud', 17)}
              <span class="cloud-dot" id="cloud-dot"></span>
              <span class="hide-narrow">클라우드</span>
            </button>
          </div>
        </header>

        <nav class="format-ribbon" id="format-ribbon" aria-label="서식 도구 모음">
          <button type="button" class="fmt-btn" data-fmt="undo" title="실행 취소">${iconSvg('undo', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="redo" title="다시 실행">${iconSvg('redo', 16)}</button>
          <span class="fmt-sep"></span>
          <button type="button" class="fmt-btn" data-fmt="h1" title="제목 1">H1</button>
          <button type="button" class="fmt-btn" data-fmt="h2" title="제목 2">H2</button>
          <button type="button" class="fmt-btn" data-fmt="h3" title="제목 3">H3</button>
          <span class="fmt-sep"></span>
          <button type="button" class="fmt-btn" data-fmt="bold" title="굵게 (Ctrl+B)">${iconSvg('bold', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="italic" title="기울임 (Ctrl+I)">${iconSvg('italic', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="strike" title="취소선">${iconSvg('strike', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="underline" title="밑줄">${iconSvg('underline', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="highlight" title="형광펜 (==강조==)">${iconSvg('highlight', 16)}</button>
          <span class="fmt-sep"></span>
          <button type="button" class="fmt-btn" data-fmt="code" title="인라인 코드">${iconSvg('code', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="codeBlock" title="코드 블록">${iconSvg('codeBlock', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="quote" title="인용구">${iconSvg('quote', 16)}</button>
          <span class="fmt-sep"></span>
          <button type="button" class="fmt-btn" data-fmt="ul" title="글머리 기호">${iconSvg('listUl', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="ol" title="번호 목록">${iconSvg('listOl', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="task" title="체크리스트">${iconSvg('checklist', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="table" title="표 삽입">${iconSvg('table', 16)}</button>
          <button type="button" class="fmt-btn" data-fmt="link" title="링크 (Ctrl+K)">${iconSvg('link', 16)}</button>
          <span class="fmt-sep"></span>
          <button type="button" class="fmt-btn" data-fmt="clear" title="서식 지우기 (Ctrl+\\)">${iconSvg('clearFormat', 16)}</button>
        </nav>

        <div class="find-bar is-hidden" id="find-bar">
          <input type="search" class="find-input" id="find-input" placeholder="찾을 내용..." />
          <input type="text" class="find-input" id="replace-input" placeholder="바꿀 내용..." />
          <span class="find-meta" id="find-meta">0건</span>
          <button type="button" class="small-btn" id="btn-find-prev">이전</button>
          <button type="button" class="small-btn" id="btn-find-next">다음</button>
          <button type="button" class="small-btn" id="btn-replace-one">바꾸기</button>
          <button type="button" class="small-btn" id="btn-replace-all">모두 바꾸기</button>
          <button type="button" class="icon-btn" id="btn-find-close" aria-label="찾기 닫기">${iconSvg('close', 16)}</button>
        </div>

        <div class="workspace">
          <div class="sidebar-backdrop is-hidden" id="sidebar-backdrop"></div>
          <aside class="sidebar" id="sidebar" aria-label="문서 탐색 사이드바">
            <div class="sidebar-tabs" role="tablist">
              <button type="button" class="sidebar-tab-btn" data-sidebar-tab="toc">${iconSvg('listUl', 14)} 목차</button>
              <button type="button" class="sidebar-tab-btn" data-sidebar-tab="files">${iconSvg('folder', 14)} 파일</button>
              <button type="button" class="sidebar-tab-btn" data-sidebar-tab="tags">${iconSvg('tag', 14)} 태그</button>
            </div>
            <div class="sidebar-body" id="sidebar-body"></div>
          </aside>

          <main class="main-area">
            <div class="doc-tag-bar" id="doc-tag-bar"></div>

            <div class="editor-stage" id="editor-stage">
              <section class="pane-wysiwyg is-hidden" id="pane-wysiwyg" aria-label="WYSIWYG 편집기">
                <div class="preview-scroll" id="wysiwyg-scroll">
                  <article
                    class="preview-content wysiwyg-surface"
                    id="wysiwyg-editor"
                    contenteditable="true"
                    spellcheck="false"
                    data-placeholder="여기에 문서를 작성하세요..."
                  ></article>
                </div>
              </section>
              <section class="pane-editor" id="pane-editor" aria-label="원문 편집기">
                <div class="editor-code-wrap" id="editor-code-wrap">
                  <div class="editor-backdrop" id="editor-backdrop" aria-hidden="true"></div>
                  <textarea
                    id="editor-textarea"
                    class="editor-textarea has-backdrop"
                    spellcheck="false"
                    placeholder="여기에 마크다운 문서를 작성하세요..."
                  ></textarea>
                </div>
              </section>
              <div class="split-divider" id="split-divider"></div>
              <section class="pane-preview" id="pane-preview" aria-label="미리보기">
                <div class="preview-scroll" id="preview-scroll">
                  <article class="preview-content" id="preview-content"></article>
                </div>
              </section>
            </div>

            <section class="pdf-stage is-hidden" id="pdf-stage" aria-label="PDF 편집기"></section>

            <section class="docx-stage is-hidden" id="docx-stage" aria-label="Word 문서 뷰어"></section>

            <section class="compare-stage is-hidden" id="compare-stage" aria-label="문서 비교"></section>
          </main>
        </div>

        <footer class="bottom-tabs" aria-label="열린 문서 탭">
          <div class="tabs-scroll" id="tabs-scroll"></div>
          <button type="button" class="small-btn danger" id="btn-close-all" title="모든 탭 닫기 (Ctrl+Shift+W)">모두 닫기</button>
        </footer>

        <div class="status-bar">
          <div class="status-group">
            <span class="status-path" id="status-path">보관함</span>
            <span id="status-cursor">1행 1열</span>
          </div>
          <div class="status-group">
            <span id="status-stats" class="hide-narrow">0자 · 0단어</span>
            <button type="button" class="small-btn" id="btn-sync-scroll" style="height:22px;padding:0 7px;font-size:11px;">동기화</button>
            <div class="zoom-ctrl">
              <button type="button" id="btn-zoom-out" title="축소">-</button>
              <span id="status-zoom">100%</span>
              <button type="button" id="btn-zoom-in" title="확대">+</button>
            </div>
            <span id="status-net">온라인</span>
          </div>
        </div>
      </div>

      <div class="modal-backdrop is-hidden" id="cloud-modal" role="dialog" aria-modal="true" aria-labelledby="cloud-modal-title"></div>
      <div class="modal-backdrop is-hidden" id="app-modal" role="dialog" aria-modal="true"></div>
      <div class="toast-container" id="toast-container" aria-live="polite"></div>
    `;

    this.shellEl = this.q('#app-shell');
    this.sidebarEl = this.q('#sidebar');
    this.sidebarBackdropEl = this.q('#sidebar-backdrop');
    this.sidebarBodyEl = this.q('#sidebar-body');
    this.modeSwitchEl = this.q('#mode-switch');
    this.formatRibbonEl = this.q('#format-ribbon');
    this.findBarEl = this.q('#find-bar');
    this.findInputEl = this.q('#find-input');
    this.replaceInputEl = this.q('#replace-input');
    this.findMetaEl = this.q('#find-meta');
    this.docTagBarEl = this.q('#doc-tag-bar');
    this.editorStageEl = this.q('#editor-stage');
    this.paneWysiwygEl = this.q('#pane-wysiwyg');
    this.wysiwygEditorEl = this.q('#wysiwyg-editor');
    this.wysiwyg = new WysiwygController(this.wysiwygEditorEl, {
      getSourceMarkdown: () => this.getActiveTab()?.content ?? '',
      onChange: (nextMarkdown) => {
        const tab = this.getActiveTab();
        if (!tab || tab.kind !== 'markdown') return;
        tab.content = nextMarkdown;
        tab.dirty = tab.content !== tab.savedContent;
        if (tab.isPreview && tab.dirty) tab.isPreview = false;
        tab.tags = extractAllTags(tab.content);
        if (this.editorEl.value !== nextMarkdown) {
          this.editorEl.value = nextMarkdown;
        }
        this.updateStatsStatus();
        this.renderTabs();
        this.renderDocTagBar();
        if (this.settings.sidebarTab === 'toc') this.renderSidebar();
        this.schedulePersist();
      },
    });
    this.paneEditorEl = this.q('#pane-editor');
    this.editorCodeWrapEl = this.q('#editor-code-wrap');
    this.editorBackdropEl = this.q('#editor-backdrop');
    this.splitDividerEl = this.q('#split-divider');
    this.panePreviewEl = this.q('#pane-preview');
    this.editorEl = this.q('#editor-textarea');
    if (typeof ResizeObserver !== 'undefined') {
      this.backdropResizeObserver = new ResizeObserver(() => this.syncBackdropGeometry());
      this.backdropResizeObserver.observe(this.editorEl);
    }
    this.previewScrollEl = this.q('#preview-scroll');
    this.previewContentEl = this.q('#preview-content');
    this.appModalEl = this.q('#app-modal');
    this.docxStageEl = this.q('#docx-stage');
    this.pdfStageEl = this.q('#pdf-stage');
    this.pdfEditorStage = new PdfEditorStage(this.pdfStageEl, {
      modalEl: this.appModalEl,
      onSaveBytes: async (tab, bytes) => {
        const provider = this.providers[tab.provider];
        await provider.saveFile(tab.fileId, bytes, 'application/pdf');
      },
      onOpenExtractedPdf: (filename, bytes) => {
        this.openFileContentAsTab(
          'local',
          this.local.rootId,
          { id: `pdf-ext-${Date.now()}`, name: filename, mimeType: 'application/pdf', kind: 'pdf', bytes },
          `로컬/${filename} (추출됨)`,
        );
      },
      onConvertToMarkdown: async () => this.convertActivePdfToMarkdown(),
      onDirtyChange: () => {
        const tab = this.getActiveTab();
        if (tab && tab.dirty && tab.isPreview) {
          tab.isPreview = false;
          this.renderDocTagBar();
        }
        this.renderTabs();
      },
      onToast: (msg, isErr) => this.toast(msg, isErr),
    });
    this.compareStageEl = this.q('#compare-stage');
    this.compareView = new CompareView(this.compareStageEl, {
      onSwap: (data) => {
        const tab = this.getActiveTab();
        if (!tab || tab.kind !== 'compare' || !tab.compareData) return;
        tab.compareData = {
          ...data,
          leftTitle: data.rightTitle,
          rightTitle: data.leftTitle,
          leftText: data.rightText,
          rightText: data.leftText,
          leftSourceTabId: data.rightSourceTabId,
          rightSourceTabId: data.leftSourceTabId,
        };
        this.compareView.render(tab.compareData);
      },
      onRefresh: (data) => {
        const tab = this.getActiveTab();
        if (!tab || tab.kind !== 'compare' || !tab.compareData) return;
        if (data.mode === 'original-vs-draft' && data.sourceTabId) {
          const src = this.tabs.find((t) => t.tabId === data.sourceTabId);
          if (src) {
            data.leftText = src.savedContent;
            data.rightText = src.content;
          }
        } else {
          if (data.leftSourceTabId) {
            const l = this.tabs.find((t) => t.tabId === data.leftSourceTabId);
            if (l) data.leftText = l.content;
          }
          if (data.rightSourceTabId) {
            const r = this.tabs.find((t) => t.tabId === data.rightSourceTabId);
            if (r) data.rightText = r.content;
          }
        }
        this.compareView.render(data);
        this.toast('비교 내용을 새로고침했습니다.');
      },
      onApplyWhitespaceToOriginal: (sourceTabId, mergedText, appliedCount, skippedTextCount) => {
        const src = this.tabs.find((t) => t.tabId === sourceTabId);
        if (!src) {
          this.toast('원본 문서 탭이 이미 닫혔습니다.', true);
          return;
        }
        if (appliedCount === 0) {
          this.toast('적용할 공백·줄바꿈 변경이 없습니다.');
          return;
        }
        const msg = skippedTextCount > 0
          ? `공백·줄바꿈 변경 ${appliedCount}건을 원문에 반영합니다.\n(텍스트 변경 ${skippedTextCount}건은 제외됩니다.)\n계속할까요?`
          : `공백·줄바꿈 변경 ${appliedCount}건을 원문에 반영할까요?`;
        if (!window.confirm(msg)) return;
        void this.applyWhitespaceMergeToSource(src, mergedText, appliedCount);
      },
      onSaveDraftToOriginal: (sourceTabId) => {
        const src = this.tabs.find((t) => t.tabId === sourceTabId);
        if (!src) {
          this.toast('원본 문서 탭이 이미 닫혔습니다.', true);
          return;
        }
        void this.saveTabById(src.tabId).then(() => {
          const cmp = this.getActiveTab();
          if (cmp && cmp.kind === 'compare' && cmp.compareData?.sourceTabId === src.tabId) {
            cmp.compareData.leftText = src.savedContent;
            cmp.compareData.rightText = src.content;
            this.compareView.render(cmp.compareData);
          }
        });
      },
    });
    this.tabsScrollEl = this.q('#tabs-scroll');
    this.statusPathEl = this.q('#status-path');
    this.statusCursorEl = this.q('#status-cursor');
    this.statusStatsEl = this.q('#status-stats');
    this.statusZoomEl = this.q('#status-zoom');
    this.statusSyncBtnEl = this.q('#btn-sync-scroll');
    this.statusNetEl = this.q('#status-net');
    this.themeBtnEl = this.q('#btn-theme');
    this.cloudDotEl = this.q('#cloud-dot');
    this.exportMenuEl = this.q('#export-menu');
    this.cloudModalEl = this.q('#cloud-modal');
    this.toastContainerEl = this.q('#toast-container');
  }

  private q<T extends HTMLElement>(selector: string): T {
    const el = this.root.querySelector<T>(selector);
    if (!el) throw new Error(`Missing element: ${selector}`);
    return el;
  }

  private bindGlobalEvents(): void {
    this.q('#btn-sidebar').addEventListener('click', () => {
      this.settings.sidebarOpen = !this.settings.sidebarOpen;
      this.applySidebarVisibility();
      this.schedulePersist();
    });
    this.sidebarBackdropEl.addEventListener('click', () => {
      this.settings.sidebarOpen = false;
      this.applySidebarVisibility();
    });
    this.q('#btn-new').addEventListener('click', () => void this.createNewDocument());
    this.q('#btn-open-local').addEventListener('click', () => void this.openLocalFiles());
    this.q('#btn-save').addEventListener('click', () => void this.saveActiveTab());
    this.q('#btn-compare').addEventListener('click', () => void this.openCompareModal());
    this.q('#btn-find').addEventListener('click', () => this.toggleFindBar());
    this.q('#btn-find-close').addEventListener('click', () => this.toggleFindBar(false));
    this.themeBtnEl.addEventListener('click', () => this.cycleTheme());
    this.q('#btn-focus').addEventListener('click', () => this.toggleFocusMode());
    this.q('#btn-cloud').addEventListener('click', () => this.openCloudModal());
    this.q('#btn-close-all').addEventListener('click', () => this.closeAllTabs());

    // Export dropdown
    this.q('#btn-export').addEventListener('click', (e) => {
      e.stopPropagation();
      this.exportMenuEl.classList.toggle('is-hidden');
    });
    this.exportMenuEl.addEventListener('click', async (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-export]');
      if (!btn) return;
      this.exportMenuEl.classList.add('is-hidden');
      const tab = this.getActiveTab();
      if (!tab) return;
      if (tab.kind === 'compare') {
        this.toast('비교 탭은 내보내기를 지원하지 않습니다.');
        return;
      }
      const fmt = btn.dataset.export as 'md' | 'txt' | 'html' | 'docx' | 'pdf';
      if (fmt === 'docx') {
        if (tab.kind === 'pdf') {
          this.toast('PDF 탭은 PDF 편집기 저장 버튼을 이용해 주세요.');
          return;
        }
        try {
          this.toast('Word (.docx) 파일로 내보내는 중...');
          await exportDocxFile(tab.name, tab.content);
          this.toast('Word (.docx) 파일로 내보냈습니다.');
        } catch (err) {
          this.toast(err instanceof Error ? err.message : 'Word 내보내기에 실패했습니다.', true);
        }
        return;
      }
      exportDocument(fmt, tab.name, tab.content, this.settings.theme);
      this.toast(fmt === 'pdf' ? '인쇄 / PDF 저장 창을 열었습니다.' : `${fmt.toUpperCase()} 파일로 내보냈습니다.`);
    });
    document.addEventListener('click', () => this.exportMenuEl.classList.add('is-hidden'));

    // Sidebar tabs
    this.sidebarEl.querySelectorAll<HTMLButtonElement>('[data-sidebar-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.settings.sidebarTab = btn.dataset.sidebarTab as SidebarTab;
        if (this.settings.sidebarTab === 'tags') {
          void this.refreshVaultTagCache().then(() => this.renderSidebar());
        } else {
          this.renderSidebar();
        }
        this.schedulePersist();
      });
    });

    // Formatting ribbon — keep selection alive when clicking toolbar buttons
    this.formatRibbonEl.addEventListener('mousedown', (e) => {
      if ((e.target as HTMLElement).closest('.fmt-btn')) {
        e.preventDefault();
      }
    });
    this.formatRibbonEl.addEventListener('click', (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-fmt]');
      if (!btn) return;
      this.applyFormat(btn.dataset.fmt ?? '');
    });

    // Editor events
    this.editorEl.addEventListener('input', () => {
      const tab = this.getActiveTab();
      if (!tab || tab.kind === 'pdf' || tab.kind === 'docx') return;
      tab.content = this.editorEl.value;
      tab.dirty = tab.content !== tab.savedContent;
      if (tab.isPreview && tab.dirty) tab.isPreview = false;
      tab.tags = tab.kind === 'markdown' ? extractAllTags(tab.content) : [];
      this.updateRawBackdrop(tab);
      this.updateCursorStatus();
      this.updateStatsStatus();
      this.renderTabs();
      this.renderDocTagBar();
      this.schedulePreviewRefresh();
      this.schedulePersist();
    });
    this.editorEl.addEventListener('click', () => this.updateCursorStatus());
    this.editorEl.addEventListener('keyup', () => this.updateCursorStatus());
    this.editorEl.addEventListener('scroll', () => {
      this.editorBackdropEl.scrollTop = this.editorEl.scrollTop;
      this.editorBackdropEl.scrollLeft = this.editorEl.scrollLeft;
      if (this.syncingScroll || !this.settings.syncScroll) return;
      const tab = this.getActiveTab();
      if (!tab || tab.mode !== 'split') return;
      const maxEd = this.editorEl.scrollHeight - this.editorEl.clientHeight;
      const maxPr = this.previewScrollEl.scrollHeight - this.previewScrollEl.clientHeight;
      if (maxEd <= 0 || maxPr <= 0) return;
      this.syncingScroll = true;
      this.previewScrollEl.scrollTop = (this.editorEl.scrollTop / maxEd) * maxPr;
      requestAnimationFrame(() => {
        this.syncingScroll = false;
      });
    });
    this.previewScrollEl.addEventListener('scroll', () => {
      if (this.syncingScroll || !this.settings.syncScroll) return;
      const tab = this.getActiveTab();
      if (!tab || tab.mode !== 'split') return;
      const maxEd = this.editorEl.scrollHeight - this.editorEl.clientHeight;
      const maxPr = this.previewScrollEl.scrollHeight - this.previewScrollEl.clientHeight;
      if (maxEd <= 0 || maxPr <= 0) return;
      this.syncingScroll = true;
      this.editorEl.scrollTop = (this.previewScrollEl.scrollTop / maxPr) * maxEd;
      this.editorBackdropEl.scrollTop = this.editorEl.scrollTop;
      this.editorBackdropEl.scrollLeft = this.editorEl.scrollLeft;
      requestAnimationFrame(() => {
        this.syncingScroll = false;
      });
    });

    // Preview interactions (checklist toggle & code copy)
    this.previewContentEl.addEventListener('click', (e) => {
      const target = e.target as HTMLElement;
      const copyBtn = target.closest<HTMLButtonElement>('[data-copy-code]');
      if (copyBtn) {
        const codeText = copyBtn.parentElement?.querySelector('pre code')?.textContent ?? '';
        void navigator.clipboard?.writeText(codeText).then(() => {
          copyBtn.textContent = '복사됨';
          setTimeout(() => {
            copyBtn.textContent = '복사';
          }, 1200);
        });
        return;
      }
      const check = target.closest<HTMLInputElement>('input.maru-task-check');
      if (check) {
        const tab = this.getActiveTab();
        if (!tab || tab.kind !== 'markdown') return;
        const idx = Number(check.dataset.taskIndex ?? '-1');
        if (idx < 0) return;
        tab.content = toggleTaskAtIndex(tab.content, idx);
        tab.dirty = tab.content !== tab.savedContent;
        if (tab.isPreview) tab.isPreview = false;
        this.editorEl.value = tab.content;
        this.updateRawBackdrop(tab);
        this.renderPreview();
        this.renderTabs();
        this.schedulePersist();
      }
    });

    // Find bar
    this.findInputEl.addEventListener('input', () => {
      this.lastFindIdx = -1;
      this.updateFindCount();
    });
    this.findInputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        this.findNext(e.shiftKey ? -1 : 1);
      } else if (e.key === 'Escape') {
        this.toggleFindBar(false);
      }
    });
    this.q('#btn-find-next').addEventListener('click', () => this.findNext(1));
    this.q('#btn-find-prev').addEventListener('click', () => this.findNext(-1));
    this.q('#btn-replace-one').addEventListener('click', () => this.replaceCurrent());
    this.q('#btn-replace-all').addEventListener('click', () => this.replaceAll());

    // Status bar zoom & sync
    this.q('#btn-zoom-out').addEventListener('click', () => this.setZoom(this.settings.zoom - 0.1));
    this.q('#btn-zoom-in').addEventListener('click', () => this.setZoom(this.settings.zoom + 0.1));
    this.statusSyncBtnEl.addEventListener('click', () => {
      this.settings.syncScroll = !this.settings.syncScroll;
      this.renderStatusBar();
      this.schedulePersist();
    });

    // Modal dismiss on backdrop click
    this.cloudModalEl.addEventListener('click', (e) => {
      if (e.target === this.cloudModalEl) this.cloudModalEl.classList.add('is-hidden');
    });
    this.appModalEl.addEventListener('click', (e) => {
      if (e.target === this.appModalEl) this.appModalEl.classList.add('is-hidden');
    });

    // Online/offline status
    const updateNet = () => {
      this.statusNetEl.textContent = navigator.onLine ? '온라인' : '오프라인';
    };
    window.addEventListener('online', updateNet);
    window.addEventListener('offline', updateNet);
    updateNet();

    // Keyboard shortcuts
    window.addEventListener('keydown', (e) => this.handleKeyDown(e));

    // Ctrl+Wheel zoom on workspace
    this.editorStageEl.addEventListener(
      'wheel',
      (e) => {
        if (!e.ctrlKey && !e.metaKey) return;
        e.preventDefault();
        this.setZoom(this.settings.zoom + (e.deltaY < 0 ? 0.1 : -0.1));
      },
      { passive: false },
    );
  }

  private handleKeyDown(e: KeyboardEvent): void {
    const mod = e.ctrlKey || e.metaKey;
    const key = e.key.toLowerCase();

    if (e.key === 'F11') {
      e.preventDefault();
      this.toggleFocusMode();
      return;
    }
    if ((e.key === 'Delete' || e.key === 'Backspace') && this.getActiveTab()?.kind === 'pdf') {
      const target = e.target as HTMLElement | null;
      if (!target || !['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) {
        if (this.pdfEditorStage.deleteSelected()) {
          e.preventDefault();
          return;
        }
      }
    }
    if (!mod) return;

    if (key === 's') {
      e.preventDefault();
      void this.saveActiveTab();
    } else if (key === 'n') {
      e.preventDefault();
      void this.createNewDocument();
    } else if (key === 'o') {
      e.preventDefault();
      void this.openLocalFiles();
    } else if (key === 'f') {
      e.preventDefault();
      this.toggleFindBar(true);
    } else if (key === 'b' && this.getActiveTab()?.kind === 'markdown') {
      e.preventDefault();
      this.applyFormat('bold');
    } else if (key === 'i' && this.getActiveTab()?.kind === 'markdown') {
      e.preventDefault();
      this.applyFormat('italic');
    } else if (key === 'k' && this.getActiveTab()?.kind === 'markdown') {
      e.preventDefault();
      this.applyFormat('link');
    } else if (e.key === '\\' && this.getActiveTab()?.kind === 'markdown') {
      e.preventDefault();
      this.applyFormat('clear');
    } else if (!e.defaultPrevented && key === 'z' && this.getActiveTab()?.kind === 'pdf') {
      e.preventDefault();
      if (e.shiftKey) this.pdfEditorStage.redo();
      else this.pdfEditorStage.undo();
    } else if (!e.defaultPrevented && key === 'y' && this.getActiveTab()?.kind === 'pdf') {
      e.preventDefault();
      this.pdfEditorStage.redo();
    } else if (!e.defaultPrevented && key === 'z' && this.getActiveTab()?.kind === 'markdown' && this.getActiveTab()?.mode === 'wysiwyg') {
      e.preventDefault();
      if (e.shiftKey) this.wysiwyg.redo();
      else this.wysiwyg.undo();
    } else if (!e.defaultPrevented && key === 'y' && this.getActiveTab()?.kind === 'markdown' && this.getActiveTab()?.mode === 'wysiwyg') {
      e.preventDefault();
      this.wysiwyg.redo();
    } else if (e.shiftKey && key === 'w') {
      e.preventDefault();
      this.closeAllTabs();
    }
  }

  private async handleRedirectOAuthIfPresent(): Promise<void> {
    const pending = consumePendingRedirect();
    if (!pending) return;
    const hasCallback =
      /[?&](?:code|error)=/.test(window.location.search) ||
      /[#&](?:access_token|error)=/.test(window.location.hash);
    if (!hasCallback) return;

    try {
      if (pending.provider === 'gdrive') {
        await this.gdrive.finishFromCallback(window.location.hash, pending.state);
      } else if (pending.provider === 'onedrive') {
        await this.onedrive.finishFromCallback(
          window.location.search,
          pending.state,
          pending.codeVerifier ?? '',
          pending.redirectUri,
        );
      } else if (pending.provider === 'dropbox') {
        await this.dropbox.finishFromCallback(
          window.location.search,
          pending.state,
          pending.codeVerifier ?? '',
          pending.redirectUri,
        );
      }
      this.settings.activeProvider = pending.provider;
      this.settings.sidebarTab = 'files';
      this.settings.sidebarOpen = true;
      this.toast(`${this.providers[pending.provider].label} 연결이 완료되었습니다.`);
    } catch (err) {
      this.toast(err instanceof Error ? err.message : '클라우드 인증에 실패했습니다.', true);
    } finally {
      cleanUrlAfterOAuth();
    }
  }

  private async restoreSessionOrWelcome(): Promise<void> {
    try {
      const saved = await this.vault.loadSession();
      if (saved && saved.tabs.length > 0) {
        this.settings = { ...DEFAULT_SETTINGS, ...saved.settings };
        this.tabs = saved.tabs.map((t) => {
          const rawMode = t.mode as string;
          const normalizedMode: EditorMode =
            rawMode === 'edit'
              ? t.kind === 'markdown'
                ? 'wysiwyg'
                : 'raw'
              : t.kind !== 'markdown' && (rawMode === 'wysiwyg' || rawMode === 'split')
                ? 'raw'
                : (rawMode as EditorMode);
          return {
            ...t,
            mode: normalizedMode,
            tags: t.kind === 'markdown' ? extractAllTags(t.content) : [],
            scrollRatio: 0,
            pdfPage: 1,
            pdfZoom: 1.2,
          };
        });
        this.activeTabId = saved.activeTabId ?? this.tabs[0].tabId;
        this.applyTheme(this.settings.theme);
        this.setZoom(this.settings.zoom, false);
        this.applySidebarVisibility();
        return;
      }
    } catch {
      // Fallback to starter vault note
    }

    const entries = await this.vault.listFolder('root');
    if (entries.length > 0) {
      const firstFile = entries.find((e) => e.id === 'vault-welcome') ?? entries.find((e) => !e.isFolder);
      if (firstFile) {
        const doc = await this.vault.readFile(firstFile.id);
        this.openFileContentAsTab('vault', firstFile.parentId, doc, firstFile.path);
      }
    } else {
      await this.createNewDocument();
    }
    this.applyTheme(this.settings.theme);
    this.setZoom(this.settings.zoom, false);
  }

  private getActiveTab(): DocumentTabState | null {
    if (!this.activeTabId) return null;
    return this.tabs.find((t) => t.tabId === this.activeTabId) ?? null;
  }

  private getCurrentExplorerFolder(): { provider: StorageProviderId; parentId: string } {
    const provider = this.settings.activeProvider;
    const crumb = this.breadcrumbs[provider];
    const parentId = crumb[crumb.length - 1]?.id ?? this.providers[provider].rootId;
    return { provider, parentId };
  }

  private openFileContentAsTab(
    provider: StorageProviderId,
    parentId: string,
    file: FileContent,
    displayPath?: string,
    options?: {
      preview?: boolean;
      isEphemeral?: boolean;
      dirty?: boolean;
      defaultMode?: EditorMode;
      docxBytes?: Uint8Array;
      docxHtml?: string;
      docxHeadings?: HeadingItem[];
    },
  ): void {
    const wantsPreview = Boolean(options?.preview);
    const wantsEphemeral = Boolean(options?.isEphemeral);
    const wantsDirty = Boolean(options?.dirty);
    const resolvedPath = displayPath ?? `${SOURCE_BADGES[provider].label}/${file.name}`;
    const existing = this.tabs.find((t) =>
      file.id ? (t.provider === provider && t.fileId === file.id) : (t.isEphemeral && t.displayPath === resolvedPath),
    );
    if (existing) {
      if (!wantsPreview && existing.isPreview) {
        existing.isPreview = false;
        this.schedulePersist();
      }
      this.activeTabId = existing.tabId;
      this.renderAll();
      return;
    }

    const text = file.text ?? '';
    const defaultMode: EditorMode = options?.defaultMode ?? (file.kind === 'markdown' ? 'wysiwyg' : 'raw');

    if (wantsPreview) {
      const prevTab = this.tabs.find((t) => t.isPreview && !t.dirty);
      if (prevTab) {
        this.wysiwyg.removeTabHistory(prevTab.tabId);
        if (prevTab.kind === 'pdf') {
          this.pdfEditorStage.disposeTab(prevTab.tabId);
        }
        prevTab.provider = provider;
        prevTab.fileId = file.id;
        prevTab.parentId = parentId;
        prevTab.name = file.name;
        prevTab.displayPath = resolvedPath;
        prevTab.kind = file.kind;
        prevTab.content = text;
        prevTab.savedContent = wantsDirty ? '' : text;
        prevTab.pdfBytes = file.kind === 'pdf' ? file.bytes : undefined;
        prevTab.docxBytes = file.kind === 'docx' ? options?.docxBytes : undefined;
        prevTab.docxHtml = file.kind === 'docx' ? options?.docxHtml : undefined;
        prevTab.docxHeadings = file.kind === 'docx' ? options?.docxHeadings : undefined;
        prevTab.dirty = wantsDirty;
        prevTab.mode = defaultMode;
        this.renderedDocxTabId = null;
        prevTab.tags = file.kind === 'markdown' ? extractAllTags(text) : [];
        prevTab.scrollRatio = 0;
        prevTab.pdfPage = 1;
        prevTab.pdfZoom = 1.2;
        prevTab.isEphemeral = wantsEphemeral;
        prevTab.isPreview = true;
        this.activeTabId = prevTab.tabId;
        this.schedulePersist();
        this.renderAll();
        return;
      }
    }

    const tab: DocumentTabState = {
      tabId: `tab-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      provider,
      fileId: file.id,
      parentId,
      name: file.name,
      displayPath: resolvedPath,
      kind: file.kind,
      content: text,
      savedContent: wantsDirty ? '' : text,
      pdfBytes: file.kind === 'pdf' ? file.bytes : undefined,
      docxBytes: file.kind === 'docx' ? options?.docxBytes : undefined,
      docxHtml: file.kind === 'docx' ? options?.docxHtml : undefined,
      docxHeadings: file.kind === 'docx' ? options?.docxHeadings : undefined,
      dirty: wantsDirty,
      mode: defaultMode,
      tags: file.kind === 'markdown' ? extractAllTags(text) : [],
      scrollRatio: 0,
      pdfPage: 1,
      pdfZoom: 1.2,
      isEphemeral: wantsEphemeral,
      isPreview: wantsPreview,
    };
    this.tabs.push(tab);
    this.activeTabId = tab.tabId;
    this.schedulePersist();
    this.renderAll();
  }

  private async createNewDocument(): Promise<void> {
    const count = this.tabs.length + 1;
    const filename = `새 문서 ${count}.md`;
    const initial = `# 새 문서 ${count}\n\n`;
    const { provider: targetProvider, parentId } = this.getCurrentExplorerFolder();

    if (
      targetProvider === 'vault'
      || !this.providers[targetProvider].isConnected()
      || (targetProvider === 'local' && !this.local.hasDirectoryHandle(parentId))
    ) {
      const vaultParent = targetProvider === 'vault' ? parentId : 'root';
      const entry = await this.vault.createFile(vaultParent, filename, initial);
      this.openFileContentAsTab(
        'vault',
        vaultParent,
        { id: entry.id, name: entry.name, mimeType: 'text/markdown; charset=utf-8', kind: 'markdown', text: initial },
        entry.path,
      );
      if (this.settings.activeProvider === 'vault') await this.refreshExplorer();
      await this.refreshVaultTagCache();
      this.toast(`보관함에 "${filename}"을 만들었습니다.`);
      return;
    }

    // For connected cloud providers or an opened local folder, create an ephemeral draft until first Save
    const tab: DocumentTabState = {
      tabId: `tab-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      provider: targetProvider,
      fileId: '',
      parentId,
      name: filename,
      displayPath: `${SOURCE_BADGES[targetProvider].label}/${filename} (미저장)`,
      kind: 'markdown',
      content: initial,
      savedContent: '',
      dirty: true,
      mode: 'wysiwyg',
      tags: [],
      scrollRatio: 0,
      pdfPage: 1,
      pdfZoom: 1.2,
      isEphemeral: true,
    };
    this.tabs.push(tab);
    this.activeTabId = tab.tabId;
    this.renderAll();
    this.wysiwyg.focus();
  }

  private async openFileOrConvertDocument(
    provider: StorageProviderId,
    parentId: string,
    file: FileContent,
    displayPath?: string,
    options?: { preview?: boolean },
  ): Promise<boolean> {
    const wantsPreview = Boolean(options?.preview);
    const sourcePath = displayPath ?? `${SOURCE_BADGES[provider].label}/${file.name}`;
    let badge = '';
    let md = '';
    let summary = '';

    if (isLegacyOfficeFilename(file.name)) {
      const ext = file.name.toLowerCase().endsWith('.doc') ? '.doc' : '.ppt';
      const alt = ext === '.doc' ? '.docx' : '.pptx';
      this.toast(
        `${ext} 구형 바이너리 형식은 웹 브라우저에서 직접 열 수 없습니다. 데스크톱 Maru Note(PDF 뷰어)로 열거나 ${alt}로 저장 후 열어 주세요.`,
        true,
      );
      return true;
    }

    if (isDocxFilename(file.name, file.mimeType) && file.bytes) {
      const existingDocx = this.tabs.find(
        (t) => t.kind === 'docx' && (file.id ? t.provider === provider && t.fileId === file.id : t.displayPath === sourcePath),
      );
      if (existingDocx) {
        if (!wantsPreview && existingDocx.isPreview) {
          existingDocx.isPreview = false;
          this.schedulePersist();
        }
        this.activeTabId = existingDocx.tabId;
        this.renderAll();
        return true;
      }
      this.toast('Word (.docx) 원본 서식 뷰어를 준비하는 중...');
      const view = await renderDocxBytesToHtml(file.bytes, file.name);
      this.renderedDocxTabId = null;
      this.openFileContentAsTab(
        provider,
        parentId,
        { id: file.id, name: file.name, mimeType: file.mimeType, kind: 'docx' },
        sourcePath,
        {
          preview: wantsPreview,
          dirty: false,
          docxBytes: file.bytes,
          docxHtml: view.html,
          docxHeadings: view.headings,
        },
      );
      const imgNote = view.imageCount > 0 ? ` · 이미지 ${view.imageCount}개` : '';
      this.toast(
        wantsPreview
          ? `미리보기 (Word 읽기 전용): ${file.name}${imgNote} — 더블클릭 또는 '탭에 고정' 시 유지`
          : `Word 원본 서식 뷰어로 열었습니다: ${file.name}${imgNote}`,
      );
      return true;
    } else if (isPptxFilename(file.name, file.mimeType) && file.bytes) {
      badge = 'PowerPoint';
      const existingPath = `${sourcePath} (${badge} 변환)`;
      const existingTab = this.tabs.find((t) => t.isEphemeral && t.displayPath === existingPath);
      if (existingTab) {
        if (!wantsPreview && existingTab.isPreview) {
          existingTab.isPreview = false;
          this.schedulePersist();
        }
        this.activeTabId = existingTab.tabId;
        this.renderAll();
        return true;
      }
      this.toast('PowerPoint (.pptx) 문서를 마크다운으로 변환하는 중...');
      const res = await importPptxBytesToMarkdown(file.bytes, file.name);
      md = res.markdown;
      summary = res.summary;
    } else if (isHtmlFilename(file.name, file.mimeType)) {
      badge = 'HTML';
      const existingPath = `${sourcePath} (${badge} 변환)`;
      const existingTab = this.tabs.find((t) => t.isEphemeral && t.displayPath === existingPath);
      if (existingTab) {
        if (!wantsPreview && existingTab.isPreview) {
          existingTab.isPreview = false;
          this.schedulePersist();
        }
        this.activeTabId = existingTab.tabId;
        this.renderAll();
        return true;
      }
      const res = importHtmlToMarkdown(file.text ?? '', file.name);
      md = res.markdown;
      summary = res.summary;
    } else if (isCsvOrTsvFilename(file.name, file.mimeType)) {
      badge = file.name.toLowerCase().endsWith('.tsv') ? 'TSV' : 'CSV';
      const existingPath = `${sourcePath} (${badge} 변환)`;
      const existingTab = this.tabs.find((t) => t.isEphemeral && t.displayPath === existingPath);
      if (existingTab) {
        if (!wantsPreview && existingTab.isPreview) {
          existingTab.isPreview = false;
          this.schedulePersist();
        }
        this.activeTabId = existingTab.tabId;
        this.renderAll();
        return true;
      }
      const res = importDelimitedTextToMarkdown(file.text ?? '', file.name);
      md = res.markdown;
      summary = res.summary;
    }

    if (badge) {
      const mdName = file.name.replace(/\.[^.]+$/, '') + '.md';
      const { provider: targetProvider, parentId: targetParent } = this.getCurrentExplorerFolder();
      const saveProvider: StorageProviderId =
        targetProvider === 'vault'
        || !this.providers[targetProvider].isConnected()
        || (targetProvider === 'local' && !this.local.hasDirectoryHandle(targetParent))
          ? 'vault'
          : targetProvider;
      const saveParent = saveProvider === targetProvider ? targetParent : 'root';
      this.openFileContentAsTab(
        saveProvider,
        saveParent,
        { id: '', name: mdName, mimeType: 'text/markdown; charset=utf-8', kind: 'markdown', text: md },
        `${sourcePath} (${badge} 변환)`,
        {
          preview: wantsPreview,
          isEphemeral: true,
          dirty: !wantsPreview,
          defaultMode: badge === 'PowerPoint' ? 'read' : undefined,
        },
      );
      this.toast(
        wantsPreview
          ? `미리보기 (${badge}): ${file.name} (${summary}) — Ctrl+S로 저장 가능`
          : `${badge} 변환 완료 (${summary}): "${mdName}" — Ctrl+S로 저장 가능`,
      );
      return true;
    }

    this.openFileContentAsTab(provider, parentId, file, displayPath, options);
    return false;
  }

  private async openLocalFiles(): Promise<void> {
    try {
      const opened = await this.local.pickFiles();
      if (opened.length === 0) return;
      let convertedAny = false;
      for (const item of opened) {
        const wasConverted = await this.openFileOrConvertDocument('local', this.local.rootId, item, `로컬/${item.name}`);
        if (wasConverted) convertedAny = true;
      }
      if (this.settings.activeProvider === 'local') {
        await this.refreshExplorer();
      }
      if (!convertedAny || opened.length > 1) {
        this.toast(`${opened.length}개 파일을 열었습니다.`);
      }
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') return;
      this.toast(err instanceof Error ? err.message : '파일을 열지 못했습니다.', true);
    }
  }

  private async saveActiveTab(): Promise<void> {
    const tab = this.getActiveTab();
    if (!tab) return;
    await this.saveTabById(tab.tabId);
  }

  private async saveTabById(tabId: string): Promise<void> {
    const tab = this.tabs.find((t) => t.tabId === tabId);
    if (!tab || tab.kind === 'compare') return;
    if (tab.kind === 'docx') {
      this.toast('Word 원본 서식 뷰어는 읽기 전용입니다. 상단 [인쇄 / PDF 저장] 또는 [MD로 변환]을 이용해 주세요.');
      return;
    }
    if (tab.kind === 'pdf') {
      if (this.activeTabId === tab.tabId) {
        await this.pdfEditorStage.saveCurrent();
      } else if (tab.pdfBytes) {
        const provider = this.providers[tab.provider];
        await provider.saveFile(tab.fileId, tab.pdfBytes, 'application/pdf');
        this.toast('PDF 파일을 저장했습니다.');
      }
      return;
    }

    const provider = this.providers[tab.provider];
    try {
      let entry: FileEntry;
      if (tab.isEphemeral || !tab.fileId) {
        const prompted = window.prompt('저장할 파일 이름을 입력하세요:', tab.name);
        if (!prompted) return;
        const saveParentId =
          (this.settings.activeProvider === tab.provider ? this.getCurrentExplorerFolder().parentId : tab.parentId)
          || provider.rootId;
        entry = await provider.createFile(saveParentId, prompted.trim(), tab.content);
        tab.parentId = saveParentId;
        tab.fileId = entry.id;
        tab.name = entry.name;
        tab.displayPath = entry.path ?? `${SOURCE_BADGES[tab.provider].label}/${entry.name}`;
        tab.isEphemeral = false;
      } else {
        entry = await provider.saveFile(tab.fileId, tab.content);
        tab.displayPath = entry.path ?? tab.displayPath;
      }
      tab.savedContent = tab.content;
      tab.dirty = false;
      tab.isPreview = false;
      this.renderTabs();
      this.renderStatusBar();
      this.schedulePersist();
      if (tab.provider === 'vault') await this.refreshVaultTagCache();
      if (this.settings.activeProvider === tab.provider) await this.refreshExplorer();
      this.toast(`저장됨: ${tab.name}`);
    } catch (err) {
      this.toast(err instanceof Error ? err.message : '저장에 실패했습니다.', true);
    }
  }

  private closeTab(tabId: string): void {
    const idx = this.tabs.findIndex((t) => t.tabId === tabId);
    if (idx === -1) return;
    const tab = this.tabs[idx];
    if (tab.dirty && !window.confirm(`"${tab.name}"에 저장하지 않은 변경 사항이 있습니다. 닫을까요?`)) {
      return;
    }
    this.tabs.splice(idx, 1);
    this.wysiwyg.removeTabHistory(tabId);
    this.pdfEditorStage.disposeTab(tabId);
    if (this.activeTabId === tabId) {
      this.activeTabId = this.tabs[Math.min(idx, this.tabs.length - 1)]?.tabId ?? null;
    }
    this.schedulePersist();
    this.renderAll();
  }

  private closeAllTabs(): void {
    const hasDirty = this.tabs.some((t) => t.dirty);
    if (hasDirty && !window.confirm('저장하지 않은 문서가 있습니다. 모든 탭을 닫을까요?')) {
      return;
    }
    this.pdfEditorStage.disposeAll();
    this.wysiwyg.clearAllHistory();
    this.tabs = [];
    this.activeTabId = null;
    this.schedulePersist();
    this.renderAll();
  }

  private applyFormat(action: string): void {
    const tab = this.getActiveTab();
    if (!tab || tab.kind !== 'markdown' || tab.mode === 'read') return;
    if (tab.mode === 'wysiwyg') {
      this.wysiwyg.applyFormat(action);
      return;
    }
    switch (action) {
      case 'undo':
        document.execCommand('undo');
        break;
      case 'redo':
        document.execCommand('redo');
        break;
      case 'h1':
        prefixSelectedLines(this.editorEl, '# ');
        break;
      case 'h2':
        prefixSelectedLines(this.editorEl, '## ');
        break;
      case 'h3':
        prefixSelectedLines(this.editorEl, '### ');
        break;
      case 'bold':
        wrapSelection(this.editorEl, '**', '**', '굵은 텍스트');
        break;
      case 'italic':
        wrapSelection(this.editorEl, '*', '*', '기울임');
        break;
      case 'strike':
        wrapSelection(this.editorEl, '~~', '~~', '취소선');
        break;
      case 'underline':
        wrapSelection(this.editorEl, '<u>', '</u>', '밑줄');
        break;
      case 'highlight':
        wrapSelection(this.editorEl, '==', '==', '강조');
        break;
      case 'code':
        wrapSelection(this.editorEl, '`', '`', 'code');
        break;
      case 'codeBlock':
        insertBlockSnippet(this.editorEl, '```\n코드를 입력하세요\n```');
        break;
      case 'quote':
        prefixSelectedLines(this.editorEl, '> ');
        break;
      case 'ul':
        prefixSelectedLines(this.editorEl, '- ');
        break;
      case 'ol':
        prefixSelectedLines(this.editorEl, '1. ');
        break;
      case 'task':
        prefixSelectedLines(this.editorEl, '- [ ] ');
        break;
      case 'table':
        insertBlockSnippet(this.editorEl, '| 항목 | 내용 | 비고 |\n| --- | --- | --- |\n| 1 | 예시 |  |');
        break;
      case 'link':
        wrapSelection(this.editorEl, '[', '](https://)', '링크 텍스트');
        break;
      case 'clear':
        clearSelectionFormatting(this.editorEl);
        break;
      default:
        break;
    }
    this.updateRawBackdrop(tab);
  }

  private cycleTheme(): void {
    const order: ThemeName[] = ['light', 'sepia', 'dark'];
    const next = order[(order.indexOf(this.settings.theme) + 1) % order.length];
    this.applyTheme(next);
    this.schedulePersist();
  }

  private applyTheme(theme: ThemeName): void {
    this.settings.theme = theme;
    document.documentElement.setAttribute('data-theme', theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', theme === 'dark' ? '#181A1F' : theme === 'sepia' ? '#EFE6D5' : '#2563EB');
    }
    const label = theme === 'light' ? '라이트' : theme === 'sepia' ? '세피아' : '다크';
    const icon = theme === 'light' ? 'sun' : theme === 'sepia' ? 'book' : 'moon';
    this.themeBtnEl.innerHTML = `${iconSvg(icon, 17)}<span class="hide-narrow">${label}</span>`;
  }

  private setZoom(next: number, persist = true): void {
    const clamped = Math.max(0.6, Math.min(2.0, Math.round(next * 10) / 10));
    this.settings.zoom = clamped;
    document.documentElement.style.setProperty('--doc-zoom', String(clamped));
    this.statusZoomEl.textContent = `${Math.round(clamped * 100)}%`;
    requestAnimationFrame(() => this.syncBackdropGeometry());
    if (persist) this.schedulePersist();
  }

  private toggleFocusMode(): void {
    this.focusMode = !this.focusMode;
    this.shellEl.classList.toggle('is-focus', this.focusMode);
  }

  private applySidebarVisibility(): void {
    this.sidebarEl.classList.toggle('is-closed', !this.settings.sidebarOpen);
    this.sidebarBackdropEl.classList.toggle('is-hidden', !this.settings.sidebarOpen);
  }

  private toggleFindBar(force?: boolean): void {
    const tab = this.getActiveTab();
    if (tab?.kind === 'pdf' && force !== false) {
      this.pdfEditorStage.openSearchBar();
      return;
    }
    const show = force ?? this.findBarEl.classList.contains('is-hidden');
    this.findBarEl.classList.toggle('is-hidden', !show);
    if (show) {
      this.findInputEl.focus();
      this.findInputEl.select();
      this.updateFindCount();
    }
  }

  private updateFindCount(): void {
    const needle = this.findInputEl.value;
    if (!needle) {
      this.findMetaEl.textContent = '0건';
      return;
    }
    const hay = this.editorEl.value.toLowerCase();
    const low = needle.toLowerCase();
    let count = 0;
    let pos = 0;
    while ((pos = hay.indexOf(low, pos)) !== -1) {
      count += 1;
      pos += low.length;
    }
    this.findMetaEl.textContent = `${count}건`;
  }

  private findNext(dir: 1 | -1): void {
    const needle = this.findInputEl.value;
    if (!needle) return;
    const activeTab = this.getActiveTab();
    if (activeTab && activeTab.kind === 'markdown' && activeTab.mode === 'wysiwyg') {
      activeTab.mode = 'raw';
      this.renderModeSwitch();
      this.renderMainWorkspace();
    }
    const text = this.editorEl.value.toLowerCase();
    const low = needle.toLowerCase();
    const start =
      dir === 1
        ? (this.lastFindIdx >= 0 ? this.lastFindIdx + low.length : this.editorEl.selectionEnd)
        : Math.max(0, (this.lastFindIdx > 0 ? this.lastFindIdx : this.editorEl.selectionStart) - 1);
    let idx = dir === 1 ? text.indexOf(low, start) : text.lastIndexOf(low, start);
    if (idx === -1) {
      idx = dir === 1 ? text.indexOf(low, 0) : text.lastIndexOf(low, text.length);
    }
    if (idx === -1) {
      this.toast('찾는 내용이 없습니다.');
      return;
    }
    this.lastFindIdx = idx;
    this.editorEl.focus();
    this.editorEl.setSelectionRange(idx, idx + needle.length);
  }

  private replaceCurrent(): void {
    const needle = this.findInputEl.value;
    if (!needle) return;
    const activeTab = this.getActiveTab();
    if (activeTab && activeTab.kind === 'markdown' && activeTab.mode === 'wysiwyg') {
      this.findNext(1);
      return;
    }
    const sel = this.editorEl.value.slice(this.editorEl.selectionStart, this.editorEl.selectionEnd);
    if (sel.toLowerCase() === needle.toLowerCase()) {
      this.editorEl.setRangeText(this.replaceInputEl.value, this.editorEl.selectionStart, this.editorEl.selectionEnd, 'end');
      this.editorEl.dispatchEvent(new Event('input', { bubbles: true }));
    }
    this.findNext(1);
    this.updateFindCount();
  }

  private replaceAll(): void {
    const needle = this.findInputEl.value;
    if (!needle) return;
    const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const re = new RegExp(escaped, 'gi');
    const next = this.editorEl.value.replace(re, this.replaceInputEl.value);
    if (next !== this.editorEl.value) {
      this.editorEl.value = next;
      this.editorEl.dispatchEvent(new Event('input', { bubbles: true }));
      const activeTab = this.getActiveTab();
      if (activeTab && activeTab.kind === 'markdown' && activeTab.mode === 'wysiwyg') {
        this.wysiwyg.loadDocument(activeTab.tabId, next, true);
      }
      this.toast('모두 바꾸었습니다.');
      this.updateFindCount();
    }
  }

  private schedulePreviewRefresh(): void {
    if (this.previewTimer !== null) window.clearTimeout(this.previewTimer);
    this.previewTimer = window.setTimeout(() => {
      this.renderPreview();
      if (this.settings.sidebarTab === 'toc') this.renderSidebar();
    }, 90);
  }

  private schedulePersist(): void {
    if (this.persistTimer !== null) window.clearTimeout(this.persistTimer);
    this.persistTimer = window.setTimeout(() => {
      const payload: PersistedSession = {
        tabs: this.tabs
          .filter((t) => t.kind !== 'pdf' && t.kind !== 'docx' && t.kind !== 'compare')
          .map((t) => ({
            tabId: t.tabId,
            provider: t.provider,
            fileId: t.fileId,
            parentId: t.parentId,
            name: t.name,
            displayPath: t.displayPath,
            kind: t.kind,
            content: t.content,
            savedContent: t.savedContent,
            dirty: t.dirty,
            mode: t.mode,
            isEphemeral: t.isEphemeral,
            isPreview: t.isPreview,
          })),
        activeTabId: this.activeTabId,
        settings: this.settings,
      };
      void this.vault.saveSession(payload);
    }, 350);
  }

  private renderAll(): void {
    this.applySidebarVisibility();
    this.renderModeSwitch();
    this.renderMainWorkspace();
    this.renderDocTagBar();
    this.renderTabs();
    this.renderSidebar();
    this.renderStatusBar();
    this.updateCloudDot();
  }

  private updateCloudDot(): void {
    const anyConnected = this.gdrive.isConnected() || this.onedrive.isConnected() || this.dropbox.isConnected();
    this.cloudDotEl.classList.toggle('connected', anyConnected);
  }

  private renderModeSwitch(): void {
    const tab = this.getActiveTab();
    if (!tab) {
      this.modeSwitchEl.innerHTML = `<span style="padding:0 10px;font-size:12px;color:var(--muted);font-weight:600;">Maru Note</span>`;
      return;
    }
    if (tab.kind === 'compare') {
      this.modeSwitchEl.innerHTML = `<span style="padding:0 10px;font-size:12px;color:#7C3AED;font-weight:700;">문서 비교</span>`;
      return;
    }
    if (tab.kind === 'pdf') {
      this.modeSwitchEl.innerHTML = `<span style="padding:0 10px;font-size:12px;color:var(--accent);font-weight:700;">PDF 편집기</span>`;
      return;
    }
    if (tab.kind === 'docx') {
      this.modeSwitchEl.innerHTML = `<span style="padding:0 10px;font-size:12px;color:#2563EB;font-weight:700;">Word 뷰어 (읽기 전용)</span>`;
      return;
    }
    const modes: Array<{ id: EditorMode; label: string }> =
      tab.kind === 'markdown'
        ? [
            { id: 'wysiwyg', label: '편집' },
            { id: 'split', label: '분할' },
            { id: 'raw', label: '원문' },
            { id: 'read', label: '읽기' },
          ]
        : [
            { id: 'raw', label: '편집' },
            { id: 'read', label: '읽기' },
          ];
    if (tab.kind !== 'markdown' && (tab.mode === 'split' || tab.mode === 'wysiwyg')) tab.mode = 'raw';
    this.modeSwitchEl.innerHTML = modes
      .map(
        (m) =>
          `<button type="button" class="mode-btn ${tab.mode === m.id ? 'is-active' : ''}" data-mode="${m.id}" role="tab" aria-selected="${tab.mode === m.id}">${m.label}</button>`,
      )
      .join('');
    this.modeSwitchEl.querySelectorAll<HTMLButtonElement>('[data-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextMode = btn.dataset.mode as EditorMode;
        tab.mode = nextMode;
        this.renderModeSwitch();
        this.renderMainWorkspace();
        this.schedulePersist();
      });
    });
  }

  private renderMainWorkspace(): void {
    const tab = this.getActiveTab();
    const showRibbon = Boolean(tab && tab.kind === 'markdown' && tab.mode !== 'read');
    this.formatRibbonEl.classList.toggle('is-hidden', !showRibbon);

    if (!tab) {
      this.editorStageEl.classList.remove('is-hidden', 'is-split');
      this.pdfStageEl.classList.add('is-hidden');
      this.docxStageEl.classList.add('is-hidden');
      this.compareStageEl.classList.add('is-hidden');
      this.paneWysiwygEl.classList.add('is-hidden');
      this.paneEditorEl.classList.add('is-hidden');
      this.splitDividerEl.classList.add('is-hidden');
      this.panePreviewEl.classList.remove('is-hidden');
      this.previewContentEl.innerHTML = `
        <div class="empty-state" style="min-height:55vh;">
          ${APP_LOGO_SVG}
          <h2 style="margin:6px 0 2px;font-size:18px;border:none;color:var(--text);">열린 문서가 없습니다</h2>
          <p style="margin:0;">${this.appleDevice ? '새 문서를 작성하거나, 기기·iCloud 및 클라우드 저장소에서 파일을 열어 보세요.' : '새 문서를 작성하거나, 로컬 및 클라우드 저장소에서 파일을 열어 보세요.'}</p>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <button type="button" class="small-btn accent" id="empty-new-btn">+ 새 문서</button>
            <button type="button" class="small-btn" id="empty-open-btn">파일 열기</button>
          </div>
        </div>
      `;
      this.previewContentEl.querySelector('#empty-new-btn')?.addEventListener('click', () => void this.createNewDocument());
      this.previewContentEl.querySelector('#empty-open-btn')?.addEventListener('click', () => void this.openLocalFiles());
      return;
    }

    if (tab.kind === 'compare' && tab.compareData) {
      this.editorStageEl.classList.add('is-hidden');
      this.pdfStageEl.classList.add('is-hidden');
      this.docxStageEl.classList.add('is-hidden');
      this.docTagBarEl.classList.add('is-hidden');
      this.compareStageEl.classList.remove('is-hidden');
      this.compareView.render(tab.compareData);
      return;
    }

    if (tab.kind === 'pdf') {
      this.editorStageEl.classList.add('is-hidden');
      this.compareStageEl.classList.add('is-hidden');
      this.docxStageEl.classList.add('is-hidden');
      this.pdfStageEl.classList.remove('is-hidden');
      void this.pdfEditorStage.render(tab);
      return;
    }

    if (tab.kind === 'docx') {
      this.editorStageEl.classList.add('is-hidden');
      this.compareStageEl.classList.add('is-hidden');
      this.pdfStageEl.classList.add('is-hidden');
      this.docxStageEl.classList.remove('is-hidden');
      this.renderDocxViewer(tab);
      return;
    }

    this.compareStageEl.classList.add('is-hidden');
    this.pdfStageEl.classList.add('is-hidden');
    this.docxStageEl.classList.add('is-hidden');
    this.editorStageEl.classList.remove('is-hidden');
    this.editorStageEl.classList.toggle('is-split', tab.mode === 'split');

    const isWysiwyg = tab.kind === 'markdown' && tab.mode === 'wysiwyg';
    this.paneWysiwygEl.classList.toggle('is-hidden', !isWysiwyg);
    this.paneEditorEl.classList.toggle('is-hidden', isWysiwyg || tab.mode === 'read');
    this.splitDividerEl.classList.toggle('is-hidden', tab.mode !== 'split');
    this.panePreviewEl.classList.toggle('is-hidden', isWysiwyg || tab.mode === 'raw');

    if (this.editorEl.value !== tab.content) {
      this.editorEl.value = tab.content;
    }
    if (isWysiwyg) {
      this.wysiwyg.loadDocument(tab.tabId, tab.content);
    } else {
      if (tab.mode !== 'read') {
        this.updateRawBackdrop(tab);
      }
      if (tab.mode !== 'raw') {
        this.renderPreview();
      }
    }
    this.updateCursorStatus();
    this.updateStatsStatus();
  }

  private updateRawBackdrop(tab?: DocumentTabState | null): void {
    if (this.paneEditorEl.classList.contains('is-hidden')) return;
    const activeTab = tab ?? this.getActiveTab();
    if (!activeTab || (activeTab.kind !== 'markdown' && activeTab.kind !== 'code')) {
      this.editorBackdropEl.innerHTML = '';
      this.editorEl.classList.remove('has-backdrop');
      this.editorCodeWrapEl.classList.add('no-gutter');
      return;
    }
    if (activeTab.content.length > 120_000) {
      this.editorBackdropEl.innerHTML = '';
      this.editorEl.classList.remove('has-backdrop');
      this.editorCodeWrapEl.classList.add('no-gutter');
      return;
    }
    this.editorEl.classList.add('has-backdrop');
    this.editorCodeWrapEl.classList.remove('no-gutter');
    this.editorBackdropEl.innerHTML = highlightRawDocumentLines(activeTab.content, activeTab.name, activeTab.kind);
    this.syncBackdropGeometry();
  }

  private syncBackdropGeometry(): void {
    if (this.paneEditorEl.classList.contains('is-hidden')) return;
    if (this.editorEl.clientWidth > 0) {
      this.editorBackdropEl.style.width = `${this.editorEl.clientWidth}px`;
    }
    this.editorBackdropEl.scrollTop = this.editorEl.scrollTop;
    this.editorBackdropEl.scrollLeft = this.editorEl.scrollLeft;
  }

  private renderPreview(): void {
    const tab = this.getActiveTab();
    if (!tab || tab.kind === 'pdf' || tab.kind === 'docx' || tab.kind === 'compare') return;
    if (tab.kind === 'markdown') {
      this.previewContentEl.innerHTML = renderMarkdownHtml(tab.content);
    } else {
      const lang = getCodeLanguageLabel(tab.name);
      this.previewContentEl.innerHTML = `<span class="code-lang-banner">${escapeHtml(lang)}</span><pre class="code-read-view">${highlightCodeHtml(tab.content, tab.name)}</pre>`;
    }
  }

  private async convertActivePdfToMarkdown(): Promise<void> {
    const tab = this.getActiveTab();
    if (!tab || tab.kind !== 'pdf' || !tab.pdfBytes) return;
    try {
      this.toast('PDF를 마크다운으로 변환하는 중...');
      const md = await extractPdfToMarkdown(tab.pdfBytes, tab.name);
      const mdName = tab.name.replace(/\.pdf$/i, '') + '.md';
      const vaultParent = this.settings.activeProvider === 'vault' ? this.getCurrentExplorerFolder().parentId : 'root';
      const entry = await this.vault.createFile(vaultParent, mdName, md);
      this.openFileContentAsTab(
        'vault',
        vaultParent,
        { id: entry.id, name: entry.name, mimeType: 'text/markdown; charset=utf-8', kind: 'markdown', text: md },
        entry.path,
      );
      await this.refreshVaultTagCache();
      this.toast(`"${mdName}"(으)로 변환하여 열었습니다.`);
    } catch (err) {
      this.toast(err instanceof Error ? err.message : 'PDF 변환에 실패했습니다.', true);
    }
  }

  private renderDocxViewer(tab: DocumentTabState): void {
    if (this.renderedDocxTabId === tab.tabId && this.docxStageEl.querySelector('.docx-sheet')) {
      return;
    }
    this.renderedDocxTabId = tab.tabId;
    this.docxStageEl.innerHTML = `
      <div class="docx-toolbar">
        <div class="docx-toolbar-badge">Word 원본 서식 뷰어 (읽기 전용)</div>
        <div class="docx-toolbar-actions">
          <button type="button" class="small-btn" id="btn-docx-print">${iconSvg('printer', 14)} 인쇄 / PDF 저장</button>
          <button type="button" class="small-btn accent" id="btn-docx-to-md">MD로 변환</button>
        </div>
      </div>
      <div class="docx-scroll" id="docx-scroll">${tab.docxHtml ?? '<article class="docx-sheet"><p class="docx-p">내용이 없습니다.</p></article>'}</div>
    `;
    this.docxStageEl.querySelector('#btn-docx-print')?.addEventListener('click', () => {
      window.print();
    });
    this.docxStageEl.querySelector('#btn-docx-to-md')?.addEventListener('click', () => {
      void this.convertActiveDocxToMarkdown();
    });
  }

  private async convertActiveDocxToMarkdown(): Promise<void> {
    const tab = this.getActiveTab();
    if (!tab || tab.kind !== 'docx' || !tab.docxBytes) return;
    try {
      this.toast('Word (.docx) 문서를 마크다운으로 변환하는 중...');
      const md = await importDocxBytesToMarkdown(tab.docxBytes, tab.name);
      const mdName = tab.name.replace(/\.docx$/i, '') + '.md';
      const { provider: targetProvider, parentId: targetParent } = this.getCurrentExplorerFolder();
      const saveProvider: StorageProviderId =
        targetProvider === 'vault'
        || !this.providers[targetProvider].isConnected()
        || (targetProvider === 'local' && !this.local.hasDirectoryHandle(targetParent))
          ? 'vault'
          : targetProvider;
      const saveParent = saveProvider === targetProvider ? targetParent : 'root';
      this.openFileContentAsTab(
        saveProvider,
        saveParent,
        { id: '', name: mdName, mimeType: 'text/markdown; charset=utf-8', kind: 'markdown', text: md },
        `${tab.displayPath} (Word 변환)`,
        { isEphemeral: true, dirty: true },
      );
      this.toast(`"${mdName}"(으)로 변환하여 열었습니다. Ctrl+S로 저장 가능`);
    } catch (err) {
      this.toast(err instanceof Error ? err.message : 'Word 문서 변환에 실패했습니다.', true);
    }
  }

  private renderDocTagBar(): void {
    const tab = this.getActiveTab();
    if (!tab || tab.kind === 'compare') {
      this.docTagBarEl.classList.add('is-hidden');
      return;
    }
    if (tab.kind !== 'markdown') {
      if (!tab.isPreview) {
        this.docTagBarEl.classList.add('is-hidden');
        return;
      }
      this.docTagBarEl.classList.remove('is-hidden');
      this.docTagBarEl.innerHTML = `<span style="font-size:11.5px;color:var(--muted);">미리보기 탭 — 편집하거나 고정하면 유지됩니다</span><div style="margin-left:auto;display:inline-flex;align-items:center;gap:5px;"><button type="button" class="small-btn accent" id="btn-pin-preview-tab" style="height:22px;padding:0 8px;font-size:11px;display:inline-flex;align-items:center;gap:3px;">${iconSvg('pin', 12)} 탭에 고정</button></div>`;
      this.docTagBarEl.querySelector('#btn-pin-preview-tab')?.addEventListener('click', () => {
        tab.isPreview = false;
        this.renderDocTagBar();
        this.renderTabs();
        this.schedulePersist();
        this.toast('탭에 고정했습니다.');
      });
      return;
    }
    this.docTagBarEl.classList.remove('is-hidden');
    const fmTags = parseFrontmatter(tab.content).tags;
    const allTags = extractAllTags(tab.content);
    const chips = allTags
      .map((tag) => {
        const isFm = fmTags.includes(tag);
        return `<span class="tag-chip">#${escapeHtml(tag)}${
          isFm ? `<button type="button" class="tag-chip-remove" data-rm-tag="${escapeHtml(tag)}" title="태그 삭제">×</button>` : ''
        }</span>`;
      })
      .join('');
    const pinBtn = tab.isPreview
      ? `<button type="button" class="small-btn accent" id="btn-pin-preview-tab" style="height:22px;padding:0 8px;font-size:11px;display:inline-flex;align-items:center;gap:3px;">${iconSvg('pin', 12)} 탭에 고정</button>`
      : '';
    const compareDraftBtn = tab.dirty
      ? `<button type="button" class="small-btn" id="btn-tagbar-compare-draft" style="height:22px;padding:0 8px;font-size:11px;">원문 비교</button>`
      : '';
    const reportBtn = `<button type="button" class="small-btn" id="btn-tagbar-hash-report" style="height:22px;padding:0 7px;font-size:11px;display:inline-flex;align-items:center;gap:3px;" title="문서별 태그 · 해시 요약">${iconSvg('hash', 12)} 요약</button>`;
    const rightGroup = `<div style="margin-left:auto;display:inline-flex;align-items:center;gap:5px;">${pinBtn}${compareDraftBtn}${reportBtn}</div>`;
    this.docTagBarEl.innerHTML = `${iconSvg('tag', 13)}${chips}<input type="text" class="doc-tag-input" id="doc-tag-input" placeholder="+ 태그 입력" />${rightGroup}`;

    this.docTagBarEl.querySelector('#btn-pin-preview-tab')?.addEventListener('click', () => {
      tab.isPreview = false;
      this.renderDocTagBar();
      this.renderTabs();
      this.schedulePersist();
      this.toast('탭에 고정했습니다.');
    });

    this.docTagBarEl.querySelector('#btn-tagbar-compare-draft')?.addEventListener('click', () => {
      this.openDraftCompareForActiveTab();
    });

    this.docTagBarEl.querySelector('#btn-tagbar-hash-report')?.addEventListener('click', () => {
      void this.openTagHashReportModal();
    });

    this.docTagBarEl.querySelectorAll<HTMLButtonElement>('[data-rm-tag]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const rm = btn.dataset.rmTag ?? '';
        const next = parseFrontmatter(tab.content).tags.filter((t) => t !== rm);
        tab.content = setFrontmatterTags(tab.content, next);
        tab.dirty = tab.content !== tab.savedContent;
        if (tab.isPreview) tab.isPreview = false;
        tab.tags = extractAllTags(tab.content);
        this.editorEl.value = tab.content;
        this.updateRawBackdrop(tab);
        this.renderDocTagBar();
        this.renderTabs();
        this.schedulePersist();
      });
    });

    const input = this.docTagBarEl.querySelector<HTMLInputElement>('#doc-tag-input');
    input?.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const normalized = normalizeTag(input.value);
      if (!normalized) return;
      const next = Array.from(new Set([...parseFrontmatter(tab.content).tags, normalized]));
      tab.content = setFrontmatterTags(tab.content, next);
      tab.dirty = tab.content !== tab.savedContent;
      if (tab.isPreview) tab.isPreview = false;
      tab.tags = extractAllTags(tab.content);
      this.editorEl.value = tab.content;
      this.updateRawBackdrop(tab);
      this.renderDocTagBar();
      this.renderTabs();
      this.schedulePersist();
    });
  }

  private renderTabs(): void {
    const html = this.tabs
      .map((t) => {
        const isCompare = t.kind === 'compare';
        const src = isCompare ? '비교' : SOURCE_BADGES[t.provider].short;
        const srcTitle = isCompare ? '문서 비교' : SOURCE_BADGES[t.provider].label;
        const active = t.tabId === this.activeTabId ? 'is-active' : '';
        const previewCls = t.isPreview ? 'is-preview' : '';
        const label = t.isPreview ? `[미리보기] ${t.name}` : t.name;
        const titleAttr = t.isPreview
          ? `${t.displayPath} — 더블클릭하거나 '탭에 고정'·편집 시 고정됩니다`
          : t.displayPath;
        return `
          <div class="tab-item ${active} ${isCompare ? 'is-compare' : ''} ${previewCls}" data-tab-id="${t.tabId}" role="tab" aria-selected="${Boolean(active)}">
            <span class="tab-src ${isCompare ? 'is-compare' : ''}" title="${srcTitle}">${src}</span>
            <span class="tab-title" title="${escapeHtml(titleAttr)}">${escapeHtml(label)}</span>
            ${t.dirty ? '<span class="tab-dirty" title="저장되지 않은 변경"></span>' : ''}
            <button type="button" class="tab-close" data-close-tab="${t.tabId}" title="탭 닫기" aria-label="${escapeHtml(t.name)} 닫기">×</button>
          </div>
        `;
      })
      .join('');
    this.tabsScrollEl.innerHTML = `${html}<button type="button" class="tab-add-btn" id="btn-tab-add" title="새 탭 (Ctrl+N)" aria-label="새 탭 추가">${iconSvg('plus', 16)}</button>`;

    this.tabsScrollEl.querySelectorAll<HTMLElement>('[data-tab-id]').forEach((el) => {
      el.addEventListener('click', (e) => {
        if ((e.target as HTMLElement).closest('[data-close-tab]')) return;
        this.activeTabId = el.dataset.tabId ?? null;
        this.renderAll();
      });
      el.addEventListener('dblclick', (e) => {
        if ((e.target as HTMLElement).closest('[data-close-tab]')) return;
        const tab = this.tabs.find((t) => t.tabId === el.dataset.tabId);
        if (tab && tab.isPreview) {
          tab.isPreview = false;
          this.renderDocTagBar();
          this.renderTabs();
          this.schedulePersist();
          this.toast('탭에 고정했습니다.');
        }
      });
    });
    this.tabsScrollEl.querySelectorAll<HTMLButtonElement>('[data-close-tab]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.closeTab(btn.dataset.closeTab ?? '');
      });
    });
    this.tabsScrollEl.querySelector('#btn-tab-add')?.addEventListener('click', () => void this.createNewDocument());
  }

  private renderSidebar(): void {
    this.sidebarEl.querySelectorAll<HTMLButtonElement>('[data-sidebar-tab]').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.sidebarTab === this.settings.sidebarTab);
    });

    if (this.settings.sidebarTab === 'toc') {
      this.renderTocSidebar();
    } else if (this.settings.sidebarTab === 'tags') {
      this.renderTagsSidebar();
    } else {
      this.renderFilesSidebar();
    }
  }

  private renderTocSidebar(): void {
    const tab = this.getActiveTab();
    if (tab?.kind === 'docx') {
      const headings = tab.docxHeadings ?? [];
      if (headings.length === 0) {
        this.sidebarBodyEl.innerHTML = `<div class="empty-state">이 Word 문서에는<br/>제목 스타일이 없습니다.</div>`;
        return;
      }
      this.sidebarBodyEl.innerHTML = `<div class="toc-list">${headings
        .map(
          (h) =>
            `<button type="button" class="toc-item lvl-${Math.min(4, h.level)}" data-docx-toc-id="${escapeHtml(h.id)}">${escapeHtml(h.text)}</button>`,
        )
        .join('')}</div>`;
      this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-docx-toc-id]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const id = btn.dataset.docxTocId ?? '';
          const target = this.docxStageEl.querySelector<HTMLElement>(`#${CSS.escape(id)}`);
          target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
          if (window.innerWidth < 960) {
            this.settings.sidebarOpen = false;
            this.applySidebarVisibility();
          }
        });
      });
      return;
    }
    if (!tab || tab.kind !== 'markdown') {
      this.sidebarBodyEl.innerHTML = `<div class="empty-state">마크다운 문서를 열면<br/>목차가 여기에 표시됩니다.</div>`;
      return;
    }
    const headings = extractHeadings(tab.content);
    if (headings.length === 0) {
      this.sidebarBodyEl.innerHTML = `<div class="empty-state">문서에 제목(<code>#</code>)이 아직 없습니다.</div>`;
      return;
    }
    this.sidebarBodyEl.innerHTML = `<div class="toc-list">${headings
      .map(
        (h) =>
          `<button type="button" class="toc-item lvl-${h.level}" data-toc-id="${h.id}" data-toc-line="${h.line}">${escapeHtml(h.text)}</button>`,
      )
      .join('')}</div>`;
    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-toc-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = btn.dataset.tocId ?? '';
        const line = Number(btn.dataset.tocLine ?? '0');
        if (tab.kind === 'markdown' && tab.mode === 'wysiwyg') {
          this.wysiwyg.scrollToHeading(id);
        } else {
          const target = this.previewContentEl.querySelector<HTMLElement>(`#${CSS.escape(id)}`);
          if (target && tab.mode !== 'raw') {
            target.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
          if (tab.mode !== 'read') {
            const lines = tab.content.split('\n');
            const offset = lines.slice(0, line).join('\n').length + (line > 0 ? 1 : 0);
            this.editorEl.focus();
            this.editorEl.setSelectionRange(offset, offset);
            const ratio = line / Math.max(1, lines.length);
            this.editorEl.scrollTop = Math.max(0, ratio * this.editorEl.scrollHeight - 60);
          }
        }
        if (window.innerWidth < 960) {
          this.settings.sidebarOpen = false;
          this.applySidebarVisibility();
        }
      });
    });
  }

  private renderFilesSidebar(): void {
    const providerIds: StorageProviderId[] = ['vault', 'local', 'gdrive', 'onedrive', 'dropbox'];
    const activeId = this.settings.activeProvider;
    const provider = this.providers[activeId];
    const connected = provider.isConnected();
    const crumbs = this.breadcrumbs[activeId];

    const pills = providerIds
      .map((id) => {
        const p = this.providers[id];
        const isConn = p.isConnected();
        return `<button type="button" class="provider-pill ${id === activeId ? 'is-active' : ''}" data-provider="${id}">
          <span class="cloud-dot ${isConn ? 'connected' : ''}"></span>
          ${p.shortLabel}
        </button>`;
      })
      .join('');

    const crumbHtml = crumbs
      .map(
        (c, i) =>
          `${i > 0 ? '<span>/</span>' : ''}<button type="button" data-crumb-idx="${i}">${escapeHtml(c.name)}</button>`,
      )
      .join('');

    const favSectionHtml =
      this.explorerMeta.favorites.length > 0
        ? `<div class="fav-section">
            <div class="fav-title">${iconSvg('starFilled', 12)} 즐겨찾기</div>
            <div class="fav-list">
              ${this.explorerMeta.favorites
                .map(
                  (f) => `<div class="fav-chip">
                    <button type="button" style="display:flex;align-items:center;gap:5px;flex:1;min-width:0;text-align:left;" data-fav-open-key="${escapeHtml(f.key)}" title="${escapeHtml((f.path ?? f.name) + (f.isFolder ? '' : '\n클릭: 미리보기 · 더블클릭 또는 \'열기\': 탭 고정'))}">
                      ${iconSvg(f.isFolder ? 'folder' : 'file', 13)}
                      <span class="fav-chip-name">${escapeHtml(f.name)}</span>
                    </button>
                    ${
                      f.isFolder
                        ? ''
                        : `<button type="button" class="entry-open-btn" style="height:20px;padding:0 5px;font-size:10.5px;" data-fav-pin-key="${escapeHtml(f.key)}" title="탭에 고정하여 열기">열기</button>`
                    }
                    <button type="button" class="entry-act-btn" style="width:20px;height:20px;" data-fav-rm-key="${escapeHtml(f.key)}" title="즐겨찾기 해제">×</button>
                  </div>`,
                )
                .join('')}
            </div>
          </div>`
        : '';

    let bodyHtml = '';
    if (!connected) {
      bodyHtml = `
        <div class="empty-state">
          ${iconSvg('cloud', 28)}
          <div><strong>${escapeHtml(provider.label)}</strong>이(가) 아직 연결되지 않았습니다.</div>
          <button type="button" class="small-btn accent" id="btn-sidebar-connect">연결 설정 열기</button>
        </div>
      `;
    } else if (this.explorerLoading) {
      bodyHtml = `<div class="empty-state">불러오는 중...</div>`;
    } else if (this.explorerError) {
      bodyHtml = `<div class="empty-state" style="color:var(--danger);">${escapeHtml(this.explorerError)}<button type="button" class="small-btn" id="btn-exp-retry">다시 시도</button></div>`;
    } else {
      const localBtns =
        activeId === 'local'
          ? `<div style="display:flex;gap:6px;margin-bottom:8px;">
              <button type="button" class="small-btn accent" style="flex:1;" id="btn-local-pick-files">${this.appleDevice ? '파일 열기 (기기·iCloud)' : '파일 열기'}</button>
              ${this.local.hasDirectoryPicker() ? `<button type="button" class="small-btn" id="btn-local-pick-dir">${this.appleDevice ? '폴더' : '폴더 열기'}</button>` : ''}
            </div>`
          : '';
      if (this.explorerEntries.length === 0) {
        const emptyMsg =
          activeId === 'local'
            ? this.appleDevice
              ? '표시할 파일이 없습니다.<br/>위의 <strong>파일 열기</strong> 버튼으로 기기 또는 iCloud Drive 파일을 선택하세요.'
              : this.local.hasDirectoryPicker()
                ? '표시할 파일이 없습니다.<br/>위의 <strong>파일 열기</strong> 또는 <strong>폴더 열기</strong> 버튼으로 로컬 문서를 선택하세요.'
                : '표시할 파일이 없습니다.<br/>위의 <strong>파일 열기</strong> 버튼으로 기기 내 문서를 선택하세요.'
            : '표시할 파일이 없습니다.';
        bodyHtml = `${localBtns}<div class="empty-state"><p style="margin:0;line-height:1.6;">${emptyMsg}</p></div>`;
      } else {
        const activeTab = this.getActiveTab();
        const hintHtml = `<div style="font-size:11px;color:var(--muted);margin-bottom:6px;">클릭 = 미리보기 · <strong>열기</strong> 또는 더블클릭 = 탭 고정</div>`;
        bodyHtml = `${localBtns}${hintHtml}<div class="file-list">${this.explorerEntries
          .map((e) => {
            const isAct = activeTab && activeTab.provider === e.provider && activeTab.fileId === e.id;
            const isFolderSel = e.isFolder && Boolean(this.settings.folderDoubleClick) && this.selectedExplorerFolderId === e.id;
            const key = makeItemKey(e.provider, e.id);
            const color = this.explorerMeta.colors[key];
            const remark = this.explorerMeta.remarks[key];
            const fav = isFavorite(this.explorerMeta, e.provider, e.id);
            const modStr = formatEntryTime(e.modifiedAt);
            const tooltipParts = [e.name];
            if (modStr) tooltipParts.push(`최근 수정: ${modStr}`);
            if (remark) tooltipParts.push(`메모: ${remark}`);
            if (!e.isFolder) tooltipParts.push(`클릭: 미리보기 · 더블클릭 또는 '열기': 탭 고정`);
            const entryTooltip = tooltipParts.join('\n');
            const freshDot = isRecentlyModified(e.modifiedAt)
              ? `<span class="entry-fresh-dot" title="24시간 이내 수정됨"></span>`
              : '';
            const colorDot = color ? `<span class="entry-color-dot" style="background:${escapeHtml(color)};"></span>` : '';
            const remarkTag = remark ? `<span class="entry-remark" title="${escapeHtml(remark)}">${escapeHtml(remark)}</span>` : '';
            const actBtns = `
              <button type="button" class="entry-act-btn ${fav ? 'is-fav' : ''}" data-fav-id="${escapeHtml(e.id)}" title="${fav ? '즐겨찾기 해제' : '즐겨찾기 추가'}" aria-label="즐겨찾기">${iconSvg(fav ? 'starFilled' : 'star', 13)}</button>
              <button type="button" class="entry-act-btn" data-meta-id="${escapeHtml(e.id)}" title="색상 · 메모 설정" aria-label="색상 및 메모">${iconSvg('palette', 13)}</button>
            `;
            if (e.isFolder) {
              return `<div class="file-row-wrap" style="${color ? `border-left:3px solid ${escapeHtml(color)};` : ''}">
                <button type="button" class="file-row ${isFolderSel ? 'is-active' : ''}" data-entry-id="${escapeHtml(e.id)}" data-entry-folder="1" title="${escapeHtml(entryTooltip)}">
                  ${colorDot}
                  ${iconSvg('folder', 16)}
                  <span class="file-name">${escapeHtml(e.name)}</span>
                  ${freshDot}
                  ${remarkTag}
                  ${iconSvg('chevronRight', 14)}
                </button>
                ${actBtns}
              </div>`;
            }
            const badge = getFileBadge(e.name);
            return `<div class="file-row-wrap" style="${color ? `border-left:3px solid ${escapeHtml(color)};` : ''}">
              <button type="button" class="file-row ${isAct ? 'is-active' : ''}" data-entry-id="${escapeHtml(e.id)}" data-entry-folder="0" title="${escapeHtml(entryTooltip)}">
                ${colorDot}
                <span class="file-badge" style="background:${badge.color};">${badge.label}</span>
                <span class="file-name">${escapeHtml(e.name)}</span>
                ${freshDot}
                ${remarkTag}
              </button>
              <button type="button" class="entry-open-btn" data-pin-entry-id="${escapeHtml(e.id)}" title="탭에 고정하여 열기">열기</button>
              ${actBtns}
            </div>`;
          })
          .join('')}</div>`;
      }
    }

    const newFolderBtn =
      activeId === 'vault'
        ? `<button type="button" class="icon-btn" style="min-width:28px;height:28px;padding:0;" id="btn-exp-new-folder" title="새 폴더">${iconSvg('folderPlus', 15)}</button>`
        : '';
    const dblClickBtn = `<button type="button" class="icon-btn ${this.settings.folderDoubleClick ? 'is-active' : ''}" style="min-width:28px;height:28px;padding:0;font-size:11px;font-weight:700;" id="btn-exp-dblclick" title="${this.settings.folderDoubleClick ? '폴더 더블클릭 열기 (켜짐 · PC용)' : '폴더 한 번 탭 열기 (태블릿용 · 클릭 시 더블클릭 전환)'}">2×</button>`;

    this.sidebarBodyEl.innerHTML = `
      <div class="provider-pills">${pills}</div>
      <div class="explorer-toolbar">
        <div class="breadcrumb" style="margin:0;">${crumbHtml}</div>
        <div style="display:flex;gap:3px;">
          ${dblClickBtn}
          ${newFolderBtn}
          <button type="button" class="icon-btn" style="min-width:28px;height:28px;padding:0;" id="btn-exp-new" title="새 파일">${iconSvg('plus', 15)}</button>
          <button type="button" class="icon-btn" style="min-width:28px;height:28px;padding:0;" id="btn-exp-refresh" title="새로고침">${iconSvg('refresh', 14)}</button>
        </div>
      </div>
      ${favSectionHtml}
      ${bodyHtml}
    `;

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-provider]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.settings.activeProvider = btn.dataset.provider as StorageProviderId;
        this.selectedExplorerFolderId = null;
        this.schedulePersist();
        void this.refreshExplorer();
      });
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-crumb-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const idx = Number(btn.dataset.crumbIdx ?? '0');
        this.breadcrumbs[activeId] = this.breadcrumbs[activeId].slice(0, idx + 1);
        this.selectedExplorerFolderId = null;
        void this.refreshExplorer();
      });
    });

    const openFavEntry = async (favKey: string, preview: boolean) => {
      const fav = this.explorerMeta.favorites.find((f) => f.key === favKey);
      if (!fav) return;
      const favProvider = this.providers[fav.provider];
      if (!favProvider.isConnected()) {
        this.toast(`${favProvider.label} 연결이 필요합니다.`, true);
        return;
      }
      if (fav.isFolder) {
        this.settings.activeProvider = fav.provider;
        this.breadcrumbs[fav.provider] = [
          { id: favProvider.rootId, name: favProvider.shortLabel },
          { id: fav.id, name: fav.name },
        ];
        await this.refreshExplorer();
        return;
      }
      try {
        const content = await favProvider.readFile(fav.id);
        await this.openFileOrConvertDocument(fav.provider, fav.parentId, content, fav.path, { preview });
        if (!preview && window.innerWidth < 960) {
          this.settings.sidebarOpen = false;
          this.applySidebarVisibility();
        }
      } catch (err) {
        this.toast(err instanceof Error ? err.message : '즐겨찾기 파일 열기 실패', true);
      }
    };

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-fav-open-key]').forEach((btn) => {
      const favKey = btn.dataset.favOpenKey ?? '';
      btn.addEventListener('click', () => {
        const fav = this.explorerMeta.favorites.find((f) => f.key === favKey);
        if (!fav) return;
        if (fav.isFolder) {
          void openFavEntry(favKey, false);
          return;
        }
        const clickKey = `fav:${favKey}`;
        const now = Date.now();
        if (this.lastSidebarClick?.key === clickKey && now - this.lastSidebarClick.ts < 420) {
          this.lastSidebarClick = null;
          void openFavEntry(favKey, false);
        } else {
          this.lastSidebarClick = { key: clickKey, ts: now };
          void openFavEntry(favKey, true);
        }
      });
      btn.addEventListener('dblclick', () => {
        this.lastSidebarClick = null;
        void openFavEntry(favKey, false);
      });
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-fav-pin-key]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.lastSidebarClick = null;
        void openFavEntry(btn.dataset.favPinKey ?? '', false);
      });
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-fav-rm-key]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const fav = this.explorerMeta.favorites.find((f) => f.key === btn.dataset.favRmKey);
        if (!fav) return;
        this.explorerMeta = toggleFavorite(this.explorerMeta, fav).store;
        this.renderFilesSidebar();
      });
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-fav-id]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const entry = this.explorerEntries.find((item) => item.id === btn.dataset.favId);
        if (!entry) return;
        const res = toggleFavorite(this.explorerMeta, {
          provider: entry.provider,
          id: entry.id,
          name: entry.name,
          isFolder: entry.isFolder,
          parentId: entry.parentId,
          path: entry.path,
        });
        this.explorerMeta = res.store;
        this.renderFilesSidebar();
        this.toast(res.added ? '즐겨찾기에 추가했습니다.' : '즐겨찾기에서 해제했습니다.');
      });
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-meta-id]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const entry = this.explorerEntries.find((item) => item.id === btn.dataset.metaId);
        if (!entry) return;
        this.openEntryMetaModal(entry);
      });
    });

    this.sidebarBodyEl.querySelector('#btn-sidebar-connect')?.addEventListener('click', () => this.openCloudModal());
    this.sidebarBodyEl.querySelector('#btn-exp-retry')?.addEventListener('click', () => void this.refreshExplorer());
    this.sidebarBodyEl.querySelector('#btn-exp-refresh')?.addEventListener('click', () => void this.refreshExplorer());
    this.sidebarBodyEl.querySelector('#btn-exp-new')?.addEventListener('click', () => void this.createNewDocument());
    this.sidebarBodyEl.querySelector('#btn-exp-new-folder')?.addEventListener('click', () => {
      const parentId = crumbs[crumbs.length - 1]?.id ?? 'root';
      this.openNewVaultFolderModal(parentId);
    });
    this.sidebarBodyEl.querySelector('#btn-exp-dblclick')?.addEventListener('click', () => {
      this.settings.folderDoubleClick = !this.settings.folderDoubleClick;
      this.selectedExplorerFolderId = null;
      this.schedulePersist();
      this.renderFilesSidebar();
      this.toast(
        this.settings.folderDoubleClick
          ? '폴더 더블클릭 열기 모드로 전환했습니다 (PC용).'
          : '폴더 한 번 탭 열기 모드로 전환했습니다 (태블릿용).',
      );
    });
    this.sidebarBodyEl.querySelector('#btn-local-pick-files')?.addEventListener('click', () => void this.openLocalFiles());
    this.sidebarBodyEl.querySelector('#btn-local-pick-dir')?.addEventListener('click', async () => {
      try {
        const dirId = await this.local.pickFolder();
        if (dirId) await this.refreshExplorer();
      } catch (err) {
        if ((err as Error)?.name !== 'AbortError') {
          this.toast(err instanceof Error ? err.message : '폴더 열기 실패', true);
        }
      }
    });

    const openFileEntry = async (entry: FileEntry, preview: boolean) => {
      try {
        const content = await provider.readFile(entry.id);
        await this.openFileOrConvertDocument(activeId, entry.parentId, content, entry.path, { preview });
        if (!preview && window.innerWidth < 960) {
          this.settings.sidebarOpen = false;
          this.applySidebarVisibility();
        }
      } catch (err) {
        this.toast(err instanceof Error ? err.message : '파일을 불러오지 못했습니다.', true);
      }
    };

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-entry-id]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const id = btn.dataset.entryId ?? '';
        const isFolder = btn.dataset.entryFolder === '1';
        const entry = this.explorerEntries.find((e) => e.id === id);
        if (!entry) return;
        if (isFolder) {
          if (this.settings.folderDoubleClick) {
            this.selectedExplorerFolderId = entry.id;
            this.renderFilesSidebar();
            return;
          }
          this.selectedExplorerFolderId = null;
          this.breadcrumbs[activeId].push({ id: entry.id, name: entry.name });
          await this.refreshExplorer();
          return;
        }
        const clickKey = `file:${activeId}:${entry.id}`;
        const now = Date.now();
        if (this.lastSidebarClick?.key === clickKey && now - this.lastSidebarClick.ts < 420) {
          this.lastSidebarClick = null;
          await openFileEntry(entry, false);
        } else {
          this.lastSidebarClick = { key: clickKey, ts: now };
          await openFileEntry(entry, true);
        }
      });
      if (btn.dataset.entryFolder === '1') {
        btn.addEventListener('dblclick', async () => {
          if (!this.settings.folderDoubleClick) return;
          const id = btn.dataset.entryId ?? '';
          const entry = this.explorerEntries.find((e) => e.id === id);
          if (!entry) return;
          this.selectedExplorerFolderId = null;
          this.breadcrumbs[activeId].push({ id: entry.id, name: entry.name });
          await this.refreshExplorer();
        });
      } else {
        btn.addEventListener('dblclick', async () => {
          const id = btn.dataset.entryId ?? '';
          const entry = this.explorerEntries.find((e) => e.id === id);
          if (!entry) return;
          this.lastSidebarClick = null;
          await openFileEntry(entry, false);
        });
      }
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-pin-entry-id]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const id = btn.dataset.pinEntryId ?? '';
        const entry = this.explorerEntries.find((item) => item.id === id);
        if (!entry) return;
        this.lastSidebarClick = null;
        void openFileEntry(entry, false);
      });
    });
  }

  private renderTagsSidebar(): void {
    const docsMap = new Map<string, { name: string; provider: StorageProviderId; fileId: string; tags: string[] }>();
    for (const item of this.vaultDocsCache) {
      docsMap.set(`vault:${item.entry.id}`, {
        name: item.entry.name,
        provider: 'vault',
        fileId: item.entry.id,
        tags: extractAllTags(item.content),
      });
    }
    for (const t of this.tabs) {
      if (t.kind !== 'markdown') continue;
      docsMap.set(`${t.provider}:${t.fileId || t.tabId}`, {
        name: t.name,
        provider: t.provider,
        fileId: t.fileId,
        tags: extractAllTags(t.content),
      });
    }

    const docs = Array.from(docsMap.values());
    const tagCounts = new Map<string, number>();
    for (const d of docs) {
      for (const tg of d.tags) {
        tagCounts.set(tg, (tagCounts.get(tg) ?? 0) + 1);
      }
    }

    const q = this.tagQuery.trim().toLowerCase().replace(/^#+/, '');
    const filteredDocs = q
      ? docs.filter(
          (d) => d.tags.some((tg) => tg.toLowerCase().includes(q)) || d.name.toLowerCase().includes(q),
        )
      : docs.filter((d) => d.tags.length > 0);

    const chips = Array.from(tagCounts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko'))
      .map(
        ([tag, count]) =>
          `<button type="button" class="tag-chip ${q === tag.toLowerCase() ? 'is-active' : ''}" data-pick-tag="${escapeHtml(tag)}">#${escapeHtml(tag)} <span style="opacity:.6;">${count}</span></button>`,
      )
      .join('');

    const docRows =
      filteredDocs.length === 0
        ? `<div class="empty-state">일치하는 태그 문서가 없습니다.</div>`
        : filteredDocs
            .map(
              (d) =>
                `<div class="tag-doc-row">
                  <button type="button" class="tag-doc-item" data-tag-open-provider="${d.provider}" data-tag-open-id="${escapeHtml(d.fileId)}" data-tag-open-name="${escapeHtml(d.name)}" title="클릭: 미리보기 / 더블클릭 또는 '열기': 탭 고정">
                    <span class="tag-doc-title">${escapeHtml(d.name)}</span>
                    <span class="tag-doc-meta">${SOURCE_BADGES[d.provider].label} · ${d.tags.map((t) => `#${escapeHtml(t)}`).join(' ') || '태그 없음'}</span>
                  </button>
                  <button type="button" class="small-btn" style="height:24px;padding:0 7px;font-size:11px;flex-shrink:0;" data-tag-pin-provider="${d.provider}" data-tag-pin-id="${escapeHtml(d.fileId)}" data-tag-pin-name="${escapeHtml(d.name)}">열기</button>
                </div>`,
            )
            .join('');

    this.sidebarBodyEl.innerHTML = `
      <div style="display:flex;gap:6px;align-items:center;margin-bottom:8px;">
        <input type="search" class="tag-search" id="tag-search-input" style="margin-bottom:0;flex:1;" value="${escapeHtml(this.tagQuery)}" placeholder="태그 검색..." />
        <button type="button" class="small-btn" id="btn-tags-hash-report" style="height:30px;padding:0 8px;font-size:11px;white-space:nowrap;display:inline-flex;align-items:center;gap:3px;">${iconSvg('hash', 12)} 요약</button>
      </div>
      <div class="tag-cloud">${chips || '<span style="font-size:12px;color:var(--muted);">아직 태그가 없습니다.</span>'}</div>
      <div style="font-size:11px;color:var(--muted);margin-bottom:6px;">클릭 = 미리보기 · <strong>열기</strong> 또는 더블클릭 = 탭 고정</div>
      <div>${docRows}</div>
    `;

    this.sidebarBodyEl.querySelector('#btn-tags-hash-report')?.addEventListener('click', () => {
      void this.openTagHashReportModal();
    });

    const input = this.sidebarBodyEl.querySelector<HTMLInputElement>('#tag-search-input');
    input?.addEventListener('input', () => {
      this.tagQuery = input.value;
      this.renderTagsSidebar();
      const refocused = this.sidebarBodyEl.querySelector<HTMLInputElement>('#tag-search-input');
      if (refocused) {
        refocused.focus();
        refocused.setSelectionRange(refocused.value.length, refocused.value.length);
      }
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-pick-tag]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const picked = btn.dataset.pickTag ?? '';
        this.tagQuery = this.tagQuery.toLowerCase() === picked.toLowerCase() ? '' : picked;
        this.renderTagsSidebar();
      });
    });

    const openDoc = async (provider: StorageProviderId, fileId: string, name: string, preview: boolean) => {
      const existingTab = this.tabs.find((t) => t.provider === provider && (t.fileId === fileId || (fileId === '' && t.name === name)));
      if (existingTab) {
        if (!preview && existingTab.isPreview) {
          existingTab.isPreview = false;
          this.schedulePersist();
        }
        this.activeTabId = existingTab.tabId;
        this.renderAll();
        return;
      }
      try {
        const content = await this.providers[provider].readFile(fileId);
        this.openFileContentAsTab(provider, 'root', content, undefined, { preview });
      } catch (err) {
        this.toast(err instanceof Error ? err.message : '문서 열기 실패', true);
      }
    };

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-tag-open-provider]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = btn.dataset.tagOpenProvider as StorageProviderId;
        const fid = btn.dataset.tagOpenId ?? '';
        const name = btn.dataset.tagOpenName ?? '';
        const clickKey = `tag:${p}:${fid}:${name}`;
        const now = Date.now();
        if (this.lastSidebarClick?.key === clickKey && now - this.lastSidebarClick.ts < 420) {
          this.lastSidebarClick = null;
          void openDoc(p, fid, name, false);
        } else {
          this.lastSidebarClick = { key: clickKey, ts: now };
          void openDoc(p, fid, name, true);
        }
      });
      btn.addEventListener('dblclick', () => {
        this.lastSidebarClick = null;
        void openDoc(
          btn.dataset.tagOpenProvider as StorageProviderId,
          btn.dataset.tagOpenId ?? '',
          btn.dataset.tagOpenName ?? '',
          false,
        );
      });
    });

    this.sidebarBodyEl.querySelectorAll<HTMLButtonElement>('[data-tag-pin-provider]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.lastSidebarClick = null;
        void openDoc(
          btn.dataset.tagPinProvider as StorageProviderId,
          btn.dataset.tagPinId ?? '',
          btn.dataset.tagPinName ?? '',
          false,
        );
      });
    });
  }

  private async refreshExplorer(): Promise<void> {
    const providerId = this.settings.activeProvider;
    const provider = this.providers[providerId];
    this.explorerError = '';
    if (!provider.isConnected()) {
      this.explorerEntries = [];
      this.renderSidebar();
      return;
    }
    this.explorerLoading = true;
    this.renderSidebar();
    try {
      const crumbs = this.breadcrumbs[providerId];
      const currentFolderId = crumbs[crumbs.length - 1]?.id ?? provider.rootId;
      this.explorerEntries = await provider.listFolder(currentFolderId);
    } catch (err) {
      this.explorerError = err instanceof Error ? err.message : '목록을 불러오지 못했습니다.';
      this.explorerEntries = [];
    } finally {
      this.explorerLoading = false;
      this.renderSidebar();
    }
  }

  private async refreshVaultTagCache(): Promise<void> {
    try {
      this.vaultDocsCache = await this.vault.listAllTextDocs();
    } catch {
      this.vaultDocsCache = [];
    }
  }

  private updateCursorStatus(): void {
    const pos = this.editorEl.selectionStart ?? 0;
    const before = this.editorEl.value.slice(0, pos);
    const lines = before.split('\n');
    this.statusCursorEl.textContent = `${lines.length}행 ${lines[lines.length - 1].length + 1}열`;
  }

  private updateStatsStatus(): void {
    const tab = this.getActiveTab();
    if (!tab || tab.kind === 'pdf' || tab.kind === 'docx' || tab.kind === 'compare') {
      this.statusStatsEl.textContent =
        tab?.kind === 'pdf'
          ? 'PDF 문서'
          : tab?.kind === 'docx'
            ? 'Word 문서 (읽기 전용)'
            : tab?.kind === 'compare'
              ? '문서 비교'
              : '0자 · 0단어';
      return;
    }
    const stats = computeStats(tab.content);
    this.statusStatsEl.textContent = `${stats.chars.toLocaleString()}자 · ${stats.words.toLocaleString()}단어`;
  }

  private renderStatusBar(): void {
    const tab = this.getActiveTab();
    this.statusPathEl.textContent = tab ? tab.displayPath : '열린 문서 없음';
    this.statusZoomEl.textContent = `${Math.round(this.settings.zoom * 100)}%`;
    this.statusSyncBtnEl.classList.toggle('accent', this.settings.syncScroll);
    this.statusSyncBtnEl.textContent = this.settings.syncScroll ? '동기화 ON' : '동기화 OFF';
    this.statusSyncBtnEl.style.display = tab?.mode === 'split' ? 'inline-flex' : 'none';
    this.updateStatsStatus();
  }

  private openCloudModal(): void {
    const cfg = loadCloudConfig();
    const redirectUri = getRedirectUri();
    const gConn = this.gdrive.isConnected();
    const oConn = this.onedrive.isConnected();
    const dConn = this.dropbox.isConnected();

    this.cloudModalEl.innerHTML = `
      <div class="modal-card">
        <div class="modal-header">
          <h2 id="cloud-modal-title">클라우드 저장소 연결 설정</h2>
          <button type="button" class="icon-btn" id="btn-modal-close" aria-label="닫기">${iconSvg('close', 18)}</button>
        </div>
        <div class="modal-body">
          <div style="font-size:12.5px;color:var(--muted);line-height:1.55;">
            클라이언트 전용(무서버) OAuth 2.0 / PKCE 방식이라 비밀번호나 비밀키를 요구하지 않습니다.
            각 클라우드 콘솔에 아래 <strong>Redirect URI</strong>를 등록한 뒤 Client ID / App Key를 입력하고 연결하세요.
          </div>
          <div class="redirect-box">
            <span style="font-size:11.5px;font-weight:700;color:var(--muted);">Redirect URI</span>
            <code id="oauth-redirect-uri">${escapeHtml(redirectUri)}</code>
            <button type="button" class="small-btn" id="btn-copy-redirect">${iconSvg('copy', 13)} 복사</button>
          </div>

          <div class="cloud-card">
            <div class="cloud-card-head">
              <div class="cloud-card-title">${iconSvg('drive', 16)} Google Drive <span class="cloud-dot ${gConn ? 'connected' : ''}"></span></div>
              <div style="display:flex;gap:6px;">
                ${gConn ? `<button type="button" class="small-btn danger" data-disconnect="gdrive">해제</button>` : ''}
                <button type="button" class="small-btn accent" data-connect="gdrive">${gConn ? '다시 연결' : '연결'}</button>
              </div>
            </div>
            <div class="cloud-card-sub">${gConn ? `연결됨${this.gdrive.getAccountLabel() ? ` · ${escapeHtml(this.gdrive.getAccountLabel()!)}` : ''}` : 'Google Cloud Console → OAuth 2.0 웹 클라이언트 ID'}</div>
            <input type="text" class="cloud-key-input" id="cfg-google-id" value="${escapeHtml(cfg.googleClientId)}" placeholder="xxxx.apps.googleusercontent.com" />
          </div>

          <div class="cloud-card">
            <div class="cloud-card-head">
              <div class="cloud-card-title">${iconSvg('onedrive', 16)} Microsoft OneDrive <span class="cloud-dot ${oConn ? 'connected' : ''}"></span></div>
              <div style="display:flex;gap:6px;">
                ${oConn ? `<button type="button" class="small-btn danger" data-disconnect="onedrive">해제</button>` : ''}
                <button type="button" class="small-btn accent" data-connect="onedrive">${oConn ? '다시 연결' : '연결'}</button>
              </div>
            </div>
            <div class="cloud-card-sub">${oConn ? `연결됨${this.onedrive.getAccountLabel() ? ` · ${escapeHtml(this.onedrive.getAccountLabel()!)}` : ''}` : 'Microsoft Entra ID → SPA 리디렉션 애플리케이션(클라이언트) ID'}</div>
            <input type="text" class="cloud-key-input" id="cfg-onedrive-id" value="${escapeHtml(cfg.oneDriveClientId)}" placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" />
          </div>

          <div class="cloud-card">
            <div class="cloud-card-head">
              <div class="cloud-card-title">${iconSvg('dropbox', 16)} Dropbox <span class="cloud-dot ${dConn ? 'connected' : ''}"></span></div>
              <div style="display:flex;gap:6px;">
                ${dConn ? `<button type="button" class="small-btn danger" data-disconnect="dropbox">해제</button>` : ''}
                <button type="button" class="small-btn accent" data-connect="dropbox">${dConn ? '다시 연결' : '연결'}</button>
              </div>
            </div>
            <div class="cloud-card-sub">${dConn ? `연결됨${this.dropbox.getAccountLabel() ? ` · ${escapeHtml(this.dropbox.getAccountLabel()!)}` : ''}` : 'Dropbox App Console → PKCE 지원 App Key'}</div>
            <input type="text" class="cloud-key-input" id="cfg-dropbox-key" value="${escapeHtml(cfg.dropboxAppKey)}" placeholder="Dropbox App Key" />
          </div>

          <div class="cloud-card">
            <div class="cloud-card-head">
              <div class="cloud-card-title">${iconSvg('device', 16)} ${this.appleDevice ? '기기 로컬 · iCloud' : '기기 로컬'} &nbsp;/&nbsp; ${iconSvg('vault', 16)} 오프라인 보관함 <span class="cloud-dot connected"></span></div>
            </div>
            <div class="cloud-card-sub">${this.appleDevice ? '별도 설정 없이 바로 사용 가능합니다. 파일 열기 버튼으로 기기 파일과 iCloud Drive에 접근할 수 있습니다.' : '별도 설정 없이 바로 사용 가능합니다. 로컬 파일·폴더 열기와 오프라인 보관함을 지원합니다.'}</div>
          </div>
        </div>
        <div class="modal-footer">
          <span style="font-size:11.5px;color:var(--muted);">상세 발급 방법은 <code>web/CLOUD_SETUP.md</code> 참고</span>
          <button type="button" class="small-btn accent" id="btn-save-cloud-cfg">키 저장</button>
        </div>
      </div>
    `;
    this.cloudModalEl.classList.remove('is-hidden');

    const persistInputs = () => {
      saveCloudConfig({
        googleClientId: (this.cloudModalEl.querySelector('#cfg-google-id') as HTMLInputElement).value,
        oneDriveClientId: (this.cloudModalEl.querySelector('#cfg-onedrive-id') as HTMLInputElement).value,
        dropboxAppKey: (this.cloudModalEl.querySelector('#cfg-dropbox-key') as HTMLInputElement).value,
      });
    };

    this.cloudModalEl.querySelector('#btn-modal-close')?.addEventListener('click', () => {
      this.cloudModalEl.classList.add('is-hidden');
    });
    this.cloudModalEl.querySelector('#btn-copy-redirect')?.addEventListener('click', () => {
      void navigator.clipboard?.writeText(redirectUri).then(() => this.toast('Redirect URI를 복사했습니다.'));
    });
    this.cloudModalEl.querySelector('#btn-save-cloud-cfg')?.addEventListener('click', () => {
      persistInputs();
      this.toast('클라우드 설정 키를 저장했습니다.');
    });

    this.cloudModalEl.querySelectorAll<HTMLButtonElement>('[data-connect]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        persistInputs();
        const id = btn.dataset.connect as 'gdrive' | 'onedrive' | 'dropbox';
        try {
          const outcome = await (id === 'gdrive'
            ? this.gdrive.connect()
            : id === 'onedrive'
              ? this.onedrive.connect()
              : this.dropbox.connect());
          if (outcome === 'connected') {
            this.settings.activeProvider = id;
            this.settings.sidebarTab = 'files';
            this.updateCloudDot();
            await this.refreshExplorer();
            this.openCloudModal();
            this.toast(`${this.providers[id].label} 연결됨`);
          }
        } catch (err) {
          this.toast(err instanceof Error ? err.message : '연결 실패', true);
        }
      });
    });

    this.cloudModalEl.querySelectorAll<HTMLButtonElement>('[data-disconnect]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = btn.dataset.disconnect as 'gdrive' | 'onedrive' | 'dropbox';
        this.providers[id].disconnect?.();
        this.updateCloudDot();
        if (this.settings.activeProvider === id) void this.refreshExplorer();
        this.openCloudModal();
        this.toast(`${this.providers[id].label} 연결을 해제했습니다.`);
      });
    });
  }

  private async applyWhitespaceMergeToSource(
    src: DocumentTabState,
    mergedText: string,
    appliedCount: number,
  ): Promise<void> {
    try {
      if (!src.isEphemeral && src.fileId) {
        await this.providers[src.provider].saveFile(src.fileId, mergedText);
      }
      src.savedContent = mergedText;
      src.dirty = src.content !== src.savedContent;
      const cmp = this.getActiveTab();
      if (cmp && cmp.kind === 'compare' && cmp.compareData?.sourceTabId === src.tabId) {
        cmp.compareData.leftText = src.savedContent;
        cmp.compareData.rightText = src.content;
        this.compareView.render(cmp.compareData);
      }
      this.renderTabs();
      this.schedulePersist();
      this.toast(`공백·줄바꿈 ${appliedCount}건을 원문에 반영했습니다.`);
    } catch (err) {
      this.toast(err instanceof Error ? err.message : '원문 반영에 실패했습니다.', true);
    }
  }

  private openDraftCompareForActiveTab(): void {
    const src = this.getActiveTab();
    if (!src || src.kind === 'pdf' || src.kind === 'docx' || src.kind === 'compare') return;
    const existing = this.tabs.find(
      (t) => t.kind === 'compare' && t.compareData?.mode === 'original-vs-draft' && t.compareData.sourceTabId === src.tabId,
    );
    if (existing && existing.compareData) {
      existing.compareData.leftText = src.savedContent;
      existing.compareData.rightText = src.content;
      this.activeTabId = existing.tabId;
      this.renderAll();
      return;
    }
    const compareData: CompareTabData = {
      mode: 'original-vs-draft',
      leftTitle: `${src.name} (원문)`,
      rightTitle: `${src.name} (수정본)`,
      leftText: src.savedContent,
      rightText: src.content,
      sourceTabId: src.tabId,
    };
    const tab: DocumentTabState = {
      tabId: `cmp-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      provider: src.provider,
      fileId: '',
      parentId: src.parentId,
      name: `${src.name} (원문↔수정본)`,
      displayPath: `문서 비교 / ${src.name} (원문 ↔ 수정본)`,
      kind: 'compare',
      content: '',
      savedContent: '',
      compareData,
      dirty: false,
      mode: 'read',
      tags: [],
      scrollRatio: 0,
      pdfPage: 1,
      pdfZoom: 1,
    };
    this.tabs.push(tab);
    this.activeTabId = tab.tabId;
    this.renderAll();
  }

  private openFilesCompareTab(
    left: { title: string; text: string; sourceTabId?: string },
    right: { title: string; text: string; sourceTabId?: string },
  ): void {
    const compareData: CompareTabData = {
      mode: 'files',
      leftTitle: left.title,
      rightTitle: right.title,
      leftText: left.text,
      rightText: right.text,
      leftSourceTabId: left.sourceTabId,
      rightSourceTabId: right.sourceTabId,
    };
    const tab: DocumentTabState = {
      tabId: `cmp-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      provider: 'vault',
      fileId: '',
      parentId: 'root',
      name: `${left.title} ↔ ${right.title}`,
      displayPath: `문서 비교 / ${left.title} ↔ ${right.title}`,
      kind: 'compare',
      content: '',
      savedContent: '',
      compareData,
      dirty: false,
      mode: 'read',
      tags: [],
      scrollRatio: 0,
      pdfPage: 1,
      pdfZoom: 1,
    };
    this.tabs.push(tab);
    this.activeTabId = tab.tabId;
    this.renderAll();
  }

  private async openCompareModal(): Promise<void> {
    await this.refreshVaultTagCache();
    const active = this.getActiveTab();
    const canCompareDraft = Boolean(active && (active.kind === 'markdown' || active.kind === 'code'));

    interface PickOption {
      key: string;
      label: string;
      title: string;
      text: string;
      sourceTabId?: string;
    }
    const options: PickOption[] = [];
    for (const t of this.tabs) {
      if (t.kind === 'pdf' || t.kind === 'docx' || t.kind === 'compare') continue;
      options.push({
        key: `tab:${t.tabId}`,
        label: `[열린 탭] ${t.name}${t.dirty ? ' *' : ''}`,
        title: t.name,
        text: t.content,
        sourceTabId: t.tabId,
      });
    }
    for (const v of this.vaultDocsCache) {
      if (options.some((o) => o.sourceTabId && this.tabs.find((t) => t.tabId === o.sourceTabId)?.fileId === v.entry.id)) {
        continue;
      }
      options.push({
        key: `vault:${v.entry.id}`,
        label: `[보관함] ${v.entry.name}`,
        title: v.entry.name,
        text: v.content,
      });
    }

    let pickedLocalB: { title: string; text: string } | null = null;
    const optionHtml = (selectedIdx: number) =>
      options
        .map(
          (o, idx) =>
            `<option value="${escapeHtml(o.key)}" ${idx === selectedIdx ? 'selected' : ''}>${escapeHtml(o.label)}</option>`,
        )
        .join('');

    this.appModalEl.innerHTML = `
      <div class="modal-card">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('compare', 18)} 문서 비교</h2>
          <button type="button" class="icon-btn" id="btn-app-modal-close" aria-label="닫기">${iconSvg('close', 17)}</button>
        </div>
        <div class="modal-body">
          ${canCompareDraft && active ? `
            <div class="cloud-card">
              <div class="cloud-card-head">
                <div class="cloud-card-title">현재 문서: 원문 ↔ 수정본 비교</div>
                <button type="button" class="small-btn accent" id="btn-cmp-draft-now">비교 열기</button>
              </div>
              <div class="cloud-card-sub">
                <strong>${escapeHtml(active.name)}</strong> — ${active.dirty ? '저장되지 않은 변경 사항이 있습니다.' : '현재 원문과 동일합니다.'}
                공백·줄바꿈 변경만 원문에 선택 반영할 수 있습니다.
              </div>
            </div>
          ` : ''}

          <div class="cloud-card">
            <div class="cloud-card-title" style="margin-bottom:8px;">두 문서 비교</div>
            <label style="font-size:12px;color:var(--muted);">문서 A (왼쪽)</label>
            <select class="cloud-key-input" id="cmp-sel-a" style="margin-bottom:8px;">${optionHtml(0)}</select>
            <label style="font-size:12px;color:var(--muted);">문서 B (오른쪽)</label>
            <select class="cloud-key-input" id="cmp-sel-b" style="margin-bottom:8px;">${optionHtml(Math.min(1, options.length - 1))}</select>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <button type="button" class="small-btn" id="btn-cmp-pick-local-b">로컬 파일 선택...</button>
              <span id="cmp-local-b-label" style="font-size:11.5px;color:var(--muted);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"></span>
            </div>
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="small-btn" id="btn-cmp-cancel">취소</button>
          <button type="button" class="small-btn accent" id="btn-cmp-open-files" ${options.length === 0 ? 'disabled' : ''}>비교 탭 열기</button>
        </div>
      </div>
    `;
    this.appModalEl.classList.remove('is-hidden');

    const close = () => this.appModalEl.classList.add('is-hidden');
    this.appModalEl.querySelector('#btn-app-modal-close')?.addEventListener('click', close);
    this.appModalEl.querySelector('#btn-cmp-cancel')?.addEventListener('click', close);
    this.appModalEl.querySelector('#btn-cmp-draft-now')?.addEventListener('click', () => {
      close();
      this.openDraftCompareForActiveTab();
    });
    this.appModalEl.querySelector('#btn-cmp-pick-local-b')?.addEventListener('click', () => {
      const inp = document.createElement('input');
      inp.type = 'file';
      inp.accept = '.md,.markdown,.mdown,.mdx,.txt,.sql,.py,.bat,.cmd,.json,.yaml,.yml,.csv,.xml';
      inp.onchange = async () => {
        const file = inp.files?.[0];
        if (!file) return;
        const text = await file.text();
        pickedLocalB = { title: file.name, text };
        const lbl = this.appModalEl.querySelector('#cmp-local-b-label');
        if (lbl) lbl.textContent = `선택됨: ${file.name}`;
      };
      inp.click();
    });
    this.appModalEl.querySelector('#btn-cmp-open-files')?.addEventListener('click', () => {
      const selA = (this.appModalEl.querySelector('#cmp-sel-a') as HTMLSelectElement)?.value;
      const selB = (this.appModalEl.querySelector('#cmp-sel-b') as HTMLSelectElement)?.value;
      const optA = options.find((o) => o.key === selA);
      const optB = pickedLocalB ?? options.find((o) => o.key === selB);
      if (!optA || !optB) {
        this.toast('비교할 두 문서를 선택해 주세요.', true);
        return;
      }
      close();
      this.openFilesCompareTab(optA, optB);
    });
  }

  private openNewVaultFolderModal(parentId: string): void {
    this.appModalEl.innerHTML = `
      <div class="modal-card" style="max-width:380px;">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('folderPlus', 17)} 새 폴더 만들기</h2>
          <button type="button" class="icon-btn" id="new-folder-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
          <label style="font-size:12px;color:var(--muted);">폴더 이름</label>
          <input type="text" class="cloud-key-input" id="new-folder-name-input" maxlength="60" placeholder="예: 프로젝트, 주간 노트..." style="margin-top:6px;" />
        </div>
        <div class="modal-footer">
          <button type="button" class="small-btn" id="new-folder-cancel">취소</button>
          <button type="button" class="small-btn accent" id="new-folder-create">만들기</button>
        </div>
      </div>
    `;
    this.appModalEl.classList.remove('is-hidden');

    const close = () => this.appModalEl.classList.add('is-hidden');
    const input = this.appModalEl.querySelector<HTMLInputElement>('#new-folder-name-input');
    const submit = async () => {
      const rawName = input?.value.trim() ?? '';
      if (!rawName) {
        this.toast('폴더 이름을 입력해 주세요.', true);
        input?.focus();
        return;
      }
      try {
        await this.vault.createFolder(parentId, rawName);
        close();
        await this.refreshExplorer();
        this.toast(`"${rawName}" 폴더를 만들었습니다.`);
      } catch (err) {
        this.toast(err instanceof Error ? err.message : '폴더를 만들지 못했습니다.', true);
      }
    };
    this.appModalEl.querySelector('#new-folder-close')?.addEventListener('click', close);
    this.appModalEl.querySelector('#new-folder-cancel')?.addEventListener('click', close);
    this.appModalEl.querySelector('#new-folder-create')?.addEventListener('click', () => void submit());
    input?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        void submit();
      } else if (e.key === 'Escape') {
        close();
      }
    });
    input?.focus();
  }

  private openEntryMetaModal(entry: FileEntry): void {
    const key = makeItemKey(entry.provider, entry.id);
    let selectedColor: string | null = this.explorerMeta.colors[key] ?? null;
    const currentRemark = this.explorerMeta.remarks[key] ?? '';

    const swatches = EXPLORER_COLOR_PALETTE.map(
      (c) =>
        `<button type="button" class="color-choice ${selectedColor === c.hex ? 'is-active' : ''}" data-pick-color="${c.hex}" title="${c.label}" style="background:${c.hex};" aria-label="${c.label}"></button>`,
    ).join('');

    this.appModalEl.innerHTML = `
      <div class="modal-card" style="max-width:400px;">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('palette', 17)} 색상 · 메모 설정</h2>
          <button type="button" class="icon-btn" id="meta-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body">
          <div style="font-size:12.5px;font-weight:600;margin-bottom:8px;">${escapeHtml(entry.name)}</div>
          <label style="font-size:12px;color:var(--muted);">구분 색상</label>
          <div class="color-palette-grid">
            ${swatches}
            <button type="button" class="small-btn" id="meta-clear-color">색상 해제</button>
          </div>
          <div style="margin-top:12px;">
            <label style="font-size:12px;color:var(--muted);">메모 (Remark — 이름 옆에 표시)</label>
            <input type="text" class="cloud-key-input" id="meta-remark-input" maxlength="60" value="${escapeHtml(currentRemark)}" placeholder="예: 주요 프로젝트, 주간 보고..." style="margin-top:4px;" />
          </div>
        </div>
        <div class="modal-footer">
          <button type="button" class="small-btn" id="meta-cancel">취소</button>
          <button type="button" class="small-btn accent" id="meta-save">저장</button>
        </div>
      </div>
    `;
    this.appModalEl.classList.remove('is-hidden');

    const close = () => this.appModalEl.classList.add('is-hidden');
    this.appModalEl.querySelector('#meta-close')?.addEventListener('click', close);
    this.appModalEl.querySelector('#meta-cancel')?.addEventListener('click', close);
    this.appModalEl.querySelectorAll<HTMLButtonElement>('[data-pick-color]').forEach((btn) => {
      btn.addEventListener('click', () => {
        selectedColor = btn.dataset.pickColor ?? null;
        this.appModalEl.querySelectorAll('.color-choice').forEach((el) => {
          el.classList.toggle('is-active', el === btn);
        });
      });
    });
    this.appModalEl.querySelector('#meta-clear-color')?.addEventListener('click', () => {
      selectedColor = null;
      this.appModalEl.querySelectorAll('.color-choice').forEach((el) => el.classList.remove('is-active'));
    });
    this.appModalEl.querySelector('#meta-save')?.addEventListener('click', () => {
      const remarkVal = (this.appModalEl.querySelector('#meta-remark-input') as HTMLInputElement)?.value ?? '';
      this.explorerMeta = setItemColor(this.explorerMeta, entry.provider, entry.id, selectedColor);
      this.explorerMeta = setItemRemark(this.explorerMeta, entry.provider, entry.id, remarkVal);
      this.renderFilesSidebar();
      close();
      this.toast('색상 · 메모를 저장했습니다.');
    });
  }

  private async openTagHashReportModal(): Promise<void> {
    await this.refreshVaultTagCache();
    const map = new Map<string, { name: string; providerLabel: string; content: string }>();
    for (const item of this.vaultDocsCache) {
      map.set(`vault:${item.entry.id}`, {
        name: item.entry.name,
        providerLabel: SOURCE_BADGES.vault.label,
        content: item.content,
      });
    }
    for (const t of this.tabs) {
      if (t.kind !== 'markdown') continue;
      map.set(`${t.provider}:${t.fileId || t.tabId}`, {
        name: t.name,
        providerLabel: SOURCE_BADGES[t.provider].label,
        content: t.content,
      });
    }

    const items = await buildTagHashReport(Array.from(map.values()));
    const markdown = formatTagReportMarkdown(items);

    const rowsHtml = items.length === 0
      ? `<tr><td colspan="4" style="text-align:center;color:var(--muted);">집계할 마크다운 문서가 없습니다.</td></tr>`
      : items
          .map(
            (it) => `<tr>
              <td><strong>${escapeHtml(it.name)}</strong><div style="font-size:10.5px;color:var(--muted);">${escapeHtml(it.providerLabel)}</div></td>
              <td>${escapeHtml(it.title)}</td>
              <td>${it.tags.length > 0 ? it.tags.map((t) => `<span class="tag-chip" style="height:20px;font-size:10.5px;margin:1px;">#${escapeHtml(t)}</span>`).join(' ') : '<span style="color:var(--muted);">-</span>'}</td>
              <td><code style="font-size:11px;" title="${escapeHtml(it.sha256)}">${escapeHtml(it.shortHash)}</code></td>
            </tr>`,
          )
          .join('');

    this.appModalEl.innerHTML = `
      <div class="modal-card" style="max-width:720px;width:94vw;">
        <div class="modal-header">
          <h2 class="modal-title">${iconSvg('hash', 17)} 문서별 태그 · SHA-256 해시 요약 (${items.length}개)</h2>
          <button type="button" class="icon-btn" id="rep-close" aria-label="닫기">${iconSvg('close', 16)}</button>
        </div>
        <div class="modal-body" style="max-height:60vh;overflow:auto;">
          <table class="report-table">
            <thead>
              <tr><th>문서</th><th>제목</th><th>태그</th><th>SHA-256</th></tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
        <div class="modal-footer">
          <button type="button" class="small-btn" id="rep-copy">마크다운 복사</button>
          <button type="button" class="small-btn accent" id="rep-open-doc">새 문서로 열기</button>
          <button type="button" class="small-btn" id="rep-done">닫기</button>
        </div>
      </div>
    `;
    this.appModalEl.classList.remove('is-hidden');

    const close = () => this.appModalEl.classList.add('is-hidden');
    this.appModalEl.querySelector('#rep-close')?.addEventListener('click', close);
    this.appModalEl.querySelector('#rep-done')?.addEventListener('click', close);
    this.appModalEl.querySelector('#rep-copy')?.addEventListener('click', () => {
      void navigator.clipboard?.writeText(markdown).then(() => this.toast('요약 마크다운을 복사했습니다.'));
    });
    this.appModalEl.querySelector('#rep-open-doc')?.addEventListener('click', async () => {
      const filename = `태그_해시_요약_${new Date().toISOString().slice(0, 10)}.md`;
      const vaultParent = this.settings.activeProvider === 'vault' ? this.getCurrentExplorerFolder().parentId : 'root';
      const entry = await this.vault.createFile(vaultParent, filename, markdown);
      this.openFileContentAsTab(
        'vault',
        vaultParent,
        { id: entry.id, name: entry.name, mimeType: 'text/markdown; charset=utf-8', kind: 'markdown', text: markdown },
        entry.path,
      );
      await this.refreshVaultTagCache();
      close();
      this.toast(`"${filename}" 문서를 생성했습니다.`);
    });
  }

  private toast(message: string, isError = false): void {
    const el = document.createElement('div');
    el.className = `toast ${isError ? 'is-error' : ''}`;
    el.textContent = message;
    this.toastContainerEl.appendChild(el);
    window.setTimeout(() => el.remove(), 3400);
  }
}
