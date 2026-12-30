"""Unit tests for Markdown <-> QTextDocument codec, TOC extraction, stats, and HTML export."""

from __future__ import annotations

import os
import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication

from md_editor.md_codec import (
    TypographyConfig,
    compute_stats,
    document_to_markdown,
    extract_toc_from_document,
    extract_toc_from_markdown,
    markdown_to_document,
    markdown_to_standalone_html,
)
from md_editor.themes import DARK_PALETTE, LIGHT_PALETTE


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _roundtrip(md_text: str, base_dir: str | None = None) -> str:
    doc = QTextDocument()
    typo = TypographyConfig()
    markdown_to_document(md_text, doc, LIGHT_PALETTE, typo, base_dir=base_dir)
    return document_to_markdown(doc)


def test_headings_roundtrip_without_bold_leakage(qapp):
    src = "# 큰 제목\n\n## 중간 제목\n\n### 소제목\n\n#### 세부 제목\n"
    out = _roundtrip(src)
    assert out == src
    assert "**큰 제목**" not in out


def test_inline_formatting_and_korean_spacing(qapp):
    src = (
        "안녕하세요 **중요한** 내용과 *기울임* 및 ~~취소선~~ "
        "그리고 `inline_code()`와 [링크](https://example.com)입니다.\n"
    )
    out = _roundtrip(src)
    assert "**중요한**" in out
    assert "*기울임*" in out
    assert "~~취소선~~" in out
    assert "`inline_code()`" in out
    assert "[링크](https://example.com)" in out
    assert "안녕하세요 **중요한** 내용과" in out


def test_lists_nested_and_checklists(qapp):
    src = (
        "- 첫 번째\n"
        "  - 중첩 항목 A\n"
        "  - 중첩 항목 B\n"
        "- 두 번째\n\n"
        "1. 순서 1\n"
        "2. 순서 2\n\n"
        "- [ ] 미완료 할 일\n"
        "- [x] 완료된 할 일\n"
    )
    out = _roundtrip(src)
    assert "- 첫 번째\n" in out
    assert "  - 중첩 항목 A\n" in out
    assert "  - 중첩 항목 B\n" in out
    assert "1. 순서 1\n" in out
    assert "2. 순서 2\n" in out
    assert "- [ ] 미완료 할 일\n" in out
    assert "- [x] 완료된 할 일\n" in out


def test_blockquote_codeblock_hr(qapp):
    src = (
        "> 인용구 첫 줄\n"
        "> 인용구 둘째 줄\n\n"
        "```python\n"
        "def hello():\n"
        "    return '<div>**not bold**</div>'\n"
        "```\n\n"
        "---\n"
    )
    out = _roundtrip(src)
    assert "> 인용구 첫 줄\n> 인용구 둘째 줄" in out
    assert "```python\ndef hello():\n    return '<div>**not bold**</div>'\n```" in out
    assert "\n---\n" in out


def test_gfm_table_roundtrip(qapp):
    src = (
        "| 항목 | 설명 | 비고 |\n"
        "| --- | --- | --- |\n"
        "| 위지윅 | 메모장처럼 편집 | 편리함 |\n"
        "| 원문 | 마크다운 직접 편집 | 정확함 |\n"
    )
    out = _roundtrip(src)
    assert "| 항목 | 설명 | 비고 |" in out
    assert "| --- | --- | --- |" in out
    assert "| 위지윅 | 메모장처럼 편집 | 편리함 |" in out
    assert "| 원문 | 마크다운 직접 편집 | 정확함 |" in out


def test_image_roundtrip(qapp, tmp_path):
    src = "![다이어그램](./img.png)\n"
    out = _roundtrip(src, base_dir=str(tmp_path))
    assert "![다이어그램](./img.png)" in out


def test_toc_extraction_ignores_code_fences(qapp):
    md_text = (
        "# 문서 제목\n\n"
        "```python\n"
        "# 코드 안의 주석은 목차가 아님\n"
        "```\n\n"
        "## 두 번째 섹션\n\n"
        "### 하위 섹션\n"
    )
    raw_toc = extract_toc_from_markdown(md_text)
    assert [(e.level, e.title) for e in raw_toc] == [
        (1, "문서 제목"),
        (2, "두 번째 섹션"),
        (3, "하위 섹션"),
    ]

    doc = QTextDocument()
    markdown_to_document(md_text, doc, LIGHT_PALETTE, TypographyConfig())
    doc_toc = extract_toc_from_document(doc)
    assert [(e.level, e.title) for e in doc_toc] == [
        (1, "문서 제목"),
        (2, "두 번째 섹션"),
        (3, "하위 섹션"),
    ]


def test_compute_stats():
    empty = compute_stats("")
    assert empty.chars_with_spaces == 0
    assert empty.words == 0
    assert empty.reading_minutes_label == "0분"

    short = compute_stats("안녕하세요 Hello world\n둘째 줄")
    assert short.chars_with_spaces == 22
    assert short.chars_without_spaces == 18
    assert short.words == 5
    assert short.lines == 2
    assert short.reading_minutes_label == "1분 미만"

    long_text = ("가나다라마바사아자차 " * 60) + ("word " * 100)
    long_stats = compute_stats(long_text)
    assert long_stats.reading_minutes_label.startswith("약 ")


def test_standalone_html_output():
    md_text = (
        "# HTML 내보내기\n\n"
        "~~취소선~~ 테스트\n\n"
        "- [x] 완료됨\n"
        "- [ ] 진행 중\n\n"
        "| 열1 | 열2 |\n| --- | --- |\n| A | B |\n"
    )
    html_out = markdown_to_standalone_html(
        md_text, "테스트", DARK_PALETTE, TypographyConfig(), for_print=False
    )
    assert "<!DOCTYPE html>" in html_out
    assert "<del>취소선</del>" in html_out
    assert 'type="checkbox"' in html_out
    assert "<table>" in html_out
    assert "@media print" in html_out


def test_run_bat_is_ascii_crlf():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for rel in (
        "run.bat",
        "installer/setup_env.bat",
        "installer/build_standalone_windows.bat",
    ):
        bat_path = root / rel
        raw = bat_path.read_bytes()
        assert raw, f"{rel} must not be empty"
        assert all(b < 128 for b in raw), f"{rel} must be pure ASCII for Korean Windows cmd.exe"
        assert b"\r\n" in raw, f"{rel} must use Windows CRLF line endings"
        assert b"\n" not in raw.replace(b"\r\n", b""), f"{rel} must have zero bare LF line endings"


def test_document_to_plain_text(qapp):
    from md_editor.md_codec import document_to_plain_text

    doc = QTextDocument()
    md = (
        "# 메모 제목\n\n"
        "일반 **강조** 본문입니다.\n\n"
        "- [x] 완료 항목\n"
        "- [ ] 미완료 항목\n\n"
        "| 이름 | 값 |\n| --- | --- |\n| A | 1 |\n"
    )
    markdown_to_document(md, doc, LIGHT_PALETTE, TypographyConfig())
    txt = document_to_plain_text(doc)
    assert "메모 제목" in txt
    assert "**강조**" not in txt
    assert "일반 강조 본문입니다." in txt
    assert "[x] 완료 항목" in txt
    assert "[ ] 미완료 항목" in txt
    assert "이름\t값" in txt


def test_pdf_to_markdown_korean_and_table(qapp, tmp_path):
    from md_editor.exporter import export_pdf
    from md_editor.pdf_importer import PdfImportError, pdf_to_markdown

    src = (
        "# 프로젝트 보고서\n\n"
        "이 문서는 PDF에서 마크다운으로 변환하는 테스트입니다.\n\n"
        "| 항목 | 상태 |\n| --- | --- |\n| 편집기 | 완료 |\n"
    )
    pdf_path = tmp_path / "report.pdf"
    export_pdf(src, pdf_path, "보고서", TypographyConfig())

    md_out, pages = pdf_to_markdown(pdf_path)
    assert pages >= 1
    assert "프로젝트 보고서" in md_out
    assert "\t" not in md_out
    assert "PDF에서 마크다운으로 변환하는 테스트입니다" in md_out
    assert "| 항목 | 상태 |" in md_out

    with pytest.raises(PdfImportError):
        pdf_to_markdown(tmp_path / "missing.pdf")


def test_export_docx_korean_and_table(qapp, tmp_path):
    import docx

    from md_editor.exporter import export_docx

    src = (
        "# 프로젝트 보고서\n\n"
        "이 문서는 **Word 내보내기**와 *기울임*, `인라인코드` 테스트입니다.\n\n"
        "- [x] 완료된 작업\n"
        "- [ ] 남은 작업\n\n"
        "```python\n"
        "def greet():\n"
        "    return '안녕'\n"
        "```\n\n"
        "| 항목 | 상태 |\n"
        "| --- | --- |\n"
        "| Word 저장 | 완료 |\n"
    )
    docx_path = tmp_path / "report.docx"
    out = export_docx(src, docx_path, "보고서", TypographyConfig())

    assert out == docx_path
    assert docx_path.exists() and docx_path.stat().st_size > 1000

    doc = docx.Document(docx_path)
    para_texts = [p.text for p in doc.paragraphs if p.text.strip()]
    joined_paras = "\n".join(para_texts)

    assert "프로젝트 보고서" in joined_paras
    assert "Word 내보내기" in joined_paras
    assert "인라인코드" in joined_paras
    assert "☑" in joined_paras and "완료된 작업" in joined_paras
    assert "☐" in joined_paras and "남은 작업" in joined_paras
    assert "def greet():" in joined_paras

    assert len(doc.tables) >= 1
    cell_texts = [
        cell.text.strip()
        for table in doc.tables
        for row in table.rows
        for cell in row.cells
    ]
    assert all(text != "" for text in cell_texts)
    assert "항목" in cell_texts
    assert "상태" in cell_texts
    assert "Word 저장" in cell_texts
    assert "완료" in cell_texts


def test_highlight_and_underline_roundtrip_and_exports(qapp, tmp_path):
    import docx

    from md_editor.exporter import export_docx
    from md_editor.md_codec import markdown_to_standalone_html

    src = (
        "일반 문장 ==형광펜 강조== 그리고 <u>밑줄 텍스트</u>와 "
        "[외부 링크](https://example.com)입니다.\n"
    )
    doc = QTextDocument()
    markdown_to_document(src, doc, LIGHT_PALETTE, TypographyConfig())
    roundtrip = document_to_markdown(doc)

    assert "==형광펜 강조==" in roundtrip
    assert "<u>밑줄 텍스트</u>" in roundtrip
    assert "[외부 링크](https://example.com)" in roundtrip
    assert "<u>[외부 링크]" not in roundtrip
    assert "[<u>외부 링크</u>]" not in roundtrip

    html_out = markdown_to_standalone_html(
        src, "하이라이트", LIGHT_PALETTE, TypographyConfig()
    )
    assert "<mark>형광펜 강조</mark>" in html_out
    assert "<u>밑줄 텍스트</u>" in html_out

    docx_path = tmp_path / "styled.docx"
    export_docx(src, docx_path, "스타일", TypographyConfig())
    d = docx.Document(docx_path)
    runs = [r for p in d.paragraphs for r in p.runs]
    assert any("형광펜 강조" in r.text and r.font.highlight_color is not None for r in runs)
    assert any("밑줄 텍스트" in r.text and r.underline for r in runs)


def test_doc_importer_docx_html_csv(qapp, tmp_path):
    from md_editor.doc_importer import (
        DocImportError,
        csv_to_markdown,
        docx_to_markdown,
        html_to_markdown,
    )
    from md_editor.exporter import export_docx

    docx_p = tmp_path / "src.docx"
    export_docx(
        "# 워드 제목\n\n**굵은** 내용과 ==강조== 문장.\n\n| 구분 | 비고 |\n| --- | --- |\n| 1 | 완료 |\n",
        docx_p,
        "워드",
        TypographyConfig(),
    )
    md_docx, _ = docx_to_markdown(docx_p)
    assert "# 워드 제목" in md_docx
    assert "**굵은**" in md_docx
    assert "==강조==" in md_docx
    assert "| 구분 | 비고 |" in md_docx

    html_p = tmp_path / "src.html"
    html_p.write_text(
        "<html><body><h1>웹 문서</h1><p><em>기울임</em>과 <u>밑줄</u></p>"
        "<ul><li><input type='checkbox' checked> 완료됨</li></ul></body></html>",
        encoding="utf-8",
    )
    md_html, _ = html_to_markdown(html_p)
    assert "# 웹 문서" in md_html
    assert "*기울임*" in md_html
    assert "<u>밑줄</u>" in md_html
    assert "- [x] 완료됨" in md_html

    csv_p = tmp_path / "data.csv"
    csv_p.write_text("항목,수량\n사과,3\n배,5\n", encoding="utf-8")
    md_csv, _ = csv_to_markdown(csv_p)
    assert "# data" in md_csv
    assert "| 항목 | 수량 |" in md_csv
    assert "| 사과 | 3 |" in md_csv

    with pytest.raises(DocImportError):
        docx_to_markdown(tmp_path / "missing.docx")


def test_code_syntax_highlighter_tokens(qapp):
    from md_editor.code_highlighter import CodeBlockSyntaxHighlighter, tokenize_code_line

    tokens = tokenize_code_line('def greet(): x = 123; return "안녕" # 주석', "python")
    kinds = {kind for _s, _l, kind in tokens}
    assert {"keyword", "func", "string", "comment", "number"}.issubset(kinds)

    doc = QTextDocument()
    markdown_to_document(
        "# 제목\n\n```python\ndef f():\n    return 1\n```\n",
        doc,
        LIGHT_PALETTE,
        TypographyConfig(),
    )
    doc.setModified(False)
    hl = CodeBlockSyntaxHighlighter(doc, LIGHT_PALETTE)
    assert not doc.isModified()
    hl.set_palette(DARK_PALETTE)
    assert not doc.isModified()


def test_single_instance_ipc(qapp, tmp_path):
    import os
    from PySide6.QtWidgets import QApplication
    from md_editor.single_instance import SingleInstanceManager

    sample = tmp_path / "ipc_open.md"
    sample.write_text("# IPC 테스트\n", encoding="utf-8")

    srv_name = f"test_maru_note_{os.getpid()}"
    server = SingleInstanceManager(server_name=srv_name)
    received: list[str] = []
    server.files_received.connect(lambda paths: received.extend(paths))
    try:
        assert server.start_server()
        client = SingleInstanceManager(server_name=srv_name)
        assert client.try_send_to_existing([str(sample)])
        for _ in range(15):
            QApplication.processEvents()
            if received:
                break
        assert str(sample) in received
    finally:
        server.close()


def test_updater_version_comparison_and_asset_selection():
    from md_editor.updater import (
        format_file_size,
        is_newer_version,
        parse_version,
        pick_installer_asset,
    )

    assert is_newer_version("0.9.0", "0.91")
    assert is_newer_version("0.91", "0.92")
    assert is_newer_version("0.92", "1.0")
    assert not is_newer_version("1.0", "1.00")
    assert not is_newer_version("1.00", "1.0")
    assert is_newer_version("1.00", "1.01")
    assert is_newer_version("1.01", "1.1")
    assert not is_newer_version("1.1", "1.10")
    assert not is_newer_version("1.10", "1.09")
    assert not is_newer_version("1.1", "1.02")
    assert is_newer_version("1.1", "1.11")
    assert is_newer_version("1.19", "1.2")
    assert is_newer_version("1.20", "2.0")
    assert not is_newer_version("v0.92", "0.92")
    assert not is_newer_version("0.92", "0.91")
    assert parse_version("v0.92") == parse_version("0.92")
    assert parse_version("1.1") == parse_version("1.10")

    assert format_file_size(0) == ""
    assert format_file_size(512) == "512 B"
    assert format_file_size(300 * 1024) == "300 KB"
    assert format_file_size(45 * 1024 * 1024) == "45.0 MB"

    combined_assets = [
        {
            "name": "md-viewer-editor.zip",
            "browser_download_url": "https://example.com/md-viewer-editor.zip",
            "size": 1024,
        },
        {
            "name": "MaruNote-Setup-0.92.exe",
            "browser_download_url": "https://example.com/MaruNote-Setup-0.92.exe",
            "size": 47_000_000,
        },
        {
            "name": "MaruNote-Update-0.92.exe",
            "browser_download_url": "https://example.com/MaruNote-Update-0.92.exe",
            "size": 310_000,
        },
    ]
    name, url, size = pick_installer_asset(combined_assets)
    assert name == "MaruNote-Update-0.92.exe"
    assert url == "https://example.com/MaruNote-Update-0.92.exe"
    assert size == 310_000

    setup_only_assets = [
        {
            "name": "md-viewer-editor.zip",
            "browser_download_url": "https://example.com/md-viewer-editor.zip",
            "size": 1024,
        },
        {
            "name": "MaruNote-portable.exe",
            "browser_download_url": "https://example.com/MaruNote-portable.exe",
            "size": 2048,
        },
        {
            "name": "MaruNote-Setup-0.92.exe",
            "browser_download_url": "https://example.com/MaruNote-Setup-0.92.exe",
            "size": 4096,
        },
    ]
    name, url, size = pick_installer_asset(setup_only_assets)
    assert name == "MaruNote-Setup-0.92.exe"
    assert url == "https://example.com/MaruNote-Setup-0.92.exe"
    assert size == 4096

    assert pick_installer_asset([]) == ("", "", 0)


def test_updater_fetch_latest_and_prerelease_fallback(monkeypatch):
    import email.message
    import io
    import json
    import urllib.error
    import urllib.request
    from md_editor.updater import ReleaseInfo, UpdateCheckError, fetch_latest_release

    class _MockResponse:
        def __init__(self, data: bytes):
            self._buf = io.BytesIO(data)
            self.headers = email.message.Message()
            self.headers["Content-Length"] = str(len(data))

        def read(self, amt=-1):
            return self._buf.read(amt)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    latest_payload = {
        "tag_name": "v0.92",
        "name": "Maru Note v0.92",
        "body": "업데이트 노트",
        "html_url": "https://github.com/Giju-Choi/MaruNote/releases/tag/v0.92",
        "published_at": "2026-12-16T00:00:00Z",
        "prerelease": False,
        "draft": False,
        "assets": [
            {
                "name": "MaruNote-Setup-0.92.exe",
                "browser_download_url": "https://example.com/MaruNote-Setup-0.92.exe",
                "size": 47_500_000,
            },
            {
                "name": "MaruNote-Update-0.92.exe",
                "browser_download_url": "https://example.com/MaruNote-Update-0.92.exe",
                "size": 310_000,
            },
        ],
    }

    def fake_urlopen_latest(req, timeout=10.0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        assert url.endswith("/releases/latest")
        return _MockResponse(json.dumps(latest_payload).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_latest)
    info = fetch_latest_release("Giju-Choi/MaruNote")
    assert isinstance(info, ReleaseInfo)
    assert info.version == "0.92"
    assert info.asset_name == "MaruNote-Update-0.92.exe"
    assert info.asset_size == 310_000
    assert info.is_prerelease is False

    prerelease_list = [
        {
            "tag_name": "v0.92",
            "name": "Pre-release 0.92",
            "body": "사전 릴리스",
            "html_url": "https://github.com/Giju-Choi/MaruNote/releases/tag/v0.92",
            "published_at": "2026-12-16T01:00:00Z",
            "prerelease": True,
            "draft": False,
            "assets": [],
        }
    ]

    def fake_urlopen_fallback(req, timeout=10.0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url.endswith("/releases/latest"):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO(b""))
        return _MockResponse(json.dumps(prerelease_list).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_fallback)
    pre_info = fetch_latest_release("Giju-Choi/MaruNote")
    assert isinstance(pre_info, ReleaseInfo)
    assert pre_info.version == "0.92"
    assert pre_info.is_prerelease is True

    def fake_urlopen_empty(req, timeout=10.0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url.endswith("/releases/latest"):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, io.BytesIO(b""))
        return _MockResponse(b"[]")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_empty)
    assert fetch_latest_release("Giju-Choi/MaruNote") is None

    class _WebResponse:
        def __init__(self, data: bytes, final_url: str):
            self._buf = io.BytesIO(data)
            self._url = final_url

        def read(self, amt=-1):
            return self._buf.read(amt)

        def geturl(self):
            return self._url

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    def fake_urlopen_403_web(req, timeout=10.0):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "api.github.com" in url:
            raise urllib.error.HTTPError(url, 403, "rate limit exceeded", None, io.BytesIO(b""))
        if url.endswith("/releases/latest"):
            return _WebResponse(b"<html></html>", "https://github.com/Giju-Choi/MaruNote/releases/tag/v0.92")
        if "/releases/expanded_assets/v0.92" in url:
            html = (
                '<a href="/Giju-Choi/MaruNote/releases/download/v0.92/MaruNote-Setup-0.92.exe">setup</a>'
                '<a href="/Giju-Choi/MaruNote/releases/download/v0.92/MaruNote-Update-0.92.exe">update</a>'
            ).encode("utf-8")
            return _WebResponse(html, url)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_403_web)
    web_info = fetch_latest_release("Giju-Choi/MaruNote")
    assert isinstance(web_info, ReleaseInfo)
    assert web_info.version == "0.92"
    assert web_info.asset_name == "MaruNote-Update-0.92.exe"
    assert web_info.asset_url == "https://github.com/Giju-Choi/MaruNote/releases/download/v0.92/MaruNote-Update-0.92.exe"

    def fake_urlopen_offline(req, timeout=10.0):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen_offline)
    try:
        fetch_latest_release("Giju-Choi/MaruNote")
    except UpdateCheckError:
        pass
    else:
        raise AssertionError("Expected UpdateCheckError on URLError")


def test_updater_download_streaming(tmp_path, monkeypatch):
    import email.message
    import urllib.request
    from md_editor.updater import download_release_asset

    payload = b"MARU" * 512

    class _StreamResponse:
        def __init__(self, data: bytes):
            self._data = data
            self._pos = 0
            self.headers = email.message.Message()
            self.headers["Content-Length"] = str(len(data))

        def read(self, amt=65536):
            if self._pos >= len(self._data):
                return b""
            step = min(amt if amt and amt > 0 else len(self._data), 500)
            chunk = self._data[self._pos : self._pos + step]
            self._pos += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=20.0: _StreamResponse(payload))

    progress_events: list[tuple[int, int]] = []
    dest = tmp_path / "MaruNote-Setup-0.92.exe"
    out_path = download_release_asset(
        "https://example.com/MaruNote-Setup-0.92.exe",
        dest,
        progress_cb=lambda rec, tot: progress_events.append((rec, tot)),
    )
    assert out_path == dest
    assert dest.read_bytes() == payload
    assert len(progress_events) >= 2
    assert progress_events[-1] == (len(payload), len(payload))


def test_mdx_extension_and_bmp_app_ico(qapp):
    from pathlib import Path
    from PIL import Image
    from md_editor.doc_importer import ALL_OPEN_EXTENSIONS, NATIVE_TEXT_EXTENSIONS
    from md_editor.icons import get_app_ico_path, make_app_icon

    assert ".mdown" in NATIVE_TEXT_EXTENSIONS
    assert ".mdx" in NATIVE_TEXT_EXTENSIONS
    assert ".mdown" in ALL_OPEN_EXTENSIONS
    assert ".mdx" in ALL_OPEN_EXTENSIONS

    ico_path = get_app_ico_path()
    assert ico_path is not None and ico_path.exists()
    raw = ico_path.read_bytes()
    assert b"PNG" not in raw
    im = Image.open(ico_path)
    sizes = im.info.get("sizes") or set()
    assert len(sizes) == 7
    assert (16, 16) in sizes
    assert (256, 256) in sizes
    assert not make_app_icon().isNull()


def test_native_launcher_files_and_version_consistency():
    from pathlib import Path
    from md_editor import __publisher__, __version__

    root = Path(__file__).resolve().parent.parent
    c_src = root / "installer" / "launcher.c"
    rc_src = root / "installer" / "launcher.rc"
    manifest = root / "installer" / "MaruNote.manifest"
    build_py = root / "installer" / "build_offline_windows_installer.py"
    setup_nsi = root / "installer" / "maru_note_setup.nsi"
    update_nsi = root / "installer" / "maru_note_update.nsi"

    assert __publisher__ == "ARA Soft"
    assert c_src.is_file()
    assert rc_src.is_file()
    assert manifest.is_file()

    c_text = c_src.read_text(encoding="utf-8")
    rc_text = rc_src.read_text(encoding="utf-8")
    build_text = build_py.read_text(encoding="utf-8")
    setup_text = setup_nsi.read_text(encoding="utf-8")
    update_text = update_nsi.read_text(encoding="utf-8")

    assert "python312.dll" in c_text
    assert "Py_Main" in c_text
    assert 'VALUE "FileDescription",  "Maru Note"' in rc_text
    assert f'VALUE "CompanyName",      "{__publisher__}"' in rc_text
    assert f'VALUE "ProductVersion",   "{__version__}"' in rc_text
    assert f'VERSION = "{__version__}"' in build_text
    assert f'!define PRODUCT_VERSION "{__version__}"' in setup_text
    assert f'!define PRODUCT_PUBLISHER "{__publisher__}"' in setup_text
    assert f'!define PRODUCT_VERSION "{__version__}"' in update_text
    assert f'!define PRODUCT_PUBLISHER "{__publisher__}"' in update_text
    assert 'WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${PRODUCT_PUBLISHER}"' in update_text









def test_sql_function_and_python_stateful_syntax_highlighting():
    from md_editor.code_highlighter import (
        STATE_CODE_NORMAL,
        STATE_PY_TRIPLE_DQ,
        STATE_SQL_BLOCK_COMMENT,
        build_code_char_formats,
        tokenize_code_line_stateful,
    )
    from md_editor.themes import DARK_PALETTE, LIGHT_PALETTE, SEPIA_PALETTE

    sql_line = (
        "SELECT COUNT(*), COALESCE(a, 0), TO_CHAR(SYSDATE, 'YYYY'), "
        "my_udf(id) FROM #temp_tbl WHERE id IN (1, 2) AND CAST(id AS VARCHAR)"
    )
    toks, state = tokenize_code_line_stateful(sql_line, "sql", STATE_CODE_NORMAL)
    assert state == STATE_CODE_NORMAL
    by_word = {sql_line[s : s + l]: k for s, l, k in toks}
    for kw in ("SELECT", "FROM", "WHERE", "IN", "AS"):
        assert by_word[kw] == "keyword"
    for fn in ("COUNT", "COALESCE", "TO_CHAR", "SYSDATE", "my_udf", "CAST"):
        assert by_word[fn] == "func"
    assert by_word["VARCHAR"] == "type"
    assert "comment" not in [k for _, _, k in toks]

    # Multi-line SQL /* ... */ state propagation
    t1, s1 = tokenize_code_line_stateful("SELECT 1 /* start", "sql", STATE_CODE_NORMAL)
    assert s1 == STATE_SQL_BLOCK_COMMENT
    assert ("SELECT", "keyword") in [("SELECT 1 /* start"[s : s + l], k) for s, l, k in t1]

    t2, s2 = tokenize_code_line_stateful("COUNT(x) SELECT inside", "sql", s1)
    assert s2 == STATE_SQL_BLOCK_COMMENT
    assert [(k, "COUNT(x) SELECT inside"[s : s + l]) for s, l, k in t2] == [
        ("comment", "COUNT(x) SELECT inside")
    ]

    t3, s3 = tokenize_code_line_stateful("end */ + COALESCE(a, 0)", "sql", s2)
    assert s3 == STATE_CODE_NORMAL
    by_w3 = {"end */ + COALESCE(a, 0)"[s : s + l]: k for s, l, k in t3}
    assert by_w3["end */"] == "comment"
    assert by_w3["COALESCE"] == "func"

    # Python decorators, classes, builtins, and triple-quoted multi-line strings
    p_toks, p_state = tokenize_code_line_stateful(
        "@dataclass\n" if False else "@dataclass", "python", STATE_CODE_NORMAL
    )
    assert p_toks == [(0, 10, "type")] and p_state == STATE_CODE_NORMAL

    cls_line = "class JobRunner:"
    c_toks, _ = tokenize_code_line_stateful(cls_line, "python", STATE_CODE_NORMAL)
    assert {cls_line[s : s + l]: k for s, l, k in c_toks} == {
        "class": "keyword",
        "JobRunner": "type",
    }

    def_line = "def run_job(items): return len(items)"
    d_toks, _ = tokenize_code_line_stateful(def_line, "python", STATE_CODE_NORMAL)
    d_map = {def_line[s : s + l]: k for s, l, k in d_toks}
    assert d_map["def"] == "keyword"
    assert d_map["return"] == "keyword"
    assert d_map["run_job"] == "func"
    assert d_map["len"] == "func"

    _, ps1 = tokenize_code_line_stateful('doc = """hello', "python", STATE_CODE_NORMAL)
    assert ps1 == STATE_PY_TRIPLE_DQ
    pt2, ps2 = tokenize_code_line_stateful("def still string", "python", ps1)
    assert ps2 == STATE_PY_TRIPLE_DQ
    assert pt2 == [(0, len("def still string"), "string")]
    pt3, ps3 = tokenize_code_line_stateful('done""" + print(1)', "python", ps2)
    assert ps3 == STATE_CODE_NORMAL
    assert {"done\"\"\"": "string", "print": "func", "1": "number"}.items() <= {
        'done""" + print(1)'[s : s + l]: k for s, l, k in pt3
    }.items()

    # Every theme gives functions a distinct color from keywords and bold weight
    for pal in (LIGHT_PALETTE, SEPIA_PALETTE, DARK_PALETTE):
        fmts = build_code_char_formats(pal)
        assert fmts["func"].foreground().color().name().lower() != fmts["keyword"].foreground().color().name().lower()
        assert fmts["func"].fontWeight() > 500
        assert "type" in fmts


def test_encoding_detection_roundtrip_and_tsql_python_edge_cases(tmp_path):
    from md_editor.code_highlighter import STATE_CODE_NORMAL, tokenize_code_line_stateful
    from md_editor.doc_importer import encoding_display_label, read_text_with_meta, write_text_with_meta

    sample_sql = "SELECT @P_ID, N'한글' FROM TB_TEST;\nGO\n"

    # 1. UTF-16 LE BOM + CRLF (SSMS default)
    p_u16le = tmp_path / "ssms.sql"
    p_u16le.write_bytes(b"\xff\xfe" + sample_sql.replace("\n", "\r\n").encode("utf-16-le"))
    t, enc, eol = read_text_with_meta(p_u16le)
    assert enc == "utf-16-le-bom" and eol == "\r\n" and t == sample_sql and "\x00" not in t
    assert encoding_display_label(enc) == "UTF-16 LE"
    write_text_with_meta(p_u16le, t + "-- edit\n", enc, eol)
    assert p_u16le.read_bytes().startswith(b"\xff\xfe")
    assert p_u16le.read_bytes()[2:].decode("utf-16-le") == (sample_sql + "-- edit\n").replace("\n", "\r\n")

    # 2. UTF-16 BE BOM, BOM-less UTF-16 LE, UTF-8 BOM, CP949
    p_u16be = tmp_path / "be.sql"
    p_u16be.write_bytes(b"\xfe\xff" + sample_sql.encode("utf-16-be"))
    t_be, enc_be, _ = read_text_with_meta(p_u16be)
    assert enc_be == "utf-16-be-bom" and t_be == sample_sql

    p_nobom = tmp_path / "nobom.sql"
    p_nobom.write_bytes("BEGIN\nSELECT 1;\nEND\n".encode("utf-16-le"))
    t_nb, enc_nb, _ = read_text_with_meta(p_nobom)
    assert enc_nb == "utf-16-le" and t_nb == "BEGIN\nSELECT 1;\nEND\n"

    p_u8sig = tmp_path / "bom.sql"
    p_u8sig.write_bytes(b"\xef\xbb\xbf" + sample_sql.encode("utf-8"))
    t_u8, enc_u8, _ = read_text_with_meta(p_u8sig)
    assert enc_u8 == "utf-8-sig" and t_u8 == sample_sql
    write_text_with_meta(p_u8sig, t_u8, enc_u8, "\n")
    assert p_u8sig.read_bytes().startswith(b"\xef\xbb\xbf")

    p_cp949 = tmp_path / "legacy_cp949.sql"
    cp_text = "-- 한글 CP949 주석\nSELECT 1;\n"
    p_cp949.write_bytes(cp_text.encode("cp949"))
    t_cp, enc_cp, _ = read_text_with_meta(p_cp949)
    assert enc_cp == "cp949" and t_cp == cp_text

    # 3. Python // floor division must NOT become a comment
    py_line = "half = total // 2  # keep only real comment"
    py_toks, _ = tokenize_code_line_stateful(py_line, "python", STATE_CODE_NORMAL)
    assert [(py_line[s : s + l], k) for s, l, k in py_toks] == [
        ("2", "number"),
        ("# keep only real comment", "comment"),
    ]

    # 4. T-SQL sized types, N-strings, @vars, keywords, and Windows paths in strings
    tsql = (
        "EXEC dbo.sp_executesql @P_LOCAT_TP = N'한글', "
        "@PATH = 'C:\\backup\\dbo\\2026\\file.sql'; "
        "ALTER PROCEDURE x (@v NVARCHAR(100), @d DECIMAL(18, 2)) AS "
        "SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED GO"
    )
    sql_toks, st = tokenize_code_line_stateful(tsql, "sql", STATE_CODE_NORMAL)
    assert st == STATE_CODE_NORMAL
    by_tok = {tsql[s : s + l]: k for s, l, k in sql_toks}
    for kw in ("EXEC", "ALTER", "PROCEDURE", "AS", "SET", "TRANSACTION", "ISOLATION", "LEVEL", "READ", "UNCOMMITTED", "GO"):
        assert by_tok[kw] == "keyword"
    assert by_tok["NVARCHAR"] == "type"
    assert by_tok["DECIMAL"] == "type"
    assert by_tok["@P_LOCAT_TP"] == "var"
    assert by_tok["@PATH"] == "var"
    assert by_tok["N'한글'"] == "string"
    assert by_tok["'C:\\backup\\dbo\\2026\\file.sql'"] == "string"


def test_diff_engine_blocks_char_spans_whitespace_and_merge():
    from md_editor.compare_tab import (
        apply_block_left_to_right,
        apply_block_right_to_left,
        compute_diff,
    )

    left = "line1 alpha beta\nline2   spaced\nline3 only_left\nline4 same\n"
    right = "line1 alpha xyz\nline2 spaced\nline4 same\nline5 added\n"

    res = compute_diff(left, right, ignore_whitespace=False)
    tags = [b.tag for b in res.blocks]
    assert "replace" in tags
    assert "insert" in tags
    # Intra-line char spans highlighted on replace line 0 ('beta' vs 'xyz')
    assert 0 in res.left_char_spans and 0 in res.right_char_spans
    l_span_start, l_span_len = res.left_char_spans[0][0]
    r_span_start, r_span_len = res.right_char_spans[0][0]
    assert left.splitlines()[0][l_span_start : l_span_start + l_span_len] == "beta"
    assert right.splitlines()[0][r_span_start : r_span_start + r_span_len] == "xyz"

    # Whitespace-insensitive comparison ignores 'line2   spaced' vs 'line2 spaced'
    ws_left = "line1\n  indented   words\nend"
    ws_right = "line1\nindented words\nend"
    res_strict = compute_diff(ws_left, ws_right, ignore_whitespace=False)
    res_relaxed = compute_diff(ws_left, ws_right, ignore_whitespace=True)
    assert len(res_strict.blocks) == 1
    assert res_relaxed.blocks == []

    # Selective one-block merge left -> right and right -> left
    first_replace = next(b for b in res.blocks if b.tag == "replace")
    merged_right = apply_block_left_to_right(left, right, first_replace)
    assert merged_right.splitlines()[0] == "line1 alpha beta"
    assert "line5 added" in merged_right  # unrelated insert block preserved

    insert_blk = next(b for b in res.blocks if b.tag == "insert")
    merged_left = apply_block_right_to_left(left, right, insert_blk)
    assert "line5 added" in merged_left


def test_markdown_frontmatter_inline_tags_and_tag_hash_report(tmp_path):
    from md_editor.md_codec import extract_toc_from_markdown, markdown_to_html_fragment
    from md_editor.md_tags import (
        extract_frontmatter_tags,
        extract_inline_tags,
        filter_summaries_by_query,
        format_tag_hash_report_csv,
        format_tag_hash_report_markdown,
        parse_tag_query,
        scan_folder_markdown_summaries,
        split_frontmatter,
        update_frontmatter_tags,
    )

    sample_md = (
        "---\n"
        "author: 홍길동\n"
        "tags: [회의록, 업무]\n"
        "---\n\n"
        "# 1분기 계획\n\n"
        "이 본문 문장은 절대 출력되면 안 됩니다. #긴급 #업무/기획 #회의록\n"
        "컬러 코드 #6D28D9 와 #FFF 는 태그가 아니며, `#코드내태그` 나\n"
        "[링크](https://example.com/page#section) 도 태그에서 제외됩니다.\n\n"
        "```python\n"
        "#코드블록주석태그\n"
        "```\n\n"
        "## 결정 사항\n"
        "--- \n"
    )

    fm, body = split_frontmatter(sample_md)
    assert fm is not None
    assert "author: 홍길동" in fm
    assert extract_frontmatter_tags(fm) == ["회의록", "업무"]
    assert body.startswith("# 1분기 계획")

    # Ordinary horizontal rules are NOT parsed as frontmatter
    plain_hr = "# 제목\n\n---\n\n본문\n\n---\n"
    assert split_frontmatter(plain_hr) == (None, plain_hr)

    # Frontmatter tag updates preserve unrelated YAML keys and remove empty fence cleanly
    updated = update_frontmatter_tags(sample_md, ["회의록", "배포", "업무"])
    fm2, body2 = split_frontmatter(updated)
    assert fm2 is not None and "author: 홍길동" in fm2
    assert extract_frontmatter_tags(fm2) == ["회의록", "배포", "업무"]
    assert body2.startswith("# 1분기 계획")

    cleared = update_frontmatter_tags("---\ntags: [하나]\n---\n\n# 본문\n", [])
    assert split_frontmatter(cleared)[0] is None
    assert cleared.startswith("# 본문")

    # Inline tag extraction excludes code blocks, inline code, links, headings, hex colors
    inline_tags = extract_inline_tags(sample_md)
    assert inline_tags == ["긴급", "업무/기획", "회의록"]

    # Frontmatter is stripped from rendered HTML and skipped in TOC line block numbers
    frag = markdown_to_html_fragment(sample_md)
    assert "author:" not in frag and "tags:" not in frag
    toc = extract_toc_from_markdown(sample_md)
    assert [(e.level, e.title, e.block_number) for e in toc] == [
        (1, "1분기 계획", 5),
        (2, "결정 사항", 15),
    ]

    # Folder scan + body-free tag/hash reports
    doc_a = tmp_path / "meeting.md"
    doc_a.write_text(sample_md, encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    doc_b = sub / "release.md"
    doc_b.write_text(
        "# 릴리즈 점검\n\n여기의 민감한 상세 본문도 빠져야 합니다. #배포 #체크\n",
        encoding="utf-8",
    )

    summaries = scan_folder_markdown_summaries(tmp_path, include_subfolders=True)
    assert [s.display_name for s in summaries] == ["meeting.md", "sub/release.md"]

    report_md = format_tag_hash_report_markdown(summaries)
    assert "이 본문 문장은 절대 출력되면 안 됩니다" not in report_md
    assert "여기의 민감한 상세 본문도 빠져야 합니다" not in report_md
    assert "meeting.md" in report_md and "sub/release.md" in report_md
    assert "#업무" in report_md and "#긴급" in report_md and "#배포" in report_md
    assert "# 1분기 계획" in report_md and "## 결정 사항" in report_md
    assert f"`{summaries[0].sha256_short}`" in report_md

    report_csv = format_tag_hash_report_csv(summaries, filter_tag="배포")
    assert "sub/release.md" in report_csv
    assert "meeting.md" not in report_csv
    assert "여기의 민감한 상세 본문도 빠져야 합니다" not in report_csv
    assert summaries[1].sha256_short in report_csv

    # Typed query parsing & partial / AND / OR / exact filtering + clickable file links
    assert parse_tag_query("#기획, 우선순위 #회의") == ["기획", "우선순위", "회의"]
    assert [s.display_name for s in filter_summaries_by_query(summaries, "업", exact=False)] == ["meeting.md"]
    assert [s.display_name for s in filter_summaries_by_query(summaries, "업무, 긴급", match_all=True)] == ["meeting.md"]
    assert [s.display_name for s in filter_summaries_by_query(summaries, "긴급, 배포", match_all=False)] == [
        "meeting.md",
        "sub/release.md",
    ]
    assert filter_summaries_by_query(summaries, "업", exact=True) == []

    linked_md = format_tag_hash_report_markdown(
        summaries,
        filter_tag="긴급, 배포",
        match_all=False,
        link_files=True,
    )
    assert f"[meeting.md]({doc_a.as_uri()})" in linked_md
    assert f"[sub/release.md]({doc_b.as_uri()})" in linked_md
    assert "Ctrl+클릭" in linked_md
    assert "이 본문 문장은 절대 출력되면 안 됩니다" not in linked_md


def test_batch_syntax_highlighting_toc_and_crlf_cp949_roundtrip(tmp_path):
    from md_editor.code_highlighter import tokenize_code_line
    from md_editor.doc_importer import (
        CODE_EXT_TO_LANG,
        CODE_TEXT_EXTENSIONS,
        read_text_with_meta,
        write_text_with_meta,
    )
    from md_editor.document_tab import extract_code_toc

    assert ".bat" in CODE_TEXT_EXTENSIONS
    assert ".cmd" in CODE_TEXT_EXTENSIONS
    assert CODE_EXT_TO_LANG[".bat"] == "batch"
    assert CODE_EXT_TO_LANG[".cmd"] == "batch"

    def _kinds(line: str) -> list[tuple[str, str]]:
        return [(line[s : s + l], k) for s, l, k in tokenize_code_line(line, "batch")]

    assert _kinds(":: 섹션 주석") == [(":: 섹션 주석", "comment")]
    assert _kinds("REM 배치 주석") == [("REM 배치 주석", "comment")]

    echo_tokens = _kinds("@echo off")
    assert ("@echo", "keyword") in echo_tokens
    assert ("off", "keyword") in echo_tokens

    set_tokens = _kinds('set "TARGET_DIR=%~dp0out" && if exist "!TARGET_DIR!" call :deploy /s')
    assert ("set", "keyword") in set_tokens
    assert ('"TARGET_DIR=%~dp0out"', "string") in set_tokens
    assert ("if", "keyword") in set_tokens
    assert ("exist", "keyword") in set_tokens
    assert ("call", "keyword") in set_tokens
    assert (":deploy", "func") in set_tokens
    assert ("/s", "type") in set_tokens

    var_tokens = _kinds("for %%i in (%1 %VAR% !DELAYED!) do echo %%i")
    assert ("for", "keyword") in var_tokens
    assert ("%%i", "var") in var_tokens
    assert ("%1", "var") in var_tokens
    assert ("%VAR%", "var") in var_tokens
    assert ("!DELAYED!", "var") in var_tokens

    script = (
        "@echo off\r\n"
        ":: 주석 콜론은 목차에서 제외되어야 함\r\n"
        "set APP_NAME=마루노트\r\n"
        ":build\r\n"
        "echo %APP_NAME% 빌드 중...\r\n"
        ":deploy\r\n"
        "exit /b 0\r\n"
    )
    toc = extract_code_toc(script, "batch")
    assert [(e.level, e.title, e.block_number) for e in toc] == [
        (1, ":build", 3),
        (1, ":deploy", 5),
    ]

    bat_path = tmp_path / "deploy.bat"
    bat_path.write_bytes(script.encode("cp949"))
    text, enc, eol = read_text_with_meta(bat_path)
    assert enc == "cp949"
    assert eol == "\r\n"
    assert "마루노트" in text
    write_text_with_meta(bat_path, text + "REM 추가\n", enc, eol)
    raw = bat_path.read_bytes()
    assert b"\r\nREM " in raw
    assert "마루노트".encode("cp949") in raw


def test_json_syntax_highlighting_toc_and_encoding_roundtrip(tmp_path):
    import json
    from md_editor.code_highlighter import tokenize_code_line
    from md_editor.doc_importer import (
        ALL_OPEN_EXTENSIONS,
        CODE_EXT_TO_LANG,
        CODE_TEXT_EXTENSIONS,
        read_text_with_meta,
        write_text_with_meta,
    )
    from md_editor.document_tab import extract_code_toc

    assert ".json" in CODE_TEXT_EXTENSIONS
    assert CODE_EXT_TO_LANG[".json"] == "json"
    assert ".json" in ALL_OPEN_EXTENSIONS

    def _kinds(line: str) -> list[tuple[str, str]]:
        return [(line[s : s + l], k) for s, l, k in tokenize_code_line(line, "json")]

    line_str = '  "name": "마루 노트", // not-a-comment'
    toks = _kinds(line_str)
    assert ('"name"', "func") in toks
    assert ('"마루 노트"', "string") in toks

    line_num = '  "score": -42.5, "exp": 1e3, "ok": true, "bad": false, "empty": null'
    toks_num = _kinds(line_num)
    assert ('"score"', "func") in toks_num
    assert ("-42.5", "number") in toks_num
    assert ("1e3", "number") in toks_num
    assert ("true", "keyword") in toks_num
    assert ("false", "keyword") in toks_num
    assert ("null", "keyword") in toks_num

    src = (
        "{\r\n"
        '  "app": "Maru Note",\r\n'
        '  "settings": {\r\n'
        '    "theme": "dark",\r\n'
        '    "enabled": true\r\n'
        "  }\r\n"
        "}\r\n"
    )
    toc = extract_code_toc(src, "json")
    assert [(e.level, e.title, e.block_number) for e in toc] == [
        (1, "app", 1),
        (1, "settings", 2),
        (2, "theme", 3),
        (2, "enabled", 4),
    ]

    p = tmp_path / "config.json"
    p.write_bytes(src.encode("utf-8"))
    text, enc, eol = read_text_with_meta(p)
    assert enc == "utf-8"
    assert eol == "\r\n"
    updated = text.replace('"dark"', '"라이트"')
    write_text_with_meta(p, updated, enc, eol)
    raw = p.read_bytes()
    assert b"\r\n" in raw
    assert json.loads(raw.decode("utf-8"))["settings"]["theme"] == "라이트"


def test_pdf_page_range_parser_and_bytes_to_markdown():
    import pymupdf
    import pytest
    from md_editor.pdf_importer import pdf_bytes_to_markdown
    from md_editor.pdf_tab import parse_page_range

    assert parse_page_range("1-2, 4", 5) == [0, 1, 3]
    assert parse_page_range("3, 1-2, 2", 5) == [0, 1, 2]
    for bad in ("", "0", "6", "3-1", "abc"):
        with pytest.raises(ValueError):
            parse_page_range(bad, 5)

    doc = pymupdf.open()
    pg1 = doc.new_page()
    pg1.insert_text((72, 72), "InMemory PDF Heading", fontsize=16)
    pg2 = doc.new_page()
    pg2.insert_text((72, 72), "Second page paragraph body text.", fontsize=11)
    pdf_bytes = bytes(doc.tobytes())
    doc.close()

    md_text, pages = pdf_bytes_to_markdown(pdf_bytes, source_name="memo.pdf")
    assert pages == 2
    assert "InMemory PDF Heading" in md_text
    assert "Second page paragraph body text." in md_text


def test_space_br_selective_merge_and_ssd_draft_store(tmp_path):
    from md_editor.compare_tab import (
        apply_all_space_br_right_to_left,
        apply_block_space_br_right_to_left,
        classify_block_space_br,
        compute_diff,
    )
    from md_editor.doc_importer import read_text_with_meta
    from md_editor.draft_store import DraftStore, commit_text_atomic, text_sha256

    left = (
        "안녕하세요 반갑습니다\n"
        "중간 고정 줄\n"
        "둘째 줄원래텍스트 입니다\n"
        "셋째 줄<br>내용\n"
        "다섯째 줄 본문"
    )
    right = (
        "안녕 하세요   반갑습니다\n"
        "\n"
        "중간 고정 줄\n"
        "둘째 줄 수정된텍스트  입니다  <br/>\n"
        "셋째 줄 내용\n"
        "완전 새로운 문단\n"
        "다섯째 줄 본문"
    )

    res = compute_diff(left, right, ignore_whitespace=False)
    assert len(res.blocks) == 2

    # Mixed + space/br document transfer leaves EVERY original character intact except <space>/<br>
    merged_all, applied_cnt = apply_all_space_br_right_to_left(left, right)
    assert applied_cnt >= 1
    assert "안녕 하세요   반갑습니다" in merged_all
    assert "\n\n" in merged_all  # blank line transferred
    assert "수정된텍스트" not in merged_all  # text change strictly excluded
    assert "원래텍스트" in merged_all  # original text preserved
    assert "완전 새로운 문단" not in merged_all  # inserted text block strictly excluded
    assert "다섯째 줄 본문" in merged_all

    # Pure text-only block classification refuses selective space/br merge
    l_txt_only = "첫 줄\n원래 글자"
    r_txt_only = "첫 줄\n바뀐 내용"
    res_to = compute_diff(l_txt_only, r_txt_only)
    assert len(res_to.blocks) == 1
    assert classify_block_space_br(l_txt_only, r_txt_only, res_to.blocks[0]) == "text_only"
    after_to, changed_to = apply_block_space_br_right_to_left(l_txt_only, r_txt_only, res_to.blocks[0])
    assert changed_to is False
    assert after_to == l_txt_only

    # Blank line deletion & space/br classification
    l_del = "첫째\n\n둘째"
    r_del = "첫째\n둘째"
    res_del = compute_diff(l_del, r_del)
    assert classify_block_space_br(l_del, r_del, res_del.blocks[0]) == "space_br_only"
    after_del, changed_del = apply_block_space_br_right_to_left(l_del, r_del, res_del.blocks[0])
    assert changed_del is True and after_del == "첫째\n둘째"

    # SSD DraftStore + external change check + atomic UTF-16 LE BOM commit
    orig_file = tmp_path / "proc.sql"
    orig_text = "SELECT 1\r\nGO\r\n"
    orig_bytes = b"\xff\xfe" + orig_text.encode("utf-16-le")
    orig_file.write_bytes(orig_bytes)

    store = DraftStore(tmp_path / "drafts")
    rec = store.save_draft(
        orig_file,
        "SELECT  1\n새 주석\nGO\n",
        base_original_text=orig_text,
        encoding="utf-16-le-bom",
        eol="\r\n",
        staged_left_text="SELECT  1\nGO\n",
        space_br_applied_count=1,
    )
    assert rec.draft_path.exists()
    assert rec.staged_path.exists()
    assert rec.meta_path.exists()
    assert orig_file.read_bytes() == orig_bytes  # Original untouched on SSD draft save

    loaded = store.load_draft(orig_file)
    assert loaded is not None
    assert loaded.draft_text == "SELECT  1\n새 주석\nGO\n"
    assert loaded.staged_left_text == "SELECT  1\nGO\n"
    assert loaded.space_br_applied_count == 1
    assert store.is_original_modified_on_disk(orig_file, loaded.original_sha256) is False
    assert store.is_original_modified_on_disk(orig_file, text_sha256("DIFFERENT")) is True

    # Commit atomically preserving UTF-16 LE BOM and CRLF
    commit_text_atomic(orig_file, loaded.staged_left_text, loaded.encoding, loaded.eol)
    raw_after = orig_file.read_bytes()
    assert raw_after.startswith(b"\xff\xfe")
    txt_after, enc_after, eol_after = read_text_with_meta(orig_file)
    assert enc_after == "utf-16-le-bom" and eol_after == "\r\n"
    assert txt_after == "SELECT  1\nGO\n"
    assert raw_after[2:].decode("utf-16-le") == "SELECT  1\r\nGO\r\n"

    store.delete_draft(orig_file)
    assert store.has_draft(orig_file) is False
    assert store.list_drafts() == []


def test_msix_manifest_compliance_and_license_files():
    import xml.etree.ElementTree as ET
    from pathlib import Path

    from PIL import Image
    import pytest

    from md_editor import (
        __license__,
        __publisher__,
        __store_package_name__,
        __store_product_id__,
        __store_publisher_id__,
        __version__,
    )
    from md_editor.updater import version_to_msix_quad

    root = Path(__file__).resolve().parent.parent

    # 1. Store 4-part version conversion checks
    assert version_to_msix_quad("1.01") == "1.0.1.0"
    assert version_to_msix_quad("v1.01") == "1.0.1.0"
    assert version_to_msix_quad("1.1") == "1.1.0.0"
    assert version_to_msix_quad("1.10") == "1.1.0.0"
    assert version_to_msix_quad("1.20") == "1.2.0.0"
    assert version_to_msix_quad("1.30") == "1.3.0.0"
    assert version_to_msix_quad("1.2.3") == "1.2.3.0"
    for bad in ("", "abc", "1.2.70000", "70000.0"):
        with pytest.raises(ValueError):
            version_to_msix_quad(bad)

    # 2. License, third-party notices, and privacy policy checks
    lic_text = (root / "LICENSE").read_text(encoding="utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in lic_text
    assert "Version 3" in lic_text
    assert __license__ == "GNU AGPL-3.0"

    third_party_text = (root / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    assert "PySide6-Essentials" in third_party_text
    assert "LGPL-3.0" in third_party_text
    assert "PyMuPDF" in third_party_text
    assert "GNU AGPL-3.0" in third_party_text

    privacy_text = (root / "PRIVACY.md").read_text(encoding="utf-8")
    assert __store_product_id__ in privacy_text
    assert __publisher__ in privacy_text

    # 3. Workflow and ASCII/CRLF Windows MSIX build script checks
    wf = root / ".github" / "workflows" / "build-msix.yml"
    assert wf.is_file()
    assert "build_msix.py" in wf.read_text(encoding="utf-8")

    bat = root / "installer" / "build_msix_windows.bat"
    raw_bat = bat.read_bytes()
    assert all(b < 128 for b in raw_bat), "build_msix_windows.bat must contain ASCII only"
    assert b"\n" not in raw_bat.replace(b"\r\n", b""), "build_msix_windows.bat must use CRLF"

    # 4. AppxManifest.xml structure, Partner Center identity, and safe FTAs
    manifest_path = root / "installer" / "AppxManifest.xml"
    assert manifest_path.is_file()
    ns = {
        "p": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
        "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
    }
    tree = ET.parse(manifest_path)
    mroot = tree.getroot()
    ident = mroot.find("p:Identity", ns)
    assert ident is not None
    assert ident.get("Name") == __store_package_name__
    assert ident.get("Publisher") == __store_publisher_id__
    assert ident.get("Version") == version_to_msix_quad(__version__)
    assert ident.get("ProcessorArchitecture") == "x64"

    pub_disp = mroot.find("p:Properties/p:PublisherDisplayName", ns)
    assert pub_disp is not None and pub_disp.text == __publisher__

    caps = [c.get("Name") for c in mroot.findall("p:Capabilities/rescap:Capability", ns)]
    assert "runFullTrust" in caps

    ftas = {
        ft.text.strip().lower()
        for ft in mroot.findall(".//uap:FileType", ns)
        if ft.text
    }
    assert {
        ".md", ".markdown", ".mdown", ".mdx",
        ".pdf", ".txt", ".sql", ".py", ".json",
        ".doc", ".docx", ".ppt", ".pptx", ".html", ".htm", ".csv", ".tsv",
    } <= ftas
    assert ".bat" not in ftas
    assert ".cmd" not in ftas

    # 5. MSIX PNG icons (40 files) + Store listing assets (300x300 icon + four 1366x768 screenshots)
    from installer.build_msix import expected_asset_filenames

    msix_assets_dir = root / "installer" / "msix_assets"
    expected = expected_asset_filenames()
    assert len(expected) == 40
    for fname in expected:
        assert (msix_assets_dir / fname).is_file(), f"Missing MSIX asset: {fname}"

    store_dir = root / "installer" / "store_listing_assets"
    app_icon = store_dir / "AppIcon-300x300.png"
    assert app_icon.is_file()
    with Image.open(app_icon) as im:
        assert im.size == (300, 300)

    shot_names = (
        "screenshot_01_wysiwyg_light.png",
        "screenshot_02_split_dark_tags.png",
        "screenshot_03_compare_diff.png",
        "screenshot_04_pdf_viewer.png",
    )
    for shot in shot_names:
        shot_path = store_dir / shot
        assert shot_path.is_file(), f"Missing Store screenshot: {shot}"
        with Image.open(shot_path) as im:
            assert im.size == (1366, 768)

    # 6. NSIS Setup/Update scripts distribute license & privacy files
    setup_nsi = (root / "installer" / "maru_note_setup.nsi").read_text(encoding="utf-8")
    update_nsi = (root / "installer" / "maru_note_update.nsi").read_text(encoding="utf-8")
    for req in ("LICENSE", "THIRD_PARTY_LICENSES.txt", "PRIVACY.md"):
        assert req in setup_nsi
        assert req in update_nsi


def test_msix_packaging_opc_guard_and_single_pri_config(tmp_path):
    import xml.etree.ElementTree as ET

    from installer.build_msix import (
        PACK_MSIX_BAT_LINES,
        _assert_msix_stage_opc_clean,
        _strip_priconfig_packaging,
    )

    stage = tmp_path / "stage"
    (stage / "Assets").mkdir(parents=True)
    (stage / "AppxManifest.xml").write_text("<Package/>", encoding="utf-8")
    (stage / "Assets" / "StoreLogo.scale-100.png").write_bytes(b"\x89PNG")
    docx_templates = stage / "runtime" / "Lib" / "site-packages" / "docx" / "templates"
    docx_templates.mkdir(parents=True)
    (docx_templates / "default.docx").write_bytes(b"PK")
    _assert_msix_stage_opc_clean(stage)

    bad_template = docx_templates / "default-docx-template" / "_rels"
    bad_template.mkdir(parents=True)
    (bad_template / ".rels").write_text("<Relationships/>", encoding="utf-8")
    try:
        _assert_msix_stage_opc_clean(stage)
    except RuntimeError as exc:
        assert "_rels" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError for OPC-reserved _rels path")

    bad_template.parent.joinpath("[Content_Types].xml").write_text("<Types/>", encoding="utf-8")
    try:
        _assert_msix_stage_opc_clean(stage)
    except RuntimeError as exc:
        assert "[Content_Types].xml" in str(exc) or "_rels" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError for [Content_Types].xml path")

    for enc in ("utf-8", "utf-16"):
        sample_xml = (
            f'<?xml version="1.0" encoding="{enc}"?>'
            '<resources targetOsVersion="10.0.0" majorVersion="1">'
            '<packaging><autoResourcePackage qualifier="Scale"/></packaging>'
            '<index root="\\"><default><qualifier name="Language" value="ko-KR"/></default></index>'
            '</resources>'
        )
        cfg = tmp_path / f"priconfig_{enc}.xml"
        cfg.write_bytes(sample_xml.encode(enc))
        _strip_priconfig_packaging(cfg)
        parsed = ET.parse(cfg).getroot()
        tags = [c.tag.rsplit("}", 1)[-1].lower() for c in parsed]
        assert "packaging" not in tags
        assert "index" in tags

    bat_text = "\r\n".join(PACK_MSIX_BAT_LINES)
    bat_text.encode("ascii")
    assert "PRI_ROOT" in bat_text
    assert "RemoveChild" in bat_text


def test_pdf_fonts_parse_span_extract_match_and_ap_rotations(tmp_path):
    import pymupdf
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter

    from md_editor.pdf_fonts import (
        PdfTextStyle,
        annot_visual_rect,
        attach_visual_doc_as_annot_ap,
        build_freetext_ap_doc,
        build_image_stamp_ap_doc,
        extract_span_style_in_rect,
        extract_span_style_near_point,
        extract_text_target_at,
        parse_pdf_font_name,
        resolve_font_for_style,
        sample_page_bg_color,
        visual_to_unrot_rect,
    )

    # 1. Font name parsing
    assert parse_pdf_font_name("BCDGEE+Calibri-Bold") == ("Calibri", True, False, "sans-serif")
    assert parse_pdf_font_name("Arial-BoldMT") == ("Arial", True, False, "sans-serif")
    fam, is_b, is_i, gen = parse_pdf_font_name("TimesNewRomanPS-BoldItalicMT")
    assert fam == "Times New Roman" and is_b is True and is_i is True and gen == "serif"
    assert parse_pdf_font_name("CourierNewPSMT")[3] == "monospace"
    assert parse_pdf_font_name("MalgunGothicBold") == ("Malgun Gothic", True, False, "sans-serif")

    # 2. PdfTextStyle JSON subject roundtrip
    orig_st = PdfTextStyle(
        raw_pdf_font="ABCDEE+Calibri-Bold",
        font_family="Calibri",
        fontsize=13.5,
        bold=True,
        italic=True,
        text_color_hex="#dc2626",
        bg_mode="custom",
        bg_color_hex="#eeeeee",
        border=True,
        border_color_hex="#334155",
        align="center",
        source_note="문서 감지: Calibri 13.5pt",
    )
    subj = orig_st.to_subject()
    restored = PdfTextStyle.from_subject(subj)
    assert restored == orig_st.normalized()
    assert PdfTextStyle.from_subject("plain unrelated subject") is None

    # 3. Span extraction & background sampling on white vs shaded cells
    doc = pymupdf.open()
    page = doc.new_page(width=420, height=520)
    page.draw_rect(pymupdf.Rect(40, 40, 380, 90), fill=(0.93, 0.93, 0.93), color=(0.4, 0.4, 0.4), width=1.0)
    page.insert_text((60, 72), "HEADER CELL", fontsize=15, fontname="hebo", color=(0.11, 0.30, 0.85))
    page.insert_text((60, 140), "BODY CELL", fontsize=11, fontname="helv", color=(0.07, 0.09, 0.15))

    st_near = extract_span_style_near_point(page, (80, 68))
    assert st_near is not None
    assert abs(st_near.fontsize - 15.0) < 0.2
    assert st_near.bold is True
    assert st_near.text_color_hex == "#1C4DD9" or st_near.text_color_hex.startswith("#1")

    st_rect = extract_span_style_in_rect(page, (50, 125, 160, 148))
    assert st_rect is not None and abs(st_rect.fontsize - 11.0) < 0.2

    target = extract_text_target_at(page, (80, 136))
    assert target is not None
    _bbox, txt, _tst = target
    assert "BODY CELL" in txt

    bg_shaded = sample_page_bg_color(page, (55, 55, 165, 80))
    bg_white = sample_page_bg_color(page, (55, 125, 155, 145))
    assert bg_shaded.upper() in ("#EDEDED", "#EEEEEE", "#ECECEC")
    assert bg_white.upper() == "#FFFFFF"

    match = resolve_font_for_style(st_near, doc=doc, page=page, sample_text="HEADER 한글")
    assert match.family_display
    doc.close()

    # 4. Build FreeText + Image Stamp AP across all 4 rotations (0, 90, 180, 270) + garbage=3 persistence
    img = QImage(40, 40, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    qp = QPainter(img)
    qp.setBrush(QColor(220, 38, 38, 255))
    qp.drawEllipse(6, 6, 28, 28)
    qp.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    png_bytes = bytes(buf.data())

    for rot in (0, 90, 180, 270):
        d = pymupdf.open()
        pg = d.new_page(width=400, height=560)
        pg.set_rotation(rot)
        r_vis = pymupdf.Rect(50, 70, 230, 118)
        an = pg.add_freetext_annot(visual_to_unrot_rect(pg, r_vis), "ROT 한글", fontsize=12)
        an.set_info(content="ROT 한글", subject=orig_st.to_subject())
        an.update()
        ax = int(an.xref)
        ft_st = PdfTextStyle(font_family="DejaVu Serif", fontsize=13, bold=True, text_color_hex="#DC2626", bg_mode="transparent")
        fm = resolve_font_for_style(ft_st)
        ap_doc = build_freetext_ap_doc(r_vis.width, r_vis.height, "ROT 한글 TEST", ft_st, fm)
        attach_visual_doc_as_annot_ap(d, 0, ax, ap_doc)
        ap_doc.close()

        pg = d[0]
        s_vis = pymupdf.Rect(260, 70, 310, 120)
        sa = pg.add_stamp_annot(visual_to_unrot_rect(pg, s_vis), stamp=0)
        sa.update()
        sa.set_rect(visual_to_unrot_rect(pg, s_vis))
        sx = int(sa.xref)
        sap = build_image_stamp_ap_doc(s_vis.width, s_vis.height, png_bytes)
        attach_visual_doc_as_annot_ap(d, 0, sx, sap)
        sap.close()

        raw = d.tobytes(garbage=3, deflate=True)
        d.close()

        d2 = pymupdf.open(stream=raw, filetype="pdf")
        p2 = d2[0]
        pix = p2.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
        ft_ink = sum(
            1
            for y in range(int(r_vis.y0), int(r_vis.y1))
            for x in range(int(r_vis.x0), int(r_vis.x1))
            if pix.pixel(x, y) != (255, 255, 255)
        )
        assert ft_ink > 50, f"Expected FreeText ink for rot={rot}, got {ft_ink}"
        # Check Stamp transparent corner, red center, and exact square bounds
        assert pix.pixel(int(s_vis.x0) + 1, int(s_vis.y0) + 1) == (255, 255, 255)
        cx, cy = int((s_vis.x0 + s_vis.x1) / 2), int((s_vis.y0 + s_vis.y1) / 2)
        cr, cg, cb = pix.pixel(cx, cy)[:3]
        assert cr > 180 and cg < 80 and cb < 80
        reloaded_st = [a for a in p2.annots() if a.type[1] == "Stamp"][0]
        sback = annot_visual_rect(p2, reloaded_st)
        assert abs(sback.width - s_vis.width) < 1.0 and abs(sback.height - s_vis.height) < 1.0
        # Verify annot_visual_rect roundtrip
        reloaded_ft = [a for a in p2.annots() if a.type[1] == "FreeText"][0]
        back = annot_visual_rect(p2, reloaded_ft)
        assert abs(back.x0 - r_vis.x0) < 1.0 and abs(back.y0 - r_vis.y0) < 1.0
        d2.close()


def test_pptx_to_markdown_slides_lists_tables_notes_and_errors(tmp_path):
    import zipfile
    from md_editor.doc_importer import (
        ALL_OPEN_EXTENSIONS,
        DocImportError,
        import_document_to_markdown,
        pptx_to_markdown,
    )
    from md_editor.icons import file_ext_icon_spec

    assert ".pptx" in ALL_OPEN_EXTENSIONS
    assert file_ext_icon_spec("deck.pptx", False)[0] == "file_pptx"

    pptx_path = tmp_path / "기획안.pptx"
    with zipfile.ZipFile(pptx_path, "w") as zf:
        zf.writestr(
            "ppt/presentation.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<p:sldIdLst>'
            '<p:sldId id="256" r:id="rId2"/>'
            '<p:sldId id="257" r:id="rId1"/>'
            '</p:sldIdLst></p:presentation>',
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="slides/slide1.xml"/>'
            '<Relationship Id="rId2" Target="slides/slide2.xml"/>'
            '</Relationships>',
        )
        zf.writestr(
            "ppt/slides/slide2.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:sp><p:nvSpPr><p:nvPr><p:ph type="ctrTitle"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>표지 제목</a:t></a:r></a:p></p:txBody></p:sp>'
            '<p:sp><p:nvSpPr><p:nvPr><p:ph type="subTitle"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>부제목입니다</a:t></a:r></a:p></p:txBody></p:sp>'
            '<p:sp><p:nvSpPr><p:nvPr><p:ph type="sldNum"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>77</a:t></a:r></a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>',
        )
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<p:cSld><p:spTree>'
            '<p:sp><p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>본문 슬라이드</a:t></a:r></a:p></p:txBody></p:sp>'
            '<p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
            '<p:txBody>'
            '<a:p><a:pPr lvl="0"><a:buChar char="•"/></a:pPr>'
            '<a:r><a:rPr b="1"/><a:t>강조</a:t></a:r>'
            '<a:r><a:t> </a:t></a:r>'
            '<a:r><a:rPr><a:hlinkClick r:id="rL1"/></a:rPr><a:t>링크</a:t></a:r></a:p>'
            '<a:p><a:pPr lvl="1"><a:buChar char="•"/></a:pPr>'
            '<a:r><a:rPr i="1"/><a:t>하위 항목</a:t></a:r></a:p>'
            '<a:p><a:pPr lvl="0"><a:buAutoNum type="arabicPeriod"/></a:pPr>'
            '<a:r><a:t>순서 항목</a:t></a:r></a:p>'
            '</p:txBody></p:sp>'
            '<p:graphicFrame><a:graphic><a:graphicData><a:tbl>'
            '<a:tr><a:tc><a:txBody><a:p><a:r><a:t>키</a:t></a:r></a:p></a:txBody></a:tc>'
            '<a:tc><a:txBody><a:p><a:r><a:t>값</a:t></a:r></a:p></a:txBody></a:tc></a:tr>'
            '<a:tr><a:tc><a:txBody><a:p><a:r><a:t>PPT</a:t></a:r></a:p></a:txBody></a:tc>'
            '<a:tc><a:txBody><a:p><a:r><a:t>A|B</a:t></a:r></a:p></a:txBody></a:tc></a:tr>'
            '</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'
            '</p:spTree></p:cSld></p:sld>',
        )
        zf.writestr(
            "ppt/slides/_rels/slide1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rL1" Target="https://example.com" TargetMode="External"/>'
            '<Relationship Id="rN1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide1.xml"/>'
            '</Relationships>',
        )
        zf.writestr(
            "ppt/notesSlides/notesSlide1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<p:cSld><p:spTree><p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>발표 시 강조할 포인트</a:t></a:r></a:p></p:txBody>'
            '</p:sp></p:spTree></p:cSld></p:notes>',
        )

    md, badge, summary = import_document_to_markdown(pptx_path)
    assert badge == "PowerPoint"
    assert "# 기획안" in md
    assert md.index("표지 제목") < md.index("본문 슬라이드")
    assert "## 슬라이드 1 — 표지 제목" in md
    assert "### 부제목입니다" in md
    assert "\n77\n" not in md
    assert "- **강조** [링크](https://example.com)" in md
    assert "  - *하위 항목*" in md
    assert "1. 순서 항목" in md
    assert "| 키 | 값 |" in md
    assert "| PPT | A\\|B |" in md
    assert "> **발표자 노트**" in md
    assert "> 발표 시 강조할 포인트" in md
    assert "슬라이드 2장" in summary
    assert "표 1개" in summary
    assert "발표자 노트 1개" in summary

    # Legacy .ppt gives clear Korean guidance
    legacy = tmp_path / "old.ppt"
    legacy.write_bytes(b"legacy")
    with pytest.raises(DocImportError, match=".pptx"):
        import_document_to_markdown(legacy)

    # Corrupt .pptx raises DocImportError
    bad_pptx = tmp_path / "bad.pptx"
    bad_pptx.write_bytes(b"not a zip")
    with pytest.raises(DocImportError):
        pptx_to_markdown(bad_pptx)


def test_office_viewer_powershell_scripts_cache_and_errors(tmp_path, monkeypatch):
    import base64
    import os
    from md_editor.doc_importer import ALL_OPEN_EXTENSIONS, DocImportError, import_document_to_markdown
    from md_editor.icons import file_ext_icon_spec
    from md_editor.office_viewer import (
        OFFICE_VIEWER_EXTENSIONS,
        build_powershell_ppt_script,
        build_powershell_word_script,
        detect_office_pdf_backend,
        encode_powershell_command,
        lookup_cached_office_pdf,
        office_cache_key,
        prune_office_pdf_cache,
    )

    assert OFFICE_VIEWER_EXTENSIONS == {".docx", ".doc", ".pptx", ".ppt"}
    assert OFFICE_VIEWER_EXTENSIONS <= ALL_OPEN_EXTENSIONS
    assert file_ext_icon_spec("report.doc", False)[0] == "file_word"
    assert file_ext_icon_spec("report.docx", False)[0] == "file_word"
    assert file_ext_icon_spec("deck.ppt", False)[0] == "file_pptx"
    assert file_ext_icon_spec("deck.pptx", False)[0] == "file_pptx"

    # PowerShell scripts (Korean paths + single-quote escaping + safe COM flags)
    src_path = tmp_path / "팀'보고서.docx"
    dst_path = tmp_path / "출력.pdf"
    word_ps = build_powershell_word_script(src_path, dst_path)
    assert "Word.Application" in word_ps
    assert "팀''보고서.docx" in word_ps
    assert "ExportAsFixedFormat($dst, 17)" in word_ps
    assert "$word.Visible = $false" in word_ps
    encoded = encode_powershell_command(word_ps)
    assert base64.b64decode(encoded).decode("utf-16-le") == word_ps

    ppt_ps = build_powershell_ppt_script(tmp_path / "발표'자료.pptx", dst_path)
    assert "PowerPoint.Application" in ppt_ps
    assert "발표''자료.pptx" in ppt_ps
    assert "Visible = $false" not in ppt_ps
    assert "Presentations.Open($src, -1, 0, 0)" in ppt_ps
    assert "SaveAs($dst, 32)" in ppt_ps
    assert "$ppt.Presentations.Count -eq 0" in ppt_ps

    # Cache hit, miss, invalidation on mtime change, and pruning
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    doc_file = tmp_path / "sample.docx"
    doc_file.write_bytes(b"v1-docx-content")
    assert lookup_cached_office_pdf(doc_file, cache_dir=cache_dir) is None

    key1 = office_cache_key(doc_file)
    cached_pdf = cache_dir / f"{key1}__ms.pdf"
    cached_pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 200)
    hit = lookup_cached_office_pdf(doc_file, cache_dir=cache_dir)
    assert hit is not None
    assert hit.from_cache is True
    assert hit.engine == "ms_office"
    assert hit.engine_label == "MS Office"
    assert hit.pdf_path == cached_pdf

    # Changing content/mtime invalidates cache key
    doc_file.write_bytes(b"v2-docx-updated-content")
    assert office_cache_key(doc_file) != key1
    assert lookup_cached_office_pdf(doc_file, cache_dir=cache_dir) is None

    # Pruning removes oldest files above max_files
    os.utime(cached_pdf, (500, 500))
    for i in range(5):
        f = cache_dir / f"old_{i}.pdf"
        f.write_bytes(b"x" * 200)
        os.utime(f, (1000 + i * 10, 1000 + i * 10))
    prune_office_pdf_cache(cache_dir, max_files=2)
    remaining = sorted(p.name for p in cache_dir.glob("*.pdf"))
    assert remaining == ["old_3.pdf", "old_4.pdf"]

    # Disable env var blocks backend detection
    monkeypatch.setenv("MARU_NOTE_DISABLE_OFFICE_PDF", "1")
    assert detect_office_pdf_backend(".docx") is None
    assert detect_office_pdf_backend(".ppt") is None
    monkeypatch.delenv("MARU_NOTE_DISABLE_OFFICE_PDF", raising=False)

    # Legacy .doc and .ppt direct MD conversion give clear Korean errors
    legacy_doc = tmp_path / "old.doc"
    legacy_doc.write_bytes(b"legacy-doc")
    with pytest.raises(DocImportError, match=".docx"):
        import_document_to_markdown(legacy_doc)

    legacy_ppt = tmp_path / "old.ppt"
    legacy_ppt.write_bytes(b"legacy-ppt")
    with pytest.raises(DocImportError, match=".pptx"):
        import_document_to_markdown(legacy_ppt)
