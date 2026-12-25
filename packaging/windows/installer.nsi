; Run by build.py, which passes VERSION, SOURCE and OUTPUT.
Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\BaristaPOS"

Name "Barista POS"
OutFile "${OUTPUT}"
SetCompressor /SOLID lzma
RequestExecutionLevel user ; for this user only, so no administrator is needed
; Fixed, because uninstalling removes the whole folder. Sales and setup are in %LOCALAPPDATA%\BaristaPOS instead.
InstallDir "$LOCALAPPDATA\Programs\BaristaPOS"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Barista POS"
VIAddVersionKey "FileDescription" "Barista POS Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" ""

!define MUI_ICON "${SOURCE}/BaristaPOS.ico"
!define MUI_UNICON "${SOURCE}/BaristaPOS.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\python\pythonw.exe"
!define MUI_FINISHPAGE_RUN_PARAMETERS '$\"$INSTDIR\BaristaPOS.pyw$\"'
!define MUI_FINISHPAGE_RUN_TEXT "Open Barista POS"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; A program that is running can't be opened for writing.
!macro StopIfOpen
  IfFileExists "$INSTDIR\python\pythonw.exe" 0 closed
  ClearErrors
  FileOpen $0 "$INSTDIR\python\pythonw.exe" a
  IfErrors 0 free
    MessageBox MB_OK|MB_ICONEXCLAMATION "Close Barista POS first, then try again." /SD IDOK
    SetErrorLevel 2
    Quit
  free:
  FileClose $0
  closed:
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "Barista POS needs 64-bit Windows 10 or later." /SD IDOK
    Quit
  ${EndIf}
FunctionEnd

Section
  !insertmacro StopIfOpen
  RMDir /r "$INSTDIR" ; nothing from an older version stays behind
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Barista POS.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\BaristaPOS.pyw"' "$INSTDIR\BaristaPOS.ico"
  CreateShortcut "$SMPROGRAMS\Barista POS Demo.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\BaristaPOS.pyw" --demo' "$INSTDIR\BaristaPOS.ico"
  CreateShortcut "$DESKTOP\Barista POS.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\BaristaPOS.pyw"' "$INSTDIR\BaristaPOS.ico"
  WriteRegStr HKCU "${KEY}" "DisplayName" "Barista POS"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\BaristaPOS.ico"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  !insertmacro StopIfOpen
  SetOutPath "$TEMP"
  RMDir /r "$INSTDIR"
  Delete "$SMPROGRAMS\Barista POS.lnk"
  Delete "$SMPROGRAMS\Barista POS Demo.lnk"
  Delete "$DESKTOP\Barista POS.lnk"
  DeleteRegKey HKCU "${KEY}"
SectionEnd
