Unicode True
!include "MUI2.nsh"

!define PRODUCT_NAME "Maru Note (마루 노트)"
!define APP_SHORT_NAME "Maru Note"
!define PRODUCT_VERSION "1.11"
!define PRODUCT_PUBLISHER "ARA Soft"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MaruNote"

Name "${PRODUCT_NAME} ${PRODUCT_VERSION} 업데이트"
OutFile "build\MaruNote-Update-1.11.exe"
InstallDir "$LOCALAPPDATA\Programs\MaruNote"
InstallDirRegKey HKCU "Software\MaruNote" "InstallDir"
RequestExecutionLevel user
SetCompressor lzma

VIProductVersion "1.1.1.0"
VIAddVersionKey "ProductName" "Maru Note"
VIAddVersionKey "FileDescription" "Maru Note v1.11 Lightweight Update"
VIAddVersionKey "FileVersion" "1.11"
VIAddVersionKey "ProductVersion" "1.11"
VIAddVersionKey "CompanyName" "${PRODUCT_PUBLISHER}"
VIAddVersionKey "LegalCopyright" "Copyright (C) 2026 ${PRODUCT_PUBLISHER}"

!define MUI_ICON "..\assets\maru_note.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\MaruNote.exe"
!define MUI_FINISHPAGE_RUN_TEXT "지금 Maru Note 실행하기"
!define MUI_WELCOMEPAGE_TEXT "이미 설치된 Maru Note의 실행 환경과 사용자 설정은 그대로 유지한 채, 프로그램 파일만 최신 v1.11으로 빠르게 업데이트합니다.$\r$\n$\r$\n처음 설치하시는 경우 전체 설치 파일(MaruNote-Setup-1.11.exe)을 먼저 설치해 주세요."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_LANGUAGE "Korean"
!insertmacro MUI_LANGUAGE "English"

Section "Maru Note 1.11 업데이트" SecUpdate
  SectionIn RO

  IfFileExists "$INSTDIR\runtime\pythonw.exe" runtime_ok
  IfFileExists "$INSTDIR\runtime\python.exe" runtime_ok
  IfFileExists "$INSTDIR\.venv\Scripts\pythonw.exe" runtime_ok
  IfFileExists "$INSTDIR\.venv\Scripts\python.exe" runtime_ok
    MessageBox MB_OK|MB_ICONEXCLAMATION "선택한 폴더($INSTDIR)에서 기존 Maru Note 실행 환경을 찾을 수 없습니다.$\r$\n$\r$\n이 파일은 이미 설치된 프로그램을 빠르게 갱신하는 업데이트 전용 파일입니다.$\r$\n처음 설치하시는 경우 전체 설치 파일(MaruNote-Setup-1.11.exe)을 먼저 실행해 주세요."
    Abort
  runtime_ok:

  RMDir /r "$INSTDIR\md_editor"

  SetOutPath "$INSTDIR"
  File "build\MaruNote.exe"
  File "..\main.py"
  File "..\sample_welcome.md"
  File "..\README.md"
  File "..\LICENSE"
  File "..\THIRD_PARTY_LICENSES.txt"
  File "..\PRIVACY.md"

  SetOutPath "$INSTDIR\assets"
  File "..\assets\maru_note.ico"
  File "..\assets\maru_note.svg"

  SetOutPath "$INSTDIR\md_editor"
  File "..\md_editor\*.py"

  WriteRegStr HKCU "Software\MaruNote" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${PRODUCT_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${PRODUCT_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${PRODUCT_PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\assets\maru_note.ico"

  WriteRegStr HKCU "Software\Classes\MaruNote.MarkdownFile" "" "Markdown 문서 (Maru Note)"
  WriteRegStr HKCU "Software\Classes\MaruNote.MarkdownFile\DefaultIcon" "" "$INSTDIR\assets\maru_note.ico,0"
  WriteRegStr HKCU "Software\Classes\MaruNote.MarkdownFile\shell\open\command" "" '"$INSTDIR\MaruNote.exe" "%1"'
  WriteRegStr HKCU "Software\Classes\.md\OpenWithProgids" "MaruNote.MarkdownFile" ""
  WriteRegStr HKCU "Software\Classes\.markdown\OpenWithProgids" "MaruNote.MarkdownFile" ""
  WriteRegStr HKCU "Software\Classes\.mdown\OpenWithProgids" "MaruNote.MarkdownFile" ""
  WriteRegStr HKCU "Software\Classes\.mdx\OpenWithProgids" "MaruNote.MarkdownFile" ""
  System::Call 'shell32.dll::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
SectionEnd
