import { htmlToMarkdown } from '../core/htmlToMarkdown';
import { combineFrontmatterAndBody, renderMarkdownHtml } from '../core/markdown';

interface HistoryStack {
  undo: string[];
  redo: string[];
}

const MAX_HISTORY = 80;

export interface WysiwygCallbacks {
  onChange: (nextMarkdown: string) => void;
  getSourceMarkdown: () => string;
}

export class WysiwygController {
  private el: HTMLElement;
  private cb: WysiwygCallbacks;
  private history = new Map<string, HistoryStack>();
  private activeTabId: string | null = null;
  private isComposing = false;
  private suppressInput = false;
  private snapshotTimer: number | null = null;
  private lastSerialized = '';

  constructor(el: HTMLElement, cb: WysiwygCallbacks) {
    this.el = el;
    this.cb = cb;
    this.bindEvents();
  }

  private ensureStack(tabId: string, seedMarkdown: string): HistoryStack {
    let stack = this.history.get(tabId);
    if (!stack) {
      stack = { undo: [seedMarkdown], redo: [] };
      this.history.set(tabId, stack);
    } else if (stack.undo.length === 0) {
      stack.undo.push(seedMarkdown);
    }
    return stack;
  }

  public removeTabHistory(tabId: string): void {
    this.history.delete(tabId);
    if (this.activeTabId === tabId) this.activeTabId = null;
  }

  public clearAllHistory(): void {
    this.history.clear();
    this.activeTabId = null;
  }

  public loadDocument(tabId: string, markdown: string, force = false): void {
    if (!force && this.activeTabId === tabId && this.lastSerialized === markdown) {
      return;
    }
    this.activeTabId = tabId;
    this.lastSerialized = markdown;
    this.ensureStack(tabId, markdown);

    this.suppressInput = true;
    try {
      this.el.innerHTML = renderMarkdownHtml(markdown, { forWysiwyg: true });
    } finally {
      this.suppressInput = false;
    }
  }

  public getCurrentMarkdown(): string {
    const body = htmlToMarkdown(this.el);
    return combineFrontmatterAndBody(this.cb.getSourceMarkdown(), body);
  }

  public hasFocus(): boolean {
    const active = document.activeElement;
    return active === this.el || (active !== null && this.el.contains(active));
  }

  public focus(): void {
    this.el.focus();
  }

  public scrollToHeading(id: string): void {
    const target = this.el.querySelector<HTMLElement>(`#${CSS.escape(id)}`);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  private pushSnapshot(markdown: string): void {
    if (!this.activeTabId) return;
    const stack = this.ensureStack(this.activeTabId, markdown);
    const top = stack.undo[stack.undo.length - 1];
    if (top === markdown) return;
    stack.undo.push(markdown);
    if (stack.undo.length > MAX_HISTORY) {
      stack.undo.shift();
    }
    stack.redo = [];
  }

  private flushPendingSnapshot(): void {
    if (this.snapshotTimer !== null) {
      window.clearTimeout(this.snapshotTimer);
      this.snapshotTimer = null;
      this.pushSnapshot(this.lastSerialized);
    }
  }

  private emitChange(immediateSnapshot = false): void {
    if (this.suppressInput || this.isComposing) return;
    const next = this.getCurrentMarkdown();
    this.lastSerialized = next;
    if (immediateSnapshot) {
      if (this.snapshotTimer !== null) {
        window.clearTimeout(this.snapshotTimer);
        this.snapshotTimer = null;
      }
      this.pushSnapshot(next);
    } else {
      if (this.snapshotTimer !== null) window.clearTimeout(this.snapshotTimer);
      this.snapshotTimer = window.setTimeout(() => {
        this.snapshotTimer = null;
        this.pushSnapshot(this.lastSerialized);
      }, 400);
    }
    this.cb.onChange(next);
  }

  public undo(): boolean {
    if (!this.activeTabId) return false;
    this.flushPendingSnapshot();
    const stack = this.history.get(this.activeTabId);
    if (!stack || stack.undo.length <= 1) {
      // Never undo below the initial loaded snapshot!
      return false;
    }
    const current = stack.undo.pop()!;
    stack.redo.push(current);
    const prev = stack.undo[stack.undo.length - 1];
    this.restoreSnapshot(prev);
    return true;
  }

  public redo(): boolean {
    if (!this.activeTabId) return false;
    const stack = this.history.get(this.activeTabId);
    if (!stack || stack.redo.length === 0) return false;
    const next = stack.redo.pop()!;
    stack.undo.push(next);
    this.restoreSnapshot(next);
    return true;
  }

  private restoreSnapshot(markdown: string): void {
    this.lastSerialized = markdown;
    this.suppressInput = true;
    try {
      this.el.innerHTML = renderMarkdownHtml(markdown, { forWysiwyg: true });
    } finally {
      this.suppressInput = false;
    }
    this.cb.onChange(markdown);
    this.placeCaretAtEnd();
  }

  private placeCaretAtEnd(): void {
    const sel = window.getSelection();
    if (!sel) return;
    const range = document.createRange();
    range.selectNodeContents(this.el);
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
  }

  private bindEvents(): void {
    this.el.addEventListener('compositionstart', () => {
      this.isComposing = true;
    });

    this.el.addEventListener('compositionend', () => {
      this.isComposing = false;
      this.emitChange(false);
    });

    this.el.addEventListener('input', () => {
      if (!this.el.innerHTML.trim()) {
        this.suppressInput = true;
        try {
          this.el.innerHTML = '<p><br></p>';
        } finally {
          this.suppressInput = false;
        }
      }
      this.emitChange(false);
    });

    this.el.addEventListener('click', (e) => {
      const target = e.target as HTMLElement;
      const checkbox = target.closest<HTMLInputElement>('input.maru-task-check');
      if (checkbox) {
        if (checkbox.checked) {
          checkbox.setAttribute('checked', '');
        } else {
          checkbox.removeAttribute('checked');
        }
        this.emitChange(true);
      }
    });

    this.el.addEventListener('paste', (e) => {
      const text = e.clipboardData?.getData('text/plain');
      if (typeof text !== 'string') return;
      e.preventDefault();
      document.execCommand('insertText', false, text);
      this.emitChange(true);
    });

    this.el.addEventListener('keydown', (e) => {
      if (this.isComposing) return;
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();

      if (mod && key === 'z') {
        e.preventDefault();
        if (e.shiftKey) {
          this.redo();
        } else {
          this.undo();
        }
        return;
      }
      if (mod && key === 'y') {
        e.preventDefault();
        this.redo();
        return;
      }

      if (e.key === ' ' && !mod && !e.altKey) {
        if (this.tryHandleMarkdownShortcut()) {
          e.preventDefault();
          this.emitChange(true);
        }
      }
    });
  }

  private getCurrentBlock(): HTMLElement | null {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    let node: Node | null = sel.anchorNode;
    while (node && node !== this.el) {
      if (node.nodeType === 1) {
        const el = node as HTMLElement;
        if (['P', 'DIV', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'LI', 'BLOCKQUOTE'].includes(el.tagName)) {
          return el;
        }
      }
      node = node.parentNode;
    }
    return null;
  }

  private tryHandleMarkdownShortcut(): boolean {
    const sel = window.getSelection();
    if (!sel || !sel.isCollapsed || sel.rangeCount === 0) return false;
    const block = this.getCurrentBlock();
    if (!block || block.tagName === 'LI') return false;
    if (block.closest('pre')) return false;

    const range = sel.getRangeAt(0);
    const beforeRange = document.createRange();
    beforeRange.setStart(block, 0);
    beforeRange.setEnd(range.startContainer, range.startOffset);
    const prefix = beforeRange.toString().replace(/\u00a0/g, ' ');

    if (prefix === '#' || prefix === '##' || prefix === '###') {
      beforeRange.deleteContents();
      const tag = `H${prefix.length}` as 'H1' | 'H2' | 'H3';
      this.replaceBlockTag(block, tag);
      return true;
    }
    if (prefix === '>') {
      beforeRange.deleteContents();
      document.execCommand('formatBlock', false, 'BLOCKQUOTE');
      return true;
    }
    if (prefix === '-' || prefix === '*') {
      beforeRange.deleteContents();
      document.execCommand('insertUnorderedList', false);
      return true;
    }
    if (prefix === '1.') {
      beforeRange.deleteContents();
      document.execCommand('insertOrderedList', false);
      return true;
    }
    if (prefix === '- [ ]' || prefix === '[]') {
      beforeRange.deleteContents();
      this.insertTaskItem(block);
      return true;
    }
    return false;
  }

  private replaceBlockTag(block: HTMLElement, newTag: string): void {
    const replacement = document.createElement(newTag);
    while (block.firstChild) {
      replacement.appendChild(block.firstChild);
    }
    if (!replacement.firstChild) {
      replacement.appendChild(document.createElement('br'));
    }
    block.parentNode?.replaceChild(replacement, block);
    const sel = window.getSelection();
    if (sel) {
      const r = document.createRange();
      r.selectNodeContents(replacement);
      r.collapse(true);
      sel.removeAllRanges();
      sel.addRange(r);
    }
  }

  private insertTaskItem(replaceBlock?: HTMLElement): void {
    const ul = document.createElement('ul');
    ul.className = 'contains-task-list';
    const li = document.createElement('li');
    li.className = 'task-list-item';
    const chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.className = 'maru-task-check';
    li.appendChild(chk);
    li.appendChild(document.createTextNode(' '));
    if (replaceBlock) {
      while (replaceBlock.firstChild) {
        li.appendChild(replaceBlock.firstChild);
      }
      ul.appendChild(li);
      replaceBlock.parentNode?.replaceChild(ul, replaceBlock);
    } else {
      li.appendChild(document.createTextNode('할 일'));
      ul.appendChild(li);
      this.insertNodeAtCaret(ul);
    }
    const sel = window.getSelection();
    if (sel) {
      const r = document.createRange();
      r.selectNodeContents(li);
      r.collapse(false);
      sel.removeAllRanges();
      sel.addRange(r);
    }
  }

  private insertNodeAtCaret(node: Node, extraParagraph = false): void {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || !this.el.contains(sel.anchorNode)) {
      this.el.appendChild(node);
      if (extraParagraph) {
        const p = document.createElement('p');
        p.appendChild(document.createElement('br'));
        this.el.appendChild(p);
      }
      return;
    }
    const range = sel.getRangeAt(0);
    range.deleteContents();
    range.insertNode(node);
    range.setStartAfter(node);
    range.collapse(true);
    if (extraParagraph && node.parentNode) {
      const p = document.createElement('p');
      p.appendChild(document.createElement('br'));
      node.parentNode.insertBefore(p, node.nextSibling);
    }
    sel.removeAllRanges();
    sel.addRange(range);
  }

  private unwrapElement(el: Element): void {
    const parent = el.parentNode;
    if (!parent) return;
    while (el.firstChild) {
      parent.insertBefore(el.firstChild, el);
    }
    parent.removeChild(el);
  }

  private toggleInlineTag(tagName: 'MARK' | 'CODE', className?: string, placeholder = '텍스트'): void {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return;
    const range = sel.getRangeAt(0);
    const startEl = range.startContainer.nodeType === 1
      ? (range.startContainer as HTMLElement)
      : range.startContainer.parentElement;
    const existing = startEl?.closest(tagName.toLowerCase());
    if (existing && this.el.contains(existing)) {
      this.unwrapElement(existing);
      return;
    }
    const wrapper = document.createElement(tagName.toLowerCase());
    if (className) wrapper.className = className;
    if (range.collapsed) {
      wrapper.textContent = placeholder;
      range.insertNode(wrapper);
      const nr = document.createRange();
      nr.selectNodeContents(wrapper);
      sel.removeAllRanges();
      sel.addRange(nr);
    } else {
      const frag = range.extractContents();
      wrapper.appendChild(frag);
      range.insertNode(wrapper);
      const nr = document.createRange();
      nr.setStartAfter(wrapper);
      nr.collapse(true);
      sel.removeAllRanges();
      sel.addRange(nr);
    }
  }

  private toggleHeading(level: 1 | 2 | 3): void {
    const block = this.getCurrentBlock();
    const targetTag = `H${level}`;
    if (block && block.tagName === targetTag) {
      this.replaceBlockTag(block, 'P');
    } else if (block && ['P', 'DIV', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6'].includes(block.tagName)) {
      this.replaceBlockTag(block, targetTag);
    } else {
      document.execCommand('formatBlock', false, targetTag);
    }
  }

  private clearFormatting(): void {
    document.execCommand('removeFormat', false);
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0) {
      const range = sel.getRangeAt(0);
      const startEl = range.startContainer.nodeType === 1
        ? (range.startContainer as HTMLElement)
        : range.startContainer.parentElement;
      if (range.collapsed && startEl) {
        const inline = startEl.closest('mark, code, u, del, s, strike, strong, em, b, i');
        if (inline && this.el.contains(inline)) {
          this.unwrapElement(inline);
        }
      } else {
        const container = range.commonAncestorContainer.nodeType === 1
          ? (range.commonAncestorContainer as HTMLElement)
          : range.commonAncestorContainer.parentElement;
        if (container && this.el.contains(container)) {
          container.querySelectorAll('mark, code, u, del, s, strike').forEach((node) => {
            if (sel.containsNode(node, true)) {
              this.unwrapElement(node);
            }
          });
        }
      }
      const block = this.getCurrentBlock();
      if (block && /^H[1-6]$/.test(block.tagName)) {
        this.replaceBlockTag(block, 'P');
      }
    }
  }

  public applyFormat(action: string): void {
    if (!this.hasFocus()) {
      this.el.focus();
    }
    switch (action) {
      case 'undo':
        this.undo();
        return;
      case 'redo':
        this.redo();
        return;
      case 'h1':
        this.toggleHeading(1);
        break;
      case 'h2':
        this.toggleHeading(2);
        break;
      case 'h3':
        this.toggleHeading(3);
        break;
      case 'bold':
        document.execCommand('bold', false);
        break;
      case 'italic':
        document.execCommand('italic', false);
        break;
      case 'strike':
        document.execCommand('strikeThrough', false);
        break;
      case 'underline':
        document.execCommand('underline', false);
        break;
      case 'highlight':
        this.toggleInlineTag('MARK', 'maru-mark', '강조');
        break;
      case 'code':
        this.toggleInlineTag('CODE', undefined, 'code');
        break;
      case 'codeBlock': {
        const pre = document.createElement('pre');
        const code = document.createElement('code');
        code.textContent = '코드를 입력하세요';
        pre.appendChild(code);
        this.insertNodeAtCaret(pre, true);
        break;
      }
      case 'quote': {
        const block = this.getCurrentBlock();
        const bq = block?.closest('blockquote');
        if (bq && this.el.contains(bq)) {
          this.unwrapElement(bq);
        } else {
          document.execCommand('formatBlock', false, 'BLOCKQUOTE');
        }
        break;
      }
      case 'ul':
        document.execCommand('insertUnorderedList', false);
        break;
      case 'ol':
        document.execCommand('insertOrderedList', false);
        break;
      case 'task':
        this.insertTaskItem();
        break;
      case 'table': {
        const table = document.createElement('table');
        table.innerHTML = '<thead><tr><th>항목</th><th>내용</th><th>비고</th></tr></thead><tbody><tr><td>1</td><td>예시</td><td></td></tr></tbody>';
        this.insertNodeAtCaret(table, true);
        break;
      }
      case 'link': {
        const url = window.prompt('연결할 URL을 입력하세요:', 'https://');
        if (!url) return;
        const safeUrl = url.trim();
        if (!safeUrl) return;
        const sel = window.getSelection();
        if (sel && sel.isCollapsed) {
          const a = document.createElement('a');
          a.href = safeUrl;
          a.textContent = '링크 텍스트';
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          this.insertNodeAtCaret(a);
        } else {
          document.execCommand('createLink', false, safeUrl);
        }
        break;
      }
      case 'clear':
        this.clearFormatting();
        break;
      default:
        return;
    }
    this.emitChange(true);
  }
}
