/**
 * Pure line-level & inline-token LCS diff engine + whitespace-only selective merge.
 */

export interface InlineDiffPart {
  text: string;
  kind: 'equal' | 'add' | 'del';
}

export interface DiffRow {
  kind: 'equal' | 'add' | 'del' | 'replace';
  leftLineNo: number | null;
  rightLineNo: number | null;
  leftText: string;
  rightText: string;
  leftParts?: InlineDiffPart[];
  rightParts?: InlineDiffPart[];
}

export interface DiffStats {
  added: number;
  removed: number;
  changed: number;
  equal: number;
}

export interface DiffResult {
  rows: DiffRow[];
  hunkRowIndices: number[];
  stats: DiffStats;
}

export interface WhitespaceMergeResult {
  merged: string;
  appliedCount: number;
  nonWhitespaceDiffCount: number;
}

function splitLines(text: string): string[] {
  const norm = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  if (norm === '') return [];
  return norm.split('\n');
}

function lcsMatches<T>(a: T[], b: T[], maxCells = 250_000): Array<[number, number]> {
  const n = a.length;
  const m = b.length;
  if (n === 0 || m === 0) return [];
  if (n * m > maxCells) {
    // Fast greedy fallback for very large files
    const pairs: Array<[number, number]> = [];
    let j = 0;
    for (let i = 0; i < n && j < m; i += 1) {
      if (a[i] === b[j]) {
        pairs.push([i, j]);
        j += 1;
      } else {
        const look = b.slice(j, Math.min(m, j + 40)).indexOf(a[i]);
        if (look !== -1) {
          pairs.push([i, j + look]);
          j = j + look + 1;
        }
      }
    }
    return pairs;
  }

  const dp: Uint32Array[] = [];
  for (let i = 0; i <= n; i += 1) {
    dp.push(new Uint32Array(m + 1));
  }
  for (let i = n - 1; i >= 0; i -= 1) {
    const row = dp[i];
    const nextRow = dp[i + 1];
    for (let j = m - 1; j >= 0; j -= 1) {
      if (a[i] === b[j]) {
        row[j] = nextRow[j + 1] + 1;
      } else {
        row[j] = nextRow[j] >= row[j + 1] ? nextRow[j] : row[j + 1];
      }
    }
  }

  const pairs: Array<[number, number]> = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      pairs.push([i, j]);
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      i += 1;
    } else {
      j += 1;
    }
  }
  return pairs;
}

function tokenizeInline(line: string): string[] {
  return line.match(/\s+|\S+/g) ?? [];
}

function mergeParts(parts: InlineDiffPart[]): InlineDiffPart[] {
  const out: InlineDiffPart[] = [];
  for (const p of parts) {
    if (!p.text) continue;
    const last = out[out.length - 1];
    if (last && last.kind === p.kind) {
      last.text += p.text;
    } else {
      out.push({ ...p });
    }
  }
  return out;
}

export function computeInlineDiff(
  leftLine: string,
  rightLine: string,
): { leftParts: InlineDiffPart[]; rightParts: InlineDiffPart[] } {
  const a = tokenizeInline(leftLine);
  const b = tokenizeInline(rightLine);
  const matches = lcsMatches(a, b, 50_000);
  const leftParts: InlineDiffPart[] = [];
  const rightParts: InlineDiffPart[] = [];
  let ai = 0;
  let bi = 0;

  for (const [mi, mj] of matches) {
    while (ai < mi) {
      leftParts.push({ text: a[ai], kind: 'del' });
      ai += 1;
    }
    while (bi < mj) {
      rightParts.push({ text: b[bi], kind: 'add' });
      bi += 1;
    }
    leftParts.push({ text: a[mi], kind: 'equal' });
    rightParts.push({ text: b[mj], kind: 'equal' });
    ai += 1;
    bi += 1;
  }
  while (ai < a.length) {
    leftParts.push({ text: a[ai], kind: 'del' });
    ai += 1;
  }
  while (bi < b.length) {
    rightParts.push({ text: b[bi], kind: 'add' });
    bi += 1;
  }

  return {
    leftParts: mergeParts(leftParts),
    rightParts: mergeParts(rightParts),
  };
}

export function computeLineDiff(leftText: string, rightText: string): DiffResult {
  const left = splitLines(leftText);
  const right = splitLines(rightText);

  let prefix = 0;
  while (prefix < left.length && prefix < right.length && left[prefix] === right[prefix]) {
    prefix += 1;
  }

  let leftEnd = left.length;
  let rightEnd = right.length;
  while (leftEnd > prefix && rightEnd > prefix && left[leftEnd - 1] === right[rightEnd - 1]) {
    leftEnd -= 1;
    rightEnd -= 1;
  }

  const rows: DiffRow[] = [];
  for (let i = 0; i < prefix; i += 1) {
    rows.push({
      kind: 'equal',
      leftLineNo: i + 1,
      rightLineNo: i + 1,
      leftText: left[i],
      rightText: right[i],
    });
  }

  const midLeft = left.slice(prefix, leftEnd);
  const midRight = right.slice(prefix, rightEnd);
  const matches = lcsMatches(midLeft, midRight);

  const flushGap = (lStart: number, lEnd: number, rStart: number, rEnd: number) => {
    const lCount = lEnd - lStart;
    const rCount = rEnd - rStart;
    const paired = Math.min(lCount, rCount);
    for (let k = 0; k < paired; k += 1) {
      const lIdx = prefix + lStart + k;
      const rIdx = prefix + rStart + k;
      const inline = computeInlineDiff(left[lIdx], right[rIdx]);
      rows.push({
        kind: 'replace',
        leftLineNo: lIdx + 1,
        rightLineNo: rIdx + 1,
        leftText: left[lIdx],
        rightText: right[rIdx],
        leftParts: inline.leftParts,
        rightParts: inline.rightParts,
      });
    }
    for (let k = paired; k < lCount; k += 1) {
      const lIdx = prefix + lStart + k;
      rows.push({
        kind: 'del',
        leftLineNo: lIdx + 1,
        rightLineNo: null,
        leftText: left[lIdx],
        rightText: '',
      });
    }
    for (let k = paired; k < rCount; k += 1) {
      const rIdx = prefix + rStart + k;
      rows.push({
        kind: 'add',
        leftLineNo: null,
        rightLineNo: rIdx + 1,
        leftText: '',
        rightText: right[rIdx],
      });
    }
  };

  let curL = 0;
  let curR = 0;
  for (const [mi, mj] of matches) {
    flushGap(curL, mi, curR, mj);
    const lIdx = prefix + mi;
    const rIdx = prefix + mj;
    rows.push({
      kind: 'equal',
      leftLineNo: lIdx + 1,
      rightLineNo: rIdx + 1,
      leftText: left[lIdx],
      rightText: right[rIdx],
    });
    curL = mi + 1;
    curR = mj + 1;
  }
  flushGap(curL, midLeft.length, curR, midRight.length);

  for (let i = 0; i < left.length - leftEnd; i += 1) {
    const lIdx = leftEnd + i;
    const rIdx = rightEnd + i;
    rows.push({
      kind: 'equal',
      leftLineNo: lIdx + 1,
      rightLineNo: rIdx + 1,
      leftText: left[lIdx],
      rightText: right[rIdx],
    });
  }

  const stats: DiffStats = { added: 0, removed: 0, changed: 0, equal: 0 };
  const hunkRowIndices: number[] = [];
  let inHunk = false;
  rows.forEach((row, idx) => {
    if (row.kind === 'equal') {
      stats.equal += 1;
      inHunk = false;
    } else {
      if (row.kind === 'add') stats.added += 1;
      else if (row.kind === 'del') stats.removed += 1;
      else stats.changed += 1;
      if (!inHunk) {
        hunkRowIndices.push(idx);
        inHunk = true;
      }
    }
  });

  return { rows, hunkRowIndices, stats };
}

interface WordStream {
  words: string[];
  /** gaps[k] is whitespace BEFORE words[k]; gaps[words.length] is trailing whitespace */
  gaps: string[];
}

function parseWordStream(text: string): WordStream {
  const words: string[] = [];
  const gaps: string[] = [];
  const re = /\S+/g;
  let cursor = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    gaps.push(text.slice(cursor, m.index));
    words.push(m[0]);
    cursor = m.index + m[0].length;
  }
  gaps.push(text.slice(cursor));
  return { words, gaps };
}

/**
 * Applies ONLY whitespace/newline changes from draftText onto originalText,
 * keeping all non-whitespace tokens of originalText completely intact.
 */
export function applyWhitespaceOnlyChanges(
  originalText: string,
  draftText: string,
): WhitespaceMergeResult {
  const orig = parseWordStream(originalText);
  const draft = parseWordStream(draftText);
  const matches = lcsMatches(orig.words, draft.words);

  const matchedOrig = new Set(matches.map(([i]) => i));
  const matchedDraft = new Set(matches.map(([, j]) => j));
  const nonWhitespaceDiffCount =
    (orig.words.length - matchedOrig.size) + (draft.words.length - matchedDraft.size);

  const nextGaps = orig.gaps.slice();
  let appliedCount = 0;

  if (matches.length === 0) {
    if (orig.words.length === 0 && draft.words.length === 0 && orig.gaps[0] !== draft.gaps[0]) {
      return { merged: draft.gaps[0], appliedCount: 1, nonWhitespaceDiffCount: 0 };
    }
    return { merged: originalText, appliedCount: 0, nonWhitespaceDiffCount };
  }

  // Leading gap before the very first matched token if both start at index 0
  if (matches[0][0] === 0 && matches[0][1] === 0 && nextGaps[0] !== draft.gaps[0]) {
    nextGaps[0] = draft.gaps[0];
    appliedCount += 1;
  }

  // Gaps strictly between consecutive matched tokens
  for (let k = 0; k < matches.length - 1; k += 1) {
    const [oi1, dj1] = matches[k];
    const [oi2, dj2] = matches[k + 1];
    if (oi2 === oi1 + 1 && dj2 === dj1 + 1) {
      const oGapIdx = oi1 + 1;
      const dGapIdx = dj1 + 1;
      if (nextGaps[oGapIdx] !== draft.gaps[dGapIdx]) {
        nextGaps[oGapIdx] = draft.gaps[dGapIdx];
        appliedCount += 1;
      }
    }
  }

  // Trailing gap after the very last matched token if both end cleanly
  const [lastO, lastD] = matches[matches.length - 1];
  if (lastO === orig.words.length - 1 && lastD === draft.words.length - 1) {
    const oEnd = orig.words.length;
    const dEnd = draft.words.length;
    if (nextGaps[oEnd] !== draft.gaps[dEnd]) {
      nextGaps[oEnd] = draft.gaps[dEnd];
      appliedCount += 1;
    }
  }

  const parts: string[] = [];
  for (let i = 0; i < orig.words.length; i += 1) {
    parts.push(nextGaps[i]);
    parts.push(orig.words[i]);
  }
  parts.push(nextGaps[orig.words.length]);

  return {
    merged: parts.join(''),
    appliedCount,
    nonWhitespaceDiffCount,
  };
}
