// @vitest-environment jsdom
import { zipSync } from 'fflate';
import { describe, expect, it } from 'vitest';
import {
  decodeUploadedTextBytes,
  importDelimitedTextToMarkdown,
  importHtmlToMarkdown,
  importPptxBytesToMarkdown,
} from '../src/core/docImportCodec';
import {
  getFileBadge,
  getMimeTypeForFilename,
  isBinaryDocumentFilename,
  isConvertibleDocumentFilename,
  isHtmlFilename,
  isPptxFilename,
  isSupportedFilename,
  PPTX_MIME,
} from '../src/core/fileTypes';

const enc = new TextEncoder();

function buildSamplePptxBytes(): Uint8Array {
  const presentationXml = `<?xml version="1.0" encoding="UTF-8"?>
<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <p:sldIdLst>
    <p:sldId id="256" r:id="rId2"/>
    <p:sldId id="257" r:id="rId1"/>
  </p:sldIdLst>
</p:presentation>`;

  const presRelsXml = `<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Target="slides/slide1.xml"/>
  <Relationship Id="rId2" Target="slides/slide2.xml"/>
</Relationships>`;

  const slide2Xml = `<?xml version="1.0" encoding="UTF-8"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
       xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <p:cSld>
    <p:spTree>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="ctrTitle"/></p:nvPr></p:nvSpPr>
        <p:txBody><a:p><a:r><a:t>첫 번째 표지</a:t></a:r></a:p></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="subTitle"/></p:nvPr></p:nvSpPr>
        <p:txBody><a:p><a:r><a:t>Maru Note 발표 자료</a:t></a:r></a:p></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="sldNum"/></p:nvPr></p:nvSpPr>
        <p:txBody><a:p><a:r><a:t>99</a:t></a:r></a:p></p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
</p:sld>`;

  const slide1Xml = `<?xml version="1.0" encoding="UTF-8"?>
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
       xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <p:cSld>
    <p:spTree>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
        <p:txBody><a:p><a:r><a:t>핵심 내용</a:t></a:r></a:p></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>
        <p:txBody>
          <a:p>
            <a:pPr lvl="0"><a:buChar char="•"/></a:pPr>
            <a:r><a:rPr b="1"/><a:t>굵은 항목</a:t></a:r>
            <a:r><a:t> 및 </a:t></a:r>
            <a:r><a:rPr><a:hlinkClick r:id="rLink1"/></a:rPr><a:t>공식 사이트</a:t></a:r>
          </a:p>
          <a:p>
            <a:pPr lvl="1"><a:buChar char="•"/></a:pPr>
            <a:r><a:rPr i="1"/><a:t>세부 기울임</a:t></a:r>
          </a:p>
          <a:p>
            <a:pPr lvl="0"><a:buAutoNum type="arabicPeriod"/></a:pPr>
            <a:r><a:t>번호 목록</a:t></a:r>
          </a:p>
        </p:txBody>
      </p:sp>
      <p:graphicFrame>
        <a:graphic>
          <a:graphicData>
            <a:tbl>
              <a:tr>
                <a:tc><a:txBody><a:p><a:r><a:t>구분</a:t></a:r></a:p></a:txBody></a:tc>
                <a:tc><a:txBody><a:p><a:r><a:t>비고</a:t></a:r></a:p></a:txBody></a:tc>
              </a:tr>
              <a:tr>
                <a:tc><a:txBody><a:p><a:r><a:t>PPTX</a:t></a:r></a:p></a:txBody></a:tc>
                <a:tc><a:txBody><a:p><a:r><a:t>A|B 지원</a:t></a:r></a:p></a:txBody></a:tc>
              </a:tr>
            </a:tbl>
          </a:graphicData>
        </a:graphic>
      </p:graphicFrame>
    </p:spTree>
  </p:cSld>
</p:sld>`;

  const slide1RelsXml = `<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rLink1" Target="https://example.com" TargetMode="External"/>
  <Relationship Id="rNotes1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide1.xml"/>
</Relationships>`;

  const notes1Xml = `<?xml version="1.0" encoding="UTF-8"?>
<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
         xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:sp>
        <p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>
        <p:txBody><a:p><a:r><a:t>여기는 발표자 메모입니다.</a:t></a:r></a:p></p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
</p:notes>`;

  return zipSync({
    'ppt/presentation.xml': enc.encode(presentationXml),
    'ppt/_rels/presentation.xml.rels': enc.encode(presRelsXml),
    'ppt/slides/slide1.xml': enc.encode(slide1Xml),
    'ppt/slides/slide2.xml': enc.encode(slide2Xml),
    'ppt/slides/_rels/slide1.xml.rels': enc.encode(slide1RelsXml),
    'ppt/notesSlides/notesSlide1.xml': enc.encode(notes1Xml),
  });
}

describe('office/web/table file type helpers', () => {
  it('classifies .pptx, .docx, .html/.htm, .csv, and .tsv accurately', () => {
    expect(isPptxFilename('deck.pptx')).toBe(true);
    expect(isHtmlFilename('page.htm')).toBe(true);
    expect(isBinaryDocumentFilename('deck.pptx')).toBe(true);
    expect(isBinaryDocumentFilename('page.html')).toBe(false);
    expect(isConvertibleDocumentFilename('deck.pptx')).toBe(true);
    expect(isConvertibleDocumentFilename('data.tsv')).toBe(true);
    expect(isConvertibleDocumentFilename('notes.md')).toBe(false);
    expect(isSupportedFilename('deck.pptx')).toBe(true);
    expect(isSupportedFilename('page.htm')).toBe(true);
    expect(isSupportedFilename('rows.tsv')).toBe(true);
    expect(getFileBadge('deck.pptx').label).toBe('PPTX');
    expect(getFileBadge('page.htm').label).toBe('HTML');
    expect(getFileBadge('rows.tsv').label).toBe('TSV');
    expect(getMimeTypeForFilename('deck.pptx')).toBe(PPTX_MIME);
  });
});

describe('docImportCodec converters', () => {
  it('imports PPTX respecting presentation.xml order, bullets, table, links, and notes', async () => {
    const bytes = buildSamplePptxBytes();
    const { markdown, summary } = await importPptxBytesToMarkdown(bytes, '발표자료.pptx');
    expect(markdown).toContain('# 발표자료');
    expect(markdown.indexOf('첫 번째 표지')).toBeLessThan(markdown.indexOf('핵심 내용'));
    expect(markdown).toContain('## 슬라이드 1 — 첫 번째 표지');
    expect(markdown).toContain('### Maru Note 발표 자료');
    expect(markdown).not.toContain('\n99\n');
    expect(markdown).toContain('- **굵은 항목** 및 [공식 사이트](https://example.com)');
    expect(markdown).toContain('  - *세부 기울임*');
    expect(markdown).toContain('1. 번호 목록');
    expect(markdown).toContain('| 구분 | 비고 |');
    expect(markdown).toContain('| PPTX | A\\|B 지원 |');
    expect(markdown).toContain('> **발표자 노트**');
    expect(markdown).toContain('> 여기는 발표자 메모입니다.');
    expect(summary).toContain('슬라이드 2장');
    expect(summary).toContain('표 1개');
    expect(summary).toContain('발표자 노트 1개');
  });

  it('converts HTML with headings, lists, code, links, and tables to Markdown', () => {
    const html = `<!doctype html><html><head><style>.x{color:red}</style><script>alert(1)</script></head><body>
      <h1>웹 문서</h1>
      <p>본문 <strong>강조</strong>와 <a href="https://example.org">링크</a></p>
      <ul><li>항목1<ul><li>하위</li></ul></li></ul>
      <pre><code class="language-sql">SELECT 1;</code></pre>
      <table><tr><th>이름</th><th>값</th></tr><tr><td>A</td><td>1</td></tr></table>
    </body></html>`;
    const { markdown, summary } = importHtmlToMarkdown(html, 'guide.htm');
    expect(markdown).toContain('# 웹 문서');
    expect(markdown).toContain('**강조**');
    expect(markdown).toContain('[링크](https://example.org)');
    expect(markdown).toContain('- 항목1\n  - 하위');
    expect(markdown).toContain('```sql\nSELECT 1;\n```');
    expect(markdown).toContain('| 이름 | 값 |');
    expect(markdown).not.toContain('alert(1)');
    expect(summary).toContain('HTML 블록');
  });

  it('parses quoted CSV, TSV, and UTF-8 BOM / UTF-16 LE bytes cleanly', () => {
    const csvRes = importDelimitedTextToMarkdown('\uFEFF이름,설명\r\n"홍길동","서울, 강남"\r\n김철수,부산', 'users.csv');
    expect(csvRes.markdown).toContain('# users');
    expect(csvRes.markdown).toContain('| 이름 | 설명 |');
    expect(csvRes.markdown).toContain('| 홍길동 | 서울, 강남 |');
    expect(csvRes.summary).toBe('3행 × 2열');

    const tsvRes = importDelimitedTextToMarkdown('항목\t비고\n테스트\tA|B', 'rows.tsv');
    expect(tsvRes.markdown).toContain('| 테스트 | A\\|B |');
    expect(tsvRes.summary).toBe('2행 × 2열');

    const utf16 = new Uint8Array([0xff, 0xfe, 0x41, 0x00, 0x42, 0x00]);
    expect(decodeUploadedTextBytes(utf16)).toBe('AB');
  });
});
