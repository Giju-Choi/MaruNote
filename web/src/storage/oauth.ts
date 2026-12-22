import type { CloudConfig, CloudTokenState, PendingOAuthRedirect } from '../core/types';

export type CloudProviderId = 'gdrive' | 'onedrive' | 'dropbox';

const CONFIG_KEY = 'maru_note_cloud_config';
const TOKENS_KEY = 'maru_note_cloud_tokens';
const PENDING_KEY = 'maru_note_oauth_pending';
const OAUTH_MSG_TYPE = 'maru-note-oauth-callback';

export function getRedirectUri(): string {
  const { origin, pathname } = window.location;
  // Normalize directory URL so GitHub Pages (/MaruNote/) and localhost (/) match console registrations
  const cleanPath = pathname.endsWith('.html')
    ? pathname.slice(0, pathname.lastIndexOf('/') + 1)
    : pathname.endsWith('/')
      ? pathname
      : `${pathname}/`;
  return `${origin}${cleanPath}`;
}

export function loadCloudConfig(): CloudConfig {
  let saved: Partial<CloudConfig> = {};
  try {
    const raw = localStorage.getItem(CONFIG_KEY);
    if (raw) saved = JSON.parse(raw) as Partial<CloudConfig>;
  } catch {
    saved = {};
  }
  return {
    googleClientId: (saved.googleClientId ?? import.meta.env.VITE_GOOGLE_CLIENT_ID ?? '').trim(),
    oneDriveClientId: (saved.oneDriveClientId ?? import.meta.env.VITE_ONEDRIVE_CLIENT_ID ?? '').trim(),
    dropboxAppKey: (saved.dropboxAppKey ?? import.meta.env.VITE_DROPBOX_APP_KEY ?? '').trim(),
  };
}

export function saveCloudConfig(config: CloudConfig): void {
  localStorage.setItem(
    CONFIG_KEY,
    JSON.stringify({
      googleClientId: config.googleClientId.trim(),
      oneDriveClientId: config.oneDriveClientId.trim(),
      dropboxAppKey: config.dropboxAppKey.trim(),
    }),
  );
}

function loadTokensMap(): Partial<Record<CloudProviderId, CloudTokenState>> {
  try {
    const raw = localStorage.getItem(TOKENS_KEY);
    if (!raw) return {};
    return JSON.parse(raw) as Partial<Record<CloudProviderId, CloudTokenState>>;
  } catch {
    return {};
  }
}

export function getTokenState(provider: CloudProviderId): CloudTokenState | null {
  return loadTokensMap()[provider] ?? null;
}

export function setTokenState(provider: CloudProviderId, state: CloudTokenState | null): void {
  const map = loadTokensMap();
  if (state) {
    map[provider] = state;
  } else {
    delete map[provider];
  }
  localStorage.setItem(TOKENS_KEY, JSON.stringify(map));
}

export function isTokenValid(state: CloudTokenState | null, skewMs = 60_000): boolean {
  if (!state?.accessToken) return false;
  if (!state.expiresAt) return true;
  return state.expiresAt - skewMs > Date.now();
}

function base64UrlEncode(bytes: Uint8Array): string {
  let bin = '';
  for (let i = 0; i < bytes.length; i += 1) {
    bin += String.fromCharCode(bytes[i]);
  }
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function generateCodeVerifier(length = 64): string {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes).slice(0, length);
}

export async function generateCodeChallenge(verifier: string): Promise<string> {
  const encoded = new TextEncoder().encode(verifier);
  const digest = await crypto.subtle.digest('SHA-256', encoded);
  return base64UrlEncode(new Uint8Array(digest));
}

export function generateState(): string {
  const bytes = new Uint8Array(18);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

export function isStandalonePwa(): boolean {
  const nav = navigator as Navigator & { standalone?: boolean };
  return (
    Boolean(nav.standalone) ||
    (typeof window.matchMedia === 'function' && window.matchMedia('(display-mode: standalone)').matches)
  );
}

export function savePendingRedirect(pending: PendingOAuthRedirect): void {
  localStorage.setItem(PENDING_KEY, JSON.stringify(pending));
}

export function consumePendingRedirect(): PendingOAuthRedirect | null {
  try {
    const raw = localStorage.getItem(PENDING_KEY);
    if (!raw) return null;
    localStorage.removeItem(PENDING_KEY);
    const parsed = JSON.parse(raw) as PendingOAuthRedirect;
    if (Date.now() - parsed.createdAt > 15 * 60 * 1000) return null;
    return parsed;
  } catch {
    localStorage.removeItem(PENDING_KEY);
    return null;
  }
}

export function tryRelayPopupCallback(): boolean {
  const hasOAuthParams =
    /[?&](?:code|error)=/.test(window.location.search) ||
    /[#&](?:access_token|error)=/.test(window.location.hash);
  if (!hasOAuthParams) return false;
  if (window.opener && window.opener !== window) {
    try {
      window.opener.postMessage(
        {
          type: OAUTH_MSG_TYPE,
          search: window.location.search,
          hash: window.location.hash,
        },
        window.location.origin,
      );
      window.close();
      return true;
    } catch {
      // Fall through to same-window handling
    }
  }
  return false;
}

export async function runOAuthFlow(
  provider: CloudProviderId,
  authUrl: string,
  pending: PendingOAuthRedirect,
): Promise<{ search: string; hash: string } | null> {
  savePendingRedirect(pending);

  // iPadOS/Android standalone PWAs handle OAuth most reliably via same-tab redirect
  if (isStandalonePwa()) {
    window.location.assign(authUrl);
    return null;
  }

  const width = 520;
  const height = 660;
  const left = Math.max(0, Math.round(window.screenX + (window.outerWidth - width) / 2));
  const top = Math.max(0, Math.round(window.screenY + (window.outerHeight - height) / 2));
  const popup = window.open(
    authUrl,
    `maru_oauth_${provider}`,
    `popup=yes,width=${width},height=${height},left=${left},top=${top}`,
  );

  if (!popup) {
    window.location.assign(authUrl);
    return null;
  }

  return new Promise((resolve, reject) => {
    let settled = false;
    const cleanup = () => {
      window.removeEventListener('message', onMessage);
      window.clearInterval(pollTimer);
    };
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data as { type?: string; search?: string; hash?: string } | null;
      if (!data || data.type !== OAUTH_MSG_TYPE) return;
      settled = true;
      cleanup();
      localStorage.removeItem(PENDING_KEY);
      resolve({ search: data.search ?? '', hash: data.hash ?? '' });
    };
    const pollTimer = window.setInterval(() => {
      if (popup.closed && !settled) {
        cleanup();
        reject(new Error('로그인 창이 닫혀 연결이 취소되었습니다.'));
      }
    }, 500);
    window.addEventListener('message', onMessage);
  });
}

export function cleanUrlAfterOAuth(): void {
  const cleanUrl = `${window.location.origin}${window.location.pathname}`;
  window.history.replaceState({}, document.title, cleanUrl);
}
