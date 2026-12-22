import type { StorageProviderId } from '../core/types';

export interface FavoriteItem {
  key: string;
  provider: StorageProviderId;
  id: string;
  name: string;
  isFolder: boolean;
  parentId: string;
  path?: string;
}

export interface ExplorerMetaStore {
  favorites: FavoriteItem[];
  colors: Record<string, string>;
  remarks: Record<string, string>;
}

const META_STORAGE_KEY = 'maru.explorerMeta.v1';

export const EXPLORER_COLOR_PALETTE: Array<{ hex: string; label: string }> = [
  { hex: '#EF4444', label: '빨강' },
  { hex: '#F97316', label: '주황' },
  { hex: '#EAB308', label: '노랑' },
  { hex: '#22C55E', label: '초록' },
  { hex: '#06B6D4', label: '청록' },
  { hex: '#3B82F6', label: '파랑' },
  { hex: '#8B5CF6', label: '보라' },
  { hex: '#EC4899', label: '분홍' },
];

export function makeItemKey(provider: StorageProviderId, id: string): string {
  return `${provider}:${id}`;
}

export function loadExplorerMeta(): ExplorerMetaStore {
  try {
    const raw = localStorage.getItem(META_STORAGE_KEY);
    if (!raw) return { favorites: [], colors: {}, remarks: {} };
    const parsed = JSON.parse(raw) as Partial<ExplorerMetaStore>;
    return {
      favorites: Array.isArray(parsed.favorites) ? parsed.favorites : [],
      colors: parsed.colors && typeof parsed.colors === 'object' ? parsed.colors : {},
      remarks: parsed.remarks && typeof parsed.remarks === 'object' ? parsed.remarks : {},
    };
  } catch {
    return { favorites: [], colors: {}, remarks: {} };
  }
}

export function saveExplorerMeta(store: ExplorerMetaStore): void {
  try {
    localStorage.setItem(META_STORAGE_KEY, JSON.stringify(store));
  } catch {
    // Ignore storage quota errors
  }
}

export function isFavorite(store: ExplorerMetaStore, provider: StorageProviderId, id: string): boolean {
  const key = makeItemKey(provider, id);
  return store.favorites.some((f) => f.key === key);
}

export function toggleFavorite(
  store: ExplorerMetaStore,
  item: Omit<FavoriteItem, 'key'>,
): { store: ExplorerMetaStore; added: boolean } {
  const key = makeItemKey(item.provider, item.id);
  const exists = store.favorites.some((f) => f.key === key);
  const nextFavorites = exists
    ? store.favorites.filter((f) => f.key !== key)
    : [{ ...item, key }, ...store.favorites];
  const next: ExplorerMetaStore = { ...store, favorites: nextFavorites };
  saveExplorerMeta(next);
  return { store: next, added: !exists };
}

export function setItemColor(
  store: ExplorerMetaStore,
  provider: StorageProviderId,
  id: string,
  color: string | null,
): ExplorerMetaStore {
  const key = makeItemKey(provider, id);
  const nextColors = { ...store.colors };
  if (!color || !color.trim()) {
    delete nextColors[key];
  } else {
    nextColors[key] = color.trim();
  }
  const next: ExplorerMetaStore = { ...store, colors: nextColors };
  saveExplorerMeta(next);
  return next;
}

export function setItemRemark(
  store: ExplorerMetaStore,
  provider: StorageProviderId,
  id: string,
  remark: string | null,
): ExplorerMetaStore {
  const key = makeItemKey(provider, id);
  const nextRemarks = { ...store.remarks };
  const clean = (remark ?? '').trim();
  if (!clean) {
    delete nextRemarks[key];
  } else {
    nextRemarks[key] = clean.slice(0, 60);
  }
  const next: ExplorerMetaStore = { ...store, remarks: nextRemarks };
  saveExplorerMeta(next);
  return next;
}
