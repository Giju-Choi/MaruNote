import { describe, expect, it } from 'vitest';
import { getCodeLanguageLabel, highlightCodeHtml } from '../src/core/codeHighlighter';
import {
  computeStats,
  extractAllTags,
  extractHeadings,
  extractInlineTags,
  markdownToPlainText,
  parseFrontmatter,
  renderMarkdownHtml,
  setFrontmatterTags,
  toggleTaskAtIndex,
} from '../src/core/markdown';

describe('markdown frontmatter and tags', () => {
  it('parses and updates YAML frontmatter tags while preserving other fields', () => {
    const src = `---
title: 테스트 노트
tags: [마루노트, 시작하기]
author: ARA Soft
---

# 제목

본문 내용입니다. #인라인
`;
    const parsed = parseFrontmatter(src);
    expect(parsed.hasFrontmatter).toBe(true);
    expect(parsed.tags).toEqual(['마루노트', '시작하기']);

    const updated = setFrontmatterTags(src, ['마루노트', '태블릿', '클라우드']);
    expect(updated).toContain('title: 테스트 노트');
    expect(updated).toContain('author: ARA Soft');
    expect(updated).toContain('tags: [마루노트, 태블릿, 클라우드]');
    expect(updated).toContain('# 제목');

    expect(extractAllTags(updated)).toEqual(['마루노트', '태블릿', '클라우드', '인라인']);
  });

  it('ignores hashtags inside fenced code blocks and inline code', () => {
    const md = [
      '# 제목',
      '일반 본문 #유효태그 `#무시코드` #FF00AA',
      '```python',
      '# 코드 주석 #무시펜스',
      '```',
      '끝 #두번째',
    ].join('\n');
    expect(extractInlineTags(md)).toEqual(['유효태그', '두번째']);
  });
});

describe('markdown rendering, TOC, tasks, and stats', () => {
  it('extracts headings outside code fences with deterministic IDs', () => {
    const md = [
      '# 첫 제목',
      '## 소제목',
      '```md',
      '# 코드 안의 제목',
      '```',
      '## 소제목',
    ].join('\n');
    const headings = extractHeadings(md);
    expect(headings.map((h) => h.id)).toEqual(['h-첫-제목', 'h-소제목', 'h-소제목-1']);
  });

  it('renders ==highlight==, GFM tables, interactive tasks, and strips script XSS', () => {
    const md = [
      '# 문서',
      '중요한 ==형광펜 텍스트== 입니다.',
      '',
      '- [ ] 첫 할 일',
      '- [x] 완료됨',
      '',
      '<script>alert("xss")</script>',
    ].join('\n');

    const html = renderMarkdownHtml(md);
    expect(html).toContain('<mark class="maru-mark">형광펜 텍스트</mark>');
    expect(html).toContain('data-task-index="0"');
    expect(html).toContain('data-task-index="1"');
    expect(html).not.toContain('<script');
    expect(html).not.toContain('alert("xss")');
  });

  it('toggles task list checkbox state at exact index while skipping code fences', () => {
    const md = [
      '```md',
      '- [ ] 코드 내부 무시',
      '```',
      '- [ ] 첫 번째',
      '- [x] 두 번째',
    ].join('\n');
    const flippedFirst = toggleTaskAtIndex(md, 0);
    expect(flippedFirst).toContain('- [ ] 코드 내부 무시');
    expect(flippedFirst).toContain('- [x] 첫 번째');
    expect(flippedFirst).toContain('- [x] 두 번째');

    const flippedSecond = toggleTaskAtIndex(flippedFirst, 1);
    expect(flippedSecond).toContain('- [ ] 두 번째');
  });

  it('computes stats and strips formatting for plain text export', () => {
    const md = '# 제목\n\n**굵게** ==강조== `코드`';
    const plain = markdownToPlainText(md);
    expect(plain).toBe('제목\n\n굵게 강조 코드');
    const stats = computeStats('안녕 마루\n노트');
    expect(stats.words).toBe(3);
    expect(stats.lines).toBe(2);
    expect(stats.charsNoSpaces).toBe(6);
  });
});

describe('code syntax highlighter', () => {
  it('escapes HTML and highlights SQL, Python, and Batch safely', () => {
    const sqlHtml = highlightCodeHtml("SELECT COUNT(*) FROM t WHERE name = '<script>' -- 주석", 'query.sql');
    expect(sqlHtml).toContain('tok-keyword');
    expect(sqlHtml).toContain('tok-func tok-bold');
    expect(sqlHtml).toContain('&lt;script&gt;');
    expect(sqlHtml).toContain('tok-comment');

    const pyHtml = highlightCodeHtml('def greet(name):\n    # hello\n    return "hi"', 'app.py');
    expect(pyHtml).toContain('def');
    expect(pyHtml).toContain('tok-func');
    expect(pyHtml).toContain('tok-comment');

    const batHtml = highlightCodeHtml('@echo off\nREM comment\n:start\necho %PATH%', 'run.bat');
    expect(batHtml).toContain('tok-comment');
    expect(batHtml).toContain('tok-func tok-bold');
    expect(batHtml).toContain('tok-number');

    expect(getCodeLanguageLabel('test.sql')).toBe('SQL');
    expect(getCodeLanguageLabel('test.py')).toBe('Python');
    expect(getCodeLanguageLabel('test.cmd')).toBe('Windows Batch');
  });
});
