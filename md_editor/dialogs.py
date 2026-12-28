"""Dialogs for links, tables, typography/theme settings, and keyboard shortcuts."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QStringListModel, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from md_editor import __github_repo__, __releases_url__, __version__
from md_editor.md_codec import TypographyConfig, markdown_to_document
from md_editor.md_tags import (
    DocumentTagSummary,
    aggregate_tag_counts,
    filter_summaries_by_query,
    format_tag_hash_report_csv,
    format_tag_hash_report_markdown,
    scan_folder_markdown_summaries,
)
from md_editor.themes import LIGHT_PALETTE, ThemePalette
from md_editor.toc_panel import reveal_in_file_manager
from md_editor.updater import (
    ReleaseInfo,
    UpdateCheckWorker,
    UpdateDownloadWorker,
    format_file_size,
    is_newer_version,
    launch_installer_file,
)


class LinkDialog(QDialog):
    """Prompt user for link display text and target URL."""

    def __init__(self, initial_text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("링크 삽입")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.text_edit = QLineEdit(initial_text)
        self.text_edit.setPlaceholderText("표시할 텍스트 (비워두면 URL 사용)")

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://example.com")

        form.addRow("표시 텍스트:", self.text_edit)
        form.addRow("링크 주소 (URL):", self.url_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("삽입")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if initial_text:
            self.url_edit.setFocus()
        else:
            self.text_edit.setFocus()

    def _on_accept(self) -> None:
        if not self.url_edit.text().strip():
            QMessageBox.warning(self, "링크 삽입", "링크 주소(URL)를 입력해 주세요.")
            self.url_edit.setFocus()
            return
        self.accept()

    def values(self) -> tuple[str, str]:
        return self.text_edit.text().strip(), self.url_edit.text().strip()


class TableDialog(QDialog):
    """Prompt user for table row and column dimensions."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("표 삽입")
        self.setMinimumWidth(280)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(2, 20)
        self.rows_spin.setValue(3)

        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(1, 10)
        self.cols_spin.setValue(3)

        form.addRow("행 수 (제목 포함):", self.rows_spin)
        form.addRow("열 수:", self.cols_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("삽입")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def dimensions(self) -> tuple[int, int]:
        return self.rows_spin.value(), self.cols_spin.value()


def _prioritized_fonts(preferred: list[str], all_families: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    avail_set = set(all_families)
    for f in preferred:
        if f in avail_set and f not in seen:
            ordered.append(f)
            seen.add(f)
    for f in sorted(all_families):
        if f not in seen:
            ordered.append(f)
            seen.add(f)
    return ordered


class SettingsDialog(QDialog):
    """Live-preview Typography, Theme, and Editor behavior settings dialog."""

    settings_preview = Signal(dict)

    def __init__(self, current_settings: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("글꼴 및 편집기 설정")
        self.setMinimumWidth(460)
        self._initial = copy.deepcopy(current_settings)
        self._suppress_signals = True

        self._build_ui()
        self._load_values(current_settings)
        self._suppress_signals = False

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(14)

        # Group 1: Appearance & Typography
        typo_group = QGroupBox("화면 테마 및 글꼴")
        form = QFormLayout(typo_group)
        form.setSpacing(10)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("라이트 (맑은 종이)", "light")
        self.theme_combo.addItem("세피아 (따뜻한 종이)", "sepia")
        self.theme_combo.addItem("다크 (차분한 차콜)", "dark")
        self.theme_combo.currentIndexChanged.connect(self._emit_live)

        all_families = QFontDatabase.families()
        ui_preferred = [
            "Malgun Gothic",
            "Apple SD Gothic Neo",
            "Pretendard",
            "Noto Sans CJK KR",
            "Noto Sans KR",
            "NanumGothic",
            "DejaVu Sans",
            "Segoe UI",
        ]
        code_preferred = [
            "D2Coding",
            "Noto Sans Mono CJK KR",
            "Consolas",
            "Menlo",
            "Cascadia Mono",
            "DejaVu Sans Mono",
            "Liberation Mono",
        ]

        self.font_combo = QComboBox()
        for fam in _prioritized_fonts(ui_preferred, all_families):
            self.font_combo.addItem(fam, fam)
        self.font_combo.currentIndexChanged.connect(self._emit_live)

        self.code_font_combo = QComboBox()
        for fam in _prioritized_fonts(code_preferred, all_families):
            self.code_font_combo.addItem(fam, fam)
        self.code_font_combo.currentIndexChanged.connect(self._emit_live)

        # Font Size slider + spinbox
        size_row = QHBoxLayout()
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(10, 26)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(10, 26)
        self.size_spin.setSuffix(" pt")
        self.size_slider.valueChanged.connect(self.size_spin.setValue)
        self.size_spin.valueChanged.connect(self.size_slider.setValue)
        self.size_spin.valueChanged.connect(self._emit_live)
        size_row.addWidget(self.size_slider, 1)
        size_row.addWidget(self.size_spin)

        # Line Height slider + label
        lh_row = QHBoxLayout()
        self.lh_slider = QSlider(Qt.Orientation.Horizontal)
        self.lh_slider.setRange(120, 220)
        self.lh_slider.setSingleStep(5)
        self.lh_label = QLabel("1.65")
        self.lh_label.setMinimumWidth(40)
        self.lh_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lh_slider.valueChanged.connect(self._on_lh_changed)
        lh_row.addWidget(self.lh_slider, 1)
        lh_row.addWidget(self.lh_label)

        # Content width
        self.width_combo = QComboBox()
        self.width_combo.addItem("편안한 문서 폭 (840px)", "comfortable")
        self.width_combo.addItem("넓게 보기 (1100px)", "wide")
        self.width_combo.addItem("전체 창 너비", "full")
        self.width_combo.currentIndexChanged.connect(self._emit_live)

        form.addRow("테마:", self.theme_combo)
        form.addRow("본문 글꼴:", self.font_combo)
        form.addRow("코드 글꼴:", self.code_font_combo)
        form.addRow("글자 크기:", size_row)
        form.addRow("줄간격:", lh_row)
        form.addRow("본문 너비:", self.width_combo)
        root.addWidget(typo_group)

        # Group 2: Notepad / WYSIWYG Behavior
        behavior_group = QGroupBox("편집 편의 기능")
        b_layout = QVBoxLayout(behavior_group)
        b_layout.setSpacing(8)
        self.auto_md_check = QCheckBox(
            "타이핑 즉시 서식 변환 (# 제목, - 목록, [] 체크리스트, > 인용구, --- 구분선)"
        )
        self.auto_md_check.toggled.connect(self._emit_live)
        b_layout.addWidget(self.auto_md_check)

        self.auto_save_check = QCheckBox(
            "자동 저장 사용 (저장된 문서 수정 후 2.5초 뒤 자동 저장)"
        )
        self.auto_save_check.toggled.connect(self._emit_live)
        b_layout.addWidget(self.auto_save_check)

        self.restore_session_check = QCheckBox(
            "프로그램 시작 시 열려 있던 탭과 임시 메모 자동 복원"
        )
        self.restore_session_check.toggled.connect(self._emit_live)
        b_layout.addWidget(self.restore_session_check)

        self.check_updates_check = QCheckBox(
            "프로그램 시작 시 GitHub 최신 업데이트 자동 확인"
        )
        self.check_updates_check.toggled.connect(self._emit_live)
        b_layout.addWidget(self.check_updates_check)
        from md_editor.updater import is_msix_package

        if is_msix_package():
            self.check_updates_check.hide()
        root.addWidget(behavior_group)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("적용")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self._on_cancel)
        root.addWidget(buttons)

    def _on_lh_changed(self, val: int) -> None:
        self.lh_label.setText(f"{val / 100.0:.2f}")
        self._emit_live()

    def _load_values(self, s: dict[str, Any]) -> None:
        idx = self.theme_combo.findData(s.get("theme", "light"))
        if idx >= 0:
            self.theme_combo.setCurrentIndex(idx)

        f_idx = self.font_combo.findData(s.get("font_family", ""))
        if f_idx >= 0:
            self.font_combo.setCurrentIndex(f_idx)

        cf_idx = self.code_font_combo.findData(s.get("code_font_family", ""))
        if cf_idx >= 0:
            self.code_font_combo.setCurrentIndex(cf_idx)

        size = int(s.get("font_size", 14))
        self.size_slider.setValue(size)
        self.size_spin.setValue(size)

        lh_val = round(float(s.get("line_height", 1.65)) * 100)
        self.lh_slider.setValue(lh_val)
        self.lh_label.setText(f"{lh_val / 100.0:.2f}")

        w_idx = self.width_combo.findData(s.get("content_width", "comfortable"))
        if w_idx >= 0:
            self.width_combo.setCurrentIndex(w_idx)

        self.auto_md_check.setChecked(bool(s.get("auto_markdown", True)))
        self.auto_save_check.setChecked(bool(s.get("auto_save", False)))
        self.restore_session_check.setChecked(bool(s.get("restore_session", True)))
        self.check_updates_check.setChecked(bool(s.get("check_updates_on_startup", True)))

    def current_values(self) -> dict[str, Any]:
        return {
            "theme": self.theme_combo.currentData(),
            "font_family": self.font_combo.currentData(),
            "code_font_family": self.code_font_combo.currentData(),
            "font_size": self.size_spin.value(),
            "line_height": round(self.lh_slider.value() / 100.0, 2),
            "content_width": self.width_combo.currentData(),
            "auto_markdown": self.auto_md_check.isChecked(),
            "auto_save": self.auto_save_check.isChecked(),
            "restore_session": self.restore_session_check.isChecked(),
            "check_updates_on_startup": self.check_updates_check.isChecked(),
        }

    def _emit_live(self) -> None:
        if not self._suppress_signals:
            self.settings_preview.emit(self.current_values())

    def _on_cancel(self) -> None:
        self.settings_preview.emit(
            {
                "theme": self._initial.get("theme", "light"),
                "font_family": self._initial.get("font_family", ""),
                "code_font_family": self._initial.get("code_font_family", ""),
                "font_size": self._initial.get("font_size", 14),
                "line_height": self._initial.get("line_height", 1.65),
                "content_width": self._initial.get("content_width", "comfortable"),
                "auto_markdown": self._initial.get("auto_markdown", True),
                "auto_save": self._initial.get("auto_save", False),
                "restore_session": self._initial.get("restore_session", True),
                "check_updates_on_startup": self._initial.get("check_updates_on_startup", True),
            }
        )
        self.reject()


class ShortcutsDialog(QDialog):
    """Quick reference for keyboard shortcuts and notepad auto-Markdown triggers."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("단축키 및 작성 팁")
        self.setMinimumSize(560, 480)

        layout = QVBoxLayout(self)
        intro = QLabel("일반 메모장처럼 편하게 입력하거나, 아래 단축키·자동 서식을 사용할 수 있습니다.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        rows = [
            ("새 탭 / 열기 / 저장", "Ctrl+T (Ctrl+N) / Ctrl+O / Ctrl+S"),
            ("다른 이름으로 저장 (MD·TXT·PDF·Word)", "Ctrl+Shift+S"),
            ("현재 탭 / 모든 탭 닫기 / 탭 전환", "Ctrl+W / Ctrl+Shift+W / Ctrl+Tab"),
            ("탭 우클릭 메뉴", "이름 바꾸기 · 다른 탭 닫기 · 폴더 열기"),
            ("실행 취소 / 다시 실행", "Ctrl+Z / Ctrl+Y"),
            ("찾기 / 바꾸기", "Ctrl+F / Ctrl+H"),
            ("서식 없이 붙여넣기", "Ctrl+Shift+V"),
            ("본문 / 제목 1~4", "Ctrl+0 / Ctrl+1 ~ Ctrl+4"),
            ("굵게 / 기울임 / 밑줄", "Ctrl+B / Ctrl+I / Ctrl+U"),
            ("취소선 / 형광펜 강조 / 인라인 코드", "Ctrl+Shift+X / Ctrl+Shift+H / Ctrl+`"),
            ("서식 지우기 (본문으로 초기화)", "Ctrl+\\"),
            ("링크 / 체크리스트 토글", "Ctrl+K / Ctrl+Shift+C"),
            ("좌우 분할 보기 / 사이드바 (목차·폴더·태그)", "상단 [분할] 버튼 / Ctrl+Shift+O"),
            ("파일 비교 탭 열기 / 이전·다음 차이", "Ctrl+Shift+D / Alt+↑ · Alt+↓"),
            ("원문 ↔ 수정본 비교 (SSD 임시저장·공백/<br>)", "Ctrl+Alt+D"),
            ("문서별 태그 · 해시 요약 출력", "Ctrl+Shift+G"),
            ("집중 모드 (툴바 숨김)", "F11 / Esc"),
            ("문서 내 로컬 .md 링크 열기", "Ctrl+클릭 (읽기 모드: 클릭)"),
            ("화면 확대 / 축소 / 100% 초기화", "Ctrl+마우스 휠 / Ctrl++ / Ctrl+- / Ctrl+Alt+0"),
            ("테마 전환 / 설정 / 인쇄", "Ctrl+Shift+T / Ctrl+, / Ctrl+P"),
            ("자동 제목 (# ~ #### + Space)", "문단 시작에서 # 입력 후 스페이스"),
            ("자동 목록 (- / 1. / [] + Space)", "글머리, 번호, 할 일 체크박스"),
            ("자동 인용구 (> + Space)", "인용 블록 생성"),
            ("자동 구분선 / 코드 블록", "--- 또는 ``` + Enter"),
        ]

        table = QTableWidget(len(rows), 2)
        table.setHorizontalHeaderLabels(["기능", "단축키 / 입력 방법"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        for r, (label, keys) in enumerate(rows):
            table.setItem(r, 0, QTableWidgetItem(label))
            table.setItem(r, 1, QTableWidgetItem(keys))

        layout.addWidget(table, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("닫기")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


class UpdateDialog(QDialog):
    """GitHub Releases update checker and installer downloader dialog."""

    install_started = Signal(str)

    def __init__(
        self,
        current_version: str = __version__,
        repo: str = __github_repo__,
        preloaded_release: Optional[ReleaseInfo] = None,
        auto_start: bool = True,
        palette: Optional[ThemePalette] = None,
        typo: Optional[TypographyConfig] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(preloaded_release, ReleaseInfo):
            preloaded_release = None
        self.current_version = current_version
        self.repo = repo
        self._release: Optional[ReleaseInfo] = preloaded_release
        self._downloaded_path: Optional[Path] = None
        self._check_worker: Optional[UpdateCheckWorker] = None
        self._download_worker: Optional[UpdateDownloadWorker] = None

        self._palette: ThemePalette = palette or getattr(parent, "_palette", None) or LIGHT_PALETTE
        base_typo: TypographyConfig = typo or getattr(parent, "_typo", None) or TypographyConfig()
        self._notes_typo = TypographyConfig(
            font_family=base_typo.font_family,
            code_font_family=base_typo.code_font_family,
            font_size=max(11, min(13, base_typo.font_size - 1)),
            line_height=1.55,
        )

        self.setWindowTitle("업데이트 확인 — GitHub Releases")
        self.setMinimumSize(560, 420)

        self._build_ui()
        if preloaded_release is not None:
            self.apply_release_result(preloaded_release)
        elif auto_start:
            self.start_check()
        else:
            self.progress_bar.hide()
            self.status_label.setText(f"현재 설치된 버전: v{self.current_version}")

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.current_ver_label = QLabel(f"현재 설치된 버전: v{self.current_version}  (저장소: {self.repo})")
        self.status_label = QLabel("GitHub Releases에서 최신 버전을 확인하는 중...")
        self.status_label.setWordWrap(True)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)

        self.notes_edit = QTextBrowser()
        self.notes_edit.setObjectName("ReleaseNotesView")
        self.notes_edit.setReadOnly(True)
        self.notes_edit.setOpenExternalLinks(True)
        self.notes_edit.setPlaceholderText("릴리즈 노트가 여기에 표시됩니다.")
        self.notes_edit.document().setDocumentMargin(12)

        layout.addWidget(self.current_ver_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.notes_edit, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.btn_download = QPushButton("업데이트 파일 다운로드")
        self.btn_download.setObjectName("AccentButton")
        self.btn_download.clicked.connect(self.start_download)
        self.btn_download.hide()

        self.btn_install = QPushButton("지금 설치 실행")
        self.btn_install.setObjectName("AccentButton")
        self.btn_install.clicked.connect(self._launch_downloaded_installer)
        self.btn_install.hide()

        self.btn_open_folder = QPushButton("다운로드 폴더 열기")
        self.btn_open_folder.clicked.connect(self._open_download_folder)
        self.btn_open_folder.hide()

        self.btn_open_github = QPushButton("GitHub 릴리즈 페이지 열기")
        self.btn_open_github.clicked.connect(self._open_github_page)

        self.btn_close = QPushButton("닫기")
        self.btn_close.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_download)
        btn_row.addWidget(self.btn_install)
        btn_row.addWidget(self.btn_open_folder)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_open_github)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

    def _set_notes_markdown(self, md_text: str) -> None:
        markdown_to_document(
            md_text,
            self.notes_edit.document(),
            self._palette,
            self._notes_typo,
        )
        self.notes_edit.moveCursor(QTextCursor.MoveOperation.Start)

    def start_check(self) -> None:
        self.status_label.setText("GitHub Releases에서 최신 버전을 확인하는 중...")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()
        self.btn_download.hide()
        self.btn_install.hide()
        self.btn_open_folder.hide()

        worker = UpdateCheckWorker(repo=self.repo, parent=self)
        worker.finished_ok.connect(self._on_check_finished)
        worker.failed.connect(self._on_check_failed)
        self._check_worker = worker
        worker.start()

    def _on_check_finished(self, release: Optional[ReleaseInfo]) -> None:
        self.apply_release_result(release)

    def _on_check_failed(self, err: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        self.btn_download.hide()
        self.status_label.setText(f"업데이트 확인 실패: {err}")
        releases_url = f"https://github.com/{self.repo}/releases"
        self._set_notes_markdown(
            "네트워크 상태를 확인하거나 아래 링크를 눌러 GitHub Releases를 직접 확인해 주세요.\n\n"
            f"- [GitHub Releases 페이지]({releases_url})"
        )

    def apply_release_result(self, release: Optional[ReleaseInfo]) -> None:
        self._release = release
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        self.btn_install.hide()
        self.btn_open_folder.hide()

        if release is None:
            self.btn_download.hide()
            self.status_label.setText("아직 GitHub에 배포된 릴리즈가 없습니다.")
            releases_url = f"https://github.com/{self.repo}/releases"
            self._set_notes_markdown(
                f"현재 설치된 버전(`v{self.current_version}`)을 그대로 사용하시면 됩니다.\n\n"
                f"- [GitHub Releases 페이지]({releases_url})"
            )
            return

        body_text = (release.body or "").strip()

        if is_newer_version(self.current_version, release.version):
            size_text = format_file_size(release.asset_size)
            is_update_pkg = "update" in release.asset_name.lower()
            if is_update_pkg:
                detail = f" (경량 업데이트{', ' + size_text if size_text else ''})"
                self.status_label.setText(
                    f"새 버전 v{release.version}이(가) 출시되었습니다!{detail}"
                )
            else:
                size_label = f" ({size_text})" if size_text else ""
                self.status_label.setText(
                    f"새 버전 v{release.version}이(가) 출시되었습니다!{size_label}"
                )
            if body_text.startswith("#"):
                notes_md = body_text
            elif body_text:
                notes_md = f"## {release.name}\n\n{body_text}"
            else:
                notes_md = f"## {release.name}\n\n변경 내역이 등록되지 않았습니다."
            self._set_notes_markdown(notes_md)
            if release.asset_url:
                btn_prefix = "업데이트 다운로드" if is_update_pkg else "설치 파일 다운로드"
                self.btn_download.setText(f"{btn_prefix} ({release.asset_name})")
                self.btn_download.setEnabled(True)
                self.btn_download.show()
            else:
                self.btn_download.hide()
            return

        self.btn_download.hide()
        self.status_label.setText(f"현재 최신 버전(v{self.current_version})을 사용 중입니다.")
        if body_text.startswith("#"):
            notes_md = body_text
        elif body_text:
            notes_md = f"## {release.name} (v{release.version})\n\n{body_text}"
        else:
            notes_md = f"## {release.name} (v{release.version})\n\n현재 사용 중인 버전이 최신 배포 버전입니다."
        self._set_notes_markdown(notes_md)

    def start_download(self) -> None:
        if not self._release or not self._release.asset_url:
            self._open_github_page()
            return
        downloads_dir = Path.home() / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        fname = self._release.asset_name or f"MaruNote-Update-{self._release.version}.exe"
        dest = downloads_dir / fname

        self.btn_download.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.setText(f"다운로드 중: {fname}")

        worker = UpdateDownloadWorker(url=self._release.asset_url, dest_path=dest, parent=self)
        worker.progress.connect(self._on_download_progress)
        worker.finished_ok.connect(self._on_download_finished)
        worker.failed.connect(self._on_download_failed)
        worker.cancelled.connect(self._on_download_cancelled)
        self._download_worker = worker
        worker.start()

    def _on_download_progress(self, received: int, total: int) -> None:
        rec_text = format_file_size(received) or "0 B"
        if total > 0:
            pct = max(0, min(100, int((received * 100) / total)))
            tot_text = format_file_size(total) or f"{total} B"
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
            self.status_label.setText(f"다운로드 중... {rec_text} / {tot_text} ({pct}%)")
        else:
            self.progress_bar.setRange(0, 0)
            self.status_label.setText(f"다운로드 중... {rec_text}")

    def _on_download_finished(self, dest_str: str) -> None:
        self._downloaded_path = Path(dest_str)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText(f"다운로드 완료: {self._downloaded_path.name}")
        self.btn_download.hide()
        self.btn_install.show()
        self.btn_open_folder.show()

    def _on_download_failed(self, err: str) -> None:
        self.progress_bar.hide()
        self.btn_download.setEnabled(True)
        self.status_label.setText(f"다운로드 오류: {err}")

    def _on_download_cancelled(self) -> None:
        self.progress_bar.hide()
        self.btn_download.setEnabled(True)
        self.status_label.setText("다운로드가 취소되었습니다.")

    def _launch_downloaded_installer(self) -> None:
        if self._downloaded_path and launch_installer_file(self._downloaded_path):
            self.install_started.emit(str(self._downloaded_path))
            self.accept()

    def _open_download_folder(self) -> None:
        if self._downloaded_path:
            reveal_in_file_manager(self._downloaded_path)

    def _open_github_page(self) -> None:
        url = (
            self._release.html_url
            if (self._release and self._release.html_url)
            else f"https://github.com/{self.repo}/releases"
        )
        QDesktopServices.openUrl(QUrl(url))

    def reject(self) -> None:
        if self._download_worker is not None and self._download_worker.isRunning():
            self._download_worker.request_cancel()
            self._download_worker.wait(1000)
        if self._check_worker is not None and self._check_worker.isRunning():
            self._check_worker.wait(500)
        super().reject()


class ComparePickerDialog(QDialog):
    """Select two open tabs or disk files to compare in a side-by-side CompareTab."""

    def __init__(
        self,
        open_tabs: list[tuple[int, str, Optional[Path]]],
        current_tab_index: Optional[int] = None,
        prefill_left: Optional[Path] = None,
        prefill_right: Optional[Path] = None,
        default_dir: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("파일 비교 (좌우 비교 탭 열기)")
        self.setMinimumWidth(520)

        self._open_tabs = list(open_tabs)
        self._current_tab_index = current_tab_index
        self._default_dir = default_dir or str(Path.home())
        self._quick_disk_original: Optional[tuple[Path, int]] = None

        cur_disk_entry: Optional[tuple[int, str, Path]] = None
        for tidx, tlabel, tpath in self._open_tabs:
            if tidx == current_tab_index and tpath is not None and tpath.exists():
                cur_disk_entry = (tidx, tlabel, tpath)
                break

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel("비교할 두 문서(열린 탭 또는 디스크 파일)를 선택하세요. 새 비교 탭에서 차이를 확인하고 선택 반영할 수 있습니다.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        if cur_disk_entry is not None:
            quick_btn = QPushButton(
                f"현재 문서: 원문(읽기 전용) ↔ 수정본(SSD 임시저장 · 공백/<br> 반영) 바로 열기  ({cur_disk_entry[2].name})"
            )
            quick_btn.clicked.connect(
                lambda _c=False, p=cur_disk_entry[2], ti=cur_disk_entry[0]: self._trigger_quick_original(p, ti)
            )
            layout.addWidget(quick_btn)

        form = QFormLayout()
        form.setSpacing(8)

        self.left_combo = QComboBox()
        self.right_combo = QComboBox()
        self._populate_combo(self.left_combo)
        self._populate_combo(self.right_combo)

        btn_browse_left = QPushButton("파일 선택...")
        btn_browse_left.clicked.connect(lambda: self._browse_for_combo(self.left_combo))
        l_row = QHBoxLayout()
        l_row.addWidget(self.left_combo, 1)
        l_row.addWidget(btn_browse_left)

        btn_browse_right = QPushButton("파일 선택...")
        btn_browse_right.clicked.connect(lambda: self._browse_for_combo(self.right_combo))
        r_row = QHBoxLayout()
        r_row.addWidget(self.right_combo, 1)
        r_row.addWidget(btn_browse_right)

        form.addRow("왼쪽 기준:", l_row)
        form.addRow("오른쪽 대상:", r_row)
        layout.addLayout(form)

        self.chk_ignore_ws = QCheckBox("공백 · 들여쓰기 차이 무시")
        layout.addWidget(self.chk_ignore_ws)

        # Smart defaults
        if prefill_left is not None:
            self._select_or_add_file(self.left_combo, prefill_left)
        if prefill_right is not None:
            self._select_or_add_file(self.right_combo, prefill_right)
        elif prefill_left is None:
            cur_combo_idx = self.right_combo.findData(("tab", current_tab_index)) if current_tab_index is not None else -1
            if cur_combo_idx >= 0:
                self.right_combo.setCurrentIndex(cur_combo_idx)
            other_idx = next(
                (i for i in range(self.left_combo.count()) if self.left_combo.itemData(i) not in (None, ("tab", current_tab_index))),
                0,
            )
            if other_idx < self.left_combo.count():
                self.left_combo.setCurrentIndex(other_idx)
        else:
            # prefill_left given, prefill_right omitted -> put current tab on right if distinct
            cur_combo_idx = self.right_combo.findData(("tab", current_tab_index)) if current_tab_index is not None else -1
            if cur_combo_idx >= 0:
                self.right_combo.setCurrentIndex(cur_combo_idx)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("취소")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("비교 탭 열기")
        btn_ok.setObjectName("AccentButton")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self._on_accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _populate_combo(self, combo: QComboBox) -> None:
        for tidx, tlabel, tpath in self._open_tabs:
            suffix = f"  ({tpath.name})" if tpath else ""
            combo.addItem(f"열린 탭: {tlabel}{suffix}", ("tab", tidx))
        if combo.count() == 0:
            combo.addItem("(파일 선택 버튼을 눌러 파일을 지정하세요)", None)

    def _select_or_add_file(self, combo: QComboBox, path: Path) -> None:
        resolved = path.resolve()
        for i in range(combo.count()):
            data = combo.itemData(i)
            if isinstance(data, tuple) and data[0] == "file" and Path(data[1]).resolve() == resolved:
                combo.setCurrentIndex(i)
                return
        if combo.count() == 1 and combo.itemData(0) is None:
            combo.clear()
        combo.addItem(f"파일: {resolved.name}  ({resolved.parent})", ("file", str(resolved)))
        combo.setCurrentIndex(combo.count() - 1)

    def _browse_for_combo(self, combo: QComboBox) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "비교할 파일 선택",
            self._default_dir,
            "텍스트 / 코드 / 마크다운 (*.md *.markdown *.mdown *.mkd *.mdx *.txt *.sql *.py *.bat *.cmd *.json);;"
            "모든 파일 (*.*)",
        )
        if not path_str:
            return
        p = Path(path_str).resolve()
        self._default_dir = str(p.parent)
        self._select_or_add_file(combo, p)

    def _trigger_quick_original(self, disk_path: Path, tab_idx: int) -> None:
        self._quick_disk_original = (disk_path, tab_idx)
        self.accept()

    def _on_accept(self) -> None:
        l_data = self.left_combo.currentData()
        r_data = self.right_combo.currentData()
        if l_data is None or r_data is None:
            QMessageBox.information(self, "비교 대상 필요", "왼쪽과 오른쪽 비교 대상을 모두 선택해 주세요.")
            return
        self.accept()

    def selected_specs(self) -> tuple[tuple[str, Any], tuple[str, Any], bool]:
        ignore_ws = self.chk_ignore_ws.isChecked()
        if self._quick_disk_original is not None:
            disk_p, tab_idx = self._quick_disk_original
            return ("disk_original", str(disk_p)), ("tab", tab_idx), ignore_ws
        return self.left_combo.currentData(), self.right_combo.currentData(), ignore_ws


class TagHashReportDialog(QDialog):
    """Output document-level tags, # headings, and SHA-256 hashes without document body text."""

    def __init__(
        self,
        folder: Optional[Path] = None,
        open_tab_summaries: Optional[list[DocumentTagSummary]] = None,
        open_overrides: Optional[dict[Path, str]] = None,
        initial_tag: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._folder: Optional[Path] = folder.resolve() if folder is not None else None
        self._open_tab_summaries: list[DocumentTagSummary] = list(open_tab_summaries or [])
        self._open_overrides: dict[Path, str] = dict(open_overrides or {})
        self._initial_tag: str = (initial_tag or "").strip().lstrip("#")
        self._summaries: list[DocumentTagSummary] = []
        self._filtered_summaries: list[DocumentTagSummary] = []
        self._exact_from_combo: bool = bool(self._initial_tag)

        self.open_in_tab_markdown: Optional[str] = None
        self.open_in_tab_title: str = "[태그·해시 요약].md"
        self.selected_files_to_open: list[str] = []
        self.selected_titles_to_open: list[str] = []

        self.setWindowTitle("문서별 태그 · 해시 검색 및 출력")
        self.setMinimumSize(820, 620)

        self._build_ui()
        self.rescan_sources()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        intro = QLabel(
            "마크다운 본문 내용은 제외하고 각 문서의 태그(#태그 / YAML), # 제목 요약, "
            "파일 해시(SHA-256)만 모아서 검색·필터링하고 선택한 문서를 바로 열거나 요약표로 출력합니다."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        # Scope box
        scope_group = QGroupBox("스캔 범위")
        sg_layout = QVBoxLayout(scope_group)
        sg_layout.setSpacing(6)

        row_folder = QHBoxLayout()
        self.radio_folder = QRadioButton("폴더 내 마크다운(.md)")
        self.chk_subfolders = QCheckBox("하위 폴더 포함")
        self.chk_subfolders.setChecked(True)
        self.folder_label = QLabel(
            str(self._folder) if self._folder is not None else "선택된 폴더 없음"
        )
        self.folder_label.setStyleSheet("color: #6B7280;")
        self.btn_pick_folder = QPushButton("폴더 선택...")
        self.btn_pick_folder.clicked.connect(self._pick_folder)
        row_folder.addWidget(self.radio_folder)
        row_folder.addWidget(self.chk_subfolders)
        row_folder.addWidget(self.folder_label, 1)
        row_folder.addWidget(self.btn_pick_folder)
        sg_layout.addLayout(row_folder)

        self.radio_open_tabs = QRadioButton(
            f"열려 있는 마크다운 탭 ({len(self._open_tab_summaries)}개)"
        )
        sg_layout.addWidget(self.radio_open_tabs)
        root.addWidget(scope_group)

        if self._folder is not None:
            self.radio_folder.setChecked(True)
        else:
            self.radio_open_tabs.setChecked(True)

        # Search filter & column options
        opt_group = QGroupBox("태그 검색 · 필터 및 출력 항목")
        og_root = QVBoxLayout(opt_group)
        og_root.setSpacing(8)

        og_filter = QHBoxLayout()
        og_filter.setSpacing(8)
        og_filter.addWidget(QLabel("태그 검색:"))

        self.tag_search_edit = QLineEdit()
        self.tag_search_edit.setClearButtonEnabled(True)
        self.tag_search_edit.setPlaceholderText(
            "태그 입력 (예: 기획, 우선순위 · 일부 글자만 입력해도 검색)"
        )
        self.tag_search_edit.setToolTip(
            "원하는 태그를 직접 입력하세요. 공백이나 쉼표(,)로 여러 태그를 함께 검색할 수 있습니다."
        )
        self._tag_completer_model = QStringListModel(self)
        self._tag_completer = QCompleter(self._tag_completer_model, self)
        self._tag_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._tag_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.tag_search_edit.setCompleter(self._tag_completer)
        og_filter.addWidget(self.tag_search_edit, 1)

        self.match_mode_combo = QComboBox()
        self.match_mode_combo.addItem("모두 포함 (AND)", "and")
        self.match_mode_combo.addItem("하나라도 (OR)", "or")
        self.match_mode_combo.setToolTip("여러 태그를 입력했을 때 AND/OR 조건을 선택합니다.")
        og_filter.addWidget(self.match_mode_combo)

        og_filter.addWidget(QLabel("태그 선택:"))
        self.tag_filter_combo = QComboBox()
        self.tag_filter_combo.setMinimumWidth(145)
        og_filter.addWidget(self.tag_filter_combo)
        og_root.addLayout(og_filter)

        og_cols = QHBoxLayout()
        og_cols.setSpacing(10)
        self.chk_tags = QCheckBox("태그 (#태그 / YAML)")
        self.chk_tags.setChecked(True)
        self.chk_headings = QCheckBox("# 제목(해시) 요약")
        self.chk_headings.setChecked(True)
        self.chk_sha256 = QCheckBox("파일 해시 (SHA-256)")
        self.chk_sha256.setChecked(True)
        self.chk_full_hash = QCheckBox("전체 64자리")
        self.chk_full_hash.setChecked(False)

        og_cols.addWidget(self.chk_tags)
        og_cols.addWidget(self.chk_headings)
        og_cols.addWidget(self.chk_sha256)
        og_cols.addWidget(self.chk_full_hash)
        og_cols.addStretch(1)
        og_root.addLayout(og_cols)
        root.addWidget(opt_group)

        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet("font-weight: 600;")
        root.addWidget(self.stats_label)

        self.result_tabs = QTabWidget()

        # Tab 0: Checkable / interactive document table
        table_tab = QWidget()
        tt_layout = QVBoxLayout(table_tab)
        tt_layout.setContentsMargins(6, 6, 6, 6)
        tt_layout.setSpacing(6)

        sel_bar = QHBoxLayout()
        self.table_hint_label = QLabel(
            "체크박스로 선택 후 '선택한 문서 열기'를 누르거나, 행을 더블클릭해 바로 여세요."
        )
        self.table_hint_label.setStyleSheet("color: #6B7280;")
        self.btn_select_all = QPushButton("모두 선택")
        self.btn_select_all.clicked.connect(lambda: self._set_all_rows_checked(True))
        self.btn_unselect_all = QPushButton("선택 해제")
        self.btn_unselect_all.clicked.connect(lambda: self._set_all_rows_checked(False))
        sel_bar.addWidget(self.table_hint_label, 1)
        sel_bar.addWidget(self.btn_select_all)
        sel_bar.addWidget(self.btn_unselect_all)
        tt_layout.addLayout(sel_bar)

        self.doc_table = QTableWidget(0, 4)
        self.doc_table.setHorizontalHeaderLabels(["문서", "태그", "# 제목 요약", "SHA-256"])
        self.doc_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.doc_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.doc_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.doc_table.setAlternatingRowColors(True)
        self.doc_table.verticalHeader().setVisible(False)
        hdr = self.doc_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.doc_table.setColumnWidth(0, 190)
        self.doc_table.setColumnWidth(1, 185)
        self.doc_table.itemChanged.connect(self._update_open_selected_button)
        self.doc_table.itemSelectionChanged.connect(self._update_open_selected_button)
        self.doc_table.itemDoubleClicked.connect(self._on_table_row_double_clicked)
        tt_layout.addWidget(self.doc_table, 1)
        self.result_tabs.addTab(table_tab, "문서 목록 (선택하여 열기)")

        # Tab 1: Markdown preview
        self.preview_edit = QPlainTextEdit()
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setPointSize(10)
        self.preview_edit.setFont(mono)
        self.result_tabs.addTab(self.preview_edit, "요약 텍스트 미리보기")

        root.addWidget(self.result_tabs, 1)

        btn_row = QHBoxLayout()
        self.btn_open_selected = QPushButton("선택한 문서 열기")
        self.btn_open_selected.setDefault(True)
        self.btn_open_selected.setEnabled(False)
        self.btn_open_selected.clicked.connect(self._on_open_selected_docs)

        self.btn_open_tab = QPushButton("요약 새 탭으로 열기")
        self.btn_open_tab.clicked.connect(self._on_open_in_tab)

        self.btn_copy = QPushButton("복사")
        self.btn_copy.clicked.connect(self._on_copy_markdown)

        self.btn_save_md = QPushButton("MD 저장...")
        self.btn_save_md.clicked.connect(self._on_save_markdown)

        self.btn_save_csv = QPushButton("CSV 저장...")
        self.btn_save_csv.clicked.connect(self._on_save_csv)

        self.btn_close = QPushButton("닫기")
        self.btn_close.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_open_selected)
        btn_row.addWidget(self.btn_open_tab)
        btn_row.addWidget(self.btn_copy)
        btn_row.addWidget(self.btn_save_md)
        btn_row.addWidget(self.btn_save_csv)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.radio_folder.toggled.connect(self.rescan_sources)
        self.radio_open_tabs.toggled.connect(self.rescan_sources)
        self.chk_subfolders.toggled.connect(self.rescan_sources)
        self.tag_search_edit.textChanged.connect(self._on_tag_search_text_changed)
        self.match_mode_combo.currentIndexChanged.connect(self.update_preview)
        self.tag_filter_combo.currentIndexChanged.connect(self._on_tag_combo_changed)
        self.chk_tags.toggled.connect(self.update_preview)
        self.chk_headings.toggled.connect(self.update_preview)
        self.chk_sha256.toggled.connect(self._on_sha_toggled)
        self.chk_full_hash.toggled.connect(self.update_preview)

    def _on_sha_toggled(self, checked: bool) -> None:
        self.chk_full_hash.setEnabled(checked)
        self.update_preview()

    def _on_tag_search_text_changed(self, text: str) -> None:
        self._exact_from_combo = False
        if not text.strip():
            self.tag_filter_combo.blockSignals(True)
            self.tag_filter_combo.setCurrentIndex(0)
            self.tag_filter_combo.blockSignals(False)
        self.update_preview()

    def _on_tag_combo_changed(self) -> None:
        tag = str(self.tag_filter_combo.currentData() or "")
        self._exact_from_combo = bool(tag)
        self.tag_search_edit.blockSignals(True)
        self.tag_search_edit.setText(f"#{tag}" if tag else "")
        self.tag_search_edit.blockSignals(False)
        self.update_preview()

    def _active_query_and_mode(self) -> tuple[str, bool, bool]:
        query = self.tag_search_edit.text().strip()
        match_all = self.match_mode_combo.currentData() != "or"
        return query, match_all, self._exact_from_combo

    def filtered_summaries(self) -> list[DocumentTagSummary]:
        query, match_all, exact = self._active_query_and_mode()
        return filter_summaries_by_query(
            self._summaries,
            query or None,
            match_all=match_all,
            exact=exact,
        )

    def _pick_folder(self) -> None:
        start_dir = str(self._folder or Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "태그·해시를 출력할 폴더 선택", start_dir)
        if not chosen:
            return
        self._folder = Path(chosen).resolve()
        self.folder_label.setText(str(self._folder))
        if not self.radio_folder.isChecked():
            self.radio_folder.setChecked(True)
        else:
            self.rescan_sources()

    def rescan_sources(self) -> None:
        use_folder = self.radio_folder.isChecked()
        self.chk_subfolders.setEnabled(use_folder)
        if use_folder:
            if self._folder is not None and self._folder.is_dir():
                self._summaries = scan_folder_markdown_summaries(
                    self._folder,
                    include_subfolders=self.chk_subfolders.isChecked(),
                    open_overrides=self._open_overrides,
                )
            else:
                self._summaries = []
        else:
            self._summaries = list(self._open_tab_summaries)

        prev_data = str(self.tag_filter_combo.currentData() or self._initial_tag or "")
        had_initial = bool(self._initial_tag)
        self._initial_tag = ""

        counts = aggregate_tag_counts(self._summaries)
        self._tag_completer_model.setStringList(
            [f"#{tag}" for tag, _ in counts] + [tag for tag, _ in counts]
        )
        self.tag_filter_combo.blockSignals(True)
        self.tag_filter_combo.clear()
        self.tag_filter_combo.addItem(f"전체 태그 ({len(counts)}개)", "")
        target_idx = 0
        for tag, cnt in counts:
            self.tag_filter_combo.addItem(f"#{tag} ({cnt})", tag)
            if prev_data and tag.lower() == prev_data.lower():
                target_idx = self.tag_filter_combo.count() - 1
        self.tag_filter_combo.setCurrentIndex(target_idx)
        self.tag_filter_combo.blockSignals(False)

        if had_initial and prev_data:
            self._exact_from_combo = True
            self.tag_search_edit.blockSignals(True)
            self.tag_search_edit.setText(f"#{prev_data}")
            self.tag_search_edit.blockSignals(False)

        self.update_preview()

    def _report_title(self) -> str:
        if self.radio_folder.isChecked() and self._folder is not None:
            return f"문서별 태그 · 해시 요약 — {self._folder.name}"
        return "문서별 태그 · 해시 요약 (열린 탭)"

    def current_markdown_report(self, *, link_files: bool = False) -> str:
        query, match_all, exact = self._active_query_and_mode()
        return format_tag_hash_report_markdown(
            self._summaries,
            title=self._report_title(),
            include_tags=self.chk_tags.isChecked(),
            include_headings=self.chk_headings.isChecked(),
            include_sha256=self.chk_sha256.isChecked(),
            filter_tag=query or None,
            full_hash=self.chk_full_hash.isChecked(),
            match_all=match_all,
            exact_tag=exact,
            link_files=link_files,
        )

    def current_csv_report(self) -> str:
        query, match_all, exact = self._active_query_and_mode()
        return format_tag_hash_report_csv(
            self._summaries,
            include_tags=self.chk_tags.isChecked(),
            include_headings=self.chk_headings.isChecked(),
            include_sha256=self.chk_sha256.isChecked(),
            filter_tag=query or None,
            full_hash=self.chk_full_hash.isChecked(),
            match_all=match_all,
            exact_tag=exact,
        )

    def _rebuild_doc_table(self) -> None:
        filtered = self._filtered_summaries
        show_tags = self.chk_tags.isChecked()
        show_headings = self.chk_headings.isChecked()
        show_hash = self.chk_sha256.isChecked()
        full_hash = self.chk_full_hash.isChecked()

        self.doc_table.blockSignals(True)
        self.doc_table.setRowCount(0)
        for s in filtered:
            row = self.doc_table.rowCount()
            self.doc_table.insertRow(row)

            it_doc = QTableWidgetItem(s.display_name)
            it_doc.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            it_doc.setCheckState(Qt.CheckState.Unchecked)
            if s.file_path is not None:
                it_doc.setData(Qt.ItemDataRole.UserRole, str(s.file_path))
                it_doc.setData(Qt.ItemDataRole.UserRole + 1, "")
                it_doc.setToolTip(f"{s.file_path}\n더블클릭으로 이 문서 열기")
            else:
                it_doc.setData(Qt.ItemDataRole.UserRole, "")
                it_doc.setData(Qt.ItemDataRole.UserRole + 1, s.display_name)
                it_doc.setToolTip("저장되지 않은 열린 탭\n더블클릭으로 해당 탭으로 이동")

            tags_str = ", ".join(f"#{t}" for t in s.all_tags) if s.all_tags else "-"
            it_tags = QTableWidgetItem(tags_str if show_tags else "(숨김)")
            it_tags.setToolTip(tags_str)

            heads_parts = [f"{'#' * lvl} {title}" for lvl, title in s.headings[:10]]
            if len(s.headings) > 10:
                heads_parts.append(f"외 {len(s.headings) - 10}개")
            heads_str = " / ".join(heads_parts) if heads_parts else "-"
            it_heads = QTableWidgetItem(heads_str if show_headings else "(숨김)")
            it_heads.setToolTip(heads_str)

            hash_val = (s.sha256_full if full_hash else s.sha256_short) if show_hash else "(숨김)"
            it_hash = QTableWidgetItem(hash_val)
            it_hash.setToolTip(s.sha256_full)

            self.doc_table.setItem(row, 0, it_doc)
            self.doc_table.setItem(row, 1, it_tags)
            self.doc_table.setItem(row, 2, it_heads)
            self.doc_table.setItem(row, 3, it_hash)

        self.doc_table.setColumnHidden(1, not show_tags)
        self.doc_table.setColumnHidden(2, not show_headings)
        self.doc_table.setColumnHidden(3, not show_hash)
        self.doc_table.blockSignals(False)
        self._update_open_selected_button()

    def _set_all_rows_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.doc_table.blockSignals(True)
        for row in range(self.doc_table.rowCount()):
            it = self.doc_table.item(row, 0)
            if it is not None:
                it.setCheckState(state)
        self.doc_table.blockSignals(False)
        self._update_open_selected_button()

    def _collect_checked_or_selected_rows(self) -> list[int]:
        checked_rows: list[int] = []
        for row in range(self.doc_table.rowCount()):
            it = self.doc_table.item(row, 0)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                checked_rows.append(row)
        if checked_rows:
            return checked_rows
        sel_model = self.doc_table.selectionModel()
        if sel_model is not None:
            return sorted({idx.row() for idx in sel_model.selectedRows()})
        return []

    def _update_open_selected_button(self) -> None:
        rows = self._collect_checked_or_selected_rows()
        n = len(rows)
        self.btn_open_selected.setEnabled(n > 0)
        self.btn_open_selected.setText(f"선택한 문서 열기 ({n})" if n > 0 else "선택한 문서 열기")

    def _open_rows(self, rows: list[int]) -> None:
        files: list[str] = []
        titles: list[str] = []
        for row in rows:
            it = self.doc_table.item(row, 0)
            if it is None:
                continue
            path_str = str(it.data(Qt.ItemDataRole.UserRole) or "")
            title_str = str(it.data(Qt.ItemDataRole.UserRole + 1) or "")
            if path_str:
                files.append(path_str)
            elif title_str:
                titles.append(title_str)
        if not files and not titles:
            return
        self.selected_files_to_open = files
        self.selected_titles_to_open = titles
        self.open_in_tab_markdown = None
        self.accept()

    def _on_table_row_double_clicked(self, item: QTableWidgetItem) -> None:
        if item is not None:
            self._open_rows([item.row()])

    def _on_open_selected_docs(self) -> None:
        rows = self._collect_checked_or_selected_rows()
        if not rows:
            return
        self._open_rows(rows)

    def update_preview(self) -> None:
        self.chk_full_hash.setEnabled(self.chk_sha256.isChecked())
        self._filtered_summaries = self.filtered_summaries()
        self._rebuild_doc_table()
        md = self.current_markdown_report(link_files=False)
        self.preview_edit.setPlainText(md)
        counts = aggregate_tag_counts(self._summaries)
        query = self.tag_search_edit.text().strip()
        if query:
            self.stats_label.setText(
                f"검색 결과: {len(self._filtered_summaries)}개 / 전체 {len(self._summaries)}개 문서 · "
                f"고유 태그 {len(counts)}개"
            )
        else:
            self.stats_label.setText(
                f"스캔 결과: 문서 {len(self._summaries)}개 · 고유 태그 {len(counts)}개"
            )

    def _on_open_in_tab(self) -> None:
        self.selected_files_to_open = []
        self.selected_titles_to_open = []
        self.open_in_tab_markdown = self.current_markdown_report(link_files=True)
        self.accept()

    def _on_copy_markdown(self) -> None:
        cb = QApplication.clipboard()
        if cb:
            cb.setText(self.current_markdown_report())
            self.stats_label.setText("클립보드에 태그·해시 요약 표를 복사했습니다.")

    def _on_save_markdown(self) -> None:
        default_dir = str(self._folder or Path.home())
        target, _ = QFileDialog.getSaveFileName(
            self,
            "태그·해시 요약을 Markdown으로 저장",
            str(Path(default_dir) / "tag_hash_summary.md"),
            "Markdown 파일 (*.md);;모든 파일 (*.*)",
        )
        if not target:
            return
        Path(target).write_text(self.current_markdown_report(), encoding="utf-8")
        self.stats_label.setText(f"저장됨: {target}")

    def _on_save_csv(self) -> None:
        default_dir = str(self._folder or Path.home())
        target, _ = QFileDialog.getSaveFileName(
            self,
            "태그·해시 요약을 CSV로 저장",
            str(Path(default_dir) / "tag_hash_summary.csv"),
            "CSV 파일 (*.csv);;모든 파일 (*.*)",
        )
        if not target:
            return
        Path(target).write_text(self.current_csv_report(), encoding="utf-8-sig")
        self.stats_label.setText(f"CSV 저장됨: {target}")


