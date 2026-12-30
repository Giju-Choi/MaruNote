// @vitest-environment jsdom
import { zipSync } from 'fflate';
import { describe, expect, it } from 'vitest';
import { exportMarkdownToDocxBytes } from '../src/core/docxCodec';
import { renderDocxBytesToHtml } from '../src/core/docxViewer';
import { getFileBadge, isBinaryDocumentFilename, isLegacyOfficeFilename, isSupportedFilename } from '../src/core/fileTypes';

const enc = new TextEncoder();

// Valid 1x1 transparent PNG
const ONE_PX_PNG = Uint8Array.from([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d,
  0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
  0x08, 0x06, 0x00, 0x00, 0x00, 0x1f, 0x15, 0xc4, 0x89, 0x00, 0x00, 0x00,
  0x0d, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0x60, 0x00, 0x00, 0x00,
  0x02, 0x00, 0x01, 0xe2, 0x21, 0xbc, 0x33, 0x00, 0x00, 0x00, 0x00, 0x49,
  0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
]);

describe('docxViewer and legacy Office classification', () => {
  it('classifies legacy .doc and .ppt accurately', () => {
    expect(isLegacyOfficeFilename('old.doc')).toBe(true);
    expect(isLegacyOfficeFilename('deck.ppt')).toBe(true);
    expect(isLegacyOfficeFilename('modern.docx')).toBe(false);
    expect(isBinaryDocumentFilename('old.doc')).toBe(true);
    expect(isBinaryDocumentFilename('deck.ppt')).toBe(true);
    expect(isSupportedFilename('old.doc')).toBe(true);
    expect(isSupportedFilename('deck.ppt')).toBe(true);
    expect(getFileBadge('old.doc').label).toBe('DOC');
    expect(getFileBadge('deck.ppt').label).toBe('PPT');
  });

  it('renders an exported Korean Markdown DOCX with headings and table', async () => {
    const md = [
      '# 프로젝트 기획서',
      '',
      '이 문서는 **굵은 글씨**와 *기울임*을 포함합니다.',
      '',
      '| 항목 | 담당 |',
      '| --- | --- |',
      '| 뷰어 | 마루 |',
      '',
      '- 첫 번째 항목',
      '- 두 번째 항목',
    ].join('\n');

    const bytes = await exportMarkdownToDocxBytes(md, '기획서');
    const result = await renderDocxBytesToHtml(bytes, '기획서.docx');

    expect(result.html).toContain('docx-sheet');
    expect(result.html).toContain('프로젝트 기획서');
    expect(result.html).toContain('굵은 글씨');
    expect(result.html).toContain('마루');
    expect(result.html).toContain('<table class="docx-table">');
    expect(result.headings.some((h) => h.text.includes('프로젝트 기획서'))).toBe(true);
    expect(result.pageCountHint).toBeGreaterThanOrEqual(1);
  });

  it('renders synthetic DOCX with styles, merged table, image, header/footer, page break, and strips XSS', async () => {
    const stylesXml = `<?xml version="1.0" encoding="UTF-8"?>
      <w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:style w:type="paragraph" w:styleId="Heading1">
          <w:name w:val="heading 1"/>
          <w:pPr><w:jc w:val="center"/></w:pPr>
          <w:rPr><w:color w:val="1D4ED8"/><w:b/><w:sz w:val="36"/></w:rPr>
        </w:style>
      </w:styles>`;

    const relsXml = `<?xml version="1.0" encoding="UTF-8"?>
      <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
        <Relationship Id="rIdImg1" Target="media/logo.png"/>
        <Relationship Id="rIdHdr1" Target="header1.xml"/>
        <Relationship Id="rIdFtr1" Target="footer1.xml"/>
        <Relationship Id="rIdBad" Target="javascript:alert(1)" TargetMode="External"/>
      </Relationships>`;

    const headerXml = `<?xml version="1.0" encoding="UTF-8"?>
      <w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:p><w:r><w:t>문서 머리글</w:t></w:r></w:p>
      </w:hdr>`;

    const footerXml = `<?xml version="1.0" encoding="UTF-8"?>
      <w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:p><w:r><w:t>문서 바닥글</w:t></w:r></w:p>
      </w:ftr>`;

    const docXml = `<?xml version="1.0" encoding="UTF-8"?>
      <w:document
        xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
        <w:body>
          <w:p>
            <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
            <w:r><w:t>제목 테스트</w:t></w:r>
          </w:p>
          <w:p>
            <w:r><w:rPr><w:color w:val="DC2626"/><w:highlight w:val="yellow"/></w:rPr><w:t>강조문구</w:t></w:r>
            <w:hyperlink r:id="rIdBad"><w:r><w:t>위험링크</w:t></w:r></w:hyperlink>
            <w:r><w:t>&lt;script&gt;alert(1)&lt;/script&gt;</w:t></w:r>
          </w:p>
          <w:p>
            <w:r>
              <w:drawing>
                <wp:inline>
                  <wp:extent cx="952500" cy="476250"/>
                  <wp:docPr id="1" name="logo"/>
                  <a:graphic><a:graphicData><a:blip r:embed="rIdImg1"/></a:graphicData></a:graphic>
                </wp:inline>
              </w:drawing>
            </w:r>
          </w:p>
          <w:tbl>
            <w:tr>
              <w:tc><w:tcPr><w:gridSpan w:val="2"/><w:shd w:fill="DBEAFE"/></w:tcPr><w:p><w:r><w:t>병합 헤더</w:t></w:r></w:p></w:tc>
            </w:tr>
            <w:tr>
              <w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>세로병합</w:t></w:r></w:p></w:tc>
              <w:tc><w:p><w:r><w:t>행1</w:t></w:r></w:p></w:tc>
            </w:tr>
            <w:tr>
              <w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>
              <w:tc><w:p><w:r><w:t>행2</w:t></w:r></w:p></w:tc>
            </w:tr>
          </w:tbl>
          <w:p><w:r><w:br w:type="page"/></w:r></w:p>
          <w:p><w:r><w:t>다음 페이지</w:t></w:r></w:p>
          <w:sectPr>
            <w:pgSz w:w="11906" w:h="16838"/>
            <w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080"/>
            <w:headerReference w:type="default" r:id="rIdHdr1"/>
            <w:footerReference w:type="default" r:id="rIdFtr1"/>
          </w:sectPr>
        </w:body>
      </w:document>`;

    const zipBytes = zipSync({
      'word/document.xml': enc.encode(docXml),
      'word/styles.xml': enc.encode(stylesXml),
      'word/_rels/document.xml.rels': enc.encode(relsXml),
      'word/header1.xml': enc.encode(headerXml),
      'word/footer1.xml': enc.encode(footerXml),
      'word/media/logo.png': ONE_PX_PNG,
    });

    const result = await renderDocxBytesToHtml(zipBytes, 'rich.docx');
    expect(result.headings).toEqual([{ id: 'docx-h-1', level: 1, text: '제목 테스트', line: 1 }]);
    expect(result.imageCount).toBe(1);
    expect(result.pageCountHint).toBe(2);
    expect(result.html).toContain('문서 머리글');
    expect(result.html).toContain('문서 바닥글');
    expect(result.html).toContain('colspan="2"');
    expect(result.html).toContain('rowspan="2"');
    expect(result.html).toContain('data:image/png;base64,');
    expect(result.html).toContain('docx-page-break');
    // Inline style color/align preserved by DOMPurify
    expect(result.html).toMatch(/text-align:\s*center/i);
    expect(result.html).toMatch(/#1d4ed8|#dc2626|rgb\(29,\s*78,\s*216\)/i);
    // XSS stripped / neutralized
    expect(result.html).not.toContain('javascript:');
    expect(result.html).not.toContain('<script>');
  });
});
