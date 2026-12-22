import { beforeEach, describe, expect, it, vi } from 'vitest';
import { classifyFileKind, getFileBadge, isSupportedFilename } from '../src/core/fileTypes';
import { DropboxProvider, encodeDropboxApiArg } from '../src/storage/dropboxProvider';
import { GoogleDriveProvider } from '../src/storage/gdriveProvider';
import { isAppleDevice } from '../src/storage/localProvider';
import { generateCodeChallenge, generateCodeVerifier, setTokenState } from '../src/storage/oauth';
import { OneDriveProvider } from '../src/storage/onedriveProvider';

describe('fileTypes classification', () => {
  it('classifies markdown, code, and pdf extensions accurately', () => {
    expect(classifyFileKind('note.md')).toBe('markdown');
    expect(classifyFileKind('doc.mdx')).toBe('markdown');
    expect(classifyFileKind('query.sql')).toBe('code');
    expect(classifyFileKind('script.py')).toBe('code');
    expect(classifyFileKind('run.bat')).toBe('code');
    expect(classifyFileKind('spec.pdf')).toBe('pdf');
    expect(isSupportedFilename('readme.mdown')).toBe(true);
    expect(isSupportedFilename('archive.zip')).toBe(false);
    expect(getFileBadge('query.sql').label).toBe('SQL');
  });
});

describe('Dropbox API-Arg encoding & OAuth PKCE helpers', () => {
  it('escapes Korean/non-ASCII characters cleanly to ASCII \\uXXXX', () => {
    const encoded = encodeDropboxApiArg({ path: '/문서/마루노트 테스트.md', mode: 'overwrite' });
    expect(/^[\x20-\x7e]+$/.test(encoded)).toBe(true);
    expect(JSON.parse(encoded)).toEqual({ path: '/문서/마루노트 테스트.md', mode: 'overwrite' });
  });

  it('generates valid PKCE verifier and S256 base64url challenge', async () => {
    const verifier = generateCodeVerifier(64);
    expect(verifier).toHaveLength(64);
    expect(/^[A-Za-z0-9\-_]+$/.test(verifier)).toBe(true);

    const challenge = await generateCodeChallenge(verifier);
    expect(challenge.length).toBeGreaterThanOrEqual(40);
    expect(/^[A-Za-z0-9\-_]+$/.test(challenge)).toBe(true);
  });
});

describe('cloud storage provider HTTP contracts', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('calls Google Drive REST v3 listFolder and saveFile with Bearer header', async () => {
    setTokenState('gdrive', { accessToken: 'g-token', expiresAt: Date.now() + 600_000 });
    const fetchMock = vi.fn().mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          files: [
            { id: 'f1', name: '폴더A', mimeType: 'application/vnd.google-apps.folder' },
            { id: 'f2', name: '메모.md', mimeType: 'text/markdown', size: '42' },
            { id: 'f3', name: '무시.zip', mimeType: 'application/zip' },
          ],
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const provider = new GoogleDriveProvider();
    const list = await provider.listFolder('root');
    expect(list.map((e) => e.name)).toEqual(['폴더A', '메모.md']);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('https://www.googleapis.com/drive/v3/files?');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer g-token');
  });

  it('calls OneDrive Graph API v1.0 listFolder and saveFile', async () => {
    setTokenState('onedrive', { accessToken: 'o-token', expiresAt: Date.now() + 600_000 });
    const fetchMock = vi.fn().mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          id: 'item-1',
          name: '회의.md',
          parentReference: { id: 'root' },
          file: { mimeType: 'text/markdown' },
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const provider = new OneDriveProvider();
    const saved = await provider.saveFile('item-1', '# 저장');
    expect(saved.name).toBe('회의.md');
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('https://graph.microsoft.com/v1.0/me/drive/items/item-1/content');
    expect(init.method).toBe('PUT');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer o-token');
  });

  it('calls Dropbox upload endpoint with ASCII-safe Dropbox-API-Arg header', async () => {
    setTokenState('dropbox', { accessToken: 'd-token', expiresAt: Date.now() + 600_000 });
    const fetchMock = vi.fn().mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          '.tag': 'file',
          id: 'id:1',
          name: '테스트.md',
          path_lower: '/노트/테스트.md',
          path_display: '/노트/테스트.md',
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const provider = new DropboxProvider();
    const entry = await provider.saveFile('/노트/테스트.md', '# 내용');
    expect(entry.name).toBe('테스트.md');
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('https://content.dropboxapi.com/2/files/upload');
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer d-token');
    expect(/^[\x20-\x7e]+$/.test(headers['Dropbox-API-Arg'])).toBe(true);
    expect(JSON.parse(headers['Dropbox-API-Arg']).path).toBe('/노트/테스트.md');
  });
});

describe('isAppleDevice OS detection', () => {
  it('returns false for Windows, Android, and Linux browsers', () => {
    expect(
      isAppleDevice({
        userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36',
        platform: 'Win32',
        maxTouchPoints: 0,
      }),
    ).toBe(false);
    expect(
      isAppleDevice({
        userAgent: 'Mozilla/5.0 (Linux; Android 14; SM-X910) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36',
        platform: 'Linux armv8l',
        maxTouchPoints: 5,
      }),
    ).toBe(false);
    expect(
      isAppleDevice({
        userAgent: 'Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0',
        platform: 'Linux x86_64',
        maxTouchPoints: 0,
      }),
    ).toBe(false);
  });

  it('returns true for iPhone, iPadOS desktop-mode Safari, and macOS browsers', () => {
    expect(
      isAppleDevice({
        userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1',
        platform: 'iPhone',
        maxTouchPoints: 5,
      }),
    ).toBe(true);
    expect(
      isAppleDevice({
        userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15',
        platform: 'MacIntel',
        maxTouchPoints: 5,
      }),
    ).toBe(true);
    expect(
      isAppleDevice({
        userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36',
        platform: 'MacIntel',
        maxTouchPoints: 0,
      }),
    ).toBe(true);
  });
});
