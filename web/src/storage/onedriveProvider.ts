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

interface GraphItem {
  id: string;
  name: string;
  size?: number;
  lastModifiedDateTime?: string;
  folder?: { childCount: number };
  file?: { mimeType?: string };
  parentReference?: { id?: string; path?: string };
}

interface TokenResponse {
  access_token: string;
  refresh_token?: string;
  expires_in?: number;
  error?: string;
  error_description?: string;
}

const MS_AUTH_URL = 'https://login.microsoftonline.com/common/oauth2/v2.0/authorize';
const MS_TOKEN_URL = 'https://login.microsoftonline.com/common/oauth2/v2.0/token';
const GRAPH_SCOPE = 'Files.ReadWrite offline_access User.Read';

export class OneDriveProvider implements StorageProvider {
  readonly id = 'onedrive' as const;
  readonly label = 'Microsoft OneDrive';
  readonly shortLabel = 'OneDrive';
  readonly rootId = 'root';

  isConnected(): boolean {
    const t = getTokenState('onedrive');
    return isTokenValid(t) || Boolean(t?.refreshToken);
  }

  getAccountLabel(): string | undefined {
    const t = getTokenState('onedrive');
    return t?.accountEmail || t?.accountName;
  }

  async connect(): Promise<'connected' | 'redirected'> {
    const { oneDriveClientId } = loadCloudConfig();
    if (!oneDriveClientId) {
      throw new Error('OneDrive(Microsoft Entra) Client ID가 설정되지 않았습니다. 클라우드 설정에서 입력해 주세요.');
    }
    const redirectUri = getRedirectUri();
    const state = generateState();
    const codeVerifier = generateCodeVerifier();
    const codeChallenge = await generateCodeChallenge(codeVerifier);

    const params = new URLSearchParams({
      client_id: oneDriveClientId,
      response_type: 'code',
      redirect_uri: redirectUri,
      response_mode: 'query',
      scope: GRAPH_SCOPE,
      state,
      code_challenge: codeChallenge,
      code_challenge_method: 'S256',
      prompt: 'select_account',
    });

    const result = await runOAuthFlow('onedrive', `${MS_AUTH_URL}?${params.toString()}`, {
      provider: 'onedrive',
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
    const { oneDriveClientId } = loadCloudConfig();
    const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
    const error = params.get('error');
    if (error) throw new Error(`OneDrive 인증 실패: ${params.get('error_description') ?? error}`);
    if (expectedState && (params.get('state') ?? '') !== expectedState) {
      throw new Error('OneDrive 인증 상태(state) 검증에 실패했습니다.');
    }
    const code = params.get('code');
    if (!code) throw new Error('OneDrive 인증 코드를 받지 못했습니다.');

    const body = new URLSearchParams({
      client_id: oneDriveClientId,
      grant_type: 'authorization_code',
      code,
      redirect_uri: redirectUri,
      code_verifier: codeVerifier,
      scope: GRAPH_SCOPE,
    });
    const res = await fetch(MS_TOKEN_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body,
    });
    const data = (await res.json()) as TokenResponse;
    if (!res.ok || !data.access_token) {
      throw new Error(`OneDrive 토큰 발급 실패: ${data.error_description ?? data.error ?? res.status}`);
    }

    let accountEmail: string | undefined;
    let accountName: string | undefined;
    try {
      const meRes = await fetch('https://graph.microsoft.com/v1.0/me?$select=displayName,mail,userPrincipalName', {
        headers: { Authorization: `Bearer ${data.access_token}` },
      });
      if (meRes.ok) {
        const me = (await meRes.json()) as { displayName?: string; mail?: string; userPrincipalName?: string };
        accountEmail = me.mail || me.userPrincipalName;
        accountName = me.displayName;
      }
    } catch {
      // Optional lookup
    }

    setTokenState('onedrive', {
      accessToken: data.access_token,
      refreshToken: data.refresh_token,
      expiresAt: Date.now() + Math.max(60, data.expires_in ?? 3600) * 1000,
      accountEmail,
      accountName,
    });
  }

  disconnect(): void {
    setTokenState('onedrive', null);
  }

  private async getAccessToken(): Promise<string> {
    const current = getTokenState('onedrive');
    if (!current) throw new Error('OneDrive가 연결되어 있지 않습니다.');
    if (isTokenValid(current)) return current.accessToken;
    const { oneDriveClientId } = loadCloudConfig();
    if (!current.refreshToken || !oneDriveClientId) {
      throw new Error('OneDrive 로그인이 만료되었습니다. 다시 연결해 주세요.');
    }
    const body = new URLSearchParams({
      client_id: oneDriveClientId,
      grant_type: 'refresh_token',
      refresh_token: current.refreshToken,
      scope: GRAPH_SCOPE,
    });
    const res = await fetch(MS_TOKEN_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body,
    });
    const data = (await res.json()) as TokenResponse;
    if (!res.ok || !data.access_token) {
      setTokenState('onedrive', null);
      throw new Error('OneDrive 토큰 갱신에 실패했습니다. 다시 연결해 주세요.');
    }
    setTokenState('onedrive', {
      ...current,
      accessToken: data.access_token,
      refreshToken: data.refresh_token ?? current.refreshToken,
      expiresAt: Date.now() + Math.max(60, data.expires_in ?? 3600) * 1000,
    });
    return data.access_token;
  }

  async listFolder(folderId = 'root'): Promise<FileEntry[]> {
    const token = await this.getAccessToken();
    const url =
      folderId === 'root' || !folderId
        ? 'https://graph.microsoft.com/v1.0/me/drive/root/children?$top=200'
        : `https://graph.microsoft.com/v1.0/me/drive/items/${encodeURIComponent(folderId)}/children?$top=200`;
    const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } });
    if (!res.ok) throw new Error(`OneDrive 목록 조회 실패 (${res.status})`);
    const data = (await res.json()) as { value?: GraphItem[] };
    return (data.value ?? [])
      .filter((item) => Boolean(item.folder) || isSupportedFilename(item.name, item.file?.mimeType ?? ''))
      .map<FileEntry>((item) => ({
        id: item.id,
        name: item.name,
        isFolder: Boolean(item.folder),
        provider: 'onedrive',
        parentId: folderId || 'root',
        path: `OneDrive/${item.name}`,
        mimeType: item.file?.mimeType,
        size: item.size,
        modifiedAt: item.lastModifiedDateTime,
      }))
      .sort((a, b) => Number(b.isFolder) - Number(a.isFolder) || a.name.localeCompare(b.name, 'ko'));
  }

  async readFile(fileId: string): Promise<FileContent> {
    const token = await this.getAccessToken();
    const metaRes = await fetch(
      `https://graph.microsoft.com/v1.0/me/drive/items/${encodeURIComponent(fileId)}?$select=id,name,file,lastModifiedDateTime`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (!metaRes.ok) throw new Error(`OneDrive 파일 정보 조회 실패 (${metaRes.status})`);
    const meta = (await metaRes.json()) as GraphItem;
    const contentRes = await fetch(
      `https://graph.microsoft.com/v1.0/me/drive/items/${encodeURIComponent(fileId)}/content`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (!contentRes.ok) throw new Error(`OneDrive 파일 열기 실패 (${contentRes.status})`);
    const mimeType = meta.file?.mimeType || getMimeTypeForFilename(meta.name);
    const kind = classifyFileKind(meta.name, mimeType);
    if (isBinaryDocumentFilename(meta.name, mimeType)) {
      return {
        id: meta.id,
        name: meta.name,
        mimeType,
        kind,
        bytes: new Uint8Array(await contentRes.arrayBuffer()),
        modifiedAt: meta.lastModifiedDateTime,
      };
    }
    if (isHtmlFilename(meta.name, mimeType) || isCsvOrTsvFilename(meta.name, mimeType)) {
      return {
        id: meta.id,
        name: meta.name,
        mimeType,
        kind,
        text: decodeUploadedTextBytes(new Uint8Array(await contentRes.arrayBuffer())),
        modifiedAt: meta.lastModifiedDateTime,
      };
    }
    return {
      id: meta.id,
      name: meta.name,
      mimeType,
      kind,
      text: await contentRes.text(),
      modifiedAt: meta.lastModifiedDateTime,
    };
  }

  async saveFile(fileId: string, content: string | Uint8Array, mimeType?: string): Promise<FileEntry> {
    const token = await this.getAccessToken();
    const body: BodyInit = typeof content === 'string' ? content : content.slice().buffer;
    const res = await fetch(
      `https://graph.microsoft.com/v1.0/me/drive/items/${encodeURIComponent(fileId)}/content`,
      {
        method: 'PUT',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': mimeType ?? 'text/plain; charset=utf-8',
        },
        body,
      },
    );
    if (!res.ok) throw new Error(`OneDrive 저장 실패 (${res.status})`);
    const meta = (await res.json()) as GraphItem;
    return {
      id: meta.id,
      name: meta.name,
      isFolder: false,
      provider: 'onedrive',
      parentId: meta.parentReference?.id ?? 'root',
      path: `OneDrive/${meta.name}`,
      mimeType: meta.file?.mimeType,
      size: meta.size,
      modifiedAt: meta.lastModifiedDateTime,
    };
  }

  async createFile(parentId: string, name: string, content: string): Promise<FileEntry> {
    const token = await this.getAccessToken();
    const cleanName = name.trim() || '새 문서.md';
    const encodedName = encodeURIComponent(cleanName);
    const url =
      parentId === 'root' || !parentId
        ? `https://graph.microsoft.com/v1.0/me/drive/root:/${encodedName}:/content`
        : `https://graph.microsoft.com/v1.0/me/drive/items/${encodeURIComponent(parentId)}:/${encodedName}:/content`;
    const res = await fetch(url, {
      method: 'PUT',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': getMimeTypeForFilename(cleanName),
      },
      body: content,
    });
    if (!res.ok) throw new Error(`OneDrive 파일 생성 실패 (${res.status})`);
    const meta = (await res.json()) as GraphItem;
    return {
      id: meta.id,
      name: meta.name,
      isFolder: false,
      provider: 'onedrive',
      parentId: parentId || 'root',
      path: `OneDrive/${meta.name}`,
      mimeType: meta.file?.mimeType,
      size: meta.size,
      modifiedAt: meta.lastModifiedDateTime,
    };
  }
}
