"""Headless Qt GUI integration tests and visual screenshot verification."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QInputMethodEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from md_editor.app import MainWindow
from md_editor.exporter import export_html, export_pdf
from md_editor.md_codec import TypographyConfig
from md_editor.settings_manager import SettingsManager


def _ime_commit(widget, text: str) -> None:
    ev = QInputMethodEvent()
    ev.setCommitString(text)
    QApplication.sendEvent(widget, ev)


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_window(tmp_path: Path, initial_file: Path | None = None) -> MainWindow:
    cfg = tmp_path / "settings.json"
    sm = SettingsManager(cfg)
    win = MainWindow(settings=sm, initial_file=initial_file)
    win.resize(1280, 820)
    win.show()
    QApplication.processEvents()
    return win


def test_open_edit_mode_switch_and_save(qapp, tmp_path):
    sample_md = tmp_path / "note.md"
    sample_md.write_text("# 시작 제목\n\n기존 본문입니다.\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=sample_md)
    try:
        assert win.current_file == sample_md.resolve()
        assert not win.is_dirty
        assert win.toc_panel.list_widget.count() == 1
        assert "시작 제목" in win.toc_panel.list_widget.item(0).text()

        # Type in WYSIWYG like a notepad & toggle bold
        ed = win.wysiwyg_editor
        cur = ed.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        ed.setTextCursor(cur)
        ed.insertPlainText("\n추가된 ")
        ed.toggle_bold()
        ed.insertPlainText("강조")
        ed.toggle_bold()
        ed.insertPlainText(" 문장")
        QApplication.processEvents()

        assert win.is_dirty

        # Switch WYSIWYG -> Raw -> Read -> WYSIWYG
        win.set_mode("raw")
        assert win.mode == "raw"
        assert "**강조**" in win.raw_editor.toPlainText()

        win.set_mode("read")
        assert win.mode == "read"
        assert win.wysiwyg_editor.isReadOnly()
        assert not win.format_bar.isVisible()

        win.set_mode("wysiwyg")
        assert not win.wysiwyg_editor.isReadOnly()
        assert win.format_bar.isVisible()

        # Save to disk and verify
        assert win.save_file()
        assert not win.is_dirty
        saved = sample_md.read_text(encoding="utf-8")
        assert "# 시작 제목" in saved
        assert "**강조**" in saved
    finally:
        win.is_dirty = False
        win.close()


def test_auto_markdown_shortcuts_in_wysiwyg(qapp, tmp_path):
    win = _make_window(tmp_path)
    try:
        win.new_document()
        ed = win.wysiwyg_editor
        ed.setFocus()
        QApplication.processEvents()

        # "# " -> Heading 1
        QTest.keyClicks(ed, "#")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "자동 제목")
        QTest.keyClick(ed, Qt.Key.Key_Return)

        # "- " -> Bullet list
        QTest.keyClicks(ed, "-")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "목록 하나")
        QTest.keyClick(ed, Qt.Key.Key_Return)
        # Empty Enter exits bullet list
        QTest.keyClick(ed, Qt.Key.Key_Return)

        # "[] " -> Checklist
        QTest.keyClicks(ed, "[]")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "할 일 항목")
        QTest.keyClick(ed, Qt.Key.Key_Return)
        QTest.keyClick(ed, Qt.Key.Key_Return)

        # "> " -> Blockquote
        QTest.keyClicks(ed, ">")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "명언 테스트")
        QApplication.processEvents()

        md = win.current_markdown()
        assert "# 자동 제목" in md
        assert "- 목록 하나" in md
        assert "- [ ] 할 일 항목" in md
        assert "> 명언 테스트" in md
    finally:
        win.is_dirty = False
        win.close()


def test_find_and_replace_in_both_modes(qapp, tmp_path):
    doc_path = tmp_path / "find.md"
    doc_path.write_text("# 테스트\n\n사과 하나, 사과 둘, 사과 셋.\n", encoding="utf-8")
    win = _make_window(tmp_path, initial_file=doc_path)
    try:
        # WYSIWYG Find & Replace
        win.open_find_bar(replace=True)
        win.find_bar.search_input.setText("사과")
        QApplication.processEvents()
        assert "3" in win.find_bar.count_label.text()

        win.find_bar.replace_input.setText("오렌지")
        replaced = win.find_bar.replace_all()
        assert replaced == 3
        assert "오렌지 하나, 오렌지 둘, 오렌지 셋." in win.wysiwyg_editor.toPlainText()

        # Raw mode Find & Replace
        win.set_mode("raw")
        win.find_bar.search_input.setText("오렌지")
        QApplication.processEvents()
        assert "3" in win.find_bar.count_label.text()
        win.find_bar.replace_input.setText("바나나")
        win.find_bar.replace_current()
        assert win.raw_editor.toPlainText().count("바나나") == 1
        assert win.raw_editor.toPlainText().count("오렌지") == 2
    finally:
        win.is_dirty = False
        win.close()


def test_theme_and_typography_keep_clean_state(qapp, tmp_path):
    doc_path = tmp_path / "clean.md"
    doc_path.write_text("# 깔끔한 문서\n\n변경되지 않음.\n", encoding="utf-8")
    win = _make_window(tmp_path, initial_file=doc_path)
    try:
        assert not win.is_dirty
        win.toggle_theme()
        assert win.settings.get("theme") == "dark"
        assert not win.is_dirty

        win._adjust_font_size(2)
        assert win.settings.get("font_size") == 16
        assert not win.is_dirty

        win.settings.set("line_height", 1.85)
        win._apply_settings_to_ui(rerender_document=True)
        assert not win.is_dirty
    finally:
        win.is_dirty = False
        win.close()


def test_recent_files_and_exports(qapp, tmp_path):
    doc_path = tmp_path / "export_src.md"
    doc_path.write_text(
        "# 내보내기 테스트\n\n한글 본문과 **굵은 글씨**.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n",
        encoding="utf-8",
    )
    win = _make_window(tmp_path, initial_file=doc_path)
    try:
        recents = win.settings.get_recent_files()
        assert str(doc_path.resolve()) in recents

        html_path = tmp_path / "out.html"
        export_html(
            win.current_markdown(), html_path, "내보내기 테스트", win._palette, win._typo
        )
        assert html_path.exists()
        assert "한글 본문과" in html_path.read_text(encoding="utf-8")

        pdf_path = tmp_path / "out.pdf"
        export_pdf(
            win.current_markdown(),
            pdf_path,
            "내보내기 테스트",
            win._typo,
            base_dir=str(tmp_path),
        )
        assert pdf_path.exists()
        pdf_bytes = pdf_path.read_bytes()
        assert pdf_bytes.startswith(b"%PDF")
        assert len(pdf_bytes) > 2000
    finally:
        win.is_dirty = False
        win.close()


def _close_cleanly(win: MainWindow) -> None:
    for t in win._tabs:
        t.set_dirty(False)
    win.close()


def test_mouse_drag_selection_same_line_and_multiline(qapp, tmp_path):
    doc_path = tmp_path / "sel.md"
    doc_path.write_text(
        "첫 번째 줄에서 마우스로 범위를 선택하는 테스트입니다.\n\n"
        "두 번째 줄에서도 자유롭게 드래그할 수 있어야 합니다.\n",
        encoding="utf-8",
    )
    win = _make_window(tmp_path, initial_file=doc_path)
    try:
        ed = win.wysiwyg_editor
        # Make window wide enough so centered left margin > 120px (where old bug broke selection!)
        win.resize(1400, 820)
        QApplication.processEvents()

        # 1. Same-line horizontal drag starting from near the left edge of line 0
        b0 = ed.document().begin()
        c_start = QTextCursor(b0)
        c_start.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        c_end = QTextCursor(b0)
        c_end.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, 12)
        p_start = ed.cursorRect(c_start).center()
        p_end = ed.cursorRect(c_end).center()

        QTest.mousePress(ed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p_start)
        QTest.mouseMove(ed.viewport(), p_end)
        QTest.mouseRelease(ed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p_end)
        QApplication.processEvents()

        same_line_sel = ed.textCursor().selectedText()
        assert len(same_line_sel) >= 8
        assert "첫 번째" in same_line_sel

        # 2. Multi-line drag starting from an unselected position (char 14) on line 0 down to line 1
        b1 = b0.next()
        c_mid0 = QTextCursor(b0)
        c_mid0.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, 14)
        c_mid1 = QTextCursor(b1)
        c_mid1.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, 10)
        pm0 = ed.cursorRect(c_mid0).center()
        pm1 = ed.cursorRect(c_mid1).center()

        QTest.mousePress(ed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pm0)
        QTest.mouseMove(ed.viewport(), pm1)
        QTest.mouseRelease(ed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pm1)
        QApplication.processEvents()

        multi_sel = ed.textCursor().selectedText()
        assert "\u2029" in multi_sel
        assert "선택하는" in multi_sel
        assert "두 번째" in multi_sel
    finally:
        _close_cleanly(win)


def test_editing_never_jumps_scroll_to_top(qapp, tmp_path):
    doc_path = tmp_path / "long_scroll.md"
    lines = ["# 맨 위 제목\n"]
    for i in range(1, 55):
        lines.append(
            f"## 섹션 {i}\n\n{i}번째 문단입니다. 스크롤이 맨 위로 튀지 않는지 검증하기 위한 본문입니다.\n"
        )
    doc_path.write_text("\n".join(lines), encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc_path)
    try:
        ed = win.wysiwyg_editor
        sb = ed.verticalScrollBar()
        cur = ed.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        ed.setTextCursor(cur)
        ed.ensureCursorVisible()
        QApplication.processEvents()

        assert sb.value() > 1000

        # Typing, Enter, Auto-Markdown heading/list/checklist/quote/HR, and toolbar actions
        QTest.keyClicks(ed, "abc")
        QTest.keyClick(ed, Qt.Key.Key_Return)
        assert sb.value() > 1000

        QTest.keyClicks(ed, "##")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "새 소제목")
        QTest.keyClick(ed, Qt.Key.Key_Return)
        assert sb.value() > 1000

        QTest.keyClicks(ed, "-")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "목록 항목")
        QTest.keyClick(ed, Qt.Key.Key_Return)
        QTest.keyClick(ed, Qt.Key.Key_Return)
        assert sb.value() > 1000

        QTest.keyClicks(ed, "[]")
        QTest.keyClick(ed, Qt.Key.Key_Space)
        _ime_commit(ed, "할 일")
        QTest.keyClick(ed, Qt.Key.Key_Return)
        QTest.keyClick(ed, Qt.Key.Key_Return)
        assert sb.value() > 1000

        ed.toggle_blockquote()
        ed.toggle_blockquote()
        ed.insert_horizontal_rule()
        ed.insert_code_block("python")
        ed.insert_table(2, 2)
        QApplication.processEvents()
        assert sb.value() > 1000

        # Trigger TOC/stats timer update & minor window resize
        win._refresh_toc_and_stats()
        win.resize(1260, 810)
        QApplication.processEvents()
        assert sb.value() > 1000
    finally:
        _close_cleanly(win)


def test_multi_document_bottom_tabs(qapp, tmp_path):
    f1 = tmp_path / "doc1.md"
    f2 = tmp_path / "doc2.md"
    f3 = tmp_path / "doc3.md"
    f1.write_text("# 첫 번째 문서\n\n내용 1\n", encoding="utf-8")
    f2.write_text("# 두 번째 문서\n\n내용 2\n", encoding="utf-8")
    f3.write_text("# 세 번째 문서\n\n내용 3\n", encoding="utf-8")

    win = _make_window(tmp_path)
    try:
        # Opening f1 replaces untouched sample tab
        assert win.open_file(f1)
        assert win.tab_bar.count() == 1

        # Opening f2 and f3 creates additional bottom tabs
        assert win.open_file(f2)
        assert win.open_file(f3)
        assert win.tab_bar.count() == 3
        assert win.current_file == f3.resolve()
        assert "세 번째 문서" in win.toc_panel.list_widget.item(0).text()

        # Re-opening f1 focuses existing tab instead of duplicating
        assert win.open_file(f1)
        assert win.tab_bar.count() == 3
        assert win.tab_bar.currentIndex() == 0
        assert win.current_file == f1.resolve()
        assert "첫 번째 문서" in win.toc_panel.list_widget.item(0).text()

        # Independent modes per tab
        win.set_mode("raw")
        assert win.mode == "raw"
        win.tab_bar.setCurrentIndex(1)
        assert win.mode == "wysiwyg"
        assert win.current_file == f2.resolve()

        # Close middle tab
        assert win.close_tab(1)
        assert win.tab_bar.count() == 2

        # Close remaining tabs -> last close creates fresh untitled tab
        assert win.close_tab(1)
        assert win.close_tab(0)
        assert win.tab_bar.count() == 1
        assert win.current_file is None
        assert not win.is_dirty
    finally:
        _close_cleanly(win)


def test_save_as_txt_pdf_and_docx_and_clean_menus(qapp, tmp_path):
    import docx

    src = tmp_path / "source.md"
    src.write_text("# 저장 테스트\n\n일반 **텍스트**와 `코드`입니다.\n", encoding="utf-8")
    win = _make_window(tmp_path, initial_file=src)
    try:
        txt_out = tmp_path / "saved.txt"
        assert win._write_tab_to_path(win.current_tab, txt_out)
        assert txt_out.exists()
        txt_content = txt_out.read_text(encoding="utf-8")
        assert "저장 테스트" in txt_content
        assert "**텍스트**" not in txt_content
        assert "일반 텍스트와 코드입니다." in txt_content

        pdf_out = tmp_path / "saved.pdf"
        assert win._write_tab_to_path(win.current_tab, pdf_out)
        assert pdf_out.exists()
        assert pdf_out.read_bytes().startswith(b"%PDF")

        docx_out = tmp_path / "saved.docx"
        assert win._write_tab_to_path(win.current_tab, docx_out)
        assert docx_out.exists() and docx_out.stat().st_size > 1000
        docx_doc = docx.Document(docx_out)
        docx_text = "\n".join(p.text for p in docx_doc.paragraphs)
        assert "저장 테스트" in docx_text
        assert "일반 텍스트와 코드입니다." in docx_text
        assert not win.is_dirty

        # File menu and header export dropdown must not contain redundant .txt / .pdf entries
        file_menu = win.menuBar().actions()[0].menu()
        file_texts = [a.text() for a in file_menu.actions() if a.text()]
        assert any("다른 이름으로 저장" in t for t in file_texts)
        assert not any(".txt" in t.lower() or ".pdf" in t.lower() for t in file_texts)

        export_texts = [a.text() for a in win.export_btn.menu().actions() if a.text()]
        assert not any(".txt" in t.lower() or ".pdf" in t.lower() for t in export_texts)
        assert any("HTML" in t for t in export_texts)
        assert any("인쇄" in t for t in export_texts)
    finally:
        _close_cleanly(win)


def test_zoom_percent_and_ctrl_wheel(qapp, tmp_path):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent

    lines = ["# 확대 축소 제목", ""]
    lines.extend([f"{i}. 화면 배율 테스트 문단 {i}번입니다." for i in range(1, 70)])
    src = tmp_path / "zoom.md"
    src.write_text("\n\n".join(lines) + "\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=src)
    try:
        ed = win.wysiwyg_editor
        assert win.zoom_percent_btn.text() == "100%"

        win.set_zoom_percent(60)
        assert win.zoom_percent_btn.text() == "60%"
        assert not win.is_dirty
        pt_60 = ed.document().begin().next().charFormat().fontPointSize()

        win.set_zoom_percent(150)
        assert win.zoom_percent_btn.text() == "150%"
        assert not win.is_dirty
        pt_150 = ed.document().begin().next().charFormat().fontPointSize()
        assert pt_150 > pt_60

        # Clamping 50%..250%
        win.set_zoom_percent(10)
        assert win.zoom_percent_btn.text() == "50%"
        win.set_zoom_percent(500)
        assert win.zoom_percent_btn.text() == "250%"

        win.set_zoom_percent(100)
        assert win.zoom_percent_btn.text() == "100%"
        QApplication.processEvents()

        # Scroll down, then Ctrl+Wheel up/down on WYSIWYG editor
        sb = ed.verticalScrollBar()
        assert sb.maximum() > 50
        sb.setValue(sb.maximum() // 2)
        QApplication.processEvents()

        pos = QPointF(ed.viewport().rect().center())
        gpos = QPointF(ed.viewport().mapToGlobal(pos.toPoint()))
        ev_up = QWheelEvent(
            pos,
            gpos,
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(ed.viewport(), ev_up)
        QApplication.processEvents()
        assert win.zoom_percent_btn.text() == "110%"
        assert sb.value() > 0
        assert not win.is_dirty

        for _ in range(2):
            ev_down = QWheelEvent(
                pos,
                gpos,
                QPoint(0, 0),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.ControlModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(ed.viewport(), ev_down)
        QApplication.processEvents()
        assert win.zoom_percent_btn.text() == "90%"
        assert not win.is_dirty

        # Switch to Raw editor and verify Ctrl+Wheel zooms monospace font
        win.set_mode("raw")
        QApplication.processEvents()
        raw_ed = win.current_tab.raw_editor
        raw_pt_90 = raw_ed.font().pointSizeF()
        raw_pos = QPointF(raw_ed.viewport().rect().center())
        raw_gpos = QPointF(raw_ed.viewport().mapToGlobal(raw_pos.toPoint()))
        ev_raw_up = QWheelEvent(
            raw_pos,
            raw_gpos,
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(raw_ed.viewport(), ev_raw_up)
        QApplication.processEvents()
        assert win.zoom_percent_btn.text() == "100%"
        assert raw_ed.font().pointSizeF() > raw_pt_90
        assert not win.is_dirty
    finally:
        _close_cleanly(win)


def test_open_pdf_converts_to_editable_markdown(qapp, tmp_path):
    pdf_src = tmp_path / "converted_src.pdf"
    sample_md = (
        "# PDF 변환 문서\n\n"
        "PDF를 열면 마크다운으로 변환되어 수정할 수 있습니다.\n\n"
        "| 구분 | 내용 |\n| --- | --- |\n| 테스트 | 성공 |\n"
    )
    export_pdf(sample_md, pdf_src, "PDF 변환 테스트", TypographyConfig(), base_dir=str(tmp_path))

    win = _make_window(tmp_path)
    try:
        assert win.open_file(pdf_src)
        assert win.current_tab.is_pdf_tab is True
        assert win.current_file == pdf_src.resolve()

        # Click "MD로 변환" inside PdfTab to convert into an editable Markdown tab
        win.current_tab.btn_convert_md.click()
        qapp.processEvents()
        qapp.processEvents()

        assert win.current_tab.is_pdf_tab is False
        assert win.current_file is None
        assert win.current_tab.suggested_save_path == pdf_src.resolve().with_suffix(".md")
        assert "PDF 변환 문서" in win.current_markdown()
        assert "| 구분 | 내용 |" in win.current_markdown()

        # Edit the converted Markdown and save as .md
        win.wysiwyg_editor.insertPlainText("수정 추가 ")
        md_saved = tmp_path / "edited_from_pdf.md"
        assert win._write_tab_to_path(win.current_tab, md_saved)
        assert md_saved.exists()
        assert "수정 추가" in md_saved.read_text(encoding="utf-8")
    finally:
        _close_cleanly(win)


def test_session_restore_with_unsaved_draft_and_renamed_tab(qapp, tmp_path):
    from md_editor.settings_manager import SettingsManager

    doc_path = tmp_path / "saved_doc.md"
    doc_path.write_text("# 저장된 문서\n\n기존 본문\n", encoding="utf-8")

    cfg = tmp_path / "settings.json"
    sm1 = SettingsManager(cfg)
    sm1.set("restore_session", True)

    win1 = MainWindow(settings=sm1, initial_file=doc_path)
    try:
        win1.new_document()
        assert win1.rename_tab(1, "임시 아이디어 메모")
        win1.wysiwyg_editor.insertPlainText("아직 저장하지 않은 초안입니다.")
        QApplication.processEvents()
        assert win1.is_dirty
        win1.close()
    finally:
        win1.deleteLater()

    sm2 = SettingsManager(cfg)
    win2 = MainWindow(settings=sm2)
    try:
        assert len(win2._tabs) == 2
        assert win2.tab_bar.currentIndex() == 1
        assert win2._tabs[0].file_path == doc_path.resolve()
        assert win2._tabs[1].file_path is None
        assert win2._tabs[1].display_title() == "임시 아이디어 메모"
        assert "아직 저장하지 않은 초안" in win2._tabs[1].current_markdown()
        assert win2._tabs[1].is_dirty
    finally:
        for t in win2._tabs:
            t.set_dirty(False)
        win2.settings.set("restore_session", False)
        win2.close()


def test_external_file_change_detection_and_reload(qapp, tmp_path):
    import os

    doc_path = tmp_path / "watched.md"
    doc_path.write_text("# 초기 제목\n\n원래 내용\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc_path)
    try:
        assert not win.external_change_banner.isVisible()

        st = doc_path.stat()
        doc_path.write_text("# 초기 제목\n\n외부에서 수정된 내용입니다.\n", encoding="utf-8")
        os.utime(doc_path, (st.st_atime + 5.0, st.st_mtime + 5.0))

        win._check_active_tab_external_change()
        QApplication.processEvents()
        assert win.external_change_banner.isVisible()

        win.btn_reload_external.click()
        QApplication.processEvents()
        assert not win.external_change_banner.isVisible()
        assert "외부에서 수정된 내용입니다" in win.current_markdown()
        assert not win.is_dirty
    finally:
        _close_cleanly(win)


def test_tab_context_helpers_close_others_and_right(qapp, tmp_path):
    files = []
    for idx in range(4):
        p = tmp_path / f"doc_{idx}.md"
        p.write_text(f"# 문서 {idx}\n", encoding="utf-8")
        files.append(p)

    win = _make_window(tmp_path, initial_file=files[0])
    try:
        for p in files[1:]:
            win.open_file(p)
        assert len(win._tabs) == 4

        win.close_tabs_to_right(1)
        assert len(win._tabs) == 2
        assert [t.display_title() for t in win._tabs] == ["doc_0.md", "doc_1.md"]

        win.open_file(files[2])
        assert len(win._tabs) == 3
        win.close_other_tabs(1)
        assert len(win._tabs) == 1
        assert win.current_tab.display_title() == "doc_1.md"
    finally:
        _close_cleanly(win)


def test_open_docx_html_csv_converts_to_markdown(qapp, tmp_path, monkeypatch):
    from md_editor.exporter import export_docx

    monkeypatch.setenv("MARU_NOTE_DISABLE_OFFICE_PDF", "1")
    docx_p = tmp_path / "sample.docx"
    export_docx("# Word 제목\n\n워드 변환 테스트\n", docx_p, "Word 테스트", TypographyConfig())

    html_p = tmp_path / "page.html"
    html_p.write_text(
        "<html><body><h1>HTML 제목</h1><p>일반 <strong>굵은</strong> 내용과 "
        "<mark>강조</mark> · <u>밑줄</u></p></body></html>",
        encoding="utf-8",
    )

    csv_p = tmp_path / "sheet.csv"
    csv_p.write_text("이름,역할\n마루,에디터\n테스트,검증\n", encoding="utf-8")

    win = _make_window(tmp_path)
    try:
        assert win.open_file(docx_p)
        assert "Word 제목" in win.current_markdown()
        assert "워드 변환 테스트" in win.current_markdown()

        assert win.open_file(html_p)
        html_md = win.current_markdown()
        assert "# HTML 제목" in html_md
        assert "**굵은**" in html_md
        assert "==강조==" in html_md
        assert "<u>밑줄</u>" in html_md

        assert win.open_file(csv_p)
        csv_md = win.current_markdown()
        assert "| 이름 | 역할 |" in csv_md
        assert "| 마루 | 에디터 |" in csv_md
    finally:
        _close_cleanly(win)


def test_highlight_underline_and_code_copy_in_wysiwyg(qapp, tmp_path):
    src = tmp_path / "rich.md"
    src.write_text(
        "# 코드와 서식\n\n"
        "```python\n"
        "def hello():\n"
        "    return 42\n"
        "```\n\n"
        "기본 본문\n",
        encoding="utf-8",
    )
    win = _make_window(tmp_path, initial_file=src)
    try:
        ed = win.wysiwyg_editor
        assert ed._code_highlighter is not None

        # Toggle highlight & underline in WYSIWYG
        cur = ed.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        ed.setTextCursor(cur)
        ed.insertPlainText("\n")
        ed.toggle_highlight()
        ed.insertPlainText("형광펜")
        ed.toggle_highlight()
        ed.insertPlainText(" ")
        ed.toggle_underline()
        ed.insertPlainText("밑줄글")
        ed.toggle_underline()
        QApplication.processEvents()

        md = win.current_markdown()
        assert "==형광펜==" in md
        assert "<u>밑줄글</u>" in md

        # Raw mode formatting buttons
        win.set_mode("raw")
        raw = win.raw_editor
        raw.moveCursor(QTextCursor.MoveOperation.End)
        raw.toggle_highlight()
        raw.moveCursor(QTextCursor.MoveOperation.End)
        raw.insertPlainText(" ")
        raw.toggle_underline()
        raw_txt = raw.toPlainText()
        assert "==강조==" in raw_txt
        assert "<u>밑줄</u>" in raw_txt

        # Code block copy pill click in WYSIWYG mode
        win.set_mode("wysiwyg")
        QApplication.processEvents()
        assert len(ed._code_copy_rects) >= 1
        pill_rect = ed._code_copy_rects[0][0]
        QTest.mousePress(
            ed.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            pill_rect.center().toPoint(),
        )
        QApplication.processEvents()
        clip = QApplication.clipboard().text()
        assert "def hello():" in clip
        assert "return 42" in clip
    finally:
        _close_cleanly(win)


def test_local_md_link_opens_in_new_tab(qapp, tmp_path):
    target_b = tmp_path / "target_note.md"
    target_b.write_text("# 연결된 문서 B\n\n여기로 이동했습니다.\n", encoding="utf-8")

    doc_a = tmp_path / "index.md"
    doc_a.write_text("# 메인 문서\n\n[다음 문서 보기](./target_note.md)\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc_a)
    try:
        assert len(win._tabs) == 1
        assert win.open_link("./target_note.md")
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_file == target_b.resolve()
        assert "연결된 문서 B" in win.current_markdown()
    finally:
        _close_cleanly(win)


def test_split_view_live_preview_and_sync(qapp, tmp_path):
    doc = tmp_path / "split.md"
    doc.write_text("# 분할 테스트\n\n초기 텍스트\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc)
    try:
        win.set_mode("split")
        QApplication.processEvents()
        tab = win.current_tab
        assert win.mode == "split"
        assert tab.raw_editor.isVisible()
        assert tab.preview_editor.isVisible()
        assert tab.preview_editor.isReadOnly()

        tab.raw_editor.appendPlainText("\n## 새로 추가한 제목\n")
        tab.refresh_split_preview()
        QApplication.processEvents()
        assert "새로 추가한 제목" in tab.preview_editor.toPlainText()
    finally:
        _close_cleanly(win)


def test_folder_sidebar_lists_and_opens_files(qapp, tmp_path):
    a = tmp_path / "alpha.md"
    b = tmp_path / "beta.md"
    a.write_text("# 알파\n", encoding="utf-8")
    b.write_text("# 베타 문서\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=a)
    try:
        win.toc_panel.set_active_tab("folder")
        win.toc_panel.set_folder(tmp_path)
        QApplication.processEvents()

        items = [
            win.toc_panel.folder_list.item(i).text()
            for i in range(win.toc_panel.folder_list.count())
        ]
        assert "alpha.md" in items
        assert "beta.md" in items

        win.toc_panel.file_selected.emit(str(b))
        QApplication.processEvents()
        assert win.current_file == b.resolve()
        assert "베타 문서" in win.current_markdown()
    finally:
        _close_cleanly(win)


def test_auto_save_writes_dirty_file(qapp, tmp_path):
    doc = tmp_path / "autosave.md"
    doc.write_text("# 자동 저장\n\n초기 문장\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc)
    try:
        win.settings.set("auto_save", True)
        win.wysiwyg_editor.insertPlainText("자동 저장 추가 문장\n")
        QApplication.processEvents()
        assert win.is_dirty

        win._run_auto_save()
        QApplication.processEvents()
        assert not win.is_dirty
        assert "자동 저장 추가 문장" in doc.read_text(encoding="utf-8")
    finally:
        _close_cleanly(win)


def test_sepia_theme_and_focus_mode(qapp, tmp_path):
    doc = tmp_path / "sepia_focus.md"
    doc.write_text("# 세피아 & 집중 모드\n\n편안한 읽기\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc)
    try:
        win.set_theme("sepia")
        QApplication.processEvents()
        assert win._palette.name == "sepia"
        assert not win.is_dirty

        assert win.header_bar.isVisible()
        assert win.format_bar.isVisible()
        assert win.statusBar().isVisible()

        win.toggle_focus_mode(True)
        QApplication.processEvents()
        assert win.is_focus_mode
        assert not win.menuBar().isVisible()
        assert not win.header_bar.isVisible()
        assert not win.format_bar.isVisible()
        assert not win.bottom_tab_strip.isVisible()
        assert not win.statusBar().isVisible()

        win.toggle_focus_mode(False)
        QApplication.processEvents()
        assert not win.is_focus_mode
        assert win.menuBar().isVisible()
        assert win.header_bar.isVisible()
        assert win.format_bar.isVisible()
        assert win.bottom_tab_strip.isVisible()
        assert win.statusBar().isVisible()
    finally:
        _close_cleanly(win)


def test_capture_visual_verification_screenshots(qapp, tmp_path):
    """Render v0.9 themes, vector icon toolbar, split view, and folder sidebar at 1280x820."""
    env_dir = os.environ.get("MD_NOTE_SCREENSHOT_DIR", "").strip()
    out_dir = Path(env_dir) if env_dir else tmp_path
    out_dir.mkdir(parents=True, exist_ok=True)

    extra_a = tmp_path / "회의록.md"
    extra_a.write_text("# 주간 회의록\n\n- 일정 확인\n", encoding="utf-8")
    extra_b = tmp_path / "아이디어.md"
    extra_b.write_text("# 메모 아이디어\n\n빠른 메모\n", encoding="utf-8")

    win = _make_window(tmp_path)
    try:
        # Open additional tabs so bottom tab bar shows multi-tab layout
        win.open_file(extra_a)
        win.open_file(extra_b)
        win.load_sample_welcome()
        win.tab_bar.setCurrentIndex(2)
        QApplication.processEvents()

        # 1. Light Theme: Vector Icon Toolbar + Rich Welcome Doc + Multi-Tab
        win.grab().save(str(out_dir / "preview_v09_light.png"))

        # 2. Sepia Theme + Split View (Raw + Live Preview)
        win.set_theme("sepia")
        win.set_mode("split")
        QApplication.processEvents()
        win.grab().save(str(out_dir / "preview_v09_sepia_split.png"))

        # 3. Dark Theme + Folder Explorer Sidebar + Code Block Highlighting & Copy Pill
        win.set_mode("wysiwyg")
        win.set_theme("dark")
        win.toc_panel.set_folder(tmp_path)
        win.toc_panel.set_active_tab("folder")
        entries, _, _ = win.current_tab.get_toc_and_stats()
        for entry in entries:
            if "코드 블록" in entry.title:
                win.wysiwyg_editor.jump_to_block(entry.block_number)
                break
        QApplication.processEvents()
        win.grab().save(str(out_dir / "preview_v09_dark_folder.png"))

        for fname in (
            "preview_v09_light.png",
            "preview_v09_sepia_split.png",
            "preview_v09_dark_folder.png",
        ):
            p = out_dir / fname
            assert p.exists() and p.stat().st_size > 10000
    finally:
        _close_cleanly(win)


def test_help_menu_update_action_and_dialog_states(qapp, tmp_path, monkeypatch):
    from md_editor.dialogs import UpdateDialog
    from md_editor.updater import ReleaseInfo

    win = _make_window(tmp_path)
    dlg = None
    try:
        help_menus = [a for a in win.menuBar().actions() if "도움말" in a.text()]
        assert len(help_menus) == 1
        help_menu = help_menus[0].menu()
        assert help_menu is not None
        action_map = {a.text(): a for a in help_menu.actions() if not a.isSeparator()}
        assert "업데이트 확인..." in action_map
        assert "GitHub 저장소 열기" in action_map

        # Regression: triggering QAction.triggered(bool=False) must NOT leak False into UpdateDialog
        captured: list[UpdateDialog] = []
        monkeypatch.setattr(UpdateDialog, "start_check", lambda self: None)

        def fake_exec(self):
            captured.append(self)
            return 0

        monkeypatch.setattr(UpdateDialog, "exec", fake_exec)
        action_map["업데이트 확인..."].trigger()
        QApplication.processEvents()
        assert len(captured) == 1
        assert captured[0]._release is None

        # Regression: View -> Focus Mode action must toggle cleanly via QAction.triggered(bool)
        view_menus = [a for a in win.menuBar().actions() if "보기" in a.text()]
        assert len(view_menus) == 1
        view_actions = {a.text(): a for a in view_menus[0].menu().actions() if not a.isSeparator()}
        assert "집중 모드 전환" in view_actions
        assert not win._is_focus_mode
        view_actions["집중 모드 전환"].trigger()
        QApplication.processEvents()
        assert win._is_focus_mode
        view_actions["집중 모드 전환"].trigger()
        QApplication.processEvents()
        assert not win._is_focus_mode

        # .mdx file opens natively as a Markdown tab
        mdx_path = tmp_path / "sample.mdx"
        mdx_path.write_text("# MDX 문서 제목\n\n일반 본문 텍스트입니다.\n", encoding="utf-8")
        assert win.open_file(mdx_path)
        QApplication.processEvents()
        assert "MDX 문서 제목" in win.wysiwyg_editor.toPlainText()

        from PySide6.QtWidgets import QTextBrowser
        from md_editor import __version__

        cur_ver = __version__
        ver_parts = (cur_ver.split(".") + ["0"])[:2]
        maj_i = int(ver_parts[0])
        mn_i = int(ver_parts[1].ljust(2, "0")[:2]) + 1
        if mn_i >= 100:
            maj_i += 1
            mn_i = 0
        next_ver = f"{maj_i}.{mn_i:02d}"

        dlg = UpdateDialog(
            current_version=cur_ver,
            auto_start=False,
            palette=win._palette,
            typo=win._typo,
            parent=win,
        )
        assert isinstance(dlg.notes_edit, QTextBrowser)
        dlg.show()
        QApplication.processEvents()

        # Case 1: No release published yet
        dlg.apply_release_result(None)
        QApplication.processEvents()
        assert dlg.status_label.text()
        assert dlg.btn_download.isHidden()
        assert dlg.btn_install.isHidden()

        # Case 2: Already on latest version with Markdown release notes
        md_notes = (
            f"## Maru Note (마루 노트) v{cur_ver}\n\n"
            "가볍고 편안한 마크다운(`.md`) 에디터입니다.\n\n"
            "### 주요 변경 사항\n"
            "- **설치본 / 업데이트본 분리**: 경량 `Update` 파일 우선 다운로드\n"
            "- **릴리즈 노트 서식 렌더링**: 원문 대신 마크다운 문서로 보기 좋게 표시\n"
        )
        same_rel = ReleaseInfo(
            tag_name=f"v{cur_ver}",
            version=cur_ver,
            name=f"Maru Note {cur_ver}",
            body=md_notes,
            html_url=f"https://github.com/Giju-Choi/MaruNote/releases/tag/v{cur_ver}",
            published_at="2026-12-16T00:00:00Z",
            is_prerelease=False,
            asset_name=f"MaruNote-Update-{cur_ver}.exe",
            asset_url=f"https://example.com/MaruNote-Update-{cur_ver}.exe",
            asset_size=660 * 1024,
        )
        dlg.apply_release_result(same_rel)
        QApplication.processEvents()
        assert dlg.btn_download.isHidden()
        assert dlg.btn_install.isHidden()
        plain = dlg.notes_edit.toPlainText()
        assert "주요 변경 사항" in plain
        assert "설치본 / 업데이트본 분리" in plain
        assert "## " not in plain
        assert "### " not in plain
        assert "**" not in plain
        assert "`Update`" not in plain
        assert "font-weight" in dlg.notes_edit.toHtml()

        # Case 3: Newer release available with lightweight Update .exe asset
        new_rel = ReleaseInfo(
            tag_name=f"v{next_ver}",
            version=next_ver,
            name=f"Maru Note {next_ver}",
            body="### 새로운 기능\n- **새 기능과 버그 수정** (`Update` 테스트)\n",
            html_url=f"https://github.com/Giju-Choi/MaruNote/releases/tag/v{next_ver}",
            published_at="2026-12-16T02:00:00Z",
            is_prerelease=False,
            asset_name=f"MaruNote-Update-{next_ver}.exe",
            asset_url=f"https://example.com/MaruNote-Update-{next_ver}.exe",
            asset_size=280 * 1024,
        )
        dlg.apply_release_result(new_rel)
        QApplication.processEvents()
        assert not dlg.btn_download.isHidden()
        assert dlg.btn_download.isEnabled()
        assert dlg.btn_install.isHidden()
        assert "280 KB" in dlg.status_label.text()
        assert "경량 업데이트" in dlg.status_label.text()
        assert f"MaruNote-Update-{next_ver}.exe" in dlg.btn_download.text()
        plain_new = dlg.notes_edit.toPlainText()
        assert "새 기능과 버그 수정" in plain_new
        assert "### " not in plain_new
        assert "**" not in plain_new

        # Startup update notification banner: hidden initially & for same version, shown for newer version
        assert win.update_banner.isHidden()
        win._on_silent_update_found(same_rel)
        QApplication.processEvents()
        assert win.update_banner.isHidden()

        win._on_silent_update_found(new_rel)
        QApplication.processEvents()
        assert not win.update_banner.isHidden()
        banner_txt = win.update_banner_label.text()
        assert f"v{next_ver}" in banner_txt
        assert "280 KB" in banner_txt

        captured.clear()
        win.btn_open_update_banner.click()
        QApplication.processEvents()
        assert win.update_banner.isHidden()
        assert len(captured) == 1
        assert captured[0]._release == new_rel
    finally:
        if dlg is not None:
            dlg.close()
        _close_cleanly(win)


def test_highlight_removal_all_drag_directions_and_raw_mode(qapp, tmp_path):
    win = _make_window(tmp_path)
    try:
        ed = win.wysiwyg_editor
        src = "앞글자 ==형광펜== 뒷글자\n"
        # First compute target positions dynamically
        win.current_tab.load_markdown(src, file_path=None, is_sample=False, mark_dirty=False)
        QApplication.processEvents()
        plain = ed.toPlainText()
        idx = plain.index("형광펜")

        drag_cases = [
            ("L->R exact", idx, idx + 3),
            ("R->L exact", idx + 3, idx),
            ("with leading space", idx - 1, idx + 3),
            ("with trailing space", idx, idx + 4),
        ]
        for label, anchor_pos, cur_pos in drag_cases:
            win.current_tab.load_markdown(src, file_path=None, is_sample=False, mark_dirty=False)
            QApplication.processEvents()
            c = ed.textCursor()
            c.setPosition(anchor_pos)
            c.setPosition(cur_pos, QTextCursor.MoveMode.KeepAnchor)
            ed.setTextCursor(c)
            QApplication.processEvents()
            assert ed.get_active_format_state()["highlight"], f"{label}: highlight state should be active"
            ed.toggle_highlight()
            QApplication.processEvents()
            result_md = win.current_markdown().strip()
            assert result_md == "앞글자 형광펜 뒷글자", f"{label}: got {result_md!r}"

        # Raw mode: selecting inner word inside ==강조== unwraps cleanly
        win.set_mode("raw")
        QApplication.processEvents()
        win.raw_editor.setPlainText("앞 ==강조== 뒤")
        rc = win.raw_editor.textCursor()
        inner_idx = win.raw_editor.toPlainText().index("강조")
        rc.setPosition(inner_idx)
        rc.setPosition(inner_idx + 2, QTextCursor.MoveMode.KeepAnchor)
        win.raw_editor.setTextCursor(rc)
        win.raw_editor.toggle_highlight()
        QApplication.processEvents()
        assert win.raw_editor.toPlainText() == "앞 강조 뒤"
        assert win.raw_editor.textCursor().selectedText() == "강조"
    finally:
        _close_cleanly(win)


def test_undo_after_open_never_clears_document(qapp, tmp_path):
    sample = tmp_path / "undo_guard.md"
    sample.write_text(
        "# 보존될 제목\n\n열자마자 Ctrl+Z를 눌러도 사라지면 안 됩니다.\n",
        encoding="utf-8",
    )

    win = _make_window(tmp_path, initial_file=sample)
    try:
        ed = win.wysiwyg_editor
        assert not ed.document().isUndoAvailable()

        # Immediate Ctrl+Z after open must keep the document intact
        ed.undo()
        win._dispatch_edit("undo")
        QApplication.processEvents()
        assert "보존될 제목" in ed.toPlainText()
        assert "사라지면 안 됩니다" in ed.toPlainText()
        assert not win.is_dirty

        # Edit, undo edit, then undo again -> stops cleanly at initial loaded state
        cur = ed.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.End)
        ed.setTextCursor(cur)
        ed.setFocus()
        _ime_commit(ed, " 추가입력")
        QApplication.processEvents()
        assert "추가입력" in ed.toPlainText()

        ed.undo()
        QApplication.processEvents()
        assert "추가입력" not in ed.toPlainText()
        assert "보존될 제목" in ed.toPlainText()

        ed.undo()
        QApplication.processEvents()
        assert "보존될 제목" in ed.toPlainText()
        assert "사라지면 안 됩니다" in ed.toPlainText()

        # Mode switch to raw must not expose whole-document replace on undo stack
        win.set_mode("raw")
        QApplication.processEvents()
        assert not win.raw_editor.document().isUndoAvailable()
        win.raw_editor.undo()
        QApplication.processEvents()
        assert "보존될 제목" in win.raw_editor.toPlainText()
        assert "사라지면 안 됩니다" in win.raw_editor.toPlainText()

        # Switch back and re-render on theme change -> undo stack stays empty
        win.set_mode("wysiwyg")
        win.set_theme("dark")
        QApplication.processEvents()
        assert not ed.document().isUndoAvailable()
        ed.undo()
        QApplication.processEvents()
        assert "보존될 제목" in ed.toPlainText()
        assert "사라지면 안 됩니다" in ed.toPlainText()
    finally:
        _close_cleanly(win)


def test_clear_formatting_and_new_tab_button_position(qapp, tmp_path):
    win = _make_window(tmp_path)
    try:
        win.resize(1280, 820)
        win.new_document()
        QApplication.processEvents()

        # '+' button sits right next to the last tab rather than far-right edge
        assert win.tab_bar.count() >= 2
        tab_right = win.tab_bar.x() + win.tab_bar.width()
        assert win.new_tab_btn.x() >= tab_right - 2
        assert win.new_tab_btn.x() < win.width() // 2

        # Toolbar button and Format menu action exist
        fmt_menus = [a for a in win.menuBar().actions() if "서식" in a.text()]
        assert len(fmt_menus) == 1
        fmt_texts = [a.text() for a in fmt_menus[0].menu().actions() if not a.isSeparator()]
        assert "서식 지우기" in fmt_texts
        assert hasattr(win, "btn_clear_format")

        # WYSIWYG inline clear preserves surrounding block (e.g. heading stays untouched)
        ed = win.wysiwyg_editor
        src = "# 제목\n\n앞 **==<u>복합강조</u>==** 뒤\n"
        win.current_tab.load_markdown(src, file_path=None, is_sample=False, mark_dirty=False)
        QApplication.processEvents()
        plain = ed.toPlainText()
        pos = plain.index("복합강조")
        c = ed.textCursor()
        c.setPosition(pos)
        c.setPosition(pos + len("복합강조"), QTextCursor.MoveMode.KeepAnchor)
        ed.setTextCursor(c)
        ed.clear_formatting()
        QApplication.processEvents()
        md_after_inline = win.current_markdown()
        assert "# 제목" in md_after_inline
        assert "앞 복합강조 뒤" in md_after_inline

        # WYSIWYG no-selection clear on heading converts block to plain body paragraph
        hc = ed.textCursor()
        hc.setPosition(1)
        ed.setTextCursor(hc)
        ed.clear_formatting()
        QApplication.processEvents()
        md_after_heading = win.current_markdown()
        assert not md_after_heading.lstrip().startswith("#")
        assert "제목" in md_after_heading

        # Raw mode clear_formatting strips block prefix + nested inline markers
        win.set_mode("raw")
        QApplication.processEvents()
        win.raw_editor.setPlainText("## **==강조 제목==**")
        rc = win.raw_editor.textCursor()
        rc.setPosition(0)
        win.raw_editor.setTextCursor(rc)
        win.raw_editor.clear_formatting()
        QApplication.processEvents()
        assert win.raw_editor.toPlainText() == "강조 제목"
    finally:
        _close_cleanly(win)


def test_close_all_tabs(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    f1 = tmp_path / "one.md"
    f2 = tmp_path / "two.md"
    f1.write_text("# 1\n", encoding="utf-8")
    f2.write_text("# 2\n", encoding="utf-8")

    win = _make_window(tmp_path)
    try:
        file_menus = [a for a in win.menuBar().actions() if "파일" in a.text()]
        assert len(file_menus) == 1
        file_actions = {a.text(): a for a in file_menus[0].menu().actions() if not a.isSeparator()}
        assert "모든 탭 닫기" in file_actions

        win.open_file(f1)
        win.open_file(f2)
        win.new_document()
        win.wysiwyg_editor.insertPlainText("저장 전 임시 내용")
        QApplication.processEvents()
        assert win.tab_bar.count() == 3

        # Cancel on dirty tab aborts closing remaining tabs
        choice = {"label": "취소"}

        def fake_box_exec(box):
            for btn in box.buttons():
                if btn.text() == choice["label"]:
                    btn.click()
                    break
            return 0

        monkeypatch.setattr(QMessageBox, "exec", fake_box_exec)
        win.close_all_tabs()
        QApplication.processEvents()
        assert win.tab_bar.count() >= 1
        assert win.is_dirty

        # Discard closes everything cleanly leaving a single fresh blank tab
        choice["label"] = "저장 안 함"
        file_actions["모든 탭 닫기"].trigger()
        QApplication.processEvents()
        assert win.tab_bar.count() == 1
        assert win.current_file is None
        assert not win.is_dirty
        assert win.current_tab.display_title() == "제목 없음.md"
    finally:
        _close_cleanly(win)


def test_split_view_independent_scroll_and_sync_toggle(qapp, tmp_path):
    doc = tmp_path / "tall_split.md"
    lines = ["# 스크롤 테스트"] + [f"본문 줄 {i}: 독립 스크롤 확인용 텍스트입니다." for i in range(1, 140)]
    doc.write_text("\n\n".join(lines) + "\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=doc)
    try:
        win.resize(1100, 620)
        win.show()
        QApplication.processEvents()
        assert win.btn_split_sync.isHidden()

        win.set_mode("split")
        QApplication.processEvents()
        tab = win.current_tab
        assert not win.btn_split_sync.isHidden()
        assert not win.btn_split_sync.isChecked()
        assert not tab.split_scroll_sync()

        raw_sb = tab.raw_editor.verticalScrollBar()
        prev_sb = tab.preview_editor.verticalScrollBar()
        assert raw_sb.maximum() > 40
        assert prev_sb.maximum() > 40

        # Independent scrolling: moving raw_editor does NOT move preview_editor
        target_raw = raw_sb.maximum() // 2
        raw_sb.setValue(target_raw)
        QApplication.processEvents()
        assert raw_sb.value() == target_raw
        assert prev_sb.value() == 0

        # Moving preview_editor does NOT move raw_editor either
        target_prev = prev_sb.maximum() // 2
        prev_sb.setValue(target_prev)
        QApplication.processEvents()
        assert prev_sb.value() == target_prev
        assert raw_sb.value() == target_raw

        # Leaving split hides sync button
        win.set_mode("wysiwyg")
        QApplication.processEvents()
        assert win.btn_split_sync.isHidden()

        # Re-enter split and enable sync toggle
        win.set_mode("split")
        win.btn_split_sync.setChecked(True)
        QApplication.processEvents()
        assert win.settings.get("split_scroll_sync") is True
        assert tab.split_scroll_sync() is True

        raw_sb.setValue(raw_sb.maximum())
        QApplication.processEvents()
        assert prev_sb.value() >= prev_sb.maximum() - 2
    finally:
        _close_cleanly(win)


def test_explorer_ext_icons_colors_remarks_favorites_and_this_pc(qapp, tmp_path):
    from md_editor.icons import file_ext_icon_spec, make_file_ext_icon, make_folder_icon
    from md_editor.settings_manager import SettingsManager
    from md_editor.toc_panel import TocPanel, enumerate_computer_locations

    # Extension-specific icons differ visually by file type
    specs = {
        ext: file_ext_icon_spec(f"sample{ext}", is_dark=False)
        for ext in (".md", ".mdx", ".txt", ".pdf", ".docx", ".html", ".csv")
    }
    assert len(set(specs.values())) == 7
    assert not make_file_ext_icon("note.pdf", custom_color="#DC2626").isNull()
    assert not make_folder_icon("#64748B", custom_color="#22C55E").isNull()

    proj = tmp_path / "프로젝트A"
    proj.mkdir()
    note = tmp_path / "노트.md"
    note.write_text("# 노트 문서\n", encoding="utf-8")
    pdf_stub = tmp_path / "보고서.pdf"
    pdf_stub.write_bytes(b"%PDF-1.4\n")

    win = _make_window(tmp_path, initial_file=note)
    try:
        win.toc_panel.set_active_tab("folder")
        win.toc_panel.set_folder(tmp_path)
        QApplication.processEvents()

        # Assign custom color + remark to folder and color to file
        win.toc_panel.set_item_color(str(proj), "#EF4444")
        win.toc_panel.set_item_remark(str(proj), "1분기 핵심")
        win.toc_panel.set_item_color(str(pdf_stub), "#22C55E")
        QApplication.processEvents()

        item_map = {
            win.toc_panel.folder_list.item(i).text(): win.toc_panel.folder_list.item(i)
            for i in range(win.toc_panel.folder_list.count())
        }
        assert item_map["프로젝트A"].data(TocPanel.ROLE_COLOR) == "#EF4444"
        assert item_map["프로젝트A"].data(TocPanel.ROLE_REMARK) == "1분기 핵심"
        assert "메모: 1분기 핵심" in item_map["프로젝트A"].toolTip()
        assert item_map["보고서.pdf"].data(TocPanel.ROLE_COLOR) == "#22C55E"

        # Favorites: folder via toc_panel & active document via header fav_btn
        win.toc_panel.toggle_item_favorite(str(proj))
        win.toggle_current_file_favorite()
        QApplication.processEvents()
        assert win.fav_btn.isChecked()
        assert not win.toc_panel.favorites_section.isHidden()
        assert win.toc_panel.favorites_list.count() == 2

        # Bottom tabs show non-null extension icons
        assert not win.tab_bar.tabIcon(win.tab_bar.currentIndex()).isNull()

        # Persistence check with a fresh SettingsManager on the same settings.json
        reloaded = SettingsManager(win.settings.settings_path)
        assert reloaded.is_favorite(proj)
        assert reloaded.is_favorite(note)
        assert reloaded.get_explorer_meta(proj) == {"color": "#EF4444", "remark": "1분기 핵심"}

        # Going up from drive/filesystem root enters '내 컴퓨터' view
        win.toc_panel.set_folder(Path(tmp_path.anchor or "/"))
        win.toc_panel._go_parent_folder()
        QApplication.processEvents()
        assert win.toc_panel._is_computer_view is True
        assert win.toc_panel.folder_path_label.text() == "내 컴퓨터"
        assert win.toc_panel.folder_list.count() >= 1

        # Cloud drive / sync root discovery in enumerate_computer_locations
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        fake_od = fake_home / "OneDrive"
        fake_od.mkdir()
        fake_gd = fake_home / "Google Drive"
        fake_gd.mkdir()
        locs = enumerate_computer_locations(home_dir=fake_home, env={"OneDrive": str(fake_od)})
        cloud_paths = {Path(loc.path).resolve() for loc in locs if loc.kind == "cloud"}
        assert fake_od.resolve() in cloud_paths
        assert fake_gd.resolve() in cloud_paths
    finally:
        _close_cleanly(win)


def test_folder_requires_double_click_while_file_opens_on_single_click(qapp, tmp_path):
    sub = tmp_path / "서브폴더"
    sub.mkdir()
    sub_note = sub / "안쪽.md"
    sub_note.write_text("# 안쪽 문서\n\n내용입니다.\n", encoding="utf-8")
    root_note = tmp_path / "루트.md"
    root_note.write_text("# 루트 문서\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=root_note)
    try:
        win.toc_panel.set_active_tab("folder")
        win.toc_panel.set_folder(tmp_path)
        win.toc_panel.toggle_item_favorite(str(sub))
        QApplication.processEvents()

        def _find_item(list_widget, name: str):
            for i in range(list_widget.count()):
                it = list_widget.item(i)
                if it.text() == name:
                    return it
            raise AssertionError(f"Missing explorer item: {name}")

        # Single-click on folder selects without entering
        folder_item = _find_item(win.toc_panel.folder_list, "서브폴더")
        win.toc_panel.folder_list.itemClicked.emit(folder_item)
        QApplication.processEvents()
        assert win.toc_panel.current_folder() == tmp_path.resolve()

        # Double-click enters folder
        win.toc_panel.folder_list.itemDoubleClicked.emit(folder_item)
        QApplication.processEvents()
        assert win.toc_panel.current_folder() == sub.resolve()

        # Keyboard Enter also opens selected folder
        win.toc_panel.set_folder(tmp_path)
        QApplication.processEvents()
        folder_item_2 = _find_item(win.toc_panel.folder_list, "서브폴더")
        win.toc_panel.folder_list.setCurrentItem(folder_item_2)
        QTest.keyClick(win.toc_panel.folder_list, Qt.Key_Return)
        QApplication.processEvents()
        assert win.toc_panel.current_folder() == sub.resolve()

        # Favorites folder also requires double-click, not single-click
        win.toc_panel.set_folder(tmp_path)
        QApplication.processEvents()
        fav_folder = _find_item(win.toc_panel.favorites_list, "서브폴더")
        win.toc_panel.favorites_list.itemClicked.emit(fav_folder)
        QApplication.processEvents()
        assert win.toc_panel.current_folder() == tmp_path.resolve()

        win.toc_panel.favorites_list.itemDoubleClicked.emit(fav_folder)
        QApplication.processEvents()
        assert win.toc_panel.current_folder() == sub.resolve()

        # Single-click on file opens reusable preview tab; double-click pins it
        file_item = _find_item(win.toc_panel.folder_list, "안쪽.md")
        win.toc_panel.folder_list.itemClicked.emit(file_item)
        QApplication.processEvents()
        assert win.current_file == sub_note.resolve()
        assert win.current_tab.is_preview is True
        assert "# 안쪽 문서" in win.current_tab.current_markdown()

        win.toc_panel.folder_list.itemDoubleClicked.emit(file_item)
        QApplication.processEvents()
        assert win.current_file == sub_note.resolve()
        assert win.current_tab.is_preview is False
    finally:
        _close_cleanly(win)


def test_sql_and_python_files_open_highlight_and_save_losslessly(qapp, tmp_path):
    from md_editor.icons import file_ext_icon_spec

    assert file_ext_icon_spec("query.sql", False) != file_ext_icon_spec("app.py", False)
    assert file_ext_icon_spec("query.sql", False) != file_ext_icon_spec("doc.md", False)
    assert file_ext_icon_spec("app.py", False) != file_ext_icon_spec("note.txt", False)

    sql_text = (
        "-- 매출 집계\n"
        "/* 여러 줄\n"
        "   주석 블록 */\n"
        "SELECT dept_id,\n"
        "       COUNT(*) AS cnt,\n"
        "       COALESCE(SUM(amount), 0) AS total_amt,\n"
        "       TO_CHAR(SYSDATE, 'YYYY-MM-DD') AS run_dt\n"
        "FROM #temp_orders\n"
        "WHERE status IN ('DONE', 'PAID');\n"
    )
    py_text = (
        "import math\n\n"
        "class ReportBuilder:\n"
        '    """Multi-line\n'
        '    docstring example."""\n\n'
        "    def build(self, values):\n"
        "        half = len(values) // 2  # 반올림 없는 나눗셈\n"
        "        return sum(values[:half + 1])\n"
    )
    sql_path = tmp_path / "analytics.sql"
    py_path = tmp_path / "pipeline.py"
    sql_path.write_text(sql_text, encoding="utf-8")
    py_path.write_text(py_text, encoding="utf-8")

    win = _make_window(tmp_path, initial_file=sql_path)
    try:
        sql_tab = win.current_tab
        assert sql_tab.is_code_file() is True
        assert sql_tab.is_non_markdown() is True
        assert sql_tab.code_language == "sql"
        assert sql_tab.mode == "raw"

        # Non-MD files show ONLY [편집 | 읽기], with raw/split/format bar & format menu hidden/disabled
        assert not win.btn_mode_wysiwyg.isHidden()
        assert win.btn_mode_wysiwyg.isEnabled()
        assert win.btn_mode_wysiwyg.text() == "편집"
        assert win.btn_mode_wysiwyg.isChecked()
        assert not win.btn_mode_read.isHidden()
        assert win.btn_mode_read.isEnabled()
        assert win.btn_mode_raw.isHidden()
        assert win.btn_mode_split.isHidden()
        assert win.format_bar.isHidden()
        assert not win.format_menu.isEnabled()
        assert "SQL 편집" in win.status_mode_label.text()

        # Mode switch attempt to wysiwyg stays safely in raw edit buffer
        win.set_mode("wysiwyg")
        QApplication.processEvents()
        assert sql_tab.mode == "raw"

        # Read mode works for code files and becomes read-only
        win.set_mode("read")
        QApplication.processEvents()
        assert sql_tab.mode == "read"
        assert win.btn_mode_read.isChecked()
        assert "SQL 읽기 전용" in win.status_mode_label.text()
        assert sql_tab.raw_editor.isReadOnly()

        # Clicking "편집" button returns code file to editable mode
        win.btn_mode_wysiwyg.click()
        QApplication.processEvents()
        assert sql_tab.mode == "raw"
        assert win.btn_mode_wysiwyg.isChecked()
        assert not sql_tab.raw_editor.isReadOnly()

        # Distinct colors for SQL keyword (SELECT) vs function (COUNT)
        doc = sql_tab.raw_editor.document()
        select_block = doc.findBlockByNumber(3)
        count_block = doc.findBlockByNumber(4)
        select_colors = {
            r.format.foreground().color().name().lower()
            for r in select_block.layout().formats()
            if r.start == 0
        }
        count_styles = [
            (r.format.fontWeight(), r.format.foreground().color().name().lower())
            for r in count_block.layout().formats()
            if count_block.text()[r.start : r.start + r.length] == "COUNT"
        ]
        assert select_colors
        assert count_styles
        assert count_styles[0][0] > 500
        assert count_styles[0][1] not in select_colors

        # Edit and save preserves SQL verbatim without Markdown escaping
        sql_tab.raw_editor.moveCursor(QTextCursor.End)
        sql_tab.raw_editor.insertPlainText("-- end\n")
        assert win.save_file() is True
        saved_sql = sql_path.read_text(encoding="utf-8")
        assert saved_sql == sql_text + "-- end\n"
        assert "```sql\n" in sql_tab.exportable_markdown()

        # Open Python file in another tab and check // floor division is not a comment
        win.open_file(py_path)
        QApplication.processEvents()
        py_tab = win.current_tab
        assert py_tab.is_code_file() is True
        assert py_tab.is_non_markdown() is True
        assert py_tab.code_language == "python"
        assert py_tab.mode == "raw"
        assert "Python 편집" in win.status_mode_label.text()
        assert not win.btn_mode_wysiwyg.isHidden() and win.btn_mode_wysiwyg.isChecked()
        assert win.btn_mode_raw.isHidden() and win.btn_mode_split.isHidden()

        py_doc = py_tab.raw_editor.document()
        div_block = py_doc.findBlockByNumber(7)
        div_line = div_block.text()
        div_op_pos = div_line.index("//")
        comment_pos = div_line.index("#")
        comment_color = win._palette.syn_comment.lower()
        assert all(
            not (r.start <= div_op_pos < r.start + r.length and r.format.foreground().color().name().lower() == comment_color)
            for r in div_block.layout().formats()
        )
        assert any(
            r.start <= comment_pos < r.start + r.length and r.format.foreground().color().name().lower() == comment_color
            for r in div_block.layout().formats()
        )

        py_tab.raw_editor.moveCursor(QTextCursor.End)
        py_tab.raw_editor.insertPlainText("\nprint(math.pi)\n")
        assert win.save_file() is True
        assert py_path.read_text(encoding="utf-8") == py_text + "\nprint(math.pi)\n"

        # Sidebar lists both .sql and .py files
        win.toc_panel.set_active_tab("folder")
        win.toc_panel.set_folder(tmp_path)
        QApplication.processEvents()
        listed = {
            win.toc_panel.folder_list.item(i).text()
            for i in range(win.toc_panel.folder_list.count())
        }
        assert {"analytics.sql", "pipeline.py"}.issubset(listed)
    finally:
        _close_cleanly(win)


def test_utf16_sql_stored_proc_roundtrip_and_non_md_mode_toggle(qapp, tmp_path):
    sp_text = (
        "/* 저장 프로시저 주석 */\n"
        "IF OBJECT_ID('dbo.SP_UI_CM_05_Q1', 'P') IS NULL\n"
        "    EXEC dbo.sp_executesql @statement = N'CREATE PROCEDURE [dbo].[SP_UI_CM_05_Q1] AS';\n"
        "GO\n"
        "ALTER PROCEDURE [dbo].[SP_UI_CM_05_Q1] (\n"
        "    @P_LOCAT_TP NVARCHAR(100) = 'DEFAULT'\n"
        ")\n"
        "AS\n"
        "SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED\n"
        "BEGIN\n"
        "    SELECT COALESCE(A.QTY, 0) FROM TB_BOM A;\n"
        "END\n"
    )
    sp_path = tmp_path / "SP_UI_CM_05_Q1.sql"
    sp_path.write_bytes(b"\xff\xfe" + sp_text.replace("\n", "\r\n").encode("utf-16-le"))

    txt_path = tmp_path / "memo.txt"
    txt_path.write_text("# not markdown\nplain text line\n", encoding="utf-8")

    md_path = tmp_path / "guide.md"
    md_path.write_text("# 가이드 문서\n\n본문입니다.\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=sp_path)
    try:
        sp_tab = win.current_tab
        editor_text = sp_tab.raw_editor.toPlainText()
        assert "\x00" not in editor_text
        assert editor_text.splitlines() == sp_text.splitlines()
        assert "UTF-16 LE" in win.status_msg_label.text()
        assert sp_tab.file_encoding == "utf-16-le-bom"
        assert sp_tab.file_line_ending == "\r\n"

        # ALTER PROCEDURE appears in TOC
        toc_entries, _, _ = sp_tab.get_toc_and_stats()
        assert any("PROCEDURE" in e.title and "SP_UI_CM_05_Q1" in e.title for e in toc_entries)

        # NVARCHAR(100) highlighted as type (distinct from func OBJECT_ID and var @P_LOCAT_TP)
        doc = sp_tab.raw_editor.document()
        param_blk = doc.findBlockByNumber(5)
        param_txt = param_blk.text()
        param_formats = [
            (param_txt[r.start : r.start + r.length], r.format.foreground().color().name().lower())
            for r in param_blk.layout().formats()
        ]
        by_tok = dict(param_formats)
        obj_blk = doc.findBlockByNumber(1)
        obj_txt = obj_blk.text()
        obj_colors = {
            obj_txt[r.start : r.start + r.length]: r.format.foreground().color().name().lower()
            for r in obj_blk.layout().formats()
        }
        assert "NVARCHAR" in by_tok and "@P_LOCAT_TP" in by_tok
        assert by_tok["NVARCHAR"] != obj_colors["OBJECT_ID"]
        assert by_tok["NVARCHAR"] != obj_colors["IF"]
        assert by_tok["@P_LOCAT_TP"] != by_tok["NVARCHAR"]

        # Tab key inserts 4 spaces in SQL/Python editor
        sp_tab.raw_editor.moveCursor(QTextCursor.End)
        QTest.keyClick(sp_tab.raw_editor, Qt.Key_Tab)
        sp_tab.raw_editor.insertPlainText("-- saved\n")
        assert win.save_file() is True

        raw_saved = sp_path.read_bytes()
        assert raw_saved.startswith(b"\xff\xfe")
        decoded_saved = raw_saved[2:].decode("utf-16-le")
        assert "\r\n" in decoded_saved
        assert decoded_saved.replace("\r\n", "\n") == sp_text + "    -- saved\n"

        # Plain .txt file uses [편집 | 읽기] with no Markdown syntax formatting
        win.open_file(txt_path)
        QApplication.processEvents()
        txt_tab = win.current_tab
        assert txt_tab.is_non_markdown() is True
        assert txt_tab.is_code_file() is False
        assert "텍스트 편집" in win.status_mode_label.text()
        assert not win.btn_mode_wysiwyg.isHidden() and win.btn_mode_wysiwyg.isChecked()
        assert win.btn_mode_raw.isHidden() and win.btn_mode_split.isHidden()
        assert not win.format_menu.isEnabled()
        assert txt_tab.raw_editor.document().findBlockByNumber(0).layout().formats() == []

        # Opening a .md file restores all 4 mode buttons and format menu
        win.open_file(md_path)
        QApplication.processEvents()
        assert win.current_tab.is_markdown_file() is True
        assert not win.btn_mode_raw.isHidden() and win.btn_mode_raw.isEnabled()
        assert not win.btn_mode_split.isHidden() and win.btn_mode_split.isEnabled()
        assert win.format_menu.isEnabled()
    finally:
        _close_cleanly(win)


def test_compare_tab_visual_identity_navigation_selective_merge_and_save(qapp, tmp_path):
    v1_sql = (
        "CREATE PROCEDURE dbo.usp_GetItem\n"
        "AS\n"
        "BEGIN\n"
        "    SELECT @A = 1;\n"
        "    SELECT @B = 2;\n"
        "END\n"
    )
    v2_sql = (
        "CREATE PROCEDURE dbo.usp_GetItem\n"
        "AS\n"
        "BEGIN\n"
        "    SELECT @A = 99;\n"
        "    SELECT @B = 2;\n"
        "    -- extra line\n"
        "END\n"
    )
    p_v1 = tmp_path / "v1.sql"
    p_v2 = tmp_path / "v2.sql"
    p_v1.write_bytes(b"\xff\xfe" + v1_sql.replace("\n", "\r\n").encode("utf-16-le"))
    p_v2.write_bytes(b"\xff\xfe" + v2_sql.replace("\n", "\r\n").encode("utf-16-le"))

    p_md = tmp_path / "notes.md"
    p_md.write_text("# 노트\n\n기존 본문입니다.\n", encoding="utf-8")

    # Also test whitespace toggle directly on a small pair
    p_ws1 = tmp_path / "ws1.txt"
    p_ws2 = tmp_path / "ws2.txt"
    p_ws1.write_text("alpha   beta\n", encoding="utf-8")
    p_ws2.write_text("alpha beta\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=p_md)
    try:
        win.open_file(p_v2)
        QApplication.processEvents()

        cmp_tab = win.open_compare_tab(left_path=p_v1, right_path=p_v2)
        QApplication.processEvents()
        cmp_idx = win._index_of_tab(cmp_tab)

        # Unmistakable visual tab identity & disabled document chrome
        assert cmp_tab.is_compare_tab is True
        assert cmp_tab.display_title().startswith("[비교]")
        assert win.tab_bar.tabTextColor(cmp_idx).name().lower() == "#6d28d9"
        assert not win.tab_bar.tabIcon(cmp_idx).isNull()
        assert win.mode_switcher.isHidden()
        assert not win.format_menu.isEnabled()
        assert win.status_mode_label.text() == "모드: 파일 비교"

        # Dark theme uses light purple tab text color
        win.set_theme("dark")
        QApplication.processEvents()
        assert win.tab_bar.tabTextColor(cmp_idx).name().lower() == "#c084fc"
        win.set_theme("light")
        QApplication.processEvents()

        # Diff count, navigation, and TOC diff outline
        assert len(cmp_tab._diff_result.blocks) == 2
        assert cmp_tab._current_diff_idx == 0
        cmp_tab.navigate_diff(1)
        assert cmp_tab._current_diff_idx == 1
        toc_entries, _, _ = cmp_tab.get_toc_and_stats()
        assert len(toc_entries) == 2 and "차이 #1" in toc_entries[0].title
        cmp_tab.jump_to_diff_index(0)
        assert cmp_tab._current_diff_idx == 0

        # Selective block merge left -> right + one-step Ctrl+Z undo + re-apply + UTF-16 LE BOM save
        cmp_tab.copy_current_left_to_right()
        QApplication.processEvents()
        assert "SELECT @A = 1;" in cmp_tab.right_editor.toPlainText()
        assert cmp_tab.right_dirty is True

        cmp_tab.right_editor.undo()
        QApplication.processEvents()
        assert "SELECT @A = 99;" in cmp_tab.right_editor.toPlainText()

        cmp_tab.copy_current_left_to_right()
        QApplication.processEvents()
        assert win.save_file() is True
        saved_bytes = p_v2.read_bytes()
        assert saved_bytes.startswith(b"\xff\xfe")
        saved_decoded = saved_bytes[2:].decode("utf-16-le")
        assert "\r\n" in saved_decoded and "SELECT @A = 1;" in saved_decoded

        # Whitespace-insensitive toggle clears whitespace-only diffs
        ws_cmp = win.open_compare_tab(left_path=p_ws1, right_path=p_ws2)
        QApplication.processEvents()
        assert len(ws_cmp._diff_result.blocks) == 1
        ws_cmp.chk_ignore_ws.setChecked(True)
        QApplication.processEvents()
        assert len(ws_cmp._diff_result.blocks) == 0

        # Switching back to a .md tab restores full 4-button chrome & normal tab text color
        md_idx = win._index_of_tab(next(t for t in win._tabs if t.file_path == p_md.resolve()))
        win.tab_bar.setCurrentIndex(md_idx)
        QApplication.processEvents()
        assert not win.mode_switcher.isHidden()
        assert win.format_menu.isEnabled()
        assert win.tab_bar.tabTextColor(md_idx).name().lower() != "#6d28d9"

        # Compare modified buffer with saved disk original
        win.wysiwyg_editor.moveCursor(QTextCursor.End)
        win.wysiwyg_editor.insertPlainText("\n추가 수정 줄")
        QApplication.processEvents()
        orig_cmp = win.compare_current_with_disk_original()
        QApplication.processEvents()
        assert orig_cmp is not None
        assert orig_cmp.left_read_only is True
        assert orig_cmp.right_dirty is True
        assert "(원본)" in orig_cmp.left_label

        # Session save and restore includes CompareTab without ghost blank tabs
        win._save_session()
    finally:
        _close_cleanly(win)

    win2 = _make_window(tmp_path)
    try:
        QApplication.processEvents()
        assert any(t.is_compare_tab for t in win2._tabs)
        assert not any(t.is_reusable_blank() for t in win2._tabs)
    finally:
        _close_cleanly(win2)


def test_markdown_tag_bar_frontmatter_roundtrip_sidebar_and_tag_hash_report(qapp, tmp_path):
    from md_editor.dialogs import TagHashReportDialog

    p_plan = tmp_path / "plan.md"
    p_plan.write_text(
        "---\n"
        "author: 김철수\n"
        "tags: [기획]\n"
        "---\n\n"
        "# 프로젝트 로드맵\n\n"
        "이 비밀 본문 문장은 요약 표에 포함되지 않습니다. #우선순위\n",
        encoding="utf-8",
    )
    p_memo = tmp_path / "memo.md"
    p_memo.write_text(
        "# 주간 회의\n\n절대 출력 금지 본문 텍스트 #회의 #우선순위\n",
        encoding="utf-8",
    )
    p_sql = tmp_path / "query.sql"
    p_sql.write_text("SELECT 1;\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=p_plan)
    try:
        win.toc_panel.set_folder(tmp_path)
        plan_tab = win.current_tab
        QApplication.processEvents()

        # Tag bar visible on Markdown; YAML frontmatter hidden from WYSIWYG body
        assert not plan_tab.tag_bar.isHidden()
        wysiwyg_txt = plan_tab.wysiwyg_editor.toPlainText()
        assert "author:" not in wysiwyg_txt
        assert "tags:" not in wysiwyg_txt
        assert "프로젝트 로드맵" in wysiwyg_txt
        assert plan_tab.tag_bar.chip_labels() == ["#기획", "#우선순위"]

        # Add YAML tags via inline tag_bar input and preserve across WYSIWYG <-> Raw <-> Save
        plan_tab.tag_bar.focus_add_input()
        plan_tab.tag_bar.tag_input.setText("릴리즈, 2026")
        plan_tab.tag_bar._commit_input()
        QApplication.processEvents()
        fm_tags, in_tags = plan_tab.get_tags()
        assert fm_tags == ["기획", "릴리즈", "2026"]
        assert in_tags == ["우선순위"]

        plan_tab.wysiwyg_editor.moveCursor(QTextCursor.End)
        plan_tab.wysiwyg_editor.insertPlainText("\n본문 추가 내용")
        QApplication.processEvents()
        win.set_mode("raw")
        QApplication.processEvents()
        assert "tags: [기획, 릴리즈, 2026]" in plan_tab.raw_editor.toPlainText()
        win.set_mode("wysiwyg")
        QApplication.processEvents()
        assert "author:" not in plan_tab.wysiwyg_editor.toPlainText()
        assert win.save_file() is True

        disk_saved = p_plan.read_text(encoding="utf-8")
        assert "author: 김철수" in disk_saved
        assert "tags: [기획, 릴리즈, 2026]" in disk_saved
        assert "본문 추가 내용" in disk_saved

        # Remove frontmatter tag via API/chip action
        assert plan_tab.remove_frontmatter_tag("릴리즈") is True
        assert plan_tab.get_tags()[0] == ["기획", "2026"]
        assert win.save_file() is True

        # Tag bar hides cleanly on non-Markdown (.sql) files
        win.open_file(p_sql)
        QApplication.processEvents()
        sql_tab = win.current_tab
        assert sql_tab.tag_bar.isHidden()

        # Clicking a tag chip switches sidebar to [태그] and filters matching docs
        win.open_file(p_plan)
        QApplication.processEvents()
        plan_tab.tag_clicked.emit("우선순위")
        QApplication.processEvents()
        assert win.toc_panel.active_tab() == "tags"
        doc_items = [
            win.toc_panel.tag_doc_list.item(i).text()
            for i in range(win.toc_panel.tag_doc_list.count())
        ]
        assert any("plan.md" in item for item in doc_items)
        assert any("memo.md" in item for item in doc_items)

        # TagHashReportDialog outputs tags + # headings + SHA-256 ONLY (no body text)
        overrides, tab_summaries = win._collect_open_markdown_overrides()
        dlg = TagHashReportDialog(
            folder=tmp_path,
            open_tab_summaries=tab_summaries,
            open_overrides=overrides,
            initial_tag="우선순위",
            parent=win,
        )
        QApplication.processEvents()
        report_md = dlg.current_markdown_report()
        assert "이 비밀 본문 문장은" not in report_md
        assert "절대 출력 금지" not in report_md
        assert "plan.md" in report_md and "memo.md" in report_md
        assert "#우선순위" in report_md and "#기획" in report_md
        assert "# 프로젝트 로드맵" in report_md and "# 주간 회의" in report_md

        # Uncheck headings & enable full 64-char SHA-256
        dlg.chk_headings.setChecked(False)
        dlg.chk_full_hash.setChecked(True)
        QApplication.processEvents()
        full_md = dlg.current_markdown_report()
        assert "# 프로젝트 로드맵" not in full_md
        assert "# 제목(해시) 요약" not in full_md

        report_csv = dlg.current_csv_report()
        assert "plan.md" in report_csv
        assert "이 비밀 본문 문장은" not in report_csv

        dlg._on_open_in_tab()
        assert dlg.open_in_tab_markdown is not None
        dlg.close()
    finally:
        _close_cleanly(win)


def test_tag_search_and_multi_file_open_workflows(qapp, tmp_path):
    from PySide6.QtCore import Qt
    from md_editor.dialogs import TagHashReportDialog

    p_plan = tmp_path / "plan.md"
    p_plan.write_text("---\ntags: [기획]\n---\n\n# 로드맵\n\n내용 #우선순위\n", encoding="utf-8")
    p_memo = tmp_path / "memo.md"
    p_memo.write_text("# 주간 회의\n\n메모 #회의 #우선순위\n", encoding="utf-8")
    p_other = tmp_path / "notes.md"
    p_other.write_text("# 기타\n\n아카이브 #보관\n", encoding="utf-8")

    win = _make_window(tmp_path, initial_file=p_other)
    try:
        win.toc_panel.set_folder(tmp_path)
        win._set_toc_visible(True)
        win.toc_panel.set_active_tab("tags")
        win._refresh_sidebar_tags()
        QApplication.processEvents()

        # 1. Partial typed search in sidebar narrows both tag list and document list
        win.toc_panel.tag_search_edit.setText("기")
        QApplication.processEvents()
        tag_labels = [win.toc_panel.tag_list.item(i).text() for i in range(win.toc_panel.tag_list.count())]
        assert any("#기획" in t for t in tag_labels)
        doc_labels = [win.toc_panel.tag_doc_list.item(i).text() for i in range(win.toc_panel.tag_doc_list.count())]
        assert len(doc_labels) == 1 and "plan.md" in doc_labels[0]

        # Multi-tag AND search + empty no-match message + clearing restores all
        win.toc_panel.tag_search_edit.setText("기획, 우선순위")
        QApplication.processEvents()
        assert win.toc_panel.tag_doc_list.count() == 1
        assert "plan.md" in win.toc_panel.tag_doc_list.item(0).text()

        win.toc_panel.tag_search_edit.setText("없는태그")
        QApplication.processEvents()
        assert win.toc_panel.tag_doc_list.count() == 0
        assert not win.toc_panel.tag_empty_label.isHidden()
        assert "일치하는 문서가 없습니다" in win.toc_panel.tag_empty_label.text()

        win.toc_panel.tag_search_edit.clear()
        QApplication.processEvents()
        assert win.toc_panel.tag_doc_list.count() == 3

        # 2. Multi-select matching documents in sidebar and open together via 열기 button
        win.toc_panel.tag_search_edit.setText("우선순위")
        QApplication.processEvents()
        assert win.toc_panel.tag_doc_list.count() == 2
        for i in range(win.toc_panel.tag_doc_list.count()):
            win.toc_panel.tag_doc_list.item(i).setSelected(True)
        QApplication.processEvents()
        assert win.toc_panel.btn_tag_open_selected.isEnabled()
        assert win.toc_panel.btn_tag_open_selected.text() == "열기 (2)"
        opened_count = win.toc_panel.open_selected_tag_docs()
        QApplication.processEvents()
        assert opened_count == 2
        opened_paths = {t.file_path.resolve() for t in win._tabs if t.file_path is not None}
        assert p_plan.resolve() in opened_paths
        assert p_memo.resolve() in opened_paths

        # 3. TagHashReportDialog search, AND/OR switch, checkbox multi-open, double-click & clickable summary links
        overrides, tab_summaries = win._collect_open_markdown_overrides()
        dlg = TagHashReportDialog(
            folder=tmp_path,
            open_tab_summaries=tab_summaries,
            open_overrides=overrides,
            parent=win,
        )
        QApplication.processEvents()
        assert dlg.doc_table.rowCount() == 3

        dlg.tag_search_edit.setText("회")
        QApplication.processEvents()
        assert dlg.doc_table.rowCount() == 1
        assert dlg.doc_table.item(0, 0).text() == "memo.md"

        # AND vs OR
        dlg.tag_search_edit.setText("기획, 회의")
        QApplication.processEvents()
        assert dlg.doc_table.rowCount() == 0

        or_idx = dlg.match_mode_combo.findData("or")
        assert or_idx >= 0
        dlg.match_mode_combo.setCurrentIndex(or_idx)
        QApplication.processEvents()
        assert dlg.doc_table.rowCount() == 2

        # Check both rows and click 선택한 문서 열기
        for row in range(dlg.doc_table.rowCount()):
            dlg.doc_table.item(row, 0).setCheckState(Qt.CheckState.Checked)
        QApplication.processEvents()
        assert dlg.btn_open_selected.isEnabled()
        assert "(2)" in dlg.btn_open_selected.text()
        dlg._on_open_selected_docs()
        assert {Path(p).resolve() for p in dlg.selected_files_to_open} == {
            p_plan.resolve(),
            p_memo.resolve(),
        }

        # Double-clicking a single row selects only that file
        dlg._on_table_row_double_clicked(dlg.doc_table.item(0, 0))
        assert len(dlg.selected_files_to_open) == 1

        # Summary tab export contains clickable file:// links and MainWindow.open_link opens the target file
        dlg._on_open_in_tab()
        assert dlg.open_in_tab_markdown is not None
        assert f"[plan.md]({p_plan.as_uri()})" in dlg.open_in_tab_markdown
        dlg.close()

        win.open_file(p_other)
        QApplication.processEvents()
        assert win.current_file.resolve() == p_other.resolve()
        assert win.open_link(p_memo.as_uri()) is True
        QApplication.processEvents()
        assert win.current_file.resolve() == p_memo.resolve()
    finally:
        _close_cleanly(win)


def test_bat_cmd_files_open_highlight_toc_and_preserve_encoding(qapp, tmp_path):
    from md_editor.icons import file_ext_icon_spec

    bat_path = tmp_path / "run_backup.bat"
    cmd_path = tmp_path / "helper.cmd"
    bat_src = "@echo off\r\n:: 백업 시작\r\nset BACKUP_DIR=C:\\백업\r\n:start\r\necho %BACKUP_DIR%\r\n:done\r\nexit /b 0\r\n"
    bat_path.write_bytes(bat_src.encode("cp949"))
    cmd_path.write_text("@echo off\r\nREM 보조\r\n:sub\r\necho OK\r\n", encoding="utf-8")

    assert file_ext_icon_spec(bat_path)[0] == "file_bat"
    assert file_ext_icon_spec(cmd_path)[0] == "file_bat"

    win = _make_window(tmp_path)
    try:
        assert win.open_file(bat_path)
        QApplication.processEvents()
        tab = win.current_tab
        assert tab.is_non_markdown()
        assert tab.is_code_file()
        assert tab.code_language == "batch"
        assert tab.file_encoding == "cp949"
        assert tab.file_line_ending == "\r\n"
        assert win.btn_mode_raw.isHidden()
        assert win.btn_mode_split.isHidden()
        assert "배치 스크립트 편집" in win.status_mode_label.text()

        # TOC shows :label targets only (not :: comment)
        toc_titles = [win.toc_panel.list_widget.item(i).text() for i in range(win.toc_panel.list_widget.count())]
        assert any(":start" in t for t in toc_titles)
        assert any(":done" in t for t in toc_titles)
        assert not any("::" in t for t in toc_titles)

        # Edit & save preserves CP949 and CRLF
        tab.raw_editor.moveCursor(QTextCursor.MoveOperation.End)
        tab.raw_editor.insertPlainText("echo 완료\n")
        assert win.save_file() is True
        saved_bytes = bat_path.read_bytes()
        assert b"\r\n" in saved_bytes
        decoded = saved_bytes.decode("cp949")
        assert "백업" in decoded and "echo 완료" in decoded

        # Opening .cmd also uses batch highlighting
        assert win.open_file(cmd_path)
        assert win.current_tab.code_language == "batch"
    finally:
        _close_cleanly(win)


def test_json_file_open_highlight_toc_edit_save_and_compare(qapp, tmp_path):
    import json
    from md_editor.compare_tab import _syntax_for_path
    from md_editor.icons import file_ext_icon_spec

    json_path = tmp_path / "data.json"
    initial = {
        "app": "마루 노트",
        "version": 1.11,
        "options": {"theme": "light", "autoSave": True},
    }
    json_path.write_text(json.dumps(initial, ensure_ascii=False, indent=2), encoding="utf-8")

    assert file_ext_icon_spec(json_path)[0] == "file_json"
    assert _syntax_for_path(json_path) == "json"

    win = _make_window(tmp_path)
    try:
        assert win.open_file(json_path)
        QApplication.processEvents()
        tab = win.current_tab
        assert tab.is_non_markdown()
        assert tab.is_code_file()
        assert tab.code_language == "json"
        assert win.btn_mode_raw.isHidden()
        assert win.btn_mode_split.isHidden()
        assert tab.tag_bar.isHidden()
        assert "JSON 편집" in win.status_mode_label.text()

        # TOC lists top-level and nested keys
        toc_titles = [
            win.toc_panel.list_widget.item(i).text()
            for i in range(win.toc_panel.list_widget.count())
        ]
        assert any("app" in t for t in toc_titles)
        assert any("options" in t for t in toc_titles)
        assert any("theme" in t for t in toc_titles)

        # Read mode sets read-only and updates status label
        win.set_mode("read")
        QApplication.processEvents()
        assert tab.raw_editor.isReadOnly()
        assert "JSON 읽기 전용" in win.status_mode_label.text()

        # Edit mode allows modifying and saving valid JSON
        win.set_mode("wysiwyg")
        QApplication.processEvents()
        assert not tab.raw_editor.isReadOnly()
        updated_text = tab.raw_editor.toPlainText().replace('"light"', '"dark"')
        tab.raw_editor.setPlainText(updated_text)
        assert win.save_file() is True
        reloaded = json.loads(json_path.read_text(encoding="utf-8"))
        assert reloaded["options"]["theme"] == "dark"
        assert reloaded["app"] == "마루 노트"
    finally:
        _close_cleanly(win)


def test_pdf_direct_viewer_annotations_pages_save_undo_search_and_session(qapp, tmp_path):
    import pymupdf
    from md_editor.settings_manager import SettingsManager

    pdf_main = tmp_path / "manual.pdf"
    d1 = pymupdf.open()
    p1 = d1.new_page()
    p1.insert_text((72, 72), "Maru Note Direct Edit Target Line", fontsize=14)
    p1.insert_text((72, 110), "SearchTokenUnique", fontsize=12)
    p2 = d1.new_page()
    p2.insert_text((72, 72), "Second Page Text", fontsize=13)
    d1.save(str(pdf_main))
    d1.close()

    pdf_extra = tmp_path / "extra.pdf"
    d2 = pymupdf.open()
    p3 = d2.new_page()
    p3.insert_text((72, 72), "Merged Page Three", fontsize=13)
    d2.save(str(pdf_extra))
    d2.close()

    cfg = tmp_path / "settings.json"
    sm1 = SettingsManager(cfg)
    sm1.set("restore_session", True)
    win = MainWindow(settings=sm1)
    try:
        assert win.open_file(pdf_main)
        QApplication.processEvents()
        pdf_tab = win.current_tab
        assert pdf_tab.is_pdf_tab is True
        assert pdf_tab.page_count() == 2
        assert win.mode_switcher.isHidden()
        assert "PDF 뷰어 · 편집" in win.status_mode_label.text()

        # Zoom & search
        win.set_zoom_percent(120)
        QApplication.processEvents()
        assert abs(pdf_tab._scale - 1.2) < 0.01
        hits = pdf_tab.search_text("SearchTokenUnique")
        assert hits == 1
        assert "1 / 1" in pdf_tab.find_count_label.text()

        # Annotations + Undo/Redo + Delete
        x_hl = pdf_tab.add_highlight_on_page(0, [(70, 56, 260, 80)])
        x_ul = pdf_tab.add_underline_on_page(0, [(70, 56, 260, 80)])
        x_so = pdf_tab.add_strikeout_on_page(0, [(70, 96, 200, 116)])
        x_note = pdf_tab.add_note_on_page(0, 80, 150, "한글 PDF 메모")
        x_ft = pdf_tab.add_freetext_on_page(0, (80, 190, 320, 240), "한글 자유 텍스트 상자")
        assert x_hl and x_ul and x_so and x_note and x_ft
        assert pdf_tab.total_annotation_count() == 5
        assert pdf_tab.is_dirty is True

        # Delete underline annotation, verify undo/redo restores & removes cleanly
        assert pdf_tab.delete_annot_by_xref(0, x_ul) is True
        assert pdf_tab.total_annotation_count() == 4
        pdf_tab.undo()
        assert pdf_tab.total_annotation_count() == 5
        pdf_tab.redo()
        assert pdf_tab.total_annotation_count() == 4

        # Page rotate, move, merge, extract, delete
        assert pdf_tab.rotate_page(1, 90) is True
        assert pdf_tab.move_page(0, 1) is True
        assert pdf_tab.move_page(1, -1) is True
        assert pdf_tab.merge_pdf_file(pdf_extra) == 1
        assert pdf_tab.page_count() == 3

        extracted = tmp_path / "extracted_1_3.pdf"
        assert pdf_tab.extract_pages_to_pdf("1, 3", extracted) == 2
        ext_doc = pymupdf.open(str(extracted))
        assert len(ext_doc) == 2
        assert "Merged Page Three" in ext_doc[1].get_text()
        ext_doc.close()

        assert pdf_tab.delete_page(2) is True
        assert pdf_tab.page_count() == 2

        # Save directly to the open PDF atomically and verify disk persistence
        assert win.save_file() is True
        assert pdf_tab.is_dirty is False

        check_doc = pymupdf.open(str(pdf_main))
        try:
            assert len(check_doc) == 2
            assert check_doc[1].rotation == 90
            reopened_annots = [(a.type[1], a.info.get("content", "")) for a in check_doc[0].annots()]
            types = {t for t, _c in reopened_annots}
            contents = {c for _t, c in reopened_annots if c}
            assert {"Highlight", "StrikeOut", "Text", "FreeText"}.issubset(types)
            assert "한글 PDF 메모" in contents
            assert "한글 자유 텍스트 상자" in contents
        finally:
            check_doc.close()

        win.close()
    finally:
        if win.isVisible():
            win.close()

    # Session restore reopens PdfTab cleanly
    sm2 = SettingsManager(cfg)
    win2 = MainWindow(settings=sm2)
    try:
        QApplication.processEvents()
        assert len(win2._tabs) == 1
        assert win2.current_tab.is_pdf_tab is True
        assert win2.current_tab.file_path.resolve() == pdf_main.resolve()
        assert win2.current_tab.page_count() == 2
    finally:
        _close_cleanly(win2)


def test_compare_original_vs_draft_space_br_selective_apply_and_ssd_storage(qapp, tmp_path):
    from md_editor.doc_importer import read_text_with_meta
    from md_editor.settings_manager import SettingsManager

    doc_path = tmp_path / "draft_review.txt"
    orig_text = (
        "첫째줄입니다\r\n"
        "고정 앵커 A\r\n"
        "고정 앵커 B\r\n"
        "둘째줄원본텍스트 끝\r\n"
        "고정 앵커 C\r\n"
        "고정 앵커 D\r\n"
        "셋째줄 순수텍스트원본\r\n"
        "고정 앵커 E\r\n"
    )
    orig_bytes = orig_text.encode("cp949")
    doc_path.write_bytes(orig_bytes)

    cfg = tmp_path / "settings.json"
    sm1 = SettingsManager(cfg)
    sm1.set("restore_session", True)
    win = MainWindow(settings=sm1, initial_file=doc_path)
    try:
        cmp_tab = win.compare_current_with_disk_original()
        assert cmp_tab is not None
        QApplication.processEvents()

        assert cmp_tab.draft_review_mode is True
        assert cmp_tab.left_read_only is True
        assert cmp_tab.right_read_only is False
        assert cmp_tab.display_title().startswith("[원문·수정본]")
        assert win.status_mode_label.text() == "모드: 원문 ↔ 수정본 (SSD 임시저장)"

        # Edit right draft with 3 separated blocks: space_br_only, mixed, and text_only
        draft_text = (
            "첫째줄 입니다  <br>\n"
            "고정 앵커 A\n"
            "고정 앵커 B\n"
            "둘째줄 수정텍스트  끝\n"
            "고정 앵커 C\n"
            "고정 앵커 D\n"
            "셋째줄 완전히다른문장\n"
            "고정 앵커 E\n"
        )
        cmp_tab.right_editor.setPlainText(draft_text)
        cmp_tab.recompute_diff(jump_to_first=True)
        QApplication.processEvents()

        # Verify TOC classification labels & selective button gating per hunk
        toc_entries, _, _ = cmp_tab.get_toc_and_stats()
        titles = [e.title for e in toc_entries]
        assert len(toc_entries) == 3
        assert "[공백·<br>]" in titles[0]
        assert "[공백·<br>+텍스트]" in titles[1]
        assert "[텍스트 전용]" in titles[2]

        # Hunk 0 (space_br_only): enabled
        cmp_tab.jump_to_diff_index(0)
        assert cmp_tab.btn_apply_space_br.isEnabled() is True

        # Hunk 2 (text_only): strictly disabled & refused
        cmp_tab.jump_to_diff_index(2)
        assert cmp_tab.btn_apply_space_br.isEnabled() is False
        assert cmp_tab.apply_current_space_br_to_original() is False

        # Apply hunk 0 and hunk 1 (<space>/<br> only; text changes excluded)
        cmp_tab.jump_to_diff_index(0)
        assert cmp_tab.apply_current_space_br_to_original() is True
        cmp_tab.jump_to_diff_index(0)  # Former hunk 1 is now hunk 0
        assert cmp_tab.apply_current_space_br_to_original() is True

        staged_left = cmp_tab.left_editor.toPlainText()
        assert "첫째줄 입니다  <br>" in staged_left
        assert "둘째줄원본텍스트  끝" in staged_left
        assert "수정텍스트" not in staged_left
        assert "완전히다른문장" not in staged_left
        assert cmp_tab.left_staged_dirty is True

        # Original disk file must STILL be 100% untouched even after Ctrl+S (SSD flush)
        assert win.save_file() is True
        assert doc_path.read_bytes() == orig_bytes
        assert win.draft_store.has_draft(doc_path) is True
        rec = win.draft_store.load_draft(doc_path)
        assert rec is not None and rec.staged_left_text is not None

        # Undo staged original & re-apply all via apply_all_space_br_to_original
        assert cmp_tab.undo_staged_original() is True
        assert "둘째줄원본텍스트  끝" not in cmp_tab.left_editor.toPlainText()
        assert cmp_tab.apply_all_space_br_to_original() >= 1
        assert "둘째줄원본텍스트  끝" in cmp_tab.left_editor.toPlainText()
        assert "수정텍스트" not in cmp_tab.left_editor.toPlainText()

        win.close()
        assert doc_path.read_bytes() == orig_bytes  # Still untouched on close!
    finally:
        if win.isVisible():
            win.close()

    # Session restore reopens Original-vs-Draft tab with staged <space>/<br> + SSD draft intact
    sm2 = SettingsManager(cfg)
    win2 = MainWindow(settings=sm2)
    try:
        QApplication.processEvents()
        cmp2 = next(
            (t for t in win2._tabs if t.is_compare_tab and getattr(t, "draft_review_mode", False)),
            None,
        )
        assert cmp2 is not None
        assert cmp2.left_staged_dirty is True
        assert "첫째줄 입니다  <br>" in cmp2.left_editor.toPlainText()
        assert "둘째줄원본텍스트  끝" in cmp2.left_editor.toPlainText()
        assert "셋째줄 완전히다른문장" in cmp2.right_editor.toPlainText()
        assert doc_path.read_bytes() == orig_bytes

        # 1) Explicit commit of staged_left writes ONLY <space>/<br> edits preserving CP949 + CRLF,
        # while keeping remaining text edits safely in SSD draft
        assert cmp2.commit_to_original(source="staged_left") is True
        txt1, enc1, eol1 = read_text_with_meta(doc_path)
        assert enc1 == "cp949" and eol1 == "\r\n"
        assert "첫째줄 입니다  <br>" in txt1
        assert "둘째줄원본텍스트  끝" in txt1
        assert "수정텍스트" not in txt1
        assert "셋째줄 완전히다른문장" not in txt1
        assert win2.draft_store.has_draft(doc_path) is True

        # 2) Explicit commit of full draft updates original completely and removes SSD draft
        assert cmp2.commit_to_original(source="draft_right") is True
        txt2, enc2, eol2 = read_text_with_meta(doc_path)
        assert enc2 == "cp949" and eol2 == "\r\n"
        assert "둘째줄 수정텍스트  끝" in txt2
        assert "셋째줄 완전히다른문장" in txt2
        assert win2.draft_store.has_draft(doc_path) is False
        assert cmp2.is_dirty is False

        # 3) Discard draft removes SSD draft & restores disk original
        cmp2.right_editor.setPlainText("임시 폐기될 문구\n")
        assert cmp2.flush_draft_to_storage(quiet=True) is True
        assert win2.draft_store.has_draft(doc_path) is True
        assert cmp2.discard_draft(confirm=False) is True
        assert win2.draft_store.has_draft(doc_path) is False
        assert cmp2.right_editor.toPlainText() == cmp2.left_editor.toPlainText()
    finally:
        _close_cleanly(win2)


def test_tag_sidebar_single_click_reuses_preview_tab_until_pinned(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from md_editor import __publisher__, __version__

    base_md = tmp_path / "base.md"
    base_md.write_text("# 기준 탭\n\n고정되어 있어야 하는 탭입니다.\n", encoding="utf-8")

    doc_names = ["doc_a.md", "doc_b.md", "doc_c.md", "doc_d.md", "doc_e.md", "doc_f.md", "doc_g.md", "doc_h.md"]
    docs = {}
    for name in doc_names:
        p = tmp_path / name
        p.write_text(f"---\ntags: [프로젝트]\n---\n\n# {name}\n\n본문 내용 {name} #프로젝트\n", encoding="utf-8")
        docs[name] = p

    def _find_tag_item(win: MainWindow, filename: str):
        for i in range(win.toc_panel.tag_doc_list.count()):
            it = win.toc_panel.tag_doc_list.item(i)
            if str(it.data(256) or "") and Path(str(it.data(256))).name == filename:
                return it
        raise AssertionError(f"Tag doc item not found: {filename}")

    win = _make_window(tmp_path, initial_file=base_md)
    cfg = tmp_path / "settings.json"
    try:
        win.toc_panel.set_folder(tmp_path)
        win._set_toc_visible(True)
        win.toc_panel.set_active_tab("tags")
        win._refresh_sidebar_tags()
        QApplication.processEvents()

        # 1. Single-click doc_a -> opens 1 preview tab ([미리보기]), does not pollute recent_files
        it_a = _find_tag_item(win, "doc_a.md")
        win.toc_panel.tag_doc_list.setCurrentItem(it_a)
        win.toc_panel.tag_doc_list.itemClicked.emit(it_a)
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_tab.is_preview is True
        assert win.tab_bar.tabText(1) == "[미리보기] doc_a.md"
        assert not win.btn_pin_preview.isHidden()
        assert str(docs["doc_a.md"].resolve()) not in win.settings.get_recent_files()

        # 2. Single-click doc_b -> reuses the SAME preview tab (still 2 tabs!)
        it_b = _find_tag_item(win, "doc_b.md")
        win.toc_panel.tag_doc_list.setCurrentItem(it_b)
        win.toc_panel.tag_doc_list.itemClicked.emit(it_b)
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_tab.file_path == docs["doc_b.md"].resolve()
        assert win.current_tab.is_preview is True
        assert win.tab_bar.tabText(1) == "[미리보기] doc_b.md"
        assert not win.btn_pin_preview.isHidden()

        # 3. Clicking '열기' button pins the preview tab permanently & records recent file
        win.toc_panel.btn_tag_open_selected.click()
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_tab.is_preview is False
        assert win.tab_bar.tabText(1) == "doc_b.md"
        assert win.btn_pin_preview.isHidden()
        assert str(docs["doc_b.md"].resolve()) in win.settings.get_recent_files()

        # 4. Single-click doc_c now creates a fresh reusable preview tab (pinned doc_b stays intact)
        it_c = _find_tag_item(win, "doc_c.md")
        win.toc_panel.tag_doc_list.itemClicked.emit(it_c)
        QApplication.processEvents()
        assert len(win._tabs) == 3
        assert win._tabs[1].file_path == docs["doc_b.md"].resolve()
        assert win._tabs[1].is_preview is False
        assert win.current_tab.file_path == docs["doc_c.md"].resolve()
        assert win.current_tab.is_preview is True

        # 5. Header '탭에 고정' button pins preview tab
        win.btn_pin_preview.click()
        QApplication.processEvents()
        assert win.current_tab.is_preview is False
        assert win.btn_pin_preview.isHidden()
        assert win.tab_bar.tabText(2) == "doc_c.md"

        # 6. Double-clicking the preview tab in the bottom tab bar pins it
        win.toc_panel.tag_doc_list.itemClicked.emit(_find_tag_item(win, "doc_a.md"))
        QApplication.processEvents()
        assert len(win._tabs) == 4 and win.current_tab.is_preview is True
        win.tab_bar.tabBarDoubleClicked.emit(3)
        QApplication.processEvents()
        assert win.current_tab.is_preview is False
        assert win.tab_bar.tabText(3) == "doc_a.md"

        # 7. Editing a preview tab auto-pins it cleanly
        win.toc_panel.tag_doc_list.itemClicked.emit(_find_tag_item(win, "doc_d.md"))
        QApplication.processEvents()
        assert len(win._tabs) == 5 and win.current_tab.is_preview is True
        win.current_tab.set_dirty(True)
        QApplication.processEvents()
        assert win.current_tab.is_preview is False
        assert win.btn_pin_preview.isHidden()
        assert "[미리보기]" not in win.tab_bar.tabText(4)

        # 8. Multi-select doc_e + doc_f -> click '열기' opens both as fixed tabs
        win.toc_panel.tag_doc_list.clearSelection()
        _find_tag_item(win, "doc_e.md").setSelected(True)
        _find_tag_item(win, "doc_f.md").setSelected(True)
        QApplication.processEvents()
        assert win.toc_panel.btn_tag_open_selected.text() == "열기 (2)"
        win.toc_panel.btn_tag_open_selected.click()
        QApplication.processEvents()
        assert len(win._tabs) == 7
        assert all(not t.is_preview for t in win._tabs)

        # 9. Double-clicking an item in tag_doc_list directly pins it without needing '열기'
        win.toc_panel.tag_doc_list.itemDoubleClicked.emit(_find_tag_item(win, "doc_g.md"))
        QApplication.processEvents()
        assert len(win._tabs) == 8
        assert win.current_tab.file_path == docs["doc_g.md"].resolve()
        assert win.current_tab.is_preview is False

        # 10. Leave one clean preview tab (doc_h.md) open for session save/restore & check About ARA Soft
        win.toc_panel.tag_doc_list.itemClicked.emit(_find_tag_item(win, "doc_h.md"))
        QApplication.processEvents()
        assert len(win._tabs) == 9
        assert win.current_tab.file_path == docs["doc_h.md"].resolve()
        assert win.current_tab.is_preview is True

        captured_about = []
        monkeypatch.setattr(QMessageBox, "about", lambda parent, title, text: captured_about.append((title, text)))
        win.show_about_dialog()
        assert captured_about
        assert __publisher__ == "ARA Soft"
        assert "ARA Soft" in captured_about[0][1]
        assert f"v{__version__}" in captured_about[0][1]
        assert "tags" not in captured_about[0][0].lower()

        if win.isVisible():
            win.close()
    finally:
        if win.isVisible():
            _close_cleanly(win)

    # 11. Session restore keeps doc_h as preview and all pinned tabs as fixed
    win2 = MainWindow(settings=SettingsManager(cfg))
    try:
        QApplication.processEvents()
        by_name = {t.file_path.name: t for t in win2._tabs if t.file_path is not None}
        assert by_name["doc_h.md"].is_preview is True
        assert by_name["doc_b.md"].is_preview is False
        assert by_name["doc_c.md"].is_preview is False
        assert by_name["doc_g.md"].is_preview is False
        assert not win2.btn_pin_preview.isHidden()
    finally:
        _close_cleanly(win2)


def test_msix_store_mode_disables_self_updater_and_shows_licenses(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QDialog, QMessageBox, QPlainTextEdit

    from md_editor import __license__, __store_url__
    from md_editor.dialogs import SettingsDialog
    from md_editor.updater import is_msix_package

    # 1. MSIX Store mode via MARU_NOTE_STORE_MODE=1
    monkeypatch.setenv("MARU_NOTE_STORE_MODE", "1")
    assert is_msix_package() is True

    store_dir = tmp_path / "store_cfg"
    store_dir.mkdir(parents=True, exist_ok=True)
    win = _make_window(store_dir)
    try:
        assert win.check_updates_action.text() == "Microsoft Store에서 업데이트 확인"

        win._start_silent_update_check()
        assert win._startup_update_worker is None

        opened_urls: list[str] = []
        monkeypatch.setattr(
            QDesktopServices,
            "openUrl",
            lambda url: opened_urls.append(url.toString()) or True,
        )

        def _fail_update_dialog(*_args, **_kwargs):
            raise AssertionError("UpdateDialog must not be instantiated in MSIX Store mode")

        monkeypatch.setattr("md_editor.app.UpdateDialog", _fail_update_dialog)
        win.check_for_updates()
        assert opened_urls == [__store_url__]

        dlg = SettingsDialog(win.settings.as_dict(), parent=win)
        try:
            assert dlg.check_updates_check.isHidden() is True
        finally:
            dlg.close()

        captured_lic: list[tuple[str, str]] = []
        with monkeypatch.context() as mp:
            def _fake_exec(self_dlg):
                editor = self_dlg.findChild(QPlainTextEdit)
                captured_lic.append(
                    (self_dlg.objectName(), editor.toPlainText() if editor is not None else "")
                )
                return int(QDialog.DialogCode.Accepted)

            mp.setattr(QDialog, "exec", _fake_exec)
            win.show_licenses_dialog()

        assert len(captured_lic) == 1
        assert captured_lic[0][0] == "LicensesDialog"
        assert "GNU AFFERO GENERAL PUBLIC LICENSE" in captured_lic[0][1]
        assert "PySide6-Essentials" in captured_lic[0][1]

        captured_about: list[tuple[str, str]] = []
        monkeypatch.setattr(
            QMessageBox,
            "about",
            lambda parent, title, html: captured_about.append((title, html)),
        )
        win.show_about_dialog()
        assert len(captured_about) == 1
        assert __license__ in captured_about[0][1]
        assert "PRIVACY.md" in captured_about[0][1]
    finally:
        _close_cleanly(win)

    # 2. Unpackaged desktop installer mode via MARU_NOTE_STORE_MODE=0
    monkeypatch.setenv("MARU_NOTE_STORE_MODE", "0")
    assert is_msix_package() is False

    desk_dir = tmp_path / "desk_cfg"
    desk_dir.mkdir(parents=True, exist_ok=True)
    win2 = _make_window(desk_dir)
    try:
        assert win2.check_updates_action.text() == "업데이트 확인..."
        dlg2 = SettingsDialog(win2.settings.as_dict(), parent=win2)
        try:
            assert dlg2.check_updates_check.isHidden() is False
        finally:
            dlg2.close()
    finally:
        _close_cleanly(win2)


def test_pdf_advanced_editing_move_resize_font_match_replace_and_image_stamp(qapp, tmp_path):
    import pymupdf
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter

    from md_editor.pdf_fonts import PdfTextStyle, annot_visual_rect
    from md_editor.settings_manager import SettingsManager

    # Build invoice-style PDF with shaded header, border lines, colored heading, and body cell
    pdf_path = tmp_path / "invoice.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.draw_rect(pymupdf.Rect(40, 120, 555, 220), color=(0.6, 0.6, 0.6), width=1.0)
    page.draw_rect(pymupdf.Rect(40, 120, 555, 150), fill=(0.93, 0.93, 0.93), color=(0.6, 0.6, 0.6), width=1.0)
    page.insert_text((50, 82), "INVOICE #1001", fontsize=18, fontname="hebo", color=(0.11, 0.30, 0.85))
    page.insert_text((50, 140), "Item Description", fontsize=11, fontname="hebo", color=(0.1, 0.1, 0.1))
    page.insert_text((50, 180), "OLD VALUE", fontsize=12, fontname="helv", color=(0.07, 0.09, 0.15))
    doc.save(str(pdf_path))
    doc.close()

    # Build transparent red circular stamp PNG
    stamp_png = tmp_path / "stamp.png"
    img = QImage(80, 80, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    qp = QPainter(img)
    qp.setBrush(QColor(220, 38, 38, 235))
    qp.drawEllipse(12, 12, 56, 56)
    qp.end()
    img.save(str(stamp_png), "PNG")

    def _ink_count(pg, rect_tuple):
        pix = pg.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
        x0, y0, x1, y1 = [int(v) for v in rect_tuple]
        return sum(
            1
            for y in range(max(0, y0), min(pix.height, y1))
            for x in range(max(0, x0), min(pix.width, x1))
            if pix.pixel(x, y) != (255, 255, 255)
        )

    cfg = tmp_path / "settings.json"
    win = MainWindow(settings=SettingsManager(cfg))
    try:
        assert win.open_file(pdf_path)
        QApplication.processEvents()
        pdf_tab = win.current_tab
        assert pdf_tab.is_pdf_tab is True

        # Verify all 10 toolbar tools exist
        assert set(pdf_tab._tool_buttons.keys()) == {
            "select",
            "highlight",
            "underline",
            "strikeout",
            "note",
            "freetext",
            "text_replace",
            "eyedropper",
            "image_stamp",
            "delete",
        }

        # 1. Font eyedropper samples heading style
        picked = pdf_tab.pick_style_at(0, 90, 76)
        assert picked is not None
        assert abs(picked.fontsize - 18.0) < 0.2
        assert picked.bold is True
        assert picked.bg_mode == "transparent"

        # 2. Add auto-matched transparent FreeText box + verify move, resize, nudge, delete + undo
        old_box = (80.0, 260.0, 240.0, 300.0)
        x_ft = pdf_tab.add_freetext_on_page(0, old_box, "MATCHED FONT 한글", style=picked)
        assert x_ft > 0
        assert _ink_count(pdf_tab._get_page(0), old_box) > 100

        # Move box to (260, 340)
        moved_box = (260.0, 340.0, 420.0, 380.0)
        assert pdf_tab.move_or_resize_annot(0, x_ft, moved_box) is True
        assert _ink_count(pdf_tab._get_page(0), old_box) == 0
        assert _ink_count(pdf_tab._get_page(0), moved_box) > 100

        # Resize box wider & taller (triggers clean /AP/N rebuild)
        resized_box = (260.0, 340.0, 480.0, 420.0)
        assert pdf_tab.move_or_resize_annot(0, x_ft, resized_box) is True
        p0 = pdf_tab._get_page(0)
        ft_annot = next(a for a in p0.annots() if int(a.xref) == x_ft)
        vr = annot_visual_rect(p0, ft_annot)
        assert abs(vr.width - 220.0) < 1.5 and abs(vr.height - 80.0) < 1.5
        restored_meta = PdfTextStyle.from_subject(ft_annot.info.get("subject", ""))
        assert restored_meta is not None and restored_meta.bold is True and restored_meta.bg_mode == "transparent"

        # Nudge selected annotation by arrow-key delta
        assert pdf_tab.nudge_selected_annot(10.0, -5.0) is True
        p0 = pdf_tab._get_page(0)
        ft_annot = next(a for a in p0.annots() if int(a.xref) == x_ft)
        vr2 = annot_visual_rect(p0, ft_annot)
        assert abs(vr2.x0 - 270.0) < 1.5 and abs(vr2.y0 - 335.0) < 1.5

        # Delete selected annotation and undo
        assert pdf_tab.delete_selected_annot() is True
        assert pdf_tab.total_annotation_count() == 0
        pdf_tab.undo()
        assert pdf_tab.total_annotation_count() == 1

        # 3. Direct existing PDF text edit (Redact & Replace) preserving table border drawings
        before_drawings = len(pdf_tab._get_page(0).get_drawings())
        target_hits = pdf_tab._get_page(0).search_for("OLD VALUE")
        assert target_hits
        tr = target_hits[0]
        rep_style = PdfTextStyle(
            raw_pdf_font="Helvetica",
            font_family="Helvetica",
            fontsize=12.0,
            text_color_hex="#111827",
            bg_mode="transparent",
            border=False,
        )
        x_rep = pdf_tab.replace_pdf_text_in_rect(
            0, (tr.x0, tr.y0, tr.x1, tr.y1), "NEW VALUE 2026", rep_style, redact_original=True
        )
        assert x_rep > 0
        p0 = pdf_tab._get_page(0)
        assert "OLD VALUE" not in p0.get_text("text")
        assert "NEW VALUE 2026" in p0.get_text("text")
        assert len(p0.get_drawings()) >= before_drawings

        # Undo restores OLD VALUE cleanly, Redo re-applies replacement
        pdf_tab.undo()
        assert "OLD VALUE" in pdf_tab._get_page(0).get_text("text")
        pdf_tab.redo()
        assert "OLD VALUE" not in pdf_tab._get_page(0).get_text("text")
        assert "NEW VALUE 2026" in pdf_tab._get_page(0).get_text("text")

        # 4. Transparent image/stamp insertion, move, and resize
        s_rect = (420.0, 260.0, 490.0, 330.0)
        x_st = pdf_tab.add_image_stamp_on_page(0, s_rect, stamp_png)
        assert x_st > 0
        p0 = pdf_tab._get_page(0)
        st_annot = next(a for a in p0.annots() if int(a.xref) == x_st)
        svr = annot_visual_rect(p0, st_annot)
        assert abs(svr.width - 70.0) < 1.0 and abs(svr.height - 70.0) < 1.0
        pix = p0.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
        assert pix.pixel(422, 262) == (255, 255, 255)
        cr, cg, cb = pix.pixel(455, 295)[:3]
        assert cr > 180 and cg < 80 and cb < 80

        s_moved = (360.0, 480.0, 450.0, 570.0)
        assert pdf_tab.move_or_resize_annot(0, x_st, s_moved) is True
        pix2 = pdf_tab._get_page(0).get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
        assert _ink_count(pdf_tab._get_page(0), s_rect) == 0
        cr2, cg2, cb2 = pix2.pixel(405, 525)[:3]
        assert cr2 > 180 and cg2 < 80 and cb2 < 80

        # 5. Atomic save & reopen verifies full persistence
        assert win.save_file() is True
        assert pdf_tab.is_dirty is False

        reopened = pymupdf.open(str(pdf_path))
        try:
            rp = reopened[0]
            assert "OLD VALUE" not in rp.get_text("text")
            assert "NEW VALUE 2026" in rp.get_text("text")
            annots = list(rp.annots())
            types = {a.type[1] for a in annots}
            assert {"FreeText", "Stamp"}.issubset(types)
            assert len(annots) == 3
        finally:
            reopened.close()
    finally:
        _close_cleanly(win)


def test_pdf_page_widget_mouse_drag_move_hover_double_click_and_widget_redact(qapp, tmp_path):
    import pymupdf
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter

    from md_editor.pdf_fonts import PdfTextStyle, annot_visual_rect
    from md_editor.settings_manager import SettingsManager

    # Create a PDF containing plain text and an AcroForm text widget
    pdf_path = tmp_path / "drag_widget.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "Suntsu Electronics, Inc.", fontsize=11)
    widget = pymupdf.Widget()
    widget.field_name = "ship_from_addr"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.rect = pymupdf.Rect(72, 260, 290, 300)
    widget.field_value = "OLD WIDGET 10393"
    widget.text_fontsize = 11
    page.add_widget(widget)
    doc.save(str(pdf_path))
    doc.close()

    stamp_png = tmp_path / "stamp_drag.png"
    img = QImage(48, 48, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    qp = QPainter(img)
    qp.setBrush(QColor(37, 99, 235, 220))
    qp.drawEllipse(6, 6, 36, 36)
    qp.end()
    img.save(str(stamp_png), "PNG")

    def _ink_count(pg, rect_tuple):
        pix = pg.get_pixmap(matrix=pymupdf.Matrix(1, 1), alpha=False)
        x0, y0, x1, y1 = [int(v) for v in rect_tuple]
        return sum(
            1
            for y in range(max(0, y0), min(pix.height, y1))
            for x in range(max(0, x0), min(pix.width, x1))
            if pix.pixel(x, y) != (255, 255, 255)
        )

    def _send_mouse(widget_obj, ev_type, pos_pt, scale, button, buttons):
        qp_pos = QPointF(pos_pt[0] * scale, pos_pt[1] * scale)
        ev = QMouseEvent(ev_type, qp_pos, qp_pos, button, buttons, Qt.KeyboardModifier.NoModifier)
        if ev_type == QMouseEvent.Type.MouseMove:
            widget_obj.mouseMoveEvent(ev)
        elif ev_type == QMouseEvent.Type.MouseButtonPress:
            widget_obj.mousePressEvent(ev)
        elif ev_type == QMouseEvent.Type.MouseButtonRelease:
            widget_obj.mouseReleaseEvent(ev)
        elif ev_type == QMouseEvent.Type.MouseButtonDblClick:
            widget_obj.mouseDoubleClickEvent(ev)

    cfg = tmp_path / "settings.json"
    win = MainWindow(settings=SettingsManager(cfg))
    try:
        assert win.open_file(pdf_path)
        QApplication.processEvents()
        pdf_tab = win.current_tab
        pw = pdf_tab._page_widgets[0]
        s = pw._scale

        style = PdfTextStyle(
            font_family="DejaVu Sans",
            fontsize=11.0,
            text_color_hex="#111827",
            bg_mode="transparent",
            border=False,
        )
        orig_rect = (72.0, 150.0, 260.0, 186.0)
        x_ft = pdf_tab.add_freetext_on_page(0, orig_rect, "101-2503 60 YEOLLIJI-RO\nGYEONGGI-DO 10890", style=style)
        assert x_ft > 0
        # Also add an Image Stamp to confirm coexistence
        x_st = pdf_tab.add_image_stamp_on_page(0, (360.0, 140.0, 410.0, 190.0), stamp_png)
        assert x_st > 0
        QApplication.processEvents()

        # Re-select FreeText and hover inside interior (away from 8 handles)
        pdf_tab._set_selected_annot(0, x_ft)
        p0 = pdf_tab._get_page(0)
        ft_a = next(a for a in p0.annots() if int(a.xref) == x_ft)
        r0 = annot_visual_rect(p0, ft_a)
        interior = (r0.x0 + r0.width * 0.65, r0.y0 + r0.height * 0.5)

        _send_mouse(pw, QMouseEvent.Type.MouseMove, interior, s, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
        assert pw.cursor().shape() == Qt.CursorShape.SizeAllCursor
        assert "텍스트 상자" in pw.toolTip()

        # Real mouse drag-move by (+60, +55) pt (clears r0 height so rects do not overlap)
        target = (interior[0] + 60.0, interior[1] + 55.0)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonPress, interior, s, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        assert pw._interaction_mode == "move_annot"
        _send_mouse(pw, QMouseEvent.Type.MouseMove, target, s, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonRelease, target, s, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        QApplication.processEvents()

        p0 = pdf_tab._get_page(0)
        ft_a = next(a for a in p0.annots() if int(a.xref) == x_ft)
        r1 = annot_visual_rect(p0, ft_a)
        assert abs((r1.x0 - r0.x0) - 60.0) < 2.0
        assert abs((r1.y0 - r0.y0) - 55.0) < 2.0
        assert _ink_count(p0, (r0.x0, r0.y0, r0.x1, r0.y1)) == 0
        assert _ink_count(p0, (r1.x0, r1.y0, r1.x1, r1.y1)) > 50

        # Real mouse drag-resize on SE handle
        se_pt = (r1.x1, r1.y1)
        se_target = (r1.x1 + 30.0, r1.y1 + 20.0)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonPress, se_pt, s, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        assert pw._interaction_mode == "resize_annot"
        _send_mouse(pw, QMouseEvent.Type.MouseMove, se_target, s, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonRelease, se_target, s, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        QApplication.processEvents()

        p0 = pdf_tab._get_page(0)
        ft_a = next(a for a in p0.annots() if int(a.xref) == x_ft)
        r2 = annot_visual_rect(p0, ft_a)
        assert abs(r2.x0 - r1.x0) < 1.5 and abs(r2.y0 - r1.y0) < 1.5
        assert abs((r2.width - r1.width) - 30.0) < 2.0
        assert abs((r2.height - r1.height) - 20.0) < 2.0

        # Real mouse double-click emits annot_edit_requested(0, x_ft)
        # Temporarily disconnect the modal dialog slot so headless pytest verifies the signal without blocking
        dbl_hits: list[tuple[int, int]] = []
        pw.annot_edit_requested.disconnect(pdf_tab._on_annot_edit_requested)
        pw.annot_edit_requested.connect(lambda pi, xr: dbl_hits.append((pi, xr)))
        try:
            interior2 = (r2.x0 + r2.width * 0.65, r2.y0 + r2.height * 0.5)
            _send_mouse(pw, QMouseEvent.Type.MouseButtonDblClick, interior2, s, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
            assert dbl_hits == [(0, x_ft)]
        finally:
            pw.annot_edit_requested.connect(pdf_tab._on_annot_edit_requested)

        # Click empty area clears selection; clicking back inside FreeText re-selects & drags cleanly
        empty_pt = (500.0, 500.0)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonPress, empty_pt, s, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonRelease, empty_pt, s, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        assert pdf_tab._selected_annot is None

        _send_mouse(pw, QMouseEvent.Type.MouseButtonPress, interior2, s, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        assert pdf_tab._selected_annot == (0, x_ft)
        assert pw._interaction_mode == "move_annot"
        re_target = (interior2[0] - 25.0, interior2[1] + 15.0)
        _send_mouse(pw, QMouseEvent.Type.MouseMove, re_target, s, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        _send_mouse(pw, QMouseEvent.Type.MouseButtonRelease, re_target, s, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        QApplication.processEvents()

        p0 = pdf_tab._get_page(0)
        ft_a = next(a for a in p0.annots() if int(a.xref) == x_ft)
        r3 = annot_visual_rect(p0, ft_a)
        assert abs((r3.x0 - r2.x0) - (-25.0)) < 2.0
        assert abs((r3.y0 - r2.y0) - 15.0) < 2.0

        # Replacing text over an AcroForm text widget deletes the overlapping widget cleanly
        assert list(pdf_tab._get_page(0).widgets() or [])
        assert "OLD WIDGET 10393" in pdf_tab._get_page(0).get_text("text")
        x_rep = pdf_tab.replace_pdf_text_in_rect(
            0, (72.0, 260.0, 290.0, 300.0), "NEW REPLACED 10890", style, redact_original=True
        )
        assert x_rep > 0
        p_after = pdf_tab._get_page(0)
        assert len(list(p_after.widgets() or [])) == 0
        after_txt = p_after.get_text("text")
        assert "OLD WIDGET 10393" not in after_txt
        assert "NEW REPLACED 10890" in after_txt

        # Verify _PdfFreeTextDialog.values() preserves redact flag after dialog closes (exec()/accept())
        from md_editor.pdf_tab import _PdfFreeTextDialog

        dlg_on = _PdfFreeTextDialog(initial_text="Check On", show_redact_option=True, parent=win)
        dlg_on.show()
        dlg_on.accept()
        assert dlg_on.values()[2] is True

        dlg_unchecked = _PdfFreeTextDialog(initial_text="Check Off", show_redact_option=True, parent=win)
        dlg_unchecked.show()
        dlg_unchecked.chk_redact.setChecked(False)
        dlg_unchecked.accept()
        assert dlg_unchecked.values()[2] is False

        dlg_hidden = _PdfFreeTextDialog(initial_text="Hidden", show_redact_option=False, parent=win)
        dlg_hidden.show()
        dlg_hidden.accept()
        assert dlg_hidden.values()[2] is False

        # End-to-end _on_text_replace_requested verifies original PDF text is actually erased, not overlaid
        orig_exec = _PdfFreeTextDialog.exec
        try:
            def _accept_with_replacement(self_dlg):
                self_dlg.text_edit.setPlainText("REPLACED VIA DIALOG")
                self_dlg.accept()
                return int(self_dlg.DialogCode.Accepted)

            _PdfFreeTextDialog.exec = _accept_with_replacement
            hits = pdf_tab._get_page(0).search_for("Suntsu Electronics, Inc.")
            assert hits
            hr = hits[0]
            pdf_tab._on_text_replace_requested(0, hr.x0, hr.y0, hr.x1, hr.y1)
        finally:
            _PdfFreeTextDialog.exec = orig_exec

        end_txt = pdf_tab._get_page(0).get_text("text")
        assert "Suntsu Electronics, Inc." not in end_txt
        assert "REPLACED VIA DIALOG" in end_txt
    finally:
        _close_cleanly(win)


def test_folder_explorer_single_click_preview_open_btn_and_pdf_swap(qapp, tmp_path):
    import pymupdf

    base_md = tmp_path / "base.md"
    a_md = tmp_path / "a.md"
    b_md = tmp_path / "b.md"
    c_json = tmp_path / "c.json"
    d_md = tmp_path / "d.md"
    e_md = tmp_path / "e.md"
    sample_pdf = tmp_path / "sample.pdf"

    base_md.write_text("# 기준 탭\n", encoding="utf-8")
    a_md.write_text("# 문서 A\n", encoding="utf-8")
    b_md.write_text("# 문서 B\n", encoding="utf-8")
    c_json.write_text('{"name": "maru"}\n', encoding="utf-8")
    d_md.write_text("# 문서 D\n", encoding="utf-8")
    e_md.write_text("# 문서 E\n", encoding="utf-8")

    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page(width=400, height=300)
    page.insert_text((40, 60), "Preview PDF test")
    pdf_doc.save(str(sample_pdf))
    pdf_doc.close()

    def _find(lw, name: str):
        for i in range(lw.count()):
            it = lw.item(i)
            if it.text() == name:
                return it
        raise AssertionError(f"Item not found: {name}")

    win = _make_window(tmp_path, initial_file=base_md)
    try:
        win.toc_panel.set_folder(tmp_path)
        win._set_toc_visible(True)
        win.toc_panel.set_active_tab("folder")
        QApplication.processEvents()

        fl = win.toc_panel.folder_list

        # 1. Single-click a.md -> reusable preview tab ([미리보기]), not in recent_files
        it_a = _find(fl, "a.md")
        fl.setCurrentItem(it_a)
        fl.itemClicked.emit(it_a)
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_tab.is_preview is True
        assert win.tab_bar.tabText(1) == "[미리보기] a.md"
        assert not win.btn_pin_preview.isHidden()
        assert win.toc_panel.btn_folder_open_selected.isEnabled()
        assert str(a_md.resolve()) not in win.settings.get_recent_files()

        # 2. Single-click b.md -> reuses same preview tab (still 2 tabs!)
        it_b = _find(fl, "b.md")
        fl.setCurrentItem(it_b)
        fl.itemClicked.emit(it_b)
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_tab.file_path == b_md.resolve()
        assert win.current_tab.is_preview is True
        assert win.tab_bar.tabText(1) == "[미리보기] b.md"

        # 3. Click '열기' button -> pins b.md & adds to recent_files
        win.toc_panel.btn_folder_open_selected.click()
        QApplication.processEvents()
        assert len(win._tabs) == 2
        assert win.current_tab.is_preview is False
        assert win.tab_bar.tabText(1) == "b.md"
        assert win.btn_pin_preview.isHidden()
        assert str(b_md.resolve()) in win.settings.get_recent_files()

        # 4. Single-click sample.pdf -> new PdfTab preview tab
        it_pdf = _find(fl, "sample.pdf")
        fl.setCurrentItem(it_pdf)
        fl.itemClicked.emit(it_pdf)
        QApplication.processEvents()
        assert len(win._tabs) == 3
        assert getattr(win.current_tab, "is_pdf_tab", False) is True
        assert win.current_tab.is_preview is True
        assert win.tab_bar.tabText(2) == "[미리보기] sample.pdf"
        assert not win.btn_pin_preview.isHidden()
        assert win.tabs_stack.currentWidget() is win.current_tab

        # 5. Single-click c.json -> replaces preview PdfTab with preview DocumentTab (still 3 tabs!)
        it_json = _find(fl, "c.json")
        fl.setCurrentItem(it_json)
        fl.itemClicked.emit(it_json)
        QApplication.processEvents()
        assert len(win._tabs) == 3
        assert getattr(win.current_tab, "is_pdf_tab", False) is False
        assert win.current_tab.file_path == c_json.resolve()
        assert win.current_tab.is_preview is True
        assert win.tab_bar.tabText(2) == "[미리보기] c.json"
        assert win.tabs_stack.currentWidget() is win.current_tab

        # 6. Double-click c.json -> pins it
        fl.itemDoubleClicked.emit(_find(fl, "c.json"))
        QApplication.processEvents()
        assert win.current_tab.is_preview is False
        assert win.tab_bar.tabText(2) == "c.json"

        # 7. Single-click sample.pdf -> 4 tabs preview PdfTab -> double-click pins it
        fl.itemClicked.emit(_find(fl, "sample.pdf"))
        QApplication.processEvents()
        assert len(win._tabs) == 4
        assert getattr(win.current_tab, "is_pdf_tab", False) is True
        assert win.current_tab.is_preview is True
        fl.itemDoubleClicked.emit(_find(fl, "sample.pdf"))
        QApplication.processEvents()
        assert win.current_tab.is_preview is False
        assert win.tab_bar.tabText(3) == "sample.pdf"

        # 8. Multi-select d.md + e.md -> '열기 (2)' opens both pinned
        fl.clearSelection()
        _find(fl, "d.md").setSelected(True)
        _find(fl, "e.md").setSelected(True)
        QApplication.processEvents()
        assert win.toc_panel.btn_folder_open_selected.text() == "열기 (2)"
        win.toc_panel.btn_folder_open_selected.click()
        QApplication.processEvents()
        assert len(win._tabs) == 6
        assert all(not getattr(t, "is_preview", False) for t in win._tabs)

        # 9. Favorites file single-click previews, double-click pins
        win.toc_panel.toggle_item_favorite(str(a_md))
        QApplication.processEvents()
        fav_item = _find(win.toc_panel.favorites_list, "a.md")
        win.toc_panel.favorites_list.itemClicked.emit(fav_item)
        QApplication.processEvents()
        assert len(win._tabs) == 7
        assert win.current_tab.file_path == a_md.resolve()
        assert win.current_tab.is_preview is True
        win.toc_panel.favorites_list.itemDoubleClicked.emit(fav_item)
        QApplication.processEvents()
        assert win.current_tab.is_preview is False
    finally:
        _close_cleanly(win)


def test_save_dialogs_default_to_left_folder_explorer(qapp, tmp_path, monkeypatch):
    import pymupdf
    from PySide6.QtWidgets import QFileDialog

    dir_a = tmp_path / "dir_a"
    dir_b = tmp_path / "dir_b"
    dir_a.mkdir()
    dir_b.mkdir()

    note_md = dir_a / "note.md"
    note_md.write_text("# 노트\n본문\n", encoding="utf-8")
    pdf_path = dir_a / "doc.pdf"
    pdf_doc = pymupdf.open()
    pdf_doc.new_page(width=400, height=300)
    pdf_doc.save(str(pdf_path))
    pdf_doc.close()

    captured: list[str] = []

    def _fake_save_dialog(*args, **kwargs):
        captured.append(str(args[2]) if len(args) > 2 else "")
        return ("", "")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", _fake_save_dialog)

    win = _make_window(tmp_path)
    try:
        win.toc_panel.set_folder(dir_b)
        win._set_toc_visible(True)
        win.toc_panel.set_active_tab("folder")
        QApplication.processEvents()

        # 1. Unsaved new document save_file() -> defaults to dir_b
        win.new_document()
        QApplication.processEvents()
        captured.clear()
        win.save_file()
        assert len(captured) == 1
        assert Path(captured[0]).parent.resolve() == dir_b.resolve()

        # 2. Opened dir_a/note.md save_file_as() -> defaults to dir_b/note.md
        win.open_file(note_md)
        QApplication.processEvents()
        captured.clear()
        win.save_file_as()
        assert len(captured) == 1
        assert Path(captured[0]).resolve() == (dir_b / "note.md").resolve()

        # 3. export_to_html() -> defaults to dir_b/note.html
        captured.clear()
        win.export_to_html()
        assert len(captured) == 1
        assert Path(captured[0]).resolve() == (dir_b / "note.html").resolve()

        # 4. Opened dir_a/doc.pdf save_pdf_as() -> defaults to dir_b/doc.pdf
        win.open_file(pdf_path)
        QApplication.processEvents()
        captured.clear()
        win.save_file_as()
        assert len(captured) == 1
        assert Path(captured[0]).resolve() == (dir_b / "doc.pdf").resolve()

        # 5. Actual save into dir_b immediately appears in left folder_list
        saved_target = dir_b / "saved_here.md"
        win.new_document()
        win.current_tab.raw_editor.setPlainText("# 저장 테스트\n")
        assert win._write_tab_to_path(win.current_tab, saved_target)
        QApplication.processEvents()
        names = [win.toc_panel.folder_list.item(i).text() for i in range(win.toc_panel.folder_list.count())]
        assert "saved_here.md" in names

        # 6. In '내 컴퓨터' view (no active folder), save_file_as falls back to note_md's own path
        win.open_file(note_md)
        win.toc_panel.show_computer_view()
        QApplication.processEvents()
        captured.clear()
        win.save_file_as()
        assert len(captured) == 1
        assert Path(captured[0]).resolve() == note_md.resolve()
    finally:
        _close_cleanly(win)


def test_open_pptx_and_tsv_preview_pin_and_clean_save_as_title(qapp, tmp_path, monkeypatch):
    import zipfile
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setenv("MARU_NOTE_DISABLE_OFFICE_PDF", "1")
    src_dir = tmp_path / "src"
    save_dir = tmp_path / "save"
    src_dir.mkdir()
    save_dir.mkdir()

    pptx_path = src_dir / "roadmap.pptx"
    with zipfile.ZipFile(pptx_path, "w") as zf:
        zf.writestr(
            "ppt/presentation.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>',
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>',
        )
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<p:cSld><p:spTree><p:sp>'
            '<p:nvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>2027 계획</a:t></a:r></a:p></p:txBody>'
            '</p:sp><p:sp>'
            '<p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr>'
            '<p:txBody><a:p><a:r><a:t>핵심 목표</a:t></a:r></a:p></p:txBody>'
            '</p:sp></p:spTree></p:cSld></p:sld>',
        )

    tsv_path = src_dir / "metrics.tsv"
    tsv_path.write_text("지표\t값\n사용자\t100\n", encoding="utf-8")

    captured: list[str] = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (captured.append(str(a[2])) or ("", "")))

    win = _make_window(tmp_path)
    try:
        win.toc_panel.set_folder(save_dir)
        QApplication.processEvents()

        # Preview PPTX -> clean reusable preview tab
        assert win.open_file(pptx_path, preview=True)
        QApplication.processEvents()
        assert win.current_tab.is_preview is True
        assert win.current_tab.is_dirty is False
        assert "## 슬라이드 1 — 2027 계획" in win.current_tab.current_markdown()
        assert "- 핵심 목표" in win.current_tab.current_markdown()
        assert win.current_tab.display_title() == "roadmap.md (PowerPoint)"

        # Save As strips " (PowerPoint)" and defaults to left save_dir
        captured.clear()
        win.save_file_as()
        assert len(captured) == 1
        assert Path(captured[0]).resolve() == (save_dir / "roadmap.md").resolve()

        # Preview TSV reuses the same preview tab
        tab_count_before = len(win._tabs)
        assert win.open_file(tsv_path, preview=True)
        QApplication.processEvents()
        assert len(win._tabs) == tab_count_before
        assert win.current_tab.is_preview is True
        assert "| 지표 | 값 |" in win.current_tab.current_markdown()

        # Pin PPTX by opening normally
        assert win.open_file(pptx_path, preview=True)
        assert win.open_file(pptx_path, preview=False)
        assert win.current_tab.is_preview is False
        assert len(win._tabs) == tab_count_before
    finally:
        _close_cleanly(win)


def test_office_pdf_read_only_viewer_mode_cache_reload_and_fallback(qapp, tmp_path, monkeypatch):
    import pymupdf
    from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox
    from md_editor import app as app_mod
    from md_editor.exporter import export_docx
    from md_editor.office_viewer import OfficePdfResult

    cache_dir = tmp_path / "office_cache"
    cache_dir.mkdir()
    monkeypatch.setenv("MARU_NOTE_OFFICE_CACHE_DIR", str(cache_dir))

    # Build real sample documents
    docx_p = tmp_path / "report.docx"
    export_docx("# Word 보고서\n\n읽기 전용 뷰어 테스트\n", docx_p, "보고서", TypographyConfig())
    doc_orig_bytes = docx_p.read_bytes()

    legacy_doc_p = tmp_path / "legacy.doc"
    legacy_doc_p.write_bytes(b"legacy-doc-bytes")

    legacy_ppt_p = tmp_path / "slides.ppt"
    legacy_ppt_p.write_bytes(b"legacy-ppt-bytes")

    regular_pdf_p = tmp_path / "normal.pdf"
    rpdf = pymupdf.open()
    rpage = rpdf.new_page()
    rpage.insert_text((72, 72), "Regular editable PDF")
    rpdf.save(str(regular_pdf_p))
    rpdf.close()

    def _make_rendered_pdf(tag: str) -> Path:
        out_p = cache_dir / f"{tag}.pdf"
        doc = pymupdf.open()
        for i in range(2):
            pg = doc.new_page()
            pg.insert_text((72, 72), f"{tag} page {i + 1}")
        doc.save(str(out_p))
        doc.close()
        return out_p

    convert_calls: list[tuple[Path, bool]] = []

    def _fake_convert(src: Path, *, cache_dir=None, force_refresh: bool = False):
        convert_calls.append((Path(src).resolve(), force_refresh))
        tag = f"{Path(src).stem}_{len(convert_calls)}"
        return OfficePdfResult(
            pdf_path=_make_rendered_pdf(tag),
            engine="ms_office",
            engine_label="MS Office",
            from_cache=False,
        )

    monkeypatch.setattr(app_mod, "detect_office_pdf_backend", lambda _ext: "ms_office")
    monkeypatch.setattr(app_mod, "convert_office_to_pdf", _fake_convert)
    monkeypatch.setattr(app_mod, "lookup_cached_office_pdf", lambda _p: None)

    out_pdf_copy = tmp_path / "exported_copy.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out_pdf_copy), "PDF 문서 (*.pdf)"))

    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **kw: (warnings.append(str(a[2])) or QMessageBox.StandardButton.Ok))

    from md_editor import pdf_tab as pdf_tab_mod

    menu_actions: list[str] = []

    class _FakeMenu(QMenu):
        def exec(self, *args, **kwargs):
            menu_actions.extend(act.text() for act in self.actions() if act.text())
            return None

    monkeypatch.setattr(pdf_tab_mod, "QMenu", _FakeMenu)

    win = _make_window(tmp_path)
    try:
        # 1. Open .docx as read-only Office PDF viewer tab (preview)
        assert win.open_file(docx_p, preview=True)
        QApplication.processEvents()
        tab = win.current_tab
        assert tab.is_pdf_tab is True
        assert tab.is_read_only_viewer is True
        assert tab.is_preview is True
        assert tab.is_dirty is False
        assert tab.page_count() == 2
        assert tab.source_office_path == docx_p.resolve()

        # Verify edit toolbar hidden & viewer controls visible
        assert tab.viewer_badge_label.isHidden() is False
        assert "Word 뷰어 (읽기 전용)" in tab.viewer_badge_label.text()
        assert tab.btn_open_external.isHidden() is False
        assert tab.btn_save_pdf_copy.isHidden() is False
        assert tab.btn_pages_menu.isHidden() is True
        assert tab.btn_undo.isHidden() is True
        assert tab._tool_buttons["highlight"][0].isHidden() is True
        assert "읽기 전용 뷰어" in tab.status_summary_text()
        assert "Word 뷰어 (읽기 전용)" in win.status_mode_label.text()

        # 2. All mutations are strictly blocked
        assert tab.add_note_on_page(0, 100, 100, "blocked") == 0
        assert tab.add_highlight_on_page(0, [(50, 50, 150, 70)]) == 0
        assert tab.rotate_page(0, 90) is False
        assert tab.delete_page(0) is False
        assert tab.move_page(0, 1) is False
        tab.set_active_tool("highlight")
        assert tab.active_tool() == "select"
        tab.set_dirty(True)
        assert tab.is_dirty is False
        assert tab.total_annotation_count() == 0

        # 3. Context menu in read-only mode has no edit actions
        pw = tab._page_widgets[0]
        pw._selected_text = "sample text"
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QContextMenuEvent
        pw.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(10, 10), QPoint(10, 10)))
        assert menu_actions == ["선택 텍스트 복사"]

        # 4. Ctrl+S / save_file saves a PDF copy without touching original .docx
        assert win.save_file(tab) is True
        assert out_pdf_copy.is_file() and out_pdf_copy.stat().st_size > 100
        assert docx_p.read_bytes() == doc_orig_bytes
        assert tab.source_office_path == docx_p.resolve()

        # 5. External reload re-converts while preserving current page
        tab.jump_to_page(1)
        prev_calls = len(convert_calls)
        assert tab.reload_from_disk() is True
        assert len(convert_calls) == prev_calls + 1
        assert convert_calls[-1][1] is True
        assert tab.current_page_index() == 1

        # 6. Session serialize entry records office_pdf
        entry = tab.serialize_session_entry()
        assert entry is not None and entry["kind"] == "office_pdf"
        assert Path(entry["file_path"]).resolve() == docx_p.resolve()
        assert entry["current_page"] == 1

        # 7. MD로 변환 opens editable Markdown from original .docx
        assert win.convert_pdf_tab_to_markdown(tab) is True
        assert not win.current_tab.is_pdf_tab
        assert "Word 보고서" in win.current_tab.current_markdown()

        # 8. Legacy .doc and .ppt open in read-only viewer when backend exists
        assert win.open_file(legacy_ppt_p, preview=True)
        ppt_tab = win.current_tab
        assert ppt_tab.is_pdf_tab is True
        assert ppt_tab.is_read_only_viewer is True
        assert "PowerPoint 뷰어 (읽기 전용)" in ppt_tab.viewer_badge_label.text()

        # 9. Reusing preview tab for regular PDF cleanly restores full PDF edit mode
        assert win.open_file(regular_pdf_p, preview=True)
        assert win.current_tab is ppt_tab
        assert ppt_tab.is_read_only_viewer is False
        assert ppt_tab.btn_pages_menu.isHidden() is False
        assert ppt_tab._tool_buttons["highlight"][0].isHidden() is False
        assert ppt_tab.viewer_badge_label.isHidden() is True

        # 10. When backend is unavailable: .docx falls back to MD, .doc shows Korean warning
        monkeypatch.setattr(app_mod, "detect_office_pdf_backend", lambda _ext: None)
        assert win.open_file(legacy_doc_p) is False
        assert warnings and "MS Office" in warnings[-1]

        new_docx = tmp_path / "fallback.docx"
        export_docx("# 폴백 문서\n\n마크다운 전환\n", new_docx, "폴백", TypographyConfig())
        assert win.open_file(new_docx) is True
        assert not win.current_tab.is_pdf_tab
        assert "폴백 문서" in win.current_tab.current_markdown()
    finally:
        _close_cleanly(win)


