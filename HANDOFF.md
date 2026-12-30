# Maru Note (마루 노트) 개발 · 배포 인수인계 문서

다른 컴퓨터나 새로운 작업 세션에서도 바로 이어서 개발·테스트·빌드·배포할 수 있도록 현재까지의 구조, 버전 이력, 주의사항, 추가 검토 대기 피드백을 정리한 문서입니다.

---

## 1. 프로젝트 개요 및 현재 상태

- **프로그램 이름**: `Maru Note (마루 노트)` — 가볍고 편안한 메모장형 마크다운(`.md`) 뷰어 · 에디터 (`Python 3.12 + PySide6`)
- **제작사**: `ARA Soft` (`__publisher__ = "ARA Soft"`, EXE/인스톨러/MSIX/정보 대화상자/Windows 설치 정보 공통 적용)
- **오픈소스 라이선스**: `GNU AGPL-3.0` ([LICENSE](LICENSE), [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt), 앱 내 `도움말 → 오픈소스 라이선스 정보...`)
- **개인정보 처리방침**: 오프라인 무수집 정책 ([PRIVACY.md](PRIVACY.md))
- **Microsoft Store Identity**:
  - `Package/Identity/Name`: `ARASoft.MaruNote`
  - `Package/Identity/Publisher`: `CN=65E88AEC-2071-44C3-929F-E23ADA528B32`
  - `PublisherDisplayName`: `ARA Soft` · `PFN`: `ARASoft.MaruNote_7kr5p3ar0xy16` · `Store ID`: `9MZPF46RN1H6` · `MSIX Version`: `1.3.0.0`
- **GitHub 저장소**: https://github.com/Giju-Choi/MaruNote
- **현재 빌드 버전 (`__version__ = "1.30"`)**: **`MaruNote-Setup-1.30.exe` · `MaruNote-Update-1.30.exe` · `MaruNote-1.30-x64.msix` · `MaruNote-MSIX-Stage-1.30.zip`** 빌드 및 GitHub Releases / Google Drive 동기화 (직전 버전 `v1.20` 기준 신규 기능 추가 `+0.1` 정책 적용)
- **`v1.30` 주요 반영 사항**:
  - **데스크톱 읽기 전용 Office PDF 뷰어 (`.docx` · `.doc` · `.pptx` · `.ppt`)**: PC의 MS Office COM(Word `ExportAsFixedFormat` · PowerPoint `WithWindow=0` / `Presentations.Count -eq 0` 확인 종료 · UTF-16LE Base64 한글 안전) → LibreOffice headless(`--headless`, 격리 프로필) 자동 감지·변환 후 `~/.maru_note/office_pdf_cache/`에 해시 캐시(최대 40개/150 MB)하여 `PdfTab` 읽기 전용 모드로 표시(주석·편집·페이지 메뉴 숨김 및 23개 변경 메서드 차단, `원본 앱으로 열기` · `PDF로 저장` 사본 저장 · `MD로 변환` 지원, 외부 변경 시 자동 재변환, 세션 `office_pdf` 복원, `threading.Thread` + `threading.Event` 비경합 대기). MS Office/LibreOffice 미설치 PC에서는 `.docx`/`.pptx`는 마크다운 변환 폴백, `.doc`/`.ppt`는 안내 메시지 표시. `AppxManifest.xml`에 `.doc`/`.ppt` 추가(`.bat`/`.cmd` 제외 유지) ([md_editor/office_viewer.py](md_editor/office_viewer.py), [md_editor/pdf_tab.py](md_editor/pdf_tab.py), [md_editor/app.py](md_editor/app.py), [md_editor/doc_importer.py](md_editor/doc_importer.py), [md_editor/icons.py](md_editor/icons.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [installer/AppxManifest.xml](installer/AppxManifest.xml))
  - **웹 PWA 읽기 전용 원본 서식 `.docx` 뷰어 & `.pptx`/`.doc`/`.ppt` 처리**: 추가 패키지 없이 `fflate` + `DOMParser` + `DOMPurify`(`ADD_URI_SAFE_ATTR: ['colspan', 'rowspan']` 화이트리스트)로 스타일 상속·제목(TOC 연동)·번호/글머리 목록·`colspan`/`rowspan` 병합 표·본문 이미지(`data:image/*;base64`)·머리글/바닥글·페이지 나누기를 종이 시트로 렌더링(`docx-stage`, `인쇄 / PDF 저장` `@media print`, `MD로 변환`). `.pptx`는 기본 `읽기` 모드로 열리며 `.doc`/`.ppt`는 데스크톱 PDF 뷰어 안내 토스트 표시, `sw.js` `maru-note-shell-v7` ([web/src/core/docxViewer.ts](web/src/core/docxViewer.ts), [web/src/core/types.ts](web/src/core/types.ts), [web/src/core/fileTypes.ts](web/src/core/fileTypes.ts), [web/src/ui/app.ts](web/src/ui/app.ts), [web/src/styles/app.css](web/src/styles/app.css), [web/public/sw.js](web/public/sw.js))
- **`v1.20` 주요 반영 사항**:
  - **`.pptx` · `.docx` · `.html`/`.htm` · `.csv` · `.tsv` 데스크톱 · 웹 PWA 통합 지원 (외부 의존성 0)**:
    - 데스크톱: `doc_importer.py`에 Python 표준 라이브러리(`zipfile` + `xml.etree.ElementTree`) 기반 `pptx_to_markdown()` 구현(슬라이드 제목·중첩 글머리/번호 목록·표·발표자 노트·서식 변환, 구형 바이너리 `.ppt`는 `.pptx` 저장 안내 오류 출력), `file_pptx` 아이콘, 빈 폴더 안내/열기 필터/`다른 이름으로 저장` 접미사 정리, `AppxManifest.xml` Office/웹/표(`.docx`/`.pptx`/`.html`/`.htm`/`.csv`/`.tsv`) 파일 연결 추가(`.bat`/`.cmd` 제외 유지) ([md_editor/doc_importer.py](md_editor/doc_importer.py), [md_editor/icons.py](md_editor/icons.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/app.py](md_editor/app.py), [installer/AppxManifest.xml](installer/AppxManifest.xml))
    - 웹 PWA: `web/src/core/docImportCodec.ts` 신규 추가(`fflate` + `DOMParser` 기반 `.pptx`·`.html`/`.htm`·RFC-4180 `.csv`/`.tsv` 변환 및 UTF-8/UTF-16/`euc-kr` 자동 디코딩), 5개 저장소 프로바이더(`local`/`vault`/`gdrive`/`onedrive`/`dropbox`) 및 `sw.js`(`maru-note-shell-v6`) 연동, 변환 문서는 좌측 활성 폴더 기준 임시(`.md`) 미리보기/편집 탭으로 열림 ([web/src/core/fileTypes.ts](web/src/core/fileTypes.ts), [web/src/core/docImportCodec.ts](web/src/core/docImportCodec.ts), [web/src/ui/app.ts](web/src/ui/app.ts), [web/public/sw.js](web/public/sw.js))
  - **좌측 `[폴더]`/`[즐겨찾기]`(웹 `[파일]`) 파일 단일 클릭 `[미리보기]` · `열기`/더블클릭/`Enter` 핀 고정 통일**: 기존 `[태그]`에만 적용되어 있던 재사용 단일 `[미리보기]` 탭 UX를 폴더 탐색기·즐겨찾기 전체로 확장(PDF·변환 문서 포함, 탭 종류 간 교차 교체 지원, `Ctrl`/`Shift` 다중 선택 + `열기 (N)`, 웹 `lastSidebarClick` 420ms 더블클릭 보정 · 비마크다운 미리보기 `탭에 고정` 바 표시) ([md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/app.py](md_editor/app.py), [md_editor/pdf_tab.py](md_editor/pdf_tab.py), [md_editor/document_tab.py](md_editor/document_tab.py), [web/src/ui/app.ts](web/src/ui/app.ts))
  - **저장 시 왼쪽 폴더 기본 저장 위치 지정 및 자동 새로고침**: 새 문서·다른 이름으로 저장·HTML 내보내기·PDF 저장/페이지 추출·비교 사본 저장의 기본 폴더를 현재 좌측 탐색기 폴더로 자동 지정하고 해당 폴더 저장 시 목록을 즉시 갱신(웹 PWA 로컬 오픈 폴더·보관함·클라우드 현재 폴더 포함, `내 컴퓨터` 뷰에서는 기존 경로/홈으로 폴백) ([md_editor/app.py](md_editor/app.py), [md_editor/pdf_tab.py](md_editor/pdf_tab.py), [md_editor/compare_tab.py](md_editor/compare_tab.py), [web/src/storage/localProvider.ts](web/src/storage/localProvider.ts), [web/src/ui/app.ts](web/src/ui/app.ts))
- **`v1.12` 주요 반영 사항**:
  - **`.json` 파일 네이티브 열기 · 편집 · 저장 · 구문 강조 · 목차 · 비교 지원**: `CODE_TEXT_EXTENSIONS`/`CODE_EXT_TO_LANG` 등록, 전용 `_tokenize_json_line()`(키·문자열·숫자·`true`/`false`/`null` 색상 구분, Tab 2칸 들여쓰기, `jsonc` 별칭), `extract_code_toc()` 상위/하위 키 추출(최대 200개), `file_json` `{}` 앰버 아이콘, `JSON 편집`/`JSON 읽기 전용` 모드 표시, 열기/저장/비교 필터·드래그 앤 드롭·MSIX 파일 연결(`AppxManifest.xml`) 추가 및 웹 PWA `application/json` MIME 인식 보강
- **`v1.11` 주요 반영 사항**:
  - **PDF 주석 마우스 드래그 이동·호버·더블클릭·우클릭 및 `글자수정` 원본 삭제 버그 수정 ([md_editor/pdf_tab.py](md_editor/pdf_tab.py))**: ① `_find_annot_at()`이 지역 `page` 소멸 후 분리된 `pymupdf.Annot`을 반환(`FzErrorArgument`)하던 문제를 순수 Python `_AnnotHit` 스냅샷(`_find_annot_info_at()`)으로 해결하고 1~2줄 작은 박스 핸들 허용 오차를 최적화, ② `_PdfFreeTextDialog.values()`가 대화상자 닫힘(`exec()`) 이후 `chk_redact.isVisible()`(`False`)을 검사해 **"원본 PDF 글자 지우고 교체"**가 항상 무시되던(덧씌우기만 되던) 버그를 `self._show_redact_option and self.chk_redact.isChecked()`로 수정, ③ `글자수정` 시 겹치는 AcroForm 위젯 동시 삭제(`delete_widget`) 보강
- **`v1.10` 주요 반영 사항**:
  - **PDF 고급 편집 5종 구현 (외부 의존성 0 · `PyMuPDF` + `PySide6`)**: ① 텍스트 상자·메모·이미지 선택/드래그 이동/8방향 크기 조절(이미지 비율 고정, `Alt` 자유 변형)/방향키 `1pt`·`Shift+방향키` `10pt` 미세 이동/`Delete` 삭제, ② 문서 폰트 자동 감지·**스포이드(`스포이드`)**(PC 폰트 정확/유사 매칭 → PDF 내장 폰트 추출 → 고딕/명조/고정폭 대체 + 한글 폴백, 회전 페이지 `0°/90°/180°/270°` 보정), ③ **텍스트 상자 스타일 커스터마이징 및 저장 유지**(`투명`/`흰색`/`연노랑 메모`/`사용자 색상` 배경, 테두리, 정렬, 굵게/기울임, `0.5pt` 크기 조절, `maru_pdf_v1:` JSON 메타데이터 보존), ④ **기존 PDF 글자 바로 수정(`글자수정` — Redact & Replace)**(표 선·이미지 보존 + 주변 배경색 자동 샘플링), ⑤ **투명 배경 PNG 서명/도장/이미지 삽입(`이미지`)** (`Stamp` + `/AP/N` Form XObject, 1:1 비율 보존) ([md_editor/pdf_fonts.py](md_editor/pdf_fonts.py), [md_editor/pdf_tab.py](md_editor/pdf_tab.py), [md_editor/icons.py](md_editor/icons.py), [md_editor/themes.py](md_editor/themes.py))
- **`v1.01` 주요 반영 사항**:
  - **Microsoft Store MSIX 패키징 · Policy `10.2.5` · 오픈소스 라이선스 대응**: `is_msix_package()` 감지(`GetCurrentPackageFullName` / `MARU_NOTE_STORE_MODE`) 시 자체 `.exe` 업데이터·시작 업데이트 확인·설정 체크박스를 비활성화하고 Microsoft Store(`ms-windows-store://pdp/?ProductId=9MZPF46RN1H6`)로 연결, `launcher.c`의 `PYTHONDONTWRITEBYTECODE=1`/`PYTHONUTF8=1`/CLI CWD 보존, `main.py` `os.add_dll_directory`, `LICENSE`(AGPL-3.0)·`THIRD_PARTY_LICENSES.txt`(PySide6 LGPL-3.0 동적 링크 안내·PyMuPDF AGPL-3.0)·`PRIVACY.md`, `AppxManifest.xml`, `build_msix.py`, `build_msix_windows.bat`, `.github/workflows/build-msix.yml`, MSIX 아이콘 40종 + 스토어 등록 에셋(`AppIcon-300x300.png` + `1366x768` 스크린샷 4장) 완비
  - **좌측 `[태그]` 단일 클릭 미리보기 탭(`[미리보기]`) 및 명시적 고정**: `[태그]` 문서 목록에서 클릭 한 번으로 새 탭을 계속 늘리지 않고 **재사용 가능한 단일 `[미리보기]` 탭**에 문서를 열어 확인하고, **`열기`** 버튼(`Ctrl`/`Shift`+클릭 다중 열기), 더블클릭, `Enter`, 상단 **`탭에 고정`** 버튼, 탭 더블클릭, 탭 우클릭(`미리보기 탭 고정`), 또는 본문 편집 시에만 일반 탭으로 고정 ([md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/app.py](md_editor/app.py), [md_editor/settings_manager.py](md_editor/settings_manager.py), [md_editor/themes.py](md_editor/themes.py))
  - **제작사 `ARA Soft` 표기 및 `+0.01` / `+0.1` 버전 비교 정책 반영**: 앱/정보 대화상자/`MaruNote.exe`/Setup·Update 인스톨러/Windows 제거 레지스트리에 `ARA Soft` 적용 및 [`parse_version()`](md_editor/updater.py) 2자리 소수 비교 정규화(`v1.1` == `v1.10` > `v1.01`) ([md_editor/__init__.py](md_editor/__init__.py), [main.py](main.py), [md_editor/updater.py](md_editor/updater.py), [installer/launcher.rc](installer/launcher.rc), [installer/maru_note_setup.nsi](installer/maru_note_setup.nsi), [installer/maru_note_update.nsi](installer/maru_note_update.nsi))
- **`v1.00` 공개 반영 사항**:
  - **PDF 직접 뷰어·주석·페이지 편집 및 원자적 저장 ([`PdfTab`](md_editor/pdf_tab.py))**: `.pdf` 파일 열기 시 자동 마크다운 변환 대신 원본 레이아웃 그대로 고해상도 렌더링(`Ctrl+휠` 25%~400% 확대·축소, 페이지 이동, 목차 연동, `Ctrl+F` 본문 검색), 텍스트 선택·복사, 형광펜·밑줄·취소선·한글 스티커 메모·한글 FreeText 글상자·지우개, `Ctrl+Z`/`Ctrl+Y` 실행 취소/다시 실행, 페이지 회전(±90°)·순서 이동·삭제·병합·범위 추출, `Ctrl+S` 원자적 직접 저장 및 인쇄 지원. 상단 `MD로 변환` 버튼으로 언제든 기존 마크다운 편집 탭 변환 가능 (`pdf_bytes_to_markdown()`)
  - **`.bat` / `.cmd` 배치 스크립트 네이티브 지원**: `CP949`/`UTF-8`·`CRLF`/`LF` 자동 감지·보존, Windows 배치 명령어·환경 변수(`%VAR%`, `!VAR!`, `%~dp0`)·`::`/`REM` 주석·`/옵션` 스위치 구문 강조, `:라벨` 목차(TOC) 자동 추출, 에메랄드 배지(`file_bat`) 아이콘 및 비-MD `[편집 | 읽기]` 전용 크롬 지원
  - **원문 ↔ 수정본 비교 · SSD 임시저장 · `<space>`/`<br>` 전용 선택 반영 (`Ctrl+Alt+D`)**: 청록색 `[원문·수정본]` 전용 비교 탭에서 왼쪽 `원문(읽기 전용)` 파일을 건드리지 않고 오른쪽 `수정본`을 `~/.maru_note/drafts/` SSD 임시저장소에 자동 보관하며, 텍스트 변경을 제외한 `<space>`/`<br>`·빈 줄만 선택/일괄 원문 반영(`되돌리기`/`Ctrl+Z` 지원) 후 `완료 · 원문 저장` 시에만 실제 디스크 원문에 원자적으로 반영 ([md_editor/draft_store.py](md_editor/draft_store.py), [md_editor/compare_tab.py](md_editor/compare_tab.py), [md_editor/app.py](md_editor/app.py))
- **`v0.99` 주요 반영 사항**:
  - **태그 직접 검색(`AND`/`OR` · 부분 일치 · 자동완성) 및 필터링 문서 다중 선택 열기**: 사이드바 `[태그]` 검색창(`열기 (N)`, `Ctrl`/`Shift`+클릭 다중 열기, 우클릭 `선택한 2개 문서 비교`), `TagHashReportDialog` 체크박스 선택 테이블 · 더블클릭 열기 · 요약 탭(`[태그·해시 요약].md`) `file://` 링크(`Ctrl+클릭`) 바로 열기 지원 ([md_editor/md_tags.py](md_editor/md_tags.py), [md_editor/themes.py](md_editor/themes.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/dialogs.py](md_editor/dialogs.py), [md_editor/app.py](md_editor/app.py))
- **`v0.98` 공개 반영 사항**:
  - **2단계 좌우 파일 비교 · 선택 병합 하단 탭 (`CompareTab`)**: 상단 비교 버튼/`Ctrl+Shift+D`/탭·탐색기 우클릭으로 보라색 `compare` 아이콘 + `[비교]` 제목으로 즉시 식별되는 비교 탭 실행, Python 내장 `difflib` 기반 줄/글자 단위 차이 강조, `Alt+↑`/`↓` 및 사이드바 차이 목록 이동, 공백 무시·스크롤 동기화·좌우 맞바꾸기, `→ 오른쪽 반영` / `← 왼쪽 반영` 선택 블록 병합(단일 `Ctrl+Z` 실행 취소 지원), 양쪽 직접 편집 및 `UTF-16 LE BOM` 등 인코딩 보존 저장 ([md_editor/compare_tab.py](md_editor/compare_tab.py), [md_editor/dialogs.py](md_editor/dialogs.py), [md_editor/raw_editor.py](md_editor/raw_editor.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/app.py](md_editor/app.py))
  - **마크다운 태그(`#태그` / YAML `tags:`) 및 본문 제외 문서별 태그·해시 요약 출력 (`Ctrl+Shift+G`)**: 상단 `DocumentTagBar` 칩 추가·삭제(YAML 프론트매터 보존 · 위지윅/HTML/내보내기 비노출), 본문 `#태그` 자동 인식·구문 강조(코드/URL/hex 색상 제외), 사이드바 `[목차 | 폴더 | 태그]` 태그별 문서 필터, 본문 없이 문서별 태그 · `# 제목(해시)` 요약 · `SHA-256` 해시만 새 탭/클립보드/`.md`/`.csv`로 출력하는 `TagHashReportDialog` 구현 ([md_editor/md_tags.py](md_editor/md_tags.py), [md_editor/tag_bar.py](md_editor/tag_bar.py), [md_editor/md_codec.py](md_editor/md_codec.py), [md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/dialogs.py](md_editor/dialogs.py), [md_editor/app.py](md_editor/app.py))
- **`v0.97` 주요 반영 사항**:
  - **범용 텍스트 인코딩 감지/보존 저장**: SSMS 기본 `UTF-16 LE`(BOM/무BOM) · `UTF-16 BE` · `UTF-32` · `UTF-8 BOM` · `CP949` · 줄바꿈(`CRLF`/`LF`)을 자동 감지해 글자 벌어짐·줄 겹침 없이 열고 원래 인코딩 그대로 저장 ([md_editor/doc_importer.py](md_editor/doc_importer.py), [md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/app.py](md_editor/app.py))
  - **비마크다운(`[ 편집 | 읽기 ]`) 전용 모드 UI**: `.sql`·`.py`·`.txt` 등 마크다운 외 파일은 상단에 `편집` · `읽기` 두 버튼만 표시해 즉시 편집 가능하게 정리하고 `원문`/`분할`/서식 바·`서식(O)` 메뉴(단축키 포함)를 숨김·비활성화 ([md_editor/app.py](md_editor/app.py), [md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/raw_editor.py](md_editor/raw_editor.py))
  - **Python · SQL 구문 강조 및 편집 편의 보강**: Python `//` 정수 나눗셈 주석 오인식 제거, SQL `NVARCHAR(100)`/`DECIMAL(...)` 타입 색상 분리, T-SQL `@변수`·`N'...'` 문자열·`EXEC`/`GO`/`ISOLATION LEVEL READ UNCOMMITTED` 키워드·`ALTER PROCEDURE` 목차 및 4칸 `Tab`/`Shift+Tab` 지원 ([md_editor/code_highlighter.py](md_editor/code_highlighter.py), [md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/raw_editor.py](md_editor/raw_editor.py))
- **`v0.96` 공개 반영 사항**:
  - **폴더 더블 클릭/`Enter` 열기 (파일 원클릭 유지)**: 탐색기·즐겨찾기 폴더 항목은 원클릭 시 선택만 되고 더블 클릭 또는 `Enter` 시 진입하며, 파일 항목은 기존처럼 원클릭 즉시 열림 ([md_editor/toc_panel.py](md_editor/toc_panel.py))
  - **`.sql` · `.py` 코드 파일 지원 (외부 의존성 0 · 0 KB 추가 용량)**: 기존 내장 하이라이터를 확장해 SQL 함수(굵은 보라색)·타입(청록)·키워드·`--`/`/* */` 다중 줄 주석(`#임시테이블` 오인식 방지)과 Python 키워드·함수/내장함수·클래스/데코레이터·문자열/삼중 따옴표·주석을 구분 강조하며, 위지윅/분할 전환 차단으로 원본 코드를 손실 없이 편집·저장·내보내기 가능 ([md_editor/code_highlighter.py](md_editor/code_highlighter.py), [md_editor/raw_editor.py](md_editor/raw_editor.py), [md_editor/doc_importer.py](md_editor/doc_importer.py), [md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/app.py](md_editor/app.py))
  - **`.sql` · `.py` 확장자 아이콘 추가**: 탐색기·즐겨찾기·하단 탭에 `.sql`(청록)·`.py`(옐로우/골드) 전용 SVG 아이콘 적용 ([md_editor/icons.py](md_editor/icons.py))
- **`v0.95` 공개 반영 사항**:
  - **모든 탭 닫기(`Ctrl+Shift+W`)**: `파일` 메뉴 및 탭 우클릭 메뉴에 `모든 탭 닫기` 추가 ([md_editor/app.py](md_editor/app.py))
  - **확장자별 구분 아이콘**: `.md`/`.mdx`/`.txt`/`.pdf`/`.docx`/`.html`/`.csv` 등 확장자별 색상·글리프 SVG 아이콘을 탐색기·즐겨찾기·하단 탭에 적용 ([md_editor/icons.py](md_editor/icons.py), [md_editor/toc_panel.py](md_editor/toc_panel.py), [md_editor/app.py](md_editor/app.py))
  - **Windows 작업 관리자 프로세스 식별 개선**: `runtime\python312.dll`을 인프로세스(`Py_Main`)로 직접 호스팅하는 네이티브 C 런처(`installer/launcher.c`, `installer/launcher.rc`, `installer/MaruNote.manifest`)로 `MaruNote.exe`를 컴파일해 작업 관리자에 `Maru Note` 이름·아이콘·실시간 메모리가 표시되도록 개선 ([installer/launcher.c](installer/launcher.c))
  - **분할 보기 독립 스크롤 + 동기화 토글**: `분할` 모드에서 마우스 올린 창만 독립 스크롤되는 모드를 기본값(`split_scroll_sync: False`)으로 전환하고 상단에 `동기화` 토글 버튼 추가 ([md_editor/document_tab.py](md_editor/document_tab.py), [md_editor/app.py](md_editor/app.py))
  - **즐겨찾기(`★`) + 폴더/파일 색상 지정 + 폴더/파일 Remark(메모) 라벨**: 탐색기 상단 접이식 즐겨찾기, 상단 별표 버튼, 우클릭 색상(8종 프리셋+직접 선택) 및 Remark 입력·인라인 출력, `~/.maru_note/settings.json` 영구 저장 ([md_editor/settings_manager.py](md_editor/settings_manager.py), [md_editor/toc_panel.py](md_editor/toc_panel.py))
  - **내 컴퓨터(`C:`/`D:` 상위 이동) 및 클라우드 드라이브 탐색**: 드라이브 루트에서 상위 이동 시 `내 컴퓨터` 화면으로 올라가며 로컬 드라이브와 OneDrive·Google Drive 등 클라우드 동기화 폴더/드라이브를 자동 탐지 ([md_editor/toc_panel.py](md_editor/toc_panel.py))

---

## 2. 폴더 및 모듈 구조

```text
md-viewer-editor/
├── .github/workflows/
│   └── build-msix.yml                   # GitHub Actions (windows-latest) 테스트 + MSIX 자동 빌드
├── main.py                              # 앱 진입점 (DLL 경로 등록, AppUserModelID, Win32 아이콘, IPC)
├── requirements.txt                     # 의존성 목록 (pymupdf<2.0 고정)
├── run.bat / run.sh                     # 소스 직접 실행 스크립트 (.bat은 ASCII + CRLF 필수)
├── sample_welcome.md                    # 첫 실행/도움말 안내 샘플 문서
├── LICENSE                              # GNU AGPL-3.0 전문
├── THIRD_PARTY_LICENSES.txt             # PySide6 LGPL-3.0 동적 링크 안내 · PyMuPDF AGPL-3.0 · OSS 고지
├── PRIVACY.md                           # 오프라인 무수집 개인정보 처리방침 (Store 제출용)
├── README.md                            # 사용자 안내 문서
├── HANDOFF.md                           # 다른 PC 인수인계용 작업 가이드 (본 파일)
├── pytest.ini                           # pytest 설정
├── assets/
│   ├── maru_note.ico                    # Windows 앱 아이콘 (16~256px 7종, 비압축 BMP DIB)
│   └── maru_note.svg                    # 벡터 로고 원본
├── md_editor/
│   ├── __init__.py                      # __version__, __publisher__, __license__, Store Identity 상수
│   ├── app.py                           # MainWindow, 메뉴/툴바/탭, Store 업데이트 분기, 라이선스 대화상자
│   ├── wysiwyg_editor.py                # 메모장형 WYSIWYG 에디터, 자동 마크다운 변환, 드래그 선택
│   ├── raw_editor.py                    # 줄 번호 + 구문 강조 + 차이/태그 강조 마크다운 원문 에디터
│   ├── md_codec.py                      # 마크다운 ↔ QTextDocument 양방향 변환, 프론트매터 제외, TOC
│   ├── md_tags.py                       # YAML tags: / 본문 #태그 파서, #제목 요약, SHA-256 해시 리포터
│   ├── tag_bar.py                       # 문서 상단 태그 칩 바 (추가/삭제/클릭 필터/요약 출력)
│   ├── compare_tab.py                   # 좌우 파일 비교 · 원문↔수정본(<space>/<br> 선택 적용) 하단 탭
│   ├── draft_store.py                   # ~/.maru_note/drafts/ SSD 임시저장 및 원자적 원문 반영 (`v1.00`)
│   ├── doc_importer.py                  # 변환 열기 (.pdf, .docx/.doc, .pptx/.ppt, .html, .csv/.tsv) 및 인코딩 감지/저장
│   ├── office_viewer.py                 # MS Office COM · LibreOffice headless PDF 변환 · 해시 캐시 (`v1.30`)
│   ├── pdf_importer.py                  # PyMuPDF 기반 PDF → 마크다운 변환 (`pdf_bytes_to_markdown` 포함)
│   ├── pdf_fonts.py                     # PDF 폰트 파싱/매칭 · 회전 좌표 · AP 생성 (`v1.10`)
│   ├── pdf_tab.py                       # PDF 직접 뷰어 · 편집 및 Office 읽기 전용 뷰어 모드 (`v1.30`)
│   ├── exporter.py                      # MD / TXT / PDF / Word(.docx) / HTML 저장 및 인쇄
│   ├── code_highlighter.py              # 코드 블록 · SQL · Python · BAT/CMD 구문 강조
│   ├── find_replace_bar.py              # 찾기 / 바꾸기 바
│   ├── toc_panel.py                     # 좌측 사이드바 (목차 | 폴더 | 태그, 즐겨찾기, 색상/Remark, 내 컴퓨터)
│   ├── document_tab.py                  # 하단 멀티 탭 상태 관리 (모드, 프론트매터, 스크롤, 파일 감시)
│   ├── settings_manager.py              # ~/.maru_note/settings.json & session.json 관리
│   ├── themes.py                        # 라이트 / 세피아 / 다크 팔레트 및 QSS 스타일시트
│   ├── icons.py                         # 순수 SVG 벡터 툴바/확장자/비교/태그/PDF편집 아이콘 (MSIX AUMID 분기)
│   ├── dialogs.py                       # 설정(MSIX 업데이터 숨김), 단축키, 파일 비교 선택, 태그·해시, 업데이트
│   ├── updater.py                       # GitHub Releases 업데이터 + is_msix_package() + version_to_msix_quad()
│   └── single_instance.py               # QLocalServer 단일 창 파일 열기 IPC
├── installer/
│   ├── AppxManifest.xml                 # Microsoft Store MSIX 매니페스트 (ARASoft.MaruNote, 1.3.0.0)
│   ├── build_msix.py                    # MSIX 아이콘 40종 + 스테이징 ZIP + Windows SDK makepri/makeappx 빌더
│   ├── build_msix_windows.bat           # Windows용 MSIX 빌드 래퍼 (ASCII + CRLF)
│   ├── msix_assets/                     # MSIX scale(100~400)/targetsize/altform-unplated 아이콘 40종
│   ├── store_listing_assets/            # Partner Center용 AppIcon-300x300.png + 1366x768 스크린샷 4장
│   ├── build_offline_windows_installer.py  # 오프라인 런타임 조합 + PE DLL 감사 + Setup/Update 빌드
│   ├── launcher.c                       # 네이티브 C 런처 (PYTHONDONTWRITEBYTECODE/UTF8/CLI CWD 보존)
│   ├── launcher.rc                      # MaruNote.exe 아이콘·매니페스트·버전 리소스
│   ├── MaruNote.manifest                # Windows DPI/LongPath/Common-Controls 매니페스트
│   ├── launcher.nsi                     # MinGW 미설치 환경용 보조 NSIS 런처 스텁
│   ├── maru_note_setup.nsi              # 100% 오프라인 전체 설치 인스톨러 스크립트
│   ├── maru_note_update.nsi             # 기존 runtime 유지 · 코드만 갱신하는 경량 업데이트 스크립트
│   ├── build_standalone_windows.bat     # PyInstaller 보조 빌드 스크립트
│   ├── MaruNote.spec                    # PyInstaller 스펙 (참고용)
│   └── setup_env.bat                    # 로컬 가상환경 구성 스크립트
└── tests/
    ├── test_app_gui.py                  # PySide6 GUI · 메뉴 · 탭 · 비교 · 태그 · Store 분기 통합 테스트
    └── test_md_codec.py                 # 마크다운 · 비교/병합 · 태그/해시 · MSIX 매니페스트 단위 테스트
```

---

## 3. 버전별 주요 구현 이력

| 버전 | 주요 변경 내역 |
| --- | --- |
| **v0.9.0** | Maru Note 브랜드 적용, 벡터 아이콘 툴바 리디자인, 좌우 분할 보기, 집중 모드(`F11`), 세피아 테마, 폴더 탐색기 사이드바, 하단 멀티 탭, 세션 복원, 외부 파일 변경 감지, 자동 저장, PDF/DOCX/HTML/CSV 변환 열기, MD/TXT/PDF/DOCX 저장, 화면 배율(`50%~250%`), 단일 인스턴스 IPC, NSIS 첫 인스톨러 구축 |
| **v0.91** | `Giju-Choi/MaruNote` GitHub Releases 업데이터 추가(`도움말 → 업데이트 확인...`), Python 3.12.10 임베디드 + trimmed `win_amd64` 휠 내장 **100% 오프라인 고속 인스톨러** 구축 (`pymupdf<2.0` 고정) |
| **v0.92** | 최초 설치용(`MaruNote-Setup-*.exe`)과 초경량 업데이트(`MaruNote-Update-*.exe`) 분리 및 `Update` 우선 다운로드, `QAction.triggered(bool)` 시그널 버그 수정, GitHub API HTTP 403 웹 fallback 추가, Windows 작업 표시줄 아이콘 수정(`AppUserModelID` + BMP `maru_note.ico` + Win32 `WM_SETICON`), `.mdown` · `.mdx` 지원 및 파일 연결 추가 |
| **v0.93** | `도움말 → 업데이트 확인...` 창(`UpdateDialog`)에서 릴리즈 노트를 원문 대신 Maru Note 자체 마크다운 렌더러(`QTextBrowser` + `markdown_to_document` + 테마 연동)로 표시 |
| **v0.94** | 위지윅/원문 모드 형광펜/인라인 서식 해제 버그 수정, 문서 열기/전환 직후 `Ctrl+Z` 전체 삭제 버그 수정, 원클릭 **서식 지우기(`Ctrl+\`)**, 하단 `+` 버튼 마지막 탭 옆 이동, 시작 시 자동 업데이트 알림 배너(`UpdateBanner`) 추가 |
| **v0.95** | **모든 탭 닫기(`Ctrl+Shift+W`)**, 확장자별 아이콘, 네이티브 C `MaruNote.exe` 런처(작업 관리자 `Maru Note` 이름·메모리 표시), 분할 모드 독립 스크롤 기본 + `동기화` 토글, 즐겨찾기(`★`), 폴더/파일 사용자 색상 · Remark(메모) 라벨, 드라이브 루트 상위 이동 시 `내 컴퓨터` 및 클라우드 드라이브 탐색 지원 |
| **v0.96** | **폴더 더블 클릭/`Enter` 열기**(파일은 원클릭 유지), **`.sql`·`.py` 코드 파일 지원** (SQL 함수 굵은 보라색·타입·키워드·`--`/`/* */` 다중 줄 주석·`#임시테이블` 처리, Python 키워드/함수/클래스/데코레이터/삼중 따옴표 구문 강조, 전용 `.sql`/`.py` 아이콘, 코드 안전 편집 모드, 외부 의존성 0 · 추가 용량 0 KB) |
| **v0.97** | **범용 인코딩 감지/보존 저장** (`UTF-16 LE/BE`·`UTF-8 BOM`·`CP949`·`EOL` 자동 감지·복원으로 SSMS SQL 글자 벌어짐/줄 겹침 해결), **비마크다운(`[ 편집 | 읽기 ]`) 전용 모드 UI** (`.sql`/`.py`/`.txt` 등에서 `원문`·`분할`·서식 바/메뉴 숨김·차단), **Python `//` 주석 오인식 수정**, **SQL `NVARCHAR(100)` 타입/T-SQL `@변수`/`N'...'`/`EXEC`·`GO`·`ISOLATION`/4칸 Tab/`ALTER PROCEDURE` 목차 보강** |
| **v0.98** | **2단계 좌우 파일 비교 · 선택 병합 하단 탭(`Ctrl+Shift+D`)** (`[비교]` 보라색 전용 탭·아이콘, `difflib` 줄/글자 차이, `Alt+↑`/`↓` · 목차 차이 이동, `→ 오른쪽`/`← 왼쪽` 선택 병합 + `Ctrl+Z`, 직접 편집 · 인코딩 보존 저장) 및 **마크다운 태그 · 본문 제외 태그·해시 요약 출력(`Ctrl+Shift+G`)** (상단 `+ 태그` 칩 바 + YAML 프론트매터 보존, `#태그` 인식·강조, 사이드바 `태그` 탭 필터, 문서명 · 태그 · `# 제목(해시)` 요약 · `SHA-256` 표 새 탭·복사·MD/CSV 출력) |
| **v0.99** | **태그 직접 검색(`AND`/`OR` · 부분 일치 · 자동완성) 및 필터링 문서 다중 선택 열기**: 사이드바 `태그` 검색창(`열기 (N)`, `Ctrl`/`Shift`+클릭 다중 열기, 우클릭 `선택한 2개 문서 비교`), `TagHashReportDialog` 체크박스 선택 테이블 · 더블클릭 열기 · 요약 표 `file://` 링크(`Ctrl+클릭`) 바로 열기 |
| **v1.00** | **PDF 직접 뷰어·주석·페이지 편집·원자적 저장(`PdfTab` + `MD로 변환`)**, **`.bat`/`.cmd` 배치 스크립트 지원**(`CP949`/`CRLF` 보존·구문 강조·`:라벨` TOC), **원문 ↔ 수정본 비교(`Ctrl+Alt+D` · `~/.maru_note/drafts/` SSD 임시저장 · `<space>`/`<br>` 전용 선택 반영 · `완료 · 원문 저장`)** |
| **v1.01** | **좌측 `[태그]` 단일 클릭 `[미리보기]` 탭 · `열기`/더블클릭/편집/`탭에 고정` 핀 고정**, **제작사 `ARA Soft` 공통 적용**, **버전 관리 정책(`+0.01` 수정 / `+0.1` 신규 기능) 및 [`parse_version()`](md_editor/updater.py) 정규화**, **Microsoft Store MSIX(`ARASoft.MaruNote` / `9MZPF46RN1H6` / `1.0.1.0`) 패키징 · Policy `10.2.5` 분기 · `GNU AGPL-3.0` 라이선스 · `PRIVACY.md` · GitHub Actions MSIX 자동 빌드 및 스토어 등록 에셋 완비** |
| **v1.10** | **PDF 고급 편집 5종 (`md_editor/pdf_fonts.py` + `pdf_tab.py`)**: 텍스트/주석 박스 **드래그 이동 · 8방향 크기 조절**(도장 비율 고정, `Alt` 해제)·키보드 미세 이동(`Arrow`/`Shift+Arrow`)·삭제(`Delete`), **문서 스타일 스포이드(`스타일 추출`)**, **동일 폰트/크기/색상/배경/테두리 텍스트 박스 추가 · 재편집**(OS 폰트 + 임베디드 폰트 3단계 매칭, 회전 페이지 시각 좌표 보정), **기존 텍스트 교체**(텍스트 전용 redaction으로 표 테두리/이미지 보존), **이미지/서명/도장(`PNG`/`JPG`/`WEBP`) 삽입**(`stamp.set_rect` 비율 보존) · GitHub Actions 태그 `v*` 릴리즈 `.msix` 자동 첨부(`contents: write`) · MSIX `1.1.0.0` |
| **v1.11** | **PDF 주석 마우스 드래그 이동·호버·더블클릭·우클릭 및 `글자수정` 원본 삭제 버그 수정 (`md_editor/pdf_tab.py`)**: `_find_annot_at()`의 해제된 `pymupdf.Annot` 반환 버그를 `_AnnotHit` 스냅샷(`_find_annot_info_at()`)으로 수정, 작은 박스 핸들 인식 오차 축소, `_PdfFreeTextDialog.values()`의 닫힘 후 `chk_redact.isVisible()` 항상 `False` 버그 수정(덧씌우기만 되던 문제 해결), 겹치는 AcroForm 위젯 동시 삭제(`delete_widget`) · 실제 `QMouseEvent` / 대화상자 회귀 테스트 추가 · MSIX `1.1.1.0` |
| **v1.12** | **`.json` 파일 네이티브 열기·편집·저장·구문 강조·목차·비교 지원**: `CODE_TEXT_EXTENSIONS`/`CODE_EXT_TO_LANG` 등록, 전용 `_tokenize_json_line()`(키·문자열·숫자·`true`/`false`/`null`, Tab 2칸 들여쓰기, `jsonc` 별칭), `extract_code_toc()` 상위/하위 키 추출(최대 200개), `file_json` `{}` 아이콘, `JSON 편집`/`JSON 읽기 전용` 2모드 전환, 열기/저장/비교 필터·드래그 앤 드롭·MSIX 파일 연결(`.json`) 추가 및 웹 PWA `application/json` MIME 인식 보강 · MSIX `1.1.2.0` |
| **v1.20** | **`.pptx`·`.docx`·`.html`/`.htm`·`.csv`·`.tsv` 데스크톱·웹 PWA 통합 변환 지원 (외부 의존성 0)** + **좌측 `[폴더]`/`[즐겨찾기]` 단일 클릭 `[미리보기]` · `열기`/더블클릭 핀 고정 통일** + **저장 시 왼쪽 폴더 기본 저장 위치 지정 및 자동 새로고침**: 데스크톱 `pptx_to_markdown()`(`zipfile`+`ElementTree`, 구형 `.ppt` 안내 오류)·`file_pptx` 아이콘·`AppxManifest.xml` Office/웹/표 FTA 추가(`.bat`/`.cmd` 제외 유지), 웹 PWA `docImportCodec.ts`(`fflate`+`DOMParser`+`euc-kr` 폴백)·5개 저장소 연동·`sw.js` `v6` · MSIX `1.2.0.0` |
| **v1.30** | **데스크톱 읽기 전용 Office PDF 뷰어(`.doc`·`.docx`·`.ppt`·`.pptx`) + 웹 PWA 읽기 전용 원본 서식 `.docx` 뷰어**: 데스크톱 `office_viewer.py`(MS Office COM → LibreOffice headless · `~/.maru_note/office_pdf_cache/` 캐시), `PdfTab` 읽기 전용 모드(23개 변경 차단 · `원본 앱으로 열기`/`PDF로 저장`/`MD로 변환` · 세션 `office_pdf` · 미설치 PC `.docx`/`.pptx` 마크다운 폴백 · `threading.Thread`+`threading.Event`), `AppxManifest.xml` `.doc`/`.ppt` 추가, 웹 PWA `docxViewer.ts`(`fflate`+`DOMParser`+`DOMPurify` 병합 표·이미지·스타일·목차·인쇄/PDF 저장)·`.pptx` 기본 읽기 모드·`sw.js` `v7` · MSIX `1.3.0.0` |

---

## 4. 다른 컴퓨터에서 이어서 작업하는 방법

### 1) 프로젝트 가져오기 및 로컬 실행
Google Drive(`MD Viewer & Editer`)에서 `md-viewer-editor` 폴더를 내려받거나 `md-viewer-editor.zip` 압축을 풉니다.

- **Windows**: `run.bat` 더블클릭 (자동으로 `.venv` 생성 후 실행)
- **macOS / Linux**:
  ```bash
  chmod +x run.sh
  ./run.sh
  ```
- **수동 Python 가상환경 구성**:
  ```bash
  python -m venv .venv
  # Windows: .venv\Scripts\activate
  # macOS/Linux: source .venv/bin/activate
  pip install -r requirements.txt
  python main.py
  ```

### 2) 자동화 테스트 실행
```bash
# Windows / 일반 데스크톱
pytest -v

# Linux 헤드리스 환경
QT_QPA_PLATFORM=offscreen pytest -v
```

### 3) Windows 설치본(`Setup`) 및 경량 업데이트(`Update`) 빌드
Linux(NSIS `makensis` + `binutils` `objdump` + `mingw-w64` `x86_64-w64-mingw32-gcc` 설치 환경)에서 실행합니다.

```bash
# 전체 빌드 (오프라인 런타임 + 네이티브 MaruNote.exe + PE DLL 감사 + Setup & Update 동시 생성)
python3 installer/build_offline_windows_installer.py

# 코드(.py)/에셋/런처만 수정한 뒤 경량 업데이트 파일만 빠르게 다시 빌드할 때
python3 installer/build_offline_windows_installer.py --update-only
```
- 생성 위치:
  - `/tmp/MaruNote-Setup-<VERSION>.exe` (최초 설치용 전체 오프라인 인스톨러, 약 45.6 MB)
  - `/tmp/MaruNote-Update-<VERSION>.exe` (기존 사용자용 경량 업데이트, 약 350~660 KB)

### 4) Microsoft Store (MSIX) 패키지 빌드 및 제출
- **Partner Center 앱 ID**: `ARASoft.MaruNote` · **Store ID**: `9MZPF46RN1H6` · **MSIX 버전**: `1.3.0.0` (`version_to_msix_quad(__version__)`)
- **방법 1 (GitHub Actions 권장)**: [.github/workflows/build-msix.yml](.github/workflows/build-msix.yml) (`windows-latest`에서 `pytest -v` + `python installer/build_msix.py` + `makepri.exe`/`makeappx.exe` 실행 → `MaruNote-1.30-MSIX` 아티팩트로 `MaruNote-1.30-x64.msix` 생성 및 `v*` 태그 릴리즈 자동 첨부)
- **방법 2 (로컬 Windows SDK)**:
  - 저장소 루트에서 `installer\build_msix_windows.bat` (또는 `python installer/build_msix.py`) 실행
  - 또는 Linux에서 생성된 `MaruNote-MSIX-Stage-1.30.zip` 압축을 풀고 `pack_msix.bat` 실행 (`resources.pri` + `MaruNote-1.30-x64.msix` 생성)
- **정책 및 라이선스 준수**:
  - `is_msix_package()` (`GetCurrentPackageFullName` / `MARU_NOTE_STORE_MODE=1`)가 참일 때는 GitHub `.exe` 업데이터 및 시작 시 업데이트 확인, 설정의 시작 업데이트 체크박스를 숨기고 `ms-windows-store://pdp/?ProductId=9MZPF46RN1H6`로 연결합니다 (Store Policy `10.2.5`).
  - `launcher.c`는 `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUTF8=1` 및 인자가 있는 CLI 실행 시 CWD 유지를 적용하며, `main.py`는 `os.add_dll_directory()`로 읽기 전용 `WindowsApps` 경로에서 DLL 로드를 보장합니다.

### 5) 버전 관리 정책 및 다음 버전 배포 순서
- **버전 증가 규칙** (직전 버전: `v1.20` → 현재 `v1.30`):
  - **기존 기능 버그 수정 / 기능 개선·수정**: **`+0.01`** (예: `v1.30` → `v1.31` → `v1.32`)
  - **새로운 기능 추가**: **`+0.1`** (예: `v1.30` → `v1.40`, 이후 수정 시 `+0.01`)
  - `md_editor/updater.py`의 `parse_version()`은 `v1.1`과 `v1.10`을 동일하게 `(1, 10)`으로 정규화하므로 소수 첫째 자리(`1.3`) 또는 둘째 자리(`1.30`) 어느 형식으로 릴리즈해도 `v1.20`보다 최신으로 정상 판정됩니다.
- **릴리즈 빌드 전 체크리스트**:
  1. 아래 파일들의 버전(`1.30` / `1.3.0.0` / `1,3,0,0`)과 제작사(`ARA Soft`) 통일:
     - `md_editor/__init__.py` (`__version__`, `__publisher__ = "ARA Soft"`)
     - `installer/build_offline_windows_installer.py` (`VERSION`)
     - `installer/AppxManifest.xml` (`Identity Version="1.3.0.0"`, Store 등록 ID 일치)
     - `installer/launcher.rc`, `installer/launcher.nsi`, `installer/maru_note_setup.nsi`, `installer/maru_note_update.nsi` (`CompanyName` / `PRODUCT_PUBLISHER = "ARA Soft"`)
     - `README.md`, `sample_welcome.md`, `HANDOFF.md`
  2. `pytest -v` 전체 통과 확인 후 `python3 installer/build_offline_windows_installer.py` 및 `python3 installer/build_msix.py` 실행
  3. https://github.com/Giju-Choi/MaruNote/releases 에서 새 태그 발행 시 `MaruNote-Setup-<VERSION>.exe`와 `MaruNote-Update-<VERSION>.exe` 두 파일을 함께 첨부 (GitHub Actions 워크플로우로 `.msix`도 자동 첨부 가능)

---

## 5. 유지보수 시 핵심 주의사항

1. **`requirements.txt`의 `pymupdf>=1.24.0,<2.0` 유지**: `2.0` 이상은 `onnxruntime`/`numpy` 등 수백 MB 의존성을 끌고 오므로 `<2.0` 상한을 반드시 유지해야 오프라인 인스톨러 및 MSIX 패키지 경량화가 유지됩니다.
2. **`.bat` 파일 인코딩 및 줄바꿈**: `run.bat`, `installer/setup_env.bat`, `installer/build_standalone_windows.bat`, `installer/build_msix_windows.bat`, `pack_msix.bat`는 Windows `cmd.exe` 호환을 위해 **순수 ASCII + CRLF(`\r\n`)**를 지켜야 하며, `tests/test_md_codec.py`가 이를 자동 검사합니다.
3. **`assets/maru_note.ico` 포맷**: Windows 작업 표시줄 및 `LoadImageW` 호환성을 위해 `export_app_icons()`의 **`bitmap_format="bmp"`** 옵션(7개 해상도 비압축 BMP DIB)을 유지해야 합니다.
4. **Qt `QAction.triggered(bool)` 시그널**: `MainWindow._add_action()`의 `lambda _checked=False, fn=slot: fn()` 래퍼를 유지해야 선택 인자를 받는 슬롯(`check_for_updates`, `toggle_focus_mode`)에 `False`가 전달되는 버그가 재발하지 않습니다.
5. **GitHub 릴리즈 태그 형식**: `updater.py`의 `parse_version()`은 2파트 버전을 백분위 기준으로 정규화(`1.01`→`(1, 1)`, `1.1`·`1.10`→`(1, 10)`)하며 3파트 시맨틱(`1.0.1`)은 별도 취급합니다. 향후에도 `v1.01`, `v1.1` / `v1.10` 같은 **2파트 소수 표기**를 일관되게 사용하세요. (`v0.9.5`처럼 점 2개 형식은 피해야 합니다.)
6. **문서 로드 시 Undo 스택 초기화 유지**: `md_codec.py`의 `_DocumentPopulator.populate()` 및 `document_tab.py`의 `load_markdown()`/`set_mode()`에서는 `setUndoRedoEnabled(False)` 및 `clearUndoRedoStacks()`를 유지해 문서를 연 직후 `Ctrl+Z`로 본문이 지워지지 않도록 해야 합니다.
7. **네이티브 `MaruNote.exe` C 런처**: `installer/launcher.c`는 `-static-libgcc`로 빌드해 비시스템 DLL 의존성이 없도록 유지하며, `build_offline_windows_installer.py`가 `_objdump_imports()`로 자동 검증합니다.
8. **Store Policy `10.2.5` 및 `.bat`/`.cmd` FTA 제외**: MSIX(`AppxManifest.xml`) 파일 연결에는 `.bat`/`.cmd` 등 실행 스크립트 확장자를 넣지 않으며, `is_msix_package()` 환경에서 외부 `.exe` 다운로더가 절대 호출되지 않도록 유지해야 합니다.

---

## 6. 추가 검토 대기 피드백 (Backlog)

성능 영향(전체 폴더 재귀 스캔)이나 기능 무게/사용 시나리오 재확인이 필요해 `v0.95`에서는 보류하고 추후 검토하기로 한 항목입니다.

1. **폴더 마우스 오버 시 최근 업데이트 정보 표시**
   - *방향*: 전체 하위 폴더 재귀 스캔 대신 **직계 1단계 지원 파일만 경량 집계 + 짧은 캐시**를 적용해 `최근 수정 시각`, `최근 수정 파일명`, `최근 수정 문서 수`를 툴팁에 표시하는 방식 검토.
2. **최근 업데이트 문서가 많은 폴더 표현**
   - *방향*: 사용자 지정 폴더 색상과 충돌하지 않도록 폴더 오른쪽 **`최근 N` 배지** 표시 및 탐색기 상단 **`이름순 / 최근 업데이트순`** 정렬 토글 검토.
3. **원문 ↔ 수정본 분할 비교 및 `<space>`/`<br>` 선택 적용 + 디스크 임시저장(`drafts/`) — ✅ `v1.00` 구현 완료**
   - *구현 내용*: `CompareTab` 내 청록색 `[원문·수정본]` 전용 모드(`Ctrl+Alt+D`), `~/.maru_note/drafts/` SSD 자동 임시저장(`DraftStore`), 텍스트 변경 제외 `<space>`/`<br>`·빈 줄 전용 선택/일괄 원문 반영(`되돌리기`/`Ctrl+Z`), 외부 변경 감지 경고 및 `완료 · 원문 저장` 원자적 커밋 구현 완료.

---

## 7. 태블릿 PWA 웹앱 (`web/`) 및 Android 2단계 로드맵

데스크톱(`v1.30` / MSIX `1.3.0.0`) 빌드 스크립트(`build_msix.py`, `maru_note_setup.nsi`)는 명시 경로만 패키징하므로 동일 저장소의 `web/` 디렉터리에 별도 분리 영향 없이 배치했습니다.

- **1단계 (완료): 태블릿 최적화 PWA (`web/`)**
  - Vite + Vanilla TypeScript + Vanilla CSS (`marked`, `dompurify`, `pdfjs-dist` 지연 로드, `base: './'`)
  - 5개 저장소 통합 인터페이스(`web/src/storage/`): `VaultProvider`(`IndexedDB` 오프라인 보관함), `LocalProvider`(File System Access API + iPadOS 파일/iCloud 폴백), `GoogleDriveProvider`(REST v3), `OneDriveProvider`(Graph v1.0 PKCE), `DropboxProvider`(HTTP v2 PKCE · `encodeDropboxApiArg` 한글 안전 인코딩)
  - OAuth 2.0 설정 가이드: `web/CLOUD_SETUP.md` · 자동 배포 워크플로우: `.github/workflows/deploy-web.yml` (`https://giju-choi.github.io/MaruNote/`)
  - 테스트: `cd web && npm run typecheck && npm test && npm run build` (Vitest 38개 통과, 초기 번들 약 `70 KB` gzipped)
- **2단계 (예정): Capacitor Android 태블릿 패키징**
  - `web/dist`를 그대로 감싸 `@capacitor/android` · `@capacitor/filesystem` · 앱 스킴 OAuth 리디렉션으로 `.apk`/`.aab` 생성 예정
