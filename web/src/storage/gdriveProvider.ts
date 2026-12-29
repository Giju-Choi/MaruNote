import { decodeUploadedTextBytes } from '../core/docImportCodec';
import {
  classifyFileKind,
  getMimeTypeForFilename,
  isBinaryDocumentFilename,
  isCsvOrTsvFilename,
  isHtmlFilename,
  isSupportedFilename,
} from '../core/fileTypes';
import type { FileContent, FileEntry } from '../core/types';
import {
  generateState,
  getRedirectUri,
  getTokenState,
  isTokenValid,
  loadCloudConfig,
  runOAuthFlow,
  setTokenState,
} from './oauth';
import type { StorageProvider } from './provider';

const DRIVE_FOLDER_MIME = 'application/vnd.google-apps.folder';

interface DriveFileJson {
  id: string;
  name: string;
  mimeType: string;
  size?: string;
  modifiedTime?: string;
  parents?: string[];
}

export class GoogleDriveProvider implements StorageProvider {
  readonly id = 'gdrive' as const;
  readonly label = 'Google Drive';
  readonly shortLabel = 'Drive';
  readonly rootId = 'root';

  isConnected(): boolean {
    return isTokenValid(getTokenState('gdrive'));
  }

  getAccountLabel(): string | undefined {
    const t = getTokenState('gdrive');
    return t?.accountEmail || t?.accountName;
  }

  async connect(): Promise<'connected' | 'redirected'> {
    const { googleClientId } = loadCloudConfig();
    if (!googleClientId) {
      throw new Error('Google OAuth Client ID가 설정되지 않았습니다. 클라우드 설정에서 입력해 주세요.');
    }
    const redirectUri = getRedirectUri();
    const state = generateState();
    const params = new URLSearchParams({
      client_id: googleClientId,
      redirect_uri: redirectUri,
      response_type: 'token',
      scope: 'https://www.googleapis.com/auth/drive email profile',
      include_granted_scopes: 'true',
      prompt: 'select_account',
      state,
    });
    const authUrl = `https://accounts.google.com/o/oauth2/v2/auth?${params.toString()}`;
    const result = await runOAuthFlow('gdrive', authUrl, {
      provider: 'gdrive',
      state,
      redirectUri,
      createdAt: Date.now(),
    });
    if (!result) return 'redirected';
    await this.finishFromCallback(result.hash, state);
    return 'connected';
  }

  async finishFromCallback(hash: string, expectedState: string): Promise<void> {
    const raw = hash.startsWith('#') ? hash.slice(1) : hash;
    const params = new URLSearchParams(raw);
    const error = params.get('error');
    if (error) throw new Error(`Google Drive 인증 실패: ${error}`);
    const state = params.get('state') ?? '';
    if (expectedState && state !== expectedState) {
      throw new Error('Google Drive 인증 상태(state) 검증에 실패했습니다.');
    }
    const accessToken = params.get('access_token');
    if (!accessToken) throw new Error('Google Drive 액세스 토큰을 받지 못했습니다.');
    const expiresIn = Number(params.get('expires_in') ?? '3600');
    let accountEmail: string | undefined;
    let accountName: string | undefined;
    try {
      const aboutRes = await fetch(
        'https://www.googleapis.com/drive/v3/about?fields=user(emailAddress,displayName)',
        { headers: { Authorization: `Bearer ${accessToken}` } },
      );
      if (aboutRes.ok) {
        const about = (await aboutRes.json()) as { user?: { emailAddress?: string; displayName?: string } };
        accountEmail = about.user?.emailAddress;
        accountName = about.user?.displayName;
      }
    } catch {
      // Ignore optional profile lookup failure
    }
    setTokenState('gdrive', {
      accessToken,
      expiresAt: Date.now() + Math.max(60, expiresIn) * 1000,
      accountEmail,
      accountName,
    });
  }

  disconnect(): void {
    setTokenState('gdrive', null);
  }

  private getAccessToken(): string {
    const state = getTokenState('gdrive');
    if (!isTokenValid(state)) {
      throw new Error('Google Drive 로그인이 만료되었습니다. 다시 연결해 주세요.');
    }
    return state!.accessToken;
  }

  async listFolder(folderId = 'root'): Promise<FileEntry[]> {
    const token = this.getAccessToken();
    const safeParent = (folderId || 'root').replace(/'/g, "\\'");
    const q = `'${safeParent}' in parents and trashed = false`;
    const params = new URLSearchParams({
      q,
      pageSize: '200',
      fields: 'files(id,name,mimeType,size,modifiedTime,parents)',
      orderBy: 'folder,name',
    });
    const res = await fetch(`https://www.googleapis.com/drive/v3/files?${params.toString()}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) throw new Error(`Google Drive 목록 조회 실패 (${res.status})`);
    const data = (await res.json()) as { files?: DriveFileJson[] };
    const files = data.files ?? [];
    return files
      .filter((f) => f.mimeType === DRIVE_FOLDER_MIME || isSupportedFilename(f.name, f.mimeType))
      .map<FileEntry>((f) => ({
        id: f.id,
        name: f.name,
        isFolder: f.mimeType === DRIVE_FOLDER_MIME,
        provider: 'gdrive',
        parentId: folderId || 'root',
        path: `Google Drive/${f.name}`,
        mimeType: f.mimeType,
        size: f.size ? Number(f.size) : undefined,
        modifiedAt: f.modifiedTime,
      }))
      .sort((a, b) => Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name, 'ko'));
  }

  async readFile(fileId: string): Promise<FileContent> {
    const token = this.getAccessToken();
    const metaRes = await fetch(
      `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(fileId)}?fields=id,name,mimeType,modifiedTime`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (!metaRes.ok) throw new Error(`Google Drive 파일 정보 조회 실패 (${metaRes.status})`);
    const meta = (await metaRes.json()) as DriveFileJson;
    const contentRes = await fetch(
      `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(fileId)}?alt=media`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (!contentRes.ok) throw new Error(`Google Drive 파일 열기 실패 (${contentRes.status})`);
    const kind = classifyFileKind(meta.name, meta.mimeType);
    if (isBinaryDocumentFilename(meta.name, meta.mimeType)) {
      return {
        id: meta.id,
        name: meta.name,
        mimeType: meta.mimeType,
        kind,
        bytes: new Uint8Array(await contentRes.arrayBuffer()),
        modifiedAt: meta.modifiedTime,
      };
    }
    if (isHtmlFilename(meta.name, meta.mimeType) || isCsvOrTsvFilename(meta.name, meta.mimeType)) {
      return {
        id: meta.id,
        name: meta.name,
        mimeType: meta.mimeType,
        kind,
        text: decodeUploadedTextBytes(new Uint8Array(await contentRes.arrayBuffer())),
        modifiedAt: meta.modifiedTime,
      };
    }
    return {
      id: meta.id,
      name: meta.name,
      mimeType: meta.mimeType,
      kind,
      text: await contentRes.text(),
      modifiedAt: meta.modifiedTime,
    };
  }

  async saveFile(fileId: string, content: string | Uint8Array, mimeType?: string): Promise<FileEntry> {
    const token = this.getAccessToken();
    const body: BodyInit = typeof content === 'string' ? content : content.slice().buffer;
    const res = await fetch(
      `https://www.googleapis.com/upload/drive/v3/files/${encodeURIComponent(fileId)}?uploadType=media&fields=id,name,mimeType,size,modifiedTime,parents`,
      {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': mimeType ?? 'text/markdown; charset=utf-8',
        },
        body,
      },
    );
    if (!res.ok) throw new Error(`Google Drive 저장 실패 (${res.status})`);
    const meta = (await res.json()) as DriveFileJson;
    return {
      id: meta.id,
      name: meta.name,
      isFolder: false,
      provider: 'gdrive',
      parentId: meta.parents?.[0] ?? 'root',
      path: `Google Drive/${meta.name}`,
      mimeType: meta.mimeType,
      size: meta.size ? Number(meta.size) : undefined,
      modifiedAt: meta.modifiedTime,
    };
  }

  async createFile(parentId: string, name: string, content: string): Promise<FileEntry> {
    const token = this.getAccessToken();
    const cleanName = name.trim() || '새 문서.md';
    const mimeType = getMimeTypeForFilename(cleanName);
    const boundary = `maru_note_${Date.now()}`;
    const metadata = JSON.stringify({
      name: cleanName,
      mimeType: mimeType.split(';')[0],
      parents: [parentId || 'root'],
    });
    const multipartBody = [
      `--${boundary}`,
      'Content-Type: application/json; charset=UTF-8',
      '',
      metadata,
      `--${boundary}`,
      `Content-Type: ${mimeType}`,
      '',
      content,
      `--${boundary}--`,
      '',
    ].join('\r\n');

    const res = await fetch(
      'https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,mimeType,size,modifiedTime,parents',
      {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': `multipart/related; boundary=${boundary}`,
        },
        body: multipartBody,
      },
    );
    if (!res.ok) throw new Error(`Google Drive 파일 생성 실패 (${res.status})`);
    const meta = (await res.json()) as DriveFileJson;
    return {
      id: meta.id,
      name: meta.name,
      isFolder: false,
      provider: 'gdrive',
      parentId: parentId || 'root',
      path: `Google Drive/${meta.name}`,
      mimeType: meta.mimeType,
      size: meta.size ? Number(meta.size) : undefined,
      modifiedAt: meta.modifiedTime,
    };
  }
}
