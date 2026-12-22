import { beforeEach, describe, expect, it } from 'vitest';
import { buildTagHashReport, formatTagReportMarkdown, sha256Hex } from '../src/core/tagReport';
import {
  isFavorite,
  loadExplorerMeta,
  setItemColor,
  setItemRemark,
  toggleFavorite,
} from '../src/storage/explorerMeta';

describe('explorerMeta store', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('toggles favorites, sets/clears colors and remarks, and persists to localStorage', () => {
    let store = loadExplorerMeta();
    expect(store.favorites).toHaveLength(0);

    const added = toggleFavorite(store, {
      provider: 'vault',
      id: 'doc-1',
      name: '회의록.md',
      isFolder: false,
      parentId: 'root',
      path: '보관함/회의록.md',
    });
    store = added.store;
    expect(added.added).toBe(true);
    expect(isFavorite(store, 'vault', 'doc-1')).toBe(true);

    store = setItemColor(store, 'vault', 'doc-1', '#3B82F6');
    store = setItemRemark(store, 'vault', 'doc-1', '주간 보고');

    const reloaded = loadExplorerMeta();
    expect(isFavorite(reloaded, 'vault', 'doc-1')).toBe(true);
    expect(reloaded.colors['vault:doc-1']).toBe('#3B82F6');
    expect(reloaded.remarks['vault:doc-1']).toBe('주간 보고');

    store = setItemColor(reloaded, 'vault', 'doc-1', null);
    store = setItemRemark(store, 'vault', 'doc-1', '');
    const removed = toggleFavorite(store, {
      provider: 'vault',
      id: 'doc-1',
      name: '회의록.md',
      isFolder: false,
      parentId: 'root',
    });
    expect(removed.added).toBe(false);
    expect(isFavorite(removed.store, 'vault', 'doc-1')).toBe(false);
    expect(removed.store.colors['vault:doc-1']).toBeUndefined();
    expect(removed.store.remarks['vault:doc-1']).toBeUndefined();
  });
});

describe('tagReport SHA-256 and summary formatting', () => {
  it('computes exact SHA-256 digest matching standard test vector', async () => {
    const hash = await sha256Hex('abc');
    expect(hash).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
  });

  it('builds tag-hash report and formats clean markdown table', async () => {
    const report = await buildTagHashReport([
      {
        name: 'note.md',
        providerLabel: '보관함',
        content: '---\ntags: [업무, 기획]\n---\n\n# 분기 로드맵\n\n본문 #일정',
      },
    ]);
    expect(report).toHaveLength(1);
    expect(report[0].title).toBe('분기 로드맵');
    expect(report[0].tags).toEqual(['업무', '기획', '일정']);
    expect(report[0].shortHash).toHaveLength(12);

    const md = formatTagReportMarkdown(report);
    expect(md).toContain('# 문서별 태그 · 해시 요약');
    expect(md).toContain('| note.md | 보관함 | 분기 로드맵 | #업무 #기획 #일정 |');
    expect(md).toContain(report[0].shortHash);
  });
});
