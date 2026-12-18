Unicode True
SilentInstall silent
RequestExecutionLevel user
Icon "..\assets\maru_note.ico"
OutFile "build\MaruNote.exe"

VIProductVersion "1.0.1.0"
VIAddVersionKey "ProductName" "Maru Note"
VIAddVersionKey "FileDescription" "Maru Note (마루 노트) Markdown Viewer & Editor"
VIAddVersionKey "FileVersion" "1.01"
VIAddVersionKey "ProductVersion" "1.01"
VIAddVersionKey "CompanyName" "ARA Soft"
VIAddVersionKey "LegalCopyright" "Copyright (C) 2026 ARA Soft"

!include "FileFunc.nsh"

Section ""
  SetOutPath "$EXEDIR"
  ${GetParameters} $R0
  IfFileExists "$EXEDIR\runtime\pythonw.exe" 0 +3
    Exec '"$EXEDIR\runtime\pythonw.exe" "$EXEDIR\main.py" $R0'
    Goto done
  IfFileExists "$EXEDIR\runtime\python.exe" 0 +3
    Exec '"$EXEDIR\runtime\python.exe" "$EXEDIR\main.py" $R0'
    Goto done
  IfFileExists "$EXEDIR\.venv\Scripts\pythonw.exe" 0 +3
    Exec '"$EXEDIR\.venv\Scripts\pythonw.exe" "$EXEDIR\main.py" $R0'
    Goto done
  IfFileExists "$EXEDIR\.venv\Scripts\python.exe" 0 +3
    Exec '"$EXEDIR\.venv\Scripts\python.exe" "$EXEDIR\main.py" $R0'
    Goto done
  Exec '"$SYSDIR\cmd.exe" /c "$EXEDIR\run.bat" $R0'
done:
SectionEnd
