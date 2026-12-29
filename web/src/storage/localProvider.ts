import { decodeUploadedTextBytes } from '../core/docImportCodec';
import {
  classifyFileKind,
  DOCX_MIME,
  FILE_ACCEPT_ATTR,
  getMimeTypeForFilename,
  isBinaryDocumentFilename,
  isCsvOrTsvFilename,
  isHtmlFilename,
  isSupportedFilename,
  PPTX_MIME,
} from '../core/fileTypes';
import { downloadBlob } from '../core/exporter';
import type { FileContent, FileEntry } from '../core/types';
import type { StorageProvider } from './provider';

interface LocalHandleRecord {
  entry: FileEntry;
  fileHandle?: FileSystemFileHandle;
  dirHandle?: FileSystemDirectoryHandle;
  fallbackFile?: File;
}

type WinWithFsAccess = Window & {
  showOpenFilePicker?: (opts?: Record<string, unknown>) => Promise<FileSystemFileHandle[]>;
  showDirectoryPicker?: () => Promise<FileSystemDirectoryHandle>;
  showSaveFilePicker?: (opts?: Record<string, unknown>) => Promise<FileSystemFileHandle>;
};

export function isAppleDevice(
  nav: { userAgent?: string; platform?: string; maxTouchPoints?: number } | undefined =
    typeof navigator !== 'undefined' ? navigator : undefined,
): boolean {
  if (!nav) return false;
  const ua = nav.userAgent ?? '';
  const platform = nav.platform ?? '';
  if (/iPad|iPhone|iPod/i.test(ua)) return true;
  if (/Macintosh|Mac OS X/i.test(ua) || /Mac/i.test(platform)) return true;
  return false;
}

export class LocalProvider implements StorageProvider {
  readonly id = 'local' as const;
  readonly label = isAppleDevice() ? '기기 · iCloud' : '기기 로컬';
  readonly shortLabel = '로컬';
  readonly rootId = 'root';

  private records = new Map<string, LocalHandleRecord>();
  private currentDirId = 'root';

  isConnected(): boolean {
    return true;
  }

  hasDirectoryPicker(): boolean {
    return typeof (window as WinWithFsAccess).showDirectoryPicker === 'function';
  }

  async pickFiles(): Promise<FileContent[]> {
    const win = window as WinWithFsAccess;
    if (typeof win.showOpenFilePicker === 'function') {
      const handles = await win.showOpenFilePicker({
        multiple: true,
        types: [
          {
            description: '지원 문서 (MD, TXT, 코드, PDF, DOCX, PPTX, HTML, CSV/TSV)',
            accept: {
              'text/markdown': ['.md', '.markdown', '.mdown', '.mdx'],
              'text/plain': ['.txt', '.sql', '.py', '.bat', '.cmd', '.yaml', '.yml', '.xml', '.log', '.ini'],
              'application/json': ['.json'],
              'application/pdf': ['.pdf'],
              [DOCX_MIME]: ['.docx'],
              [PPTX_MIME]: ['.pptx'],
              'text/html': ['.html', '.htm'],
              'text/csv': ['.csv'],
              'text/tab-separated-values': ['.tsv'],
            },
          },
        ],
      });
      const opened: FileContent[] = [];
      for (const handle of handles) {
        const file = await handle.getFile();
        const id = `local-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
        const entry: FileEntry = {
          id,
          name: file.name,
          isFolder: false,
          provider: 'local',
          parentId: this.rootId,
          path: `로컬/${file.name}`,
          mimeType: file.type || getMimeTypeForFilename(file.name),
          size: file.size,
          modifiedAt: new Date(file.lastModified).toISOString(),
        };
        this.records.set(id, { entry, fileHandle: handle });
        opened.push(await this.readFileObject(id, file));
      }
      return opened;
    }

    // Universal fallback for iPadOS Safari (Files app -> iCloud Drive / On My iPad)
    return new Promise((resolve) => {
      const input = document.createElement('input');
      input.type = 'file';
      input.multiple = true;
      input.accept = FILE_ACCEPT_ATTR;
      input.onchange = async () => {
        const list = Array.from(input.files ?? []);
        const opened: FileContent[] = [];
        for (const file of list) {
          const id = `local-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
          const entry: FileEntry = {
            id,
            name: file.name,
            isFolder: false,
            provider: 'local',
            parentId: this.rootId,
            path: `로컬/${file.name}`,
            mimeType: file.type || getMimeTypeForFilename(file.name),
            size: file.size,
            modifiedAt: new Date(file.lastModified).toISOString(),
          };
          this.records.set(id, { entry, fallbackFile: file });
          opened.push(await this.readFileObject(id, file));
        }
        resolve(opened);
      };
      input.click();
    });
  }

  async pickFolder(): Promise<string | null> {
    const win = window as WinWithFsAccess;
    if (typeof win.showDirectoryPicker !== 'function') return null;
    const dirHandle = await win.showDirectoryPicker();
    const id = `local-dir-${Date.now()}`;
    this.records.set(id, {
      entry: {
        id,
        name: dirHandle.name,
        isFolder: true,
        provider: 'local',
        parentId: this.rootId,
        path: dirHandle.name,
      },
      dirHandle,
    });
    this.currentDirId = id;
    return id;
  }

  private async readFileObject(id: string, file: File): Promise<FileContent> {
    const mimeType = file.type || getMimeTypeForFilename(file.name);
    const kind = classifyFileKind(file.name, mimeType);
    if (isBinaryDocumentFilename(file.name, mimeType)) {
      const buf = await file.arrayBuffer();
      return { id, name: file.name, mimeType, kind, bytes: new Uint8Array(buf), modifiedAt: new Date(file.lastModified).toISOString() };
    }
    if (isHtmlFilename(file.name, mimeType) || isCsvOrTsvFilename(file.name, mimeType)) {
      const buf = await file.arrayBuffer();
      const text = decodeUploadedTextBytes(new Uint8Array(buf));
      return { id, name: file.name, mimeType, kind, text, modifiedAt: new Date(file.lastModified).toISOString() };
    }
    const text = await file.text();
    return { id, name: file.name, mimeType, kind, text, modifiedAt: new Date(file.lastModified).toISOString() };
  }

  async listFolder(folderId = this.rootId): Promise<FileEntry[]> {
    const targetId = folderId === 'root' && this.currentDirId !== 'root' ? this.currentDirId : folderId;
    const rec = this.records.get(targetId);
    if (rec?.dirHandle) {
      const entries: FileEntry[] = [];
      const iterable = rec.dirHandle as FileSystemDirectoryHandle & {
        entries: () => AsyncIterable<[string, FileSystemHandle]>;
      };
      for await (const [name, handle] of iterable.entries()) {
        if (handle.kind === 'directory') {
          const childId = `local-dir-${targetId}-${name}`;
          const entry: FileEntry = {
            id: childId,
            name,
            isFolder: true,
            provider: 'local',
            parentId: targetId,
            path: `${rec.entry.path}/${name}`,
          };
          this.records.set(childId, { entry, dirHandle: handle as FileSystemDirectoryHandle });
          entries.push(entry);
        } else if (isSupportedFilename(name)) {
          const childId = `local-file-${targetId}-${name}`;
          const fh = handle as FileSystemFileHandle;
          const entry: FileEntry = {
            id: childId,
            name,
            isFolder: false,
            provider: 'local',
            parentId: targetId,
            path: `${rec.entry.path}/${name}`,
            mimeType: getMimeTypeForFilename(name),
          };
          this.records.set(childId, { entry, fileHandle: fh });
          entries.push(entry);
        }
      }
      return entries.sort((a, b) => Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name, 'ko'));
    }

    return Array.from(this.records.values())
      .map((r) => r.entry)
      .filter((e) => !e.isFolder);
  }

  async readFile(fileId: string): Promise<FileContent> {
    const rec = this.records.get(fileId);
    if (!rec) throw new Error('로컬 파일 핸들을 찾을 수 없습니다. 파일을 다시 열어 주세요.');
    if (rec.fileHandle) {
      const file = await rec.fileHandle.getFile();
      return this.readFileObject(fileId, file);
    }
    if (rec.fallbackFile) {
      return this.readFileObject(fileId, rec.fallbackFile);
    }
    throw new Error('읽을 수 없는 로컬 항목입니다.');
  }

  async saveFile(fileId: string, content: string | Uint8Array, mimeType?: string): Promise<FileEntry> {
    const rec = this.records.get(fileId);
    const filename = rec?.entry.name ?? 'document.md';
    const resolvedMime = mimeType ?? rec?.entry.mimeType ?? getMimeTypeForFilename(filename);

    if (rec?.fileHandle) {
      try {
        const writable = await rec.fileHandle.createWritable();
        await writable.write(typeof content === 'string' ? content : content.slice().buffer);
        await writable.close();
        rec.entry.modifiedAt = new Date().toISOString();
        return rec.entry;
      } catch {
        // Fallback to download if browser revokes write permission
      }
    }

    downloadBlob(filename, content, resolvedMime);
    if (rec) {
      rec.entry.modifiedAt = new Date().toISOString();
      return rec.entry;
    }
    return {
      id: fileId,
      name: filename,
      isFolder: false,
      provider: 'local',
      parentId: this.rootId,
      path: `로컬/${filename}`,
      mimeType: resolvedMime,
      modifiedAt: new Date().toISOString(),
    };
  }

  hasDirectoryHandle(folderId?: string): boolean {
    const targetId = !folderId || folderId === 'root' ? this.currentDirId : folderId;
    return Boolean(this.records.get(targetId)?.dirHandle);
  }

  async createFile(parentId: string, name: string, content: string): Promise<FileEntry> {
    const cleanName = name.trim() || '새 문서.md';
    const targetId = (!parentId || parentId === 'root') && this.currentDirId !== 'root' ? this.currentDirId : parentId;
    const dirRec = this.records.get(targetId);

    if (dirRec?.dirHandle) {
      try {
        const handle = await dirRec.dirHandle.getFileHandle(cleanName, { create: true });
        const writable = await handle.createWritable();
        await writable.write(content);
        await writable.close();
        const childId = `local-file-${targetId}-${handle.name}`;
        const entry: FileEntry = {
          id: childId,
          name: handle.name,
          isFolder: false,
          provider: 'local',
          parentId: targetId,
          path: `${dirRec.entry.path}/${handle.name}`,
          mimeType: getMimeTypeForFilename(handle.name),
          modifiedAt: new Date().toISOString(),
        };
        this.records.set(childId, { entry, fileHandle: handle });
        return entry;
      } catch {
        // Fallback to save picker or download if browser blocks direct write
      }
    }

    const win = window as WinWithFsAccess;
    if (typeof win.showSaveFilePicker === 'function') {
      const pickerOpts: Record<string, unknown> = { suggestedName: cleanName };
      if (dirRec?.dirHandle) pickerOpts.startIn = dirRec.dirHandle;
      const handle = await win.showSaveFilePicker(pickerOpts);
      const writable = await handle.createWritable();
      await writable.write(content);
      await writable.close();
      const id = `local-${Date.now()}`;
      const entry: FileEntry = {
        id,
        name: handle.name,
        isFolder: false,
        provider: 'local',
        parentId: targetId || this.rootId,
        path: `${dirRec?.entry.path ?? '로컬'}/${handle.name}`,
        mimeType: getMimeTypeForFilename(handle.name),
        modifiedAt: new Date().toISOString(),
      };
      this.records.set(id, { entry, fileHandle: handle });
      return entry;
    }
    const id = `local-${Date.now()}`;
    downloadBlob(cleanName, content, getMimeTypeForFilename(cleanName));
    const entry: FileEntry = {
      id,
      name: cleanName,
      isFolder: false,
      provider: 'local',
      parentId: this.rootId,
      path: `로컬/${cleanName}`,
      mimeType: getMimeTypeForFilename(cleanName),
      modifiedAt: new Date().toISOString(),
    };
    this.records.set(id, { entry });
    return entry;
  }
}
