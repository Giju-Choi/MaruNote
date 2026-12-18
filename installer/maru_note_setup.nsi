Unicode True
!include "MUI2.nsh"

!define PRODUCT_NAME "Maru Note (마루 노트)"
!define APP_SHORT_NAME "Maru Note"
!define PRODUCT_VERSION "1.01"
!define PRODUCT_PUBLISHER "ARA Soft"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MaruNote"

!ifndef RUNTIME_DIR
  !define RUNTIME_DIR "build\runtime"
!endif

Name "${PRODUCT_NAME} ${PRODUCT_VERSION}"
OutFile "build\MaruNote-Setup-1.01.exe"
InstallDir "$LOCALAPPDATA\Programs\MaruNote"
InstallDirRegKey HKCU "Software\MaruNote" "InstallDir"
RequestExecutionLevel user
SetCompressor lzma

VIProductVersion "1.0.1.0"
VIAddVersionKey "ProductName" "Maru Note"
VIAddVersionKey "FileDescription" "Maru Note v1.01 Full Offline Setup"
VIAddVersionKey "FileVersion" "1.01"
VIAddVersionKey "ProductVersion" "1.01"
VIAddVersionKey "CompanyName" "${PRODUCT_PUBLISHER}"
VIAddVersionKey "LegalCopyright" "Copyright (C) 2026 ${PRODUCT_PUBLISHER}"

!define MUI_ICON "..\assets\maru_note.ico"
!define MUI_UNICON "..\assets\maru_note.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\MaruNote.exe"
!define MUI_FINISHPAGE_RUN_TEXT "지금 Maru Note 실행하기"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Korean"
!insertmacro MUI_LANGUAGE "English"

Section "Maru Note 1.01 (필수 - 오프라인 실행 환경 포함)" SecCore
  SectionIn RO

  ; Clean up any previous .venv or runtime cleanly before offline copy
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\.venv"
  Delete "$INSTDIR\setup_env.bat"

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

  SetOutPath "$INSTDIR\runtime"
  File /r "${RUNTIME_DIR}\*.*"

  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\${APP_SHORT_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_SHORT_NAME}\${APP_SHORT_NAME}.lnk" "$INSTDIR\MaruNote.exe" "" "$INSTDIR\assets\maru_note.ico"
  CreateShortcut "$SMPROGRAMS\${APP_SHORT_NAME}\${APP_SHORT_NAME} 제거.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\assets\maru_note.ico"

  WriteRegStr HKCU "Software\MaruNote" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${PRODUCT_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${PRODUCT_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${PRODUCT_PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\assets\maru_note.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
SectionEnd

Section "바탕 화면 바로가기 만들기" SecDesktop
  CreateShortcut "$DESKTOP\${APP_SHORT_NAME}.lnk" "$INSTDIR\MaruNote.exe" "" "$INSTDIR\assets\maru_note.ico"
SectionEnd

Section ".md / .markdown / .mdown / .mdx 파일 연결" SecAssoc
  WriteRegStr HKCU "Software\Classes\MaruNote.MarkdownFile" "" "Markdown 문서 (Maru Note)"
  WriteRegStr HKCU "Software\Classes\MaruNote.MarkdownFile\DefaultIcon" "" "$INSTDIR\assets\maru_note.ico,0"
  WriteRegStr HKCU "Software\Classes\MaruNote.MarkdownFile\shell\open\command" "" '"$INSTDIR\MaruNote.exe" "%1"'

  WriteRegStr HKCU "Software\Classes\.md" "" "MaruNote.MarkdownFile"
  WriteRegStr HKCU "Software\Classes\.md\OpenWithProgids" "MaruNote.MarkdownFile" ""
  WriteRegStr HKCU "Software\Classes\.markdown" "" "MaruNote.MarkdownFile"
  WriteRegStr HKCU "Software\Classes\.markdown\OpenWithProgids" "MaruNote.MarkdownFile" ""
  WriteRegStr HKCU "Software\Classes\.mdown" "" "MaruNote.MarkdownFile"
  WriteRegStr HKCU "Software\Classes\.mdown\OpenWithProgids" "MaruNote.MarkdownFile" ""
  WriteRegStr HKCU "Software\Classes\.mdx" "" "MaruNote.MarkdownFile"
  WriteRegStr HKCU "Software\Classes\.mdx\OpenWithProgids" "MaruNote.MarkdownFile" ""
  System::Call 'shell32.dll::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
SectionEnd

LangString DESC_SecCore ${LANG_KOREAN} "인터넷 연결이나 별도 Python 설치 없이 바로 실행되는 Maru Note 1.01 전체 패키지를 설치합니다."
LangString DESC_SecDesktop ${LANG_KOREAN} "바탕 화면에 Maru Note 바로가기 아이콘을 추가합니다."
LangString DESC_SecAssoc ${LANG_KOREAN} ".md, .markdown, .mdown, .mdx 파일을 더블클릭하면 Maru Note로 바로 열리도록 연결합니다."

LangString DESC_SecCore ${LANG_ENGLISH} "Install standalone Maru Note 1.01 offline package and bundled runtime."
LangString DESC_SecDesktop ${LANG_ENGLISH} "Create a Desktop shortcut for Maru Note."
LangString DESC_SecAssoc ${LANG_ENGLISH} "Associate .md, .markdown, .mdown, and .mdx files with Maru Note."

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} $(DESC_SecCore)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_SecDesktop)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAssoc} $(DESC_SecAssoc)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  Delete "$DESKTOP\${APP_SHORT_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_SHORT_NAME}\${APP_SHORT_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_SHORT_NAME}\${APP_SHORT_NAME} 제거.lnk"
  RMDir "$SMPROGRAMS\${APP_SHORT_NAME}"

  Delete "$INSTDIR\MaruNote.exe"
  Delete "$INSTDIR\main.py"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\sample_welcome.md"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\THIRD_PARTY_LICENSES.txt"
  Delete "$INSTDIR\PRIVACY.md"
  Delete "$INSTDIR\run.bat"
  Delete "$INSTDIR\setup_env.bat"
  Delete "$INSTDIR\maru_note_error.log"
  Delete "$INSTDIR\Uninstall.exe"

  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\md_editor"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\.venv"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "Software\Classes\MaruNote.MarkdownFile"
  DeleteRegValue HKCU "Software\Classes\.md\OpenWithProgids" "MaruNote.MarkdownFile"
  DeleteRegValue HKCU "Software\Classes\.markdown\OpenWithProgids" "MaruNote.MarkdownFile"
  DeleteRegValue HKCU "Software\Classes\.mdown\OpenWithProgids" "MaruNote.MarkdownFile"
  DeleteRegValue HKCU "Software\Classes\.mdx\OpenWithProgids" "MaruNote.MarkdownFile"
  DeleteRegKey HKCU "Software\MaruNote"
  DeleteRegKey HKCU "${UNINST_KEY}"
  System::Call 'shell32.dll::SHChangeNotify(i 0x08000000, i 0, i 0, i 0)'
SectionEnd
