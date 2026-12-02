Unicode true
!include "MUI2.nsh"
!include "x64.nsh"

Name "灵言"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\LingYan"
InstallDirRegKey HKCU "Software\LingYan" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "${PAYLOAD}\assets\lingyan.ico"
!define MUI_UNICON "${PAYLOAD}\assets\lingyan.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\LingYan.exe"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "灵言需要 64 位 Windows。"
    Abort
  ${EndIf}
FunctionEnd

Section
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\LingYan" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LingYan" "DisplayName" "灵言"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LingYan" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LingYan" "DisplayIcon" "$INSTDIR\LingYan.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LingYan" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  CreateShortCut "$SMPROGRAMS\灵言.lnk" "$INSTDIR\LingYan.exe"
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$SMPROGRAMS\灵言.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LingYan"
  DeleteRegKey HKCU "Software\LingYan"
  Delete "$INSTDIR\LingYan.exe"
  Delete "$INSTDIR\Uninstall.exe"
  Delete "$INSTDIR\bootstrap.py"
  Delete "$INSTDIR\setup_lingyan.py"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\NOTICE.md"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\runtime\python"
  RMDir "$INSTDIR\runtime"
  RMDir "$INSTDIR"
SectionEnd
