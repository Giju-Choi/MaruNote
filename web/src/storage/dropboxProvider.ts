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
  generateCodeChallenge,
  generateCodeVerifier,
  generateState,
  getRedirectUri,
  getTokenState,
  isTokenValid,
  loadCloudConfig,
  runOAuthFlow,
  setTokenState,
} from './oauth';
import type { StorageProvider } from './provider';

interface DropboxEntry {
  '.tag': 'folder' | 'file' | 'deleted';
  id: string;
  name: string;
  path_lower?: string;
  path_display?: string;
  size?: number;
  server_modified?: string;
}

interface DropboxTokenResponse {
  access_token: string;
  refresh_token?: string;
  expires_in?: number;
  error?: string;
  error_description?: string;
}

const DBX_AUTH_URL = 'https://www.dropbox.com/oauth2/authorize';
const DBX_TOKEN_URL = 'https://api.dropboxapi.com/oauth2/token';

/**
 * HTTP header safe JSON encoder for Dropbox-API-Arg.
 * Escapes all non-ASCII characters (>= 0x7f) as \uXXXX so Korean filenames work reliably.
 */
export function encodeDropboxApiArg(value: unknown): string {
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g, (ch) => {
    const hex = ch.charCodeAt(0).toString(16).padStart(4, '0');
    return `\\u${hex}`;
  });
}

function joinDropboxPath(parentPath: string, name: string): string {
  const cleanParent = !parentPath || parentPath === '/' ? '' : parentPath.replace(/\/+$/, '');
  const cleanName = name.replace(/^\/+/, '');
  return `${cleanParent}/${cleanName}`;
}

export class DropboxProvider implements StorageProvider {
  readonly id = 'dropbox' as const;
  readonly label = 'Dropbox';
  readonly shortLabel = 'Dropbox';
  readonly rootId = '';

  isConnected(): boolean {
    const t = getTokenState('dropbox');
    return isTokenValid(t) || Boolean(t?.refreshToken);
  }

  getAccountLabel(): string | undefined {
    const t = getTokenState('dropbox');
    return t?.accountEmail || t?.accountName;
  }

  async connect(): Promise<'connected' | 'redirected'> {
    const { dropboxAppKey } = loadCloudConfig();
    if (!dropboxAppKey) {
      throw new Error('Dropbox App Key가 설정되지 않았습니다. 클라우드 설정에서 입력해 주세요.');
    }
    const redirectUri = getRedirectUri();
    const state = generateState();
    const codeVerifier = generateCodeVerifier();
    const codeChallenge = await generateCodeChallenge(codeVerifier);

    const params = new URLSearchParams({
      client_id: dropboxAppKey,
      response_type: 'code',
      redirect_uri: redirectUri,
      token_access_type: 'offline',
      state,
      code_challenge: codeChallenge,
      code_challenge_method: 'S256',
    });

    const result = await runOAuthFlow('dropbox', `${DBX_AUTH_URL}?${params.toString()}`, {
      provider: 'dropbox',
      state,
      codeVerifier,
      redirectUri,
      createdAt: Date.now(),
    });
    if (!result) return 'redirected';
    await this.finishFromCallback(result.search, state, codeVerifier, redirectUri);
    return 'connected';
  }

  async finishFromCallback(
    search: string,
    expectedState: string,
    codeVerifier: string,
    redirectUri: string,
  ): Promise<void> {
    const { dropboxAppKey } = loadCloudConfig();
    const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
    const error = params.get('error');
    if (error) throw new Error(`Dropbox 인증 실패: ${params.get('error_description') ?? error}`);
    if (expectedState && (params.get('state') ?? '') !== expectedState) {
      throw new Error('Dropbox 인증 상태(state) 검증에 실패했습니다.');
    }
    const code = params.get('code');
    if (!code) throw new Error('Dropbox 인증 코드를 받지 못했습니다.');

    const body = new URLSearchParams({
      code,
      grant_type: 'authorization_code',
      client_id: dropboxAppKey,
      redirect_uri: redirectUri,
      code_verifier: codeVerifier,
    });
    const res = await fetch(DBX_TOKEN_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body,
    });
    const data = (await res.json()) as DropboxTokenResponse;
    if (!res.ok || !data.access_token) {
      throw new Error(`Dropbox 토큰 발급 실패: ${data.error_description ?? data.error ?? res.status}`);
    }

    let accountEmail: string | undefined;
    let accountName: string | undefined;
    try {
      const accRes = await fetch('https://api.dropboxapi.com/2/users/get_current_account', {
        method: 'POST',
        headers: { Authorization: `Bearer ${data.access_token}` },
      });
      if (accRes.ok) {
        const acc = (await accRes.json()) as { email?: string; name?: { display_name?: string } };
        accountEmail = acc.email;
        accountName = acc.name?.display_name;
      }
    } catch {
      // Optional lookup
    }

    setTokenState('dropbox', {
      accessToken: data.access_token,
      refreshToken: data.refresh_token,
      expiresAt: Date.now() + Math.max(60, data.expires_in ?? 14_400) * 1000,
      accountEmail,
      accountName,
    });
  }

  disconnect(): void {
    setTokenState('dropbox', null);
  }

  private async getAccessToken(): Promise<string> {
    const current = getTokenState('dropbox');
    if (!current) throw new Error('Dropbox가 연결되어 있지 않습니다.');
    if (isTokenValid(current)) return current.accessToken;
    const { dropboxAppKey } = loadCloudConfig();
    if (!current.refreshToken || !dropboxAppKey) {
      throw new Error('Dropbox 로그인이 만료되었습니다. 다시 연결해 주세요.');
    }
    const body = new URLSearchParams({
      grant_type: 'refresh_token',
      refresh_token: current.refreshToken,
      client_id: dropboxAppKey,
    });
    const res = await fetch(DBX_TOKEN_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body,
    });
    const data = (await res.json()) as DropboxTokenResponse;
    if (!res.ok || !data.access_token) {
      setTokenState('dropbox', null);
      throw new Error('Dropbox 토큰 갱신에 실패했습니다. 다시 연결해 주세요.');
    }
    setTokenState('dropbox', {
      ...current,
      accessToken: data.access_token,
      refreshToken: data.refresh_token ?? current.refreshToken,
      expiresAt: Date.now() + Math.max(60, data.expires_in ?? 14_400) * 1000,
    });
    return data.access_token;
  }

  async listFolder(folderPath = ''): Promise<FileEntry[]> {
    const token = await this.getAccessToken();
    const res = await fetch('https://api.dropboxapi.com/2/files/list_folder', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        path: folderPath === 'root' ? '' : folderPath,
        recursive: false,
        include_deleted: false,
      }),
    });
    if (!res.ok) throw new Error(`Dropbox 목록 조회 실패 (${res.status})`);
    const data = (await res.json()) as { entries?: DropboxEntry[] };
    return (data.entries ?? [])
      .filter((e) => e['.tag'] === 'folder' || (e['.tag'] === 'file' && isSupportedFilename(e.name)))
      .map<FileEntry>((e) => ({
        id: e.path_lower ?? e.path_display ?? `/${e.name}`,
        name: e.name,
        isFolder: e['.tag'] === 'folder',
        provider: 'dropbox',
        parentId: folderPath === 'root' ? '' : folderPath,
        path: e.path_display ?? `/${e.name}`,
        mimeType: e['.tag'] === 'file' ? getMimeTypeForFilename(e.name) : undefined,
        size: e.size,
        modifiedAt: e.server_modified,
      }))
      .sort((a, b) => Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name, 'ko'));
  }

  async readFile(filePath: string): Promise<FileContent> {
    const token = await this.getAccessToken();
    const res = await fetch('https://content.dropboxapi.com/2/files/download', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Dropbox-API-Arg': encodeDropboxApiArg({ path: filePath }),
      },
    });
    if (!res.ok) throw new Error(`Dropbox 파일 열기 실패 (${res.status})`);
    const name = filePath.split('/').filter(Boolean).pop() ?? 'document.md';
    const mimeType = getMimeTypeForFilename(name);
    const kind = classifyFileKind(name, mimeType);
    if (isBinaryDocumentFilename(name, mimeType)) {
      return {
        id: filePath,
        name,
        mimeType,
        kind,
        bytes: new Uint8Array(await res.arrayBuffer()),
      };
    }
    if (isHtmlFilename(name, mimeType) || isCsvOrTsvFilename(name, mimeType)) {
      return {
        id: filePath,
        name,
        mimeType,
        kind,
        text: decodeUploadedTextBytes(new Uint8Array(await res.arrayBuffer())),
      };
    }
    return {
      id: filePath,
      name,
      mimeType,
      kind,
      text: await res.text(),
    };
  }

  async saveFile(filePath: string, content: string | Uint8Array): Promise<FileEntry> {
    const token = await this.getAccessToken();
    const body: BodyInit = typeof content === 'string' ? content : content.slice().buffer;
    const res = await fetch('https://content.dropboxapi.com/2/files/upload', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/octet-stream',
        'Dropbox-API-Arg': encodeDropboxApiArg({
          path: filePath,
          mode: 'overwrite',
          autorename: false,
          mute: true,
        }),
      },
      body,
    });
    if (!res.ok) throw new Error(`Dropbox 저장 실패 (${res.status})`);
    const meta = (await res.json()) as DropboxEntry;
    const parent = filePath.includes('/') ? filePath.slice(0, filePath.lastIndexOf('/')) : '';
    return {
      id: meta.path_lower ?? filePath,
      name: meta.name,
      isFolder: false,
      provider: 'dropbox',
      parentId: parent,
      path: meta.path_display ?? filePath,
      mimeType: getMimeTypeForFilename(meta.name),
      size: meta.size,
      modifiedAt: meta.server_modified,
    };
  }

  async createFile(parentPath: string, name: string, content: string): Promise<FileEntry> {
    const cleanName = name.trim() || '새 문서.md';
    const targetPath = joinDropboxPath(parentPath === 'root' ? '' : parentPath, cleanName);
    return this.saveFile(targetPath, content);
  }
}
