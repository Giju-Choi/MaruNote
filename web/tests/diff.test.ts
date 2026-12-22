import { describe, expect, it } from 'vitest';
import { applyWhitespaceOnlyChanges, computeLineDiff } from '../src/core/diffEngine';

describe('computeLineDiff', () => {
  it('returns equal stats for identical documents', () => {
    const res = computeLineDiff('첫 줄\n둘째 줄', '첫 줄\n둘째 줄');
    expect(res.hunkRowIndices).toHaveLength(0);
    expect(res.stats).toEqual({ added: 0, removed: 0, changed: 0, equal: 2 });
  });

  it('detects additions, deletions, and inline token replacements with Korean text', () => {
    const left = ['제목', '안녕 마루 노트', '삭제될 줄', '끝'].join('\n');
    const right = ['제목', '안녕 마루 웹앱', '끝', '추가된 줄'].join('\n');
    const res = computeLineDiff(left, right);

    expect(res.stats.equal).toBe(2);
    expect(res.stats.changed).toBe(1);
    expect(res.stats.removed).toBe(1);
    expect(res.stats.added).toBe(1);

    const replaceRow = res.rows.find((r) => r.kind === 'replace');
    expect(replaceRow).toBeDefined();
    expect(replaceRow?.leftParts?.some((p) => p.kind === 'del' && p.text.includes('노트'))).toBe(true);
    expect(replaceRow?.rightParts?.some((p) => p.kind === 'add' && p.text.includes('웹앱'))).toBe(true);
  });
});

describe('applyWhitespaceOnlyChanges', () => {
  it('applies space and newline edits while leaving non-whitespace text untouched', () => {
    const original = '하나 둘\n셋  넷';
    const draft = '하나  둘\n\n셋 넷';
    const res = applyWhitespaceOnlyChanges(original, draft);

    expect(res.merged).toBe('하나  둘\n\n셋 넷');
    expect(res.appliedCount).toBeGreaterThanOrEqual(2);
    expect(res.nonWhitespaceDiffCount).toBe(0);
  });

  it('ignores text modifications while still syncing surrounding whitespace gaps', () => {
    const original = '가나다  라마바\n사아자';
    const draft = '가나다 라마바\n\n바뀐단어';
    const res = applyWhitespaceOnlyChanges(original, draft);

    expect(res.merged).toBe('가나다 라마바\n사아자');
    expect(res.appliedCount).toBe(1);
    expect(res.nonWhitespaceDiffCount).toBe(2);
  });
});
