import type { PdfAnnotation } from './pdfEditor';

export type StorageProviderId = 'vault' | 'local' | 'gdrive' | 'onedrive' | 'dropbox';

export type DocKind = 'markdown' | 'code' | 'pdf' | 'docx' | 'compare';

export type EditorMode = 'wysiwyg' | 'split' | 'raw' | 'read';

export type ThemeName = 'light' | 'sepia' | 'dark';

export type SidebarTab = 'toc' | 'files' | 'tags';

export interface CompareTabData {
  mode: 'files' | 'original-vs-draft';
  leftTitle: string;
  rightTitle: string;
  leftText: string;
  rightText: string;
  sourceTabId?: string;
  leftSourceTabId?: string;
  rightSourceTabId?: string;
}

export interface FileEntry {
  id: string;
  name: string;
  isFolder: boolean;
  provider: StorageProviderId;
  parentId: string;
  path?: string;
  mimeType?: string;
  size?: number;
  modifiedAt?: string;
}

export interface FileContent {
  id: string;
  name: string;
  mimeType: string;
  kind: DocKind;
  text?: string;
  bytes?: Uint8Array;
  modifiedAt?: string;
}

export interface DocumentTabState {
  tabId: string;
  provider: StorageProviderId;
  fileId: string;
  parentId: string;
  name: string;
  displayPath: string;
  kind: DocKind;
  content: string;
  savedContent: string;
  pdfBytes?: Uint8Array;
  pdfAnnotations?: PdfAnnotation[];
  docxBytes?: Uint8Array;
  docxHtml?: string;
  docxHeadings?: HeadingItem[];
  compareData?: CompareTabData;
  dirty: boolean;
  mode: EditorMode;
  tags: string[];
  scrollRatio: number;
  pdfPage: number;
  pdfZoom: number;
  isEphemeral?: boolean;
  isPreview?: boolean;
}

export interface CloudConfig {
  googleClientId: string;
  oneDriveClientId: string;
  dropboxAppKey: string;
}

export interface CloudTokenState {
  accessToken: string;
  refreshToken?: string;
  expiresAt?: number;
  accountEmail?: string;
  accountName?: string;
}

export interface PendingOAuthRedirect {
  provider: 'gdrive' | 'onedrive' | 'dropbox';
  state: string;
  codeVerifier?: string;
  redirectUri: string;
  createdAt: number;
}

export interface BreadcrumbItem {
  id: string;
  name: string;
}

export interface AppSettings {
  theme: ThemeName;
  zoom: number;
  syncScroll: boolean;
  sidebarOpen: boolean;
  sidebarTab: SidebarTab;
  activeProvider: StorageProviderId;
  folderDoubleClick?: boolean;
}

export interface PersistedSession {
  tabs: Array<{
    tabId: string;
    provider: StorageProviderId;
    fileId: string;
    parentId: string;
    name: string;
    displayPath: string;
    kind: DocKind;
    content: string;
    savedContent: string;
    dirty: boolean;
    mode: EditorMode;
    isEphemeral?: boolean;
    isPreview?: boolean;
  }>;
  activeTabId: string | null;
  settings: AppSettings;
}

export interface HeadingItem {
  id: string;
  level: number;
  text: string;
  line: number;
}

export interface DocumentStats {
  chars: number;
  charsNoSpaces: number;
  words: number;
  lines: number;
}
