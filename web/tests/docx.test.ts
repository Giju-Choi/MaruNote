// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { exportMarkdownToDocxBytes, importDocxBytesToMarkdown } from '../src/core/docxCodec';
import { getFileBadge, getMimeTypeForFilename, isDocxFilename, isSupportedFilename } from '../src/core/fileTypes';

describe('docx file type classification', () => {
  it('recognizes .docx files and MIME metadata', () => {
    expect(isDocxFilename('report.docx')).toBe(true);
    expect(isDocxFilename('REPORT.DOCX')).toBe(true);
    expect(isDocxFilename('notes.md')).toBe(false);
    expect(isSupportedFilename('report.docx')).toBe(true);
    expect(getFileBadge('report.docx')).toEqual({ label: 'DOCX', color: '#2563EB' });
    expect(getMimeTypeForFilename('report.docx')).toBe(
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    );
  });
});

describe('docx export and import round-trip', () => {
  it('exports Korean Markdown to valid ZIP/DOCX bytes and converts back to Markdown', async () => {
    const sampleMd = `---
tags: [테스트, 워드]
---

# 마루 노트 보고서

본문에서 **굵게**, *기울임*, ==형광펜==, \`인라인코드\`, [링크](https://example.com)를 확인합니다.

## 세부 항목

- 첫 번째 항목
- 두 번째 항목

1. 순서 하나
2. 순서 둘

| 구분 | 설명 |
| --- | --- |
| 편집 | WYSIWYG 지원 |
| 저장 | 오프라인 보관함 |
`;
    const bytes = await exportMarkdownToDocxBytes(sampleMd, '마루 노트 보고서');
    expect(bytes.length).toBeGreaterThan(1000);
    // ZIP magic bytes: PK\x03\x04
    expect(bytes[0]).toBe(0x50);
    expect(bytes[1]).toBe(0x4b);
    expect(bytes[2]).toBe(0x03);
    expect(bytes[3]).toBe(0x04);

    const imported = await importDocxBytesToMarkdown(bytes, 'sample.docx');
    expect(imported).toContain('# 마루 노트 보고서');
    expect(imported).toContain('## 세부 항목');
    expect(imported).toContain('**굵게**');
    expect(imported).toContain('*기울임*');
    expect(imported).toContain('==형광펜==');
    expect(imported).toContain('`인라인코드`');
    expect(imported).toContain('[링크](https://example.com)');
    expect(imported).toContain('첫 번째 항목');
    expect(imported).toContain('순서 하나');
    expect(imported).toContain('| 구분 | 설명 |');
    expect(imported).toContain('| 편집 | WYSIWYG 지원 |');
  });
});
