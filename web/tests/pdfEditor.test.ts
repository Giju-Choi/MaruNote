import { PDFDocument } from 'pdf-lib';
import { describe, expect, it } from 'vitest';
import { applyPdfPageOp, bakePdfAnnotations, type PdfAnnotation } from '../src/core/pdfEditor';

async function createSampleTwoPagePdf(): Promise<Uint8Array> {
  const doc = await PDFDocument.create();
  doc.addPage([400, 600]);
  doc.addPage([400, 600]);
  return doc.save();
}

describe('pdfEditor page operations & annotation baking', () => {
  it('rotates, moves, and deletes pages while guarding the sole remaining page', async () => {
    const base = await createSampleTwoPagePdf();

    const rotated = await applyPdfPageOp(base, { type: 'rotate', page: 1, deltaDeg: 90 });
    const rotDoc = await PDFDocument.load(rotated);
    expect(rotDoc.getPage(0).getRotation().angle).toBe(90);

    const moved = await applyPdfPageOp(rotated, { type: 'move', page: 1, direction: 1 });
    const movDoc = await PDFDocument.load(moved);
    expect(movDoc.getPage(1).getRotation().angle).toBe(90);

    const deleted = await applyPdfPageOp(moved, { type: 'delete', page: 1 });
    const delDoc = await PDFDocument.load(deleted);
    expect(delDoc.getPageCount()).toBe(1);

    await expect(applyPdfPageOp(deleted, { type: 'delete', page: 1 })).rejects.toThrow();
  });

  it('bakes ASCII freetext with redaction bg, highlight, underline, strikeout, and ink strokes into valid PDF', async () => {
    const base = await createSampleTwoPagePdf();
    const annotations: PdfAnnotation[] = [
      {
        id: 't1',
        type: 'freetext',
        page: 1,
        x: 40,
        y: 60,
        width: 180,
        height: 48,
        text: 'Hello Maru PDF',
        fontSize: 14,
        fontFamily: 'sans',
        bold: true,
        color: '#111827',
        redactBg: true,
        bgColor: '#FFFFFF',
      },
      { id: 'h1', type: 'highlight', page: 1, x: 40, y: 120, width: 120, height: 18, color: '#FACC15' },
      { id: 'u1', type: 'underline', page: 1, x: 40, y: 150, width: 120, height: 16, color: '#2563EB' },
      { id: 's1', type: 'strikeout', page: 1, x: 40, y: 180, width: 120, height: 16, color: '#DC2626' },
      {
        id: 'i1',
        type: 'ink',
        page: 2,
        color: '#16A34A',
        strokeWidth: 3,
        points: [{ x: 20, y: 20 }, { x: 80, y: 60 }, { x: 140, y: 40 }],
      },
    ];

    const out = await bakePdfAnnotations(base, annotations);
    const header = new TextDecoder().decode(out.slice(0, 5));
    expect(header).toBe('%PDF-');

    const reloaded = await PDFDocument.load(out);
    expect(reloaded.getPageCount()).toBe(2);
    expect(out.byteLength).toBeGreaterThan(base.byteLength);
  });
});
