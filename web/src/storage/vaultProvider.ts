import { classifyFileKind, getMimeTypeForFilename, isDocxFilename } from '../core/fileTypes';
import type { FileContent, FileEntry, PersistedSession } from '../core/types';
import type { StorageProvider } from './provider';

interface VaultRecord {
  id: string;
  parentId: string;
  name: string;
  isFolder: boolean;
  content?: string;
  bytes?: ArrayBuffer;
  mimeType: string;
  modifiedAt: string;
}

const DB_NAME = 'maru-note-web-db';
const DB_VERSION = 1;
const STORE_FILES = 'files';
const STORE_SESSION = 'session';
const SESSION_KEY = 'current';

const STARTER_GUIDE = `---
tags: [시작하기, 마루노트, 태블릿]
---

# Maru Note 태블릿 웹앱 시작 가이드

**Maru Note (마루 노트)** 태블릿 PWA 버전입니다. 별도 서버 없이 브라우저에서 바로 동작하며, ==오프라인 보관함==과 클라우드 저장소를 한 곳에서 다룰 수 있습니다.

## 주요 기능

- [x] **편집 / 분할 / 읽기** 3가지 모드 전환
- [x] **라이트 / 세피아 / 다크** 테마 지원 (태블릿 장시간 읽기 최적화)
- [x] **하단 멀티 탭** 및 \`+\` 버튼으로 여러 문서 동시 작업
- [x] **5가지 저장소 연결**: 오프라인 보관함 · 로컬/iCloud · Google Drive · OneDrive · Dropbox
- [ ] 우측 상단 **클라우드 버튼**에서 내 계정 연결해 보기

## 지원 파일 형식

| 분류 | 확장자 | 비고 |
| --- | --- | --- |
| 마크다운 | \`.md\`, \`.markdown\`, \`.mdown\`, \`.mdx\` | 실시간 미리보기 · 태그 · 목차 · 형광펜 |
| 코드/텍스트 | \`.sql\`, \`.py\`, \`.bat\`, \`.cmd\`, \`.json\`, \`.txt\` | 구문 강조 및 \`편집/읽기\` 전용 모드 |
| PDF | \`.pdf\` | 브라우저 열람 및 **MD로 변환** 지원 |

> **팁**: iPad에서는 Safari의 \`공유 → 홈 화면에 추가\`를, Android 태블릿에서는 Chrome의 \`앱 설치\`를 누르면 전체 화면 앱처럼 사용할 수 있습니다.

\`\`\`sql
SELECT title, updated_at
FROM notes
WHERE tag = '마루노트'
ORDER BY updated_at DESC;
\`\`\`

#업무 #노트정리
`;

const MEETING_TEMPLATE = `---
tags: [회의록, 업무]
---

# 회의록 템플릿

- **일시**: 2026-12-22 10:00
- **참석자**: 
- **목적**: 

## 주요 논의 사항

1. 첫 번째 안건
2. 두 번째 안건

## 결정 사항 및 할 일

- [ ] 담당자 확인 및 일정 공유
- [ ] ==다음 주 검토 문서== Google Drive 업로드

> 회의 종료 후 하단 탭 또는 상단 저장 버튼(\`Ctrl+S\`)으로 보관하세요.
`;

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_FILES)) {
        const files = db.createObjectStore(STORE_FILES, { keyPath: 'id' });
        files.createIndex('parentId', 'parentId', { unique: false });
      }
      if (!db.objectStoreNames.contains(STORE_SESSION)) {
        db.createObjectStore(STORE_SESSION);
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error('IndexedDB 열기 실패'));
  });
}

function reqPromise<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error('IndexedDB 요청 실패'));
  });
}

export class VaultProvider implements StorageProvider {
  readonly id = 'vault' as const;
  readonly label = '오프라인 보관함';
  readonly shortLabel = '보관함';
  readonly rootId = 'root';
  private seeded = false;

  isConnected(): boolean {
    return typeof indexedDB !== 'undefined';
  }

  private async ensureSeeded(): Promise<void> {
    if (this.seeded || typeof indexedDB === 'undefined') return;
    const db = await openDb();
    const tx = db.transaction(STORE_FILES, 'readonly');
    const count = await reqPromise(tx.objectStore(STORE_FILES).count());
    db.close();
    if (count === 0) {
      const now = new Date().toISOString();
      await this.putRecord({
        id: 'vault-welcome',
        parentId: 'root',
        name: 'Maru Note 태블릿 시작 가이드.md',
        isFolder: false,
        content: STARTER_GUIDE,
        mimeType: 'text/markdown; charset=utf-8',
        modifiedAt: now,
      });
      await this.putRecord({
        id: 'vault-meeting',
        parentId: 'root',
        name: '회의록 템플릿.md',
        isFolder: false,
        content: MEETING_TEMPLATE,
        mimeType: 'text/markdown; charset=utf-8',
        modifiedAt: now,
      });
    }
    this.seeded = true;
  }

  private async putRecord(record: VaultRecord): Promise<void> {
    const db = await openDb();
    const tx = db.transaction(STORE_FILES, 'readwrite');
    await reqPromise(tx.objectStore(STORE_FILES).put(record));
    db.close();
  }

  private async getRecord(id: string): Promise<VaultRecord | undefined> {
    const db = await openDb();
    const tx = db.transaction(STORE_FILES, 'readonly');
    const rec = await reqPromise<VaultRecord | undefined>(tx.objectStore(STORE_FILES).get(id));
    db.close();
    return rec;
  }

  private toEntry(rec: VaultRecord): FileEntry {
    return {
      id: rec.id,
      name: rec.name,
      isFolder: rec.isFolder,
      provider: 'vault',
      parentId: rec.parentId,
      path: `보관함/${rec.name}`,
      mimeType: rec.mimeType,
      size: rec.bytes ? rec.bytes.byteLength : rec.content?.length ?? 0,
      modifiedAt: rec.modifiedAt,
    };
  }

  async listFolder(folderId = 'root'): Promise<FileEntry[]> {
    await this.ensureSeeded();
    const db = await openDb();
    const tx = db.transaction(STORE_FILES, 'readonly');
    const index = tx.objectStore(STORE_FILES).index('parentId');
    const rows = await reqPromise<VaultRecord[]>(index.getAll(folderId));
    db.close();
    return rows
      .map((r) => this.toEntry(r))
      .sort((a, b) => Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name, 'ko'));
  }

  async listAllTextDocs(): Promise<Array<{ entry: FileEntry; content: string }>> {
    await this.ensureSeeded();
    const db = await openDb();
    const tx = db.transaction(STORE_FILES, 'readonly');
    const rows = await reqPromise<VaultRecord[]>(tx.objectStore(STORE_FILES).getAll());
    db.close();
    return rows
      .filter((r) => !r.isFolder && typeof r.content === 'string')
      .map((r) => ({ entry: this.toEntry(r), content: r.content ?? '' }));
  }

  async readFile(fileId: string): Promise<FileContent> {
    await this.ensureSeeded();
    const rec = await this.getRecord(fileId);
    if (!rec) throw new Error('보관함에서 파일을 찾을 수 없습니다.');
    const kind = classifyFileKind(rec.name, rec.mimeType);
    if ((kind === 'pdf' || isDocxFilename(rec.name, rec.mimeType)) && rec.bytes) {
      return {
        id: rec.id,
        name: rec.name,
        mimeType: rec.mimeType,
        kind,
        bytes: new Uint8Array(rec.bytes),
        modifiedAt: rec.modifiedAt,
      };
    }
    return {
      id: rec.id,
      name: rec.name,
      mimeType: rec.mimeType,
      kind,
      text: rec.content ?? '',
      modifiedAt: rec.modifiedAt,
    };
  }

  async saveFile(fileId: string, content: string | Uint8Array, mimeType?: string): Promise<FileEntry> {
    await this.ensureSeeded();
    const existing = await this.getRecord(fileId);
    if (!existing) throw new Error('저장할 보관함 파일을 찾을 수 없습니다.');
    const updated: VaultRecord = {
      ...existing,
      mimeType: mimeType ?? existing.mimeType,
      modifiedAt: new Date().toISOString(),
    };
    if (typeof content === 'string') {
      updated.content = content;
    } else {
      updated.bytes = content.slice().buffer;
    }
    await this.putRecord(updated);
    return this.toEntry(updated);
  }

  async createFile(parentId: string, name: string, content: string): Promise<FileEntry> {
    await this.ensureSeeded();
    const cleanName = name.trim() || '새 문서.md';
    const rec: VaultRecord = {
      id: `vault-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      parentId: parentId || 'root',
      name: cleanName,
      isFolder: false,
      content,
      mimeType: getMimeTypeForFilename(cleanName),
      modifiedAt: new Date().toISOString(),
    };
    await this.putRecord(rec);
    return this.toEntry(rec);
  }

  async createFolder(parentId: string, name: string): Promise<FileEntry> {
    await this.ensureSeeded();
    const cleanName = name.trim() || '새 폴더';
    const rec: VaultRecord = {
      id: `vault-dir-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      parentId: parentId || 'root',
      name: cleanName,
      isFolder: true,
      mimeType: 'inode/directory',
      modifiedAt: new Date().toISOString(),
    };
    await this.putRecord(rec);
    return this.toEntry(rec);
  }

  async deleteFile(fileId: string): Promise<void> {
    const db = await openDb();
    const tx = db.transaction(STORE_FILES, 'readwrite');
    await reqPromise(tx.objectStore(STORE_FILES).delete(fileId));
    db.close();
  }

  async saveSession(session: PersistedSession): Promise<void> {
    if (typeof indexedDB === 'undefined') return;
    const db = await openDb();
    const tx = db.transaction(STORE_SESSION, 'readwrite');
    await reqPromise(tx.objectStore(STORE_SESSION).put(session, SESSION_KEY));
    db.close();
  }

  async loadSession(): Promise<PersistedSession | null> {
    if (typeof indexedDB === 'undefined') return null;
    const db = await openDb();
    const tx = db.transaction(STORE_SESSION, 'readonly');
    const val = await reqPromise<PersistedSession | undefined>(tx.objectStore(STORE_SESSION).get(SESSION_KEY));
    db.close();
    return val ?? null;
  }
}
