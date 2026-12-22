import type { FileContent, FileEntry, StorageProviderId } from '../core/types';

export interface StorageProvider {
  readonly id: StorageProviderId;
  readonly label: string;
  readonly shortLabel: string;
  readonly rootId: string;
  isConnected(): boolean;
  listFolder(folderId?: string): Promise<FileEntry[]>;
  readFile(fileId: string): Promise<FileContent>;
  saveFile(fileId: string, content: string | Uint8Array, mimeType?: string): Promise<FileEntry>;
  createFile(parentId: string, name: string, content: string): Promise<FileEntry>;
  deleteFile?(fileId: string): Promise<void>;
  disconnect?(): void;
}
